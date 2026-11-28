"""Shared settings for every outgoing call to a public API.

Every provider file uses this client instead of calling httpx directly, so that
all calls get the same timeout, retries, politeness delay and User-Agent.
"""

import logging
import time

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "airport-investment-agent/0.1 (research prototype)"
TIMEOUT_SECONDS = 120
MAX_ATTEMPTS = 3
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}   # temporary server errors


class HttpClient:
    """An HTTP session (keeps cookies) with retries and an optional delay between calls."""

    def __init__(self, min_seconds_between_calls: float = 0.0):
        self.min_seconds_between_calls = min_seconds_between_calls
        self._last_call_time = 0.0
        self._session = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT_SECONDS,
            follow_redirects=True,
        )

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        return self._request("POST", url, **kwargs)

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_politely()
            try:
                response = self._session.request(method, url, **kwargs)
                if response.status_code not in RETRY_STATUS_CODES:
                    response.raise_for_status()   # 4xx errors are not retried
                    return response
                problem = f"HTTP {response.status_code}"
            except (httpx.TimeoutException, httpx.TransportError) as error:
                problem = type(error).__name__

            if attempt == MAX_ATTEMPTS:
                raise RuntimeError(f"{method} {url} failed after {MAX_ATTEMPTS} attempts ({problem})")
            backoff = 2 ** attempt
            log.warning("%s %s -> %s, retrying in %ss", method, url, problem, backoff)
            time.sleep(backoff)

    def _wait_politely(self) -> None:
        elapsed = time.monotonic() - self._last_call_time
        if elapsed < self.min_seconds_between_calls:
            time.sleep(self.min_seconds_between_calls - elapsed)
        self._last_call_time = time.monotonic()
