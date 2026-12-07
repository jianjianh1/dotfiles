"""Corpus selection from OpenAlex, open-access PDF download, and splits."""
from __future__ import annotations

import random
import re
import shutil
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from . import common as C

OPENALEX = "https://api.openalex.org"
AUTHORS = {"sadayappan": "A5027517817", "rountev": "A5039624297"}
SELECT = ("id,doi,title,publication_year,type,authorships,primary_location,"
          "locations,best_oa_location,open_access,cited_by_count,primary_topic")
YEARS = (2005, 2026)
MAX_AUTHORS = 6

# Domains we never script downloads from (publisher sites; see README).
BLOCKED_HOSTS = ("dl.acm.org", "ieeexplore.ieee.org", "link.springer.com",
                 "sciencedirect.com", "onlinelibrary.wiley.com")
EXCLUDE_TITLE = re.compile(
    r"\b(survey|overview|past, present|tutorial|keynote|panel|poster|"
    r"extended abstract|doctoral|workshop report|erratum|corrigendum|"
    r"proceedings|preface|editorial|cardiac|cardiomyocyte|mri|tumou?r|pet\b|"
    r"lesion|dark matter|reheating|clinical|patient)\b", re.I)
IN_DOMAIN_FIELDS = {"Computer Science", "Mathematics", "Engineering"}
HPC_WORDS = re.compile(
    r"\b(gpu|cuda|kernel|parallel|compil|tensor|sparse|polyhedral|loop|"
    r"tiling|cache|memory|data movement|stencil|mpi|simd|vectoriz|"
    r"analysis|static|dynamic|android|java|points-to|call graph|"
    r"performance|scheduling|code generation|optimi)", re.I)


def _role(authorships, author_id):
    ids = [((a.get("author") or {}).get("id") or "") for a in authorships]
    for i, aid in enumerate(ids):
        if aid.endswith(author_id):
            if i == 0:
                return "first"
            if i == len(ids) - 1:
                return "last"
            return "mid"
    return None


def _arxiv_id(work) -> str | None:
    for loc in work.get("locations") or []:
        for key in ("landing_page_url", "pdf_url"):
            url = loc.get(key) or ""
            m = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}|[a-z\-]+/[0-9]{7})", url)
            if m:
                return m.group(1)
    return None


def _pdf_urls(work):
    seen, urls = set(), []
    locs = [work.get("best_oa_location")] + list(work.get("locations") or [])
    for loc in locs:
        if not loc or not loc.get("is_oa"):
            continue
        url = loc.get("pdf_url")
        if not url or url in seen:
            continue
        seen.add(url)
        host = urllib.parse.urlparse(url).netloc.lower()
        urls.append({"url": url, "host": host,
                     "source": ((loc.get("source") or {}).get("display_name")),
                     "version": loc.get("version"), "license": loc.get("license"),
                     "blocked": any(host.endswith(b) for b in BLOCKED_HOSTS)})
    return urls


def _record(work):
    auths = work.get("authorships") or []
    topic = work.get("primary_topic") or {}
    src = ((work.get("primary_location") or {}).get("source") or {})
    return {
        "openalex": work["id"].rsplit("/", 1)[-1],
        "doi": work.get("doi"),
        "title": " ".join((work.get("title") or "").split()),
        "year": work.get("publication_year"),
        "type": work.get("type"),
        "venue": src.get("display_name"),
        "venue_id": (src.get("id") or "").rsplit("/", 1)[-1] or None,
        "n_authors": len(auths),
        "authors": [{"id": ((a.get("author") or {}).get("id") or "").rsplit("/", 1)[-1],
                     "name": (a.get("author") or {}).get("display_name"),
                     "institutions": [i.get("display_name") for i in a.get("institutions") or []]}
                    for a in auths],
        "roles": {k: _role(auths, v) for k, v in AUTHORS.items()},
        "cited_by": work.get("cited_by_count", 0),
        "field": ((topic.get("field") or {}).get("display_name")),
        "subfield": ((topic.get("subfield") or {}).get("display_name")),
        "arxiv": _arxiv_id(work),
        "pdf_urls": _pdf_urls(work),
    }


