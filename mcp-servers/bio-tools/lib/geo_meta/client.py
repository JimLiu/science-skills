"""Polite, instrumented HTTP client for NCBI hosts.

Rules implemented here (wave-2 politeness contract):
- pacing: >= ``min_interval`` seconds between any two outbound requests to the
  same host, enforced PROCESS-wide via mcp_servers_common.ratelimit (default
  0.5 s -> <= 2 req/s shared across every NCBI client in the aggregate);
- gzip transfer encoding requested on every call;
- bounded retries with exponential backoff on 429 / 5xx / transport errors,
  honouring ``Retry-After`` when present (one that does not fit the call's
  budget ends the call); a failed certificate check is raised at once;
- one time budget per tool call (``call_budget``), shared by every request,
  retry and wait of that call;
- instrumentation: request count, wire (compressed) bytes downloaded, per-URL log.
"""

from __future__ import annotations

import contextlib
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional
from urllib.parse import urlsplit

import httpx

from mcp_servers_common.ratelimit import SHARED, HostPacer, retry_after_seconds
from mcp_servers_common.ua import product_ua





DEFAULT_USER_AGENT = product_ua()

RETRYABLE_STATUS = {429, 500, 502, 503, 504}




CALL_BUDGET_S = 45.0

MIN_TRY_S = 5.0


class NcbiUnavailableError(RuntimeError):
    """NCBI gave no usable answer within a request's tries or the call's budget,
    or the call had no time left to ask, or the wait a 429 asked of an earlier
    call had not passed.

    The message says what happened and what to do, in plain words. URL query
    strings, which can carry the user's e-mail address, are cut (_scrubbed).
    """


@dataclass
class RequestStats:
    """Cumulative transport statistics for one PoliteClient."""

    requests: int = 0
    bytes_downloaded: int = 0
    retries: int = 0
    log: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "bytes_downloaded": self.bytes_downloaded,
            "retries": self.retries,
        }


