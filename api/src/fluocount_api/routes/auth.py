from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from .. import throttle
from ..models import AccountLink, User
from ..schemas import AccountPatch, LinkIn, LinkPasswordIn, LinkState, LoginIn, SetupIn, SetupState, UserOut
from ..security import (
    CurrentUser,
    Db,
    authenticate,
    check_password,
    close_all_sessions,
    close_session,
    hash_password,
    is_setup_code,
    normalise,
    open_session,
    setup_needed,
    user_of_link,
)

router = APIRouter(prefix="/auth", tags=["compte"])


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, db: Db, request: Request, response: Response) -> object:
    ip = throttle.check(request)
    user = authenticate(db, body.email, body.password)
    if user is None:
        throttle.record_failure(ip)
        raise HTTPException(401, "Adresse ou mot de passe incorrect.")
    throttle.reset(ip)
    open_session(db, user, response)
    return user


@router.post("/logout", status_code=204)
def logout(db: Db, response: Response, fluocount_session: Annotated[str | None, Cookie()] = None) -> None:
    close_session(db, fluocount_session, response)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> object:
    return user


def refuse_if_taken(db: Session, email: str) -> None:
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, f"Il y a déjà un compte pour {email}.")


@router.patch("/me", response_model=UserOut)
def update_me(body: AccountPatch, db: Db, user: CurrentUser, request: Request, response: Response) -> object:
    """Adresse et mot de passe. Les autres appareils sont déconnectés."""
    ip = throttle.check(request)
    if not check_password(user, body.current_password):
        throttle.record_failure(ip)
        raise HTTPException(403, "Le mot de passe actuel est incorrect.")
    if body.email is not None and normalise(body.email) != user.email:
        refuse_if_taken(db, normalise(body.email))
        user.email = normalise(body.email)
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    close_all_sessions(db, user)
    open_session(db, user, response)
    return user


@router.get("/setup")
def setup_state(db: Db) -> SetupState:
    return SetupState(needed=setup_needed(db))


@router.post("/setup", status_code=201, response_model=UserOut)
def setup(body: SetupIn, db: Db, request: Request, response: Response) -> object:
    """Premier lancement : crée le compte administrateur. Impossible dès qu'un compte existe."""
    ip = throttle.check(request)
    db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))  # deux envois simultanés
    if not setup_needed(db):
        raise HTTPException(409, "FluoCount est déjà installé : connectez-vous.")
    if not is_setup_code(body.code):
        throttle.record_failure(ip)
        raise HTTPException(403, "Ce code d'installation n'est pas le bon.")
    user = User(email=normalise(body.email), password_hash=hash_password(body.password), is_admin=True)
    db.add(user)
    db.flush()
    open_session(db, user, response)
    return user


@router.post("/link/check")
def check_link(body: LinkIn, db: Db) -> LinkState:
    user = user_of_link(db, body.token)
    return LinkState(email=user.email, first_time=user.password_hash is None)


@router.post("/link", response_model=UserOut)
def use_link(body: LinkPasswordIn, db: Db, response: Response) -> object:
    user = user_of_link(db, body.token, lock=True)
    user.password_hash = hash_password(body.password)
    db.execute(delete(AccountLink).where(AccountLink.owner_id == user.id))
    close_all_sessions(db, user)
    open_session(db, user, response)
    return user
