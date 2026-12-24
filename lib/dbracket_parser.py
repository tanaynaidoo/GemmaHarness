import os
import re
import sys

_DBRACKET_RE = re.compile(r"(write_?script|append_?script)\s+([A-Za-z0-9_.-]+)\s*\[\[(.*?)\]\]", re.DOTALL | re.IGNORECASE)


def extract_dbracket_blocks(text: str):
    if not isinstance(text, str) or "[[" not in text:
        return text, []
    blocks = []

    def _replace(match):
        verb = match.group(1).lower()
        fname = match.group(2).strip()
        code = match.group(3)
        if code.startswith("\r\n"):
            code = code[2:]
        elif code.startswith("\n"):
            code = code[1:]
        if not code.endswith("\n"):
            code = code + "\n"
        idx = len(blocks)
        blocks.append((fname, code, "append" in verb))
        return f"__G35_DBRACKET_{idx}__"

    cleaned = _DBRACKET_RE.sub(_replace, text)
    return cleaned, blocks


def write_dbracket_script(fname: str, code: str, is_append: bool, scripts_dir: str, read_only: bool) -> str:
    if read_only:
        return "[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first."
    lib_dir = os.path.dirname(os.path.abspath(__file__))
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    from inline_script import write_script_atomic

    info = write_script_atomic(scripts_dir, fname, code, append=is_append)
    verb = 'Appended' if is_append else 'Wrote'
    return (
        f"[WRITESCRIPT-OK] {verb} {info['name']} "
        f"({info['lines']} lines, {info['bytes']} bytes) -> {info['path']}"
    )
