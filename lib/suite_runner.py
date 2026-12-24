"""Persistent split-shard test regression ledger (state/p4/test_ledger.sqlite)."""
import hashlib, os, re, sqlite3, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path
import engine_config as cfg

_RAN_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in", re.I)
_FAIL_RE = re.compile(r"failures=(\d+)", re.I)
_ERR_RE = re.compile(r"errors=(\d+)", re.I)

def _now(): return datetime.now(timezone.utc).isoformat()
def ledger_path(root=None): return cfg.repo_root(root) / "state" / "p4" / "test_ledger.sqlite"

def _connect(root=None):
    p = ledger_path(root); p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=5); c.row_factory = sqlite3.Row
    c.execute(
        "CREATE TABLE IF NOT EXISTS suite_runs("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ledger_run_id TEXT, suite TEXT, "
        "ok INT, tests_run INT, failures INT, errors INT, duration_ms REAL, "
        "code_sha12 TEXT, tail TEXT, at TEXT)"
    )
    c.commit(); return c

def discover_suites(root=None):
    tdir = cfg.repo_root(root) / "tests"
    return sorted(p.stem for p in tdir.glob("test_p4_*.py")) if tdir.is_dir() else []

def code_fingerprint(root=None):
    rp = cfg.repo_root(root); h = hashlib.sha256()
    for sub in ("lib", "tests"):
        d = rp / sub
        if not d.is_dir(): continue
        for f in sorted(d.glob("*.py")):
            if f.name.startswith("p4_") or f.name.startswith("test_p4_"):
                st = f.stat()
                h.update(f"{sub}/{f.name}:{st.st_size}:{int(st.st_mtime)}|".encode())
    return h.hexdigest()[:12]

def _has_testcase(fp):
    import ast as _ast
    try: tree = _ast.parse(fp.read_text("utf-8", "replace"))
    except Exception: return True
    for n in _ast.walk(tree):
        if isinstance(n, _ast.ClassDef):
            for b in n.bases:
                nm = b.id if isinstance(b, _ast.Name) else (b.attr if isinstance(b, _ast.Attribute) else "")
                if "TestCase" in nm: return True
    return False

def run_suite(suite, timeout_s=10, root=None):
    rp = cfg.repo_root(root)
    fp = rp / "tests" / f"{suite}.py"
    is_ut = _has_testcase(fp) if fp.is_file() else True
    cmd = [sys.executable, "-m", "unittest", suite] if is_ut else [sys.executable, str(fp)]
    env = dict(os.environ, PYTHONPATH=f"{rp/'lib'}{os.pathsep}{rp/'tests'}")
    t0 = time.monotonic()
    try:
        pr = subprocess.run(cmd, cwd=str(rp), env=env, capture_output=True, text=True, timeout=timeout_s)
        dt = round((time.monotonic() - t0) * 1000, 1)
        out = (pr.stderr or "") + "\n" + (pr.stdout or "")
        ok = pr.returncode == 0
    except subprocess.TimeoutExpired:
        return {"suite": suite, "mode": "unittest" if is_ut else "script", "ok": False, "tests_run": 0,
                "failures": 0, "errors": 1, "duration_ms": round((time.monotonic() - t0) * 1000, 1), "tail": f"TIMEOUT_{timeout_s}s"}
    m = _RAN_RE.search(out); n = int(m.group(1)) if m else (1 if (not is_ut and ok) else 0)
    mf = _FAIL_RE.search(out); nf = int(mf.group(1)) if mf else 0
    me = _ERR_RE.search(out); ne = int(me.group(1)) if me else (0 if ok else 1)
    tail = "" if ok else out.strip()[-400:]
    return {"suite": suite, "mode": "unittest" if is_ut else "script", "ok": ok, "tests_run": n,
            "failures": nf, "errors": ne, "duration_ms": dt, "tail": tail}

def record_result(res, ledger_run_id="manual", code_sha12="", root=None):
    with _connect(root) as c:
        c.execute(
            "INSERT INTO suite_runs(ledger_run_id,suite,ok,tests_run,failures,errors,duration_ms,code_sha12,tail,at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ledger_run_id, res["suite"], 1 if res["ok"] else 0, int(res["tests_run"]),
             int(res["failures"]), int(res["errors"]), float(res["duration_ms"]),
             code_sha12, str(res.get("tail", ""))[:400], _now()),
        )

def shard_suites(shard_idx, shard_count=4, root=None):
    all_s = discover_suites(root)
    return [s for i, s in enumerate(all_s) if i % shard_count == shard_idx]

def run_shard(shard_idx, shard_count=4, ledger_run_id=None, timeout_s=10, root=None):
    rp = cfg.repo_root(root)
    rid = ledger_run_id or f"sh{shard_idx}_{int(time.time())}"
    sha = code_fingerprint(rp)
    picked = shard_suites(shard_idx, shard_count, rp)
    results = []
    for s in picked:
        r = run_suite(s, timeout_s=timeout_s, root=rp)
        record_result(r, ledger_run_id=rid, code_sha12=sha, root=rp)
        results.append(r)
    return {
        "shard": shard_idx, "shard_count": shard_count, "ledger_run_id": rid,
        "code_sha12": sha, "suites": picked,
        "passed": sum(1 for r in results if r["ok"]),
        "failed": [r for r in results if not r["ok"]],
        "slow": [r["suite"] for r in results if r["duration_ms"] > 3000],
        "total_ms": round(sum(r["duration_ms"] for r in results), 1),
        "results": results,
    }

def ledger_summary(root=None):
    rp = cfg.repo_root(root); all_s = discover_suites(rp)
    with _connect(rp) as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM suite_runs ORDER BY id DESC LIMIT 200").fetchall()]
    latest = {}
    by_s_sha = {}
    for r in rows:
        latest.setdefault(r["suite"], r)
        by_s_sha.setdefault((r["suite"], r["code_sha12"]), set()).add(int(r["ok"]))
    flaky = sorted({s for (s, _), vals in by_s_sha.items() if len(vals) > 1})
    passing = sorted(s for s in all_s if s in latest and latest[s]["ok"])
    failing = sorted(s for s in all_s if s in latest and not latest[s]["ok"])
    never = sorted(s for s in all_s if s not in latest)
    slow = sorted(s for s in all_s if s in latest and latest[s]["duration_ms"] > 3000)
    tot_tests = sum(int(latest[s]["tests_run"]) for s in latest if s in all_s)
    return {
        "total_suites": len(all_s), "total_tests_last": tot_tests,
        "passing": len(passing), "failing": failing, "never_run": never,
        "slow": slow, "flaky": flaky, "latest_ms": {s: latest[s]["duration_ms"] for s in sorted(latest)},
    }
