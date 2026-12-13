import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, defer

from ..access import owned, refuse_if_running
from ..export import MAX_CELLS, Report, build_workbook
from ..images import safe_name, stream_zip
from ..models import Cell, Condition, ImageFile, Job, Pair, Project, User
from ..params import ProjectParams
from ..queue import fail_stale
from ..results import Counts, condition_summary, count_pairs, imaging_warnings, is_stale, stale_warnings
from ..schemas import (
    ChildOut,
    ConditionOut,
    JobOut,
    PairOut,
    ParentOut,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    ProjectSummary,
)
from ..security import CurrentUser, Db
from ..storage import delete_tree, project_dir

router = APIRouter(prefix="/projects", tags=["projets"])


def pair_out(pair: Pair, counts: Counts, params: ProjectParams) -> PairOut:
    return PairOut(
        id=pair.id, name=pair.name, condition_id=pair.condition_id, status=pair.status, error=pair.error,
        stale=is_stale(pair, params), width=pair.width, height=pair.height,
        gris_file_id=pair.gris_file_id, fluo_file_id=pair.fluo_file_id, background=pair.background,
        total=counts.total, positives=counts.positives, pct=counts.pct, threshold=counts.threshold,
        otsu_threshold=counts.otsu_threshold, corrections=counts.corrections,
        warnings=[*pair.result.get("warnings", []), *counts.warnings],
    )  # fmt: skip


@dataclass
class Results:
    project: Project
    params: ProjectParams
    pairs: list[Pair]
    conditions: list[ConditionOut]
    out: list[PairOut]
    fluo_infos: list[dict[str, Any]]


def results_of(db: Session, project: Project) -> Results:
    params = ProjectParams.model_validate(project.params)
    pairs = list(db.scalars(select(Pair).where(Pair.project_id == project.id).order_by(Pair.created_at)))
    files = {f.id: f for f in db.scalars(select(ImageFile).where(ImageFile.project_id == project.id))}
    counts = count_pairs(db, pairs, params)
    by_condition: dict[uuid.UUID, list[Counts]] = defaultdict(list)
    for pair in pairs:
        by_condition[pair.condition_id].append(counts[pair.id])
    return Results(
        project, params, pairs,
        conditions=[
            ConditionOut(id=c.id, name=c.name, **condition_summary(by_condition[c.id]))
            for c in project.conditions
            if c.id in by_condition
        ],
        out=[pair_out(p, counts[p.id], params) for p in pairs],
        fluo_infos=[files[p.fluo_file_id].info for p in pairs if p.fluo_file_id in files],
    )  # fmt: skip


def children_of(db: Session, project: Project) -> list[Project]:
    return list(
        db.scalars(select(Project).where(Project.parent_id == project.id).order_by(Project.created_at))
    )


def project_out(db: Session, project: Project) -> ProjectOut:
    own = results_of(db, project)
    children = [results_of(db, child) for child in children_of(db, project)]
    job = db.scalar(select(Job).where(Job.project_id == project.id).order_by(Job.created_at.desc()).limit(1))
    parent = db.get(Project, project.parent_id) if project.parent_id else None
    return ProjectOut(
        id=project.id,
        name=project.name,
        parent=ParentOut.model_validate(parent) if parent else None,
        children=[
            ChildOut(id=c.project.id, name=c.project.name, n_pairs=len(c.pairs), conditions=c.conditions)
            for c in children
        ],
        params=own.params,
        conditions=own.conditions,
        pairs=own.out,
        warnings=stale_warnings(own.pairs, own.params) + imaging_warnings(own.fluo_infos),
        job=JobOut.model_validate(job) if job else None,
    )


def rename_conditions(db: Session, project: Project, names: dict[uuid.UUID, str]) -> None:
    """Tous les noms d'un coup : on peut échanger deux noms. Deux conditions de même nom sont réunies."""
    known = {c.id: c for c in project.conditions}
    if not names.keys() <= known.keys():
        raise HTTPException(404, "Introuvable.")
    kept: dict[str, Condition] = {}
    for condition in known.values():
        final = names.get(condition.id, condition.name)
        if final in kept:
            moved = update(Pair).where(Pair.condition_id == condition.id)
            db.execute(moved.values(condition_id=kept[final].id))
            db.delete(condition)
        else:
            kept[final] = condition
    for condition in kept.values():
        condition.name = str(condition.id)  # libère les noms : ils sont uniques dans un projet
    db.flush()
    for final, condition in kept.items():
        condition.name = final
    db.flush()
    db.expire(project, ["conditions"])


def check_parent(db: Session, parent_id: uuid.UUID, user: User, project: Project | None = None) -> Project:
    """Un seul niveau de sous-projets : assez pour ranger, et jamais de boucle."""
    parent = owned(db, Project, parent_id, user)
    if parent.parent_id is not None or parent is project:
        raise HTTPException(422, "Choisissez un projet qui n'est pas lui-même un sous-projet.")
    if project is not None and children_of(db, project):
        raise HTTPException(
            422, "Ce projet contient des sous-projets : il ne peut pas être rangé dans un autre."
        )
    return parent


@router.get("")
def list_projects(db: Db, user: CurrentUser) -> list[ProjectSummary]:
    done = func.count(Pair.id).filter(Pair.analyzed_params.is_not(None))
    rows = db.execute(
        select(Project, func.count(Pair.id), done)
        .outerjoin(Pair, Pair.project_id == Project.id)
        .where(Project.owner_id == user.id)
        .group_by(Project.id)
        .order_by(Project.created_at.desc())
    )
    return [
        ProjectSummary(
            id=p.id, parent_id=p.parent_id, name=p.name, created_at=p.created_at, n_pairs=n, n_done=d
        )
        for p, n, d in rows
    ]


