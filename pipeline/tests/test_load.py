import re
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image

from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.load import detect_depth, inspect_file, load_image
from fluocount.pipeline.metadata import exposure_from_text

RNG = np.random.default_rng(0)


def noise(shape: tuple[int, ...], high: int, dtype: str = "uint16") -> np.ndarray:
    data = RNG.integers(0, high, shape).astype(dtype)
    data.flat[0] = high - 1
    return data


def codes(warnings: list) -> set[str]:
    return {w.code for w in warnings}


@pytest.mark.parametrize(
    ("high", "dtype", "bits", "max_value"),
    [(256, "uint8", 8, 255), (4096, "uint16", 12, 4095), (16384, "uint16", 14, 16383),
     (65536, "uint16", 16, 65535)],
)  # fmt: skip
def test_profondeur_et_valeurs_brutes(write_tiff, high, dtype, bits, max_value):
    data = noise((60, 80), high, dtype)
    image = load_image(write_tiff("a.tif", data), "fluo")
    assert image.data.dtype == data.dtype
    np.testing.assert_array_equal(image.data, data)
    assert (image.depth.bits, image.depth.max_value) == (bits, max_value)


def test_12_bits_decales_vers_le_haut():
    depth = detect_depth(noise((50, 50), 4096) * 16)
    assert (depth.bits, depth.max_value) == (12, 4095 * 16)


def test_image_noire_et_flottants():
    assert detect_depth(np.zeros((5, 5), np.uint16)).max_value == 4095
    assert detect_depth(np.ones((5, 5), np.float32)).max_value is None


def test_multi_canaux_imagej(write_tiff):
    data = noise((2, 50, 60), 4096)
    path = write_tiff("c2.tif", data, imagej=True, metadata={"axes": "CYX"})
    info, _ = inspect_file(path)
    assert (info.n_channels, info.channel_axis, info.channel_axis_is_guess) == (2, "C", False)
    np.testing.assert_array_equal(load_image(path, "gris", "0").data, data[0])
    np.testing.assert_array_equal(load_image(path, "fluo", "1").data, data[1])
    with pytest.raises(FluoCountError, match="précisez"):
        load_image(path, "fluo")
    with pytest.raises(FluoCountError, match="canal 5"):
        load_image(path, "fluo", "5")


def test_pages_sans_nom_prises_pour_des_canaux(tmp_path: Path):
    data = noise((2, 50, 60), 4096)
    path = tmp_path / "pages.tif"
    with tifffile.TiffWriter(path) as tif:
        for page in data:
            tif.write(page, contiguous=False, metadata=None)
    info, _ = inspect_file(path)
    assert info.n_channels == 2 or info.warnings
    np.testing.assert_array_equal(load_image(path, "fluo", "1").data, data[1])


def test_canaux_enregistres_comme_pile_z(write_tiff):
    """Cas fréquent dans Fiji : « Images to Stack » appelle Z ce qui est en fait deux canaux."""
    data = noise((2, 50, 60), 4096)
    path = write_tiff("stack.tif", data, imagej=True, metadata={"axes": "ZYX"})
    np.testing.assert_array_equal(load_image(path, "gris", "0").data, data[0])
    np.testing.assert_array_equal(load_image(path, "fluo", "1").data, data[1])


def test_pile_z(write_tiff):
    data = np.stack([np.full((64, 64), 100), noise((64, 64), 4096), np.full((64, 64), 300)]).astype("uint16")
    path = write_tiff("z.tif", data, imagej=True, metadata={"axes": "ZYX"})
    np.testing.assert_array_equal(load_image(path, "fluo").data, data.max(axis=0))
    gris = load_image(path, "gris")
    assert gris.z == "plan 1 (le plus net)"
    np.testing.assert_array_equal(gris.data, data[1])
    np.testing.assert_array_equal(load_image(path, "fluo", z=2).data, data[2])
    with pytest.raises(FluoCountError, match="plan Z 7"):
        load_image(path, "fluo", z=7)


def test_canaux_et_z(write_tiff):
    data = noise((3, 2, 40, 50), 4096)
    path = write_tiff("zc.tif", data, imagej=True, metadata={"axes": "ZCYX"})
    info, _ = inspect_file(path)
    assert (info.n_channels, info.n_z) == (2, 3)
    np.testing.assert_array_equal(load_image(path, "fluo", "1").data, data[:, 1].max(axis=0))


