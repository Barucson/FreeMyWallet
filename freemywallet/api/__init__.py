"""HTTP API: one router per subject, all under /api. Routes stay thin:
read the input, call a service, return JSON."""

from fastapi import APIRouter

from . import checkins, goals, plans, settings, transactions

router = APIRouter(prefix="/api")
for module in (plans, checkins, transactions, settings, goals):
    router.include_router(module.router)
