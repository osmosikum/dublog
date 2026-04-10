# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Convention: every session that changes code, structure or working docs updates
`[Unreleased]` and ends with `Sign-off: Claude` or `Sign-off: Codex`.

## [Unreleased]

### Added
- `tools.py` — tool layer with protocol, registry and first implementation:
  - `extract_tool_tag(response)` parses `[TOOL]: tool_name | argument` (first
    match only — extra tags silently ignored).
  - `strip_tool_tag(response)` removes the tag before display and history
    injection, falling back to the original if stripping yields empty string.
  - `tool_file_read(path, allowed_dirs)` — read-only, path-validated against
    `projects/` via `Path.resolve()` + `relative_to()`; content capped at 2000
    chars; raises `PermissionError` on traversal attempts; returns error string
    for missing files (does not raise).
  - `TOOL_REGISTRY = {"file_read": tool_file_read}` — allowlist for tool dispatch.
- `_execute_tool()` in `main.py` — dispatches a tool call, echoes result or
  warning to run output, returns result string or None.
- Tool instructions added to system prompt via `build_system_prompt(tool_names)`
  in `prompts.py` — agents receive a `## Tools available` section describing
  `file_read` syntax and usage guidance.
- Tool call/result wired into `run_conversation` loop: after each agent response,
  `[TOOL]` tag is extracted and stripped; tool is executed; result injected into
  the opposing agent's message history before their next turn as
  `[TOOL RESULT]: tool_name returned: <content>`.

Sign-off: Claude

### Added
- `dream_cycle()` in `memory.py` — compresses L2 (`archive.md`) after a session
  ends when entry count exceeds threshold (default 30). Contract: backup written
  before any write; model called with compression prompt (max `ceil(N/5)` output
  entries); output validated for `[TAG]` format and count bounds; on failure the
  original is restored from backup and the error is appended to
  `session_dir/dream_errors.log`; session state is never affected by a dream
  failure. Never raises — all exceptions caught internally.
- `_run_dream()` in `main.py` — daemon-thread target that calls `dream_cycle`
  and echoes the result to run output:
  `">>> [Dream] Viktor: compressed 32 -> 6 entries"` or
  `">>> [Dream] Viktor: failed — original restored. See dream_errors.log"`.
  Dream threads fire after L1→L2 archiving, joined with `timeout=120` so output
  reaches the client before the session closes.

Sign-off: Claude

### Fixed
- `app.py` now derives Ollama and LM Studio model-discovery endpoints from
  `config.OLLAMA_URL` and `config.LMSTUDIO_URL` instead of hardcoding
  `localhost` ports for `/api/models`.

Sign-off: Codex

### Added
- `memory_lines` and `history_turns` are now runtime-configurable per session.
  `DEFAULT_SETTINGS` in `projects.py` carries the defaults (10 and 4). The UI
  exposes two number inputs under "Context budget" in the Conversation section.
  Values persist to `settings.json` per project and are restored on project
  switch. `run_agent` and convergence check both read the live values —
  `config.MAX_MEMORY_LINES` and `config.MAX_HISTORY_TURNS` are now CLI-only
  fallbacks, not runtime constants.

Sign-off: Claude

### Fixed
- `call_model()` in `model.py` now takes `backend` as an explicit first
  parameter instead of reading `config.BACKEND` at call time. `app.py` no
  longer mutates `cfg.BACKEND` — the backend travels through `session_cfg`
  → `run_conversation` → `run_agent` → `call_model` cleanly. Closes the
  silent race condition that would corrupt concurrent or back-to-back sessions.
- `_call_claude()` in `model.py` now raises a clear `RuntimeError` with
  install instructions when the `anthropic` package is missing, instead of
  surfacing a raw `ModuleNotFoundError`.
- `setup_dirs()` in `main.py` now writes the full `runtime_cfg` to
  `run_config.md` — model, identity, language, length, backend and rounds per
  agent — making session replay possible without reading `settings.json`.
- `/api/memory/a` and `/api/memory/b` in `app.py` now accept a `layer` query
  param (`?layer=session` for L1, `?layer=archive` for L2, default: archive).
  The UI memory panel auto-switches to L1 when a run starts and back to L2
  when it ends. A toggle button lets the user flip manually.

