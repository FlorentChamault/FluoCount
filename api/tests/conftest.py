"""Tests sur un vrai Postgres : FLUOCOUNT_TEST_DATABASE_URL, base dédiée et vidée à chaque test."""

import os
from pathlib import Path

import numpy as np
import pytest
import tifffile
from scipy import ndimage

URL = os.environ.get("FLUOCOUNT_TEST_DATABASE_URL")
if not URL:
    pytest.skip("FLUOCOUNT_TEST_DATABASE_URL absente", allow_module_level=True)
os.environ["FLUOCOUNT_DATABASE_URL"] = URL

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from fluocount_api.config import get_settings  # noqa: E402
from fluocount_api.db import get_engine, session_factory  # noqa: E402
from fluocount_api.main import app  # noqa: E402
from fluocount_api.models import Base, User  # noqa: E402
from fluocount_api.queue import claim_next  # noqa: E402
from fluocount_api.security import hash_password  # noqa: E402

PASSWORD = "motdepasse-de-test"


@pytest.fixture(scope="session", autouse=True)
def schema():
    command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setenv("FLUOCOUNT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLUOCOUNT_ADMIN_EMAIL", "")
    get_settings.cache_clear()
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
def db():
    with session_factory()() as session:
        yield session


def _login(db, email):
    db.add(User(email=email, password_hash=hash_password(PASSWORD)))
    db.commit()
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def client(db):
    return _login(db, "marie@labo.fr")


@pytest.fixture
def other(db):
    return _login(db, "autre@labo.fr")


def field(n_positive=3, seed=0):
    """Neuf cellules sur une grille, dont `n_positive` fluorescentes, en 12 bits."""
    rng = np.random.default_rng(seed)
    gris, fluo = np.full((256, 256), 1500.0), np.full((256, 256), 200.0)
    yy, xx = np.mgrid[:256, :256]
    for index, (y, x) in enumerate((y, x) for y in (50, 128, 206) for x in (50, 128, 206)):
        disc = (yy - y) ** 2 + (xx - x) ** 2 < 15**2
        gris[disc] = 2600
        fluo[disc] = 2000 if index < n_positive else 240
    noisy = (ndimage.gaussian_filter(i, 1) + rng.normal(0, s, i.shape) for i, s in ((gris, 25), (fluo, 8)))
    return tuple(i.astype(np.uint16) for i in noisy)


def tiff(data, folder: Path, **options) -> bytes:
    path = folder / "envoi.tif"
    tifffile.imwrite(path, data, **options)
    return path.read_bytes()


def upload(client, project_id, name, content, chunk=40_000):
    file = client.post(f"/api/projects/{project_id}/files", json={"name": name, "size": len(content)})
    assert file.status_code == 201, file.text
    file = file.json()
    for offset in range(file["received"], len(content), chunk):
        response = client.put(
            f"/api/files/{file['id']}/content?offset={offset}",
            content=content[offset : offset + chunk],
            headers={"Content-Type": "application/octet-stream"},
        )
        if response.status_code != 200:
            return response
    return response


class FakeSegmenter:
    name = "seuillage-test"

    def __call__(self, image, params):
        return ndimage.label(ndimage.gaussian_filter(image, 1) > 0.5)[0].astype(np.int32)


def work(db):
    """Joue le rôle du worker, sans Cellpose."""
    from fluocount_worker.run_job import run_job

    job = claim_next(db)
    assert job is not None
    run_job(db, job, FakeSegmenter)


@pytest.fixture
def project(client, tmp_path):
    """Projet avec deux paires (3 et 6 positives sur 9), pas encore analysées."""
    project = client.post("/api/projects", json={"name": "Transfection"}).json()
    params = project["params"] | {"area_min": 50}
    client.patch(f"/api/projects/{project['id']}", json={"params": params})
    for index, positives in ((1, 3), (2, 6)):
        gris, fluo = field(positives, seed=index)
        upload(client, project["id"], f"champ{index}_gris.tif", tiff(gris, tmp_path))
        upload(client, project["id"], f"champ{index}_fluo.tif", tiff(fluo, tmp_path))
    proposals = client.get(f"/api/projects/{project['id']}/pairing").json()["proposals"]
    body = [
        {k: p[k] for k in ("name", "gris_file_id", "fluo_file_id")} | {"condition": "Traité"}
        for p in proposals
    ]
    created = client.post(f"/api/projects/{project['id']}/pairs", json=body).json()
    assert created == {"created": 2, "errors": []}
    return client.get(f"/api/projects/{project['id']}").json()
