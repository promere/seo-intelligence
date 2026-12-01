import math
import uuid
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Dict, Generic, List, Literal, Optional, TypeVar
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    page_size: int
    total_pages: int

    @classmethod
    def create(cls, items: List[T], total: int, page: int, page_size: int) -> "PaginatedResponse[T]":
        total_pages = math.ceil(total / page_size) if page_size > 0 else 0
        return cls(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )


class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    primary_domain: str = Field(..., min_length=1, max_length=255)
    gsc_property_id: str = Field(..., min_length=1)
    gsc_property_type: Literal["domain", "url-prefix"]
    platform: str = "other"
    timezone: str = "Etc/UTC"
    status: Literal["active", "paused", "archived"] = "active"
    settings: Dict[str, Any] = Field(default_factory=dict)


def validate_timezone(value: Optional[str]) -> Optional[str]:
    if value is not None:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use a valid IANA time zone, such as Etc/UTC.") from exc
    return value


class ProjectCreate(ProjectBase):
    @model_validator(mode="after")
    def validate_property(self):
        uri = self.gsc_property_id
        if self.gsc_property_type == "domain":
            host = uri.removeprefix("sc-domain:")
            if not uri.startswith("sc-domain:") or not host or any(
                char.isspace() or char in "/:@?#" for char in host
            ):
                raise ValueError("Enter a domain property such as sc-domain:example.com.")
        else:
            url = urlsplit(uri)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.fragment:
                raise ValueError("Enter an HTTP or HTTPS URL-prefix property without credentials or a fragment.")
        return self

    _validate_timezone = field_validator("timezone")(validate_timezone)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    primary_domain: Optional[str] = Field(None, min_length=1, max_length=255)
    gsc_property_id: Optional[str] = None
    gsc_property_type: Optional[Literal["domain", "url-prefix"]] = None
    platform: Optional[str] = None
    timezone: Optional[str] = None
    status: Optional[Literal["active", "paused", "archived"]] = None
    settings: Optional[Dict[str, Any]] = None

    _validate_timezone = field_validator("timezone")(validate_timezone)


class ProjectResponse(ProjectBase):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    has_credentials: bool = False

    model_config = ConfigDict(from_attributes=True)