@router.post("", status_code=201)
def create_project(body: ProjectIn, db: Db, user: CurrentUser) -> ProjectOut:
    params = ProjectParams().model_dump()
    if body.parent_id is not None:  # mêmes réglages au départ : les résultats se comparent
        params = check_parent(db, body.parent_id, user).params
    project = Project(owner_id=user.id, name=body.name, parent_id=body.parent_id, params=params)
    db.add(project)
    db.commit()
    return project_out(db, project)


@router.get("/{project_id}")
def get_project(project_id: uuid.UUID, db: Db, user: CurrentUser) -> ProjectOut:
    fail_stale(db)
    return project_out(db, owned(db, Project, project_id, user))


def _family(db: Session, project: Project) -> list[Results]:
    """Le projet et ses sous-projets qui ont des paires."""
    everyone = [results_of(db, p) for p in (project, *children_of(db, project))]
    found = [r for r in everyone if r.pairs]
    if not any(p.analyzed_params is not None for r in found for p in r.pairs):
        raise HTTPException(409, "Rien à télécharger : analysez d'abord au moins une paire.")
    return found


def _attachment(project: Project, kind: str) -> dict[str, str]:
    name = f"{safe_name(project.name)} - FluoCount {datetime.now(UTC):%Y-%m-%d}.{kind}"
    disposition = f"attachment; filename*=UTF-8''{quote(name, safe='')}"
    return {"Content-Disposition": disposition, "Cache-Control": "no-store"}


def _report(project: Project, family: list[Results]) -> Report:
    """Réunit les projets : « Sous-projet / Condition » devient une condition du fichier."""
    conditions, used = [], set()
    warnings = []
    for member in family:
        child = member.project is not project
        for condition in member.conditions:
            base = f"{member.project.name} / {condition.name}" if child else condition.name
            name, number = base, 1
            while name in used:  # deux sous-projets peuvent porter le même nom
                number += 1
                name = f"{base} ({number})"
            used.add(name)
            conditions.append(condition.model_copy(update={"name": name}))
        prefix = f"{member.project.name} : " if child else ""
        warnings += [prefix + w for w in stale_warnings(member.pairs, member.params)]
    compared = [m.params for m in family if any(c.n_pairs for c in m.conditions)]
    if any(params != compared[0] for params in compared):
        warnings.append(
            "Les projets réunis ici n'ont pas les mêmes réglages (voir « Réglages ») : "
            "leurs pourcentages ne sont pas comparables."
        )
    return Report(
        name=project.name,
        conditions=conditions,
        pairs=[p for m in family for p in m.out],
        settings=[(m.project.name, m.params) for m in family],
        warnings=warnings + imaging_warnings([i for m in family for i in m.fluo_infos]),
    )


@router.get("/{project_id}/export.xlsx")
def export_project(project_id: uuid.UUID, db: Db, user: CurrentUser) -> Response:
    project = owned(db, Project, project_id, user)
    family = _family(db, project)
    cells = db.scalars(
        select(Cell)
        .options(defer(Cell.contour))
        .join(Pair, Pair.id == Cell.pair_id)
        .where(Pair.project_id.in_([m.project.id for m in family]))
        .order_by(Cell.pair_id, Cell.label)
    ).all()
    if len(cells) > MAX_CELLS:
        raise HTTPException(409, "Ce projet contient trop de cellules pour un seul fichier Excel.")
    versions = {
        f"{name} {v}" for m in family for p in m.pairs for name, v in p.result.get("versions", {}).items()
    }
    return Response(
        build_workbook(_report(project, family), cells, sorted(versions), datetime.now(UTC)),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_attachment(project, "xlsx"),
    )


@router.get("/{project_id}/images.zip")
def export_images(project_id: uuid.UUID, db: Db, user: CurrentUser) -> StreamingResponse:
    """Une image annotée par paire analysée, rangée par sous-projet puis par condition."""
    project = owned(db, Project, project_id, user)
    entries = []
    for member in _family(db, project):
        names = {c.id: c.name for c in member.conditions}
        folder = "" if member.project is project else f"{safe_name(member.project.name)}/"
        entries += [
            (folder, names[p.condition_id], p.id) for p in member.pairs if p.analyzed_params is not None
        ]
    return StreamingResponse(
        stream_zip(entries), media_type="application/zip", headers=_attachment(project, "zip")
    )


@router.patch("/{project_id}")
def update_project(project_id: uuid.UUID, body: ProjectPatch, db: Db, user: CurrentUser) -> ProjectOut:
    project = owned(db, Project, project_id, user)
    if body.name is not None:
        project.name = body.name
    if body.params is not None:
        project.params = body.params.model_dump()
    if body.conditions:
        rename_conditions(db, project, body.conditions)
    if "parent_id" in body.model_fields_set:
        if body.parent_id is not None:
            check_parent(db, body.parent_id, user, project)
        project.parent_id = body.parent_id
    db.commit()
    return project_out(db, project)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    """Suppression définitive, sous-projets compris : les fichiers d'abord, pour ne jamais laisser
    d'images orphelines."""
    project = owned(db, Project, project_id, user, lock=True)
    family = [project, *children_of(db, project)]
    for member in family:
        refuse_if_running(db, member.id)
    for member in family:
        delete_tree(project_dir(member.id))
    db.delete(project)
    db.commit()
