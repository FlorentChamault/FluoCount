import threading
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from conftest import PASSWORD, field, tiff, upload, work
from fastapi.testclient import TestClient
from sqlalchemy import select

from fluocount_api.config import get_settings
from fluocount_api.db import session_factory
from fluocount_api.main import app
from fluocount_api.models import Cell, Job
from fluocount_api.queue import claim_next


def analyse(client, db, project_id, **body):
    response = client.post(f"/api/projects/{project_id}/jobs", json=body)
    assert response.status_code == 201, response.text
    work(db)
    return client.get(f"/api/projects/{project_id}").json()


def test_parcours_complet(client, db, project):
    assert [p["status"] for p in project["pairs"]] == ["new", "new"]
    done = analyse(client, db, project["id"])
    assert done["job"]["status"] == "done" and done["job"]["progress"] == 100
    assert [(p["total"], p["positives"]) for p in done["pairs"]] == [(9, 3), (9, 6)]
    (condition,) = done["conditions"]
    assert condition["n_pairs"] == 2
    assert condition["mean_pct"] == pytest.approx(50)
    assert condition["sd_pct"] == pytest.approx(23.57, abs=0.01)
    assert (condition["total"], condition["positives"]) == (18, 9)
    again = client.post(f"/api/projects/{project['id']}/jobs", json={})
    assert again.status_code == 409


def test_changer_le_seuil_est_immediat(client, db, project):
    done = analyse(client, db, project["id"])
    url = f"/api/projects/{project['id']}"
    strict = client.patch(url, json={"params": done["params"] | {"k": 50}}).json()
    assert [p["positives"] for p in strict["pairs"]] == [0, 0]
    assert not any(p["stale"] for p in strict["pairs"])
    absolute = done["params"] | {"method": "absolu", "value": 210}
    assert [p["positives"] for p in client.patch(url, json={"params": absolute}).json()["pairs"]] == [9, 9]
    assert client.patch(url, json={"params": done["params"] | {"method": "absolu"}}).status_code == 422
    changed = client.patch(url, json={"params": done["params"] | {"diameter": 40}}).json()
    assert all(p["stale"] for p in changed["pairs"]) and "autres réglages" in changed["warnings"][0]


def test_corrections_manuelles(client, db, project):
    done = analyse(client, db, project["id"])
    pair = client.get(f"/api/pairs/{done['pairs'][0]['id']}").json()
    negative = next(c for c in pair["cells"] if c["mean_fluo"] < 300)
    positive = next(c for c in pair["cells"] if c["mean_fluo"] > 1000)

    def fix(cell, state):
        url = f"/api/pairs/{pair['id']}/cells/{cell['label']}"
        return client.patch(url, json={"manual_state": state}).json()

    assert fix(negative, "pos")["positives"] == 4
    after = fix(positive, "deleted")
    assert (after["total"], after["positives"], after["corrections"]) == (8, 3, 2)
    # Une nouvelle analyse retrouve les cellules corrigées au même endroit.
    again = analyse(client, db, project["id"], pair_ids=[pair["id"]])
    assert (again["pairs"][0]["total"], again["pairs"][0]["corrections"]) == (8, 2)
    assert fix(positive, None)["total"] == 9
    assert client.patch(f"/api/pairs/{pair['id']}/cells/1", json={"manual_state": "x"}).status_code == 422


def test_ajouter_une_cellule_manquee(client, db, project):
    done = analyse(client, db, project["id"])
    url = f"/api/pairs/{done['pairs'][0]['id']}"

    def counts():
        pair = client.get(url).json()
        return pair["total"], pair["positives"], pair["corrections"]

    assert client.post(f"{url}/cells", json={"x": 50, "y": 50, "diameter": 20}).status_code == 409
    assert client.post(f"{url}/cells", json={"x": -90, "y": 5, "diameter": 20}).status_code == 422
    added = client.post(f"{url}/cells", json={"x": 89, "y": 89, "diameter": 20})
    assert added.status_code == 201, added.text
    cell = added.json()
    assert cell["added"] and cell["core_fluo"] == pytest.approx(200, rel=0.05)
    assert cell["area_px"] == pytest.approx(314, rel=0.05)
    assert counts() == (10, 3, 1)  # mesurée comme les autres : ici, négative
    client.patch(f"{url}/cells/{cell['label']}", json={"manual_state": "pos"})
    assert counts() == (10, 4, 1)
    # Elle survit à une nouvelle analyse, avec son état.
    analyse(client, db, project["id"], pair_ids=[done["pairs"][0]["id"]])
    assert counts() == (10, 4, 1)
    label = next(c["label"] for c in client.get(url).json()["cells"] if c["added"])
    assert client.delete(f"{url}/cells/1").status_code == 404  # une cellule détectée s'écarte, sans s'effacer
    assert client.delete(f"{url}/cells/{label}").status_code == 204
    assert counts() == (9, 3, 0)