def openalex_works(filter_str: str, select: str = SELECT, max_pages: int = 10):
    """Page-number paging (cursor paging beyond page 1 needs an API key)."""
    out = []
    for page in range(1, max_pages + 1):
        params = {"filter": filter_str, "per-page": "200", "page": str(page), "select": select}
        data = C.http_json(OPENALEX + "/works?" + urllib.parse.urlencode(params))
        results = data.get("results") or []
        out.extend(results)
        if len(results) < 200:
            break
    return out


def eligibility(rec) -> list:
    """Return the reasons a candidate is ineligible (empty list = eligible)."""
    why = []
    if not rec["year"] or not (YEARS[0] <= rec["year"] <= YEARS[1]):
        why.append("year")
    if rec["type"] not in ("article", "conference-paper", "proceedings-article", "preprint"):
        why.append("type:%s" % rec["type"])
    if rec["n_authors"] > MAX_AUTHORS:
        why.append("authors>%d" % MAX_AUTHORS)
    if not any(r in ("first", "last") for r in rec["roles"].values()):
        why.append("role")
    if EXCLUDE_TITLE.search(rec["title"] or ""):
        why.append("title")
    if rec["field"] not in IN_DOMAIN_FIELDS and not HPC_WORDS.search(rec["title"] or ""):
        why.append("field:%s" % rec["field"])
    return why


def fetch_candidates() -> list:
    by_id = {}
    for name, aid in AUTHORS.items():
        works = openalex_works("author.id:%s,publication_year:%d-%d" % (aid, YEARS[0], YEARS[1]))
        C.log("openalex: %d works for %s" % (len(works), name))
        for w in works:
            rec = _record(w)
            by_id[rec["openalex"]] = rec
    cands = sorted(by_id.values(), key=lambda r: (-(r["cited_by"] or 0), r["openalex"]))
    for rec in cands:
        rec["ineligible"] = eligibility(rec)
        rec["joint"] = all(r is not None for r in rec["roles"].values())
    C.save_json(C.CORPUS / "candidates.json", cands)
    return cands


# ---------------------------------------------------------------- arXiv match

