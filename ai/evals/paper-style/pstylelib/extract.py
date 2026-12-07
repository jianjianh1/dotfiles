"""PDF to sectioned prose. Requires pypdf (uv run --with pypdf)."""
from __future__ import annotations

import re
from collections import Counter

from . import textutil as T

NUM_HEAD = re.compile(r"^(?P<num>\d{1,2}(?:\.\d{1,2}){0,2})\.?\s+(?P<title>[A-Z][^\n]{1,90})$")
ROMAN_HEAD = re.compile(r"^(?P<num>[IVX]{1,5})\.\s+(?P<title>[A-Z][A-Za-z0-9 ,:&\-/()']{1,90})$")
NAMED_HEAD = re.compile(
    r"^(ABSTRACT|Abstract|INTRODUCTION|Introduction|RELATED WORK|Related Work|Related work|"
    r"CONCLUSIONS?|Conclusions?|REFERENCES|References|ACKNOWLEDG?E?MENTS?|Acknowledg?e?ments?|"
    r"BACKGROUND|Background|EVALUATION|Evaluation|CCS CONCEPTS|CCS Concepts|KEYWORDS|Keywords|"
    r"ACM Reference Format:?|Index Terms)\s*$")
INLINE_ABSTRACT = re.compile(r"^(?:Abstract|ABSTRACT)\s*[—–:.\-]\s*(?P<rest>\S.*)$")
INLINE_SKIP = re.compile(r"^(?:Index Terms|Keywords|KEYWORDS|CCS Concepts|CCS CONCEPTS)\s*[—–:.\-]")
CAPTION = re.compile(r"^(?:Figure|FIGURE|Fig\.|Table|TABLE|Listing|LISTING|Algorithm|ALGORITHM)\s*\d+\s*[:.|]")
BULLET = re.compile(r"^\s*(?:[•●▪◦‣⁃∙]|–(?=\s))\s*")
JUNK = re.compile(
    r"(Permission to make digital|©\s?\d{4}|Copyright ©|Copyright \d{4}|ACM ISBN|"
    r"doi\.org/10\.|DOI: ?10\.|Publication rights licensed|This work is licensed under|"
    r"arXiv:\d{4}\.\d{4,5}|Authors' addresses|Author's address)", re.I)


def group_for_heading(title: str, seen_eval: bool) -> str:
    low = title.lower().strip().rstrip(":.")
    if re.fullmatch(r"abstract", low):
        return "abstract"
    if re.match(r"(references|bibliography)$", low) or low.startswith("appendix"):
        return "stop"
    if re.search(r"acknowledg|ccs concepts|keywords|index terms|reference format|"
                 r"artifact (appendix|description)|data availability", low):
        return "skip"
    if "introduction" in low:
        return "introduction"
    if re.search(r"related work|related approaches|prior work|previous work|"
                 r"comparison (with|to) (related|prior|existing)", low) or low == "related":
        return "related"
    if re.search(r"conclusion|concluding remarks", low):
        return "conclusion"
    if re.search(r"\bevaluation\b|experiment|\bresults\b|case stud|empirical stud|"
                 r"performance (evaluation|results|analysis|comparison|study)", low):
        return "evaluation"
    if re.search(r"background|preliminar|motivat|problem (statement|definition|formulation)|"
                 r"definitions|notation|terminology", low):
        return "background"
    if re.search(r"discussion|limitation|threats to validity|future work", low):
        return "other"
    return "other" if seen_eval else "approach"


def _alpha_ratio(s: str) -> float:
    chars = [c for c in s if not c.isspace()]
    if not chars:
        return 0.0
    return sum(c.isalpha() for c in chars) / len(chars)


def _codey(line: str) -> bool:
    return (line.count("=") + line.count(";") + line.count("{") + line.count("}") >= 3
            or bool(re.match(r"^\s*(for|if|while|int|float|double|void|return)\b.*[({;]", line)))


def _header_keys(pages) -> set:
    counts = Counter()
    for lines in pages:
        edge = lines[:3] + lines[-3:]
        for k in {re.sub(r"\d+", "#", l.strip().lower()) for l in edge if l.strip()}:
            counts[k] += 1
    need = max(3, int(0.3 * len(pages)))
    return {k for k, n in counts.items() if n >= need}


