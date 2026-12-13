import uuid
from datetime import datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, HTTPException, Query, Response
from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.pairing import Candidate, Role, propose_pairs
from fluocount.pipeline.run import check_pair
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..access import owned, refuse_if_running
from ..manual import contains, measure_shape, shape_at
from ..models import Cell, Condition, ImageFile, Pair, Project, User
from ..params import ProjectParams
from ..results import count_pairs
from ..schemas import (
    CellIn,
    CellOut,
    CellPatch,
    PairDetail,
    PairError,
    PairIn,
    PairingOut,
    PairOut,
    PairPatch,
    PairsCreated,
    PixelOut,
    ProposalOut,
)
from ..security import CurrentUser, Db
from ..storage import (
    Kind,
    auto_contrast,
    delete_tree,
    load_for_pair,
    open_plane,
    pair_dir,
    render,
    save_plane,
)
from .files import file_out, remove_file
from .projects import pair_out

router = APIRouter(tags=["paires"])


def _condition(db: Session, project: Project, user: User, name: str) -> Condition:
    found = db.scalar(select(Condition).where(Condition.project_id == project.id, Condition.name == name))
    if found is None:
        found = Condition(owner_id=user.id, project_id=project.id, name=name)
        db.add(found)
        db.flush()
    return found


@router.get("/projects/{project_id}/pairing")
def pairing(project_id: uuid.UUID, db: Db, user: CurrentUser) -> PairingOut:
    """Images pas encore utilisées, et paires proposées. Rien n'est créé sans confirmation."""
    project = owned(db, Project, project_id, user)
    used = {
        id_
        for row in db.execute(
            select(Pair.gris_file_id, Pair.fluo_file_id).where(Pair.project_id == project.id)
        )
        for id_ in row
    }
    query = select(ImageFile).where(ImageFile.project_id == project.id, ImageFile.status == "ready")
    files = [f for f in db.scalars(query.order_by(ImageFile.name)) if f.id not in used]
    candidates = []
    for file in files:
        taken = file.info.get("acquired_at")
        when = datetime.fromisoformat(taken) if taken else None
        candidates.append(Candidate(str(file.id), file.name, cast(Role, file.role), when))
    proposals, _ = propose_pairs(candidates)
    return PairingOut(
        files=[file_out(f) for f in files],
        proposals=[
            ProposalOut(
                name=p.name,
                gris_file_id=uuid.UUID(p.gris_id),
                fluo_file_id=uuid.UUID(p.fluo_id),
                reason=p.reason,
            )
            for p in proposals
        ],
    )


@router.post("/projects/{project_id}/pairs", status_code=201)
def create_pairs(project_id: uuid.UUID, body: list[PairIn], db: Db, user: CurrentUser) -> PairsCreated:
    project = owned(db, Project, project_id, user)
    created, errors = 0, []
    for item in body:
        gris_file = owned(db, ImageFile, item.gris_file_id, user)
        fluo_file = owned(db, ImageFile, item.fluo_file_id, user)
        if {gris_file.project_id, fluo_file.project_id} != {project.id}:
            raise HTTPException(404, "Introuvable.")
        if gris_file.id == fluo_file.id and item.gris_channel == item.fluo_channel:
            errors.append(PairError(name=item.name, message="Le gris et la fluo doivent être différents."))
            continue
        try:
            gris = load_for_pair(gris_file, "gris", item.gris_channel)
            fluo = load_for_pair(fluo_file, "fluo", item.fluo_channel)
            gris.info.path = gris.info.path.with_name(gris_file.name)  # noms lisibles dans les messages
            fluo.info.path = fluo.info.path.with_name(fluo_file.name)
            check_pair(gris, fluo)
        except FluoCountError as error:
            message = str(error).replace(f"{gris_file.id}", gris_file.name)
            errors.append(PairError(name=item.name, message=message))
            continue
        pair = Pair(
            id=uuid.uuid4(), owner_id=user.id, project_id=project.id, name=item.name,
            condition_id=_condition(db, project, user, item.condition).id,
            gris_file_id=gris_file.id, fluo_file_id=fluo_file.id,
            gris_channel=item.gris_channel, fluo_channel=item.fluo_channel,
            width=gris.data.shape[1], height=gris.data.shape[0],
        )  # fmt: skip
        save_plane(pair, "gris", gris)
        save_plane(pair, "fluo", fluo)
        db.add(pair)
        db.commit()
        created += 1
    return PairsCreated(created=created, errors=errors)


def _summary(db: Session, pair: Pair) -> tuple[PairOut, Project]:
    project = db.get_one(Project, pair.project_id)
    params = ProjectParams.model_validate(project.params)
    return pair_out(pair, count_pairs(db, [pair], params)[pair.id], params), project


