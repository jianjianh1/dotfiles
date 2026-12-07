"""Blind pairwise judging by Codex, and the control calibration."""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import random
import re

from . import common as C
from . import generate as G
from . import runner
from . import tasks as TK
from . import textutil as T
from . import units as U

SCHEMA = {
    "type": "object",
    "properties": {
        "group_text": {"type": "string", "enum": ["A", "B"]},
        "confidence": {"type": "number"},
        "style_match_A": {"type": "integer"},
        "style_match_B": {"type": "integer"},
        "tells": {"type": "array", "items": {"type": "string"}},
        "formatting_only": {"type": "boolean"},
    },
    "required": ["group_text", "confidence", "style_match_A", "style_match_B", "tells",
                 "formatting_only"],
    "additionalProperties": False,
}
PROMPT = """You are an expert reader of computer-science research papers in compilers, high-performance computing, and program analysis.

Below are three short excerpts from papers by one research group; they show this group's writing style. {setup} In all texts, names of the authors' own systems may be replaced by placeholders such as SYS-A, and citations by [n]. Every passage went through the same cleaning, so ignore formatting, PDF-extraction artifacts, placeholders, and citation style, and judge the writing itself.

Answer with JSON:
- group_text: which passage ("A" or "B") comes from the group's paper.
- confidence: your probability, from 0.5 to 1.0, that group_text is right.
- style_match_A and style_match_B: how well each passage matches the reference group's style, from 1 (clearly different) to 5 (indistinguishable).
- tells: the specific features of the writing that drove your decision, as short phrases.
- formatting_only: true if your decision rests mainly on formatting, extraction noise, or placeholders rather than the writing.

Do not run commands or use tools.

Reference excerpts:

{refs}

Passage A:

{a}

Passage B:

{b}
"""
COMMON_ACRONYMS = set("""GPU GPUS CPU CPUS CUDA MPI HPC DSL API APIS SIMD SIMT DRAM SRAM HBM LLVM GCC ICC
NVIDIA AMD ARM BLAS LAPACK FFT DNN CNN CNNS RNN GNN GNNS ML AI JIT IR AST CFG SSA PDG DAG DAGS IO I/O
FLOPS FLOP GFLOPS TFLOPS RAM SSD OS JVM JDK SDK UI GUI GUIS IDE SQL HTML XML JSON URL HTTP TCP IP DFT
SPMV SPMM SDDMM MTTKRP CSR COO CSC ELL HPCG NAS NPB SPEC PARSEC SPLASH OPENMP OPENCL OPENACC FPGA ASIC
TPU TPUS SM SMS L1 L2 L3 TLB NUMA RDMA PCIE AVX SSE NEON AND OR NOT""".split())


def heuristic_placeholders(text: str, start: int = 0) -> dict:
    """Map system-like names (CamelCase, ALLCAPS) seen twice or more to SYS-*."""
    cands = re.findall(r"\b(?:[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Z]{3,}[0-9]*|[a-z]+[A-Z][A-Za-z]+)\b", text)
    counts = {}
    for c in cands:
        if c.upper() not in COMMON_ACRONYMS:
            counts[c] = counts.get(c, 0) + 1
    names = [c for c, n in sorted(counts.items(), key=lambda kv: -kv[1]) if n >= 2]
    letters = "PQRSTUVWXYZ"
    return {"SYS-%s" % letters[(start + i) % len(letters)]: name for i, name in enumerate(names[:8])}


def _truncate(text: str, max_words: int) -> str:
    out, n = [], 0
    for s in T.split_sentences(text):
        k = T.word_count(s)
        if out and n + k > max_words:
            break
        out.append(s)
        n += k
    return " ".join(out)


def reference_excerpts(task, n=3, max_words=170) -> list:
    """Fixed train excerpts of the same unit kind for this task."""
    kind = "abstract" if task["kind"] == "revision" else task["kind"]
    manifest = C.load_json(C.MANIFEST)
    pool = []
    for p in sorted(manifest["papers"], key=lambda p: p["id"]):
        if p["split"] != "train":
            continue
        doc = TK.load_doc(p["id"])
        paras = U.unit(doc, kind) if doc else None
        if paras and not U.unit_problems(paras):
            pool.append("\n\n".join(paras))
    seed = int(hashlib.sha1(task["id"].encode()).hexdigest()[:8], 16)
    random.Random(seed).shuffle(pool)
    out = []
    for text in pool[:n]:
        mapping = heuristic_placeholders(text)
        out.append(T.normalize_for_judge(_truncate(" ".join(text.split("\n\n")), max_words), mapping))
    return out


