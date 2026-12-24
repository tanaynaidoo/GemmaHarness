from __future__ import annotations
import ast, hashlib, json, py_compile, shutil
from pathlib import Path
from typing import Any
import reports as reports
import suite_runner as runner

def _root(root: Path | None = None) -> Path:
    return Path(root) if root else Path.home() / "Gemini" / "harness"

def _sha12(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]

def _frozen_set(rp: Path) -> set[str]:
    fz = {"bin/gharness.py"}
    mp = rp / "config" / "core_manifest.json"
    if mp.is_file():
        try:
            files = json.loads(mp.read_text("utf-8")).get("files", {})
            if isinstance(files, dict):
                fz.update(str(k) for k in files.keys())
            elif isinstance(files, list):
                for it in files:
                    fz.add(it if isinstance(it, str) else str(it.get("path", "")))
        except (OSError, ValueError):
            pass
    fz.discard("")
    return fz

def apply_patch_tx(rel_path: str, old_text: str, new_text: str, *,
                   test_suite: str | None = None, timeout_s: int = 10,
                   tag: str = "tx", source_cycle: str = "tx",
                   persist: bool = True, root: Path | None = None) -> dict[str, Any]:
    rp = _root(root).resolve()
    rel = str(rel_path).strip().lstrip("/")
    if not rel or rel in _frozen_set(rp):
        return _finish(rp, False, "frozen_target_blocked", rel, "", "", False, None, persist, source_cycle)
    fp = (rp / rel).resolve()
    if rp not in fp.parents or not fp.is_file():
        return _finish(rp, False, "invalid_or_missing_target", rel, "", "", False, None, persist, source_cycle)
    raw = fp.read_bytes()
    orig_sha = _sha12(raw)
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return _finish(rp, False, f"decode_error:{e}", rel, orig_sha, "", False, None, persist, source_cycle)
    cnt = src.count(old_text)
    if cnt != 1:
        return _finish(rp, False, f"anchor_count_{cnt}", rel, orig_sha, "", False, None, persist, source_cycle)
    nsrc = src.replace(old_text, new_text, 1)
    if fp.suffix == ".py":
        try:
            ast.parse(nsrc, filename=rel)
        except SyntaxError as e:
            return _finish(rp, False, f"ast_error:{e.msg}", rel, orig_sha, "", False, None, persist, source_cycle)
    bak_dir = rp / "state" / "reports" / "backups"
    bak_dir.mkdir(parents=True, exist_ok=True)
    bak = bak_dir / f"{fp.name}.{tag}.{orig_sha}.bak"
    shutil.copy2(fp, bak)
    tmp = fp.with_suffix(fp.suffix + f".{tag}.tmp")
    tmp.write_text(nsrc, "utf-8")
    if fp.suffix == ".py":
        try:
            py_compile.compile(str(tmp), doraise=True)
        except py_compile.PyCompileError as e:
            tmp.unlink(missing_ok=True)
            return _finish(rp, False, f"compile_error:{e.msg}", rel, orig_sha, "", False, None, persist, source_cycle)
    tmp.replace(fp)
    new_sha = _sha12(fp.read_bytes())
    suite_res = None
    if test_suite:
        suite_res = runner.run_suite(test_suite, timeout_s=timeout_s, root=rp)
        if not suite_res.get("ok"):
            shutil.copy2(bak, fp)
            restored = _sha12(fp.read_bytes()) == orig_sha
            return _finish(rp, False, "suite_failed_rolled_back", rel, orig_sha, new_sha, restored, suite_res, persist, source_cycle, str(bak.relative_to(rp)))
    return _finish(rp, True, "applied", rel, orig_sha, new_sha, False, suite_res, persist, source_cycle, str(bak.relative_to(rp)))

def _finish(rp: Path, ok: bool, status: str, rel: str, orig_sha: str, new_sha: str,
            rolled_back: bool, suite_res: dict[str, Any] | None, persist: bool,
            source_cycle: str, bak_rel: str = "") -> dict[str, Any]:
    res = {"ok": ok, "status": status, "target": rel, "orig_sha": orig_sha, "new_sha": new_sha,
           "rolled_back": rolled_back, "backup": bak_rel, "suite": suite_res}
    if persist:
        kind = "tx_apply" if ok else "impasse"
        sev = "info" if ok else ("high" if rolled_back else "medium")
        rep = reports.record_report(
            kind, f"TX {status}: {rel}",
            f"target={rel} ok={ok} status={status} orig={orig_sha} new={new_sha} rolled_back={rolled_back}.",
            scope=rel, severity=sev, payload=res, source_cycle=source_cycle, root=rp,
        )
        res["report"] = rep
    return res
