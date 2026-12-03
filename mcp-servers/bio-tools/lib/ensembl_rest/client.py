"""Throttled, retrying GET client for the Ensembl REST API.

Politeness: one client instance enforces a minimum interval between requests
(default 0.34 s -> <= 3 req/s, well under Ensembl's 15 req/s ceiling). A
request that fails with any requests exception or a 429/500/502/503/504 gets
one retry. A ``Retry-After`` of up to 10 s is waited out when the call has
time for it and another try. When a request
ends on a 429 whose wait is still to run, the client sends nothing to
Ensembl until it has run, for 60 s at most.
All endpoints are keyless GETs against https://rest.ensembl.org with
``Accept: application/json``.

Time: a tool call makes its requests inside ``call_budget``: no try starts with
less than 5 s of the call's 39 s left, and a try's read time-out is cut to
what is left when it starts. Time spent connecting comes on top.
"""
from __future__ import annotations

import contextlib
import math
import time
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Callable, Iterator, Optional

import requests

from mcp_servers_common.ratelimit import retry_after_seconds

BASE_URL = "https://rest.ensembl.org"
USER_AGENT = "ensembl-rest/0.1 (bio-tools fleet; python-requests)"



CALL_RUN_S = 39.0
MIN_TRY_S = 5.0
RETRY_WAIT_S = 2.0
HOLD_CAP_S = 60.0


class EnsemblApiError(RuntimeError):
    """Unrecoverable API or transport error (carries the HTTP status)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class TransportStats:
    requests: int = 0
    bytes_downloaded: int = 0


class EnsemblClient:
    """GET client returning parsed JSON payloads."""

    RETRY_STATUSES = {429, 500, 502, 503, 504}

    def __init__(self, base_url: str = BASE_URL, min_interval_s: float = 0.34,
                 timeout_s: float = 20.0, retry_timeout_s: float = 12.0,
                 connect_timeout_s: float = 12.0, max_retries: int = 1,
                 retry_after_cap_s: float = 10.0,
                 call_run_s: float = CALL_RUN_S,
                 session: requests.Session | None = None,
                 clock: Optional[Callable[[], float]] = None,
                 sleep: Optional[Callable[[float], None]] = None):
        self.base_url = base_url.rstrip("/")
        self.min_interval_s = min_interval_s
        self.timeout_s = timeout_s
        self.retry_timeout_s = retry_timeout_s
        self.connect_timeout_s = connect_timeout_s
        self.max_retries = max_retries
        self.retry_after_cap_s = retry_after_cap_s
        self.call_run_s = call_run_s
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json",
                                     "User-Agent": USER_AGENT})
        self.stats = TransportStats()
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._last_request_t = 0.0
        self._deadline: Optional[float] = None
        self._call_start = 0.0


        self._held = (-math.inf, 0, 0.0)

    @contextlib.contextmanager
    def call_budget(self) -> Iterator[None]:
        """Requests made inside, with their retries and waits, share one time
        budget of ``call_run_s`` from now: no try starts with less than
        MIN_TRY_S of it left, and a try's read time-out is cut to what is left
        when it starts; connecting comes on top. A request that runs out raises
        EnsemblApiError. The client keeps one deadline, so use this for one
        tool call at a time and never nest it: the inner one's end would clear
        the outer."""
        now = self._clock()
        self._deadline = now + self.call_run_s
        self._call_start = now
        try:
            yield
        finally:
            self._deadline = None

    def _left(self) -> float:
        return math.inf if self._deadline is None else self._deadline - self._clock()

    def _throttle(self) -> None:
        dt = self._clock() - self._last_request_t
        if dt < self.min_interval_s:
            self._sleep(self.min_interval_s - dt)

    def get(self, path: str, params: dict | None = None,
            max_retries: int | None = None):
        """GET ``path`` (leading slash) and return the parsed JSON body.

        ``max_retries=0`` sends this request once, with no retry. Raises
        EnsemblApiError on a non-200 answer, with the status and, when the body
        has one, Ensembl's ``error`` message; and with plain words when the
        tries or the time run out. While the wait a 429 asked of an earlier
        request is still to run, for 60 s at most, it first waits out up to
        10 s of it, and raises without sending when more is left.
        """
        retries = self.max_retries if max_retries is None else max_retries
        url = self.base_url + path
        until, code, asked_for = self._held
        now = self._clock()
        if now < until:
            if until - now > self.retry_after_cap_s:
                raise EnsemblApiError(_held_text(path, until - now, code, asked_for), code)
            self._sleep(until - now)
        start = self._clock()
        failed = 0
        last: Any = None
        asked = -1.0
        stop = "time"
        while True:
            self._throttle()
            left = self._left()
            if left < MIN_TRY_S:
                break
            spare = left - RETRY_WAIT_S - self.min_interval_s - self.retry_timeout_s
            if failed == 0 and retries > 0 and spare >= MIN_TRY_S:


                longest = min(self.timeout_s, max(self.retry_timeout_s, spare))
            else:


                longest = self.timeout_s if failed == 0 else self.retry_timeout_s
            read = math.floor(min(longest, left) * 10) / 10
            try:
                resp = self.session.get(
                    url, params=params or {},
                    timeout=(min(self.connect_timeout_s, read), read))
            except requests.RequestException as exc:
                self._last_request_t = self._clock()
                failed += 1
                last, asked, wait = exc, -1.0, RETRY_WAIT_S
            else:
                self._last_request_t = self._clock()
                self.stats.requests += 1
                self.stats.bytes_downloaded += len(resp.content)
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError as exc:
                        raise EnsemblApiError(
                            f"Ensembl REST {path}: non-JSON 200 body") from exc
                if resp.status_code not in self.RETRY_STATUSES:
                    raise EnsemblApiError(
                        f"Ensembl REST {path}: HTTP {resp.status_code}: "
                        f"{_upstream_error(resp, 2000) or resp.text[:300]}",
                        resp.status_code)
                failed += 1
                last = resp
                asked = round(retry_after_seconds(
                    resp.headers.get("Retry-After", ""), -1.0, cap=86400.0), 1)
                wait = asked if asked >= 0 else RETRY_WAIT_S
            if failed > retries:
                stop = "tries"
                break
            if asked > self.retry_after_cap_s:
                stop = "wait"
                break
            if self._left() - wait - self.min_interval_s < MIN_TRY_S:
                break
            self._sleep(wait)
            asked = -1.0
        now = self._clock()
        held = 0.0


        if asked > 0 and getattr(last, "status_code", None) == 429:
            held = min(asked, HOLD_CAP_S)
            self._held = (now + held, last.status_code, asked)
        inside = self._deadline is not None
        raise EnsemblApiError(_give_up_text(
            path, now - start, now - self._call_start if inside else now - start,
            failed, last, asked, stop, held, self.call_run_s,
            self.retry_after_cap_s), getattr(last, "status_code", None))


def _seconds(value: float) -> str:
    """Seconds for a message: at most one decimal below 100, none from 100 up."""
    return f"{value:.1f}".rstrip("0").rstrip(".") if value < 100 else f"{value:.0f}"


def _phrase(code: int) -> str:
    """The standard reason phrase for a status, never the server's own words."""
    try:
        return HTTPStatus(code).phrase
    except ValueError:
        return ""