def test_rgb(write_tiff):
    data = np.zeros((40, 50, 3), np.uint8)
    data[10:20, 10:20, 1] = 200
    data[..., 2] = 30  # fond bleu uniforme : lumineux mais sans signal
    path = write_tiff("rgb.tif", data, photometric="rgb")
    auto = load_image(path, "fluo")
    assert auto.channel == 1
    np.testing.assert_array_equal(auto.data, data[..., 1])
    np.testing.assert_array_equal(load_image(path, "fluo", "b").data, data[..., 2])
    assert load_image(path, "gris").data[15, 15] == pytest.approx(0.7152 * 200 + 0.0722 * 30, abs=0.01)


def test_ome_tiff(write_tiff):
    data = noise((2, 50, 60), 4096)
    path = write_tiff(
        "x.ome.tif", data, ome=True,
        metadata={
            "axes": "CYX", "PhysicalSizeX": 0.325, "PhysicalSizeXUnit": "µm", "SignificantBits": 12,
            "Channel": {"Name": ["BF", "GFP"]},
            "Plane": {"ExposureTime": [0.01, 0.2], "ExposureTimeUnit": ["s", "s"]},
        },
    )  # fmt: skip
    info, _ = inspect_file(path)
    meta = info.metadata
    assert meta.pixel_um == pytest.approx(0.325)
    assert meta.channel_names == ["BF", "GFP"]
    assert meta.exposures_ms == pytest.approx([10, 200])
    assert (info.depth.bits, info.depth.source) == (12, "métadonnées")


def test_ome_tiff_dont_un_fichier_manque(tmp_path: Path):
    """Un lot OME (un fichier par canal) ne doit jamais produire de canal rempli de zéros."""
    data = noise((2, 50, 60), 4096)
    both = tmp_path / "lot.ome.tif"
    tifffile.imwrite(both, data, ome=True, metadata={"axes": "CYX"})
    xml = tifffile.TiffFile(both).ome_metadata
    uid = "urn:uuid:00000000-0000-0000-0000-00000000000"
    start, end = xml.index("<TiffData"), xml.rindex("</Pixels>")
    blocks = "".join(
        f'<TiffData IFD="0" FirstC="{c}" PlaneCount="1">'
        f'<UUID FileName="c{c}.ome.tif">{uid}{c}</UUID></TiffData>'
        for c in range(2)
    )
    xml = re.sub(r'(<OME [^>]*)UUID="[^"]*"', rf'\1UUID="{uid}0"', xml[:start] + blocks + xml[end:])
    path = tmp_path / "c0.ome.tif"
    tifffile.imwrite(path, data[0], description=xml.encode(), metadata=None)
    image = load_image(path, "fluo")
    np.testing.assert_array_equal(image.data, data[0])
    assert "ome_incomplet" in codes(image.warnings)
    assert image.info.metadata.channel_names == []


def test_taille_de_pixel_imagej_et_dpi(write_tiff):
    data = noise((40, 40), 4096)
    ij = write_tiff("ij.tif", data, imagej=True, resolution=(2, 2), metadata={"unit": "um"})
    assert inspect_file(ij)[0].metadata.pixel_um == pytest.approx(0.5)
    dpi = write_tiff("dpi.tif", data, resolution=(72, 72), resolutionunit="INCH")
    assert inspect_file(dpi)[0].metadata.pixel_um is None  # réglage d'impression, pas une optique
    real = write_tiff("cm.tif", data, resolution=(20000, 20000), resolutionunit="CENTIMETER")
    assert inspect_file(real)[0].metadata.pixel_um == pytest.approx(0.5)


def test_temps_de_pose_dans_un_texte():
    assert exposure_from_text("Exposure: 200 ms") == 200
    assert exposure_from_text("Exposure Time = 0.2 s") == pytest.approx(200)
    assert exposure_from_text("Exposure = 200") is None  # sans unité, on ne devine pas


def test_png_jpeg(tmp_path: Path):
    data = noise((40, 50), 65536)
    Image.fromarray(data).save(tmp_path / "a.png")
    image = load_image(tmp_path / "a.png", "fluo")
    np.testing.assert_array_equal(image.data, data)
    assert "format_compresse" in codes(image.warnings)


def test_contraste_inverse_signale(write_tiff):
    path = write_tiff("inv.tif", noise((40, 40), 256, "uint8"), photometric="miniswhite")
    assert "contraste_inverse" in codes(load_image(path, "fluo").warnings)


@pytest.mark.parametrize(
    ("name", "message"), [("a.czi", "Zeiss"), ("a.txt", "non accepté"), ("a.tif", "lire")]
)
def test_fichiers_refuses(tmp_path: Path, name: str, message: str):
    (tmp_path / name).write_bytes(b"pas une image")
    with pytest.raises(FluoCountError, match=message):
        load_image(tmp_path / name, "fluo")
