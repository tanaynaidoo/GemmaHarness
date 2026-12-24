import ast, hashlib, json, os, py_compile, sqlite3, time
HOME = os.path.expanduser("~")
DEFAULT_ROOT = os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_PATH = os.path.join(DEFAULT_ROOT, "state", "ide_state.json")
FROZEN_SHA12 = "8e4f5728385b"

def get_batch_state(sp=None):
    p = sp or STATE_PATH
    try:
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f: d = json.load(f)
            if isinstance(d, dict): return d
    except Exception: pass
    return {}

def save_batch_state(upd, sp=None):
    p = sp or STATE_PATH; os.makedirs(os.path.dirname(p), exist_ok=True)
    cur = get_batch_state(p); cur.update(upd)
    with open(p, "w", encoding="utf-8") as f: json.dump(cur, f, indent=2, sort_keys=True)
    return cur

def set_next_batch(val, sp=None):
    v = int(val)
    if v < 1: raise ValueError("Batch number must be >= 1")
    return save_batch_state({"pending_next_batch": v, "batch_counter": v - 1, "updated_ts": time.time()}, sp)

def check_frozen_hash(root=None):
    gh = os.path.join(root or DEFAULT_ROOT, "bin", "gharness.py")
    with open(gh, "r", encoding="utf-8") as f: lines = f.readlines()
    b = next((i for i, l in enumerate(lines) if "G1_GUARD_AND_EDITOR_BEGIN" in l), -1)
    e = next((i for i, l in enumerate(lines) if "G1_GUARD_AND_EDITOR_END" in l), -1)
    if b < 0 or e <= b: return False, "missing"
    h = hashlib.sha256("\n".join(_ln.rstrip("\r\n") for _ln in lines[b:e + 1]).encode()).hexdigest()[:12]
    return h == FROZEN_SHA12, h

def check_core_ast(root=None):
    r = root or DEFAULT_ROOT; ok_n, errs = 0, []
    for sub in ("bin", "lib"):
        d = os.path.join(r, sub)
        if not os.path.isdir(d): continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".py"): continue
            fp = os.path.join(d, fn)
            try:
                with open(fp, "r", encoding="utf-8") as f: ast.parse(f.read(), filename=fp)
                py_compile.compile(fp, doraise=True); ok_n += 1
            except Exception as ex: errs.append(f"{fn}:{ex}")
    return ok_n, errs

def _mem_mb():
    out = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for ln in f:
                p = ln.split()
                if len(p) >= 2 and p[0].rstrip(":") in ("MemTotal", "MemAvailable"): out[p[0].rstrip(":")] = round(int(p[1]) / 1024.0, 1)
    except Exception: pass
    return out

def inspect_databases(root=None):
    dd = os.path.join(root or DEFAULT_ROOT, "data"); out = {}
    if not os.path.isdir(dd): return out
    for fn in sorted(os.listdir(dd)):
        if not fn.endswith(".sqlite"): continue
        try:
            con = sqlite3.connect(os.path.join(dd, fn), timeout=2.0); cur = con.cursor()
            tbls = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
            cnts = {}
            for t in tbls:
                if t.startswith("sqlite_") or t.endswith(("_data", "_idx", "_docsize", "_config")): continue
                try: cnts[t] = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                except Exception: cnts[t] = -1
            con.close(); out[fn] = {"tables": len(tbls), "counts": cnts}
        except Exception as ex: out[fn] = {"error": str(ex)}
    return out

def gather_macro_context(root=None):
    r = root or DEFAULT_ROOT; fok, fh = check_frozen_hash(r); aok, aerr = check_core_ast(r)
    return {"ts": time.time(), "root": r, "frozen_ok": fok, "frozen_hash": fh, "ast_ok_count": aok,
            "ast_errors": aerr, "mem_mb": _mem_mb(), "batch_state": get_batch_state(), "databases": inspect_databases(r)}

