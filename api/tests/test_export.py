from io import BytesIO
from urllib.parse import unquote
from zipfile import ZipFile

import openpyxl
import pytest
from sqlalchemy import select
from test_api import analyse

from fluocount_api.models import Cell


def export(client, project_id):
    response = client.get(f"/api/projects/{project_id}/export.xlsx")
    assert response.status_code == 200, response.text
    return response


def sheets(response, values=True):
    return openpyxl.load_workbook(BytesIO(response.content), data_only=values)


def rows(sheet):
    return [list(r) for r in sheet.iter_rows(values_only=True)]


def test_une_condition(client, db, project):
    url = f"/api/projects/{project['id']}"
    assert client.get(f"{url}/export.xlsx").status_code == 409  # rien d'analysé
    client.patch(url, json={"name": "Été : essai 1/2"})
    analyse(client, db, project["id"])
    response = export(client, project["id"])
    disposition = response.headers["content-disposition"]
    assert unquote(disposition).startswith("attachment; filename*=UTF-8''Été - essai 1-2 - FluoCount 20")
    assert response.headers["cache-control"] == "no-store"

    book = sheets(response)
    assert book.sheetnames == ["Résumé", "Par paire", "Par cellule", "Réglages"]
    summary = rows(book["Résumé"])
    assert summary[0][0] == "Été : essai 1/2"
    assert summary[4] == ["Traité", 2, pytest.approx(0.5), pytest.approx(0.2357, abs=1e-4), 18, 9]
    detail = rows(book["Par paire"])[1:]
    assert [(r[1], r[3], r[4]) for r in detail] == [(1, 9, 3), (2, 9, 6)]
    cells = rows(book["Par cellule"])[1:]
    assert len(cells) == 18 and sum(r[3] == "Positive" for r in cells) == 9
    charts = [n for n in ZipFile(BytesIO(response.content)).namelist() if n.startswith("xl/charts/chart")]
    assert len(charts) == 1


def test_plusieurs_conditions_et_corrections(client, db, project):
    done = analyse(client, db, project["id"])
    first, second = done["pairs"]
    # Un nom qui ressemble à une formule reste du texte.
    client.patch(f"/api/pairs/{second['id']}", json={"condition": '=HYPERLINK("http://exemple.fr")'})
    cells = db.scalars(select(Cell).where(Cell.pair_id == first["id"]).order_by(Cell.core_fluo)).all()
    for cell, state in ((cells[0], "pos"), (cells[-1], "deleted")):
        client.patch(f"/api/pairs/{first['id']}/cells/{cell.label}", json={"manual_state": state})

    response = export(client, project["id"])
    book = sheets(response)
    assert "Points du graphique" in book.sheetnames
    summary = rows(book["Résumé"])
    assert summary[4] == ["Traité", 1, pytest.approx(3 / 8), None, 8, 3]
    assert summary[5][0] == '=HYPERLINK("http://exemple.fr")'
    assert sheets(response, values=False)["Résumé"]["A6"].data_type == "s"
    assert rows(book["Points du graphique"])[1][1:] == [pytest.approx(3 / 8), pytest.approx(6 / 9)]
    detail = [r for r in rows(book["Par cellule"]) if r[0] == "Traité"]
    assert sum(r[3] == "Supprimée" for r in detail) == 1
    assert sum(r[3] == "Positive" for r in detail) == 3
    assert sum(r[4] == "Corrigée à la main" for r in detail) == 2


def test_paire_sans_pourcentage(client, db, project):
    """Une paire pas encore analysée figure dans le fichier, sans fausser les moyennes."""
    analyse(client, db, project["id"], pair_ids=[project["pairs"][0]["id"]])
    book = sheets(export(client, project["id"]))
    summary = rows(book["Résumé"])
    assert summary[4][:3] == ["Traité", 1, pytest.approx(1 / 3)]
    assert any(str(r[0]).startswith("1 paire(s) sans pourcentage") for r in summary)
    assert rows(book["Par paire"])[2][3:10] == [None] * 6 + ["À analyser"]


def test_export_reserve_au_proprietaire(client, other, db, project):
    analyse(client, db, project["id"])
    assert other.get(f"/api/projects/{project['id']}/export.xlsx").status_code == 404
