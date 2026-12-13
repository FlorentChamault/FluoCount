import io
import uuid
from urllib.parse import unquote
from zipfile import ZipFile

import pytest
from conftest import field, tiff, upload
from PIL import Image
from test_api import analyse
from test_export import export, rows, sheets

from fluocount_api.config import get_settings


def child(client, parent, name="Essai 1"):
    response = client.post("/api/projects", json={"name": name, "parent_id": parent["id"]})
    assert response.status_code == 201, response.text
    return response.json()


def fill(client, db, project, tmp_path, positives=4, condition="Traité", name="champ1"):
    gris, fluo = field(positives, seed=9)
    upload(client, project["id"], f"{name}_gris.tif", tiff(gris, tmp_path))
    upload(client, project["id"], f"{name}_fluo.tif", tiff(fluo, tmp_path))
    (p,) = client.get(f"/api/projects/{project['id']}/pairing").json()["proposals"]
    body = [{k: p[k] for k in ("name", "gris_file_id", "fluo_file_id")} | {"condition": condition}]
    assert client.post(f"/api/projects/{project['id']}/pairs", json=body).json()["created"] == 1
    return analyse(client, db, project["id"])


def test_un_seul_niveau(client, other, project):
    url = f"/api/projects/{project['id']}"
    client.patch(url, json={"params": project["params"] | {"diameter": 33}})
    sub = child(client, project)
    assert sub["params"]["diameter"] == 33  # réglages repris du parent
    assert sub["parent"] == {"id": project["id"], "name": "Transfection"}
    assert [c["name"] for c in client.get(url).json()["children"]] == ["Essai 1"]
    parents = {p["name"]: p["parent_id"] for p in client.get("/api/projects").json()}
    assert parents == {"Transfection": None, "Essai 1": project["id"]}

    def move(id_, parent, who=client):
        return who.patch(f"/api/projects/{id_}", json={"parent_id": parent}).status_code

    assert client.post("/api/projects", json={"name": "x", "parent_id": sub["id"]}).status_code == 422
    lone = client.post("/api/projects", json={"name": "Seul"}).json()
    assert move(project["id"], project["id"]) == 422
    assert move(project["id"], lone["id"]) == 422  # contient déjà un sous-projet
    stranger = other.post("/api/projects", json={"name": "Autre"}).json()
    assert move(stranger["id"], project["id"], who=other) == 404
    assert move(lone["id"], project["id"]) == 200
    assert client.patch(f"/api/projects/{lone['id']}", json={"name": "  Renommé "}).json()["parent"]
    assert move(lone["id"], None) == 200
    assert client.get(f"/api/projects/{lone['id']}").json()["parent"] is None
    assert client.patch(url, json={"name": "   "}).status_code == 422


def test_supprimer_emporte_les_sous_projets(client, db, project, tmp_path):
    sub = fill(client, db, child(client, project), tmp_path)
    folder = get_settings().data_dir
    assert len(list(folder.iterdir())) == 2
    client.post(f"/api/projects/{sub['id']}/jobs", json={"pair_ids": [sub["pairs"][0]["id"]]})
    assert client.delete(f"/api/projects/{project['id']}").status_code == 409
    job = client.get(f"/api/projects/{sub['id']}").json()["job"]
    client.post(f"/api/jobs/{job['id']}/cancel")
    assert client.delete(f"/api/projects/{project['id']}").status_code == 204
    assert client.get(f"/api/projects/{sub['id']}").status_code == 404
    assert list(folder.iterdir()) == []


def test_excel_reunit_les_sous_projets(client, db, project, tmp_path):
    for _ in range(2):  # même nom, même condition : à distinguer dans le fichier
        sub = fill(client, db, child(client, project), tmp_path)
    analyse(client, db, project["id"])
    client.patch(f"/api/projects/{sub['id']}", json={"params": sub["params"] | {"k": 2}})
    book = sheets(export(client, project["id"]))
    summary = rows(book["Résumé"])
    assert summary[1][0] == "Cellule positive : seuil propre à chaque projet, voir « Réglages »"
    assert [r[0] for r in summary[4:7]] == ["Traité", "Essai 1 / Traité", "Essai 1 / Traité (2)"]
    assert [r[2] for r in summary[4:7]] == [pytest.approx(v) for v in (0.5, 4 / 9, 4 / 9)]
    assert any("pas les mêmes réglages" in str(r[0]) for r in summary)
    assert rows(book["Réglages"])[5][:4] == [
        "Réglages de chaque projet",
        "Transfection",
        "Essai 1",
        "Essai 1",
    ]


def test_images_annotees(client, other, db, project, tmp_path):
    url = f"/api/projects/{project['id']}/images.zip"
    assert client.get(url).status_code == 409
    fill(client, db, child(client, project, "Jour 2/3"), tmp_path)
    done = analyse(client, db, project["id"], pair_ids=[project["pairs"][0]["id"]])
    assert other.get(url).status_code == 404
    response = client.get(url)
    assert unquote(response.headers["content-disposition"]).endswith(".zip")
    archive = ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    pair = done["pairs"][0]
    assert archive.namelist() == [f"Traité/{pair['name']}.png", "Jour 2-3/Traité/champ1_gris.png"]
    image = Image.open(io.BytesIO(archive.read(archive.namelist()[0])))
    assert image.width == 256 and image.height > 256  # bande de légende sous l'image
    colors = {c for _, c in image.crop((0, 0, 256, 256)).getcolors(2**20)}
    assert (60, 255, 60) in colors and (255, 90, 79) in colors


def test_modifier_conditions_et_paires(client, other, project):
    url = f"/api/projects/{project['id']}"
    first = project["pairs"][0]
    body = {"name": "Champ A", "condition": "Témoin"}
    assert client.patch(f"/api/pairs/{first['id']}", json=body).json()["name"] == "Champ A"

    def conditions():
        return {c["name"]: c["id"] for c in client.get(url).json()["conditions"]}

    def rename(names, who=client):
        return who.patch(url, json={"conditions": names}).status_code

    ids = conditions()
    assert set(ids) == {"Traité", "Témoin"}
    treated, control = ids["Traité"], ids["Témoin"]
    assert rename({control: "x"}, who=other) == 404
    assert rename({str(uuid.uuid4()): "x"}) == 404
    assert rename({control: "  "}) == 422
    assert rename({control: "Traité", treated: "Témoin"}) == 200  # échange
    assert conditions() == {"Traité": control, "Témoin": treated}
    assert rename({control: "Réunies", treated: "Réunies"}) == 200
    assert set(conditions()) == {"Réunies"}
    assert len(client.get(url).json()["pairs"]) == 2
