"""Images annotées à télécharger : la superposition et les contours de la visionneuse, avec leur légende."""

from __future__ import annotations

import io
import math
import re
import uuid
import zipfile
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

import numpy as np
import numpy.typing as npt
from fluocount.pipeline.register import common_field
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select

from .db import session_factory
from .models import Cell, Pair, Project
from .params import ProjectParams
from .results import Counts, cell_state, count_pairs
from .storage import MAX_PREVIEW_PX, auto_contrast, open_plane

# Les mêmes couleurs que dans la visionneuse (web/components/Viewer.tsx).
COLORS = {"pos": "#3cff3c", "neg": "#ff5a4f", "deleted": "#a3aaa7", None: "#f5d76e"}
EXCLUDED, SPOT = "#a3aaa7", "#ffd24a"
FLUO_OPACITY = 0.7
NIGHT, WHITE, SOFT = "#0d1210", "#ffffff", "#9fb0a9"
SMOOTH_MAX_PX = 8_000_000  # au-delà, des traits lissés demanderaient trop de mémoire

Points = npt.NDArray[np.float64]


def _font(size: int) -> Any:
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:  # hors de l'image Docker : lisible, mais sans les accents
        return ImageFont.load_default(size)


def _superposition(pair: Pair, step: int) -> Image.Image:
    gris, fluo = open_plane(pair, "gris"), open_plane(pair, "fluo")

    def grey(plane: npt.NDArray[Any], kind: Any) -> npt.NDArray[np.float32]:
        low, high = auto_contrast(plane, kind)
        view = np.asarray(plane, dtype=np.float32)
        return np.asarray(np.clip((view - low) / (high - low), 0, 1) * 255, dtype=np.float32)

    rgb = np.repeat(grey(gris, "gris")[..., np.newaxis], 3, axis=2)
    shift = pair.result.get("shift") or {"dy": 0, "dx": 0}
    here, there = common_field(gris.shape, shift["dy"], shift["dx"])
    rgb[..., 1][here] += FLUO_OPACITY * grey(fluo, "fluo")[there]
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)[::step, ::step])


def _dashes(points: Points, length: float) -> Iterator[Points]:
    """Découpe un contour fermé en traits de `length`, séparés par des vides égaux."""
    steps = np.hypot(*np.diff(points, axis=0).T)
    along = np.concatenate([[0.0], np.cumsum(steps)])

    def at(positions: npt.NDArray[np.float64]) -> Points:
        return np.stack([np.interp(positions, along, points[:, axis]) for axis in (0, 1)], axis=1)

    for start in np.arange(0, along[-1], 2 * length):
        end = min(start + length, along[-1])
        inside = along[(along > start) & (along < end)]
        yield at(np.concatenate([[start], inside, [end]]))


class _Pen:
    def __init__(self, size: tuple[int, int], step: int) -> None:
        self.size = size
        self.zoom = 2 if size[0] * size[1] <= SMOOTH_MAX_PX else 1  # dessiné en double puis réduit : lissé
        self.scale = self.zoom / step
        self.width = self.zoom * max(1.6, max(size) / 720)
        self.layer = Image.new("RGBA", (size[0] * self.zoom, size[1] * self.zoom), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.layer)

    def contour(
        self, contour: Sequence[Sequence[float]], color: str, dashed: bool = False, strong: bool = False
    ) -> None:
        points = (np.asarray([*contour, contour[0]], dtype=np.float64) + 0.5) * self.scale
        width = self.width * (1.8 if strong else 1)
        if dashed:
            for dash in _dashes(points, 4 * self.width):
                self._line(dash, color, width)
        else:
            # Liseré sombre : un contour vert se perdrait sur une cellule verte.
            self._line(points, "#000000a0", width + 1.5 * self.zoom)
            self._line(points, color, width)

    def _line(self, points: Points, color: str, width: float) -> None:
        self.draw.line([(x, y) for x, y in points], fill=color, width=round(width), joint="curve")

    def put_on(self, image: Image.Image) -> None:
        layer = self.layer if self.zoom == 1 else self.layer.reduce(self.zoom)
        image.paste(layer, (0, 0), layer)


def _pending_spots(pair: Pair, cells: Sequence[Cell]) -> Iterator[Any]:
    """Taches vertes qu'aucune cellule n'occupe, comme dans la visionneuse."""
    for spot in pair.result.get("green_spots", []):
        xs, ys = zip(*spot, strict=True)
        if not any(min(xs) <= c.centroid_x <= max(xs) and min(ys) <= c.centroid_y <= max(ys) for c in cells):
            yield spot


