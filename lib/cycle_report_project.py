import json
import os
import time

CYCLE_ROOT = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'group_cycle')
SESS_FILE = os.path.join(CYCLE_ROOT, "session_state.json")
HIST_FILE = os.path.join(CYCLE_ROOT, "cycle_history.json")
MAN_FILE = os.path.join(CYCLE_ROOT, "active_cycle", "cycle_manifest.json")
REPORT_FILE = os.path.join(CYCLE_ROOT, "latest_cycle_report.json")
PROJ_FILE = os.path.join(CYCLE_ROOT, "project_state.json")
PROJ_ROOT = os.path.expanduser("~/Gemini/projects")


def _load_json(path, default):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def suggest_next_run(sess, last, man, pstate):
    failed = int(last.get("failed", 0)) if isinstance(last, dict) else 0
    goal = str((sess.get("goal") if isinstance(sess, dict) else "") or (man.get("goal") if isinstance(man, dict) else "") or "current cycle")
    proj = str(pstate.get("active_project") or "").strip() if isinstance(pstate, dict) else ""
    prefix = f"[{proj}] " if proj else ""
    if failed > 0:
        return f"{prefix}Fix failed stage(s) in '{goal}' then run /cycle rerun"
    return f"{prefix}Adapt stages with /plan <goal> -> 2, or run /cycle rerun to verify stability"


def generate_cycle_report():
    sess = _load_json(SESS_FILE, {})
    hist = _load_json(HIST_FILE, [])
    man = _load_json(MAN_FILE, {})
    pstate = _load_json(PROJ_FILE, {})
    last = sess.get("last_run") if isinstance(sess, dict) else {}
    if not isinstance(last, dict):
        last = {}
    stages = man.get("stages") if isinstance(man, dict) else []
    if not isinstance(stages, list):
        stages = []
    findings = []
    for st in stages:
        if isinstance(st, dict):
            findings.append({
                "id": str(st.get("id", "?")),
                "name": str(st.get("name", "")),
                "script": str(st.get("script", "")),
            })
    suggestion = suggest_next_run(sess, last, man, pstate)
    report = {
        "generated_at": int(time.time()),
        "project": str(pstate.get("active_project") or "none") if isinstance(pstate, dict) else "none",
        "project_path": str(pstate.get("active_path") or "none") if isinstance(pstate, dict) else "none",
        "goal": str((sess.get("goal") if isinstance(sess, dict) else "") or (man.get("goal") if isinstance(man, dict) else "")),
        "cycle_id": str(last.get("cycle_id") or (hist[-1].get("cycle_id") if isinstance(hist, list) and hist else "none")),
        "passed": int(last.get("passed", len(findings))),
        "total": int(last.get("total", len(findings))),
        "failed": int(last.get("failed", 0)),
        "findings": findings,
        "suggested_next_run": suggestion,
    }
    _save_json(REPORT_FILE, report)
    return report


def handle_project_cmd(raw_line):
    txt = (raw_line or "").strip()
    low = txt.lower()
    if low != "/project" and not low.startswith("/project "):
        return None
    parts = txt.split(None, 2)
    sub = parts[1].lower() if len(parts) >= 2 else "status"
    arg = parts[2].strip() if len(parts) >= 3 else ""
    os.makedirs(PROJ_ROOT, exist_ok=True)
    pstate = _load_json(PROJ_FILE, {"active_project": "", "active_path": ""})

    if sub == "status":
        return "\n".join([
            "[G21-PROJECT-STATUS]",
            f"  active_project: {pstate.get('active_project') or 'none'}",
            f"  active_path: {pstate.get('active_path') or 'none'}",
            f"  projects_root: {PROJ_ROOT}",
        ])

    if sub == "init":
        slug = "".join(c if (c.isalnum() or c in ("_", "-")) else "_" for c in (arg or "untitled_project")).strip("_") or "untitled_project"
        pdir = os.path.join(PROJ_ROOT, slug)
        os.makedirs(os.path.join(pdir, "src"), exist_ok=True)
        entry = os.path.join(pdir, "src", "main.py")
        if not os.path.exists(entry):
            with open(entry, "w", encoding="utf-8") as f:
                f.write(f"def main():\n    print('Project {slug} ready')\n\n\nif __name__ == '__main__':\n    main()\n")
        pstate = {"active_project": slug, "active_path": pdir}
        _save_json(PROJ_FILE, pstate)
        return f"[G21-PROJECT-INIT] name={slug} path={pdir}"

    if sub == "open":
        if not arg:
            return "[G21-PROJECT-USAGE] Usage: /project open <name_or_path>"
        cand = arg if os.path.isabs(arg) else os.path.join(PROJ_ROOT, arg)
        if os.path.isdir(cand):
            pname = os.path.basename(os.path.abspath(cand))
            pstate = {"active_project": pname, "active_path": os.path.abspath(cand)}
            _save_json(PROJ_FILE, pstate)
            return f"[G21-PROJECT-OPEN] name={pname} path={pstate['active_path']}"
        return f"[G21-PROJECT-MISSING] Directory not found: {cand}"

    return "[G21-PROJECT-USAGE] Usage: /project [status|init <name>|open <name_or_path>]"


def handle_pre_cmd(raw_line):
    txt = (raw_line or "").strip()
    low = txt.lower()
    if low == "/cycle report":
        rep = generate_cycle_report()
        return "\n".join([
            "[G21-CYCLE-REPORT]",
            f"  cycle_id: {rep.get('cycle_id')}",
            f"  project: {rep.get('project')}",
            f"  goal: {rep.get('goal')}",
            f"  result: {rep.get('passed')}/{rep.get('total')} (failed={rep.get('failed')})",
            f"  stages_recorded: {len(rep.get('findings') or [])}",
            f"  suggested_next_run: {rep.get('suggested_next_run')}",
            f"  report_path: {REPORT_FILE}",
        ])
    return handle_project_cmd(raw_line)