def _roman(s: str) -> int:
    vals = {"I": 1, "V": 5, "X": 10}
    total, prev = 0, 0
    for ch in reversed(s):
        v = vals.get(ch, 0)
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


class _HeadingTracker:
    """Accept numbered headings only when the numbering is consistent."""

    def __init__(self):
        self.top = 0

    def check(self, line: str):
        line = line.strip()
        if INLINE_ABSTRACT.match(line):
            return ("Abstract", INLINE_ABSTRACT.match(line).group("rest"))
        m = NAMED_HEAD.match(line)
        if m:
            return (m.group(1), None)
        m = NUM_HEAD.match(line)
        if m:
            title, num = m.group("title").strip(), m.group("num")
            if (len(title.split()) > 12 or title.endswith((".", ",", ";")) or "=" in title
                    or len(re.findall(r"\d+", title)) >= 2 or _alpha_ratio(title) < 0.75
                    or re.search(r"[←-⋿⟰-⟿<>{}\[\]]|\b(true|false|null|return)\b", title)):
                return None
            parts = [int(x) for x in num.split(".")]
            if len(parts) == 1:
                if parts[0] == self.top + 1:
                    self.top = parts[0]
                    return (title, None)
                return None
            if parts[0] == self.top:
                return ("%s %s" % (num, title), None)
            return None
        m = ROMAN_HEAD.match(line)
        if m and m.group("title").upper() == m.group("title"):
            n = _roman(m.group("num"))
            if n == self.top + 1 and len(m.group("title").split()) <= 10:
                self.top = n
                return (m.group("title").title(), None)
        return None


MATH_FONT = re.compile(r"CMMI|CMSY|CMEX|MSAM|MSBM|Math|Symbol|rsfs|esint|StandardSymbols|"
                       r"LMMathItalic|LMMathSymbols|wasy|stmary", re.I)
MONO_FONT = re.compile(r"Mono|Courier|Consolas|CMTT|Inconsolata|Typewriter|Menlo|Code", re.I)
BOLD_FONT = re.compile(r"Bold|Medi|Semibold|Black|Heavy|CMBX|BX\d|Demi", re.I)


def _poppler_xml(pdf_path) -> str:
    import shutil
    import subprocess
    exe = shutil.which("pdftohtml")
    if not exe:
        return ""
    try:
        proc = subprocess.run([exe, "-xml", "-i", "-q", "-stdout", "-enc", "UTF-8", str(pdf_path)],
                              capture_output=True, timeout=300)
    except (subprocess.TimeoutExpired, OSError):
        return ""                               # fall back to pypdf
    return proc.stdout.decode("utf-8", "replace") if proc.returncode == 0 else ""


