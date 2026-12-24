from __future__ import annotations
import ast
from collections import Counter
from pathlib import Path
from typing import Any
import reports as reports
import skill_registry as reg

RULE_QUERIES = {
    "bare_except": "bare except swallow error",
    "shell_true": "subprocess shell true injection",
    "eval_exec": "eval exec dynamic security",
    "sqlite_connect": "sqlite3 connect timeout close",
    "long_func_gt80": "function over 80 lines complexity",
    "syntax_error": "ast parse syntax gate",
}

def _root(root: Path | None = None) -> Path:
    return Path(root) if root else Path.home() / "Gemini" / "harness"

def scan_file(fp: Path, base: Path) -> dict[str, Any]:
    rel = str(fp.relative_to(base))
    findings: list[dict[str, Any]] = []
    try:
        src = fp.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return {"file": rel, "findings": [], "error": f"{type(e).__name__}: {e}"}
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError as e:
        findings.append({"rule": "syntax_error", "file": rel, "line": e.lineno or 0, "detail": str(e.msg)})
        return {"file": rel, "findings": findings, "error": None}
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler) and n.type is None:
            findings.append({"rule": "bare_except", "file": rel, "line": n.lineno, "detail": "bare except"})
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(n, "end_lineno", n.lineno) or n.lineno
            span = end - n.lineno + 1
            if span > 80:
                findings.append({"rule": "long_func_gt80", "file": rel, "line": n.lineno, "detail": f"{n.name} ({span}L)"})
        elif isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id in ("eval", "exec"):
                findings.append({"rule": "eval_exec", "file": rel, "line": n.lineno, "detail": f"{n.func.id}()"})
            elif isinstance(n.func, ast.Attribute):
                attr = n.func.attr
                if attr == "connect" and isinstance(n.func.value, ast.Name) and n.func.value.id == "sqlite3":
                    findings.append({"rule": "sqlite_connect", "file": rel, "line": n.lineno, "detail": "sqlite3.connect()"})
                if attr in ("run", "Popen", "call", "check_call", "check_output"):
                    for kw in n.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            findings.append({"rule": "shell_true", "file": rel, "line": n.lineno, "detail": f"{attr}(shell=True)"})
    return {"file": rel, "findings": findings, "error": None}

def scan_dir(rel_dir: str = "lib", *, root: Path | None = None, enrich: bool = True,
             persist: bool = False, source_cycle: str = "scan") -> dict[str, Any]:
    rp = _root(root)
    target = (rp / rel_dir).resolve()
    if not target.is_dir() or rp.resolve() not in (target, *target.parents):
        raise ValueError(f"invalid scan dir: {rel_dir!r}")
    files = sorted(p for p in target.glob("*.py") if p.is_file())
    all_findings: list[dict[str, Any]] = []
    errors: list[str] = []
    for fp in files:
        r = scan_file(fp, rp)
        all_findings.extend(r["findings"])
        if r["error"]:
            errors.append(f"{r['file']}: {r['error']}")
    counts = dict(sorted(Counter(f["rule"] for f in all_findings).items()))
    refs: dict[str, list[dict[str, Any]]] = {}
    if enrich and counts:
        for rule in counts:
            q = RULE_QUERIES.get(rule, rule.replace("_", " "))
            hits = reg.search_skill_dbs(q, tags=["ast", "sqlite", "safety"], limit=2, root=rp)
            refs[rule] = [{"db_id": h["db_id"], "row_id": h["row_id"], "score": round(h["score"], 3)} for h in hits]
    cap = 200
    dropped = max(0, len(all_findings) - cap)
    res = {"dir": rel_dir, "files_scanned": len(files), "total_findings": len(all_findings),
           "truncated": dropped > 0, "findings_dropped": dropped,
           "counts": counts, "errors": errors, "refs": refs, "findings": all_findings[:cap]}
    if persist:
        sev = "high" if counts.get("syntax_error") or counts.get("shell_true") else ("medium" if all_findings else "info")
        rep = reports.record_report(
            "gap_scan",
            f"AST Scan {rel_dir}/ ({len(files)} files)",
            f"Scanned {len(files)} files in {rel_dir}/; total_findings={len(all_findings)}, dropped={dropped}, counts={counts}, errors={len(errors)}.",
            scope=rel_dir, severity=sev, payload=res, source_cycle=source_cycle, root=rp,
        )
        res["report"] = rep
    return res
