"""Bounded JSON transport; no credentials in errors."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

class IntegrationUnavailable(Exception):
    """Redacted transport/configuration failure."""


class ScopeDenied(Exception):
    """Trusted identity did not match the configured pilot."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post_json(url: str, payload: dict, headers: dict) -> dict:
    # Do not inherit proxy settings or follow redirects carrying credentials.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    request = Request(url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with opener.open(request, timeout=15) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise IntegrationUnavailable("Integration request unavailable") from None
