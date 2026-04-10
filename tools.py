"""
Tool layer — protocol, registry, and implementations.

Protocol
--------
An agent signals a tool call by ending its response with:

    [TOOL]: tool_name | argument

Rules:
  - Max 1 tool call per agent per turn. Only the first match is used; extras
    are silently ignored.
  - tool_name must appear in TOOL_REGISTRY (allowlist). Unknown tools are
    logged and skipped — the agent receives no result.
  - Result is injected into the opposing agent's messages before their next
    turn as:
      [TOOL RESULT]: tool_name returned: <content>

Public API
----------
extract_tool_tag(response) → (tool_name, argument) | None
    Parse the first [TOOL]: tag from a model response.

strip_tool_tag(response) → str
    Return the response with the [TOOL]: line removed.

tool_file_read(path, allowed_dirs) → str
    Read a file, validated against allowed_dirs.
    Content capped at 2000 chars with a truncation notice.
    Raises PermissionError if the resolved path is outside all allowed dirs.
    Returns an error string (does not raise) for missing or unreadable files.

TOOL_REGISTRY
    Dict mapping tool names to callables: name → fn(argument, allowed_dirs).

Security
--------
Path validation uses Path.resolve() + relative_to() to block traversal
attacks. allowed_dirs defaults to [projects/] — agents can only read
project-level data, not the codebase or system files.
"""

import re
from pathlib import Path


# ── Protocol helpers ───────────────────────────────────────────────────────────

def extract_tool_tag(response: str) -> tuple[str, str] | None:
    """
    Parse the first [TOOL]: tool_name | argument from a response.
    Returns (tool_name, argument) or None if no tag is found.
    """
    match = re.search(
        r'\[TOOL\]:\s*(\w+)\s*\|\s*(.+)',
        response,
        re.IGNORECASE,
    )
    if not match:
        return None
    return match.group(1).strip().lower(), match.group(2).strip()


def strip_tool_tag(response: str) -> str:
    """
    Remove the [TOOL]: ... line from a response.
    Falls back to the original response if stripping produces an empty string.
    """
    clean = re.sub(
        r'\s*\[TOOL\]:\s*\w+\s*\|.*$',
        '',
        response,
        flags=re.IGNORECASE | re.MULTILINE,
    ).strip()
    return clean if clean else response


# ── Tool implementations ───────────────────────────────────────────────────────

def tool_file_read(path: str, allowed_dirs: list[Path]) -> str:
    """
    Read a file and return its content, capped at 2000 chars.

    Path is resolved to an absolute path before validation.
    Raises PermissionError if the path falls outside all allowed_dirs.
    Returns an error string for missing or unreadable files — does not raise.
    """
    MAX_CHARS = 2000

    try:
        target = Path(path).resolve()
    except Exception as exc:
        return f"Error: invalid path — {exc}"

    # Allowlist check — must be inside at least one allowed directory.
    permitted = False
    for allowed in allowed_dirs:
        try:
            target.relative_to(allowed.resolve())
            permitted = True
            break
        except ValueError:
            continue

    if not permitted:
        raise PermissionError(
            f"Path not in allowed directories: {path}"
        )

    if not target.exists():
        return f"Error: file not found: {path}"
    if not target.is_file():
        return f"Error: not a file: {path}"

    try:
        content = target.read_text(encoding="utf-8")
    except Exception as exc:
        return f"Error: could not read file: {exc}"

    if len(content) > MAX_CHARS:
        content = content[:MAX_CHARS] + f"\n[... truncated at {MAX_CHARS} chars]"

    return content if content.strip() else "(empty file)"


# ── Registry ───────────────────────────────────────────────────────────────────

TOOL_REGISTRY: dict[str, callable] = {
    "file_read": tool_file_read,
}
