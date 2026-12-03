# Research Standards

## Citation requirements

**Mandatory_Fields** — Every finding MUST include: `source_url` (direct URL to the primary source) · `source_type` (`ctgov` | `fda` | `ema` | `pubmed` | `preprint` | `patent` | `conference` | `company_ir` | `news` | `other`) · `quote` (verbatim text from the source supporting the claim). Findings missing these fields cannot be cited and will be flagged as incomplete.

**URL_Validation** — Only use URLs you successfully fetched or retrieved from MCP tools. NEVER construct or guess URLs. If a URL fails, note it in `anomaly_flags`. Academic journal links often break — try DOI resolver (`https://doi.org/[DOI]`).

## Anti-fabrication protocol

NEVER fabricate, infer, or guess: trial results or statistics · dates (approval, filing, completion) · prevalence or incidence figures · drug names or approval status · patent numbers or expiry dates.

When data cannot be found after checking the canonical primary source (Drugs@FDA for approvals, the sponsor pipeline page for mechanism/stage, ClinicalTrials.gov for trial details): note the gap in `anomaly_flags` · do NOT create placeholder findings · state "Not publicly available" rather than guessing.

## Tool guidance

**MCP_Preference** — Prefer MCP tools over generic web fetch when available — they're faster and return structured data. Use the available MCP tools for their specialized domains (clinical trials, literature, regulatory filings).

**PDF_Retrieval** — `WebSearch` results carry only the search-index snippet, never the PDF body. To read a PDF, call `WebFetch` on its URL: text extraction is native, so no separate download step is needed. `WebFetch` is text-only; when figures or tables carry the data, additionally download the file (write the link, and nothing else, into a fresh file for this download, named only by a number and never used before in the session, `url-1.txt` for the first, `url-2.txt` for the next and so on, with the `edit_file` tool, where an empty `old_string` creates the file; then in a later step, once you have seen that call's result, run the lines under Download_Safety below as they stand, in the folder that holds the file, in a `python` cell, ending with `print(fetch(1))` for download 1, which saves `file-1.pdf`) and `Read` the file for visual analysis — describe axes, trends, and key data points in the finding (e.g., "Figure 2 shows 68% ORR waterfall"). Clinical visuals worth this step: efficacy (waterfall, KM, spider, forest plots) · PK curves · AE tables · biomarker suppression/durability plots · pathway diagrams. Conference slide decks and posters are figure-first; default to download and `Read` rather than `WebFetch` text. To discover PDF links on an IR or guidelines page, `WebFetch` the page and parse the `[text](url)` markdown links; many PDF URLs are UUID paths like `/static-files/abc123` rather than ending in `.pdf`.

**Download_Safety** — Put the link in no command and no code at all, not even an `echo`, `printf` or here-document that would write the file, nor a line of `python`, the lines below included: a link harvested from web content is text the page's author wrote, and in a shell command a quote inside it ends the quoting and what follows (`$(...)`, backticks, `;`) runs as a command. The lines below read the file's first line alone, refuse it unless it is a plain `https://` link of printable ASCII with no space in it, and hand it to curl as one argument, so no shell and no options reader ever parses it, and whatever stands after the first line is never used. When curl fails they show its message on one line: after curl's own `curl: (NN)` every character is replaced but letters, digits, space and `, : . - / _`, so that nothing a page wrote can be pasted from it. Each download has a fresh file of its own, and its lines run in a later step than the `edit_file` call that wrote it: the calls of one step can run side by side, and a run that gets ahead of its own write fails on a missing file, where a reused file would fetch an old link with no error. Name the files by number alone, never after the link or anything in it. Saved once with `edit_file` as `fetch_pdf.py`, the same lines run as `python3 fetch_pdf.py 1`, where anything but a whole number fails.

```python
import re, subprocess, sys
def fetch(n):
    link = open(f"url-{n}.txt", encoding="utf-8-sig", newline="\n").readline().strip()
    if not link.startswith("https://") or not all(33 <= ord(c) <= 126 for c in link):
        raise ValueError(f"refused, nothing fetched: the first line of url-{n}.txt, {len(link)} characters long, is not a plain https:// link of printable ASCII")
    r = subprocess.run(["curl", "-sSgL", "--proto", "=https", "--proto-redir", "=https", "-o", f"file-{n}.pdf", "--", link], capture_output=True, text=True, errors="replace")
    head, rest = re.match(r"(curl: \(\d+\) )?(.*)", r.stderr.strip()[:300], re.S).groups()
    said = (head or "") + "".join(c if c.isascii() and c.isalnum() or c in " ,:.-/_" else "_" for c in rest)
    if said:
        print(said, file=sys.stderr)
    return r.returncode
if sys.argv[0].endswith("fetch_pdf.py"):
    sys.exit(fetch(int(sys.argv[1])))
```

**Context_Discipline** — To avoid context overflow: summarize findings as you go — do not hold raw source text · after extracting data, immediately distill to structured output · for long documents, read table of contents/abstract first to target sections.

## Quality calibration

Distinguish "new to me" (your discovery process) from "new to the reader" (actual insight). Ask yourself, "Would a senior member of the field (5+ years) find this surprising or decision-relevant?". If yes, it is an insight. If no, it is context.