class PoliteClient:
    """Throttled httpx wrapper used for every outbound request made by geo_meta."""

    def __init__(
        self,
        min_interval: float = 0.5,
        max_retries: int = 4,
        timeout: float = 120.0,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: Optional[httpx.BaseTransport] = None,
        sleep=time.sleep,
        clock=time.monotonic,
        call_budget_s: float = CALL_BUDGET_S,
    ) -> None:
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self.call_budget_s = call_budget_s
        self._sleep = sleep
        self._clock = clock
        self._call_start: Optional[float] = None
        self._call_sent = 0



        self._held: tuple[float, int, float, str] = (-math.inf, 0, 0.0, "")



        if sleep is time.sleep and clock is time.monotonic:
            self._pacer = SHARED
        else:
            self._pacer = HostPacer(sleep=sleep, clock=clock)
        self.stats = RequestStats()
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    @contextlib.contextmanager
    def call_budget(self) -> Iterator[None]:
        """Requests made inside, with their retries and waits, share one budget of
        ``call_budget_s`` seconds from now; a request that runs out raises
        NcbiUnavailableError. One call at a time: entries do not nest. Outside
        one, no budget."""
        self._call_start = self._clock()
        self._call_sent = 0
        try:
            yield
        finally:
            self._call_start = None


    def _record(self, response: httpx.Response, url: str) -> None:
        wire = getattr(response, "num_bytes_downloaded", 0) or 0
        if not wire:

            wire = len(response.content)
        self.stats.requests += 1
        self.stats.bytes_downloaded += int(wire)
        self.stats.log.append(
            {"url": url, "status": response.status_code, "wire_bytes": int(wire)}
        )

    def _left(self) -> float:
        if self._call_start is None:
            return math.inf
        return self._call_start + self.call_budget_s - self._clock()

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        start = self._clock()
        until, code, asked_for, held_host = self._held
        if start < until:

            if until - start > min(self._left(), self.call_budget_s) / 2:
                raise NcbiUnavailableError(
                    _held_text(held_host, until - start, code, asked_for))
            self._sleep(until - start)
        failed = 0
        last: Any = None
        asked = -1.0
        cut = False
        stop = "time"
        while True:
            self._pacer.pace(url, self.min_interval)
            left = self._left()
            if left < MIN_TRY_S:
                break
            self._call_sent += 1
            try:
                response = self._client.request(
                    method, url, timeout=min(self.timeout, left), **kwargs)
            except httpx.TransportError as exc:
                if _certificate_refused(exc):
                    raise
                if isinstance(exc, httpx.TimeoutException) and self._left() < MIN_TRY_S:
                    cut = True
                    break
                failed += 1
                last, asked = exc, -1.0
                wait = min(2.0 ** failed, 30.0)
            else:
                self._record(response, url)
                if response.status_code not in RETRYABLE_STATUS:
                    try:
                        response.raise_for_status()
                    except httpx.HTTPStatusError as exc:
                        raise httpx.HTTPStatusError(
                            _scrubbed(str(exc)), request=exc.request,
                            response=exc.response) from None
                    return response
                failed += 1
                last = response
                asked = retry_after_seconds(response.headers.get("Retry-After"), -1.0)
                wait = asked if asked >= 0 else min(2.0 ** failed, 30.0)
            if failed > self.max_retries:
                stop = "tries"
                break
            room = self._left() - self.min_interval - MIN_TRY_S
            if wait > room:
                if room < 0:
                    break
                if asked >= 0:
                    stop = "wait"
                    break
                wait = room
            self.stats.retries += 1
            self._sleep(wait)
            asked = -1.0
        now = self._clock()


        if asked >= 0 and isinstance(last, httpx.Response) and last.status_code == 429:
            self._held = (now + asked, last.status_code, asked,
                          urlsplit(url).netloc)
        began = start if self._call_start is None else self._call_start
        raise NcbiUnavailableError(_give_up_text(
            url, now - start, now - began, self._left(), failed, last,
            asked, stop, cut, self._call_sent, self.call_budget_s)
        ) from None


    def get(self, url: str, params: Optional[dict[str, Any]] = None) -> httpx.Response:
        return self._request("GET", url, params=params)

    def post(self, url: str, data: Optional[dict[str, Any]] = None) -> httpx.Response:
        return self._request("POST", url, data=data)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _scrubbed(text: str) -> str:
    """The first 10,000 characters, with no URL's user:password@ and nothing from a
    "?" to the next whitespace or single quote, cut to 2,000; a URL cut off at 10,000
    loses all after its "//". May still show: a user:password@ that holds whitespace
    or both "?" and "/", and what follows an "@" in a query with no "/" between it
    and the "//" before it, as in a URL with no path."""
    cut = text[:10_000]
    if len(text) > 10_000 and not cut[-1].isspace():
        unfinished = cut.rsplit(None, 1)[-1]
        if "//" in unfinished:
            cut = cut[:len(cut) - len(unfinished) + unfinished.index("//") + 2]



    cut = re.sub(r"//(?:[^\s?]*@|([^\s?]*))", r"//\1", cut)


    cut = re.sub(r"//[^\s/]*@", "//", cut)
    text = re.sub(r"[?][^\s']*", "", cut)
    return text if len(text) <= 2_000 else text[:2_000] + "…"


def _certificate_refused(exc: Optional[BaseException]) -> bool:
    """True if the error is a failed certificate check, or was raised from or
    while handling one (following each error's cause, or else its context)."""
    for _ in range(10):
        if exc is None:
            return False


        if any(c.__name__ == "SSLCertVerificationError" for c in type(exc).__mro__):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _seconds(value: float, down: bool = False) -> str:
    """A number of seconds for a message: at most one decimal below 10, none
    from 10 up; rounded down with ``down``, else to the nearest."""
    if down:
        value = math.floor(value * 10) / 10 if value < 10 else math.floor(value)
    return f"{value:.1f}".rstrip("0").rstrip(".") if value < 10 else f"{value:.0f}"


