"""Safe offline write/patch guard: protects Frozen G1 & sealed p3_*, checks AST, py_compile & SHA-12."""
from __future__ import annotations
import ast, hashlib, json, py_compile, re, shutil
from pathlib import Path
from typing import Any
import engine_config as cfg

_G1_RE = re.compile(r"G1_GUARD_AND_EDITOR_BEGIN.*?G1_GUARD_AND_EDITOR_END", re.DOTALL)

def sha12_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

def sha12_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]

def is_protected(rel_path: str, root: Path | None = None) -> tuple[bool, str]:
    rp = cfg.repo_root(root)
    rel = rel_path.replace("\\", "/").lstrip("/")
    if rel.startswith("Gemini/harness/"):
        rel = rel[len("Gemini/harness/"):]
    if rel == "bin/gharness.py":
        return True, "frozen_g1_host"
    if re.search(r"(^|/)p3_", rel):
        return True, "sealed_v1_prefix"
    mf = rp / "config" / "core_manifest.json"
    if mf.is_file():
        try:
            sealed = json.loads(mf.read_text("utf-8")).get("files", {})
            if rel in sealed:
                return True, "sealed_v1_manifest"
        except Exception:
            return True, "manifest_unreadable"
    return False, ""

def safe_write_py(rel_path: str, src: str, root: Path | None = None,
                  expected_sha12: str | None = None, allow_protected: bool = False) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    rel = rel_path.replace("\\", "/").lstrip("/")
    if not allow_protected:
        prot, why = is_protected(rel, root=rp)
        if prot:
            return {"ok": False, "error": f"protected:{why}", "path": rel}
    if expected_sha12 and sha12_text(src) != expected_sha12:
        return {"ok": False, "error": "sha12_mismatch", "expected": expected_sha12, "got": sha12_text(src)}
    try:
        ast.parse(src)
    except SyntaxError as exc:
        return {"ok": False, "error": f"syntax_error:L{exc.lineno}:{exc.msg}", "path": rel}
    fp = rp / rel
    fp.parent.mkdir(parents=True, exist_ok=True)
    bk = None
    if fp.is_file():
        bk = rp / "state" / "reports" / "backups" / f"{fp.name}.guard.bak"
        bk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fp, bk)
    tmp = fp.with_suffix(fp.suffix + ".tmp")
    try:
        tmp.write_text(src, "utf-8")
        py_compile.compile(str(tmp), doraise=True)
        tmp.replace(fp)
    except Exception as exc:
        try:
            if tmp.exists(): tmp.unlink()
        except OSError:
            pass
        if bk and bk.is_file():
            shutil.copy2(bk, fp)
        return {"ok": False, "error": f"compile_failed:{exc}", "path": rel}
    return {"ok": True, "path": rel, "sha12": sha12_text(src), "backup": str(bk) if bk else ""}

def safe_patch_py(rel_path: str, old: str, new: str, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root)
    rel = rel_path.replace("\\", "/").lstrip("/")
    prot, why = is_protected(rel, root=rp)
    if prot:
        return {"ok": False, "error": f"protected:{why}", "path": rel}
    fp = rp / rel
    if not fp.is_file():
        return {"ok": False, "error": "file_missing", "path": rel}
    src = fp.read_text("utf-8")
    cnt = src.count(old)
    if cnt == 0:
        return {"ok": False, "error": "anchor_not_found", "path": rel}
    if cnt > 1:
        return {"ok": False, "error": f"anchor_ambiguous:{cnt}", "path": rel}
    out = src.replace(old, new, 1)
    m0, m1 = _G1_RE.search(src), _G1_RE.search(out)
    if m0 and (not m1 or m0.group(0) != m1.group(0)):
        return {"ok": False, "error": "frozen_g1_modified", "path": rel}
    res = safe_write_py(rel, out, root=rp)
    if res["ok"]:
        res["patched"] = True
    return res
