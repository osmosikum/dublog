import config
import threading
import time
from datetime import datetime
from pathlib import Path

from identities import load_identity
from memory import (
    append_memory,
    archive_session_memory,
    check_convergence,
    check_loop,
    dream_cycle,
    extract_memory_tag,
    load_memory,
    log_conversation,
)
from model import call_model
from normalization import normalize_session_cfg
from projects import create_session, ensure_default
from prompts import build_system_prompt, build_user_message
from tools import TOOL_REGISTRY, extract_tool_tag, strip_tool_tag
from telemetry import record_call
from validators import record_validation, validate_memory_entry, validate_response


def _run_dream(
    agent_dir: Path,
    backend: str,
    model: str,
    agent_name: str,
    session_dir: Path,
    output_fn,
) -> None:
    """Target for dream-cycle daemon threads. Calls dream_cycle and echoes result."""
    result = dream_cycle(agent_dir, backend, model, session_dir)
    if result["skipped"]:
        return
    if result["error"]:
        output_fn(
            f">>> [Dream] {agent_name}: failed — original restored. See dream_errors.log"
        )
    else:
        output_fn(
            f">>> [Dream] {agent_name}: "
            f"compressed {result['before']} -> {result['after']} entries"
        )


def _execute_tool(
    tool_call: tuple[str, str],
    output_fn,
    agent_name: str,
) -> str | None:
    """
    Look up, validate and execute a tool call from an agent response.
    Echoes result or warning to output_fn.
    Returns the result string on success, None on skip or failure.
    """
    tool_name, argument = tool_call
    allowed_dirs = [Path("projects").resolve()]

    if tool_name not in TOOL_REGISTRY:
        output_fn(
            f">>> [TOOL WARN] {agent_name} attempted unknown tool: "
            f"{tool_name} — skipped"
        )
        return None

    try:
        result = TOOL_REGISTRY[tool_name](argument, allowed_dirs)
        output_fn(
            f">>> [TOOL] {agent_name} called {tool_name} "
            f"-> {len(result)} chars returned"
        )
        return result
    except PermissionError as exc:
        output_fn(f">>> [TOOL WARN] {agent_name} {tool_name}: {exc} — skipped")
        return None
    except Exception as exc:
        output_fn(f">>> [TOOL WARN] {agent_name} {tool_name} failed: {exc}")
        return None


