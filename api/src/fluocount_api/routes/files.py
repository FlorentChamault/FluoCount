"""Envoi des images par morceaux, avec reprise : on renvoie à partir de l'octet `received`."""

import io
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, Response
from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.load import COMPRESSED_SUFFIXES, TIFF_SUFFIXES, VENDOR_SUFFIXES, inspect_file
from fluocount.pipeline.pairing import guess_role
from PIL import Image
from sqlalchemy import or_, select

from ..access import owned
from ..config import get_settings
from ..models import ImageFile, Pair, Project
from ..schemas import FileIn, FileOut, FilePatch
from ..security import CurrentUser, Db
from ..storage import auto_contrast, file_path, render, used_bytes

router = APIRouter(tags=["images"])
THUMB_PX = 480


def _thumb_path(file: ImageFile) -> Path:
    return file_path(file).with_suffix(".thumb.png")


def file_out(file: ImageFile) -> FileOut:
    path = file_path(file)
    return FileOut(
        id=file.id, name=file.name, size=file.size, status=file.status, role=file.role,
        role_source=file.role_source, info=file.info, chunk_size=get_settings().chunk_mb * 2**20,
        received=path.stat().st_size if path.exists() else 0,
    )  # fmt: skip


@router.post("/projects/{project_id}/files", status_code=201)
def start_upload(project_id: uuid.UUID, body: FileIn, db: Db, user: CurrentUser) -> FileOut:
    project = owned(db, Project, project_id, user)
    settings = get_settings()
    name = Path(body.name.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix in VENDOR_SUFFIXES:
        raise HTTPException(
            422, f"« {name} » est un fichier {VENDOR_SUFFIXES[suffix]} : exportez-le d'abord en TIFF."
        )
    if suffix not in TIFF_SUFFIXES | COMPRESSED_SUFFIXES:
        raise HTTPException(422, f"« {name} » n'est pas une image acceptée (TIFF, PNG ou JPEG).")
    if body.size > settings.max_file_mb * 2**20:
        raise HTTPException(413, f"« {name} » dépasse la limite de {settings.max_file_mb} Mo.")
    same = db.scalar(
        select(ImageFile).where(
            ImageFile.project_id == project.id, ImageFile.name == name, ImageFile.size == body.size
        )
    )
    if same is not None:  # reprise d'un envoi interrompu, ou image déjà là
        return file_out(same)
    projects = list(db.scalars(select(Project.id).where(Project.owner_id == user.id)))
    if used_bytes(projects) + body.size > settings.user_quota_gb * 2**30:
        raise HTTPException(413, f"Espace de stockage plein ({settings.user_quota_gb} Go).")
    file = ImageFile(owner_id=user.id, project_id=project.id, name=name, size=body.size)
    db.add(file)
    db.commit()
    return file_out(file)


@router.put("/files/{file_id}/content")
def upload_chunk(
    file_id: uuid.UUID,
    offset: Annotated[int, Query(ge=0)],
    chunk: Annotated[bytes, Body(media_type="application/octet-stream")],
    db: Db,
    user: CurrentUser,
) -> FileOut:
    file = owned(db, ImageFile, file_id, user, lock=True)
    path = file_path(file)
    path.parent.mkdir(parents=True, exist_ok=True)
    received = path.stat().st_size if path.exists() else 0
    if file.status != "uploading" or offset != received:
        raise HTTPException(409, {"message": "Reprise nécessaire.", "received": received})
    if received + len(chunk) > file.size:
        raise HTTPException(422, "Le fichier envoyé est plus gros qu'annoncé.")
    with path.open("ab") as target:
        target.write(chunk)
    if received + len(chunk) == file.size:
        _finalise(db, file)
    db.commit()
    return file_out(file)


def _finalise(db: Db, file: ImageFile) -> None:
    """Ouvre vraiment l'image : c'est le seul contrôle de type qui compte."""
    path = file_path(file)
    try:
        info, stack = inspect_file(path)
    except FluoCountError as error:
        path.unlink(missing_ok=True)
        message = str(error).replace(path.name, file.name)
        db.delete(file)
        db.commit()
        raise HTTPException(422, message) from error
    meta = info.metadata
    info.path = Path(file.name)  # le nom d'origine aide à deviner le rôle
    file.role, file.role_source = guess_role(info, stack)
    file.status = "ready"
    file.info = {
        "format": info.format,
        "width": info.width,
        "height": info.height,
        "n_channels": 1 if info.is_rgb else info.n_channels,
        "channel_names": [] if info.is_rgb else meta.channel_names,
        "n_z": info.n_z,
        "bits": info.depth.bits,
        "pixel_um": meta.pixel_um,
        "objective": meta.objective,
        "lighting": meta.lighting,
        "exposure_ms": next((e for e in meta.exposures_ms if e is not None), None),
        "acquired_at": meta.acquired_at.isoformat() if meta.acquired_at else None,
        "scale_bar_px": info.scale_bar.length_px if info.scale_bar else None,
    }
    plane = stack[0].max(axis=0)[info.n_z // 2]
    preview = Image.open(io.BytesIO(render(plane, *auto_contrast(plane, "gris"), "gris")))
    preview.thumbnail((THUMB_PX, THUMB_PX))
    preview.save(_thumb_path(file))


@router.get("/files/{file_id}/thumb")
def thumbnail(file_id: uuid.UUID, db: Db, user: CurrentUser) -> Response:
    path = _thumb_path(owned(db, ImageFile, file_id, user))
    if not path.exists():
        raise HTTPException(404, "Aperçu indisponible.")
    return Response(
        path.read_bytes(), media_type="image/png", headers={"Cache-Control": "private, max-age=86400"}
    )


@router.patch("/files/{file_id}")
def set_role(file_id: uuid.UUID, body: FilePatch, db: Db, user: CurrentUser) -> FileOut:
    file = owned(db, ImageFile, file_id, user)
    file.role, file.role_source = body.role, "utilisateur"
    db.commit()
    return file_out(file)


@router.delete("/files/{file_id}", status_code=204)
def delete_file(file_id: uuid.UUID, db: Db, user: CurrentUser) -> None:
    file = owned(db, ImageFile, file_id, user, lock=True)
    if db.scalar(
        select(Pair.id).where(or_(Pair.gris_file_id == file.id, Pair.fluo_file_id == file.id)).limit(1)
    ):
        raise HTTPException(409, "Cette image appartient à une paire : supprimez la paire.")
    remove_file(file)
    db.delete(file)
    db.commit()


def remove_file(file: ImageFile) -> None:
    file_path(file).unlink(missing_ok=True)
    _thumb_path(file).unlink(missing_ok=True)
