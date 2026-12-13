import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from conftest import BACKGROUND, Field, make_field
from scipy import ndimage
from skimage.draw import disk

from fluocount.pipeline.classify import ThresholdParams, classify
from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.load import load_image
from fluocount.pipeline.measure import contour_mask, measure_cells
from fluocount.pipeline.overlay import render_overlay
from fluocount.pipeline.qc import sharpness
from fluocount.pipeline.register import common_field, estimate_shift
from fluocount.pipeline.run import AnalysisParams, PairResult, analyze_pair, result_to_dict
from fluocount.pipeline.segment import CellposeSegmenter, SegmentParams, filter_labels


def load_pair(field: Field, folder: Path):
    tifffile.imwrite(folder / "g.tif", field.gris)
    tifffile.imwrite(folder / "f.tif", field.fluo)
    return load_image(folder / "g.tif", "gris"), load_image(folder / "f.tif", "fluo")


def codes(result: PairResult) -> set[str]:
    return {w.code for w in result.warnings}


@pytest.mark.parametrize("shift", [(0, 0), (7, -12), (-20, 5)])
def test_comptage_pourcentage_et_recalage(tmp_path, segmenter, shift):
    field = make_field(shift=shift, n_positive=12)
    result = analyze_pair(*load_pair(field, tmp_path), segmenter)
    found = (result.registration.dy, result.registration.dx)
    assert np.abs(np.subtract(found, shift)).max() <= 1
    assert (result.total, result.positives) == (20, 12)
    assert result.pct_positives == 60
    assert result.background == pytest.approx(BACKGROUND, rel=0.03)
    assert "fluo_hors_cellules" not in codes(result)


def test_temoin_sans_positive(tmp_path, segmenter):
    result = analyze_pair(*load_pair(make_field(n_positive=0), tmp_path), segmenter)
    assert (result.total, result.positives, result.pct_positives) == (20, 0, 0)
    assert (result.registration.dy, result.registration.dx) == (0, 0)


def test_bruit_seul_ne_donne_aucun_decalage():
    field = make_field()
    noise = np.random.default_rng(3).normal(200, 10, field.gris.shape).astype(np.uint16)
    assert estimate_shift(field.gris, noise) is None


def test_decalage_trop_grand(tmp_path, segmenter):
    field = make_field(shift=(20, 0), n_positive=20)
    result = analyze_pair(*load_pair(field, tmp_path), segmenter, AnalysisParams(max_shift_px=10))
    assert result.registration.status == "trop_grand"
    assert "paire_mal_appariee" in codes(result)


def test_mauvaise_paire_signalee(tmp_path, segmenter):
    a, b = make_field(seed=1), make_field(seed=7, n_positive=15)
    a.fluo = b.fluo
    assert "fluo_hors_cellules" in codes(analyze_pair(*load_pair(a, tmp_path), segmenter))


def test_mesures_exactes_sur_valeurs_brutes(tmp_path, segmenter):
    field = make_field(shift=(6, -9), n_positive=12)
    gris, fluo = load_pair(field, tmp_path)
    result = analyze_pair(gris, fluo, segmenter, AnalysisParams(pixel_um=0.5))
    cell = result.cells[3]
    dy, dx = result.registration.dy, result.registration.dx
    ys, xs = np.nonzero(result.labels == cell.label)
    raw = field.fluo[ys + dy, xs + dx].astype(float)
    assert cell.mean_fluo == pytest.approx(raw.mean())
    assert cell.p90_fluo == pytest.approx(np.percentile(raw, 90))
    assert cell.integrated_fluo == pytest.approx(raw.sum() - result.background * len(raw))
    assert (cell.area_px, cell.area_um2) == (len(raw), pytest.approx(len(raw) * 0.25))
    np.testing.assert_array_equal(fluo.data, field.fluo)  # l'original est intact


def test_cellules_du_bord():
    labels = np.zeros((50, 50), np.int32)
    labels[0:6, 10:20], labels[20:30, 20:30], labels[40:42, 40:42] = 1, 2, 3
    everything = (slice(0, 50), slice(0, 50))
    kept = filter_labels(labels, everything, 10, None, True)
    assert (kept.labels.max(), kept.n_border, kept.n_too_small) == (1, 1, 1)
    assert filter_labels(labels, everything, 0, None, False).labels.max() == 3
    # Avec un décalage, une cellule coupée par la limite du champ commun est écartée aussi.
    gris_field, _ = common_field((50, 50), 0, 25)
    assert filter_labels(labels, gris_field, 0, None, True).n_border == 3


def test_poussieres_ecartees_si_diametre_connu():
    params = AnalysisParams(segment=SegmentParams(diameter=30))
    assert params.effective_area_min == 21
    assert AnalysisParams(area_min=0, segment=SegmentParams(diameter=30)).effective_area_min == 0


def test_methodes_de_seuil():
    means = [100.0, 110.0, 120.0, 900.0, 1000.0]
    assert classify(means, 100, ThresholdParams()).positive == [False, False, False, True, True]
    assert classify(means, 100, ThresholdParams("absolu", value=950)).positive == [False] * 4 + [True]
    otsu = classify(means, 100, ThresholdParams("otsu"))
    assert otsu.positive == [False, False, False, True, True]
    assert not otsu.warnings


def test_fond_nul_ne_donne_pas_un_faux_pourcentage():
    result = classify([5.0, 80.0], 0, ThresholdParams())
    assert result.positive is None
    assert [w.code for w in result.warnings] == ["fond_nul"]