def setup_dirs(
    project_dir: Path,
    session_dir: Path,
    topic: str,
    project: str,
    session_id: str,
    runtime_cfg: dict,
) -> None:
    # Project-level memory persists across sessions.
    (project_dir / "agent_a").mkdir(parents=True, exist_ok=True)
    (project_dir / "agent_b").mkdir(parents=True, exist_ok=True)
    for subdir in ("agent_a", "agent_b"):
        subdir_path = project_dir / subdir
        archive = subdir_path / "archive.md"
        legacy  = subdir_path / "memory.md"
        # New projects get archive.md directly.
        # Existing projects with memory.md are migrated by _migrate_legacy_memory()
        # in memory.py on first load — no manual step needed.
        if not archive.exists() and not legacy.exists():
            archive.write_text("", encoding="utf-8")

    # Session-level files are fresh per run.
    session_dir.mkdir(parents=True, exist_ok=True)

    conv = session_dir / "conversation.md"
    if not conv.exists():
        conv.write_text(
            f"# Conversation\n\n"
            f"**Topic:** {topic}\n"
            f"**Project:** {project}\n"
            f"**Session:** {session_id}\n"
            f"**Started:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n",
            encoding="utf-8",
        )

    run_cfg = session_dir / "run_config.md"
    with open(run_cfg, "w", encoding="utf-8") as f:
        f.write("# Run Config\n\n")
        f.write(f"**Date:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"**Project:** {project}\n")
        f.write(f"**Session:** {session_id}\n")
        f.write(f"**Topic:** {runtime_cfg.get('topic', topic)}\n")
        f.write(f"**Rounds:** {runtime_cfg.get('rounds', '')}\n")
        f.write(f"**Backend:** {runtime_cfg.get('backend', '')}\n\n")
        f.write("## Agent A\n")
        f.write(f"**Name:** {runtime_cfg.get('name_a', '')}\n")
        f.write(f"**Model:** {runtime_cfg.get('model_a', '')}\n")
        f.write(f"**Identity:** {runtime_cfg.get('identity_a', '')}\n")
        f.write(f"**Language:** {runtime_cfg.get('language_a', '')}\n")
        f.write(f"**Length:** {runtime_cfg.get('length_a', '')}\n\n")
        f.write("## Agent B\n")
        f.write(f"**Name:** {runtime_cfg.get('name_b', '')}\n")
        f.write(f"**Model:** {runtime_cfg.get('model_b', '')}\n")
        f.write(f"**Identity:** {runtime_cfg.get('identity_b', '')}\n")
        f.write(f"**Language:** {runtime_cfg.get('language_b', '')}\n")
        f.write(f"**Length:** {runtime_cfg.get('length_b', '')}\n")


def run_agent(
    agent_dir: Path,
    backend: str,
    model: str,
    other_name: str,
    other_response: str,
    history: list[dict],
    round_num: int,
    topic: str,
    total_rounds: int,
    identity_slug: str,
    language: str,
    length: str,
    agent_name: str,
    session_dir: Path,
    memory_lines_budget: int,
    history_turns_budget: int,
) -> str:
    ident = load_identity(identity_slug)
    memory = load_memory(agent_dir, memory_lines_budget)
    identity_chars = len(ident["content"])
    system_prompt = build_system_prompt(
        ident["content"], memory, language, length,
        tool_names=list(TOOL_REGISTRY),
    )
    messages = build_user_message(
        topic=topic,
        other_name=other_name,
        other_response=other_response,
        history=history,
        round_num=round_num,
        total_rounds=total_rounds,
        max_turns=history_turns_budget,
    )

    prompt_chars  = len(system_prompt) + sum(len(m.get("content", "")) for m in messages)
    memory_lines  = len([l for l in memory.splitlines() if l.strip()])
    history_turns = len(history[-(history_turns_budget * 2):]) // 2

    t0 = time.monotonic()
    response = call_model(backend, model, system_prompt, messages)
    duration_s = time.monotonic() - t0

    record_call(
        session_dir=session_dir,
        round_num=round_num,
        agent=agent_name,
        model=model,
        prompt_chars=prompt_chars,
        identity_chars=identity_chars,
        memory_lines=memory_lines,
        history_turns=history_turns,
        output_chars=len(response),
        duration_s=duration_s,
    )

    memory_entry = extract_memory_tag(response)
    if memory_entry:
        append_memory(agent_dir, memory_entry)
    clean = response.split("[MEMORY]:")[0].strip()
    return clean if clean else response


def _validate_and_echo(
    response: str,
    agent_name: str,
    language: str,
    length: str,
    round_num: int,
    session_dir: Path,
    output_fn,
) -> None:
    """Run all validation checks, record to validation.jsonl, echo failures."""
    results = validate_response(response, language, length)
    memory_entry = extract_memory_tag(response)
    if memory_entry:
        results += validate_memory_entry(memory_entry)
    record_validation(session_dir, round_num, agent_name, results)
    for r in results:
        if not r.passed and r.level == "error":
            output_fn(f">>> [VALIDATION ERROR] {agent_name} — {r.message}")
        elif not r.passed and r.level == "warning":
            output_fn(f">>> [VALIDATION WARN]  {agent_name} — {r.message}")


def run_conversation(
    output_fn=print,
    project: str = "default",
    session_cfg: dict | None = None,
    stop_event: threading.Event | None = None,
    session_id: str | None = None,
    session_dir: Path | None = None,
):
    """
    Run a full conversation under the given project.

    session_cfg keys (all optional - fall back to config.py defaults):
        topic, rounds,
        name_a, model_a, identity_a, language_a, length_a,
        name_b, model_b, identity_b, language_b, length_b

    session_id / session_dir: if provided (web-run flow), the session
    directory is already created by app.py; otherwise a new one is
    created here (CLI flow).
    """
    if session_cfg is None:
        session_cfg = {}

    backend       = session_cfg.get("backend", config.BACKEND)
    memory_lines  = int(session_cfg.get("memory_lines",  config.MAX_MEMORY_LINES))
    history_turns = int(session_cfg.get("history_turns", config.MAX_HISTORY_TURNS))
    runtime_cfg = normalize_session_cfg({
        "topic": session_cfg.get("topic", config.TOPIC),
        "rounds": session_cfg.get("rounds", config.ROUNDS),
        "name_a": session_cfg.get("name_a", config.AGENT_A["name"]),
        "model_a": session_cfg.get("model_a", config.AGENT_A["model"]),
        "identity_a": session_cfg.get("identity_a", config.IDENTITY_A),
        "language_a": session_cfg.get("language_a", config.LANGUAGE_A),
        "length_a": session_cfg.get("length_a", config.LENGTH_A),
        "name_b": session_cfg.get("name_b", config.AGENT_B["name"]),
        "model_b": session_cfg.get("model_b", config.AGENT_B["model"]),
        "identity_b": session_cfg.get("identity_b", config.IDENTITY_B),
        "language_b": session_cfg.get("language_b", config.LANGUAGE_B),
        "length_b": session_cfg.get("length_b", config.LENGTH_B),
    })
    runtime_cfg["backend"]       = backend
    runtime_cfg["memory_lines"]  = memory_lines
    runtime_cfg["history_turns"] = history_turns

    topic = runtime_cfg["topic"]
    rounds = int(runtime_cfg["rounds"])
    name_a = runtime_cfg["name_a"]
    model_a = runtime_cfg["model_a"]
    identity_a = runtime_cfg["identity_a"]
    language_a = runtime_cfg["language_a"]
    length_a = runtime_cfg["length_a"]
    name_b = runtime_cfg["name_b"]
    model_b = runtime_cfg["model_b"]
    identity_b = runtime_cfg["identity_b"]
    language_b = runtime_cfg["language_b"]
    length_b = runtime_cfg["length_b"]

    project_dir = Path("projects") / project
    if session_id is None or session_dir is None:
        session_id, session_dir = create_session(project)

    agent_a_dir = project_dir / "agent_a"
    agent_b_dir = project_dir / "agent_b"

    output_fn("\n>>> Multi-Agent Sandbox starting")
    output_fn(f">>> Project:  {project}  |  Session: {session_id}")
    output_fn(f">>> Topic:    {topic}")
    output_fn(f">>> Rounds:   {rounds}")
    output_fn(f">>> {name_a} [{model_a}]  vs  {name_b} [{model_b}]\n")

    setup_dirs(project_dir, session_dir, topic, project, session_id, runtime_cfg)

    history_a: list[dict] = []
    history_b: list[dict] = []
    last_a = ""
    last_b = ""
    streak = 0
    hashes_a: list = []
    hashes_b: list = []

    for round_num in range(1, rounds + 1):
        if stop_event and stop_event.is_set():
            output_fn(f"\n>>> Conversation stopped by user after round {round_num - 1}.")
            break

        output_fn(f"\n>>> Round {round_num}/{rounds} starting...")

        response_a = run_agent(
            agent_a_dir,
            backend,
            model_a,
            name_b,
            last_b,
            history_a,
            round_num,
            topic,
            rounds,
            identity_a,
            language_a,
            length_a,
            agent_name=name_a,
            session_dir=session_dir,
            memory_lines_budget=memory_lines,
            history_turns_budget=history_turns,
        )
        tool_call_a = extract_tool_tag(response_a)
        clean_a     = strip_tool_tag(response_a) if tool_call_a else response_a

        output_fn(f"\n{'=' * 60}")
        output_fn(f"  Round {round_num} - {name_a}")
        output_fn(f"{'=' * 60}")
        output_fn(clean_a)
        log_conversation(name_a, clean_a, round_num, session_dir)
        _validate_and_echo(clean_a, name_a, language_a, length_a,
                           round_num, session_dir, output_fn)
        if check_loop(clean_a, hashes_a):
            output_fn(f">>> [LOOP DETECTED] {name_a} repeated a near-identical response.")

        tool_result_a = None
        if tool_call_a:
            tool_result_a = _execute_tool(tool_call_a, output_fn, name_a)

        history_a.append({"role": "assistant", "content": clean_a})
        if tool_result_a is not None:
            history_b.append({
                "role": "user",
                "content": f"[TOOL RESULT]: {tool_call_a[0]} returned: {tool_result_a}",
            })
        history_b.append({"role": "user", "content": f"{name_a} said: {clean_a}"})
        last_a = clean_a

        if stop_event and stop_event.is_set():
            output_fn("\n>>> Conversation stopped by user.")
            break

        response_b = run_agent(
            agent_b_dir,
            backend,
            model_b,
            name_a,
            last_a,
            history_b,
            round_num,
            topic,
            rounds,
            identity_b,
            language_b,
            length_b,
            agent_name=name_b,
            session_dir=session_dir,
            memory_lines_budget=memory_lines,
            history_turns_budget=history_turns,
        )
        tool_call_b = extract_tool_tag(response_b)
        clean_b     = strip_tool_tag(response_b) if tool_call_b else response_b

        output_fn(f"\n{'=' * 60}")
        output_fn(f"  Round {round_num} - {name_b}")
        output_fn(f"{'=' * 60}")
        output_fn(clean_b)
        log_conversation(name_b, clean_b, round_num, session_dir)
        _validate_and_echo(clean_b, name_b, language_b, length_b,
                           round_num, session_dir, output_fn)
        if check_loop(clean_b, hashes_b):
            output_fn(f">>> [LOOP DETECTED] {name_b} repeated a near-identical response.")

        tool_result_b = None
        if tool_call_b:
            tool_result_b = _execute_tool(tool_call_b, output_fn, name_b)

        history_b.append({"role": "assistant", "content": clean_b})
        if tool_result_b is not None:
            history_a.append({
                "role": "user",
                "content": f"[TOOL RESULT]: {tool_call_b[0]} returned: {tool_result_b}",
            })
        history_a.append({"role": "user", "content": f"{name_b} said: {clean_b}"})
        last_b = clean_b

        if config.CONVERGENCE_CHECK:
            mem_a = load_memory(agent_a_dir, memory_lines)
            mem_b = load_memory(agent_b_dir, memory_lines)
            if check_convergence(mem_a, mem_b):
                streak += 1
                output_fn(f"\n>>> [Convergence streak: {streak}/{config.CONVERGENCE_ROUNDS}]")
                if streak >= config.CONVERGENCE_ROUNDS:
                    output_fn(f"\n>>> Convergence reached after round {round_num} - stopping early.")
                    break
            else:
                streak = 0

    # Archive L1 session memory → L2 for both agents before closing the session.
    promoted_a = archive_session_memory(agent_a_dir)
    promoted_b = archive_session_memory(agent_b_dir)
    if promoted_a or promoted_b:
        output_fn(
            f"\n>>> Memory archived: "
            f"{name_a} +{promoted_a} entr{'y' if promoted_a == 1 else 'ies'}, "
            f"{name_b} +{promoted_b} entr{'y' if promoted_b == 1 else 'ies'} → archive"
        )

    # Dream cycle — compress L2 if it has grown large. Runs as daemon threads so
    # it never blocks a conversation round. Joined with a timeout so output reaches
    # the client before the session closes.
    dream_threads = []
    for (a_dir, a_name, a_model) in [
        (agent_a_dir, name_a, model_a),
        (agent_b_dir, name_b, model_b),
    ]:
        t = threading.Thread(
            target=_run_dream,
            args=(a_dir, backend, a_model, a_name, session_dir, output_fn),
            daemon=True,
        )
        t.start()
        dream_threads.append(t)
    for t in dream_threads:
        t.join(timeout=120)

    output_fn(f"\n{'=' * 60}")
    output_fn(f"  Conversation finished  |  Session: {session_id}")
    output_fn(f"{'=' * 60}\n")
    output_fn(f"__SESSION_ID__:{session_id}")


def main():
    ensure_default()
    run_conversation(project="default")


if __name__ == "__main__":
    main()
