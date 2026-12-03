"""
Literature-review helpers. Auto-loaded into the python kernel by the host
when the skill loads:

    verify_dois, crossref_lookup, search_openalex, expand_citations,
    extract_dois, style_pass

Module top level is definition-only (functions, imports, literal constants) so
the sidecar AST gate accepts it; everything that touches the network or the
host runtime happens inside a function body.
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request


DOI_PATTERN = r"10\.\d{4,9}/[^\s\"'`\]\}—–&|]+"


def lr_sdk():
    """Rebind-proof SDK handle — see pdf-explore/kernel.py:pdf_sdk."""
    import host
    return host


def litrev_contact() -> str | None:
    """User contact email for polite-pool API headers (CrossRef/doi.org
    ONLY — never sent to OpenAlex, which does not take a contact
    email); None if unavailable/declined."""






    try:
        r = lr_sdk().get_user_email()
    except Exception:
        return None
    return (r or None) if isinstance(r, str) else None


def litrev_user_agent(contact: str | None = None) -> str:
    """The product's User-Agent, with `contact` added when the header can carry
    it. No version: code in a cell cannot see the app's."""
    ua = "Claude-Science (+https://claude.com/product/claude-science)"
    if contact and contact.isascii() and not re.search(r"[\x00-\x20\x7f()\\]", contact):
        ua = f"{ua[:-1]}; mailto:{contact})"
    return ua


def litrev_openalex_key() -> str:
    """The OpenAlex API key — REQUIRED on every api.openalex.org request
    (keyless calls fail with 409/429; OpenAlex takes no mailto
    parameter). Env first (OPENALEX_API_KEY is in this kernel's environment
    only when the python call DECLARED the stored OpenAlex credential —
    `credentials=["OPENALEX_API_KEY"]`, or the credential's name as listed
    under Available Credentials — and the user approved it; an undeclared
    cell has no credential env vars),
    then the host ask (refused in the analysis kernel, where this helper
    runs; in a repl kernel it may prompt the user once, and with a key stored
    it raises CredentialNotReturned, which says to declare it on a python
    cell). Raises RuntimeError with the host's actionable guidance when no key is available — in an analysis cell that
    did not declare the credential, re-run the cell declaring it rather than
    skipping; callers must NOT fall back to anonymous calls."""
    import os
    k = os.environ.get("OPENALEX_API_KEY")
    if k:
        return k
    try:
        k = lr_sdk().credentials.request("openalex")
    except Exception as e:







        if type(e).__name__ in (
            "CredentialUnavailable",
            "CredentialDeclined",
            "CredentialNotReturned",
        ):
            raise
        raise RuntimeError(
            "OpenAlex requires a free API key and none reached this cell "
            "(%s). If an OpenAlex credential is stored (Available "
            "Credentials), re-run this cell DECLARING it — "
            "credentials=[\"OPENALEX_API_KEY\"] on the python call; an "
            "undeclared cell receives no credentials. Otherwise skip "
            "OpenAlex-backed steps (search_openalex / expand_citations); "
            "keyless calls are unsupported. The user can add a key under "
            "Customize → Credentials → OpenAlex "
            "(free at https://openalex.org/settings/api)." % e
        ) from None



    if isinstance(k, str) and k:
        os.environ["OPENALEX_API_KEY"] = k
    return k


LITREV_OPENALEX_REDIRECTED = (
    "OpenAlex answered this request with a redirect that was not followed. "
    "This says nothing about the API key: skip this look-up or try it "
    "again later."
)


