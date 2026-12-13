from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .db import session_factory
from .routes import auth, files, jobs, pairs, projects, users
from .security import Db, announce_setup, ensure_admin


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    with session_factory()() as db:
        ensure_admin(db)
        announce_setup(db)
    yield


app = FastAPI(
    title="FluoCount", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json"
)  # Swagger UI chargerait ses scripts depuis un CDN : désactivé
api = APIRouter(prefix="/api")
for module in (auth, users, projects, files, pairs, jobs):
    api.include_router(module.router)


@api.get("/health")
def health(db: Db) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


app.include_router(api)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    first = error.errors()[0]
    where = ".".join(str(p) for p in first["loc"][1:])
    return JSONResponse({"detail": f"Valeur incorrecte ({where}) : {first['msg']}"}, status_code=422)