def _give_up_text(url: str, tried: float, seconds: float,
                  left: float, failed: int, last: Any, asked: float, stop: str,
                  cut: bool, sent: int, budget: float) -> str:
    """The message of the NcbiUnavailableError that ends a request. ``tried``
    counts seconds from the request's start; ``seconds`` counts from the
    call's start (the request's start, outside a budget); ``left`` is the
    budget left."""
    limit = (f"a call gets {budget:.0f} s so that it ends inside the 60 s the "
             "app allows")
    if failed == 0:
        if cut:
            did = ("its one request to NCBI timed out with no answer" if sent == 1
                   else f"it sent {sent} requests to NCBI, and the last timed "
                   "out with no answer")
            ended = f"{did} when the call's {budget:.0f} s were used up"
        else:
            did = "1 request" if sent == 1 else f"{sent} requests"
            ended = (f"it sent {did} to NCBI in {seconds:.0f} s, leaving "
                     f"too little of the call's {budget:.0f} s for another")
        advice = (
            "NCBI may be slow, or the call may ask for a lot at once: ask for "
            "less in one call (fewer accessions for geo_get_series, a smaller "
            "retmax for geo_search_series), or try again in a few minutes.")
        return f"This GEO tool call ran out of time: {ended}; {limit}. {advice}"
    parts = urlsplit(url)
    where = f"{parts.netloc} ({parts.path.rsplit('/', 1)[-1]})"
    if isinstance(last, httpx.Response):
        what, cause, tell = _status_words(last.status_code)
    else:
        detail = _scrubbed(str(last)).rstrip(". ")
        what = f"{type(last).__name__}: {detail}" if detail else type(last).__name__
        cause = ("NCBI may be down or overloaded, or this computer's network "
                 "or proxy may be failing")
        tell = "that GEO could not be reached"
    tries, with_ = ("One try", "with") if failed == 1 else (f"{failed} tries", "the last with")
    head = f"NCBI gave no usable answer: {tries} at {where} failed"
    if stop == "tries":
        head += f" in {tried:.0f} s, {with_} {what}."
    elif stop == "wait":
        fit = (f"longer than the {_seconds(max(left, 0.0), down=True)} s the "
               "call had left"
               if asked >= left else
               f"which would leave too little of the call's {budget:.0f} s for "
               "another try")
        head += (
            f", {with_} {what} and a request to wait at least "
            f"{_seconds(asked)} s before the next try, {fit}; the call stopped "
            f"after {seconds:.0f} s.")
    elif cut:
        head += (
            f", {with_} {what}, and the try after that was still unanswered when "
            f"the call's {budget:.0f} s were used up.")
    else:
        head += (
            f", {with_} {what}; the call stopped after {seconds:.0f} s, "
            f"with too little of its {budget:.0f} s left for another try.")
    again = (f"Tell the user {tell}, and try again in {math.ceil(asked)} s, when "
             "the wait is over." if stop == "wait" else
             f"Calling again at once often fails too: tell the user {tell}, and "
             "try again in a few minutes.")
    return f"{head} {cause}; this is not a sign that the arguments are wrong. {again}"


def _status_words(code: int) -> tuple[str, str, str]:
    """For a status the client retries (429, 500, 502, 503, 504): how to name
    it, what it means, and what to tell the user. It uses the standard reason
    phrase, not the server's, whose words are not to be trusted."""
    what = f"HTTP {code} {httpx.codes.get_reason_phrase(code)}".rstrip()
    if code == 429:
        return (what, "HTTP 429 means NCBI, or a proxy on the way, is turning "
                "away requests from this computer's network for a while",
                "that GEO is not accepting requests from this computer for now")
    return (what, f"HTTP {code} is a server error, at NCBI or on the way to it",
            "that GEO is having trouble")


def _held_text(host: str, left: float, code: int, asked: float) -> str:
    """The message of a request not sent because a 429 asked an earlier call
    to wait and ``left`` seconds of that wait remain, more than half of this
    call's time."""
    what, cause, tell = _status_words(code)
    return (
        f"This GEO tool call sent nothing to NCBI: an earlier call got {what} "
        f"from {host} and was asked to wait at least {_seconds(asked)} s, and "
        f"{math.ceil(left)} s of that wait remain, more than a call waits out "
        f"itself. {cause}; this is not a sign that the arguments are wrong. "
        f"Tell the user {tell}, and try again in {math.ceil(left)} s, when the "
        f"wait is over.")
