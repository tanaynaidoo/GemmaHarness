from __future__ import annotations

import ast
import base64
import os
import py_compile
import re
import shutil
import tempfile
import warnings
from pathlib import Path
from typing import Any

_CTRL_ALLOWED = ("\t", "\n", "\r")
_B64_TOKEN_RE = re.compile(r"b64:([A-Za-z0-9+/=]+)")
_BRACKET_PASTE_RE = re.compile(r"\x1b\[20[01]~")


def check_text_clean(text: str, label: str = "payload") -> None:
    if "\ufffd" in text:
        raise ValueError(f"STRICT_GUARD({label}): contains U+FFFD replacement character")
    for idx, ch in enumerate(text):
        code = ord(ch)
        if code < 32 and ch not in _CTRL_ALLOWED:
            raise ValueError(f"STRICT_GUARD({label}): control char 0x{code:02x} at offset {idx}")


def decode_b64_strict(spec: str, label: str = "b64") -> str:
    payload = spec[4:] if spec.startswith("b64:") else spec
    compact = "".join(payload.split())
    if not compact:
        raise ValueError(f"STRICT_GUARD({label}): empty base64 payload")
    raw = base64.b64decode(compact.encode("ascii"), validate=True)
    text = raw.decode("utf-8", errors="strict")
    check_text_clean(text, label=label)
    return text


def verify_py_source_strict(source: str, filename: str = "<batch>.py") -> tuple[bool, str]:
    try:
        check_text_clean(source, label=Path(filename).name)
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            warnings.simplefilter("error", DeprecationWarning)
            ast.parse(source, filename=filename)
            compile(source, filename, "exec")
        return True, "OK"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def verify_py_file_strict(path: str | Path) -> tuple[bool, str]:
    p = Path(path)
    if not p.exists():
        return False, f"FileNotFoundError: {p}"
    try:
        text = p.read_bytes().decode("utf-8", errors="strict")
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    ok, msg = verify_py_source_strict(text, filename=str(p))
    if not ok:
        return False, msg
    try:
        py_compile.compile(str(p), doraise=True)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, "OK"


def atomic_write_py(path: str | Path, content: str, backup_dir: str | Path | None = None) -> dict[str, Any]:
    tgt = Path(path)
    if tgt.suffix == ".py":
        ok, msg = verify_py_source_strict(content, filename=str(tgt))
        if not ok:
            raise ValueError(f"PREWRITE_REJECTED({tgt.name}): {msg}")
    else:
        check_text_clean(content, label=tgt.name)
    tgt.parent.mkdir(parents=True, exist_ok=True)
    bak_path: Path | None = None
    if tgt.exists():
        bdir = Path(backup_dir) if backup_dir else tgt.parent / ".batch_bak"
        bdir.mkdir(parents=True, exist_ok=True)
        bak_path = bdir / f"{tgt.name}.bak"
        shutil.copy2(tgt, bak_path)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{tgt.name}.", suffix=".tmp", dir=str(tgt.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_path, tgt)
        if tgt.suffix == ".py":
            ok, msg = verify_py_file_strict(tgt)
            if not ok:
                raise ValueError(f"POSTWRITE_VERIFY_FAILED({tgt.name}): {msg}")
        return {"ok": True, "path": str(tgt), "bytes": len(content.encode("utf-8")), "backup": str(bak_path) if bak_path else None}
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        if bak_path and bak_path.exists():
            shutil.copy2(bak_path, tgt)
        raise


def strip_bracketed_paste(raw: str) -> str:
    return _BRACKET_PASTE_RE.sub("", raw).replace("\r\n", "\n").replace("\r", "\n")


def is_standalone_batch_set(raw: str) -> tuple[bool, int | None]:
    s = strip_bracketed_paste(raw).strip()
    m1 = re.fullmatch(r"\$\$\s*batch\s+(\d+)", s, flags=re.I)
    if m1:
        return True, int(m1.group(1))
    m2 = re.fullmatch(r"set\s+\$\$\s*batch\s+(\d+)", s, flags=re.I)
    if m2:
        return True, int(m2.group(1))
    return False, None


def preflight_batch_payload(raw_text: str) -> dict[str, Any]:
    clean = strip_bracketed_paste(raw_text)
    errors: list[str] = []
    b64_checked = 0
    py_checked = 0
    for idx, m in enumerate(_B64_TOKEN_RE.finditer(clean), 1):
        b64_checked += 1
        token = m.group(1).strip()
        try:
            decoded = decode_b64_strict("b64:" + token, label=f"b64#{idx}")
            if any(kw in decoded for kw in ("def ", "import ", "from ", "class ", "__future__")):
                ok, msg = verify_py_source_strict(decoded, filename=f"<b64_stage_{idx}>.py")
                py_checked += 1
                if not ok:
                    errors.append(f"b64#{idx} python error: {msg}")
        except Exception as exc:
            errors.append(f"b64#{idx}: {type(exc).__name__}: {exc}")
    return {
        "ok": len(errors) == 0,
        "chars": len(clean),
        "b64_checked": b64_checked,
        "py_checked": py_checked,
        "errors": errors,
        "cleaned": clean,
    }
