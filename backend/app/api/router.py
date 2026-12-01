"""API v1 router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import analysis, auth, chat, explorer, sessions, system

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(sessions.router)
api_router.include_router(chat.router)
api_router.include_router(explorer.router)
api_router.include_router(analysis.router)
api_router.include_router(system.router)
