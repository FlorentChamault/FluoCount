from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .params import ProjectParams


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PairName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Email = Annotated[str, Field(max_length=320, pattern=r"^\s*[^@\s]+@[^@\s]+\s*$")]
Password = Annotated[str, Field(min_length=10, max_length=200)]


class UserOut(Out):
    id: uuid.UUID
    email: str
    is_admin: bool


class SetupState(BaseModel):
    needed: bool


class SetupIn(BaseModel):
    code: str = Field(max_length=50)
    email: Email
    password: Password


class AccountPatch(BaseModel):
    current_password: str = Field(max_length=200)
    email: Email | None = None
    password: Password | None = None


class LinkIn(BaseModel):
    token: str = Field(max_length=100)


class LinkPasswordIn(LinkIn):
    password: Password


class LinkState(BaseModel):
    email: str
    first_time: bool


class AccountOut(BaseModel):
    id: uuid.UUID
    email: str
    is_admin: bool
    status: Literal["invited", "active", "disabled"]
    created_at: datetime
    n_projects: int
    used_bytes: int


class InviteIn(BaseModel):
    email: Email
    is_admin: bool = False


class UserPatch(BaseModel):
    is_admin: bool | None = None
    active: bool | None = None


class LinkOut(BaseModel):
    """Le jeton n'est lisible qu'ici, une seule fois."""

    token: str
    email: str
    expires_at: datetime


class ProjectIn(BaseModel):
    name: Name
    parent_id: uuid.UUID | None = None


class ProjectPatch(BaseModel):
    name: Name | None = None
    params: ProjectParams | None = None
    parent_id: uuid.UUID | None = None  # `null` envoyé explicitement : ne plus ranger dans un autre projet
    conditions: dict[uuid.UUID, Name] | None = None  # nouveaux noms, appliqués ensemble


class ProjectSummary(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    created_at: datetime
    n_pairs: int
    n_done: int


class JobOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    status: str
    progress: int
    message: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class FileIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    size: int = Field(gt=0)


class FilePatch(BaseModel):
    role: Literal["gris", "fluo"]


class FileOut(BaseModel):
    id: uuid.UUID
    name: str
    size: int
    received: int
    chunk_size: int
    status: str
    role: str | None
    role_source: str | None
    info: dict[str, Any]


class PairIn(BaseModel):
    name: PairName
    condition: Name
    gris_file_id: uuid.UUID
    fluo_file_id: uuid.UUID
    gris_channel: str | None = Field(None, max_length=10)
    fluo_channel: str | None = Field(None, max_length=10)


class PairPatch(BaseModel):
    name: PairName | None = None
    condition: Name | None = None


class ProposalOut(BaseModel):
    name: str
    gris_file_id: uuid.UUID
    fluo_file_id: uuid.UUID
    reason: str


class PairingOut(BaseModel):
    files: list[FileOut]
    proposals: list[ProposalOut]


class PairError(BaseModel):
    name: str
    message: str


class PairsCreated(BaseModel):
    created: int
    errors: list[PairError]


class PairOut(BaseModel):
    id: uuid.UUID
    name: str
    condition_id: uuid.UUID
    status: str
    error: str | None
    stale: bool
    width: int
    height: int
    gris_file_id: uuid.UUID
    fluo_file_id: uuid.UUID
    background: float | None
    total: int | None
    positives: int | None
    pct: float | None
    threshold: float | None
    otsu_threshold: float | None
    corrections: int
    warnings: list[dict[str, Any]]


class ConditionOut(BaseModel):
    id: uuid.UUID
    name: str
    n_pairs: int
    mean_pct: float | None
    sd_pct: float | None
    total: int
    positives: int


class ParentOut(Out):
    id: uuid.UUID
    name: str


class ChildOut(BaseModel):
    id: uuid.UUID
    name: str
    n_pairs: int
    conditions: list[ConditionOut]


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    parent: ParentOut | None
    children: list[ChildOut]
    params: ProjectParams
    conditions: list[ConditionOut]
    pairs: list[PairOut]
    warnings: list[str]
    job: JobOut | None


class CellOut(Out):
    label: int
    centroid_x: float
    centroid_y: float
    area_px: int
    area_um2: float | None
    mean_fluo: float
    core_fluo: float
    contour: list[Any]
    manual_state: str | None
    added: bool


class PairDetail(PairOut):
    project_id: uuid.UUID
    cells: list[CellOut]
    excluded_contours: list[Any]
    green_spots: list[Any]
    shift: dict[str, Any] | None
    contrast: dict[str, tuple[float, float]]
    ranges: dict[str, tuple[float, float]]


class CellPatch(BaseModel):
    manual_state: Literal["pos", "neg", "deleted"] | None


class CellIn(BaseModel):
    x: float
    y: float
    diameter: float = Field(gt=3, le=2000)


class JobIn(BaseModel):
    pair_ids: list[uuid.UUID] | None = None


class PixelOut(BaseModel):
    gris: float
    fluo: float | None