def order_table(split, tasks, samples=3) -> dict:
    """real-first for exactly half of the (task, sample) pairs; fixed across iterations."""
    path = C.WORK / split / "judge-order.json"
    table = C.load_json(path)
    keys = ["%s/%d" % (t["id"], s) for t in tasks for s in range(samples)]
    if table and all(k in table for k in keys):
        return table
    rng = random.Random("order-" + split)
    shuffled = list(keys)
    rng.shuffle(shuffled)
    table = {k: (i < len(keys) // 2) for i, k in enumerate(shuffled)}
    C.save_json(path, table)
    return table


def real_text(task, sheet) -> str:
    paras = TK.human_unit(task)
    return T.normalize_for_judge("\n\n".join(paras), sheet.get("placeholders") or {})


SETUP_MAIN = ("After them come two passages, A and B, written from the same underlying facts. "
              "One passage comes from a published paper by this group. The other was written by "
              "an AI writing assistant.")
SETUP_CALIBRATION = ("After them come two passages, A and B, from two different papers in the same "
                     "area. One passage comes from a published paper by this group. The other comes "
                     "from a paper by a different research group.")


def _judge_pair(task, real, gen, real_first: bool, purpose: str, setup: str = SETUP_MAIN) -> dict:
    refs = reference_excerpts(task)
    a, b = (real, gen) if real_first else (gen, real)
    prompt = PROMPT.format(setup=setup,
                           refs="\n\n".join("[R%d] %s" % (i, r) for i, r in enumerate(refs, 1)),
                           a=a, b=b)
    res = None
    for _attempt in range(2):
        res = runner.codex_json(prompt, SCHEMA, purpose)
        if res["data"] is not None and not res["tool_calls"]:
            break
    data = res["data"] or {}
    real_label = "A" if real_first else "B"
    gen_label = "B" if real_first else "A"
    out = {"real_first": real_first, "error": res["error"], "tool_calls": res["tool_calls"],
           "void": bool(res["tool_calls"]) or res["data"] is None, "raw": data}
    if data:
        out.update({
            "correct": data.get("group_text") == real_label,
            "confidence": data.get("confidence"),
            "rating_real": data.get("style_match_%s" % real_label),
            "rating_generated": data.get("style_match_%s" % gen_label),
            "tells": data.get("tells") or [],
            "formatting_only": bool(data.get("formatting_only")),
        })
    return out


def run(split, iteration, condition, jobs=4, samples=3):
    tasks = G.load_tasks(split)
    table = order_table(split, tasks, samples)
    work = []
    for t in tasks:
        sheet = G.load_sheet(t["id"])
        if not sheet:
            continue
        real = real_text(t, sheet)
        for s in range(samples):
            rdir = G.run_dir(split, iteration, condition, t["id"], s)
            out = rdir / "outputs" / "output.md"
            if not out.exists() or (rdir / "judge.json").exists():
                continue
            if (C.load_json(rdir / "meta.json", {}) or {}).get("is_error"):
                C.log("  skipping %s run-%d: generation ended in an error" % (t["id"], s))
                continue
            body, _flags = T.strip_meta(out.read_text(encoding="utf-8"))
            gen = T.normalize_for_judge(body)
            work.append((t, real, gen, table["%s/%d" % (t["id"], s)], rdir))
    C.log("judging %d pairs (%s, iteration %s, %s)" % (len(work), split, iteration, condition))

    def one(item):
        t, real, gen, real_first, rdir = item
        res = _judge_pair(t, real, gen, real_first, "judge-%s" % condition)
        C.save_json(rdir / "judge.json", res)
        return t["id"], res

    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        for i, (tid, res) in enumerate(ex.map(one, work), 1):
            C.log("  [%d/%d] %s correct=%s void=%s" % (i, len(work), tid, res.get("correct"), res["void"]))
    return 0


def calibrate(jobs=4):
    """Human dev sections against same-kind sections from control papers."""
    manifest = C.load_json(C.MANIFEST)
    controls = [p for p in manifest["papers"] if p["split"] == "control"]
    tasks = G.load_tasks("dev")
    used, pairs = set(), []
    rng = random.Random("calibration")
    for t in tasks:
        kind = "abstract" if t["kind"] == "revision" else t["kind"]
        group = U.GROUP_OF_KIND[kind]
        options = []
        for c in controls:
            if c["id"] in used:
                continue
            doc = TK.load_doc(c["id"])
            if not doc:
                continue
            paras = U.unit(doc, kind)
            if paras and U.unit_problems(paras):
                paras = None
            if not paras:
                continue
            if paras:
                options.append((c["id"], paras))
        if not options:
            continue
        cid, cparas = options[0]
        used.add(cid)
        sheet = G.load_sheet(t["id"]) or {}
        dev_paras = TK.human_unit(t)
        dev_text = "\n\n".join(dev_paras)
        ctrl_text = _truncate(" ".join(cparas), max(80, T.word_count(dev_text)))
        dev_map = dict(sheet.get("placeholders") or {})
        dev_map.update(heuristic_placeholders(dev_text, start=0))
        dev_norm = T.normalize_for_judge(dev_text, dev_map)
        ctrl_norm = T.normalize_for_judge(ctrl_text, heuristic_placeholders(ctrl_text, start=3))
        pairs.append((t, cid, dev_norm, ctrl_norm, rng.random() < 0.5))
    outdir = C.WORK / "calibration"

    def one(item):
        t, cid, dev_norm, ctrl_norm, dev_first = item
        path = outdir / ("%s.json" % t["id"])
        cached = C.load_json(path)
        if cached:
            if cached.get("task") != t["id"]:
                cached["task"] = t["id"]
                C.save_json(path, cached)
            return cached
        res = _judge_pair(t, dev_norm, ctrl_norm, dev_first, "calibration", SETUP_CALIBRATION)
        res["control"] = cid
        res["task"] = t["id"]
        C.save_json(path, res)
        return res

    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(one, pairs))
    return results