def litrev_openalex_bearer(key: str) -> str:
    """The ``Authorization`` header value that carries `key`. Raises
    RuntimeError, saying what to do, for a key that is not 8 to 512
    characters of visible ASCII (the app's own rule for a key it saves)."""
    if not (8 <= len(key) <= 512 and key.isascii() and key.isprintable()
            and " " not in key):
        raise RuntimeError(
            "The saved OpenAlex API key can't be used as it is. Use 8 to "
            "512 characters: the letters A to Z (capital or small), digits "
            "and keyboard punctuation marks, with no spaces or invisible "
            "characters. Copy it again from "
            "https://openalex.org/settings/api and save it under Customize "
            "→ Credentials → OpenAlex. Do not retry anonymously."
        )
    return "Bearer " + key


def litrev_openalex_open(url: str, bearer: str | None, timeout: float):
    """Open a GET of `url`, with `bearer` as its ``Authorization`` header
    when one is given. A redirect is followed, with the header, only while
    it stays on https://api.openalex.org. One that names any other address
    raises RuntimeError; one urllib will not follow raises its HTTPError."""

    class StayOnOpenAlex(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            to = urllib.parse.urlsplit(newurl)
            if to.scheme != "https" or to.netloc.lower() not in (
                    "api.openalex.org", "api.openalex.org:443"):
                raise RuntimeError(LITREV_OPENALEX_REDIRECTED)
            return super().redirect_request(
                req, fp, code, msg, headers, newurl)

    headers = {"User-Agent": litrev_user_agent()}
    if bearer is not None:
        headers["Authorization"] = bearer
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(StayOnOpenAlex)
    return opener.open(req, timeout=timeout)


def litrev_openalex_key_ok(key: str, timeout: float = 10) -> bool | None:
    """Cheap key-aliveness probe of /rate-limit, carrying ONLY the key.
    With no other query parameters, a 4xx here cannot be a bad-parameter
    refusal (per the host's credential-ask status matrix), so it cleanly
    disambiguates a dual-cause request-path 403. The key goes first as
    api_key in the query, the form OpenAlex documents for this address.
    Only if that is refused (a 4xx other than 429) is the check sent once
    more, with the key as the bearer header the requests use and no query:
    a proxy that drops the query leaves the header. Nobody has yet seen
    /rate-limit read that header; if it does not, this second step is
    answered as a keyless request and changes nothing. Returns True when
    the key authenticates (2xx, or 429 = authenticated but over budget),
    False when it is refused both ways (or refused in the query and unable
    to go in a header), None when unknown (network trouble, a 5xx, or a
    redirect that is not followed) — callers treat None like True
    (soft-degrade)."""

    def ask(url: str, bearer: str | None) -> bool | None:
        try:
            with litrev_openalex_open(url, bearer, timeout):
                return True
        except urllib.error.HTTPError as e:
            if e.code == 429:
                return True
            return False if 400 <= e.code < 500 else None
        except Exception:
            return None

    base = "https://api.openalex.org/rate-limit"
    first = ask(base + "?api_key=" + urllib.parse.quote(key, safe=""), None)
    if first is not False:
        return first
    try:
        bearer = litrev_openalex_bearer(key)
    except RuntimeError:
        return False
    return ask(base, bearer)


def litrev_openalex_get(url: str, timeout: float = 15) -> dict | None:
    """GET an api.openalex.org URL with the required key as a bearer header
    (and NO ``mailto`` anywhere — param or UA). Raises RuntimeError with an
    actionable message for an unsendable key, a redirect not followed, on
    401/409 (key rejected/required) and on a 429 that survives one 2 s
    retry (usually the daily budget, reset 00:00 UTC). A 403 is dual-cause on
    request paths: key rejected OR invalid query parameters (bad ``filter=``/
    ``select=`` values; per the host's credential-ask status matrix) — so it is
    disambiguated with a tiny /rate-limit probe (two requests at most): key
    confirmed dead → raise (otherwise a sweep silently continues with a dead
    key); key alive or probe inconclusive → return None (soft-degrade, so
    callers' fallbacks, e.g. the authorless ``select`` retry in
    expand_citations, still run). Returns None on all other errors."""
    key = litrev_openalex_key()
    bearer = litrev_openalex_bearer(key)
    for attempt in (0, 1):
        try:
            with litrev_openalex_open(url, bearer, timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                raise RuntimeError(LITREV_OPENALEX_REDIRECTED) from None
            if e.code in (401, 409):
                raise RuntimeError(
                    "OpenAlex rejected the API key (HTTP %d). Re-check it "
                    "under Customize → Credentials → OpenAlex against "
                    "https://openalex.org/settings/api — do not retry "
                    "anonymously." % e.code
                ) from None
            if e.code == 403:



                if litrev_openalex_key_ok(key, timeout) is False:
                    raise RuntimeError(
                        "OpenAlex rejected the API key (HTTP 403, and the "
                        "key also failed a direct /rate-limit check). "
                        "Re-check it under Customize → Credentials → "
                        "OpenAlex against "
                        "https://openalex.org/settings/api — do not retry "
                        "anonymously."
                    ) from None
                return None
            if e.code == 429:



                if attempt == 0:
                    time.sleep(2)
                    continue
                raise RuntimeError(
                    "The OpenAlex API key is over its usage limit (HTTP "
                    "429) — most commonly the daily budget is exhausted "
                    "(resets at 00:00 UTC). Do not retry anonymously; "
                    "continue with non-OpenAlex sources."
                ) from None
            return None
        except RuntimeError as e:
            if str(e) == LITREV_OPENALEX_REDIRECTED:
                raise
            return None
        except Exception:
            return None
    return None







LITREV_NO_RECORD = ()



LITREV_CROSSREF_404 = b"Resource not found"


def litrev_error_body(e) -> bytes:
    """The first 1,024 bytes of an HTTPError's body; b"" when it has none or
    it cannot be read."""
    try:
        return e.read(1024) if e.fp is not None else b""
    except Exception:
        return b""


def litrev_get(url: str, timeout: float = 15) -> dict | tuple | None:
    """GET `url` and JSON-decode. One 2s retry on HTTP 429. LITREV_NO_RECORD for
    a 404 whose body starts LITREV_CROSSREF_404, the no-record answer Crossref's
    forum quotes; None on any other error, a 404 in any other words included."""
    ua = litrev_user_agent(litrev_contact())
    for attempt in (0, 1):
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                time.sleep(2)
                continue
            if e.code == 404 and litrev_error_body(e).strip().startswith(LITREV_CROSSREF_404):
                return LITREV_NO_RECORD
            return None
        except Exception:
            return None
    return None


def quote_doi_path(doi: str) -> str:
    """URL-encode a DOI path; unquote each segment first so a pre-encoded
    %28 stays single-encoded (caller may pass either form)."""
    return "/".join(
        urllib.parse.quote(urllib.parse.unquote(seg), safe="") for seg in doi.split("/")
    )


def litrev_has_dot_segment(doi: str) -> bool:
    """True when `doi` has an empty, `.` or `..` path segment. No registration
    agency uses one, and a server or CDN that normalizes dot segments could make
    a made-up identifier seem to resolve. The whole string is decoded before it
    is split, so `%2E%2E` and `a%2F..%2Fb` both show up as a `..` segment."""
    return any(seg in ("", ".", "..") for seg in urllib.parse.unquote(doi).split("/"))


def crossref_year(m: dict) -> int | None:
    """Safely extract the publication year from a CrossRef `message` record."""
    dp = (m.get("published") or {}).get("date-parts") or [[None]]
    return (dp[0] or [None])[0]


def short_authors(names: list[str]) -> str | None:
    """Collapse an author list to note form: first three names,
    semicolon-separated (names may carry internal commas), then 'et al.'
    when more authors exist or any entry is nameless. Returns None when the
    record carries no author names at all.

    Authors ride in every helper's default output so that working notes built
    from them keep the name next to the DOI and year — an `(Author Year)`
    citation written from an authorless note gets its names from parametric
    memory, which supplies plausible names, not the paper's."""
    kept = [n.strip() for n in names if n and n.strip()]
    if not kept:
        return None
    more = len(names) > 3 or len(kept) < len(names)
    return "; ".join(kept[:3]) + (" et al." if more else "")


def crossref_authors(m: dict) -> str | None:
    """Note-form author names (family names) from a CrossRef `message` record."""
    return short_authors(
        [a.get("family") or a.get("name") or "" for a in (m.get("author") or [])]
    )


def openalex_authors(w: dict) -> str | None:
    """Note-form author names (full display names) from an OpenAlex work record."""
    return short_authors(
        [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])]
    )


