import os
from typing import Any
import httplib2
from google.oauth2 import service_account
from googleapiclient.discovery import build
import google_auth_httplib2

from app.core.logging import logger
from app.integrations.base import GSCAuthenticationError

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]


def get_gsc_service(credentials_path: str) -> Any:
    """Load service account from JSON file and return authorized

    google-api-python-client service for Search Console.
    Scopes: ['https://www.googleapis.com/auth/webmasters.readonly']
    Raises FileNotFoundError if path doesn't exist.
    Raises ValueError if credentials are invalid.
    Never logs credential content.
    """
    if not credentials_path:
        raise ValueError("Credentials path cannot be empty")

    if not os.path.exists(credentials_path):
        raise FileNotFoundError(f"Search Console credentials file not found: {credentials_path}")

    try:
        credentials = service_account.Credentials.from_service_account_file(
            credentials_path,
            scopes=SCOPES,
        )
        http_client = httplib2.Http(timeout=60)
        authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http_client)

        service = build(
            "searchconsole",
            "v1",
            http=authorized_http,
            cache_discovery=False,
        )
        return service
    except (FileNotFoundError, ValueError):
        raise
    except Exception as exc:
        logger.error("Failed to construct Google Search Console service client", exc_info=False)
        raise ValueError(f"Could not initialize Google Search Console client: {exc}") from exc


def validate_credentials(credentials_path: str) -> bool:
    """Returns True if credentials file is valid and service can be built."""
    if not credentials_path or not os.path.exists(credentials_path):
        return False
    try:
        service = get_gsc_service(credentials_path)
        return service is not None
    except Exception:
        return False
