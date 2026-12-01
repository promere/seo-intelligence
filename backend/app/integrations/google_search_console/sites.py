from typing import Any, Dict, List
from googleapiclient.errors import HttpError

from app.core.logging import logger
from app.integrations.base import GSCAPIError


def list_sites(service: Any) -> List[Dict[str, Any]]:
    """Returns list of sites accessible by the service account.

    Returns:
        [{'property_uri': str, 'permission_level': str, 'is_verified': bool}]
    """
    try:
        request = service.sites().list()
        response = request.execute()
        entries = response.get("siteEntry", [])
        results: List[Dict[str, Any]] = []
        for entry in entries:
            site_url = entry.get("siteUrl", "")
            perm = entry.get("permissionLevel", "unknown")
            is_verified = perm in (
                "siteOwner",
                "siteFullUser",
                "siteRestrictedUser",
                "siteUnverifiedUser",
            ) and perm != "siteUnverifiedUser"
            results.append({
                "property_uri": site_url,
                "permission_level": perm,
                "is_verified": is_verified,
            })
        return results
    except HttpError as error:
        logger.error("Failed to list GSC sites", status=error.resp.status, error=str(error))
        raise GSCAPIError(f"Failed to list Search Console sites: {error}") from error
    except Exception as exc:
        logger.error("Unexpected error listing GSC sites", exc_info=True)
        raise GSCAPIError(f"Unexpected error listing GSC sites: {exc}") from exc


def get_site(service: Any, site_url: str) -> Dict[str, Any]:
    """Retrieves site verification details for a specific site URL."""
    try:
        request = service.sites().get(siteUrl=site_url)
        response = request.execute()
        return {
            "property_uri": response.get("siteUrl", site_url),
            "permission_level": response.get("permissionLevel", "unknown"),
            "is_verified": response.get("permissionLevel") not in (None, "siteUnverifiedUser"),
        }
    except HttpError as error:
        logger.error("Failed to get GSC site details", site_url=site_url, status=error.resp.status)
        raise GSCAPIError(f"Failed to get site details: {error}") from error
    except Exception as exc:
        logger.error("Unexpected error retrieving site details", site_url=site_url, exc_info=True)
        raise GSCAPIError(f"Unexpected error getting site: {exc}") from exc