def litrev_head(url: str, timeout: float = 10) -> int | None:
    """HEAD `url` WITHOUT following redirects; return the origin server's own
    status (so doi.org returns 302 for a registered DOI and 404 for an
    unregistered one — not the publisher's status). One 2s retry on 429.
    Returns None only when no status could be obtained (connection/timeout)."""
    ua = litrev_user_agent(litrev_contact())

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    for attempt in (0, 1):
        req = urllib.request.Request(url, headers={"User-Agent": ua}, method="HEAD")
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 0:
                time.sleep(2)
                continue
            return e.code
        except Exception:
            return None
    return None





LITREV_LIFTS_A_CONCERN = r"\b(removal|retraction|withdrawal) of (an? |the )?(editorial )?expression of concern\b(?=\s*(:|$|for\b|on\b|regarding\b|\(|\[))"


def litrev_lifts_a_concern(doi: str) -> bool:
    """True when the Crossref title and subtitle of `doi` lift an expression of
    concern, say nothing else of retraction, withdrawal or removal, and don't go
    on to name the article or paper. False otherwise, and when `doi` can't be
    looked up or the lookup fails."""
    if litrev_has_dot_segment(doi):
        return False
    try:
        url = f"https://api.crossref.org/works/{quote_doi_path(doi)}"
    except UnicodeEncodeError:
        return False
    j = litrev_get(url)
    time.sleep(0.06)
    m = j.get("message") if isinstance(j, dict) else None
    m = m if isinstance(m, dict) else {}
    title = " ".join(t for k in ("title", "subtitle") if isinstance(m.get(k), list) for t in m[k] if isinstance(t, str))
    rest, lifted = re.subn(LITREV_LIFTS_A_CONCERN, "", title, flags=re.I)
    return lifted > 0 and re.search(r"retract|withdraw|remov|\band (of )?(the )?(article|paper)\b", rest, re.I) is None


