from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from core import config
from core.security import local_csrf_and_security_middleware
from repositories.migrations import init_db
from routers import (
    agenda,
    budgets,
    categories,
    closures,
    customize,
    entries,
    goals,
    home,
    house,
    notes,
    pages,
    plans,
    quick_add,
    settings,
    settlements,
    shopping,
    undo,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="Nosso Caderninho (Nossas Finanças)", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.middleware("http")(local_csrf_and_security_middleware)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")

app.include_router(pages.router)
app.include_router(entries.router)
app.include_router(settings.router)
app.include_router(goals.router)
app.include_router(budgets.router)
app.include_router(notes.router)
app.include_router(categories.router)
app.include_router(undo.router)
app.include_router(settlements.router)
app.include_router(closures.router)
app.include_router(quick_add.router)
app.include_router(customize.router)
app.include_router(home.router)
app.include_router(shopping.router)
app.include_router(house.router)
app.include_router(plans.router)
app.include_router(agenda.router)
