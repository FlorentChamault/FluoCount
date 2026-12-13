"""Gestion des comptes, réservée aux administrateurs.

Un administrateur ne voit ni les projets ni les images des autres, seulement leur nombre et leur taille.
Il ne choisit ni ne connaît aucun mot de passe : il transmet un lien à usage unique. Aucun courriel n'est
envoyé, car l'application ne contacte aucun service extérieur.
"""

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..access import ACTIVE
from ..models import AccountLink, Job, Project, User
from ..schemas import AccountOut, InviteIn, LinkOut, UserPatch
from ..security import CurrentAdmin, Db, close_all_sessions, create_link, normalise
from ..storage import delete_tree, project_dir, used_bytes
from .auth import refuse_if_taken

router = APIRouter(prefix="/users", tags=["comptes"])


def _projects(db: Session, user: User) -> list[uuid.UUID]:
    return list(db.scalars(select(Project.id).where(Project.owner_id == user.id)))


def _account(db: Session, user: User) -> AccountOut:
    projects = _projects(db, user)
    return AccountOut(
        id=user.id, email=user.email, is_admin=user.is_admin, created_at=user.created_at,
        status="disabled" if not user.active else "invited" if user.password_hash is None else "active",
        n_projects=len(projects), used_bytes=used_bytes(projects),
    )  # fmt: skip


def _other(db: Session, user_id: uuid.UUID, admin: User) -> User:
    """Un compte autre que le sien : il reste ainsi toujours au moins un administrateur."""
    # Verrouille aussi les administrateurs, pour que deux d'entre eux ne se retirent pas mutuellement.
    users = list(
        db.scalars(
            select(User)
            .where(User.is_admin | (User.id == user_id))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    if not any(u.id == admin.id and u.is_admin and u.active for u in users):
        raise HTTPException(403, "Réservé aux administrateurs.")
    if user_id == admin.id:
        raise HTTPException(409, "Demandez à un autre administrateur de modifier votre compte.")
    found = next((u for u in users if u.id == user_id), None)
    if found is None:
        raise HTTPException(404, "Introuvable.")
    return found


@router.get("")
def list_users(db: Db, _: CurrentAdmin) -> list[AccountOut]:
    return [_account(db, u) for u in db.scalars(select(User).order_by(User.created_at))]


@router.post("", status_code=201)
def invite(body: InviteIn, db: Db, _: CurrentAdmin) -> LinkOut:
    email = normalise(body.email)
    refuse_if_taken(db, email)
    user = User(email=email, is_admin=body.is_admin)
    db.add(user)
    db.flush()
    token, expires = create_link(db, user)
    db.commit()
    return LinkOut(token=token, email=email, expires_at=expires)


@router.post("/{user_id}/link", status_code=201)
def new_link(user_id: uuid.UUID, db: Db, admin: CurrentAdmin) -> LinkOut:
    """Invitation perdue ou mot de passe oublié. L'ancien mot de passe marche jusqu'à l'usage du lien."""
    user = _other(db, user_id, admin)
    if not user.active:
        raise HTTPException(409, "Ce compte est désactivé : réactivez-le d'abord.")
    token, expires = create_link(db, user)
    db.commit()
    return LinkOut(token=token, email=user.email, expires_at=expires)


@router.patch("/{user_id}")
def update_user(user_id: uuid.UUID, body: UserPatch, db: Db, admin: CurrentAdmin) -> AccountOut:
    user = _other(db, user_id, admin)
    if body.is_admin is not None:
        user.is_admin = body.is_admin
    if body.active is not None:
        user.active = body.active
        if not body.active:
            close_all_sessions(db, user)
            db.execute(delete(AccountLink).where(AccountLink.owner_id == user.id))
    db.commit()
    return _account(db, user)


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: uuid.UUID, db: Db, admin: CurrentAdmin) -> None:
    """Suppression définitive du compte, de ses projets et de ses images."""
    user = _other(db, user_id, admin)
    if db.scalar(select(Job.id).where(Job.owner_id == user.id, Job.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "Une analyse de ce compte est en cours : attendez qu'elle se termine.")
    for project_id in _projects(db, user):
        delete_tree(project_dir(project_id))
    db.delete(user)
    db.commit()