def verify_dois(dois: list[str]) -> dict[str, dict]:
    """Resolve each DOI against CrossRef, with a doi.org HEAD fallback for
    DataCite/mEDRA/arXiv DOIs. Returns {doi: {ok, title?, authors?, year?,
    journal?, retracted?, retraction_marks?, lifted_marks?, registry?, error?}} where:
      ok=True  — resolves (CrossRef hit, or doi.org 2xx/3xx);
      ok=False — does NOT resolve (doi.org 404; likely fabricated or typo), or has
                 an empty or dot segment and was not looked up;
      ok=None  — could not be verified (network/transient/5xx); do not flag as
                 fabricated.
    `registry` is "non-crossref" only when CrossRef answered 404 in the words of
    LITREV_CROSSREF_404 and doi.org resolves the DOI. When the CrossRef lookup
    itself failed and doi.org resolves the DOI, ok=True comes with `error`
    "retraction status not checked (Crossref lookup failed)" and no `registry`:
    the DOI may still be CrossRef's, and retracted.
    `retracted` is True/False only on a CrossRef hit; None when the registry
    is non-CrossRef, the CrossRef lookup failed, or the lookup was unverified.
    It is True when the record has an entry of type `retraction` (a partial one
    too), `withdrawal` or `removal` under `updated-by` (where Crossref marks the
    article itself) or `update-to` (on the notice), `subtype: retraction`, or a
    title that starts RETRACTED, WITHDRAWN: or WITHDRAWN ARTICLE:; corrections,
    errata and expressions of concern in those two fields do not count, nor does a
    Retraction Watch entry under updated-by, on a paper with an expression of
    concern there too, whose notice's title only lifts a concern: it says nothing
    else of retraction, withdrawal or removal, nor goes on to name the article or
    paper.
    Crossref can leave an old retraction entry beside a later correction or
    expression of concern, so read the record before relying on it.
    `retraction_marks` comes on a CrossRef hit: up to five
    of the entries that made `retracted` True, each {type, doi, source}, where
    `doi` is the record at the entry's other end (the notice, when this DOI is
    the paper). It is empty when the mark is the subtype or the title alone.
    `lifted_marks` lists, in the same shape, up to five of the entries dropped
    because their notice lifts a concern."""
    out: dict[str, dict] = {}
    for d in dois:
        d = d.strip()
        if litrev_has_dot_segment(d):
            out[d] = {"ok": False, "error": "empty or dot segment in DOI"}
            continue
        enc = quote_doi_path(d)
        j = litrev_get(f"https://api.crossref.org/works/{enc}")
        time.sleep(0.06)
        if j and "message" in j:
            m = j["message"]
            title = (m.get("title") or [""])[0]
            marks = []
            for u in (m.get("update-to") or []) + (m.get("updated-by") or []):
                kind = str(u.get("type") or u.get("label") or "")
                if any(w in kind.lower() for w in ("retract", "withdraw", "removal")):
                    marks.append({"type": kind[:60], "doi": str(u.get("DOI") or "")[:200], "source": str(u.get("source") or "")[:60]})


            named = {str(u.get("DOI") or "")[:200] for u in m.get("updated-by") or []}
            concern = any("concern" in str(u.get("type") or u.get("label") or "").lower() for u in m.get("updated-by") or [])
            notices = list(dict.fromkeys(k["doi"] for k in marks if concern and k["source"] == "retraction-watch" and k["doi"] and k["doi"] in named))
            lifted = {n for n in notices[:5] if litrev_lifts_a_concern(n)}
            lifted_marks = [k for k in marks if k["source"] == "retraction-watch" and k["doi"] in lifted]
            marks = [k for k in marks if k["source"] != "retraction-watch" or k["doi"] not in lifted]
            retracted = (
                bool(marks)
                or str(m.get("subtype") or "").lower() == "retraction"
                or title.upper().startswith("RETRACTED")
                or re.match(r"\s*WITHDRAWN(\s+ARTICLE)?\s*:", title[:80].upper()) is not None
            )
            out[d] = {
                "ok": True,
                "title": title,
                "authors": crossref_authors(m),
                "year": crossref_year(m),
                "journal": (m.get("container-title") or [""])[0],
                "retracted": retracted,
                "retraction_marks": marks[:5],
                "lifted_marks": lifted_marks[:5],
                "registry": "crossref",
            }
            continue


        code = litrev_head(f"https://doi.org/{enc}")
        if code is not None and 200 <= code < 400:
            if j is LITREV_NO_RECORD:
                out[d] = {"ok": True, "registry": "non-crossref", "retracted": None}
            else:
                out[d] = {"ok": True, "error": "retraction status not checked (Crossref lookup failed)", "retracted": None}
        elif code == 404:
            out[d] = {"ok": False}
        else:
            out[d] = {"ok": None, "error": "unverified (network)", "retracted": None}
    return out


