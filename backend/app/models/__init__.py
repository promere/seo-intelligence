"""SQLAlchemy models for Promere SEO Intelligence Phase 1."""

from app.core.database import Base
from app.models.project import Project
from app.models.cannibalization import CannibalizationReview, PreferredLandingPage
from app.models.topics import TopicCluster, TopicOverride, TopicEvent
from app.models.audit import AuditFinding, AuditReview, CrawlRun, CrawlURL
from app.models.analysis import AnalysisJob
from app.models.gsc import (
    GSCPropertyDaily,
    GSCKeywordDaily,
    GSCPageDaily,
    GSCKeywordPageDaily,
    GSCCountryDaily,
    GSCDeviceDaily,
    SyncPartition,
)
from app.models.intelligence import KeywordGroup, KeywordProfile
from app.models.opportunities import OpportunityAnalysis, OpportunityReview, OptimizationAction
from app.models.jobs import SyncJob, JobRun

__all__ = [
    "Base",
    "AnalysisJob",
    "AuditFinding",
    "AuditReview",
    "CrawlRun",
    "CrawlURL",
    "TopicCluster",
    "TopicOverride",
    "TopicEvent",
    "CannibalizationReview",
    "PreferredLandingPage",
    "OpportunityAnalysis",
    "OpportunityReview",
    "OptimizationAction",
    "KeywordGroup",
    "KeywordProfile",
    "Project",
    "GSCPropertyDaily",
    "GSCKeywordDaily",
    "GSCPageDaily",
    "GSCKeywordPageDaily",
    "GSCCountryDaily",
    "GSCDeviceDaily",
    "SyncPartition",
    "SyncJob",
    "JobRun",
]
from app.models.indexing import Inspection, InspectionBudget, InspectionJob, InspectionReview, InspectionReviewEvent, InventorySource

from app.models.content import ActionEvaluation, ActionLifecycle, ContentBrief, InvestigationReview, WebsiteChange



from app.models.reporting import CommandDecision, ReportDefinition
from app.models.operations import CrawlText, LocalTask, Notification, NotificationEvent, OperationsSetting, ReportArtifact, SavedView
