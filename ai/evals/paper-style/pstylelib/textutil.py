"""Sentence splitting, tokenizing, numbers, and the shared normalizer.

Standard library only: the regression test imports this module with a bare
python3, and the lint depends on it.
"""
from __future__ import annotations

import re

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u00ad": ""}
ABBREVIATIONS = [
    "e.g.", "i.e.", "et al.", "etc.", "Fig.", "Figs.", "Sec.", "Secs.", "Eq.",
    "Eqs.", "vs.", "cf.", "resp.", "approx.", "No.", "Ref.", "Refs.", "Tab.",
    "Alg.", "Def.", "Thm.", "Lem.", "Prop.", "Ch.", "pp.", "Vol.", "vol.", "Dr.",
    "Prof.", "Inc.", "Corp.", "a.k.a.", "U.S.", "w.r.t.", "Ph.D.", "St.",
]
_ABBR_RE = re.compile("|".join(re.escape(a) for a in sorted(ABBREVIATIONS, key=len, reverse=True)))
_DOT = "\u2024"  # one-dot leader as a temporary stand-in for protected periods
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*")
NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100,
    "thousand": 1000, "twofold": 2, "threefold": 3, "fourfold": 4, "tenfold": 10,
    "half": 0.5, "double": 2, "triple": 3,
}


def fix_ligatures(text: str) -> str:
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    return text


def split_sentences(text: str) -> list:
    text = " ".join(text.split())
    if not text:
        return []
    protected = _ABBR_RE.sub(lambda m: m.group(0).replace(".", _DOT), text)
    protected = re.sub(r"(?<=\d)\.(?=\d)", _DOT, protected)          # decimals
    protected = re.sub(r"\b([A-Z])\.(?=\s?[A-Z]\.)", r"\1" + _DOT, protected)  # initials
    parts = re.split(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])", protected)
    return [p.replace(_DOT, ".").strip() for p in parts if p.strip()]


def words(text: str) -> list:
    return WORD_RE.findall(text)


def _num(value: str):
    value = value.replace(",", "")
    try:
        return float(value)
    except ValueError:
        return None


EXEMPT_NUMBER_CONTEXT = re.compile(
    r"(Section|Sections|Sec\.|Secs\.|Figure|Figures|Fig\.|Figs\.|Table|Tables|Tab\.|"
    r"Equation|Equations|Eq\.|Eqs\.|Algorithm|Listing|Appendix|Chapter|Theorem|Lemma|"
    r"Definition|Step|Line|Lines|Aim|Thrust|RQ|Q|Contribution)\s*\(?$", re.I)


def numbers(text: str, exempt_refs: bool = True) -> list:
    """Numeric values in text, with Section/Figure/Table references removed.

    Handles 2x, 2.0x, 2.5%, 1,024, and number words (two, threefold).
    Citation brackets such as [12] and enumerators such as (1) are skipped.
    """
    out = []
    clean = re.sub(r"\[[\d,\s\-\u2013]+\]", " ", text)          # [12], [3, 5-7]
    clean = re.sub(r"(^|\s)\((\d|[ivx]+)\)", " ", clean)          # (1) (ii) enumerators
    for m in re.finditer(r"(?<![A-Za-z])(\d+(?:,\d{3})*(?:\.\d+)?)", clean):
        before = clean[max(0, m.start() - 16):m.start()]
        if exempt_refs and EXEMPT_NUMBER_CONTEXT.search(before):
            continue
        val = _num(m.group(1))
        if val is not None:
            out.append(val)
    for m in re.finditer(r"\b(%s)\b" % "|".join(NUMBER_WORDS), clean, re.I):
        out.append(float(NUMBER_WORDS[m.group(1).lower()]))
    return out


