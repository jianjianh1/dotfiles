"""Isolated wrappers around `claude -p` and `codex exec`."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import common as C

SMALL_MODEL = os.environ.get("PSTYLE_SMALL_MODEL", "claude-haiku-5-5")
# --ignore-user-config drops your config.toml (web search, OpenAlex MCP) but not
# Codex's built-in connectors, browser, or shell. Turn those off for judging.
CODEX_DISABLED_FEATURES = ["apps", "plugins", "remote_plugin", "browser_use",
                           "browser_use_external", "computer_use", "in_app_browser",
                           "shell_tool", "unified_exec", "multi_agent", "image_generation",
                           "skill_search", "tool_suggest"]
CODEX_TOOL_ITEMS = {"command_execution", "web_search", "mcp_tool_call", "file_change",
                    "local_shell_call", "function_call"}


def _env() -> dict:
    env = dict(os.environ)
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT"):
        env.pop(k, None)   # allow nesting `claude -p` inside a Claude Code session
    return env


def _deny_settings() -> dict:
    home = str(C.HOME.resolve())
    return {
        "disableAllHooks": True,
        "permissions": {"deny": ["Read(//%s/**)" % home.lstrip("/")]},
    }


def claude_utility(prompt: str, purpose: str, small: bool = False, timeout: int = 900) -> str:
    """Tool-less call with all customizations off (fact sheets, drafts, claim checks)."""
    workdir = tempfile.mkdtemp(prefix="pstyle-util-")
    cmd = ["claude", "-p", "--safe-mode", "--output-format", "json", "--tools", "",
           "--strict-mcp-config", "--no-session-persistence"]
    if small:
        cmd += ["--model", SMALL_MODEL]
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                              cwd=workdir, env=_env(), timeout=timeout)
        data = json.loads(proc.stdout or "{}")
        ok = proc.returncode == 0 and not data.get("is_error")
        C.record_call("claude-small" if small else "claude", purpose, ok,
                      cost=data.get("total_cost_usd"))
        if not ok:
            raise RuntimeError("claude utility call failed: %s %s" % (proc.returncode, proc.stderr[-500:]))
        return data.get("result") or ""
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def parse_claude_stream(lines) -> dict:
    out = {"text": "", "skills": [], "tool_uses": [], "tool_errors": [], "tools_available": None,
           "mcp_servers": None, "cost": None, "duration_ms": None, "usage": None,
           "is_error": False, "num_turns": None}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            out["tools_available"] = ev.get("tools")
            out["mcp_servers"] = ev.get("mcp_servers")
        elif t == "assistant":
            for item in (ev.get("message") or {}).get("content") or []:
                if item.get("type") == "tool_use":
                    name, inp = item.get("name"), item.get("input") or {}
                    out["tool_uses"].append({"name": name, "input": inp})
                    if name == "Skill":
                        skill = str(inp.get("skill") or inp.get("command") or "").lstrip("/")
                        out["skills"].append(skill.split(":")[-1])
                    elif name == "Read":
                        m = re.search(r"skills/([^/]+)/SKILL\.md$", str(inp.get("file_path", "")))
                        if m:
                            out["skills"].append(m.group(1))
        elif t == "user":
            for item in (ev.get("message") or {}).get("content") or []:
                if isinstance(item, dict) and item.get("type") == "tool_result" and item.get("is_error"):
                    content = item.get("content")
                    out["tool_errors"].append(str(content)[:300])
        elif t == "result":
            out["text"] = ev.get("result") or ""
            out["cost"] = ev.get("total_cost_usd")
            out["duration_ms"] = ev.get("duration_ms")
            out["usage"] = ev.get("usage")
            out["is_error"] = bool(ev.get("is_error"))
            out["num_turns"] = ev.get("num_turns")
    # collapse consecutive duplicates (Skill load followed by Read of the same SKILL.md)
    dedup = []
    for s in out["skills"]:
        if not dedup or dedup[-1] != s:
            dedup.append(s)
    out["skills"] = dedup
    return out


def make_project(with_skill: bool, skill_src: Path = None, overlay: str = None) -> Path:
    """A fresh project directory outside $PAPER_STYLE_HOME (so Read can reach the skill)."""
    proj = Path(tempfile.mkdtemp(prefix="pstyle-proj-"))
    if with_skill:
        dest = proj / ".claude" / "skills" / "paper-style"
        shutil.copytree(skill_src or C.SKILL_DIR, dest)
        if overlay:
            (proj / "CLAUDE.md").write_text(overlay, encoding="utf-8")
    return proj


def claude_generate(prompt: str, project: Path, purpose: str, timeout: int = 1800,
                    stop_on_skill: str = None) -> dict:
    """Real user config, only Skill and Read tools, no MCP, corpus unreadable."""
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--tools", "Skill,Read", "--strict-mcp-config", "--no-session-persistence",
           "--settings", json.dumps(_deny_settings())]
    import queue
    import threading
    import time
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, cwd=str(project), env=_env())
    lines: list = []
    q: "queue.Queue" = queue.Queue()

    def reader():
        for out_line in proc.stdout:
            q.put(out_line)
        q.put(None)

    try:
        proc.stdin.write(prompt)
        proc.stdin.close()
        threading.Thread(target=reader, daemon=True).start()
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                proc.kill()                     # stalled or too slow: stop it
                break
            try:
                line = q.get(timeout=min(remaining, 5.0))
            except queue.Empty:
                continue
            if line is None:
                break
            lines.append(line)
            if stop_on_skill and stop_on_skill in line and '"tool_use"' in line:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    ev = {}
                items = (ev.get("message") or {}).get("content") or [] if ev.get("type") == "assistant" else []
                if any(i.get("type") == "tool_use" and i.get("name") == "Skill"
                       and stop_on_skill in json.dumps(i.get("input") or {}) for i in items):
                    proc.kill()
                    break
        proc.wait(timeout=60)
    except Exception:
        proc.kill()
        raise
    res = parse_claude_stream(lines)
    res["returncode"] = proc.returncode
    res["raw"] = lines
    ok = bool(res["text"]) and not res["is_error"]
    C.record_call("claude", purpose, ok or bool(stop_on_skill), cost=res.get("cost"))
    return res


# ------------------------------------------------------------------- codex

def _codex_defaults():
    cfg = Path.home() / ".codex" / "config.toml"
    model = effort = None
    if cfg.exists():
        text = cfg.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'(?m)^model\s*=\s*"([^"]+)"', text)
        e = re.search(r'(?m)^model_reasoning_effort\s*=\s*"([^"]+)"', text)
        model = m.group(1) if m else None
        effort = e.group(1) if e else None
    return model, effort


def codex_json(prompt: str, schema: dict, purpose: str, timeout: int = 1200,
               effort: str = None) -> dict:
    """Judge call: user config ignored (no web search, no MCP), read-only, empty cwd."""
    model, default_effort = _codex_defaults()
    effort = effort or os.environ.get("PSTYLE_JUDGE_EFFORT") or default_effort
    tmp = Path(tempfile.mkdtemp(prefix="pstyle-judge-"))
    empty = tmp / "cwd"
    empty.mkdir()
    schema_file, out_file = tmp / "schema.json", tmp / "out.json"
    schema_file.write_text(json.dumps(schema), encoding="utf-8")
    cmd = ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check",
           "--ignore-user-config", "--ignore-rules", "-s", "read-only", "-C", str(empty),
           "-c", 'web_search="disabled"', "--output-schema", str(schema_file),
           "-o", str(out_file)]
    for feature in CODEX_DISABLED_FEATURES:
        cmd += ["--disable", feature]
    if model:
        cmd += ["-m", model]
    if effort:
        cmd += ["-c", 'model_reasoning_effort="%s"' % effort]
    cmd.append("-")
    result = {"data": None, "tool_calls": [], "error": None, "usage": None}
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                              timeout=timeout, env=dict(os.environ))
        for line in proc.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = ev.get("item") or {}
            if item.get("type") in CODEX_TOOL_ITEMS:
                result["tool_calls"].append(item.get("type"))
            if ev.get("type") == "turn.completed":
                result["usage"] = ev.get("usage")
            if ev.get("type") in ("error", "turn.failed"):
                result["error"] = str(ev)[:500]
        if out_file.exists():
            try:
                result["data"] = json.loads(out_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as err:
                result["error"] = "bad JSON from judge: %s" % err
        elif not result["error"]:
            result["error"] = "no output (rc=%s): %s" % (proc.returncode, proc.stderr[-400:])
    except subprocess.TimeoutExpired:
        result["error"] = "timeout"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    C.record_call("codex", purpose, result["data"] is not None and not result["tool_calls"])
    return result
