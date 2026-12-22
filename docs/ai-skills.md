# Claude Code Skills Reference

Sources: [`ai/skills/`](../ai/skills/) and the [shared skill policy](../ai/writing-guidance.md), wired by [`install.sh`](../install.sh); upstream clones by [`scripts/install_claude_skills.sh`](../scripts/install_claude_skills.sh); mirrored to Codex by [`scripts/sync_agent_skills.sh`](../scripts/sync_agent_skills.sh).

Each subdirectory of [`ai/skills/`](../ai/skills/) is a [Claude Code skill](https://code.claude.com/docs/en/skills) — a folder containing a `SKILL.md` whose YAML frontmatter declares when Claude should load it. `install.sh` symlinks each active skill directory into `~/.claude/skills/<name>` (`reply-style` is inactive) so that:

- The skill is available to every Claude Code session on the host.
- Edits to a `SKILL.md` in this repo are picked up immediately (Claude Code watches the skills directory).
- `deploy.sh` propagates the same skills to every remote host without extra setup — the symlinks point at the cloned repo's `ai/skills/`.

Skills are **symlinks**, not copies (unlike `~/.claude/settings.json` and `~/.codex/config.toml`). Skills are shared knowledge that should track the repo; settings need per-host overrides without dirtying the working tree.

## What's bundled

### HPC core

| Skill | Triggers on |
|---|---|
| [`chpc-connect`](../ai/skills/chpc-connect/SKILL.md) | Reaching CHPC from another machine: one shared Duo login, remote commands, `scp`/`rsync` |
| [`chpc-job`](../ai/skills/chpc-job/SKILL.md) | CHPC end-to-end: inventory all live allocations (`mychpc batch` and `chpc-allocs`), choose modules, write and submit jobs |
| [`slurm-job`](../ai/skills/slurm-job/SKILL.md) | sbatch, srun, squeue, sacct, job arrays, partitions, QoS, CHPC clusters |
| [`cuda-kernels`](../ai/skills/cuda-kernels/SKILL.md) | `.cu` / `.cuh` files, `__global__` / `__device__`, kernel launches, shared memory, warps, nvcc |
| [`gpu-profile`](../ai/skills/gpu-profile/SKILL.md) | nsys, ncu, nvprof, `.nsys-rep` / `.ncu-rep` reports, occupancy, roofline |
| [`python-profile`](../ai/skills/python-profile/SKILL.md) | cProfile, pyinstrument, py-spy, scalene, line_profiler, memray, tracemalloc, snakeviz, flame graphs |
| [`cpp-profile`](../ai/skills/cpp-profile/SKILL.md) | perf record/report/stat/annotate, callgrind, heaptrack, massif, HPCToolkit, Score-P, Tracy, flame graphs, frame pointers |
| [`mpi-openmp`](../ai/skills/mpi-openmp/SKILL.md) | MPI_*, ranks, communicators, deadlocks, `pragma omp`, `OMP_NUM_THREADS`, hybrid programming |
| [`scientific-io`](../ai/skills/scientific-io/SKILL.md) | HDF5, NetCDF, Zarr, parallel I/O, MPI-IO, chunking, Darshan |

### Distributed ML

| Skill | Triggers on |
|---|---|
| [`distributed-training`](../ai/skills/distributed-training/SKILL.md) | PyTorch DDP/FSDP, torchrun, NCCL, multi-node training, accelerate, deepspeed |

### Explanation style

| Skill | Triggers on |
|---|---|
| [`explain-concepts`](../ai/skills/explain-concepts/SKILL.md) | "explain X", "what is Y", "why does Z work", "intuition behind W" — governs how Claude explains HPC, CS, and math concepts (punchline first, intuition before formalism, defined notation, anchored claims) |

### Research

| Skill | Triggers on |
|---|---|
| [`research-brief`](../ai/skills/research-brief/SKILL.md) | On-demand investigations, literature overviews, and changing topics that need current web sources, paper discovery, evidence comparison, and direct citations |
| [`research-project`](../ai/skills/research-project/SKILL.md) | Original computational research: verify sources, design a comparison, run experiments within a stated budget, analyze results, and write a cited report with reproducibility artifacts |

`research-brief` answers in chat by default. It uses the OpenAlex research
connector for scholarly discovery and native web tools to read source material;
OpenAlex sign-in is described in [ai-tools.md](ai-tools.md#openalex-sign-in-and-research-scope).
Ask `/research-brief How has GPU collective communication changed since 2023?`
in Claude, or invoke `$research-brief` with the same question in Codex. The
result should link each important claim to the source it was checked against
and identify any material access or search limits.

`research-project` runs the full computational workflow in the current project.
For example, ask `/research-project Compare two GPU collective algorithms on
the same hardware; budget: 2 GPU-hours; write a report` in Claude, or use
`$research-project` in Codex. The agent records its sources, plan, experiment
commands and results, logs, and `report.md` in the project's existing research
layout or a dated `research-runs/` directory. It can use CHPC when reachable
and suitably allocated, or local compute when feasible. It runs within the
supplied budget without approval between phases. If the request gives no
compute limit, it finishes the source review and experiment design, then asks
for one before launching jobs. A session must stay active or be resumed to
continue work; the run record supports that handoff.

### Learning videos

| Skill | Triggers on |
|---|---|
| [`video-search`](../ai/skills/video-search/SKILL.md) | Finding and comparing videos, lectures, or courses on YouTube and Bilibili for learning a topic |

Ask `/video-search CUDA 入门, I know C++, about 5 hours` in Claude Code, or use
`$video-search` in Codex. English and Chinese videos get equal consideration.

The agent searches both sites, reads the captions of about eight candidates, and
rates each one on clear explanation, depth and rigor, and worked examples. It
ranks on those ratings and cites timestamps for them. Views, likes, favorites,
and coins only help choose what to read and break ties. Captions leave out slides
and on-screen code, so the ratings do not cover visuals. Reading eight videos can
take 80,000 tokens or more.

The skill's `scripts/video_search.py` prints JSON and needs no API key. YouTube
requests go through `yt-dlp`, which `install.sh` installs with `uv`. Bilibili
requests use the site's unofficial web API, which can change or start refusing
them. Either site may block data-center addresses such as CHPC or CloudLab.

Bilibili usually shows captions only to logged-in users. To let the script use
your login, sign in to bilibili.com in a browser on the same machine and name the
browser in `~/.config/video-search/config.json`:

```json
{"bili_browser": "brave"}
```

Bilibili caption requests from that machine then run as your account. Search,
statistics, and comments stay anonymous, and the script does not save or print
the cookies. macOS may ask for permission to read the browser's keychain entry.
Remove `bili_browser` from the file to turn this off, or pass `--anonymous` for
one request. `install.sh` does not create the file, and without it the script
reports `login required` for those captions.

### Ideas and decisions

| Skill | Triggers on |
|---|---|
| [`grill-me`](../ai/skills/grill-me/SKILL.md) | An unfinished idea, decision, or plan the user wants to work through by answering one question at a time |

Use `/grill-me <idea>` in Claude Code or `$grill-me <idea>` in Codex. It
loads Matt Pocock's upstream `grilling` method, but asks one question per turn
instead of a full batch. It checks available facts before asking, offers a
recommended answer, and recaps decisions and open questions in chat. It does
not create a session file. For a concrete plan that is ready to challenge,
use `premortem-analysis` below.

### Academic writing

| Skill | Triggers on |
|---|---|
| [`latex-paper`](../ai/skills/latex-paper/SKILL.md) | `.tex` files, latexmk, pdflatex, NeurIPS/ICML/IEEE/ACM templates, figures, math, citations |
| [`bibtex-fetch`](../ai/skills/bibtex-fetch/SKILL.md) | DOI, arXiv ID, `.bib`, BibTeX entries, citation auditing |
| [`paper-review`](../ai/skills/paper-review/SKILL.md) | drafting reviewer comments, scoring rubrics, critiquing a draft, reproducibility checks |
| [`technical-writing`](../ai/skills/technical-writing/SKILL.md) | READMEs, docs, paper sections, blog posts, markdown style, active voice, AI-tell removal |
| [`paper-style`](../ai/skills/paper-style/SKILL.md) | drafting or revising any academic text: section moves, paragraph and sentence conventions, and result reporting measured on papers by the Sadayappan and Rountev groups |

When either agent drafts or revises academic text (a paper, abstract, thesis,
rebuttal, grant proposal, or research report), the shared guidance has it use
`paper-style` while drafting, or as the first revision pass, then run the
upstream [`academic-humanizer`](#from-aiscientists-devacademic-humanizer)
skill and then `deslop`. These skills link to the passes at the point of use:
`latex-paper` and `technical-writing` list them as the final passes,
`paper-review` uses the humanizer's claim-evidence checks as review criteria,
and `research-project` runs all three on `report.md`.

`paper-style` draws on corpus measurements and was revised against held-out
papers. The harness in
[`ai/evals/paper-style/`](../ai/evals/paper-style/README.md) downloads
open-access papers by both groups, derives a numeric profile from a train
split, and scores Claude's drafts against the real sections of held-out papers
with a slop lint, stylometric distance, and a blind Codex judge. Its README
explains how to rerun the convergence loop. Paper text stays in
`~/.local/share/paper-style`, outside this public repository; the repo keeps
metadata, fact sheets, the profile, and the harness.

### Agent orchestration

| Skill | Triggers on |
|---|---|
| [`agent-delegate`](../ai/skills/agent-delegate/SKILL.md) | Required cross-review for completed plans and Git changes, including AI writing tells in human-facing text; requested delegation and second opinions through the Codex MCP bridge and headless `claude -p` |

Skills are optional task references. The agent may select them when useful,
and explicit `/skill` (Claude) or `$skill` (Codex) invocation remains available.
The shared policy requires two general workflows: cross-review and an unslop
pass on human-facing text that runs `deslop` on substantial prose, with
`academic-humanizer` before it on academic text. When a skill is missing,
agents say so; without `deslop` they apply the guidance checklist. Specialist
advice does not impose extra approvals or a development process by itself.

## How skills are discovered

When you type `/` in Claude Code, all enabled skills appear in the menu. When you ask a question, Claude reads each skill's `description` (always in context, ~one line per skill) and loads the body only when the description matches your request. Bodies stay in context for the rest of the session after they're loaded.

To list skills explicitly:

```bash
ls -l ~/.claude/skills/         # → one symlink per ai/skills/ subdir, plus upstream and Codex-mirrored links
ls -l ~/.agents/skills/         # → the same set, mirrored for Codex (see "Codex skill sync")
```

To force-invoke a skill:

```
/slurm-job
```

## Authoring a new skill

1. Create `ai/skills/<name>/SKILL.md` with frontmatter (`name`, `description`, optionally `when_to_use`, `allowed-tools`) plus markdown body. Keep the body under 500 lines per Claude Code guidance; move bulky reference material to `ai/skills/<name>/references/*.md` if needed.
2. Re-run `./install.sh` (or just `./install.sh --dry-run` to preview). The new directory gets symlinked automatically; existing skills are idempotent.
3. `scripts/test_regressions.sh` validates that every `SKILL.md` has the required frontmatter fields, that `name:` matches its directory, and that `description:` is non-empty.

Use the existing skills as templates — particularly [`slurm-job`](../ai/skills/slurm-job/SKILL.md) for "knowledge with command examples" or [`paper-review`](../ai/skills/paper-review/SKILL.md) for "prompt-style guidance with no code."

## Upstream skills (cloned at install time)

In addition to the in-tree skills under `ai/skills/`, [`scripts/install_claude_skills.sh`](../scripts/install_claude_skills.sh) clones six upstream skill repos to `~/.local/share/claude-skills/` and symlinks a curated set into `~/.claude/skills/` alongside the custom ones. They appear under their natural names, such as `/deslop` and `/pdf`.

The cache and symlinks are refreshed on every `./install.sh` run; pass `--force` to re-clone from upstream.

### From [anthropics/skills](https://github.com/anthropics/skills) — markdown-only

Official Anthropic skills with no external dependencies.

| Skill | What it covers |
|---|---|
| `skill-creator` | Guided authoring of new skill folders + scripts |
| `mcp-builder` | Building MCP servers (stdio, sse, HTTP) with proper schema |
| `doc-coauthoring` | Multi-pass document drafting with structured revision |
| `brand-guidelines` | Applying a brand style guide to generated content |

`claude-api` (also in the Anthropic repo) is intentionally **not** symlinked — Claude Code already ships it as a bundled skill in every session.

### From [anthropics/skills](https://github.com/anthropics/skills) — document creators

One Office/PDF skill is included; the bundled script uses `uv run --with <package>` to fetch Python deps on first invocation, so no `pip install` step is needed at install time. `uv` is wired in by the main `install.sh`.

| Skill | What it covers | First-use deps |
|---|---|---|
| `pdf` | Read, extract, split, merge PDF files | `pypdf`, `reportlab` |

### From [Master-cai/Research-Paper-Writing-Skills](https://github.com/Master-cai/Research-Paper-Writing-Skills)

One skill, MIT licensed, adapted from Prof. Peng Sida's paper-writing notes. Lives in the clone's `research-paper-writing/` subdir, with `references/` section guides and an `agents/openai.yaml` that Codex reads for display metadata.

| Skill | What it covers |
|---|---|
| `research-paper-writing` | Section-by-section structure for ML/CV/NLP papers (abstract, introduction, related work, method, experiments, conclusion), paragraph flow, claim–evidence alignment, pre-submission self-review. Complements [`technical-writing`](../ai/skills/technical-writing/SKILL.md) (prose rules) and [`latex-paper`](../ai/skills/latex-paper/SKILL.md) (LaTeX mechanics). |

### From [stephenturner/skill-deslop](https://github.com/stephenturner/skill-deslop)

One skill, MIT licensed, synthesizing [hardikpandya/stop-slop](https://github.com/hardikpandya/stop-slop) and tropes.fyi. `SKILL.md` sits at the clone root (with `references/` beside it), so the symlink target is the clone directory itself.

| Skill | What it covers |
|---|---|
| `deslop` | Final editing pass that strips AI-writing tells from a draft: filler openers, formulaic contrasts, vague declaratives, "delve" / "quietly" / invented labels, bold-bullet formatting, plus a 5-dimension score (revise below 35/50). Tuned for scientific prose: passive voice is allowed in methods, domain terms are not slop, "we" for own work. The shared guidance requires it as the final pass on substantial prose, and `technical-writing` follows its em-dash ban. |

### From [AIScientists-Dev/academic-humanizer](https://github.com/AIScientists-Dev/academic-humanizer)

One skill, MIT licensed, building on [blader/humanizer](https://github.com/blader/humanizer). Like `deslop`, its `SKILL.md` sits at the clone root, so the symlink target is the clone directory.

| Skill | What it covers |
|---|---|
| `academic-humanizer` | Audit-then-rewrite editing pass for papers, theses, rebuttals, research reports, and NSF/NIH proposals. It removes general and academic AI tells (over-claiming verbs, significance hype, citation dumping, clause-stacked sentences) and keeps evidence-tied hedging, passive voice, and "we". It matches each claim to its evidence and can match an author's prior papers or a venue's register. A proposal mode keeps vision language where feasibility backs it. It never changes a number, result, equation, or citation, and it returns a change report. The shared guidance runs it before `deslop` on academic text. |

Ask `/academic-humanizer` in Claude Code or `$academic-humanizer` in Codex,
then paste a section or name a file such as `main.tex`. To match your voice,
also name a prior paper and the target venue.

### From [mattpocock/skills](https://github.com/mattpocock/skills)

One MIT-licensed skill supplies the decision-tree interview behind the
bundled `grill-me` entry point. The upstream `grill-me` entry point calls
Claude's `Skill` tool and is not linked; the repo's entry point supports
Claude Code and Codex and applies the one-question pace described above.

| Skill | What it covers |
|---|---|
| `grilling` | Maps decisions and their prerequisites, researches facts the user need not supply, and interviews until the important branches are resolved. Direct use follows upstream's batch-question pace. |

### From [radarist/structured-analytic-skills](https://github.com/radarist/structured-analytic-skills)

The MIT-licensed `premortem-analysis` skill challenges a concrete plan by
assuming it has failed, then works backward to identify likely causes,
mitigations, and a threshold for reconsidering the plan. Ask
`/premortem-analysis <plan>` in Claude Code or `$premortem-analysis <plan>` in
Codex. Its result is in chat by default; it does not change the plan or write
a report. Use `grill-me` first if the intended decision and success measure
are still unclear.

## Codex skill sync

[`scripts/sync_agent_skills.sh`](../scripts/sync_agent_skills.sh) (run by `install.sh` right after the two skill steps) keeps Claude Code and Codex CLI on one skill set with per-skill symlinks. Both CLIs follow symlinked skill directories and load a skill once even when it is reachable from two places.

- **Claude → Codex**: every `~/.claude/skills/<name>/SKILL.md` gets `~/.agents/skills/<name>` → its resolved directory. Codex reads `~/.agents/skills/` as its user-scope skill dir.
- **Codex → Claude**: every real `~/.codex/skills/<name>/SKILL.md` (where Codex's `$skill-installer` writes) gets `~/.claude/skills/<name>` → that directory. `~/.codex/skills/.system/` (Codex's built-ins) is skipped.
- **Never clobbers**: an existing real directory, or a symlink pointing elsewhere, is reported and left alone. Skills already under `~/.codex/skills` are not mirrored back into `~/.agents/skills` (Codex would load them twice), and `~/.claude/skills/synced/` (claude.ai synced skills) is ignored.
- **Prune**: owned Superpowers and `reply-style` links are removed even when healthy. Other broken links are removed only under managed roots. Real user skill directories and foreign links survive. All retired links are classified before removal so chains work in either root order; cycles and chains exceeding 40 hops are preserved and reported.
- `--dry-run` prints the planned links without creating anything. `uninstall.sh` removes the `~/.agents/skills/*` links and the Codex-sourced links in `~/.claude/skills/` (root sweep via `unlink_config`), leaving real directories untouched.

Check the result with `ls -l ~/.agents/skills/`; in Codex, type `$` to see the merged list, or `$deslop` or `$academic-humanizer` to invoke one explicitly.

## Related plugin and MCP (installed by `scripts/install_claude_plugins.sh`)

- **[context7](https://github.com/upstash/context7)** (marketplace plugin) — live API documentation lookup (PyTorch, NumPy, MPI, CUDA, …). Ships its own skill + `/context7:docs` command + a `docs-researcher` subagent.
- **`codex`** (MCP server) — the repo's `codex-mcp-bridge`, registered at user scope so Claude can delegate to current Codex releases. The [`agent-delegate`](../ai/skills/agent-delegate/SKILL.md) skill says when and how; [`docs/ai-tools.md`](ai-tools.md) documents the registration.
- **`openalex`** (MCP server) — official paper search, citation, and reference tools used by both research skills. Requires a free OpenAlex sign-in on each host.

## Retired default workflows

Superpowers and the always-on `reply-style` skill are excluded from default
installation and synchronization. Installation, standalone sync, and uninstall
remove only their owned symlinks in Claude, shared-agent, and Codex-native skill
roots. Old Superpowers entries are recognized by their cache targets, regardless
of their names. Installation leaves unused cache files outside discovery roots;
uninstall retains its existing cache removal. Built-in and app-managed skills
are outside this cleanup.

Removing a retired managed link restores its original `.bak` entry when present.
Restored real user skill directories remain available and are not replaced by
the default installer.

The dormant `ai/skills/reply-style/` source is outside skill discovery roots.
To opt in manually, copy it into a real user skill directory from the repo root:

```bash
bash scripts/sync_agent_skills.sh
if [ ! -e ~/.claude/skills/reply-style ] && [ ! -L ~/.claude/skills/reply-style ]; then
    mkdir -p ~/.claude/skills
    cp -R ai/skills/reply-style ~/.claude/skills/reply-style
    bash scripts/sync_agent_skills.sh
else
    printf '%s\n' 'Skill already exists; inspect it before copying.' >&2
fi
```

The first sync removes old owned links; the guard protects any restored or
user-owned entry. To use a cached
Superpowers skill manually, similarly copy its directory from
`~/.local/share/claude-skills/superpowers/skills/` into a real user skill
directory. Real directories survive retirement cleanup; direct links into the
retired sources are removed. Restart each agent to refresh its skill catalogue.

## Not included

- **Other `anthropics/skills` document creators** — `xlsx`, `docx`, `pptx`. Add to `ANTHROPIC_SKILLS_PYDEPS` if needed.
- **`anthropics/skills` heavy-deps skills** — `webapp-testing` (Playwright), `slack-gif-creator` (`requirements.txt`), `algorithmic-art` / `canvas-design` / `theme-factory` / `frontend-design` / `internal-comms` / `claude-api` (already bundled).
- **Project-level skills** (`.claude/skills/` in this repo) — bundled skills are user-level so they apply to every project.
- **Other paper-writing / deslop skills** evaluated but not installed — [SNL-UCSB/paper-writing-skill](https://github.com/SNL-UCSB/paper-writing-skill) (five-stage systems-paper pipeline; heavier, triggers on every `.tex` file), [hardikpandya/stop-slop](https://github.com/hardikpandya/stop-slop) (generic prose; `deslop` already folds in its rules), [adamdunkels/deslop-text](https://github.com/adamdunkels/deslop-text) (32-check review/fix modes). To add one, define `<X>_REPO` / `<X>_DIR` / `<X>_SKILL_SRC` in [`scripts/install_claude_skills.sh`](../scripts/install_claude_skills.sh), add the name to `kept_skill_names()`, and add a `clone_or_update` + `link_skill_path` pair in `main()`.

## Related

- [Anthropic skill spec](https://code.claude.com/docs/en/skills) — full frontmatter reference (invocation control, `allowed-tools`, subagent execution).
- [`docs/ai-tools.md`](ai-tools.md) — Claude Code settings, Codex config, MCP servers.