### Added
- `identity_chars` field added to `record_call()` in `telemetry.py` and to
  every `telemetry.jsonl` entry. Measures how many characters the identity
  block alone consumes. Shown as a new column in the debug panel.

Sign-off: Claude

- `.agents/` role entry points for Claude (`Keel`), Codex (`Drax`), Gemini
  (`Vanta`), and bounded sub-agents so routing now points to real repo files.
- `ROADMAP.md` now contains MS6–MS10 (stability pass, context budget, dream
  cycle, tool layer, identity-bound memory).
- Seven new deferred candidates added to `FUTURE_PATCHES.md` from the MS6–MS10
  review (eval, hallucination detection, confidence scores, orchestrator
  extraction, token budgets, runtime behaviour metadata).
- Five new deferred architectural robustness candidates added to `FUTURE_PATCHES.md` from the deep code review (API resilience, SSE logging, I/O caching, NLP validation, SSE UI pushing).

Sign-off: Gemini

### Changed
- `.agents/` role files upgraded from WIP examples to real operative docs with
  concrete responsibilities, working rules, and output definitions. Codenames
  (Keel, Drax, Vanta) are now the primary identifiers.
- `CHANGELOG.md` reformatted to follow Keep a Changelog v1.1.0: version
  headers without `v` prefix, standard categories only (`### Docs` retired
  in favour of `### Changed`), KaC/SemVer header added.
- `CLAUDE.md` and `AGENTS.md` changelog contract updated to use the six
  standard Keep a Changelog categories instead of custom `### Docs`.
- `AGENTS.md` role split now uses codenames inline and marks Vanta's
  responsibilities as concrete rather than WIP.
- `AGENTS.md`, `CLAUDE.md`, and `.guides/project_control.md` now distinguish
  top-level agents from bounded sub-agents and keep shared docs with the
  designated scribe by default.
- `README.md` now describes the current layered memory model, session artifacts,
  and agent-routing docs instead of the old flat `memory.md` layout.
- `.guides/tri_agent_setup.md` rewritten as a repo-specific routing baseline
  for `dublog`.
- `ROADMAP.md` now records the agent-routing baseline as completed work.
- Resolved circuit breaker item removed from `FUTURE_PATCHES.md` (done in MS5).

Sign-off: Claude

---

## [0.1.0] - 2026-04-10

First governed release. Clean session architecture, observability, output contracts,
layered memory, and lifecycle hardening — built across MS0–MS5.

### Architecture
- **Session system** (`sessions.py`): `SessionManager` with per-session `queue`,
  `stop_event` and `state`; replaces former global variables in `app.py`; three
  terminal states: `done` / `stopped` / `error`
- **Three-layer memory** (`memory.py`): `session_memory.md` (L1, session-scoped),
  `archive.md` (L2, cross-session), `permanent.md` (L3, manual promotion only);
  `archive_session_memory()` promotes non-trivial, non-duplicate L1 entries to L2
  on session end; `_migrate_legacy_memory()` auto-renames legacy `memory.md` →
  `archive.md` on first load; `load_memory()` serves L1 + L2 combined with section
  headers; `check_loop()` detects repeated responses via MD5 hash over a rolling window

### Observability
- **Telemetry** (`telemetry.py`): `record_call` appends per-call metrics to
  `session_dir/telemetry.jsonl` — round, agent, model, prompt_chars, memory_lines,
  history_turns, output_chars, duration_s, timestamp
- **Debug panel** (`ui/index.html`): collapsible bar below console; polls
  `/api/telemetry` live during runs; shows a compact per-call metrics table
- **Validation log**: `record_validation` appends results to `session_dir/validation.jsonl`;
  failures echo to run output

### Contracts
- **Validators** (`validators.py`): `ValidationResult` dataclass; composable
  `check_*` functions for response emptiness, `[MEMORY]` tag, heuristic length
  (sentence-count bounds per preset), heuristic language (marker-word scoring),
  memory entry length with layer awareness (L1 ≤ 35w, L2 ≤ 30w, both ≥ 4w);
  `validate_response`, `validate_memory_entry(entry, layer)`, `validate_identity`

