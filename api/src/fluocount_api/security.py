"""Comptes locaux : mot de passe argon2, session par cookie httpOnly. Aucun fournisseur externe."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AccountLink, User, UserSession

COOKIE = "fluocount_session"
_hasher = PasswordHasher()
# Vérifié quand l'adresse est inconnue : le temps de réponse ne révèle pas quels comptes existent.
_DUMMY_HASH = _hasher.hash("compte inexistant")

Db = Annotated[Session, Depends(get_db)]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == normalise(email), User.active))
    if not check_password(user, password):
        return None
    return user


def check_password(user: User | None, password: str) -> bool:
    known = user.password_hash if user else None
    try:
        _hasher.verify(known or _DUMMY_HASH, password)
    except VerificationError:
        return False
    return known is not None


def normalise(email: str) -> str:
    return email.strip().lower()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: Session, user: User, response: Response) -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    token = secrets.token_urlsafe(32)
    lifetime = timedelta(days=settings.session_days)
    db.add(UserSession(token_hash=_token_hash(token), owner_id=user.id, expires_at=now + lifetime))
    db.commit()
    response.set_cookie(
        COOKIE, token, max_age=int(lifetime.total_seconds()), httponly=True, samesite="lax",
        secure=settings.cookie_secure,
    )  # fmt: skip


def close_all_sessions(db: Session, user: User) -> None:
    db.execute(delete(UserSession).where(UserSession.owner_id == user.id))


def create_link(db: Session, user: User) -> tuple[str, datetime]:
    """Lien d'invitation ou de nouveau mot de passe. Le précédent cesse de fonctionner."""
    now = datetime.now(UTC)
    db.execute(delete(AccountLink).where((AccountLink.owner_id == user.id) | (AccountLink.expires_at < now)))
    token = secrets.token_urlsafe(32)
    expires = now + timedelta(days=get_settings().link_days)
    db.add(AccountLink(token_hash=_token_hash(token), owner_id=user.id, expires_at=expires))
    return token, expires


def user_of_link(db: Session, token: str, lock: bool = False) -> User:
    query = (
        select(User)
        .join(AccountLink, AccountLink.owner_id == User.id)
        .where(
            AccountLink.token_hash == _token_hash(token),
            AccountLink.expires_at > datetime.now(UTC),
            User.active,
        )
    )
    user = db.scalar(query.with_for_update() if lock else query)
    if user is None:
        raise HTTPException(
            404, "Ce lien a expiré ou a déjà servi. Demandez-en un nouveau à votre administrateur."
        )
    return user


def close_session(db: Session, token: str | None, response: Response) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE)


def current_user(db: Db, fluocount_session: Annotated[str | None, Cookie()] = None) -> User:
    if fluocount_session:
        user = db.scalar(
            select(User)
            .join(UserSession, UserSession.owner_id == User.id)
            .where(
                UserSession.token_hash == _token_hash(fluocount_session),
                UserSession.expires_at > datetime.now(UTC),
                User.active,
            )
        )
        if user is not None:
            return user
    raise HTTPException(401, "Connectez-vous pour continuer.")


CurrentUser = Annotated[User, Depends(current_user)]


def current_admin(user: CurrentUser) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Réservé aux administrateurs.")
    return user


CurrentAdmin = Annotated[User, Depends(current_admin)]


def ensure_admin(db: Session) -> None:
    """Premier compte créé depuis l'environnement, pour les installations automatisées."""
    settings = get_settings()
    email = normalise(settings.admin_email)
    if not email or not setup_needed(db):
        return
    if len(settings.admin_password) < 10:
        raise RuntimeError("ADMIN_PASSWORD doit contenir au moins 10 caractères.")
    db.add(User(email=email, password_hash=hash_password(settings.admin_password), is_admin=True))
    db.commit()


def setup_needed(db: Session) -> bool:
    return db.scalar(select(User.id).limit(1)) is None


# Sans ce code, lisible seulement dans le journal du serveur, le premier venu pourrait s'attribuer une
# installation accessible depuis le réseau. Il change à chaque démarrage.
SETUP_CODE = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))


def is_setup_code(text: str) -> bool:
    typed = "".join(c for c in text.upper() if c.isalnum())
    return secrets.compare_digest(typed.encode(), SETUP_CODE.encode())


def announce_setup(db: Session) -> None:
    if setup_needed(db):
        code = f"{SETUP_CODE[:4]}-{SETUP_CODE[4:]}"
        print(f"\n{'=' * 62}\n  Premier lancement de FluoCount\n  Code d'installation : {code}\n{'=' * 62}\n")
