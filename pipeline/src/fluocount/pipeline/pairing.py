"""Deviner le rôle de chaque image (gris ou fluo) et regrouper les images par paires."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from .load import ImageInfo

Role = Literal["gris", "fluo", "multi"]
GRIS_WORDS = ("gris", "bf", "phase", "trans", "brightfield", "dic")
FLUO_WORDS = ("fluo", "gfp", "uv", "rfp", "yfp", "fitc", "dapi", "mcherry")
MAX_GAP_S = 120


def guess_role(info: ImageInfo, stack: npt.NDArray[Any]) -> tuple[Role, str]:
    """Rôle et origine de la réponse : « microscope » (sûr), « nom » ou « aspect » (à vérifier).

    Le microscope prime sur le nom : sur de vraies images, un fichier nommé « uv » était la phase.
    """
    if info.metadata.is_transmitted is not None:
        return ("gris" if info.metadata.is_transmitted else "fluo"), "microscope"
    if info.n_channels > 1 and not info.is_rgb:
        return "multi", "structure"
    suffix = re.split(r"[\s_\-.]+", info.path.stem.lower())[-1].strip("0123456789")
    if suffix in GRIS_WORDS:
        return "gris", "nom"
    if suffix in FLUO_WORDS:
        return "fluo", "nom"
    # Une fluo est surtout du fond noir : sa médiane est très loin de ses pixels brillants.
    plane = stack[0].max(axis=0)[0] if info.is_rgb else stack[0, 0, 0]
    middle, high = (float(v) for v in np.percentile(plane, [50, 99.9]))
    return ("fluo" if middle < 0.25 * high else "gris"), "aspect"


def stem(name: str) -> str:
    return re.sub(r"\.(ome\.)?[a-z]{2,5}$", "", name, flags=re.IGNORECASE)


def name_key(name: str) -> str:
    """Nom débarrassé de ce qui distingue le gris de la fluo : identique pour les deux images."""
    words = "|".join(GRIS_WORDS + FLUO_WORDS)
    return re.sub(
        r"[\s_\-.]+", " ", re.sub(rf"(?<![a-z])(?:{words})(?![a-z])", " ", stem(name.lower()))
    ).strip()


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    role: Role
    acquired_at: datetime | None = None


@dataclass(frozen=True)
class Proposal:
    name: str
    gris_id: str
    fluo_id: str
    reason: str  # "nom", "heure" ou "fichier unique"


def propose_pairs(files: list[Candidate]) -> tuple[list[Proposal], list[str]]:
    """Paires proposées, puis identifiants des images restées seules."""
    proposals = [Proposal(stem(f.name), f.id, f.id, "fichier unique") for f in files if f.role == "multi"]
    groups: dict[str, dict[str, list[Candidate]]] = defaultdict(lambda: {"gris": [], "fluo": []})
    for file in files:
        if file.role != "multi":
            groups[name_key(file.name)][file.role].append(file)
    left: list[Candidate] = []
    for group in groups.values():
        if len(group["gris"]) == 1 and len(group["fluo"]) == 1:
            gris, fluo = group["gris"][0], group["fluo"][0]
            proposals.append(Proposal(stem(gris.name), gris.id, fluo.id, "nom"))
        else:
            left += group["gris"] + group["fluo"]

    # Reste : la fluo prise juste avant ou après, seulement si le choix est réciproque.
    def nearest(file: Candidate, role: str) -> Candidate | None:
        others = [o for o in left if o.role == role and o.acquired_at and file.acquired_at]
        gaps = sorted((abs((o.acquired_at - file.acquired_at).total_seconds()), o.id, o) for o in others)  # type: ignore[operator]
        if not gaps or gaps[0][0] > MAX_GAP_S or (len(gaps) > 1 and gaps[0][0] == gaps[1][0]):
            return None
        return gaps[0][2]

    matched: set[str] = set()
    for gris in [f for f in left if f.role == "gris"]:
        closest = nearest(gris, "fluo")
        if closest is not None and nearest(closest, "gris") == gris:
            proposals.append(Proposal(stem(gris.name), gris.id, closest.id, "heure"))
            matched |= {gris.id, closest.id}
    order = {f.id: i for i, f in enumerate(files)}
    proposals.sort(key=lambda p: order[p.gris_id])
    return proposals, [f.id for f in left if f.id not in matched]