def _poppler_lines(xml: str) -> list:
    """Body-font lines in reading order, each marked with paragraph starts.

    Returns dicts: {"text", "bold", "large", "new_para"}. Text in smaller or
    monospace fonts (captions, footnotes, figure labels, code, running
    headers) is dropped; display math is dropped; inline math is kept.
    """
    import html as _html
    fonts = {}
    for m in re.finditer(r'<fontspec id="(\d+)" size="(-?[\d.]+)" family="([^"]*)"', xml):
        fonts[m.group(1)] = (float(m.group(2)), m.group(3))
    pages = re.findall(r'<page number="\d+"[^>]*width="(\d+)"[^>]*>([\s\S]*?)</page>', xml)
    elems_by_page = []
    weight = {}
    for width, body in pages:
        elems = []
        for m in re.finditer(r'<text top="(-?\d+)" left="(-?\d+)" width="(\d+)" height="(\d+)" '
                             r'font="(\d+)">([\s\S]*?)</text>', body):
            raw = m.group(6)
            text = _html.unescape(re.sub(r"<[^>]+>", "", raw))
            if not text.strip():
                continue
            size, fam = fonts.get(m.group(5), (0.0, ""))
            bold = bool(BOLD_FONT.search(fam)) or "<b>" in raw
            elems.append({"top": int(m.group(1)), "left": int(m.group(2)), "width": int(m.group(3)),
                          "height": int(m.group(4)), "size": size, "fam": fam, "bold": bold,
                          "text": T.fix_ligatures(text)})
            if not MONO_FONT.search(fam) and not MATH_FONT.search(fam):
                weight[size] = weight.get(size, 0) + len(text)
        elems_by_page.append((int(width), elems))
    if not weight:
        return []
    body_size = max(weight.items(), key=lambda kv: kv[1])[0]
    out = []
    marker = re.compile(r"^\s*(Abstract|ABSTRACT|(?:1|I)\.?\s+(?:Introduction|INTRODUCTION|I\b))")
    in_abstract = False
    for page_no, (width, elems) in enumerate(elems_by_page):
        elems = [e for e in elems if not MONO_FONT.search(e["fam"])]
        if page_no == 0:
            tops = [e["top"] for e in elems if marker.match(e["text"])]
            if tops:
                first = min(tops)
                elems = [e for e in elems if e["top"] >= first - 2]   # drop title and author block
        if not elems:
            continue
        cols = [e for e in elems if e["width"] < 0.55 * width]
        two_col = len(cols) > 0.6 * len(elems)

        def col_of(e):
            if not two_col or e["width"] >= 0.55 * width:
                return -1
            return 0 if e["left"] + e["width"] / 2 < width / 2 else 1
        col_top = min((e["top"] for e in elems if col_of(e) >= 0), default=0)

        def rank(e):
            c = col_of(e)
            if c == -1:
                return (0 if e["top"] <= col_top else 3, e["top"], e["left"])
            return (1 + c, e["top"], e["left"])
        elems.sort(key=rank)
        lines = []
        for e in elems:
            key = (col_of(e), e["top"])
            if lines and lines[-1]["key"][0] == key[0] and abs(lines[-1]["key"][1] - key[1]) <= 3:
                lines[-1]["parts"].append(e)
            else:
                lines.append({"key": key, "parts": [e]})
        kept_lines = []
        for ln in lines:
            parts = sorted(ln["parts"], key=lambda p: p["left"])
            text = " ".join(" ".join(p["text"].split()) for p in parts).strip()
            if not text:
                continue
            chars = {}
            for p in parts:
                if not MATH_FONT.search(p["fam"]):
                    chars[p["size"]] = chars.get(p["size"], 0) + len(p["text"])
            math_chars = sum(len(p["text"]) for p in parts if MATH_FONT.search(p["fam"]))
            major = max(chars.items(), key=lambda kv: kv[1])[0] if chars else body_size
            if re.match(r"^\s*(Abstract|ABSTRACT)\b", text):
                in_abstract = True
            if in_abstract and (re.match(r"^\s*(Index Terms|Keywords|KEYWORDS|CCS|ACM Reference)", text)
                                or marker.match(text) and not text.lower().startswith("abstract")):
                in_abstract = False
            headingish = bool(NUM_HEAD.match(text) or ROMAN_HEAD.match(text) or NAMED_HEAD.match(text)
                              or re.match(r"^(?:\d{1,2}|[IVX]{1,5})\.?\s+[A-Z]", text))
            small = major < body_size - 0.6
            large = major > body_size + 0.6
            if math_chars > 0.4 * max(1, len(text)):
                continue                                   # display math
            if small and not in_abstract and not headingish:
                continue                                   # captions, footnotes, figure text
            if large and not headingish:
                continue                                   # title, author names
            kept_lines.append({"parts": parts, "text": text, "col": ln["key"][0], "top": ln["key"][1],
                               "large": large, "bold": all(p["bold"] for p in parts)})
        margins = {}
        for ln in kept_lines:
            margins.setdefault(ln["col"], []).append(ln["parts"][0]["left"])
        base_left = {c: sorted(v)[len(v) // 5] for c, v in margins.items()}
        prev_bottom = {}
        for ln in kept_lines:
            c, top = ln["col"], ln["top"]
            height = max(p["height"] for p in ln["parts"])
            gap = top - prev_bottom.get(c, top)
            indent = ln["parts"][0]["left"] - base_left.get(c, ln["parts"][0]["left"])
            new_para = indent > 0.7 * body_size or gap > 1.0 * height
            prev_bottom[c] = top + height
            out.append({"text": ln["text"], "bold": ln["bold"], "large": ln["large"], "new_para": new_para})
    return out


def _lines(pdf_path) -> list:
    from pypdf import PdfReader  # lazy: only extraction needs pypdf
    reader = PdfReader(pdf_path)
    pages = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        text = T.fix_ligatures(text)
        pages.append([" ".join(l.split()) for l in text.splitlines()])
    keys = _header_keys(pages)
    out = []
    for lines in pages:
        for l in lines:
            if not l:
                continue
            if re.sub(r"\d+", "#", l.lower()) in keys or re.fullmatch(r"[\d\s]+", l):
                continue
            out.append(l)
    return out


REPORT_MARKERS = re.compile(r"\b(SANDIA REPORT|TECHNICAL REPORT|Technical Report|DISSERTATION|"
                            r"Dissertation|THESIS|Thesis Proposal|Prepared by|Master's Thesis)\b")
PRE_ABSTRACT_STOP = re.compile(r"^(CCS Concepts|CCS CONCEPTS|Keywords|KEYWORDS|Additional Key Words|"
                               r"ACM Reference Format|Index Terms)")


def _headingless_abstract(pre_lines, full) -> list:
    """ACM journal style: the abstract is the prose block just before CCS Concepts."""
    end = len(pre_lines)
    for i, l in enumerate(pre_lines):
        if PRE_ABSTRACT_STOP.match(l):
            end = i
            break
    block = []
    for l in reversed(pre_lines[:end]):
        letters = [c for c in l if c.isalpha()]
        upper = sum(c.isupper() for c in letters) / max(1, len(letters))
        if len(l) < 0.5 * full or upper > 0.5 or _alpha_ratio(l) < 0.75 or "@" in l:
            if block:
                break
            continue
        block.append(l)
    block.reverse()
    if len(" ".join(block).split()) < 60:
        return []
    text = ""
    for l in block:
        if text.endswith("-") and text[-2:-1].isalpha() and l[:1].islower():
            text = text[:-1] + l
        else:
            text = (text + " " + l).strip()
    return [text]


def quality_problems(doc) -> list:
    q = doc["quality"]
    problems = []
    if not q["abstract"]:
        problems.append("no abstract")
    if not q["introduction"]:
        problems.append("no introduction")
    if not (2500 <= q["words"] <= 40000):
        problems.append("words=%d" % q["words"])
    if doc.get("report_like"):
        problems.append("report or thesis")
    big = max((len(s["paragraphs"]) for s in doc["sections"]), default=0)
    if big > 45:
        problems.append("one section holds %d paragraphs" % big)
    return problems


def _records(pdf_path, backend: str = "auto") -> tuple:
    """Line records from poppler when available, else from pypdf."""
    xml = _poppler_xml(pdf_path) if backend in ("auto", "poppler") else ""
    if xml:
        recs = _poppler_lines(xml)
        if recs:
            return recs, "poppler"
    lines = _lines(pdf_path)
    body_lens = sorted(len(l) for l in lines if len(l) > 20)
    full = body_lens[int(0.8 * len(body_lens))] if body_lens else 80
    recs, ended = [], True
    for l in lines:
        recs.append({"text": l, "bold": False, "large": False, "new_para": ended})
        ended = bool(re.search(r"[.!?:][\"')\]]?$", l)) and len(l) < 0.85 * full
    return recs, "pypdf"


RUN_IN = re.compile(r"^([A-Z][\w\s/&\-]{1,50}?[.:])\s+(?=[A-Z(])")


def extract_paper(pdf_path, meta, backend: str = "auto") -> dict:
    if backend == "auto":
        doc = extract_paper(pdf_path, meta, "poppler")
        if doc["backend"] == "poppler" and not quality_problems(doc):
            return doc
        alt = extract_paper(pdf_path, meta, "pypdf")
        if not quality_problems(alt) or alt["quality"]["words"] > doc["quality"]["words"]:
            return alt
        return doc
    recs, backend = _records(pdf_path, backend)
    tracker = _HeadingTracker()
    sections, cur, buf = [], None, []
    started, seen_eval, skipping, in_caption = False, False, False, False
    pre_lines, top_groups = [], {}
    report_like = bool(REPORT_MARKERS.search(" ".join(r["text"] for r in recs[:25])))
    body_lens = sorted(len(r["text"]) for r in recs if len(r["text"]) > 20)
    full = body_lens[int(0.8 * len(body_lens))] if body_lens else 80

    def flush():
        nonlocal buf
        if buf and cur is not None and not skipping:
            para = " ".join(buf).strip()
            if para:
                cur["paragraphs"].append(para)
        buf = []

    def append(line: str):
        if buf and buf[-1].endswith("-") and len(buf[-1]) > 1 and buf[-1][-2].isalpha() and line[:1].islower():
            buf[-1] = buf[-1][:-1] + line
        else:
            buf.append(line)

    for rec in recs:
        line = rec["text"].strip()
        if not line or JUNK.search(line) or re.search(r"This (?:work|research|material) (?:was|is) "
                                                       r"(?:supported|funded|based upon)", line):
            continue
        head = tracker.check(line)
        if head is not None and backend == "poppler" and not (rec["bold"] or rec["large"]) \
                and not NAMED_HEAD.match(line) and not INLINE_ABSTRACT.match(line) \
                and line.upper() != line:
            head = None                                  # numbered line in body font: not a heading
        if head is not None:
            title, rest = head
            group = group_for_heading(title, seen_eval)
            if group == "abstract":
                started = True
            if not started and group == "introduction":
                started = True
                abstract = _headingless_abstract(pre_lines, full)
                if abstract:
                    sections.append({"heading": "Abstract", "group": "abstract", "paragraphs": abstract})
            if not started:
                continue
            flush()
            if group == "stop":
                break
            skipping = group == "skip"
            in_caption = False
            sub = re.match(r"^(\d+)\.\d", title)
            if sub and sub.group(1) in top_groups:
                group = top_groups[sub.group(1)]        # subsections inherit their section's group
            elif re.match(r"^\s*(?:\d{1,2}|[IVX]{1,5})\.?\s", line):
                top_groups[str(tracker.top)] = group     # numbered top-level section
            if group == "evaluation":
                seen_eval = True
            cur = {"heading": title, "group": group, "paragraphs": []}
            sections.append(cur)
            if rest:
                append(rest)
            continue
        if not started:
            pre_lines.append(line)
            continue
        if INLINE_SKIP.match(line):
            flush()
            skipping = True
            continue
        if rec["new_para"]:
            flush()
            in_caption = False
            if skipping and cur is not None and cur["group"] != "skip":
                skipping = False
        if CAPTION.match(line):
            flush()
            in_caption = True
            continue
        if in_caption:
            continue
        if "http" in line and (line[:1].isdigit() or len(line.split()) <= 3):
            continue
        if _alpha_ratio(line) < 0.65 or _codey(line):
            continue
        if BULLET.match(line):
            flush()
            line = "- " + BULLET.sub("", line)
        elif rec["new_para"] or not buf:
            m = RUN_IN.match(line)
            if m and len(m.group(1).split()) <= 6 and (rec["bold"] or backend == "pypdf"):
                line = line[m.end():]                    # drop a run-in paragraph label
        append(line)
    flush()

    for s in sections:
        kept = []
        for p in s["paragraphs"]:
            p = re.sub(r"^[A-H]\.\s+(?:[A-Z][\w&\-]*\s?){1,8}(?=[A-Z][a-z])", "", p)  # IEEE run-in subsection head
            toks = p.split()
            single = sum(1 for t in toks if len(t) == 1 and t.isalpha() and t not in ("a", "A", "I"))
            min_words = 6 if (s["group"] == "abstract" or p.startswith("- ")) else 12
            if len(toks) < min_words or _alpha_ratio(p) < 0.72 or single > 0.15 * len(toks):
                continue
            if max((len(t) for t in toks), default=0) > 40:
                continue                                  # words fused by a font without spaces
            kept.append(p)
        s["paragraphs"] = kept
    sections = [s for s in sections if s["paragraphs"] and s["group"] != "skip"]
    n_tok = sum(len(p.split()) for s in sections for p in s["paragraphs"])
    return {
        "id": meta["id"], "title": meta["title"], "split": meta["split"],
        "sections": sections, "report_like": report_like, "backend": backend,
        "quality": {
            "words": n_tok,
            "abstract": any(s["group"] == "abstract" for s in sections),
            "introduction": any(s["group"] == "introduction" for s in sections),
            "groups": sorted({s["group"] for s in sections}),
        },
    }


def section_text(doc, group: str) -> list:
    """All paragraphs of a section group, in order."""
    return [p for s in doc["sections"] if s["group"] == group for p in s["paragraphs"]]
