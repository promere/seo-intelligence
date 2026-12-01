from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings


class SecurityMiddleware(BaseHTTPMiddleware):
    """
    1. Origin check for state-changing requests (POST, PUT, DELETE, PATCH)
       - If Origin header is present, it must match ALLOWED_ORIGINS config
       - Also require X-Requested-With: XMLHttpRequest header
       - Return 403 if either check fails
       - GET, HEAD, OPTIONS requests are not checked (read-only)

    2. Add security headers to all responses:
       - X-Content-Type-Options: nosniff
       - X-Frame-Options: DENY
       - Referrer-Policy: strict-origin-when-cross-origin
       - Content-Security-Policy: default-src 'self'
    """

    STATE_CHANGING_METHODS = {"POST", "PUT", "DELETE", "PATCH"}

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        method = request.method.upper()

        if method in self.STATE_CHANGING_METHODS:
            origin = request.headers.get("origin")
            if origin:
                normalized_origin = origin.rstrip("/").lower()
                allowed = [o.rstrip("/").lower() for o in settings.allowed_origins]
                if normalized_origin not in allowed:
                    return JSONResponse(
                        status_code=403,
                        content={"detail": f"Origin '{origin}' not permitted by cross-origin policy."},
                    )

            x_requested_with = request.headers.get("x-requested-with", "")
            if x_requested_with.lower() != "xmlhttprequest":
                return JSONResponse(
                    status_code=403,
                    content={"detail": "State-changing requests require 'X-Requested-With: XMLHttpRequest' header."},
                )

        response = await call_next(request)

        # Append security headers to all responses
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'")

        return response