def test_visionneuse(client, db, project, tmp_path):
    pair = client.get(f"/api/pairs/{project['pairs'][0]['id']}").json()
    assert pair["cells"] == [] and pair["shift"] is None
    analyse(client, db, project["id"])
    for kind in ("gris", "fluo"):
        image = client.get(f"/api/pairs/{pair['id']}/image/{kind}?lo=0&hi=4095")
        assert image.headers["content-type"] == "image/png" and image.content[:4] == b"\x89PNG"
    gris, fluo = field(3, seed=1)
    pixel = client.get(f"/api/pairs/{pair['id']}/pixel?x=50&y=51").json()
    shift = client.get(f"/api/pairs/{pair['id']}").json()["shift"]
    assert pixel == {"gris": gris[51, 50], "fluo": fluo[51 + shift["dy"], 50 + shift["dx"]]}
    assert client.get(f"/api/pairs/{pair['id']}/pixel?x=9999&y=0").status_code == 422
    assert client.get(f"/api/files/{pair['gris_file_id']}/thumb").status_code == 200


def test_isolation_entre_utilisateurs(client, other, db, project):
    analyse(client, db, project["id"])
    pair, job = project["pairs"][0], client.get(f"/api/projects/{project['id']}").json()["job"]
    assert other.get("/api/projects").json() == []
    reads = [
        f"projects/{project['id']}", f"projects/{project['id']}/pairing", f"pairs/{pair['id']}",
        f"pairs/{pair['id']}/image/gris", f"pairs/{pair['id']}/pixel?x=1&y=1",
        f"files/{pair['gris_file_id']}/thumb", f"jobs/{job['id']}",
    ]  # fmt: skip
    for path in reads:
        assert client.get(f"/api/{path}").status_code == 200, path
        assert other.get(f"/api/{path}").status_code == 404, path
        assert TestClient(app).get(f"/api/{path}").status_code == 401, path
    assert other.delete(f"/api/projects/{project['id']}").status_code == 404
    assert other.delete(f"/api/pairs/{pair['id']}").status_code == 404
    assert other.post(f"/api/projects/{project['id']}/jobs", json={}).status_code == 404
    assert other.patch(f"/api/pairs/{pair['id']}/cells/1", json={"manual_state": "pos"}).status_code == 404
    assert other.delete(f"/api/pairs/{pair['id']}/cells/1").status_code == 404
    spot = {"x": 89, "y": 89, "diameter": 20}
    assert other.post(f"/api/pairs/{pair['id']}/cells", json=spot).status_code == 404
    mine = other.post("/api/projects", json={"name": "À moi"}).json()
    stolen = {
        "name": "x",
        "condition": "c",
        "gris_file_id": pair["gris_file_id"],
        "fluo_file_id": pair["fluo_file_id"],
    }
    assert other.post(f"/api/projects/{mine['id']}/pairs", json=[stolen]).status_code == 404


def test_connexion(client):
    anonymous = TestClient(app)
    bad = anonymous.post("/api/auth/login", json={"email": "marie@labo.fr", "password": "faux"})
    unknown = anonymous.post("/api/auth/login", json={"email": "x@y.fr", "password": PASSWORD})
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
    login = anonymous.post("/api/auth/login", json={"email": "Marie@labo.fr ", "password": PASSWORD})
    assert "HttpOnly" in login.headers["set-cookie"]
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_reprise_d_un_envoi(client, project, tmp_path):
    content = tiff(field()[0], tmp_path)
    start = {"name": "gros.tif", "size": len(content)}
    file = client.post(f"/api/projects/{project['id']}/files", json=start).json()
    url, headers = f"/api/files/{file['id']}/content", {"Content-Type": "application/octet-stream"}
    assert client.put(f"{url}?offset=0", content=content[:1000], headers=headers).json()["received"] == 1000
    conflict = client.put(f"{url}?offset=0", content=content[:1000], headers=headers)
    assert conflict.status_code == 409 and conflict.json()["detail"]["received"] == 1000
    resumed = client.post(f"/api/projects/{project['id']}/files", json=start).json()
    assert (resumed["id"], resumed["received"]) == (file["id"], 1000)
    end = client.put(f"{url}?offset=1000", content=content[1000:], headers=headers).json()
    assert (end["status"], end["info"]["width"]) == ("ready", 256)


