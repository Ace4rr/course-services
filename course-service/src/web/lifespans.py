import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from fastapi import FastAPI
from src.infrastructure.redis_client import redis_adapter
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan_service_router(app: FastAPI):
    logger.debug("Lifespan (service router) startup")
    yield
    logger.debug("Lifespan (service router) shutdown")


@asynccontextmanager
async def lifespan_app(app: FastAPI) -> AsyncIterator[None]:
    logger.debug("Lifespan (app) startup")
    await redis_adapter.connect()
    yield
    await redis_adapter.close()
    logger.debug("Lifespan (app) shutdown")
