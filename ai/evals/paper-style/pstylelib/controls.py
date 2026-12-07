"""Control papers: the same venues and era, authors outside both groups."""
from __future__ import annotations

import random
import re
import urllib.parse
from collections import Counter

from . import common as C
from . import corpus

EXCLUDED_INSTITUTIONS = ("Ohio State University", "University of Utah")
VENUES = re.compile(
    r"Programming Language Design|Principles and Practice of Parallel Programming|"
    r"High Performance Computing, Networking, Storage|International Conference on Supercomputing|"
    r"Code Generation and Optimization|Parallel Architectures and Compilation|"
    r"Parallel and Distributed Processing Symposium|Architecture and Code Optimization|"
    r"ACM on Programming Languages|International Conference on Software Engineering|"
    r"Foundations of Software Engineering|Software Testing and Analysis|Automated Software Engineering|"
    r"Compiler Construction|High Performance Computing, Data, and Analytics|"
    r"Conference on Parallel Processing|Transactions on Programming Languages|"
    r"Transactions on Software Engineering|Principles of Programming Languages|SIGPLAN|"
    r"Object-Oriented Programming", re.I)
TOPIC = re.compile(
    r"\b(compil\w*|parallel\w*|gpus?|cuda|sparse|tensors?|loops?|polyhedral|stencils?|mpi|simd|"
    r"vectoriz\w*|cache|caches|locality|static analysis|program analysis|points-to|call graphs?|"
    r"android|data races?|concurren\w*|profil\w*|autotun\w*|code generation|scheduling|multicore|"
    r"many-core|distributed|performance|matrix|spmv|spmm|test generation|symbolic execution|"
    r"memory)\b", re.I)


def _group_author_ids(cands) -> set:
    return {a["id"] for rec in cands for a in rec["authors"] if a.get("id")}


def select_controls(selected, cands, n=12, seed=11, check=None):
    venues = Counter(r["venue_id"] for r in cands
                     if r.get("venue_id") and r.get("venue") and VENUES.search(r["venue"]))
    venue_ids = [v for v, _ in venues.most_common(25)]
    if not venue_ids:
        return []
    banned = _group_author_ids(cands)
    filt = ("primary_location.source.id:%s,publication_year:2008-2026,"
            "open_access.any_repository_has_fulltext:true,cited_by_count:>4" % "|".join(venue_ids))
    params = {"filter": filt, "sample": "400", "seed": str(seed), "per-page": "200",
              "select": corpus.SELECT}
    pool = []
    for page in (1, 2):
        params["page"] = str(page)
        data = C.http_json(corpus.OPENALEX + "/works?" + urllib.parse.urlencode(params))
        for w in data.get("results") or []:
            rec = corpus._record(w)
            if not (1 <= rec["n_authors"] <= corpus.MAX_AUTHORS) or rec["cited_by"] > 400:
                continue
            if corpus.EXCLUDE_TITLE.search(rec["title"] or "") or not TOPIC.search(rec["title"] or ""):
                continue
            if any(a["id"] in banned for a in rec["authors"]):
                continue
            if any(any(x in (i or "") for x in EXCLUDED_INSTITUTIONS)
                   for a in rec["authors"] for i in a["institutions"]):
                continue
            if not rec["arxiv"] and not any(not u["blocked"] for u in rec["pdf_urls"]):
                continue
            pool.append(rec)
    C.log("control pool: %d candidates from %d venues" % (len(pool), len(venue_ids)))
    rng = random.Random(seed)
    rng.shuffle(pool)
    by_venue: dict = {}
    for rec in pool:
        by_venue.setdefault(rec["venue_id"], []).append(rec)
    order = [v for v in venue_ids if v in by_venue]
    chosen = []
    while len(chosen) < n and any(by_venue.get(v) for v in order):
        for v in order:
            if len(chosen) >= n:
                break
            while by_venue.get(v):
                rec = by_venue[v].pop(0)
                C.log("[control %d/%d] %s %s" % (len(chosen) + 1, n, rec["openalex"], rec["title"][:70]))
                path = corpus.download_pdf(rec)
                if path is None:
                    continue
                if check is not None and check(rec, path):
                    C.log("  control rejected after extraction")
                    continue
                rec["pdf_path"] = str(path)
                rec["roles"] = {}
                rec["joint"] = False
                chosen.append(rec)
                break
    return chosen
