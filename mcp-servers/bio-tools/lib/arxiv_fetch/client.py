"""Throttled, retrying GET client for the arXiv Atom API.

Politeness: the arXiv API terms of use ask for no more than one request
every 3 seconds from a client — one client instance enforces that interval.
Budget discipline: request timeout 20 s, at most ONE retry (on a status in
RETRY_STATUSES, a transport error or a body that is not XML; none if
Retry-After asks, in seconds, for over 10 s), and one 45 s deadline per call
that caps each attempt's timeout, because the app ends a tool call at 60 s.
"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

import requests

from mcp_servers_common.ratelimit import retry_after_seconds
from mcp_servers_common.ua import product_ua

BASE_URL = "https://export.arxiv.org/api/query"



USER_AGENT = product_ua(include_email=False)


class ArxivApiError(RuntimeError):
    """Unrecoverable API or transport error."""



ADVICE = (
    "Calling again at once rarely works. This may be one of arXiv's bad "
    "spells, which usually pass within an hour or two, or a problem with this "
    "computer's network or proxy. Try later, in as few calls as you can "
    "(arxiv_get_papers takes up to 100 ids at once), or tell the user if "
    "arXiv is needed now.")


class ArxivClient:
    RETRY_STATUSES = {429, 500, 502, 503, 504}



    MAX_WAIT_S = 10.0

    def __init__(self, base_url: str = BASE_URL, min_interval_s: float = 3.0,
                 timeout_s: float = 20.0, max_attempts: int = 2,
                 session: requests.Session | None = None,
                 budget_s: float = 45.0):
        self.base_url = base_url
        self.min_interval_s = min_interval_s
        self.timeout_s = timeout_s
        self.max_attempts = max_attempts
        self.budget_s = budget_s
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last_request_t = 0.0

    def query(self, params: dict) -> ET.Element:
        """GET the query endpoint; return the parsed Atom feed root."""
        start = time.monotonic()
        deadline = start + self.budget_s
        retry_at = 0.0
        attempts = 0
        last_err: Exception | None = None
        failure = ""
        for attempt in range(self.max_attempts):
            now = time.monotonic()
            wait = max(0.0, retry_at - now,
                       self._last_request_t + self.min_interval_s - now)
            left = deadline - now - wait


            if wait > self.MAX_WAIT_S or left < 5.0:
                break
            if wait > 0:
                time.sleep(wait)
            attempts = attempt + 1
            try:


                resp = self.session.get(self.base_url, params=params,
                                        timeout=min(self.timeout_s, left))
            except requests.RequestException as exc:
                self._last_request_t = time.monotonic()
                last_err = exc
                failure = ("timed out" if isinstance(exc, requests.Timeout)
                           else "failed before a complete answer arrived")
                continue
            self._last_request_t = time.monotonic()
            if resp.status_code in self.RETRY_STATUSES:
                last_err = ArxivApiError(
                    f"HTTP {resp.status_code}: {resp.text[:200]}")
                failure = f"got HTTP {resp.status_code}: " + (
                    "a rate limit, not an error in the query"
                    if resp.status_code == 429 else "a server-side error")
                retry_at = self._last_request_t + retry_after_seconds(
                    resp.headers.get("Retry-After", ""), 0.0)
                continue
            if resp.status_code != 200:
                raise ArxivApiError(
                    f"HTTP {resp.status_code}: {resp.text[:300]}")




            if "<!DOCTYPE" in resp.text:
                raise ArxivApiError("unexpected DTD in arXiv response")
            try:
                return ET.fromstring(resp.text)
            except ET.ParseError as exc:
                last_err = exc
                failure = "got HTTP 200 with a body that does not parse as XML"
                continue
        if attempts < self.max_attempts:
            failure += ". No retry: " + (
                f"arXiv asked for a wait of at least {wait:.3g} s, and a call "
                f"waits {self.MAX_WAIT_S:.0f} s at most"
                if wait > self.MAX_WAIT_S else
                f"a retry must first wait {wait:.0f} s, which would leave "
                f"under 5 s of this call's {self.budget_s:.0f} s limit")





        prose = (
            f"The call to arXiv's API got no usable answer in {attempts} "
            f"attempt{'s' if attempts != 1 else ''} "
            f"({time.monotonic() - start:.0f} s in all). The last attempt "
            f"{failure}. {ADVICE}")
        detail = re.sub(r"\?\S*", "", repr(last_err))
        raise ArxivApiError(f"{prose} Last error: {detail}")
