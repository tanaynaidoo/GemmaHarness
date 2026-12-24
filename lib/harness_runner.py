import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List

HOME = os.path.expanduser("~")
GM_DIR = os.path.join(HOME, "Gemini", "groupmanager")
STAGES_ROOT = os.path.join(GM_DIR, "stages")
PAST_REG = os.path.join(GM_DIR, "past_registries")
LOGS_DIR = os.path.join(GM_DIR, "logs")
MANAGER_PY = os.path.join(GM_DIR, "group_manager.py")
REGISTRY_PY = os.path.join(GM_DIR, "gemini_groups.py")
STATE_JSON = os.path.join(GM_DIR, ".gemini_state.json")


def create_and_run_group(title: str, commands: List[str], group_id: str = "") -> Dict[str, Any]:
    os.makedirs(STAGES_ROOT, exist_ok=True)
    os.makedirs(PAST_REG, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)

    gid = group_id or f"gh_run_{int(time.time())}"
    safe_slug = re.sub(r"[^a-z0-9_]+", "_", title.lower()).strip("_")[:32] or "task"
    stage_dir = os.path.join(STAGES_ROOT, f"{gid}_{safe_slug}")
    os.makedirs(stage_dir, exist_ok=True)

    stage_entries = []
    for idx, cmd_str in enumerate(commands, 1):
        sid = f"1.{idx}"
        sname = f"Step {idx}"
        spath = os.path.join(stage_dir, f"{sid}.sh")
        body = (
            "#!/usr/bin/env bash\n"
            "set +e; set +u\n"
            f'echo "══ {sid} · {sname.upper()} ══"\n'
            f"{cmd_str}\n"
            "exit $?\n"
        )
        with open(spath, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(spath, 0o755)
        stage_entries.append({
            "id": sid,
            "name": sname,
            "oversight": "active-sandbox",
            "ettc_seconds": 20,
            "cmd": ["bash", spath],
        })

    if os.path.isfile(REGISTRY_PY):
        shutil.copy2(REGISTRY_PY, os.path.join(PAST_REG, f"gemini_groups.pre_{gid}.py"))

    reg_code = "GROUPS = " + json.dumps([{
        "id": gid,
        "name": f"Harness Runner · {title}",
        "oversight": "live-verify",
        "desc": title,
        "what_happens": f"Executes {len(stage_entries)} generated stage(s) via group_manager.py.",
        "why_choice": "Driven from GemmaHarness Runner.",
        "risk": "Low; runs generated stage scripts in stages directory.",
        "stages": stage_entries,
    }], indent=2) + "\n"

    with open(REGISTRY_PY, "w", encoding="utf-8") as f:
        f.write(reg_code)
    with open(STATE_JSON, "w", encoding="utf-8") as f:
        json.dump({"groups": {}}, f, indent=2)

    proc = subprocess.run([sys.executable, MANAGER_PY], cwd=GM_DIR, text=True, capture_output=True, timeout=120)
    latest_log = find_latest_cycle_log()
    extracted = extract_cycle_summary(latest_log) if latest_log else {}
    return {
        "group_id": gid,
        "manager_rc": proc.returncode,
        "log_path": latest_log,
        "summary": extracted,
    }


def find_latest_cycle_log() -> str:
    files = sorted(glob.glob(os.path.join(LOGS_DIR, "Cycle_*.txt")))
    return files[-1] if files else ""


def extract_cycle_summary(log_path: str) -> Dict[str, Any]:
    if not log_path or not os.path.isfile(log_path):
        return {"found": False}
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    statuses = []
    for ln in lines:
        if "complete (" in ln or "FAIL" in ln or "TIMEOUT" in ln:
            statuses.append(ln.strip())
    return {
        "found": True,
        "log_file": os.path.basename(log_path),
        "total_lines": len(lines),
        "stage_lines": statuses[:20],
    }