def shingles(text: str, n: int = 8) -> set:
    toks = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", text)]
    return {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def apply_placeholders(text: str, mapping: dict) -> str:
    """Replace real names with placeholders, longest names first."""
    for placeholder, name in sorted(mapping.items(), key=lambda kv: -len(kv[1] or "")):
        if not name:
            continue
        text = re.sub(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(name), placeholder, text)
    return text


_PREAMBLE = re.compile(
    r"^\s*(here(?:'s| is| are)|below is|sure|certainly|of course|absolutely|great question|"
    r"the following|revised (?:abstract|version|text|paragraph)|final (?:text|version)|"
    r"draft)\b[^\n]*\n", re.I)
_TRAILER = re.compile(
    r"\n\s*(?:-{3,}|\*{3,}|_{3,}|#+\s*(?:change|note)|\**\s*(?:change report|changes(?: made)?|"
    r"notes?|summary of changes|what changed|edits)\s*\**\s*(?::|\n|$))[\s\S]*$", re.I)


def strip_meta(text: str):
    """Split off chat preambles and change reports. Returns (body, flags)."""
    flags = []
    body = text.strip()
    m = _PREAMBLE.match(body + "\n")
    if m and len(m.group(0)) < 200:
        flags.append("preamble")
        body = body[m.end():].strip() if m.end() <= len(body) else ""
    m = _TRAILER.search(body)
    if m and m.start() > 0.3 * len(body):
        flags.append("trailer")
        body = body[:m.start()].strip()
    body = re.sub(r"^\s*#+\s*[^\n]*\n", "", body)                   # leading heading
    body = re.sub(r"^\s*\*\*[^*\n]{1,40}\*\*\s*\n", "", body)       # **Abstract**
    return body, flags


def normalize_for_judge(text: str, mapping: dict = None) -> str:
    """Make real and generated text look alike apart from the prose itself."""
    text = fix_ligatures(text)
    text = re.sub(r"^\s*Abstract\s*[\u2014\u2013:.\-]+\s*", "", text, flags=re.I)
    text = re.sub(r"\$([^$]*)\$", r"\1", text)                       # inline math
    text = re.sub(r"\\(?:emph|textit|textbf|texttt|textsc|mathit|mathrm)\{([^}]*)\}", r"\1", text)
    text = re.sub(r"~?\\(?:cite[tp]?|citep|citet)\{[^}]*\}", " [n]", text)
    text = re.sub(r"\\(?:ref|autoref|cref|Cref)\{[^}]*\}", "N", text)
    text = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", "", text)          # other commands
    text = text.replace("{", "").replace("}", "")
    text = re.sub(r"\*\*([^*]+)\*\*|__([^_]+)__", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"\1", text)
    text = re.sub(r"\[\s*(?:\d+(?:\s*[,\u2013\-]\s*\d+)*|[A-Za-z][^\]]{0,40}\d{2})\s*\]", "[n]", text)
    text = re.sub(r"\((?:[A-Z][A-Za-z\-]+(?: et al\.)?(?:,? (?:and|&) [A-Z][A-Za-z\-]+)?,? \d{4}[a-z]?;?\s*)+\)",
                  "[n]", text)
    text = re.sub(r"(\[n\]\s*,?\s*)+\[n\]", "[n]", text)
    text = re.sub(r"[\u201c\u201d\u201e\u00ab\u00bb]", '"', text)
    text = re.sub(r"[\u2018\u2019\u201a]", "'", text)
    text = text.replace("\u2014", " - ").replace("---", " - ")
    text = text.replace("\u2013", "-").replace("--", "-")
    text = text.replace("\u00d7", "x").replace("\u2212", "-")
    text = re.sub(r"(?m)^\s*(?:[\u2022\u25cf\u25aa\u2023\u2043*+]|-(?=\s)|\d+[.)])\s+", "- ", text)
    if mapping:
        text = apply_placeholders(text, mapping)
    paras = [" ".join(p.split()) for p in re.split(r"\n\s*\n|\n(?=- )", text)]
    return "\n\n".join(p for p in paras if p)


def word_count(text: str) -> int:
    return len(words(text))
