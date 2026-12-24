"""Chunked SHA-12-verified staging helper to catch $$ paste typos before execution."""
import ast, base64, hashlib, json, shutil, zlib
from pathlib import Path
import payload_guard as guard, engine_config as cfg

def _sdir(name, root=None):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name))[:64] or "stage"
    return cfg.repo_root(root) / "state" / "reports" / "staging" / safe

def begin_stage(name, expected_sha12, total_chunks, root=None):
    d = _sdir(name, root)
    if d.exists(): shutil.rmtree(d)
    d.mkdir(parents=True, exist_ok=True)
    meta = {"name": name, "expected_sha12": str(expected_sha12).lower(), "total_chunks": int(total_chunks)}
    (d / "meta.json").write_text(json.dumps(meta, indent=2), "utf-8")
    return {"ok": True, "stage": name, "dir": str(d), "total_chunks": int(total_chunks)}

def add_chunk(name, idx, b64_part, root=None):
    d = _sdir(name, root)
    if not (d / "meta.json").is_file():
        return {"ok": False, "error": "stage_not_started", "stage": name}
    (d / f"chunk_{int(idx):03d}.b64").write_text(str(b64_part).strip(), "utf-8")
    return {"ok": True, "stage": name, "idx": int(idx), "bytes": len(str(b64_part).strip())}

def assemble_stage(name, target_rel=None, root=None):
    rp = cfg.repo_root(root); d = _sdir(name, rp)
    mp = d / "meta.json"
    if not mp.is_file(): return {"ok": False, "error": "stage_not_started"}
    meta = json.loads(mp.read_text("utf-8"))
    tot = int(meta["total_chunks"])
    missing = [i for i in range(tot) if not (d / f"chunk_{i:03d}.b64").is_file()]
    if missing: return {"ok": False, "error": "missing_chunks", "missing": missing}
    b64 = "".join((d / f"chunk_{i:03d}.b64").read_text("utf-8") for i in range(tot))
    got_sha = hashlib.sha256(b64.encode("ascii", "replace")).hexdigest()[:12]
    if got_sha != meta["expected_sha12"]:
        return {"ok": False, "error": "sha12_mismatch", "expected": meta["expected_sha12"], "got": got_sha}
    try:
        src = zlib.decompress(base64.b64decode(b64, validate=True)).decode("utf-8")
    except Exception as exc:
        return {"ok": False, "error": f"decode_error:{exc}"}
    if not target_rel or str(target_rel).endswith(".py"):
        try: ast.parse(src)
        except SyntaxError as exc: return {"ok": False, "error": f"syntax_error:L{exc.lineno}:{exc.msg}"}
    if target_rel:
        wr = guard.safe_write_py(target_rel, src, root=rp)
        return {"ok": bool(wr.get("ok")), "sha12": got_sha, "write": wr, "bytes": len(src)}
    return {"ok": True, "sha12": got_sha, "bytes": len(src), "dry_run": True}

def clean_stage(name, root=None):
    d = _sdir(name, root)
    if d.exists(): shutil.rmtree(d)
    return {"ok": True, "stage": name}