def _upstream_error(resp: Any, limit: Optional[int] = 300) -> str:
    """Ensembl's own error message from a JSON body, cut to ``limit``
    characters unless ``limit`` is None. '' when the body is not JSON or
    has no error."""
    try:
        body = resp.json()
    except ValueError:
        return ""
    error = str(body.get("error") or "") if isinstance(body, dict) else ""
    return error if limit is None else error[:limit]


def _status_words(code: int, upstream: str = "") -> tuple[str, str, str]:
    """For a status the client retries (429, 500, 502, 503, 504): how to name
    it, what it means, and what to tell the user."""
    what = f"HTTP {code} {_phrase(code)}".rstrip()
    if upstream and upstream.lower() != _phrase(code).lower():
        what += f" ({upstream})"
    if code == 429:
        return (what, "HTTP 429 means Ensembl, or a proxy on the way, is "
                "turning away requests from this computer's network for a while",
                "turning away requests for now")
    return (what, f"HTTP {code} is a server error, at Ensembl or on the way to it",
            "having trouble")


def _held_text(path: str, left: float, code: int, asked: float) -> str:
    """The message of a request not sent because more than 10 s are left of
    the wait a 429 asked an earlier request to make."""
    what, cause, tell = _status_words(code)
    cap = "" if asked <= HOLD_CAP_S else f", which holds back {HOLD_CAP_S:.0f} s at most,"
    return (f"Ensembl REST {path}: not sent: an earlier request got {what} and "
            f"a request to wait {_seconds(asked)} s, so this connector{cap} sends "
            f"nothing to Ensembl for {_seconds(left)} s more. {cause}. Call "
            f"again after that; if it keeps failing, tell the user that Ensembl "
            f"is {tell}.")


