"""Classeur Excel d'un projet : résumé avec graphique, détail par paire et par cellule, réglages.

Les pourcentages, moyennes et écarts-types sont des formules : corriger un comptage ou retirer une ligne
dans Excel met tout à jour, graphique compris. Elles retrouvent leurs lignes par le nom de la condition,
donc trier une feuille ne les fausse pas.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from itertools import count
from typing import Any

from xlsxwriter import Workbook
from xlsxwriter.chart import Chart
from xlsxwriter.utility import xl_rowcol_to_cell

from .models import Cell
from .params import ProjectParams
from .results import cell_state
from .schemas import ConditionOut, PairOut

MAX_CELLS = 1_048_000  # une feuille Excel s'arrête à 1 048 576 lignes
MAX_POINTS = 100  # au-delà, les points d'une condition se recouvrent et Excel ralentit

GREEN, INK, SOFT, LINE, MINT, AMBER = "#3F9A74", "#15211D", "#5A6A64", "#D8DFDC", "#E2F1EA", "#8A5A00"
PERCENT = "0.0%"
FONT = {"color": INK, "size": 10, "bold": False}

STATUS = {
    "new": "À analyser",
    "queued": "En attente",
    "running": "Analyse en cours",
    "done": "Analysée",
    "failed": "Échec",
}


def _natural(pair: PairOut) -> list[tuple[int, str]]:
    """Range « champ 2 » avant « champ 10 »."""
    return [(int(t), "") if t.isdecimal() else (-1, t) for t in re.split(r"(\d+)", pair.name.casefold()) if t]


def _threshold(params: ProjectParams) -> str:
    if params.method == "absolu":
        return f"intensité supérieure à {params.value:g}".replace(".", ",")
    if params.method == "otsu":
        return "seuil automatique (Otsu), calculé pour chaque paire"
    return f"intensité supérieure à {params.k:g} × le fond de l'image".replace(".", ",")


def _settings(p: ProjectParams) -> list[tuple[str, str | float]]:
    automatic = "automatique"
    return [
        ("Cellule positive", _threshold(p)),
        ("Diamètre des cellules (px)", p.diameter or automatic),
        ("Surface minimale (px)", automatic if p.area_min is None else p.area_min),
        ("Surface maximale (px)", automatic if p.area_max is None else p.area_max),
        ("Cellules coupées par le bord", "non comptées" if p.exclude_border else "comptées"),
        ("Tolérance de forme (flow_threshold)", p.flow_threshold),
        ("Sensibilité de détection (cellprob_threshold)", p.cellprob_threshold),
        ("Recalage maximal entre les images (px)", p.max_shift_px),
        ("Taille d'un pixel (µm)", "non renseignée" if p.pixel_um is None else p.pixel_um),
    ]


@dataclass
class Report:
    """Un projet, ou un projet et ses sous-projets réunis."""

    name: str
    conditions: list[ConditionOut]
    pairs: list[PairOut]
    settings: list[tuple[str, ProjectParams]]  # un jeu de réglages par projet
    warnings: list[str]


class _Export:
    def __init__(
        self, project: Report, cells: Sequence[Cell], versions: Sequence[str], now: datetime
    ) -> None:
        self.project, self.cells, self.versions, self.now = project, cells, versions, now
        self.buffer = BytesIO()
        # En mémoire : aucune donnée de recherche dans un fichier temporaire.
        self.book = Workbook(self.buffer, {"in_memory": True})
        self.formats: dict[str, Any] = {}
        pairs: dict[uuid.UUID, list[PairOut]] = defaultdict(list)
        for pair in project.pairs:
            pairs[pair.condition_id].append(pair)
        self.groups = [(c, sorted(pairs[c.id], key=_natural)) for c in project.conditions]

    def fmt(self, **options: Any) -> Any:
        key = repr(sorted(options.items()))
        if key not in self.formats:
            self.formats[key] = self.book.add_format({"font_color": INK, "valign": "top"} | options)
        return self.formats[key]

    def header(
        self, sheet: Any, row: int, titles: Sequence[str], widths: Sequence[float], numbers: range
    ) -> None:
        """`numbers` : colonnes de nombres, dont le titre s'aligne à droite comme les valeurs."""
        sheet.set_row(row, 32)
        for column, (title, width) in enumerate(zip(titles, widths, strict=True)):
            align = "right" if column in numbers else "left"
            style = self.fmt(
                bold=True, bg_color=MINT, bottom=1, bottom_color=LINE, text_wrap=True, align=align
            )
            sheet.write_string(row, column, title, style)
            sheet.set_column(column, column, width)

    def build(self) -> bytes:
        summary = self.book.add_worksheet("Résumé")
        detail = self.book.add_worksheet("Par paire")
        several = sum(c.n_pairs > 0 for c, _ in self.groups) > 1
        points = self.book.add_worksheet("Points du graphique") if several else None
        self.pairs_sheet(detail)
        self.cells_sheet(self.book.add_worksheet("Par cellule"))
        self.settings_sheet(self.book.add_worksheet("Réglages"))
        first, row = self.summary_sheet(summary)
        chart = self.conditions_chart(first, self.points_sheet(points)) if points else self.pairs_chart()
        summary.insert_chart(row, 0, chart, {"x_offset": 4, "object_position": 3})
        self.book.close()
        return self.buffer.getvalue()

    # Feuilles

    def pairs_sheet(self, sheet: Any) -> None:
        titles = ["Condition", "N°", "Paire", "Cellules", "Positives", "% positives", "Corrections manuelles",
                  "Seuil", "Fond", "Statut", "À vérifier"]  # fmt: skip
        self.header(sheet, 0, titles, [42, 6, 44, 10, 11, 12, 13, 10, 10, 17, 60], range(3, 9))
        row = 0
        for condition, pairs in self.groups:
            for number, pair in enumerate(pairs, 1):
                row += 1
                sheet.write_string(row, 0, condition.name, self.fmt())
                sheet.write_number(row, 1, number, self.fmt(align="left"))
                sheet.write_string(row, 2, pair.name, self.fmt())
                for column, value, shown in (
                    (3, pair.total, "#,##0"),
                    (4, pair.positives, "#,##0"),
                    (6, None if pair.total is None else pair.corrections, "#,##0"),
                    (7, pair.threshold, "0.0"),
                    (8, pair.background, "0.0"),
                ):
                    if value is not None:
                        sheet.write_number(row, column, value, self.fmt(num_format=shown))
                if pair.pct is not None:
                    formula = f"=E{row + 1}/D{row + 1}"
                    sheet.write_formula(row, 5, formula, self.fmt(num_format=PERCENT), pair.pct / 100)
                stale = pair.stale and pair.status == "done"
                status = "Anciens réglages" if stale else STATUS.get(pair.status, pair.status)
                sheet.write_string(row, 9, status, self.fmt(indent=1))
                notes = [pair.error] if pair.error else []
                notes += [w["message"] for w in pair.warnings]
                if notes:
                    sheet.write_string(row, 10, " ".join(notes), self.fmt(font_color=SOFT))
        self.last = row + 1  # dernière ligne de « Par paire », numérotée comme dans Excel
        sheet.freeze_panes(1, 3)
        sheet.autofilter(0, 0, row, 10)
        self.page(sheet, repeat=0)

    def rows_of(self, name_cell: str) -> str:
        """Les paires de la condition nommée dans `name_cell` qui ont un pourcentage."""
        return f"EXACT({self.column('A')},{name_cell})*ISNUMBER({self.column('F')})"

    def column(self, letter: str) -> str:
        return f"'Par paire'!${letter}$2:${letter}${self.last}"

    def summary_sheet(self, sheet: Any) -> tuple[int, int]:
        """Renvoie la première ligne du tableau et celle où placer le graphique."""
        project = self.project
        rules = {_threshold(params) for _, params in project.settings}
        rule = rules.pop() if len(rules) == 1 else "seuil propre à chaque projet, voir « Réglages »"
        sheet.hide_gridlines(2)
        sheet.set_row(0, 26)
        sheet.write_string(0, 0, project.name, self.fmt(bold=True, font_size=16))
        sheet.write_string(1, 0, f"Cellule positive : {rule}", self.fmt(font_color=SOFT))
        titles = [
            "Condition",
            "Paires d'images",
            "% positives (moyenne)",
            "Écart-type",
            "Cellules",
            "Positives",
        ]
        self.header(sheet, 3, titles, [44, 11, 14, 12, 12, 12], range(1, 6))
        first = row = 4
        for condition, _ in self.groups:
            self.condition_row(sheet, row, condition)
            row += 1
        notes = ["Moyenne et écart-type des pourcentages des paires : chaque paire compte autant."]
        missing = sum(p.pct is None for p in project.pairs)
        if missing:
            notes.append(f"{missing} paire(s) sans pourcentage, absente(s) des calculs : voir « Par paire ».")
        for note in notes:
            sheet.write_string(row, 0, note, self.fmt(font_color=SOFT, italic=True, font_size=9))
            row += 1
        for warning in project.warnings:
            sheet.merge_range(row, 0, row, 5, "", self.fmt(font_color=AMBER, text_wrap=True))
            sheet.write_string(row, 0, f"À vérifier : {warning}", self.fmt(font_color=AMBER, text_wrap=True))
            sheet.set_row(row, 15 * (1 + len(warning) // 95))
            row += 1
        self.page(sheet)
        return first, row + 1

    def condition_row(self, sheet: Any, row: int, condition: ConditionOut) -> None:
        line = row + 1
        rows, pct = self.rows_of(f"$A{line}"), self.column("F")
        sheet.write_string(row, 0, condition.name, self.fmt(text_wrap=True))
        whole = self.fmt(num_format="#,##0")
        sheet.write_formula(row, 1, f"=SUMPRODUCT({rows})", whole, condition.n_pairs)
        if condition.mean_pct is None:
            return
        sheet.write_formula(
            row, 2, f"=SUMPRODUCT({rows}*{pct})/B{line}",
            self.fmt(num_format=PERCENT, bold=True), condition.mean_pct / 100,
        )  # fmt: skip
        if condition.sd_pct is not None:
            sheet.write_formula(
                row, 3, f'=IF(B{line}>1,SQRT(SUMPRODUCT({rows}*({pct}-C{line})^2)/(B{line}-1)),"")',
                self.fmt(num_format=PERCENT), condition.sd_pct / 100,
            )  # fmt: skip
        for column, source, value in ((4, "D", condition.total), (5, "E", condition.positives)):
            sheet.write_formula(row, column, f"=SUMPRODUCT({rows}*{self.column(source)})", whole, value)

    def points_sheet(self, sheet: Any) -> int:
        """Une colonne par condition, une ligne par paire. Renvoie le nombre de lignes."""
        names = [c.name for c, _ in self.groups]
        self.header(sheet, 0, ["N°", *names], [6, *[24] * len(names)], range(1, len(names) + 1))
        depth = max(len(pairs) for _, pairs in self.groups)
        for number in range(1, depth + 1):
            sheet.write_number(number, 0, number, self.fmt(align="left"))
        for column, (_, pairs) in enumerate(self.groups, 1):
            for number, pair in enumerate(pairs, 1):
                if pair.pct is None:
                    continue
                rows = self.rows_of(xl_rowcol_to_cell(0, column, row_abs=True))
                formula = f"=SUMPRODUCT({rows}*({self.column('B')}=$A{number + 1})*{self.column('F')})"
                sheet.write_formula(number, column, formula, self.fmt(num_format=PERCENT), pair.pct / 100)
        sheet.freeze_panes(1, 1)
        self.page(sheet, repeat=0)
        return depth

    def cells_sheet(self, sheet: Any) -> None:
        microns = any(c.area_um2 is not None for c in self.cells)
        titles = ["Condition", "Paire", "Cellule", "État", "Décision", "Intensité au cœur", "Cœur / fond",
                  "Intensité moyenne", "Intensité médiane", "90e centile", "Intensité intégrée",
                  "Surface (px)", "X (px)", "Y (px)"]  # fmt: skip
        widths = [42, 44, 9, 11, 18, 12, 10, 12, 12, 12, 13, 10, 9, 9]
        if microns:
            titles.append("Surface (µm²)")
            widths.append(10)
        self.header(sheet, 0, titles, widths, range(5, len(titles)))
        by_pair: dict[uuid.UUID, list[Cell]] = defaultdict(list)
        for cell in self.cells:
            by_pair[cell.pair_id].append(cell)
        text, whole, decimal = self.fmt(), self.fmt(num_format="#,##0"), self.fmt(num_format="0.0")
        ratio = self.fmt(num_format="0.00")
        rows = count(1)
        for condition, pairs in self.groups:
            for pair in pairs:
                for cell in by_pair[pair.id]:
                    row = next(rows)
                    sheet.write_string(row, 0, condition.name, text)
                    sheet.write_string(row, 1, pair.name, text)
                    sheet.write_number(row, 2, cell.label, self.fmt(align="left"))
                    sheet.write_string(row, 3, _state(cell, pair.threshold), text)
                    sheet.write_string(row, 4, _decision(cell), text)
                    sheet.write_number(row, 5, cell.core_fluo, decimal)
                    if pair.background:
                        sheet.write_number(row, 6, cell.core_fluo / pair.background, ratio)
                    sheet.write_number(row, 7, cell.mean_fluo, decimal)
                    sheet.write_number(row, 8, cell.median_fluo, decimal)
                    sheet.write_number(row, 9, cell.p90_fluo, decimal)
                    sheet.write_number(row, 10, cell.integrated_fluo, whole)
                    sheet.write_number(row, 11, cell.area_px, whole)
                    sheet.write_number(row, 12, cell.centroid_x, decimal)
                    sheet.write_number(row, 13, cell.centroid_y, decimal)
                    if cell.area_um2 is not None:
                        sheet.write_number(row, 14, cell.area_um2, decimal)
        sheet.freeze_panes(1, 3)
        sheet.autofilter(0, 0, next(rows) - 1, len(titles) - 1)
        self.page(sheet, repeat=0)

    def settings_sheet(self, sheet: Any) -> None:
        sheet.set_column(0, 0, 46)
        sheet.set_column(1, len(self.project.settings), 70 if len(self.project.settings) == 1 else 36)
        head: list[tuple[str, str | float]] = [
            ("Projet", self.project.name),
            ("Exporté le", f"{self.now:%d/%m/%Y à %H:%M} (UTC)"),
            ("Versions", ", ".join(self.versions) or "–"),
            ("Intensité comparée au seuil", "moyenne au cœur de la cellule, sans son bord"),
        ]
        self.lines(sheet, 0, 1, head)
        row = len(head)
        if len(self.project.settings) > 1:
            row += 1
            names = [name for name, _ in self.project.settings]
            style = self.fmt(bold=True, bg_color=MINT, text_wrap=True)
            for column, title in enumerate(["Réglages de chaque projet", *names]):
                sheet.write_string(row, column, title, style)
            row += 1
        for column, (_, params) in enumerate(self.project.settings, 1):
            self.lines(sheet, row, column, _settings(params))
        self.page(sheet)

    def lines(self, sheet: Any, row: int, column: int, lines: Sequence[tuple[str, str | float]]) -> None:
        style = self.fmt(align="left", text_wrap=True)
        for line, (label, value) in enumerate(lines, row):
            sheet.write_string(line, 0, label, self.fmt(font_color=SOFT))
            if isinstance(value, str):
                sheet.write_string(line, column, value, style)
            else:
                sheet.write_number(line, column, value, style)

    def page(self, sheet: Any, repeat: int | None = None) -> None:
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        if repeat is not None:
            sheet.set_landscape()
            sheet.repeat_rows(repeat)

    # Graphiques

    def pairs_chart(self) -> Chart:
        """Une seule condition : une barre par paire, dans l'ordre du tableau."""
        chart = self.book.add_chart({"type": "bar"})
        assert chart is not None
        chart.add_series(
            {
                "name": "% positives",
                "categories": f"={self.column('C')}",
                "values": f"={self.column('F')}",
                "fill": {"color": GREEN},
                "gap": 60,
                "data_labels": {"value": True, "num_format": PERCENT, "font": FONT},
            }
        )
        # Les valeurs sont écrites au bout des barres : l'axe des pourcentages ferait double emploi.
        chart.set_x_axis({"visible": False, "min": 0, "major_gridlines": {"visible": False}})
        chart.set_y_axis(
            {"reverse": True, "interval_unit": 1, "num_font": FONT, "line": {"color": LINE},
             "major_tick_mark": "none", "major_gridlines": {"visible": False}}
        )  # fmt: skip
        return self.finish(chart, "Cellules positives dans chaque paire d'images", 110 + 26 * (self.last - 1))

    def conditions_chart(self, first: int, depth: int) -> Chart:
        """Plusieurs conditions : moyenne ± écart-type, et un point par paire."""
        last = first + len(self.groups)
        names, means, deviations = (f"='Résumé'!${c}${first + 1}:${c}${last}" for c in "ACD")
        chart = self.book.add_chart({"type": "column"})
        points = self.book.add_chart({"type": "line"})
        assert chart is not None and points is not None
        chart.add_series(
            {
                "name": "Moyenne ± écart-type",
                "categories": names,
                "values": means,
                "fill": {"color": GREEN},
                "gap": 120,
                "y_error_bars": {
                    "type": "custom",
                    "plus_values": deviations,
                    "minus_values": deviations,
                    "line": {"color": INK, "width": 1.25},
                },
            }
        )
        shown = min(depth, MAX_POINTS)
        for number in range(1, shown + 1):
            points.add_series(
                {
                    "name": "Une paire d'images",
                    "categories": names,
                    "values": ["Points du graphique", number, 1, number, len(self.groups)],
                    "line": {"none": True},
                    "marker": {
                        "type": "circle",
                        "size": 6,
                        "fill": {"color": INK},
                        "border": {"color": "#FFFFFF", "width": 1.25},
                    },
                }
            )
        chart.combine(points)
        highest = max(p.pct or 0 for p in self.project.pairs)
        chart.set_y_axis(
            {"min": 0, "num_format": "0%", "num_font": FONT, "line": {"none": True},
             "major_gridlines": {"visible": True, "line": {"color": LINE, "width": 0.75}}}
            | ({"max": 1} if highest > 80 else {})
        )  # fmt: skip
        chart.set_x_axis({"num_font": FONT, "line": {"color": LINE}, "major_tick_mark": "none"})
        chart.set_legend({"position": "bottom", "font": FONT, "delete_series": list(range(2, shown + 1))})
        return self.finish(chart, "Cellules positives par condition", 420)

    def finish(self, chart: Chart, title: str, height: int) -> Chart:
        chart.set_title(
            {"name": title, "overlay": False, "name_font": {"color": INK, "size": 13, "bold": True}}
        )
        if chart.combined is None:
            chart.set_legend({"none": True})
        chart.set_chartarea({"border": {"none": True}})
        chart.set_size({"width": 760, "height": height})
        return chart


def _state(cell: Cell, threshold: float | None) -> str:
    names = {"pos": "Positive", "neg": "Négative", "deleted": "Supprimée", None: "–"}
    return names[cell_state(cell.manual_state, cell.core_fluo, threshold)]


def _decision(cell: Cell) -> str:
    if cell.added:
        return "Ajoutée à la main"
    return "Automatique" if cell.manual_state is None else "Corrigée à la main"


def build_workbook(project: Report, cells: Sequence[Cell], versions: Sequence[str], now: datetime) -> bytes:
    return _Export(project, cells, versions, now).build()
