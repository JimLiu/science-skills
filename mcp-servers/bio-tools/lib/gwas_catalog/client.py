"""Throttled HTTP client for the NHGRI-EBI GWAS Catalog REST API v2 (JSON).

Politeness: requests to the host are spaced at least min_interval_s apart across
the process (default 0.5 s -> <= 2 requests/s), and a 429/5xx response or a
transport error is retried at most once.

Time: a request with its retry, or all the requests made inside `call_budget`,
get `call_budget_s`. That is not a hard limit. The DNS lookup has no timeout.
urllib3 starts the connect timeout again for each IP address it tries, for the
TLS handshake and for a proxy's reply, and the read timeout again for each chunk
it reads. requests starts both again for each redirect.

The v2 API (https://www.ebi.ac.uk/gwas/rest/api/v2) serves flat JSON records
(snake_case fields, efo_traits/mapped_genes embedded inline) instead of the
HAL link-follow shapes of the v1 API. Quirk: unknown query parameters are
silently IGNORED (an unrecognized filter returns the entire 1.1M-row
association table), so callers must only send known-good filter names.
"""
from __future__ import annotations

import contextlib
import json
import math
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

import requests
from urllib3.util.timeout import Timeout

from mcp_servers_common.ratelimit import pace, retry_after_seconds

BASE_URL = "https://www.ebi.ac.uk/gwas/rest/api/v2"
USER_AGENT = "gwas-catalog/0.1 (bio-tools fleet; python-requests)"



CALL_S = 45.0
MIN_TRY_S = 5.0


class GwasApiError(RuntimeError):
    """Unrecoverable API or transport error."""


class OutOfTime(GwasApiError):
    """The time for the request, or for its call's budget, ran out."""


class NotFound(GwasApiError):
    """HTTP 404 for a resource."""


@dataclass
class TransportStats:
    requests: int = 0
    bytes_downloaded: int = 0
    raw_bodies: list = field(default_factory=list)


class GwasClient:
    """Throttled, bounded-retry GET-only client returning parsed JSON."""

    RETRY_STATUSES = {429, 500, 502, 503, 504}

    def __init__(self, base_url: str = BASE_URL, min_interval_s: float = 0.5,
                 timeout_s: float = 30.0, max_retries: int = 2,
                 capture_raw: bool = False, session: requests.Session | None = None,
                 call_budget_s: float = CALL_S,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.base_url = base_url.rstrip("/")
        self.min_interval_s = min_interval_s
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.call_budget_s = call_budget_s
        self._clock = clock
        self._sleep = sleep
        self._deadline = math.inf
        self.capture_raw = capture_raw
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json",
                                     "User-Agent": USER_AGENT})
        self.stats = TransportStats()

    def _throttle(self) -> None:




        pace(BASE_URL, self.min_interval_s)

    @contextlib.contextmanager
    def call_budget(self) -> Iterator[None]:
        """Requests made inside share `call_budget_s` seconds from now; one that
        finds under MIN_TRY_S of them left (`timeout_s` for a `whole_try` one)
        raises OutOfTime without sending. Outside, each request gets that long
        for itself. The deadline is kept on the client: never share a client
        between simultaneous tool calls, or nest this (leaving the inner one
        clears the outer's)."""
        self._deadline = self._clock() + self.call_budget_s
        try:
            yield
        finally:
            self._deadline = math.inf

    def get_json(self, path: str, params: dict | None = None,
                 whole_try: bool = False):
        """GET ``path`` (relative to base_url) and parse JSON.

        Raises NotFound on HTTP 404, OutOfTime when the time runs out, and
        GwasApiError on any other failure. `whole_try` sends a try only while
        `timeout_s` is left for it.
        """
        url = path if path.startswith("http") else self.base_url + path
        start = self._clock()
        stop = min(start + self.call_budget_s, self._deadline)
        need = self.timeout_s if whole_try else MIN_TRY_S
        tries, wait, cut = 0, 0.0, False
        reason = "the call's time limit ran out before the next request"
        while (tries < self.max_retries
               and stop - self._clock() - wait >= need):
            self._sleep(wait)
            self._throttle()
            tries += 1
            wait = backoff = min(2 ** (tries - 1), 4)
            try:


                resp = self.session.get(url, params=params, timeout=Timeout(
                    connect=self.timeout_s, read=self.timeout_s,
                    total=max(round(stop - self._clock(), 1), 0.1)))
            except requests.RequestException as exc:
                reason = f"{type(exc).__name__}: {exc}"

                cut = isinstance(exc, requests.Timeout) or "timed out" in reason
                continue
            cut = False
            self.stats.requests += 1
            self.stats.bytes_downloaded += len(resp.content)
            if resp.status_code == 404:
                raise NotFound(url)
            if resp.status_code in self.RETRY_STATUSES:
                reason = f"HTTP {resp.status_code}"
                asked = resp.headers.get("Retry-After", "")
                wait = retry_after_seconds(asked, backoff, cap=5.0)
                continue
            if resp.status_code != 200:
                raise GwasApiError(f"HTTP {resp.status_code} for {url}: {resp.text[:300]}")
            try:
                payload = resp.json()
            except json.JSONDecodeError as exc:
                raise GwasApiError(f"non-JSON body from {url}") from exc
            if self.capture_raw:
                self.stats.raw_bodies.append(resp.text)
            return payload
        now = self._clock()
        began = min(start, self._deadline - self.call_budget_s)



        reason = re.sub(
            r" with url: \S+| \((?:connect|read) timeout=[\d.]+\)", "", reason)
        head = (f"This GWAS Catalog call stopped after {now - began:.0f} s and "
                "returned no records. The query itself is probably fine. ")
        out_of_time = tries < self.max_retries or (cut and stop - now < MIN_TRY_S)
        if out_of_time or cut:
            raise (OutOfTime if out_of_time else GwasApiError)(
                head + "The catalog, or the network to it, is slow or not "
                "answering. Try the tool once more, with a smaller max_records "
                "if it takes one. If it fails again, tell the user the GWAS "
                "Catalog is too slow or not answering right now, and to try "
                f"again later. Reason: {reason}")
        raise GwasApiError(
            head + "The catalog, or this computer's network or proxy, failed the "
            "request. Try the tool once more. If it fails again, tell the user "
            "the GWAS Catalog may be down or blocked by their network, and give "
            f"them this reason: {reason}")
