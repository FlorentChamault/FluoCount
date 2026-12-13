"""Tables. Toutes portent un `owner_id`, et toutes les requêtes de l'API filtrent dessus.

L'état automatique d'une cellule (positive ou négative) n'est pas stocké : il se déduit de son
intensité et du seuil du projet. Changer le seuil est donc immédiat et ne peut rien désynchroniser.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, UniqueConstraint, false, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

Json = dict[str, Any]


class Base(DeclarativeBase):
    type_annotation_map = {Json: JSONB, list[Any]: JSONB, datetime: DateTime(timezone=True)}  # noqa: RUF012


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _owner() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str | None]  # None tant que l'invitation n'a pas été acceptée
    is_admin: Mapped[bool] = mapped_column(default=False, server_default=false())
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UserSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[uuid.UUID] = _owner()
    expires_at: Mapped[datetime]


class AccountLink(Base):
    """Lien à usage unique pour choisir son mot de passe. Seule son empreinte est gardée."""

    __tablename__ = "account_links"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[uuid.UUID] = _owner()
    expires_at: Mapped[datetime]


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _owner()
    # Un seul niveau : un sous-projet n'en contient pas d'autres.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    params: Mapped[Json] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    conditions: Mapped[list[Condition]] = relationship(
        order_by="Condition.created_at", cascade="all, delete-orphan", passive_deletes=True
    )


class Condition(Base):
    __tablename__ = "conditions"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class ImageFile(Base):
    __tablename__ = "files"
    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), default="uploading")  # uploading, ready
    role: Mapped[str | None] = mapped_column(String(10))  # gris, fluo, multi
    role_source: Mapped[str | None] = mapped_column(String(20))
    info: Mapped[Json] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Pair(Base):
    __tablename__ = "pairs"
    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    condition_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conditions.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(300))
    gris_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    fluo_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    gris_channel: Mapped[str | None] = mapped_column(String(10))
    fluo_channel: Mapped[str | None] = mapped_column(String(10))
    width: Mapped[int]
    height: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="new")  # new, queued, running, done, failed
    error: Mapped[str | None]
    background: Mapped[float | None]
    result: Mapped[Json] = mapped_column(default=dict)  # décalage, avertissements, contrôles, versions
    analyzed_params: Mapped[Json | None]  # réglages de détection réellement utilisés
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Cell(Base):
    __tablename__ = "cells"
    pair_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pairs.id", ondelete="CASCADE"), primary_key=True)
    label: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[uuid.UUID] = _owner()
    centroid_x: Mapped[float]
    centroid_y: Mapped[float]
    area_px: Mapped[int]
    area_um2: Mapped[float | None]
    mean_fluo: Mapped[float]
    core_fluo: Mapped[float]  # comparée au seuil
    integrated_fluo: Mapped[float]
    median_fluo: Mapped[float]
    p90_fluo: Mapped[float]
    contour: Mapped[list[Any]]
    manual_state: Mapped[str | None] = mapped_column(String(10))  # pos, neg, deleted
    added: Mapped[bool] = mapped_column(default=False, server_default=false())  # ajoutée à la main


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)
    id: Mapped[uuid.UUID] = _id()
    owner_id: Mapped[uuid.UUID] = _owner()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")  # …, running, done, failed, cancelled
    pair_ids: Mapped[list[Any]] = mapped_column(default=list)
    params: Mapped[Json] = mapped_column(default=dict)
    progress: Mapped[int] = mapped_column(default=0)
    message: Mapped[str] = mapped_column(default="En attente")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]
