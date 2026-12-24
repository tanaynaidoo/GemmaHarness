"""Phase 3 deterministic AST/syntax repair & atomic write utilities."""
from __future__ import annotations

import ast
import hashlib
import py_compile
import re
import shutil
from pathlib import Path

_STDLIB_IMPORTS = {
    "ast": "import ast", "json": "import json", "os": "import os", "re": "import re",
    "shutil": "import shutil", "sqlite3": "import sqlite3", "sys": "import sys",
    "time": "import time", "hashlib": "import hashlib", "subprocess": "import subprocess",
    "tempfile": "import tempfile", "Path": "from pathlib import Path", "Any": "from typing import Any",
}
_COLON_HDR_RE = re.compile(
    r"^(\s*(?:async\s+)?(?:def|class|if|elif|else|for|while|try|except|finally|with)\b[^#:\n]*?)(\s*(?:#.*)?)$"
)


def compute_g1_sha12(src: str) -> str | None:
    b, e = src.find("G1_GUARD_AND_EDITOR_BEGIN"), src.find("G1_GUARD_AND_EDITOR_END")
    return None if (b < 0 or e <= b) else hashlib.sha256(src[b:e].encode("utf-8")).hexdigest()[:12]


def check_frozen_g1_intact(old_src: str, new_src: str) -> bool:
    h0 = compute_g1_sha12(old_src)
    return True if h0 is None else compute_g1_sha12(new_src) == h0


def find_bad_ctrl_bytes(raw: bytes) -> list[tuple[int, str]]:
    bad, n = [], len(raw)
    for i, b in enumerate(raw):
        if b < 32 and b not in (9, 10, 13):
            if b == 0x1B and i + 1 < n and raw[i + 1 : i + 2] == b"[":
                continue
            bad.append((i, hex(b)))
    return bad


def atomic_write_python(path: Path, new_src: str, *, backup_dir: Path | None = None, allow_ansi_csi: bool = True) -> None:
    if allow_ansi_csi:
        bad = find_bad_ctrl_bytes(new_src.encode("utf-8"))
        if bad:
            raise ValueError(f"control bytes in {path.name}: {bad[:3]}")
    ast.parse(new_src)
    if path.is_file():
        old_src = path.read_text(encoding="utf-8", errors="replace")
        if not check_frozen_g1_intact(old_src, new_src):
            raise PermissionError(f"Frozen G1 guard blocked edit to {path.name}")
        if backup_dir is not None:
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup_dir / f"{path.name}.bak")
    tmp = path.with_suffix(path.suffix + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(new_src, encoding="utf-8")
    try:
        py_compile.compile(str(tmp), doraise=True)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def repair_missing_colons(src: str, target_line: int | None = None) -> tuple[str, list[str]]:
    lines = src.splitlines(keepends=True)
    idxs = [target_line - 1] if target_line and 1 <= target_line <= len(lines) else list(range(len(lines)))
    for i in idxs:
        raw_ln = lines[i]
        nl = "\n" if raw_ln.endswith("\n") else ""
        body = raw_ln[:-1] if nl else raw_ln
        m = _COLON_HDR_RE.match(body)
        if not m or body.rstrip().endswith((":", "\\")):
            continue
        cand = m.group(1).rstrip() + ":" + m.group(2) + nl
        try:
            ast.parse("".join(lines[:i] + [cand] + lines[i + 1 :]))
        except SyntaxError:
            continue
        lines[i] = cand
        return "".join(lines), [f"colon_L{i + 1}"]
    return src, []


def insert_missing_stdlib_imports(src: str, undef_names: list[str]) -> tuple[str, list[str]]:
    if not undef_names:
        return src, []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src, []
    top_imp, pos, scan_hdr = set(), 0, True
    for node in tree.body:
        if isinstance(node, ast.Import):
            for al in node.names:
                top_imp.add(al.asname or al.name.split(".")[0])
            if scan_hdr:
                pos = int(getattr(node, "end_lineno", node.lineno))
        elif isinstance(node, ast.ImportFrom):
            for al in node.names:
                top_imp.add(al.asname or al.name)
            if scan_hdr:
                pos = int(getattr(node, "end_lineno", node.lineno))
        elif isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) and isinstance(node.value.value, str) and pos == 0 and scan_hdr:
            pos = int(getattr(node, "end_lineno", node.lineno))
        else:
            scan_hdr = False
    ins_names, ins_lines = [], []
    for name in undef_names:
        imp = _STDLIB_IMPORTS.get(name)
        if imp and name not in top_imp and name not in ins_names:
            ins_names.append(name)
            ins_lines.append(imp + "\n")
    if not ins_lines:
        return src, []
    lines = src.splitlines(keepends=True)
    if pos == 0 and lines and lines[0].startswith("#!"):
        pos = 1
    new_src = "".join(lines[:pos] + ins_lines + lines[pos:])
    ast.parse(new_src)
    return new_src, [f"added_imports:{','.join(ins_names)}"]


def try_deterministic_repair(path: Path, *, syntax_err: dict | None = None, undef_names: list[str] | None = None, backup_dir: Path | None = None) -> tuple[bool, list[str]]:
    if not path.is_file():
        return False, ["missing_file"]
    src = path.read_text(encoding="utf-8", errors="replace")
    cur, notes = src, []
    try:
        ast.parse(cur)
    except SyntaxError as se:
        cur, c_notes = repair_missing_colons(cur, (syntax_err or {}).get("line") or se.lineno)
        notes.extend(c_notes)
    if undef_names:
        cur, i_notes = insert_missing_stdlib_imports(cur, list(undef_names))
        notes.extend(i_notes)
    if cur == src:
        return False, notes or ["no_safe_deterministic_fix"]
    atomic_write_python(path, cur, backup_dir=backup_dir)
    return True, notes
