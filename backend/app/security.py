"""
API key authentication and rate limiting for the FastAPI backend.
"""
from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader
from slowapi import Limiter
from slowapi.util import get_remote_address

from .config import settings

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def verify_api_key(api_key: str = Security(_api_key_header)) -> str:
    """Require a matching X-API-Key header. Fails closed: if API_KEY is not
    configured on the server, every request is rejected rather than allowed.
    """
    if not settings.API_KEY or api_key != settings.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
        )
    return api_key


# One shared limiter, keyed by client IP. An API key is necessarily embedded
# in the public frontend bundle (it's a browser SPA, not a server-to-server
# client), so it cannot by itself stop abuse - rate limiting is the real
# control here; the key mainly gates out casual/automated scanning.
limiter = Limiter(key_func=get_remote_address)
