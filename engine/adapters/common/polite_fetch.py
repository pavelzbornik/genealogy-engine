"""One GET through the shared brake, for adapters that need no cookies, retries or streaming."""
from __future__ import annotations

import urllib.request
from typing import Mapping


def polite_get(url: str, *, headers: Mapping[str, str], timeout: float) -> bytes:
    """The body of `url`. The brake paces the request and exits with code 3 on a stopped or script-banned site, and when
    the site refuses this request (429, 503, or 403 on anything but an image). Other HTTP errors reach the caller, and
    nothing is retried."""
    from . import brake  # noqa: F401 - patches http.client with the shared brake

    request = urllib.request.Request(url, headers=dict(headers))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()