def _give_up_text(path: str, tried: float, seconds: float, failed: int,
                  last: Any, asked: float, stop: str, held: float, run: float,
                  wait_cap: float) -> str:
    """The message of the EnsemblApiError that ends a request. ``tried``
    counts seconds from the request's start, after any rest of an earlier
    wait it waited out; ``seconds`` counts from the tool call's start inside
    a budget, and from the request's start outside one. ``held`` is how long
    the client now holds back, 0 if not at all."""
    if failed == 0:
        return (f"Ensembl REST {path}: this call timed out: its earlier requests "
                f"took {_seconds(seconds)} s, which left too little of its "
                f"{run:.0f} s for this one. Calling again may work; if it keeps "
                "failing, tell the user that Ensembl is too slow to answer.")
    if not isinstance(last, BaseException):
        what, cause, tell = _status_words(last.status_code, _upstream_error(last))
        advice = (f"Calling again may work; if it keeps failing, tell the user "
                  f"that Ensembl is {tell}.")
    else:
        detail = str(last).rstrip(". ")
        what = f"{type(last).__name__}: {detail}" if detail else type(last).__name__
        tell = "not answering"
        lowered = detail.lower()
        if isinstance(last, requests.exceptions.SSLError):
            if "certificate verify failed" in lowered:
                cause = ("This computer could not verify Ensembl's certificate, "
                         "which can mean that a proxy or security software on "
                         "the way is intercepting the connection")
                tell = "not reachable securely from this computer"
            else:
                cause = "The secure connection to Ensembl failed"
        elif isinstance(last, requests.exceptions.ConnectTimeout):
            cause = ("No connection to Ensembl could be made in time: Ensembl "
                     "may be down or overloaded, or this computer's network or "
                     "proxy may be failing")
        elif isinstance(last, requests.exceptions.ReadTimeout) or "read timed out" in lowered:
            cause = "Ensembl's service did not answer in the time this call had"
            tell = "too slow to answer"
        else:
            cause = ("Ensembl may be down or overloaded, or this computer's "
                     "network or proxy may be failing")
        advice = (("If the request covers a large region or many features, ask "
                   "for less; otherwise calling again may work, and if it keeps "
                   "failing, tell the user that Ensembl is too slow to answer.")
                  if tell == "too slow to answer" else
                  f"Calling again may work; if it keeps failing, tell the user "
                  f"that Ensembl is {tell}.")
    tries, with_ = ("one try", "with") if failed == 1 else (f"{failed} tries", "the last with")
    head = f"Ensembl REST {path}: no usable answer: {tries} failed"
    asked_words = f" and a request to wait {_seconds(asked)} s" if asked > 0 else ""
    if stop == "tries":
        head += f" in {_seconds(tried)} s, {with_} {what}{asked_words}."
    elif stop == "wait":
        head += (f", {with_} {what}{asked_words}, more than the {wait_cap:.0f} s this "
                 f"connector waits within one call; the call stopped after "
                 f"{_seconds(seconds)} s.")
    elif asked > 0:
        head += (f", {with_} {what}{asked_words}; the call stopped after "
                 f"{_seconds(seconds)} s, with too little of its {run:.0f} s left to "
                 "wait that long and try again.")
    else:
        head += (f", {with_} {what}; the call stopped after {_seconds(seconds)} s, "
                 f"with too little of its {run:.0f} s left for another try.")
    if 0 < held <= wait_cap:
        advice = (f"Calling again may work: the next call first waits out the "
                  f"{_seconds(held)} s Ensembl asked for; if it keeps failing, tell "
                  f"the user that Ensembl is {tell}.")
    elif held > 0:
        capped = ", the longest it holds back" if asked > held else ""
        advice = (f"This connector now sends nothing to Ensembl for {_seconds(held)} s"
                  f"{capped}: call again after that; if it keeps failing, tell the "
                  f"user that Ensembl is {tell}.")
    elif 0 < asked <= HOLD_CAP_S:
        advice = (f"Calling again in {_seconds(asked)} s may work; if it keeps failing, "
                  f"tell the user that Ensembl is {tell}.")
    return f"{head} {cause}. {advice}"