def crossref_lookup(ref_string: str) -> dict | None:
    """Find a DOI from a free-text citation (author/title/year). Returns the
    top CrossRef match as {doi, title, authors, year, score} or None. Use when you have
    a citation's details but not its DOI — this is the alternative to guessing."""
    q = urllib.parse.quote(ref_string)
    j = litrev_get(f"https://api.crossref.org/works?query.bibliographic={q}&rows=1")
    items = (j or {}).get("message", {}).get("items", [])
    if not items:
        return None
    m = items[0]
    return {
        "doi": m.get("DOI"),
        "title": (m.get("title") or [""])[0],
        "authors": crossref_authors(m),
        "year": crossref_year(m),
        "score": m.get("score"),
    }


def search_openalex(query: str, n: int = 10, filters: str = "") -> list[dict]:
    """Search OpenAlex (open scholarly index, ~250M works). Returns up to n
    hits as [{doi, title, authors, year, cited_by, venue, oa_url}]. `filters` is an
    OpenAlex filter string, e.g. 'from_publication_date:2022-01-01'.
    Raises RuntimeError when no API key is available, OpenAlex rejects it
    or reports the daily budget exhausted, or a redirect is not followed:
    never retry anonymously; go on with the non-OpenAlex sources."""
    q = urllib.parse.quote(query)
    flt = f"&filter={filters}" if filters else ""
    j = litrev_openalex_get(
        f"https://api.openalex.org/works?search={q}&per-page={min(n, 25)}"
        f"&sort=cited_by_count:desc{flt}"
    )
    out = []
    for w in (j or {}).get("results", [])[:n]:
        loc = w.get("primary_location") or {}
        venue = ((loc.get("source") or {}) or {}).get("display_name")
        out.append(
            {
                "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
                "title": w.get("title"),
                "authors": openalex_authors(w),
                "year": w.get("publication_year"),
                "cited_by": w.get("cited_by_count"),
                "venue": venue,
                "oa_url": (w.get("open_access") or {}).get("oa_url"),
            }
        )
    return out


