"""Ligne de commande : `fluocount inspect` et `fluocount analyze`."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import tifffile

from . import __version__
from .pipeline.classify import ThresholdParams
from .pipeline.errors import FluoCountError, Warn
from .pipeline.load import TIFF_SUFFIXES, ImageInfo, dominant_channel, inspect_file, load_image
from .pipeline.overlay import render_overlay
from .pipeline.run import AnalysisParams, PairResult, analyze_pair, check_pair, result_to_dict
from .pipeline.segment import CellposeSegmenter, SegmentParams


def _number(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _print_warnings(warnings: list[Warn]) -> None:
    for warning in warnings:
        print(f"  ⚠ {warning.message}")


def _print_info(info: ImageInfo, stack: np.ndarray) -> None:
    meta, depth = info.metadata, info.depth
    bits = f"{depth.bits} bits ({depth.source})" if depth.bits else "inconnue"
    print(f"\n{info.path.name}")
    print(f"  Format            : {info.format}")
    print(f"  Axes              : {info.axes} {info.shape}")
    print(f"  Taille            : {info.width} × {info.height} px")
    print(f"  Type de pixel     : {info.dtype}, profondeur réelle {bits}")
    print(f"  Plans Z / temps   : {info.n_z} / {info.n_t}")
    pixel = f"{meta.pixel_um:.4g} µm ({meta.pixel_source})" if meta.pixel_um else "absente"
    print(f"  Taille de pixel   : {pixel}")
    print(f"  Objectif          : {meta.objective or 'absent'}")
    if info.scale_bar:
        print(f"  Barre d'échelle   : incrustée, longue de {info.scale_bar.length_px} px")
    if meta.lighting:
        print(f"  Éclairage         : {meta.lighting}")
    note = " — axe sans nom, à confirmer" if info.channel_axis_is_guess else ""
    kind = "couleurs RGB" if info.is_rgb else "canaux"
    print(f"  Canaux            : {info.n_channels} ({kind}){note}")
    for index in range(info.n_channels):
        channel = stack[0, index]
        exposure = meta.exposure(index)
        details = [
            "RGB"[index] if info.is_rgb else (meta.channel_name(index) or "sans nom"),
            f"min {channel.min():g}", f"médiane {np.median(channel):g}", f"max {channel.max():g}",
            f"pose {exposure:g} ms" if exposure is not None else "pose inconnue",
        ]  # fmt: skip
        print(f"    [{index}] {' | '.join(details)}")
    if info.is_rgb and (stack[0] != stack[0, :1]).any():
        print(f"    Canal dominant (si c'est une fluo) : {'RGB'[dominant_channel(stack[0])]}")
    _print_warnings(info.warnings)


def _print_tags(path: Path) -> None:
    """Tags bruts de la première page : utile pour comprendre un export constructeur inconnu."""
    if path.suffix.lower() not in TIFF_SUFFIXES:
        return
    with tifffile.TiffFile(path, _multifile=False) as tif:
        print(f"  Tags TIFF ({len(tif.pages)} page(s)) :")
        for tag in tif.pages[0].tags.values():
            value = str(tag.value).replace("\n", " ⏎ ")
            print(f"    {tag.code} {tag.name} = {value[:300]}{'…' if len(value) > 300 else ''}")


def _inspect(args: argparse.Namespace) -> int:
    failed = False
    for path in args.fichiers:
        try:
            info, stack = inspect_file(path)
            _print_info(info, stack)
            if args.tags:
                _print_tags(path)
        except FluoCountError as error:
            print(f"\n{path.name}\n  Erreur : {error}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


def _params(args: argparse.Namespace) -> AnalysisParams:
    if args.methode == "absolu" and args.seuil is None:
        raise FluoCountError("La méthode « absolu » demande --seuil VALEUR.")
    if args.seuil is not None and args.methode != "absolu":
        raise FluoCountError("--seuil ne s'utilise qu'avec --methode absolu.")
    return AnalysisParams(
        segment=SegmentParams(
            args.diametre, args.flow_threshold, args.cellprob_threshold, not args.eclairage_brut
        ),
        threshold=ThresholdParams(args.methode, args.k, args.seuil),
        area_min=args.aire_min, area_max=args.aire_max, exclude_border=not args.garder_bord,
        max_shift_px=args.max_decalage, shift=tuple(args.decalage) if args.decalage else None,
        pixel_um=args.taille_pixel,
    )  # fmt: skip


def _print_result(result: PairResult) -> None:
    registration = result.registration
    print(f"\n  Cellules          : {result.total}")
    if result.pct_positives is None:
        print("  Positives         : non calculable")
    else:
        print(f"  Positives         : {result.positives}  ({_number(result.pct_positives)} %)")
    threshold = _number(result.threshold) if result.threshold is not None else "aucun"
    print(f"  Fond / seuil      : {_number(result.background)} / {threshold}")
    print(f"  Décalage fluo     : dy={registration.dy}, dx={registration.dx} px ({registration.status})")
    print(f"  Cellules écartées : {', '.join(f'{k} {v}' for k, v in result.excluded.items())}")
    print(f"  Durée             : {_number(sum(result.timings_s.values()))} s, "
          f"dont segmentation {_number(result.timings_s['segmentation'])} s")  # fmt: skip
    _print_warnings(result.warnings)


def _analyze(args: argparse.Namespace) -> int:
    if args.multi:
        if args.gris or args.fluo:
            raise FluoCountError("Utilisez soit --multi, soit --gris et --fluo, pas les deux.")
        if args.canal_gris is None or args.canal_fluo is None:
            raise FluoCountError(
                "Avec --multi, précisez --canal-gris et --canal-fluo "
                "(« fluocount inspect » liste les canaux du fichier)."
            )
        if args.canal_gris == args.canal_fluo:
            raise FluoCountError("Le gris et la fluo ne peuvent pas être le même canal.")
        gris_path = fluo_path = args.multi
    else:
        if not (args.gris and args.fluo):
            raise FluoCountError("Indiquez --gris et --fluo, ou bien --multi.")
        gris_path, fluo_path = args.gris, args.fluo

    params = _params(args)
    gris = load_image(gris_path, "gris", args.canal_gris, args.plan_gris)
    fluo = load_image(fluo_path, "fluo", args.canal_fluo, args.plan_fluo)
    check_pair(gris, fluo)
    if args.echelle_um:
        bar = gris.info.scale_bar or fluo.info.scale_bar
        if bar is None:
            raise FluoCountError("--echelle-um : aucune barre d'échelle trouvée dans ces images.")
        params = replace(params, pixel_um=args.echelle_um / bar.length_px)
    if max(gris.data.shape) > 1200 and not args.diametre:
        print("  Astuce : sans --diametre (taille d'une cellule en px), l'analyse d'une grande image "
              "peut durer plus de 10 minutes sans GPU.")  # fmt: skip
    result = analyze_pair(gris, fluo, CellposeSegmenter(), params, lambda s: print(f"  … {s}", flush=True))

    args.sortie.mkdir(parents=True, exist_ok=True)
    prefix = args.sortie / (args.nom or gris_path.stem)
    document = result_to_dict(gris, fluo, result, params, __version__)
    Path(f"{prefix}_resultats.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), "utf-8")
    render_overlay(gris, fluo, result).save(f"{prefix}_superposition.png")
    np.savez_compressed(f"{prefix}_labels.npz", labels=result.labels)
    _print_result(result)
    print(f"  Fichiers écrits   : {prefix}_resultats.json, _superposition.png, _labels.npz")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fluocount", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="commande", required=True)

    inspect = commands.add_parser("inspect", help="décrire la structure d'un ou plusieurs fichiers")
    inspect.add_argument("fichiers", nargs="+", type=Path)
    inspect.add_argument("--tags", action="store_true", help="afficher aussi les tags TIFF bruts")
    inspect.set_defaults(run=_inspect)

    analyze = commands.add_parser("analyze", help="analyser une paire gris + fluo")
    analyze.set_defaults(run=_analyze)
    group = analyze.add_argument_group("images")
    group.add_argument("--gris", type=Path)
    group.add_argument("--fluo", type=Path)
    group.add_argument("--multi", type=Path, help="fichier unique contenant les deux canaux")
    group.add_argument("--canal-gris", help="0, 1, 2… (ou r, g, b)")
    group.add_argument("--canal-fluo", help="auto, r, g, b ou 0, 1, 2…")
    group.add_argument("--plan-gris", type=int, help="plan Z (défaut : le plus net)")
    group.add_argument("--plan-fluo", type=int, help="plan Z (défaut : projection maximale)")
    group.add_argument("--taille-pixel", type=float, help="taille d'un pixel en µm")
    group.add_argument("--echelle-um", type=float, help="longueur en µm écrite sous la barre d'échelle")
    group = analyze.add_argument_group("détection des cellules")
    group.add_argument(
        "--diametre", type=float, help="taille d'une cellule en px ; mieux vaut un peu trop que pas assez"
    )
    group.add_argument("--flow-threshold", type=float, default=0.8)
    group.add_argument("--cellprob-threshold", type=float, default=-2.0)
    group.add_argument("--eclairage-brut", action="store_true", help="ne pas corriger l'éclairage")
    group.add_argument(
        "--aire-min", type=int, help="en px (défaut : 3 %% d'une cellule si --diametre ; 0 = aucun)"
    )
    group.add_argument("--aire-max", type=int, help="en px")
    group.add_argument("--garder-bord", action="store_true", help="garder les cellules coupées")
    group = analyze.add_argument_group("seuil de positivité")
    group.add_argument("--methode", choices=["ratio_fond", "absolu", "otsu"], default="ratio_fond")
    group.add_argument("--k", type=float, default=ThresholdParams.k, help="positive si cœur > fond × k")
    group.add_argument("--seuil", type=float, help="intensité, pour la méthode « absolu »")
    group = analyze.add_argument_group("alignement")
    group.add_argument("--max-decalage", type=int, default=50, help="en px")
    group.add_argument("--decalage", type=int, nargs=2, metavar=("DY", "DX"), help="décalage imposé")
    group = analyze.add_argument_group("sortie")
    group.add_argument("--sortie", type=Path, default=Path("resultats"))
    group.add_argument("--nom", help="préfixe des fichiers (défaut : nom de l'image en gris)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.run(args))
    except FluoCountError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
