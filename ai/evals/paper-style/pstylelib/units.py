"""Pull the text unit for each task type out of an extracted paper."""
from __future__ import annotations

import re

from . import textutil as T

KINDS = ["abstract", "intro_opening", "contributions", "approach_overview",
         "eval_results", "related_opening"]
GROUP_OF_KIND = {
    "abstract": "abstract", "intro_opening": "introduction", "contributions": "introduction",
    "approach_overview": "approach", "eval_results": "evaluation", "related_opening": "related",
    "revision": "abstract",
}
CONTRIB = re.compile(r"contributions?\b|we make the following|this (?:paper|work) makes|"
                     r"(?:main|key) (?:ideas|results) of this (?:paper|work)", re.I)
CONTRIB_ITEM = re.compile(
    r"^(?:- |Contribution \d|\(C\d\)|C\d[:.)]|\(\d\)|\d[.)] |First,|Second,|Third,|Finally,|"
    r"We (?:propose|present|develop|define|design|implement|evaluate|show|describe|introduce|"
    r"demonstrate|devise|formulate|provide|identify|study|build|create)\b)")
HEADING_RESIDUE = re.compile(r"(?:^|\s)[A-H]\.\s+(?:[A-Z][a-z]+\s?){1,4}(?=\s[A-Z])")
RESULT_WORDS = re.compile(r"speedup|faster|slower|outperform|achiev|improv|reduc|better|"
                          r"compared|higher|lower|precision|recall|found|detect", re.I)
OVERVIEW_HEAD = re.compile(r"overview|approach|design|method|framework|algorithm|solution|"
                           r"system|technique|our |proposed", re.I)
OVERVIEW_TEXT = re.compile(r"\b(we (?:present|describe|propose|develop|introduce|outline)|"
                           r"this section|our approach|overview|consists of|is composed of)\b", re.I)


def _words(paras) -> int:
    return sum(T.word_count(p) for p in paras)


def _group(doc, group):
    return [p for s in doc["sections"] if s["group"] == group for p in s["paragraphs"]]


def _first_section_paras(doc, group):
    for s in doc["sections"]:
        if s["group"] == group and len(s["paragraphs"]) >= 1:
            return s["paragraphs"]
    return []


def unit_problems(paras) -> list:
    """Automatic sanity checks (used for test units, which are not read by hand)."""
    problems = []
    text = "\n\n".join(paras or [])
    if not paras:
        return ["missing"]
    if HEADING_RESIDUE.search(text):
        problems.append("possible merged subsection heading")
    if re.search(r"\b(?:Fig\.|Figure|Table)\s*\d+\s*[:.]\s", text):
        problems.append("possible caption text")
    if any(len(T.split_sentences(p)) == 0 for p in paras):
        problems.append("empty paragraph")
    for p in paras:
        body = p[2:] if p.startswith("- ") else p
        if not re.search(r"[.!?:;)\]\"'”]\s*$", body):
            problems.append("paragraph ends mid-sentence")
            break
        if body[:1].islower():
            problems.append("paragraph starts mid-sentence")
            break
    mathy = len(re.findall(r"[∀-⋿←-⇿<>=^_{}|′×]|\. \. \.", text))
    if mathy > 0.015 * max(1, len(text)):
        problems.append("math-heavy (%d symbols)" % mathy)
    return problems


def unit(doc, kind: str, raw: bool = False):
    """The unit's paragraphs (cleaned when a verified cleanup is cached), or None."""
    paras = raw_unit(doc, kind)
    if paras is None or raw:
        return paras
    from . import clean
    if clean.failed(paras):
        return None                       # the cleanup found no usable prose
    cleaned = clean.cached(paras)
    out = list(cleaned if cleaned is not None else paras)
    if out:
        out[0] = re.sub(r"^\d+(?:\.\d+)+\s+(?:[A-Z][\w\-]*\s){1,6}(?=[A-Z])", "", out[0])
    return out


def raw_unit(doc, kind: str):
    """Return the list of paragraphs for this unit, or None if unavailable."""
    if kind in ("abstract", "revision"):
        paras = _group(doc, "abstract")
        return paras if 80 <= _words(paras) <= 450 else None
    if kind == "intro_opening":
        intro = [p for p in _group(doc, "introduction") if not p.startswith("- ")]
        take = []
        for p in intro:
            take.append(p)
            if len(take) >= 2 and _words(take) >= 140:
                break
        return take if 120 <= _words(take) <= 450 else None
    if kind == "contributions":
        intro = _group(doc, "introduction")
        for i, p in enumerate(intro):
            if i == 0 or not CONTRIB.search(p):
                continue
            # trim the lead-in paragraph to start at the lead-in sentence
            sents = T.split_sentences(p)
            start = next((k for k, s in enumerate(sents) if CONTRIB.search(s)), 0)
            lead = " ".join(sents[start:])
            lead = re.sub(r"^[A-H]\.\s+Contributions?\s+", "", lead)
            items = []
            for q in intro[i + 1:i + 8]:
                if CONTRIB_ITEM.match(q):
                    items.append(q)
                else:
                    break
            take = ([lead] if T.word_count(lead) >= 4 else []) + items
            if len(items) >= 2 and 60 <= _words(take) <= 450:
                return take
        return None
    if kind == "approach_overview":
        sections = [s for s in doc["sections"] if s["group"] == "approach" and s["paragraphs"]
                    and not re.match(r"^\d+\.\d", s["heading"])]
        if not sections:
            return None
        pick = next((s for s in sections if OVERVIEW_HEAD.search(s["heading"])
                     or OVERVIEW_TEXT.search(s["paragraphs"][0])), sections[0])
        paras = pick["paragraphs"]
        take = paras[:1] if T.word_count(paras[0]) >= 110 else paras[:2]
        return take if 90 <= _words(take) <= 400 else None
    if kind == "eval_results":
        ev = [p for p in _group(doc, "evaluation") if not p.startswith("- ")]
        for i, p in enumerate(ev):
            if i == 0:
                continue
            if len(T.numbers(p)) >= 2 and RESULT_WORDS.search(p) and T.word_count(p) >= 70:
                take = [p]
                if T.word_count(p) < 120 and i + 1 < len(ev):
                    take.append(ev[i + 1])
                return take if _words(take) <= 400 else [p]
        return None
    if kind == "related_opening":
        paras = _group(doc, "related")
        if not paras:
            return None
        take = paras[:1] if T.word_count(paras[0]) >= 110 else paras[:2]
        return take if 90 <= _words(take) <= 400 else None
    raise ValueError("unknown unit kind %r" % kind)
