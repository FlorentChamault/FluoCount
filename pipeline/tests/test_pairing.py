from datetime import datetime, timedelta

import numpy as np
import pytest
import tifffile
from conftest import make_field

from fluocount.pipeline.load import inspect_file
from fluocount.pipeline.pairing import Candidate, guess_role, name_key, propose_pairs

T0 = datetime(2025, 1, 15, 10, 0)


def file(id_: str, name: str, role: str, seconds: int | None = None) -> Candidate:
    return Candidate(id_, name, role, T0 + timedelta(seconds=seconds) if seconds is not None else None)


def test_noms_irreguliers():
    """Trois façons différentes de nommer la fluo, dont une inversée (« uv7 » est la phase)."""
    prefix = "2025-01-15 GFP12 50 D+2 10x"
    files = [
        file("a", f"1_{prefix} 1.tif", "gris"), file("b", f"1_{prefix} 1fluo.tif", "fluo"),
        file("c", f"2_{prefix} 6.tif", "gris"), file("d", f"2_{prefix} fluo6.tif", "fluo"),
        file("e", f"3_{prefix} uv7.tif", "gris"), file("f", f"3_{prefix} 7.tif", "fluo"),
    ]  # fmt: skip
    proposals, left = propose_pairs(files)
    assert [(p.gris_id, p.fluo_id) for p in proposals] == [("a", "b"), ("c", "d"), ("e", "f")]
    assert left == []


@pytest.mark.parametrize(("a", "b"), [("x_gris.tif", "x_fluo.tif"), ("p1_BF.ome.tif", "p1_GFP.ome.tif")])
def test_suffixes(a, b):
    assert name_key(a) == name_key(b)
    assert name_key("x_1_gris.tif") != name_key("x_2_fluo.tif")


def test_appariement_par_heure():
    files = [
        file("g1", "a.tif", "gris", 0), file("f1", "b.tif", "fluo", 15),
        file("g2", "c.tif", "gris", 200), file("f2", "d.tif", "fluo", 190),
        file("g3", "e.tif", "gris", 4000), file("sans", "h.tif", "fluo"),
    ]  # fmt: skip
    proposals, left = propose_pairs(files)
    assert {(p.gris_id, p.fluo_id, p.reason) for p in proposals} == {
        ("g1", "f1", "heure"),
        ("g2", "f2", "heure"),
    }
    assert set(left) == {"g3", "sans"}


def test_noms_ambigus_jamais_devines():
    files = [file("g", "x.tif", "gris"), file("f1", "x_gfp.tif", "fluo"), file("f2", "x_fluo.tif", "fluo")]
    assert propose_pairs(files) == ([], ["g", "f1", "f2"])


def test_role_par_aspect_et_par_nom(tmp_path):
    field = make_field()
    for name, data in (("a.tif", field.gris), ("b.tif", field.fluo), ("c_gris.tif", field.fluo)):
        tifffile.imwrite(tmp_path / name, data)
    assert guess_role(*inspect_file(tmp_path / "a.tif")) == ("gris", "aspect")
    assert guess_role(*inspect_file(tmp_path / "b.tif")) == ("fluo", "aspect")
    assert guess_role(*inspect_file(tmp_path / "c_gris.tif")) == ("gris", "nom")
    tifffile.imwrite(
        tmp_path / "m.tif", np.stack([field.gris, field.fluo]), imagej=True, metadata={"axes": "CYX"}
    )
    assert guess_role(*inspect_file(tmp_path / "m.tif"))[0] == "multi"
