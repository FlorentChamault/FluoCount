import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import select

from fluocount_api import secours, security, throttle
from fluocount_api.config import get_settings
from fluocount_api.main import app
from fluocount_api.models import Project, User

NEW = "un-autre-mot-de-passe"


@pytest.fixture(autouse=True)
def fresh_throttle():
    throttle._failures.clear()


@pytest.fixture
def admin(client, db):
    db.scalar(select(User)).is_admin = True
    db.commit()
    return client


def accept(token, password=NEW):
    browser = TestClient(app)
    answer = browser.post("/api/auth/link", json={"token": token, "password": password})
    return browser, answer.status_code


def login(email, password):
    return TestClient(app).post("/api/auth/login", json={"email": email, "password": password}).status_code


def test_premier_lancement(db):
    browser = TestClient(app)
    assert browser.get("/api/auth/setup").json() == {"needed": True}
    body = {"code": "AAAA-AAAA", "email": " Marie@Labo.fr ", "password": PASSWORD}
    assert browser.post("/api/auth/setup", json=body).status_code == 403
    body["code"] = f"{security.SETUP_CODE[:4]}-{security.SETUP_CODE[4:]}".lower()
    assert browser.post("/api/auth/setup", json=body | {"password": "court"}).status_code == 422
    created = browser.post("/api/auth/setup", json=body)
    assert created.status_code == 201
    assert (created.json()["email"], created.json()["is_admin"]) == ("marie@labo.fr", True)
    assert browser.get("/api/users").status_code == 200  # déjà connectée
    # Le code ne sert plus à rien ensuite.
    assert browser.get("/api/auth/setup").json() == {"needed": False}
    assert browser.post("/api/auth/setup", json=body | {"email": "x@y.fr"}).status_code == 409


def test_code_d_installation_protege_des_essais():
    body = {"code": "AAAA-AAAA", "email": "a@b.fr", "password": PASSWORD}
    codes = [TestClient(app).post("/api/auth/setup", json=body).status_code for _ in range(11)]
    assert codes == [403] * 10 + [429]


def test_compte_cree_par_l_environnement(db, monkeypatch):
    monkeypatch.setenv("FLUOCOUNT_ADMIN_EMAIL", "chef@labo.fr")
    monkeypatch.setenv("FLUOCOUNT_ADMIN_PASSWORD", PASSWORD)
    get_settings.cache_clear()
    with TestClient(app) as browser:
        assert browser.get("/api/auth/setup").json() == {"needed": False}
    assert login("chef@labo.fr", PASSWORD) == 200
    # Le compte a changé d'adresse : un redémarrage ne le recrée pas.
    db.scalar(select(User)).email = "nouvelle@labo.fr"
    db.commit()
    with TestClient(app):
        assert login("chef@labo.fr", PASSWORD) == 401


def test_invitation(admin):
    link = admin.post("/api/users", json={"email": "Paul@Labo.fr"}).json()
    assert admin.post("/api/users", json={"email": "paul@labo.fr"}).status_code == 409
    assert admin.post("/api/users", json={"email": "pas une adresse"}).status_code == 422
    assert login("paul@labo.fr", "") == 401
    state = TestClient(app).post("/api/auth/link/check", json={"token": link["token"]}).json()
    assert state == {"email": "paul@labo.fr", "first_time": True}
    paul, status = accept(link["token"])
    assert status == 200 and paul.get("/api/auth/me").json()["is_admin"] is False
    assert paul.get("/api/users").status_code == 403
    assert accept(link["token"])[1] == 404  # usage unique
    accounts = admin.get("/api/users").json()
    assert [(a["email"], a["status"]) for a in accounts][1] == ("paul@labo.fr", "active")


def test_mot_de_passe_oublie_et_desactivation(admin):
    paul, _ = accept(admin.post("/api/users", json={"email": "paul@labo.fr"}).json()["token"])
    url = f"/api/users/{paul.get('/api/auth/me').json()['id']}"
    old = admin.post(f"{url}/link").json()["token"]
    link = admin.post(f"{url}/link").json()["token"]
    assert accept(old)[1] == 404  # remplacé par le suivant
    assert paul.get("/api/auth/me").status_code == 200  # rien ne change tant que le lien n'a pas servi
    assert accept(link, "encore-un-mot-de-passe")[1] == 200
    assert paul.get("/api/auth/me").status_code == 401
    assert (login("paul@labo.fr", NEW), login("paul@labo.fr", "encore-un-mot-de-passe")) == (401, 200)
    link = admin.post(f"{url}/link").json()["token"]
    assert admin.patch(url, json={"active": False}).json()["status"] == "disabled"
    assert login("paul@labo.fr", "encore-un-mot-de-passe") == 401 and accept(link)[1] == 404
    assert admin.post(f"{url}/link").status_code == 409
    admin.patch(url, json={"active": True})
    assert login("paul@labo.fr", "encore-un-mot-de-passe") == 200


def test_il_reste_toujours_un_administrateur(admin):
    mine = f"/api/users/{admin.get('/api/auth/me').json()['id']}"
    for change in ({"is_admin": False}, {"active": False}):
        assert admin.patch(mine, json=change).status_code == 409
    assert admin.delete(mine).status_code == 409
    paul, _ = accept(admin.post("/api/users", json={"email": "p@labo.fr", "is_admin": True}).json()["token"])
    assert paul.patch(mine, json={"is_admin": False}).json()["is_admin"] is False
    assert admin.get("/api/users").status_code == 403


def test_supprimer_un_compte_efface_ses_images(admin, db):
    paul, _ = accept(admin.post("/api/users", json={"email": "paul@labo.fr"}).json()["token"])
    project = paul.post("/api/projects", json={"name": "À effacer"}).json()["id"]
    paul.post(f"/api/projects/{project}/files", json={"name": "a.tif", "size": 10})
    file = paul.post(f"/api/projects/{project}/files", json={"name": "a.tif", "size": 10}).json()
    paul.put(f"/api/files/{file['id']}/content?offset=0", content=b"12345")
    folder = get_settings().data_dir / project
    assert folder.exists()
    row = admin.get("/api/users").json()[1]
    assert (row["n_projects"], row["used_bytes"]) == (1, 5)
    assert admin.get(f"/api/projects/{project}").status_code == 404  # même l'administrateur
    assert admin.delete(f"/api/users/{row['id']}").status_code == 204
    assert not folder.exists() and db.scalar(select(Project)) is None
    assert paul.get("/api/auth/me").status_code == 401


def test_mon_compte(client):
    elsewhere = TestClient(app)
    elsewhere.post("/api/auth/login", json={"email": "marie@labo.fr", "password": PASSWORD})
    change = {"current_password": "faux", "password": NEW, "email": "m@labo.fr"}
    assert client.patch("/api/auth/me", json=change).status_code == 403
    assert client.patch("/api/auth/me", json=change | {"current_password": PASSWORD}).status_code == 200
    assert client.get("/api/auth/me").json()["email"] == "m@labo.fr"
    assert elsewhere.get("/api/auth/me").status_code == 401
    assert (login("marie@labo.fr", PASSWORD), login("m@labo.fr", NEW)) == (401, 200)


def test_acces_de_secours(client, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["secours", "inconnu@labo.fr"])
    assert secours.main() == 1 and "marie@labo.fr" in capsys.readouterr().err
    monkeypatch.setattr("sys.argv", ["secours", "Marie@labo.fr"])
    assert secours.main() == 0
    token = capsys.readouterr().out.split("/compte/lien#")[1].split()[0]
    assert accept(token)[1] == 200
