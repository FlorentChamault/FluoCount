"""Accès aux objets : un objet d'un autre utilisateur répond comme s'il n'existait pas."""

from __future__ import annotations

import uuid
from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Condition, ImageFile, Job, Pair, Project, User

T = TypeVar("T", Project, Condition, ImageFile, Pair, Job)
ACTIVE = ("queued", "running")


def owned(db: Session, model: type[T], id_: uuid.UUID, user: User, lock: bool = False) -> T:
    query = select(model).where(model.id == id_, model.owner_id == user.id)
    found = db.scalar(query.with_for_update() if lock else query)
    if found is None:
        raise HTTPException(404, "Introuvable.")
    return found


def active_job(db: Session, project_id: uuid.UUID) -> Job | None:
    return db.scalar(select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE)))


def refuse_if_running(db: Session, project_id: uuid.UUID) -> None:
    if active_job(db, project_id):
        raise HTTPException(409, "Une analyse est en cours : attendez la fin ou arrêtez-la d'abord.")