def expand_citations(doi: str, n_backward: int = 50, n_forward: int = 15) -> dict:
    """One citation-graph step in both directions via OpenAlex.
    `references` is the backward step — the paper's own bibliography (outgoing
    citations), via `filter=cited_by:<id>`, sorted most-cited first.
    `cited_by` is the forward step — papers that cite this one (incoming
    citations), via `filter=cites:<id>`. Each entry is {doi, title, authors,
    year, cited_by}. Three OpenAlex requests total (up to five when a degraded
    list query retries without `authorships`); returns empty lists when the
    DOI is unknown to OpenAlex or a transient error hit the list endpoint.
    Raises RuntimeError with actionable guidance when no API key is
    available, OpenAlex rejects it (401/409), the key is over its usage
    limit (429 after one retry) or a redirect is not followed. Do not retry
    anonymously."""
    enc = quote_doi_path(doi)
    work = litrev_openalex_get(
        f"https://api.openalex.org/works/doi:{enc}?select=id"
    )
    work_id = ((work or {}).get("id") or "").rsplit("/", 1)[-1]
    if not work_id:
        return {"references": [], "cited_by": []}

    def _rows(results: list) -> list[dict]:
        out = []
        for w in results or []:
            out.append(
                {
                    "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
                    "title": w.get("title"),
                    "authors": openalex_authors(w),
                    "year": w.get("publication_year"),
                    "cited_by": w.get("cited_by_count"),
                }
            )
        return out

    def _list(filter_expr: str, n: int) -> list[dict]:
        base = (
            f"https://api.openalex.org/works?filter={filter_expr}"
            f"&sort=cited_by_count:desc&per-page={min(n, 100)}"
        )
        j = litrev_openalex_get(base + "&select=doi,title,publication_year,cited_by_count,authorships")
        if j is None:



            j = litrev_openalex_get(base + "&select=doi,title,publication_year,cited_by_count")
        return _rows((j or {}).get("results", []))

    return {
        "references": _list(f"cited_by:{work_id}", n_backward),
        "cited_by": _list(f"cites:{work_id}", n_forward),
    }