def test_fichiers_refuses(client, project, tmp_path):
    def start(name, size=10):
        return client.post(f"/api/projects/{project['id']}/files", json={"name": name, "size": size})

    assert "Zeiss" in start("a.czi").json()["detail"]
    assert start("a.exe").status_code == 422
    assert start("a.tif", 10**12).status_code == 413
    fake = upload(client, project["id"], "../../faux.tif", b"MZ ceci n'est pas une image")
    assert fake.status_code == 422 and "faux.tif" in fake.json()["detail"]
    assert client.get(f"/api/projects/{project['id']}/pairing").json()["files"] == []


def test_fichier_multi_canaux(client, db, project, tmp_path):
    content = tiff(np.stack(field(4)), tmp_path, imagej=True, metadata={"axes": "CYX"})
    file = upload(client, project["id"], "multi.tif", content).json()
    assert (file["role"], file["info"]["n_channels"]) == ("multi", 2)
    (proposal,) = client.get(f"/api/projects/{project['id']}/pairing").json()["proposals"]
    assert proposal["gris_file_id"] == proposal["fluo_file_id"] == file["id"]
    body = {"name": "multi", "condition": "B", "gris_file_id": file["id"], "fluo_file_id": file["id"]}
    missing = client.post(f"/api/projects/{project['id']}/pairs", json=[body]).json()
    assert missing["created"] == 0 and missing["errors"]
    body |= {"gris_channel": "0", "fluo_channel": "1"}
    assert client.post(f"/api/projects/{project['id']}/pairs", json=[body]).json()["created"] == 1
    done = analyse(client, db, project["id"])
    assert next(p for p in done["pairs"] if p["name"] == "multi")["positives"] == 4


def test_suppression_definitive(client, db, project):
    analyse(client, db, project["id"])
    folder = get_settings().data_dir / project["id"]
    pair = project["pairs"][0]
    assert client.delete(f"/api/files/{pair['gris_file_id']}").status_code == 409
    assert client.delete(f"/api/pairs/{pair['id']}").status_code == 204
    assert not (folder / pair["id"]).exists() and len(list((folder / "files").glob("*.tif"))) == 2
    assert client.delete(f"/api/projects/{project['id']}").status_code == 204
    assert not folder.exists()
    assert db.scalar(select(Cell.label).limit(1)) is None


def test_annulation_et_verrou(client, db, project):
    job = client.post(f"/api/projects/{project['id']}/jobs", json={}).json()
    assert client.post(f"/api/projects/{project['id']}/jobs", json={}).status_code == 409
    assert client.delete(f"/api/projects/{project['id']}").status_code == 409
    assert client.post(f"/api/jobs/{job['id']}/cancel").json()["status"] == "cancelled"
    assert claim_next(db) is None
    assert [p["status"] for p in client.get(f"/api/projects/{project['id']}").json()["pairs"]] == [
        "new",
        "new",
    ]


def test_job_bloque_signale(client, db, project):
    job = client.post(f"/api/projects/{project['id']}/jobs", json={}).json()
    claimed = claim_next(db)
    claimed.heartbeat_at = datetime.now(UTC) - timedelta(minutes=11)
    db.commit()
    after = client.get(f"/api/jobs/{job['id']}").json()
    assert after["status"] == "failed" and "interrompue" in after["message"]


def test_un_job_n_est_pris_qu_une_fois(client, db, project):
    client.post(f"/api/projects/{project['id']}/jobs", json={})
    claimed = []

    def worker():
        with session_factory()() as session:
            claimed.append(claim_next(session))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(job is not None for job in claimed) == 1
    assert db.scalar(select(Job.status)) == "running"


def test_essais_de_mot_de_passe_limites(client):
    visitor = TestClient(app, client=("203.0.113.7", 1))
    wrong = {"email": "marie@labo.fr", "password": "faux"}
    assert [visitor.post("/api/auth/login", json=wrong).status_code for _ in range(11)] == [401] * 10 + [429]
    right = {"email": "marie@labo.fr", "password": PASSWORD}
    assert visitor.post("/api/auth/login", json=right).status_code == 429
    # Les autres adresses ne sont pas pénalisées, même pour le même compte.
    assert TestClient(app, client=("203.0.113.8", 1)).post("/api/auth/login", json=right).status_code == 200