### Compatibility and English pass
- **Normalization** (`normalization.py`): maps legacy Danish enum values
  (`dansk`→`danish`, `kort`→`short`, identity slugs) transparently so old
  `settings.json` files load without breaking
- All engine code, prompts, docs and example identities translated to English;
  user free-form content treated as content — not normalized

### UI and endpoints
- Stop button with red ⏹ state; `/api/stop` POST endpoint
- Session selector: list, view and delete past sessions; `/api/sessions`,
  `/api/session/log`, `/api/delete/session`, `/api/delete/project`
- `/api/telemetry` GET endpoint
- `/api/status` returns `{ running, state }` — state visible after all exit paths
- `_get_memory` reads `archive.md` (L2) with fallback to legacy `memory.md`

### Governance and docs
- `CLAUDE.md`, `AGENTS.md`: working contracts for Claude and Codex; kept in sync
- `ROADMAP.md`: milestones MS0–MS5 all marked done
- `FUTURE_PATCHES.md`: deliberate parking lot for 20+ deferred ideas
- `.guides/scaling_architecture.md`: memory model, convergence upgrade path,
  infrastructure decision points mapped to dublog's current scale
- `.gitignore`: engine/content boundary; `projects/` and runtime data ignored
- Modular identity system: `identities/examples/` (tracked) + `identities/custom/`
  (gitignored); six example identities in English with canonical frontmatter

Sign-off: Claude

---

## Pre-governance history

The entries below predate the MS0 governance baseline. They are kept for
traceability but the versioning restarts at v0.1.0.

## [1.2.0] - 2026-04-08
### Added
- `identities/` directory — modular persona files with YAML-like frontmatter (`name`, `language`, `length`)
- Pre-installed identities: Skeptikeren, Optimisten, Moderatoren, Djaevlens Advokat
- `identities.py` — parser and lister for identity files (no external deps)
- `projects.py` — project management: create, list, load/save settings, sanitize names
- `projects/default/` — default project created automatically on boot
- UI: project selector with "+" button to create new projects
- UI: identity dropdown per agent — auto-fills name, language and length on selection
- UI: language dropdown per agent (Danish, English, Norwegian, Swedish, German)
- UI: length dropdown per agent (short / medium / long)
- `/api/projects` GET+POST — list and create projects
- `/api/project/settings` GET+POST — get and save project settings
- `/api/identities` GET — list available identities with metadata
- Project settings saved to `settings.json` on every run (full restore on switch)

### Changed
- `main.py` rewritten: `run_conversation(output_fn, project, session_cfg)` — no global config mutation, thread-safe
- `prompts.py` rewritten: `build_system_prompt(identity_content, memory, language, length)` — identity is now a string, not a file path
- `memory.py`: `log_conversation` now takes a `project_dir` argument instead of a hardcoded `shared/`
- `config.py` cleaned up — static constants only, no runtime state
- `/api/memory/a` and `/api/memory/b` are now project-aware via `?project=` query param
- Backend switch in UI correctly reloads models from the selected backend

## [1.1.0] - 2026-04-08
### Added
- `app.py` — web server (stdlib `http.server` + `ThreadingMixIn`) on port 7842
- `ui/index.html` — single-file frontend with dark theme, live SSE output and memory panel
- Model discovery endpoints: fetches available models from Ollama and LM Studio
- `/api/memory/a` and `/api/memory/b` — serves agent memory to the frontend
- Memory panel at the bottom of the UI that polls and shows both agents' memory live

### Changed
- `main.py` refactored: all logic gathered in `run_conversation(output_fn=print)` so UI and CLI share the same code
- `main.py` now uses `import config` directly (rather than `from config import`) so runtime changes from the UI take effect

## [1.0.0] - 2026-04-08
### Added
- Full initial implementation of multi-agent sandbox
- `config.py` — central configuration (topic, agents, backend, budgets, convergence)
- `model.py` — model adapter with support for Ollama, LM Studio and Claude API
- `memory.py` — file-based memory with tags, budget, convergence detection and conversation log
- `prompts.py` — structured prompt builder (identity -> memory -> history -> task)
- `main.py` — orchestrator with main loop, live output and early stop on convergence
- `README.md` with how-to sections
- `CHANGELOG.md` (this file)
