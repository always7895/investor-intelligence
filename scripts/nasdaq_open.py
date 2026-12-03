"""api.nasdaq.com answers 403 to urllib's TLS fingerprint; curl_cffi (impersonate chrome, a yfinance dependency, pinned in requirements-ci.txt) passes.

`opener_for(url)` is a drop-in for urllib.request.urlopen(request, timeout=...): curl_cffi for api.nasdaq.com, urlopen for every other host.
The body is read in chunks and cut at MAX_BYTES, so the response size stays bounded (HTTP >= 300 raises urllib.error.HTTPError, redirects are not followed).
"""
from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

MAX_BYTES = 16 * 1024 * 1024


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def __enter__(self) -> "_Body":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        data, self._data = self._data, b""
        return data


def open_nasdaq(request: urllib.request.Request, timeout: float | None = None, max_bytes: int = MAX_BYTES) -> _Body:
    from curl_cffi import requests as curl_requests
    response = curl_requests.get(request.full_url, impersonate="chrome", timeout=timeout, allow_redirects=False, stream=True,
                                 headers={k: v for k, v in request.header_items()})
    try:
        if response.status_code >= 300:
            raise urllib.error.HTTPError(request.full_url, response.status_code, "HTTP error", None, None)
        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            body += chunk
            if len(body) > max_bytes:
                raise ValueError("PUBLIC_RESPONSE_SIZE_LIMIT")
        return _Body(bytes(body))
    finally:
        response.close()


def opener_for(url: str) -> Callable[..., Any]:
    return open_nasdaq if urllib.parse.urlsplit(url).hostname == "api.nasdaq.com" else urllib.request.urlopen
