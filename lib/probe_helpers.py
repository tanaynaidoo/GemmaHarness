import json
import os
import sqlite3
import subprocess

CYCLE_ROOT = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'group_cycle')
REPORT_FILE = os.path.join(CYCLE_ROOT, "latest_cycle_report.json")
HIST_FILE = os.path.join(CYCLE_ROOT, "cycle_history.json")
DB_FILE = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'db', 'harness_v1.sqlite')
CI_SCRIPT = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'bin', 'ci_v05_gate.sh')


def load_report_findings():
    if not os.path.isfile(REPORT_FILE):
        return []
    try:
        data = json.load(open(REPORT_FILE, encoding="utf-8"))
        rows = data.get("findings") or []
        out = []
        for item in rows:
            if isinstance(item, dict):
                sid = str(item.get("id", "?"))
                sname = str(item.get("name", ""))
                out.append(f"{sid}: {sname}".strip(": "))
        return out
    except Exception:
        return []


def run_ci_probe():
    if not os.path.isfile(CI_SCRIPT):
        return "missing_ci_script", ""
    p = subprocess.run(["bash", CI_SCRIPT], capture_output=True, text=True, timeout=20)
    combined = (p.stdout or "") + (p.stderr or "")
    ok = (p.returncode == 0) and ("G9_CI_MENUS_OK" in combined or "FAIL" not in combined.upper())
    return ("passed" if ok else f"rc_{p.returncode}"), combined


def audit_db_impasses():
    if not os.path.isfile(DB_FILE):
        return {"ok": False, "open_impasses": 0, "rules_count": 0, "sample_impasses": []}
    conn = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True, timeout=5)
    open_cnt = conn.execute("SELECT COUNT(*) FROM g14_impasses WHERE resolved = 0").fetchone()[0]
    rules_cnt = conn.execute("SELECT COUNT(*) FROM g3_dynamic_rules").fetchone()[0]
    cols = [r[1] for r in conn.execute("PRAGMA table_info(g14_impasses)").fetchall()]
    samples = []
    if cols:
        sel = ", ".join(cols[:4])
        samples = [list(r) for r in conn.execute(f"SELECT {sel} FROM g14_impasses WHERE resolved = 0 LIMIT 5").fetchall()]
    conn.close()
    return {
        "ok": True,
        "open_impasses": int(open_cnt),
        "rules_count": int(rules_cnt),
        "sample_impasses": samples,
    }


def read_memory_breakdown():
    info = {}
    if os.path.isfile("/proc/meminfo"):
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split(":", 1)
                if len(parts) == 2:
                    key = parts[0].strip()
                    val_tok = parts[1].strip().split()[0]
                    if val_tok.isdigit():
                        info[key] = int(val_tok)
    return {
        "MemTotal_KB": info.get("MemTotal", 0),
        "MemAvailable_KB": info.get("MemAvailable", 0),
        "MemFree_KB": info.get("MemFree", 0),
        "Cached_KB": info.get("Cached", 0),
    }