def test_otsu_sur_un_temoin_est_signale():
    means = list(np.random.default_rng(0).normal(240, 10, 40))
    assert [w.code for w in classify(means, 200, ThresholdParams("otsu")).warnings] == ["otsu_peu_separe"]


def test_saturation_12_bits(tmp_path, segmenter):
    field = make_field(n_positive=10, positive=6000)
    field.fluo = field.fluo.clip(max=4095)
    result = analyze_pair(*load_pair(field, tmp_path), segmenter)
    assert result.saturation is not None and result.saturation > 0.01
    assert "fluo_saturee" in codes(result)


def test_nettete_independante_de_l_exposition():
    from scipy.ndimage import gaussian_filter

    image = make_field().gris.astype(float)
    assert sharpness(image * 10) == pytest.approx(sharpness(image), rel=1e-3)
    assert sharpness(gaussian_filter(image, 4)) < sharpness(image) / 5


def test_aucune_cellule(tmp_path):
    class Empty:
        name = "vide"

        def __call__(self, image, params):
            return np.zeros(image.shape, np.int32)

    gris, fluo = load_pair(make_field(), tmp_path)
    result = analyze_pair(gris, fluo, Empty())
    assert (result.total, result.pct_positives) == (0, None)
    assert "peu_de_cellules" in codes(result)
    render_overlay(gris, fluo, result)


def test_tailles_differentes(tmp_path, segmenter):
    field = make_field()
    field.fluo = field.fluo[:-10]
    with pytest.raises(FluoCountError, match="même taille"):
        analyze_pair(*load_pair(field, tmp_path), segmenter)


def test_export_json_et_superposition(tmp_path, segmenter):
    gris, fluo = load_pair(make_field(), tmp_path)
    params = AnalysisParams()
    result = analyze_pair(gris, fluo, segmenter, params)
    document = json.loads(json.dumps(result_to_dict(gris, fluo, result, params, "test")))
    assert document["pct_positives"] == 40
    assert len(document["cellules"]) == 20
    for cell in document["cellules"]:
        xs, ys = zip(*cell["contour"], strict=True)
        assert min(xs) < cell["centroid_x"] < max(xs) and min(ys) < cell["centroid_y"] < max(ys)
    assert render_overlay(gris, fluo, result).size == (400, 400)


def test_poids_absents_aucun_telechargement(tmp_path):
    with pytest.raises(FluoCountError, match="introuvables"):
        CellposeSegmenter(str(tmp_path / "absent"))


def test_amas_de_cellules_oublie_signale(tmp_path, segmenter):
    """Des cellules négatives manquées ne laissent aucune trace en fluo : seul le gris les montre."""
    pair = load_pair(make_field(n_positive=12), tmp_path)

    class HalfBlind:
        name = "oublie la moitié"

        def __call__(self, image, params):
            labels = segmenter(image, params)
            labels[200:] = 0
            return labels

    assert "cellules_manquees" in codes(analyze_pair(*pair, HalfBlind()))
    assert "cellules_manquees" not in codes(analyze_pair(*pair, segmenter))


def test_eclairage_non_uniforme(tmp_path, segmenter):
    field = make_field()
    field.gris = (field.gris * np.linspace(0.3, 1.5, 400)).astype(np.uint16)
    pair = load_pair(field, tmp_path)
    assert analyze_pair(*pair, segmenter, AnalysisParams(segment=SegmentParams(diameter=30))).total == 20
    np.testing.assert_array_equal(pair[0].data, field.gris)


@pytest.mark.modele
def test_cellpose_reel(tmp_path):
    field = make_field(size=256, n_cells=9, n_positive=4)
    result = analyze_pair(*load_pair(field, tmp_path), CellposeSegmenter())
    assert (result.total, result.positives) == (9, 4)


def test_faible_distinguee_du_reflet_d_une_voisine():
    labels, fluo = np.zeros((120, 120), np.int32), np.full((120, 120), 100.0)
    labels[10:50, 10:50], labels[10:50, 50:90], labels[70:110, 10:50] = 1, 2, 3
    fluo[labels == 1] = 2000  # très brillante, et sa lumière déborde sur 2
    fluo[10:50, 50:54] = 900
    fluo[labels == 3] = 155  # faiblement fluorescente
    field = (slice(0, 120), slice(0, 120))
    _, halo, faint = measure_cells(labels, fluo, field, field, 100.0, None)
    assert halo.mean_fluo > faint.mean_fluo  # la moyenne complète se tromperait
    assert classify([halo.core_fluo, faint.core_fluo], 100, ThresholdParams()).positive == [False, True]


def test_tache_verte_isolee_signalee_sans_etre_comptee(tmp_path, segmenter):
    field = make_field(n_positive=5)
    free = ndimage.distance_transform_edt(ndimage.gaussian_filter(field.gris.astype(float), 2) < 1300)
    y, x = np.unravel_index(free[60:340, 60:340].argmax(), (280, 280))
    field.fluo[disk((y + 60, x + 60), 6)] = 3000
    result = analyze_pair(*load_pair(field, tmp_path), segmenter)
    assert (result.total, result.positives) == (20, 5)
    (spot,) = result.green_spots
    mask = contour_mask(spot, field.gris.shape)
    assert mask[y + 60, x + 60] and 100 < mask.sum() < 300
