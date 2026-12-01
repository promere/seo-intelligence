from fastapi import APIRouter

from app.api.v1.trends import router as trends_router
from app.api.v1.cannibalization import router as cannibalization_router
from app.api.v1.topics import router as topics_router
from app.api.v1.global_search import router as search_router
from app.api.v1.operations import router as operations_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.command import router as command_router
from app.api.v1.reports import router as reports_router
from app.api.v1.investigations import router as investigations_router
from app.api.v1.evaluation import router as evaluation_router
from app.api.v1.changes import router as changes_router
from app.api.v1.content import router as content_router
from app.api.v1.indexing import router as indexing_router
from app.api.v1.audit import router as audit_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.gsc import properties_router, router as gsc_router
from app.api.v1.intelligence import router as intelligence_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.keywords import router as keywords_router
from app.api.v1.opportunities import router as opportunities_router
from app.api.v1.pages import router as pages_router
from app.api.v1.projects import router as projects_router

api_v1_router = APIRouter()

# Include feature routers
api_v1_router.include_router(projects_router)
api_v1_router.include_router(gsc_router)
api_v1_router.include_router(properties_router)
api_v1_router.include_router(dashboard_router)
api_v1_router.include_router(keywords_router)
api_v1_router.include_router(pages_router)
api_v1_router.include_router(jobs_router)

api_v1_router.include_router(intelligence_router)
api_v1_router.include_router(opportunities_router)

api_v1_router.include_router(trends_router)

api_v1_router.include_router(cannibalization_router)

api_v1_router.include_router(topics_router)

api_v1_router.include_router(audit_router)

api_v1_router.include_router(indexing_router)

api_v1_router.include_router(content_router)

api_v1_router.include_router(changes_router)

api_v1_router.include_router(evaluation_router)

api_v1_router.include_router(investigations_router)

api_v1_router.include_router(command_router)
api_v1_router.include_router(reports_router)

api_v1_router.include_router(search_router)
api_v1_router.include_router(operations_router)
api_v1_router.include_router(notifications_router)