@router.get("/pairs/{pair_id}")
def get_pair(pair_id: uuid.UUID, db: Db, user: CurrentUser) -> PairDetail:
    pair = owned(db, Pair, pair_id, user)
    summary, project = _summary(db, pair)
    kinds: tuple[Kind, ...] = ("gris", "fluo")
    planes = {kind: open_plane(pair, kind) for kind in kinds}
    return PairDetail(
        **summary.model_dump(),
        project_id=project.id,
        cells=[
            CellOut.model_validate(c)
            for c in db.scalars(select(Cell).where(Cell.pair_id == pair.id).order_by(Cell.label))
        ],
        excluded_contours=pair.result.get("excluded_contours", []),
        green_spots=pair.result.get("green_spots", []),
        shift=pair.result.get("shift"),
        contrast={k: auto_contrast(p, k) for k, p in planes.items()},
        ranges={k: (float(p.min()), float(p.max())) for k, p in planes.items()},
    )


@router.patch("/pairs/{pair_id}")
def update_pair(pair_id: uuid.UUID, body: PairPatch, db: Db, user: CurrentUser) -> PairOut:
    pair = owned(db, Pair, pair_id, user)
    if body.name is not None:
        pair.name = body.name
    if body.condition is not None:
        pair.condition_id = _condition(db, db.get_one(Project, pair.project_id), user, body.condition).id
    db.commit()
    return _summary(db, pair)[0]


@router.delete("/pairs/{pair_id}", status_code=204)
def delete_pair(pair_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    """Supprime la paire et ses images, sauf une image encore utilisée par une autre paire."""
    pair = owned(db, Pair, pair_id, user, lock=True)
    refuse_if_running(db, pair.project_id)
    delete_tree(pair_dir(pair))
    file_ids = {pair.gris_file_id, pair.fluo_file_id}
    db.delete(pair)
    db.flush()
    for file_id in file_ids:
        in_use = select(Pair.id).where(or_(Pair.gris_file_id == file_id, Pair.fluo_file_id == file_id))
        if db.scalar(in_use.limit(1)) is None:
            file = db.get_one(ImageFile, file_id)
            remove_file(file)
            db.delete(file)
    db.commit()


@router.get("/pairs/{pair_id}/image/{kind}")
def pair_image(
    pair_id: uuid.UUID,
    kind: Literal["gris", "fluo"],
    db: Db,
    user: CurrentUser,
    lo: Annotated[float | None, Query()] = None,
    hi: Annotated[float | None, Query()] = None,
) -> Response:
    """Rendu 8 bits pour l'écran, avec le contraste demandé. N'a aucun effet sur les mesures."""
    plane = open_plane(owned(db, Pair, pair_id, user), kind)
    low, high = auto_contrast(plane, kind)
    content = render(plane, low if lo is None else lo, high if hi is None else hi, kind)
    return Response(content, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/pairs/{pair_id}/pixel")
def pixel(pair_id: uuid.UUID, x: int, y: int, db: Db, user: CurrentUser) -> PixelOut:
    """Valeurs brutes sous le curseur, en tenant compte du décalage entre les deux images."""
    pair = owned(db, Pair, pair_id, user)
    if not (0 <= x < pair.width and 0 <= y < pair.height):
        raise HTTPException(422, "Hors de l'image.")
    shift = pair.result.get("shift") or {"dy": 0, "dx": 0}
    fy, fx = y + shift["dy"], x + shift["dx"]
    inside = 0 <= fx < pair.width and 0 <= fy < pair.height
    return PixelOut(
        gris=float(open_plane(pair, "gris")[y, x]),
        fluo=float(open_plane(pair, "fluo")[fy, fx]) if inside else None,
    )


@router.patch("/pairs/{pair_id}/cells/{label}")
def correct_cell(pair_id: uuid.UUID, label: int, body: CellPatch, db: Db, user: CurrentUser) -> PairOut:
    pair = owned(db, Pair, pair_id, user)
    cell = db.get(Cell, (pair.id, label))
    if cell is None:
        raise HTTPException(404, "Introuvable.")
    cell.manual_state = body.manual_state
    db.commit()
    return _summary(db, pair)[0]


@router.post("/pairs/{pair_id}/cells", status_code=201)
def add_cell(pair_id: uuid.UUID, body: CellIn, db: Db, user: CurrentUser) -> CellOut:
    """Ajoute à la main une cellule que l'analyse a manquée ou écartée."""
    pair = owned(db, Pair, pair_id, user, lock=True)
    refuse_if_running(db, pair.project_id)
    if pair.analyzed_params is None:
        raise HTTPException(409, "Lancez d'abord l'analyse de cette paire.")
    existing = list(db.scalars(select(Cell).where(Cell.pair_id == pair.id)))
    if any(contains(c.contour, body.x, body.y) for c in existing):
        raise HTTPException(409, "Il y a déjà une cellule à cet endroit.")
    label = max((c.label for c in existing), default=0) + 1
    cell = measure_shape(pair, shape_at(pair, body.x, body.y, body.diameter), label)
    if cell is None:
        raise HTTPException(422, "Impossible de mesurer une cellule ici : trop près du bord de l'image.")
    db.add(cell)
    db.commit()
    return CellOut.model_validate(cell)


@router.delete("/pairs/{pair_id}/cells/{label}", status_code=204)
def remove_added_cell(pair_id: uuid.UUID, label: int, db: Db, user: CurrentUser) -> None:
    pair = owned(db, Pair, pair_id, user)
    cell = db.get(Cell, (pair.id, label))
    if cell is None or not cell.added:
        raise HTTPException(404, "Introuvable.")
    db.delete(cell)
    db.commit()