def persist_batch_report(title, payload, status="ok", root=None):
    dbp = os.path.join(root or DEFAULT_ROOT, "data", "specialist_core.sqlite")
    con = sqlite3.connect(dbp, timeout=3.0)
    try:
        cur = con.cursor(); ci = cur.execute("PRAGMA table_info(specialist_reports)").fetchall()
        cnames = [c[1] for c in ci]; ctypes = {c[1]: (c[2] or "").upper() for c in ci}
        nn = {c[1] for c in ci if c[3] and c[4] is None and not c[5]}
        ns, nf = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
        ps = json.dumps(payload, sort_keys=True) if not isinstance(payload, str) else payload
        row = {}
        for cn in cnames:
            cl = cn.lower()
            if cl in ("id", "report_id") and any(c[1] == cn and c[5] for c in ci): continue
            if cl in ("created_at", "ts", "timestamp", "updated_at"): row[cn] = nf if any(k in ctypes[cn] for k in ("REAL", "INT", "NUM")) else ns
            elif cl in ("title", "name", "topic", "subject", "task", "stage", "batch_id"): row[cn] = str(title)
            elif cl in ("specialist", "agent", "source", "role", "kind", "report_type", "category"): row[cn] = "g37_orchestrator"
            elif cl in ("status", "state", "verdict"): row[cn] = str(status)
            elif cl in ("summary", "report", "body", "content", "payload", "details", "data", "json_data", "output"): row[cn] = ps
            elif cl in ("model", "mode"): row[cn] = "local_macro_micro"
            elif cl in ("api_tokens", "tokens", "latency_ms", "duration_ms", "ok"): row[cn] = 1 if cl == "ok" else 0
            elif cn in nn: row[cn] = 0 if any(k in ctypes[cn] for k in ("INT", "REAL")) else str(title)
        keys = list(row.keys())
        cur.execute(f'INSERT INTO specialist_reports ({",".join(keys)}) VALUES ({",".join(["?"]*len(keys))})', [row[k] for k in keys])
        rid = cur.lastrowid; con.commit()
        return True, rid, cnames
    finally: con.close()

def query_recent_reports(limit=5, root=None):
    dbp = os.path.join(root or DEFAULT_ROOT, "data", "specialist_core.sqlite")
    con = sqlite3.connect(dbp, timeout=2.0)
    try:
        cur = con.cursor(); cols = [c[1] for c in cur.execute("PRAGMA table_info(specialist_reports)").fetchall()]
        return [dict(zip(cols, r)) for r in cur.execute("SELECT * FROM specialist_reports ORDER BY rowid DESC LIMIT ?", (int(limit),)).fetchall()]
    finally: con.close()

# === G2_PREFLIGHT_HOOK_BEGIN ===
try:
    from lib.batch_guardrails import preflight_batch_payload as _g2_preflight
    from lib.batch_guardrails import is_standalone_batch_set as _g2_is_batch_set
except Exception:
    try:
        from batch_guardrails import preflight_batch_payload as _g2_preflight
        from batch_guardrails import is_standalone_batch_set as _g2_is_batch_set
    except Exception:
        _g2_preflight = None
        _g2_is_batch_set = None
# === G2_PREFLIGHT_HOOK_END ===

# P1_ORCHESTRATOR_WIRE_V1
def build_p1_subprocess_env(harness_root=None, offline: bool = True):
    from lib import batch_crash_shield as _p1_shield
    return _p1_shield.build_clean_subprocess_env(harness_root=harness_root, offline=offline)

def run_p1_guarded_script_preflight(script_path):
    from lib import group_runner as _p1_runner
    return _p1_runner.lint_python_file(script_path)

def orchestrate_offline_cycle(group_name: str = 'preset:health', tasks=None, *, db_path=None):
    from lib import group_runner as _p1_runner
    if tasks is None:
        return _p1_runner.run_preset_cycle(group_name, db_path=db_path)
    return _p1_runner.run_offline_cycle_group(group_name, tasks, db_path=db_path)