def annotated(pair: Pair, condition: str, cells: Sequence[Cell], counts: Counts) -> bytes:
    step = max(1, -(-max(pair.width, pair.height) // MAX_PREVIEW_PX))
    image = _superposition(pair, step)
    pen = _Pen(image.size, step)
    legend: list[tuple[str, str, bool, bool]] = []

    def entry(label: str, color: str, dashed: bool = False, strong: bool = False) -> None:
        if (label, color, dashed, strong) not in legend:
            legend.append((label, color, dashed, strong))

    entry("Positive", COLORS["pos"])
    entry("Négative", COLORS["neg"])
    for contour in pair.result.get("excluded_contours", []):
        pen.contour(contour, EXCLUDED, dashed=True)
        entry("Non comptée", EXCLUDED, dashed=True)
    drawn = [(cell, cell_state(cell.manual_state, cell.core_fluo, counts.threshold)) for cell in cells]
    # Les positives en dernier : leur contour reste visible contre une voisine négative.
    for cell, state in sorted(drawn, key=lambda d: d[1] == "pos"):
        deleted = state == "deleted"
        by_hand = not deleted and (cell.manual_state is not None or cell.added)
        pen.contour(cell.contour, COLORS[state], dashed=deleted, strong=by_hand)
        if deleted:
            entry("Non comptée", EXCLUDED, dashed=True)
        if state is None:
            entry("Sans seuil", COLORS[None])
        if by_hand:
            entry("Trait épais : à la main", WHITE, strong=True)
    for spot in _pending_spots(pair, cells):
        pen.contour(spot, SPOT, dashed=True, strong=True)
        entry("Tache verte hors cellule", SPOT, dashed=True)
    pen.put_on(image)
    buffer = io.BytesIO()
    _with_caption(image, f"{condition} – {pair.name}", _result(counts), legend).save(
        buffer, "PNG", compress_level=4
    )
    return buffer.getvalue()


def _result(counts: Counts) -> str:
    if counts.pct is None:
        return f"{counts.total or 0} cellules, pourcentage non calculé"
    return f"{counts.pct:.1f} % : {counts.positives} positives sur {counts.total} cellules".replace(".", ",")


def _with_caption(
    image: Image.Image, title: str, result: str, legend: Sequence[tuple[str, str, bool, bool]]
) -> Image.Image:
    """Ajoute une bande sous l'image, sans rien recouvrir : elle se retire en rognant."""
    size = max(11, round(image.width / 72))
    font, pad, line = _font(size), size, round(size * 1.7)
    while font.getlength(title) > image.width - 2 * pad and len(title) > 1:
        title = title.rstrip("…")[:-1] + "…"

    # La légende passe à la ligne si l'image est étroite.
    dash, rows, x = 2 * size, 1, pad
    places = []
    for label, *_ in legend:
        wide = dash + size // 2 + font.getlength(label) + 1.5 * size
        if x > pad and x + wide - 1.5 * size > image.width - pad:
            rows, x = rows + 1, pad
        places.append((x, rows))
        x = math.ceil(x + wide)

    result_image = Image.new("RGB", (image.width, image.height + pad + (2 + rows) * line + pad // 2), NIGHT)
    result_image.paste(image, (0, 0))
    draw = ImageDraw.Draw(result_image)
    top = image.height + pad
    draw.text((pad, top), title, font=font, fill=WHITE)
    draw.text((pad, top + line), result, font=font, fill=WHITE)
    for (label, color, dashed, strong), (x, row) in zip(legend, places, strict=True):
        y = top + (1 + row) * line
        middle, width = y + size * 0.6, max(2, size // 7) * (2 if strong else 1)
        pieces = [(0, dash)] if not dashed else [(0, dash * 0.4), (dash * 0.6, dash)]
        for start, end in pieces:
            draw.line([(x + start, middle), (x + end, middle)], fill=color, width=width)
        draw.text((x + dash + size // 2, y), label, font=font, fill=SOFT)
    return result_image


def safe_name(text: str) -> str:
    """Sans les caractères interdits dans un nom de fichier sous Windows."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", text).strip(" .-")[:120].rstrip(" .") or "Sans nom"


class _Sink(io.RawIOBase):
    """Sortie non repositionnable : ZipFile y écrit, on envoie au fur et à mesure."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self.parts.append(bytes(data))
        return len(data)

    def take(self) -> bytes:
        data = b"".join(self.parts)
        self.parts.clear()
        return data


def stream_zip(entries: Iterable[tuple[str, str, uuid.UUID]]) -> Iterator[bytes]:
    """`entries` : (dossier, condition, paire). Une image à la fois, sans fichier temporaire."""
    sink, used = _Sink(), set()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as archive:  # un PNG est déjà compressé
        for folder, condition, pair_id in entries:
            with session_factory()() as db:
                pair = db.get(Pair, pair_id)
                if pair is None or pair.analyzed_params is None:
                    continue  # supprimée pendant le téléchargement
                params = ProjectParams.model_validate(db.get_one(Project, pair.project_id).params)
                counts = count_pairs(db, [pair], params)[pair.id]
                cells = db.scalars(select(Cell).where(Cell.pair_id == pair.id)).all()
                content = annotated(pair, condition, cells, counts)
                base = f"{folder}{safe_name(condition)}/{safe_name(pair.name)}"
            name, number = base, 1
            while name.casefold() in used:
                number += 1
                name = f"{base} ({number})"
            used.add(name.casefold())
            archive.writestr(f"{name}.png", content)
            yield sink.take()
    yield sink.take()
