import ast
import base64
import os
import py_compile
import re
import tempfile


def _sanitize_name(name: str) -> str:
    raw_name = (name or "").strip()
    if not raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        raise ValueError(f"Unsafe or traversal script filename rejected: {name!r}")
    if not re.match(r"^[A-Za-z0-9_.-]+\.py$", raw_name):
        raise ValueError(f"Invalid script filename: {name!r}")
    return raw_name


def decode_b64_payload(payload: str) -> str:
    """Decode strict base64 payload into valid UTF-8 without U+FFFD replacement."""
    raw = (payload or '').strip()
    if raw.startswith('b64:'):
        raw = raw[4:]
    if not raw.isascii():
        raise ValueError('Base64 payload contains non-ASCII characters')
    compact = ''.join(raw.split())
    if not compact:
        raise ValueError('Empty base64 payload')
    import base64, re
    if not re.fullmatch(r'[A-Za-z0-9+/=]+', compact):
        raise ValueError('Invalid base64 alphabet characters')
    if len(compact) % 4 == 1:
        raise ValueError('Invalid base64 length (1 mod 4)')
    pad = (-len(compact)) % 4
    if pad:
        compact += '=' * pad
    data = base64.b64decode(compact, validate=True)
    return data.decode('utf-8')

def write_script_atomic(scripts_dir: str, name: str, source_text: str, append: bool = False) -> dict:
    os.makedirs(scripts_dir, exist_ok=True)
    fname = _sanitize_name(name)
    target = os.path.join(scripts_dir, fname)

    if append and os.path.isfile(target):
        existing = open(target, encoding="utf-8", errors="replace").read()
        combined = existing + source_text
    else:
        combined = source_text

    ast.parse(combined, filename=target)

    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_ws_", suffix=".py", dir=scripts_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(combined)
        py_compile.compile(tmp_path, doraise=True)
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    lines = combined.splitlines()
    return {
        "ok": True,
        "path": target,
        "name": fname,
        "lines": len(lines),
        "bytes": len(combined.encode("utf-8")),
        "mode": "append" if append else "write",
    }