def html_decode(s: str) -> str:
    """Minimal HTML entity decode for DOI extraction (lt/gt/amp/nbsp/slash)."""
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"), ("&nbsp;", " "), ("&#x2F;", "/"), ("&#47;", "/")):
        s = s.replace(a, b)
    return s


def extract_dois(text: str) -> list[str]:
    """Pull every DOI-looking string from `text` (for feeding to verify_dois).
    HTML-decoded, balanced-paren SICI, `</`-truncated, markdown/punct-stripped."""
    decoded = html_decode(text)
    out: set[str] = set()
    for m in re.findall(DOI_PATTERN, decoded):
        d = m.split("</")[0]
        if d.count("<") != d.count(">"):
            d = d.split("<")[0]
        d = d.rstrip("_]*>`,;:")
        if d.endswith("."):
            d = d[:-1]

        surplus = d.count(")") - d.count("(")
        if surplus > 0:
            d = d[:len(d) - min(surplus, len(d) - len(d.rstrip(")")))]
        if len(d) > 8:
            out.add(d)
    return sorted(out)


def litrev_paren_doi(draft: str) -> bool:
    """True when a markdown link to doi.org in `draft` holds a ( before the ) that
    ends it, with no white space between. A loop and not a pattern, since a
    pattern for this takes time that grows with the square of a run of ( and
    the cube of a run of links that never end."""
    link = "](https://doi.org/"
    link_end = re.compile(r"[)\s]")
    at = draft.find(link)
    while at >= 0:
        end = link_end.search(draft, at + len(link))
        if end is None:
            return False
        if end.group() == ")" and "(" in draft[at + len(link):end.start()]:
            return True

        at = draft.find(link, end.start())
    return False


def style_pass(draft: str, model: str | None = None) -> dict:
    """Deterministic prose lint. Returns {ok, issues:[{code,note}]} where each
    code is one of EMDASH/HONEST/PROCNOTE/PARENDOI/LONGHEAD/FLATSTRUCT.

    No LLM call by design: drafts routinely quote web/paper-retrieved
    third-party text, and a free-text fix hint the agent is instructed to
    apply would be an indirect-injection channel. The deterministic regex
    codes are the load-bearing checks. `model` is accepted and ignored."""
    del model
    issues: list[dict] = []
    w = len(draft.split()) or 1
    em = draft.count("—")
    if em > 6 and 1000 * em / w > 8:
        issues.append({"code": "EMDASH", "note": f"{em} em-dashes ({1000*em/w:.0f}/1kw); replace most with comma/colon/period, keep at most one per paragraph"})
    m = re.search(r"\b(the\s+|an?\s+)?honest(ly)?\s+(answer|summary|read|reading|look|perspective|assessment|appraisal|take|view)\b", draft, re.I)
    if m:
        issues.append({"code": "HONEST", "note": f"{m.group(0)!r}: drop the framing, write the sentence it was guarding"})
    if re.search(r"(DOIs?\s+(were\s+)?verif|verified against (CrossRef|PubMed)|no retraction|current as of)", draft, re.I):
        issues.append({"code": "PROCNOTE", "note": "process-narration line present; delete it"})
    if litrev_paren_doi(draft):
        issues.append({"code": "PARENDOI", "note": "DOI href contains literal ( ); URL-encode as %28 %29 so the markdown link survives simpler renderers"})
    h2 = [ln for ln in draft.split("\n") if ln.startswith("## ")]
    long_h2 = [ln for ln in h2 if len(ln.split()) > 8]
    if len(long_h2) >= 2:
        issues.append({"code": "LONGHEAD", "note": f"{len(long_h2)} headings read as sentences; shorten to <=6-word noun phrases"})
    if len(h2) >= 7 and not any(ln.startswith("### ") for ln in draft.split("\n")):
        issues.append({"code": "FLATSTRUCT", "note": f"{len(h2)} top-level sections, no subsections; group related ## under a parent and demote to ###"})
    return {"ok": len(issues) == 0, "issues": issues}
