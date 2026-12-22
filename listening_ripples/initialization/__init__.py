from fastapi import APIRouter
from listening_ripples.monitoring.api import router as monitoring_router
from listening_ripples.users import api as user_api
from listening_ripples.monitoring.preferences import router as settings_router
from listening_ripples.monitoring.push import router as push_router

api_router = APIRouter()

api_router.include_router(user_api.router)
api_router.include_router(monitoring_router)
api_router.include_router(settings_router)
api_router.include_router(push_router)
