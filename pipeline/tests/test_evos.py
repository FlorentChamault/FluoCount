"""Exports EVOS : RGB 8 bits, barre d'échelle blanche incrustée, métadonnées en texte libre."""

from pathlib import Path

import numpy as np
import pytest
import tifffile
from conftest import make_field

from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.load import inspect_file, load_image
from fluocount.pipeline.run import analyze_pair


def describe(objective: str, cube: str) -> str:
    return (
        f'Comment="essai" ObjectiveLens="{objective}" FilterCube="{cube}" LightingSetting="10%" '
        'ExposureUs="30000" CaptureSoftware="EVOS Software"'
    )


def add_bar(rgb: np.ndarray) -> None:
    rgb[350:356, 250:390] = 255
    for x in range(300, 340, 8):  # légende
        rgb[362:370, x : x + 4] = 255


def evos_pair(folder: Path, gris_objective: str = "10x", shift: tuple[int, int] = (0, 0)):
    field = make_field(n_positive=14, shift=shift)
    grey = (field.gris / 16).clip(0, 254).astype(np.uint8)
    gris = np.repeat(grey[..., None], 3, axis=2)
    signal = (field.fluo / 16).clip(0, 254).astype(np.uint8)
    fluo = np.stack([np.zeros_like(signal), signal, signal // 4], axis=2)
    for name, rgb, objective, cube in (
        ("g", gris, gris_objective, "TRANSMITTED"),
        ("f", fluo, "10x", "GFP"),
    ):
        add_bar(rgb)
        tifffile.imwrite(
            folder / f"{name}.tif",
            rgb,
            photometric="rgb",
            description=describe(objective, cube),
            metadata=None,
        )
    return field, load_image(folder / "g.tif", "gris"), load_image(folder / "f.tif", "fluo")


def test_metadonnees_et_canal(tmp_path):
    _, _, fluo = evos_pair(tmp_path)
    meta = fluo.info.metadata
    assert fluo.channel == 1  # vert, malgré la barre blanche qui sature les trois canaux
    assert (meta.objective, meta.lighting, meta.exposure(1), meta.channel_name(1)) == (
        "10x",
        "10%",
        30,
        "GFP",
    )
    info, _ = inspect_file(tmp_path / "f.tif")
    assert info.scale_bar is not None and info.scale_bar.length_px == 140
    rows, columns = info.scale_bar.region
    assert rows.start < 350 and rows.stop > 370 and columns.start < 250 and columns.stop > 390


@pytest.mark.parametrize("shift", [(0, 0), (9, -7)])
def test_la_barre_ne_fausse_rien(tmp_path, segmenter, shift):
    _, gris, fluo = evos_pair(tmp_path, shift=shift)
    result = analyze_pair(gris, fluo, segmenter)
    # La barre, fixe dans les deux images, ne doit pas faire croire à un décalage nul.
    assert np.abs(np.subtract((result.registration.dy, result.registration.dx), shift)).max() <= 1
    ignored = fluo.ignored
    assert ignored is not None and not (gris.ignored & (result.labels > 0)).any()
    assert result.total + result.excluded["sous_echelle"] == 20
    assert result.saturation == 0
    for cell in result.cells:
        assert (cell.mean_fluo > 60) == (cell.auto_state == "pos")


def test_objectifs_differents_refuses(tmp_path, segmenter):
    _, gris, fluo = evos_pair(tmp_path, gris_objective="4x")
    with pytest.raises(FluoCountError, match=r"4x.*10x"):
        analyze_pair(gris, fluo, segmenter)


def test_pas_de_fausse_barre(tmp_path):
    """Des cellules saturées, ou une bande blanche irrégulière, ne sont pas une échelle."""
    data = np.zeros((300, 400), np.uint8)
    data[50:80, 50:80] = 255
    data[200:206, 100:200] = np.random.default_rng(0).choice([200, 255], (6, 100))
    tifffile.imwrite(tmp_path / "a.tif", data)
    assert inspect_file(tmp_path / "a.tif")[0].scale_bar is None


def test_images_inversees_refusees(tmp_path, segmenter):
    """Cas réel : le fichier nommé « uv7 » était l'image en phase, et « 7 » la GFP."""
    evos_pair(tmp_path)
    gris, fluo = load_image(tmp_path / "f.tif", "gris"), load_image(tmp_path / "g.tif", "fluo")
    with pytest.raises(FluoCountError, match="inversées"):
        analyze_pair(gris, fluo, segmenter)
    with pytest.raises(FluoCountError, match="pas une image fluo"):
        analyze_pair(load_image(tmp_path / "g.tif", "gris"), fluo, segmenter)