def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _title_similarity(a: str, b: str) -> float:
    ta, tb = set(_norm_title(a).split()), set(_norm_title(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def arxiv_search_title(title: str, surnames) -> str | None:
    """Title match on arXiv (word Jaccard >= 0.85) plus two shared surnames.

    Ambiguous matches (similarity below 1.0) are logged for hand review.
    """
    words = [w for w in _norm_title(title).split() if len(w) > 2][:12]
    if not words:
        return None
    q = " AND ".join("ti:%s" % w for w in words)
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": q, "max_results": "5"})
    try:
        root = ET.fromstring(C.http_get(url))
    except Exception as err:  # network or parse failure: no match
        C.log("arxiv search failed:", err)
        return None
    ns = {"a": "http://www.w3.org/2005/Atom"}
    need = min(2, len([s for s in surnames if s]))
    for entry in root.findall("a:entry", ns):
        etitle = entry.findtext("a:title", default="", namespaces=ns)
        names = " ".join(a.findtext("a:name", default="", namespaces=ns)
                         for a in entry.findall("a:author", ns)).lower()
        shared = sum(1 for s in surnames if s and s.lower() in names)
        sim = _title_similarity(title, etitle)
        if sim >= 0.85 and shared >= need:
            eid = entry.findtext("a:id", default="", namespaces=ns)
            m = re.search(r"abs/(.+?)(v\d+)?$", eid)
            if m:
                if sim < 1.0:
                    C.log("  REVIEW arXiv match %.2f: %r ~ %r" % (sim, title, " ".join(etitle.split())))
                return m.group(1)
    return None


def merge_semantic_scholar(cands) -> None:
    """Add Semantic Scholar arXiv ids and open-access PDF links (one batch call)."""
    import json as _json
    import urllib.request
    want = [r for r in cands if not r["ineligible"] and r.get("doi")]
    ids = ["DOI:" + r["doi"].replace("https://doi.org/", "") for r in want]
    s2 = {}
    for start in range(0, len(ids), 400):
        req = urllib.request.Request(
            "https://api.semanticscholar.org/graph/v1/paper/batch?fields=openAccessPdf,externalIds",
            data=_json.dumps({"ids": ids[start:start + 400]}).encode(),
            headers={"User-Agent": C.USER_AGENT, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                res = _json.load(resp)
        except Exception as err:
            C.log("semantic scholar batch failed:", err)
            return
        for rec, s in zip(want[start:start + 400], res):
            if s:
                s2[rec["openalex"]] = s
    for rec in want:
        s = s2.get(rec["openalex"]) or {}
        ax = (s.get("externalIds") or {}).get("ArXiv")
        if ax and not rec.get("arxiv"):
            rec["arxiv"] = ax
        rec["s2_pdf"] = (s.get("openAccessPdf") or {}).get("url") or None


# ---------------------------------------------------------------- download

def _fresh_dir(paper_id: str, source: str) -> Path:
    d = C.RAW / paper_id / source
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    return d


def par_search(title: str, surnames) -> str | None:
    """NSF Public Access Repository: exact-title search, then the record's PDF link."""
    url = "https://par.nsf.gov/search/term:" + urllib.parse.quote('"%s"' % title)
    try:
        page = C.http_get(url).decode("utf-8", "replace")
    except RuntimeError:
        return None
    for link in re.findall(r'href="(https://par\.nsf\.gov/biblio/\d+[^"]*)"', page)[:3]:
        try:
            rec_page = C.http_get(link).decode("utf-8", "replace")
        except RuntimeError:
            continue
        t = re.search(r'name="citation_title" content="([^"]*)"', rec_page)
        pdf = re.search(r'name="citation_pdf_url" content="([^"]*)"', rec_page)
        authors = " ".join(re.findall(r'name="citation_author" content="([^"]*)"', rec_page)).lower()
        if not (t and pdf):
            continue
        shared = sum(1 for s in surnames if s and s.lower() in authors)
        if _title_similarity(title, t.group(1)) >= 0.85 and shared >= min(2, len(surnames)):
            return pdf.group(1)
    return None


def _cached_pdf(pid: str) -> Path | None:
    for path in sorted((C.RAW / pid).glob("*/paper.pdf")) if (C.RAW / pid).exists() else []:
        if path.read_bytes()[:4] == b"%PDF":
            return path
    return None


def download_pdf(rec) -> Path | None:
    """Try arXiv first, then open-access locations on non-publisher hosts, then NSF PAR."""
    pid = rec["openalex"]
    manual = C.MANUAL / ("%s.pdf" % pid)
    if manual.exists():
        return manual
    cached = _cached_pdf(pid)
    if cached:
        return cached
    tries = []
    if rec.get("arxiv"):
        tries.append(("arxiv", "https://arxiv.org/pdf/%s" % rec["arxiv"]))
    for i, loc in enumerate(rec.get("pdf_urls") or []):
        if not loc["blocked"] and "arxiv.org" not in loc["host"]:
            tries.append(("oa%d" % i, loc["url"]))
    s2 = rec.get("s2_pdf")
    if s2:
        host = urllib.parse.urlparse(s2).netloc.lower()
        blocked = any(host.endswith(b) for b in BLOCKED_HOSTS) or host == "doi.org"
        if not blocked and "arxiv.org" not in host and s2 not in [u for _, u in tries]:
            tries.append(("s2", s2))
    if not tries and (rec.get("year") or 0) >= 2014:
        surnames = [a["name"].split()[-1] for a in rec.get("authors") or [] if a.get("name")]
        par = par_search(rec["title"], surnames)
        if par:
            tries.append(("par", par))
    for source, url in tries:
        try:
            data = C.http_get(url)
        except RuntimeError as err:
            C.log("  miss %s: %s" % (source, err))
            continue
        if not data.startswith(b"%PDF"):
            C.log("  miss %s: not a PDF" % source)
            continue
        d = _fresh_dir(pid, source)
        path = d / "paper.pdf"
        path.write_bytes(data)
        rec["pdf_source"] = url
        return path
    return None


# ---------------------------------------------------------------- selection

def era(year: int) -> str:
    if year <= 2012:
        return "2005-2012"
    if year <= 2019:
        return "2013-2019"
    return "2020-2026"


def author_key(rec) -> str:
    if rec.get("joint"):
        return "joint"
    return "sadayappan" if rec["roles"].get("sadayappan") else "rountev"


def _first_author(rec) -> str:
    return (rec["authors"][0]["id"] if rec["authors"] else "") or ""


def dedupe(recs):
    """Drop preprint/published duplicates: same first author, years within 2,
    and overlapping titles. Keeps the more cited record."""
    keep = []
    for r in sorted(recs, key=lambda x: -(x["cited_by"] or 0)):
        dup = False
        for k in keep:
            if (_first_author(r) == _first_author(k) and abs((r["year"] or 0) - (k["year"] or 0)) <= 2
                    and _title_similarity(r["title"], k["title"]) >= 0.4):
                dup = True
                k.setdefault("duplicates", []).append(r["openalex"])
                break
        if not dup:
            keep.append(r)
    return keep


def rank_candidates(cands):
    """Joint papers first, then round-robin over (author, era) strata."""
    elig = dedupe([r for r in cands if not r["ineligible"]
                   and not re.search(r"\(artifact\)|artifact for|artifact of", r["title"] or "", re.I)])
    joint = sorted([r for r in elig if r["joint"]],
                   key=lambda r: (r["n_authors"] > 4, -(r["cited_by"] or 0)))
    strata: dict = {}
    for r in elig:
        if r["joint"]:
            continue
        strata.setdefault((author_key(r), era(r["year"])), []).append(r)
    for key in strata:
        strata[key].sort(key=lambda r: (r["n_authors"] > 4, -(r["cited_by"] or 0)))
    order = list(joint)
    keys = sorted(strata)
    # alternate authors: (rountev, e1), (sadayappan, e1), (rountev, e2), ...
    keys.sort(key=lambda k: (k[1], k[0]))
    while any(strata[k] for k in keys):
        for k in keys:
            if strata[k]:
                order.append(strata[k].pop(0))
    return order


def split_sizes(total: int, n_train=20, n_dev=12, n_test=12):
    """Planned 20/12/12; with fewer papers keep at least 12 for train and
    split the rest evenly between dev and test (the plan's shortfall rule)."""
    if total >= n_train + n_dev + n_test:
        return n_train, n_dev, n_test
    held = min(n_dev, max(0, (total - 12) // 2))
    return total - 2 * held, held, held


def split_papers(selected, seed=7):
    """Within each author group, the most cited papers go to train; the rest
    alternate between dev and test so every split sees every group."""
    n_train, n_dev, n_test = split_sizes(len(selected))
    total = n_train + n_dev + n_test
    groups: dict = {}
    for r in sorted(selected, key=lambda r: -(r["cited_by"] or 0)):
        groups.setdefault(author_key(r), []).append(r)
    train, dev, test = [], [], []
    rng = random.Random(seed)
    for key in sorted(groups):
        g = groups[key]
        k_train = round(len(g) * n_train / total)
        train.extend(g[:k_train])
        rest = g[k_train:]
        rng.shuffle(rest)
        for r in rest:
            (dev if len(dev) <= len(test) else test).append(r)
    # rebalance rounding so the sizes match the plan
    pool = sorted(dev + test, key=lambda r: -(r["cited_by"] or 0))
    while len(train) < n_train and pool:
        r = pool.pop(0)
        (dev if r in dev else test).remove(r)
        train.append(r)
    while len(dev) > n_dev:
        test.append(dev.pop())
    while len(test) > n_test:
        dev.append(test.pop())
    return train, dev[:n_dev], test[:n_test]
