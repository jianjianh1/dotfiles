"""Paths, JSON helpers, polite HTTP, and the model-call ledger."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # ai/evals/paper-style
REPO = HERE.parent.parent.parent                       # repository root
SKILL_DIR = REPO / "ai" / "skills" / "paper-style"
OVERLAY = HERE / "pipeline-overlay.md"
MANIFEST = HERE / "corpus_manifest.json"
TASKS = HERE / "tasks.json"
FIXTURES = HERE / "fixtures"

HOME = Path(os.environ.get("PAPER_STYLE_HOME",
                           str(Path.home() / ".local" / "share" / "paper-style")))
CORPUS = HOME / "corpus"
RAW = CORPUS / "raw"          # one fresh directory per download
MANUAL = CORPUS / "manual"    # authorized copies you place by hand
TEXT = CORPUS / "text"        # extracted, sectioned text (one JSON per paper)
NOTES = HOME / "notes"
WORK = HOME / "workspace"
LEDGER = WORK / "calls.jsonl"

USER_AGENT = "paper-style-eval/0.1"
_LAST_HIT: dict = {}
_MIN_GAP = {"export.arxiv.org": 3.0, "arxiv.org": 3.0}


def log(*parts) -> None:
    print(*parts, file=sys.stderr, flush=True)


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    tmp.replace(path)


def _throttle(url: str) -> None:
    host = urllib.parse.urlparse(url).netloc
    gap = _MIN_GAP.get(host, 1.0)
    last = _LAST_HIT.get(host)
    if last is not None:
        wait = gap - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
    _LAST_HIT[host] = time.time()


def http_get(url: str, timeout: int = 60, attempts: int = 3,
             max_bytes: int = 40 * 1024 * 1024) -> bytes:
    """GET with a generic user agent (no user identity), throttling, retries."""
    last_err = None
    for attempt in range(attempts):
        _throttle(url)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("response larger than %d bytes" % max_bytes)
                return data
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (400, 401, 403, 404, 410, 451):
                break
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as err:
            last_err = err
        time.sleep(2 * (attempt + 1))
    raise RuntimeError("GET failed for %s: %s" % (url, last_err))


def http_json(url: str):
    return json.loads(http_get(url).decode("utf-8"))


def record_call(kind: str, purpose: str, ok: bool, **extra) -> None:
    """Append one model call to the ledger so `pstyle.py status` can count."""
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
             "purpose": purpose, "ok": ok}
    entry.update(extra)
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def ledger_counts() -> dict:
    counts: dict = {}
    if not LEDGER.exists():
        return counts
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = (entry.get("kind"), entry.get("purpose"))
        counts[key] = counts.get(key, 0) + 1
    return counts
