"""Deletion-only cleanup of extracted units (figure text, fused headings, joined words).

A model may only delete text and fix spacing; `verify` rejects anything else.
Results are cached by the hash of the raw unit text.
"""
from __future__ import annotations

import hashlib
import re

from . import common as C

PROMPT = """The passage below was extracted from a PDF of a research paper. It may contain extraction artifacts: text from figures, tables, charts, or code listings; running headers or footers; page numbers; footnotes; section or subsection headings fused into a paragraph; sentence fragments cut off at a page or column break; and words joined without spaces.

Return the passage with those artifacts removed and with spaces restored between joined words. If a sentence is cut off at the start or end of the passage, remove the fragment. Do not change, add, reorder, or paraphrase any other word or punctuation mark. Keep the blank lines between paragraphs. Return only the cleaned passage, with no commentary.

Passage:

{text}"""


def cache_dir():
    return C.CORPUS / "clean"


def raw_hash(paras) -> str:
    return hashlib.sha1("\n\n".join(paras).encode("utf-8")).hexdigest()[:16]


def failed(paras) -> bool:
    rec = C.load_json(cache_dir() / ("%s.json" % raw_hash(paras)))
    return bool(rec) and not rec.get("ok")


def cached(paras):
    rec = C.load_json(cache_dir() / ("%s.json" % raw_hash(paras)))
    if rec and rec.get("ok"):
        return rec["paragraphs"]
    return None


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _norm(text: str) -> str:
    """Squash for verification: hyphens, dashes, quote styles, and case may change."""
    text = re.sub(r"[\s\-\u2010-\u2015\u00ad]+", "", text)
    text = re.sub(r"[\u2018\u2019\u201a`]", "'", text)
    text = re.sub(r"[\u201c\u201d\u201e]", '"', text)
    return text.replace("\u00d7", "x").lower()


def _is_subsequence(small: str, big: str) -> bool:
    it = iter(big)
    return all(ch in it for ch in small)


def verify(original: str, cleaned: str) -> list:
    problems = []
    a, b = _norm(original), _norm(cleaned)
    if not b:
        return ["empty"]
    if len(b) < 0.5 * len(a):
        problems.append("removed more than half of the text")
    if not _is_subsequence(b, a):
        problems.append("not deletion-only")
    raw_lower = a
    for w in re.findall(r"[A-Za-z]{4,}", cleaned):
        if w.lower() not in raw_lower:
            problems.append("new word %r" % w)
            break
    return problems


def clean(paras, small_first: bool = True):
    """Return (paragraphs, record). Uses the cache; calls a model on a miss."""
    from . import runner
    hit = cached(paras)
    if hit is not None:
        return hit, {"cached": True}
    original = "\n\n".join(paras)
    attempts = []
    for small in ([True, False] if small_first else [False]):
        try:
            reply = runner.claude_utility(PROMPT.format(text=original), "clean-unit", small=small).strip()
        except RuntimeError as err:
            attempts.append({"small": small, "error": str(err)[:200]})
            continue
        problems = verify(original, reply)
        attempts.append({"small": small, "problems": problems, "reply": reply if problems else None})
        if not problems:
            out = [p.strip() for p in re.split(r"\n\s*\n", reply) if p.strip()]
            rec = {"ok": True, "paragraphs": out, "attempts": attempts,
                   "removed_chars": len(_squash(original)) - len(_squash(reply))}
            C.save_json(cache_dir() / ("%s.json" % raw_hash(paras)), rec)
            return out, rec
    rec = {"ok": False, "attempts": attempts}
    C.save_json(cache_dir() / ("%s.json" % raw_hash(paras)), rec)
    return paras, rec
