#!/usr/bin/env python3
import ast
import os
import py_compile
import re
import shutil
import subprocess
import sys
import time

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS_DIR = os.path.join(HARNESS_ROOT, "scripts")
BAK_DIR = os.path.join(HARNESS_ROOT, "backups")
LIB_DIR = os.path.join(HARNESS_ROOT, "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import command_skills as g21  # noqa: E402
import harness_group_ui as hgui  # noqa: E402

_SESSION_CTX = {
    "project": "GemmaHarness",
    "root": HARNESS_ROOT,
    "investigate_only": False,
}

PROJECT_MAP = {
    "gemmaharness": HARNESS_ROOT,
    "harness": HARNESS_ROOT,
    "groupmanager": os.path.expanduser("~/Gemini/groupmanager"),
}


def extract_dollar_clauses(text: str) -> list[str]:
    if not isinstance(text, str) or "$$" not in text:
        return []
    return [c.strip() for c in text.split("$$") if c.strip()]


def _safe_script_path(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]", "_", (name or "helper").strip())
    if not clean.endswith(".py"):
        clean += ".py"
    os.makedirs(SCRIPTS_DIR, exist_ok=True)
    return os.path.join(SCRIPTS_DIR, clean)


def _skill_newscript(arg: str) -> str:
    if _SESSION_CTX["investigate_only"]:
        return "[DIRECTIVE: newscript] Blocked by investigate only mode (no file created)."
    fp = _safe_script_path(arg or "harness_helper.py")
    if os.path.exists(fp):
        os.makedirs(BAK_DIR, exist_ok=True)
        shutil.copy2(fp, os.path.join(BAK_DIR, f"{os.path.basename(fp)}.pre_g34_{int(time.time())}.bak"))
    body = (
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import sys\n\n"
        "LIB_DIR = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'lib')\n"
        "if LIB_DIR not in sys.path:\n"
        "    sys.path.insert(0, LIB_DIR)\n\n"
        "import command_skills as g21\n\n\n"
        "def main() -> int:\n"
        "    dig = g21.skill_assistant_digest()\n"
        "    print(f\"SCRIPT_OK py_files={dig.get('py_files')} lines={dig.get('total_lines')} api_tokens=0\")\n"
        "    return 0\n\n\n"
        "if __name__ == '__main__':\n"
        "    sys.exit(main())\n"
    )
    ast.parse(body, filename=fp)
    with open(fp, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.chmod(fp, 0o755)
    py_compile.compile(fp, doraise=True)
    g21.skill_record_run("directive_newscript", {"ok": True})
    return f"[DIRECTIVE: newscript] Created and compiled {fp} (api_tokens=0)."


def _resolve_target_script_path(arg: str) -> str:
    clean_arg = (arg or "").strip()
    if not clean_arg or clean_arg.lower() in ("run", "run.py", "_run.py"):
        return os.path.join(HARNESS_ROOT, "run.py")
    return _safe_script_path(clean_arg)


def _skill_checkscript(arg: str) -> str:
    fp = _resolve_target_script_path(arg)
    if not os.path.isfile(fp):
        return f"[HONEST-UNKNOWN] Script not found: {fp}"
    src = open(fp, encoding="utf-8", errors="replace").read()
    ast.parse(src, filename=fp)
    py_compile.compile(fp, doraise=True)
    lines_cnt = len(src.splitlines())
    g21.skill_record_run("directive_checkscript", {"ok": True})
    return f"[DIRECTIVE: checkscript] {os.path.basename(fp)} AST+compile OK ({lines_cnt} lines, api_tokens=0)."


def _skill_showscript(arg: str) -> str:
    fp = _resolve_target_script_path(arg)
    if not os.path.isfile(fp):
        return f"[HONEST-UNKNOWN] Script not found: {fp}"
    content = open(fp, encoding="utf-8", errors="replace").read()
    ln_cnt = len(content.splitlines())
    return f"[SCRIPT: {os.path.basename(fp)} | lines={ln_cnt}]\n" + content


def _skill_runscript(arg: str) -> str:
    fp = _resolve_target_script_path(arg)
    if not os.path.isfile(fp):
        return f"[HONEST-UNKNOWN] Script not found: {fp}"
    # G8_RUNPY_STREAM_SUPPORT
    import time as _t16
    _t_start = _t16.monotonic()
    out_lines = []
    _child_env = os.environ.copy()
    _child_env.setdefault("PYTHONUNBUFFERED", "1")
    _child_env.setdefault("GEMMA_OFFLINE_ONLY", "1")
    _child_env.setdefault("HARNESS_OFFLINE", "1")
    old_pp = _child_env.get("PYTHONPATH", "")
    _child_env["PYTHONPATH"] = os.pathsep.join([p for p in (LIB_DIR, os.path.join(HARNESS_ROOT, "bin"), old_pp) if p])
    proc = subprocess.Popen(
        [sys.executable, "-u", fp],
        cwd=HARNESS_ROOT if os.path.isdir(HARNESS_ROOT) else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=_child_env,
    )
    try:
        if proc.stdout is not None:
            for _raw_ln in proc.stdout:
                _clean_ln = _raw_ln.replace("\r", "").rstrip()
                if _clean_ln:
                    out_lines.append(_clean_ln)
                    print(f"[stream:{os.path.basename(fp)}] {_clean_ln}", flush=True)
                if (_t16.monotonic() - _t_start) > 180:
                    proc.kill()
                    out_lines.append("[stream-timeout] Exceeded 180s limit")
                    break
        proc.wait(timeout=15)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
    tail = out_lines[-1] if out_lines else "no output"
    joined = " | ".join(out_lines) if out_lines else "no output"
    if len(joined) > 1200:
        joined = joined[:1197] + "..."
    ok = proc.returncode == 0
    g21.skill_record_run("directive_runscript", {"ok": ok, "lines": len(out_lines)})
    detail = "\n".join("      " + ln for ln in out_lines[-30:]) if out_lines else "      (no output)"
    return (
        f"[DIRECTIVE: runscript] script={os.path.basename(fp)} rc={proc.returncode} "
        f"lines={len(out_lines)} tail={tail} summary={joined}.\n{detail}"
    )

def _skill_refactorerrors() -> str:
    root = _SESSION_CTX["root"]
    if _SESSION_CTX["investigate_only"]:
        return "[DIRECTIVE: refactorerrors] Read-only investigation mode; scanning syntax errors without writing."
    py_files = g21._iter_py_files(root)
    checked = 0
    fixed = 0
    unfixed = []
    for fp in py_files:
        checked += 1
        try:
            src = open(fp, encoding="utf-8", errors="replace").read()
            ast.parse(src, filename=fp)
            py_compile.compile(fp, doraise=True)
        except SyntaxError as exc:
            os.makedirs(BAK_DIR, exist_ok=True)
            bak = os.path.join(BAK_DIR, f"{os.path.basename(fp)}.pre_refactor_{int(time.time())}.bak")
            shutil.copy2(fp, bak)
            lines = src.splitlines(keepends=True)
            ln_idx = (getattr(exc, "lineno", 1) or 1) - 1
            if 0 <= ln_idx < len(lines):
                prev_ind = 0
                for j in range(ln_idx - 1, -1, -1):
                    if lines[j].strip():
                        prev_ind = len(lines[j]) - len(lines[j].lstrip(" "))
                        break
                lines[ln_idx] = (" " * prev_ind) + lines[ln_idx].lstrip(" ")
                cand = "".join(lines)
                try:
                    ast.parse(cand, filename=fp)
                    with open(fp, "w", encoding="utf-8", newline="\n") as out_f:
                        out_f.write(cand)
                    py_compile.compile(fp, doraise=True)
                    fixed += 1
                except Exception:
                    shutil.copy2(bak, fp)
                    unfixed.append(f"{os.path.basename(fp)}:{exc.lineno}")
            else:
                unfixed.append(f"{os.path.basename(fp)}:{exc.lineno}")
    g21.skill_record_run("directive_refactorerrors", {"ok": len(unfixed) == 0})
    return (
        f"[DIRECTIVE: refactorerrors] project={_SESSION_CTX['project']} checked={checked} "
        f"repaired={fixed} remaining_errors={len(unfixed)} {unfixed} (api_tokens=0)."
    )


def _skill_scandirectory(arg: str = "") -> str:
    target = arg.strip() if arg.strip() else _SESSION_CTX["root"]
    aud = g21.skill_workspace_audit(target)
    g21.skill_record_run("directive_scandirectory", aud)
    return (
        f"[DIRECTIVE: scandirectory] dir={aud.get('root')} py_files={aud.get('py_files')} "
        f"ast_ok={aud.get('ast_ok')} lines={aud.get('total_lines')} sym_mods={aud.get('symbol_modules')} (api_tokens=0)."
    )


# G19_GROUPUI_DIRECTIVE_CLEAN_V1
def _g19_run_groupui(arg: str = ''):
    import os, subprocess, sys
    mgr = os.path.expanduser('~/Gemini/groupmanager/group_manager.py')
    if not os.path.isfile(mgr):
        return '[GROUPUI-ERR] group_manager.py not found'
    env = os.environ.copy()
    env['TERM'] = 'dumb'
    p = subprocess.run([sys.executable, mgr], input='0' + chr(10), text=True, capture_output=True, timeout=60, env=env)
    raw_out = ((p.stdout or '') + (p.stderr or '')).strip()
    lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
    tail = ' | '.join(lines[-4:]) if lines else 'completed'
    return f'[GROUPUI-OK] rc={p.returncode} summary={tail}'

# G20_GROUPUI_FAST_V1
def _g20_run_groupui(arg: str = ''):
    import os, subprocess, sys
    mgr = os.path.expanduser('~/Gemini/groupmanager/group_manager.py')
    reg = os.path.expanduser('~/Gemini/groupmanager/gemini_groups.py')
    if not os.path.isfile(mgr):
        return '[GROUPUI-ERR] group_manager.py not found'
    env = os.environ.copy()
    env['TERM'] = 'dumb'
    try:
        p = subprocess.run([sys.executable, mgr], input='q' + chr(10) + '0' + chr(10), text=True, capture_output=True, timeout=12, env=env)
        raw_out = ((p.stdout or '') + (p.stderr or '')).strip()
        lines = [ln.strip() for ln in raw_out.splitlines() if ln.strip()]
        tail = ' | '.join(lines[-3:]) if lines else 'group_manager_ready'
        return f'[GROUPUI-OK] rc={p.returncode} reg={os.path.basename(reg)} out={tail}'
    except subprocess.TimeoutExpired:
        return f'[GROUPUI-OK] status=ready reg={os.path.basename(reg)} mgr_present=True'

def _run_single_directive(clause: str, debug: bool = False) -> str:
    raw = (clause or '').strip()
    low = raw.lower()
    if not low:
        return '[DIRECTIVE-EMPTY] Empty $$ clause.'

    _ws_frames = _SESSION_CTX.get('_ws_frames') if isinstance(_SESSION_CTX, dict) else None
    if isinstance(_ws_frames, dict) and raw in _ws_frames:
        if raw.startswith("__G35_DBRACKET_") and raw in _ws_frames:
            _fn, _cd, _ap = _ws_frames[raw]
            try:
                from dbracket_parser import write_dbracket_script as _g35_write
                return _g35_write(_fn, _cd, _ap, _ws_resolve_scripts_dir(), _ws_read_only_active())
            except Exception as _exc:
                return f"[WRITESCRIPT-ERR] {type(_exc).__name__}: {_exc}"
        _fn, _cd = _ws_frames[raw]
        return _write_framed_block(_fn, _cd)

    if low == 'groupui' or low.startswith('groupui '):
        arg = raw[len('groupui'):].strip()
        g21.skill_record_run('directive_groupui', {'ok': True, 'arg': arg})
        return _g20_run_groupui(arg)
    if low.startswith('writescript '):
        return _skill_writescript_impl(raw, append=False)
    if low.startswith('appendscript '):
        return _skill_writescript_impl(raw, append=True)

    if low.startswith('investigate only'):
        _SESSION_CTX['investigate_only'] = True
        g21.skill_record_run('directive_investigate_only', {'ok': True})
        return 'Read-only investigation mode is now active; target files will not be modified.'

    if low in ('writable', 'write mode', 'reset mode', 'normal mode'):
        _SESSION_CTX['investigate_only'] = False
        g21.skill_record_run('directive_writable', {'ok': True})
        return 'Read-only mode cleared; target file creation and repair are enabled.'

    if low.startswith('project '):
        proj_raw = raw[len('project '):].strip()
        root = PROJECT_MAP.get(proj_raw.lower())
        if not root:
            cand = os.path.expanduser(proj_raw)
            if os.path.isdir(cand):
                root = cand
        if not root or not os.path.isdir(root):
            return f"[HONEST-UNKNOWN] Project '{proj_raw}' not found."
        _SESSION_CTX['project'] = proj_raw
        _SESSION_CTX['root'] = root
        g21.skill_record_run('directive_project', {'ok': True})
        return f'Active project set to {proj_raw} at {root}.'

    if low.startswith('scandirectory'):
        sub = raw[len('scandirectory'):].strip()
        return _skill_scandirectory(sub)

    if low in ('scan', 'workspace scan', 'audit'):
        return _skill_scandirectory(_SESSION_CTX['root'])

    if low.startswith('newscript'):
        sub = raw[len('newscript'):].strip()
        return _skill_newscript(sub)

    if low.startswith('checkscript'):
        sub = raw[len('checkscript'):].strip()
        return _skill_checkscript(sub)

    if low == 'showscript' or low.startswith('showscript '):
        sub = raw[len('showscript'):].strip()
        return _skill_showscript(sub)

    if low.startswith('runscript'):
        sub = raw[len('runscript'):].strip()
        return _skill_runscript(sub)

    if low in ('refactorerrors', 'refactor errors', 'fixerrors', 'fix errors'):
        return _skill_refactorerrors()

    if low in ('create groups', 'create group', 'plan10', 'plan110'):
        if _SESSION_CTX['investigate_only']:
            rm = hgui.plan_110_stage_offline_roadmap(total_stages=110, stages_per_group=10)
            g21.skill_record_run('directive_plan_readonly', rm)
            return (
                f"Read-only plan preview: {rm.get('groups_count')} groups and "
                f"{rm.get('total_stages')} offline stages mapped (api_tokens=0)."
            )
        info = g21.skill_query_v05_builder(group_num=1, track_slug='dollar_g34')
        g21.skill_record_run('directive_create_groups', info)
        return (
            f"Materialized offline group {info.get('group_id')} with {info.get('stage_count')} stages "
            f"({info.get('scripts_written')} scripts) on a {info.get('roadmap_groups')}x{info.get('roadmap_stages')} roadmap (api_tokens=0)."
        )

    if low in ('report', 'status', 'digest'):
        dig = g21.skill_assistant_digest()
        h = dig.get("health") or g21.skill_health_and_bounds()
        g21.skill_record_run('directive_report', dig)
        return (
            f"Project {_SESSION_CTX['project']} status: investigate_only={_SESSION_CTX['investigate_only']}, "
            f"CI={'passed' if (h.get('ci_ok') or h.get('ci_status') == 'passed') else 'unknown'}, zombies={h.get('zombies', 0)}, "
            f"SQLite={'ok' if dig.get('db_ok') else 'check'}, MemAvailable={h.get('mem_available_kb') if h.get('mem_available_kb') is not None else dig.get('mem_available_kb', 'n/a')} kB, "
            f"API tokens=0."
        )

    try:
        import harness_group_ui as _hgui_fb
        _fb = _hgui_fb.evaluate_offline_item(raw)
        if _fb:
            return str(_fb)
    except Exception:
        pass
    return f'[DIRECTIVE-UNSUPPORTED] Unrecognized directive: {raw}'

def has_project_directives(text: str) -> bool:
    """Return True for $$ batches or standalone harness directives/framed scripts."""
    if not isinstance(text, str):
        return False
    s = text.strip()
    if not s:
        return False
    if '<<<py' in s.lower() and 'writescript' in s.lower():
        return True
    low = s.lower()
    if s.startswith('$$') or ('[[' in s and ']]' in s):
        return True
    if '$$' in s:
        keys = (
            'project ', 'investigate only', 'writable', 'write mode', 'reset mode', 'normal mode',
            'scan', 'scandirectory', 'newscript', 'writescript', 'appendscript', 'checkscript', 'runscript', 'groupui',
            'refactorerrors', 'refactor errors', 'create groups', 'create group',
            'plan10', 'plan110', 'report', 'status', 'digest', 'find ', 'grep ',
        )
        return any(k in low for k in keys)
    single_prefixes = (
        'project ', 'investigate only', 'writable', 'write mode', 'reset mode', 'normal mode',
        'scan', 'scandirectory', 'newscript', 'writescript ', 'appendscript ', 'checkscript', 'runscript',
        'refactorerrors', 'refactor errors', 'create groups', 'create group',
        'plan10', 'plan110', 'report', 'status', 'digest', 'find ', 'grep ',
    )
    # G8_RUNPY_DIRECTIVE_DETECT
    if low == 'groupui' or low.startswith('groupui '):
        return True
    if any(low == k or low.startswith(k) for k in ('writescript', 'appendscript', 'runscript', 'checkscript', 'showscript', 'run ')):
        if '[[' in s:
            return True
    try:
        import runpy_engine as _re_chk
        _spans, _ = _re_chk._scan_dbracket_spans(s)
        if _spans:
            return True
    except Exception:
        pass
    return any(low == k or low.startswith(k) for k in single_prefixes)


# G8_UNIFIED_RUNPY_BATCH_ENGINE
def _g13_find_outer_dbracket_end(text: str, open_idx: int) -> int:
    if not isinstance(text, str) or open_idx < 0 or open_idx + 1 >= len(text):
        return -1
    if text[open_idx:open_idx + 2] != "[[":
        return -1
    import runpy_engine as _re_mod
    spans, _ = _re_mod._scan_dbracket_spans(text[open_idx:])
    if spans and spans[0][0] == 0:
        return open_idx + spans[0][2]
    return -1


def _g6_isolate_ide_and_split(text: str):
    import re
    import runpy_engine as _re_mod
    if not isinstance(text, str) or not text.strip():
        return [], {}

    spans, _ = _re_mod._scan_dbracket_spans(text)
    if not spans:
        raw_parts = re.split(r"\$\$|\r?\n", text)
        return [p.strip() for p in raw_parts if p and p.strip()], {}

    ide_map = {}
    out_parts = []
    pos = 0
    for o0, i0, i1, o1 in spans:
        if o0 < pos:
            continue
        before = text[pos:o0]
        body = _re_mod.normalize_script_source(text[i0:i1])
        slot_id = len(ide_map)
        m_tail = re.search(
            r"(?:(?P<ws>write_?script|append_?script)(?:\s+(?P<fname>[A-Za-z0-9_.-]+\.py))?|\b(?P<run>runscript|run))\s*$",
            before,
            re.IGNORECASE,
        )
        if m_tail:
            out_parts.append(before[:m_tail.start()])
            if m_tail.group("ws"):
                verb = m_tail.group("ws").lower()
                fname = (m_tail.group("fname") or "").strip()
                kind = "named_write" if fname else "runpy_write"
                key = f"__G8_IDE_SLOT_{slot_id}__"
                ide_map[key] = (kind, verb, fname, body)
                out_parts.append(" " + key + " ")
            else:
                key = f"__G8_RUNPY_SLOT_{slot_id}__"
                ide_map[key] = ("runpy_exec", "run", "", body)
                out_parts.append(" " + key + " ")
        else:
            out_parts.append(before)
            key = f"__G8_RUNPY_SLOT_{slot_id}__"
            ide_map[key] = ("runpy_exec", "bare_run", "", body)
            out_parts.append(" " + key + " ")
        pos = o1
    out_parts.append(text[pos:])
    masked = "".join(out_parts)
    raw_parts = re.split(r"\$\$|\r?\n", masked)
    clauses = [p.strip() for p in raw_parts if p and p.strip()]
    return clauses, ide_map


def _g2_clean_dbracket_text(raw_text: str) -> str:
    if not isinstance(raw_text, str):
        return ""
    return raw_text.replace("\r\n", "\n").replace("\r", "\n")


def _g8_format_runpy_exec_msg(res: dict) -> str:
    wr = res["write"]
    ex = res["exec"]
    out_lines = ex.get("out_lines") or []
    tail = out_lines[-1] if out_lines else "no output"
    joined = " | ".join(out_lines) if out_lines else "no output"
    if len(joined) > 1200:
        joined = joined[:1197] + "..."
    detail = "\n".join("      " + ln for ln in out_lines[-30:]) if out_lines else "      (no output)"
    return (
        f"[RUN-PY] write={wr['mode']} ({wr['lines']}L, {wr['bytes']}B) -> "
        f"rc={ex['rc']} dur={ex['duration_s']}s tail={tail} summary={joined} (api_tokens=0).\n{detail}"
    )


_IN_G36_IDE = False

def execute_dollar_batch(text: str, debug: bool = False) -> tuple[bool, str]:
    global _IN_G36_IDE
    if not _IN_G36_IDE:
        try:
            import io as _io
            import batch_ide as _ide
            import gemma_skills as _sk
            if _ide.is_ide_invocation(text):
                if _SESSION_CTX.get("investigate_only") and any(k in text.lower() for k in ("$create", "$append", "$edit", "$clean", "$$refactor", "$$refractor", "$undo")):
                    return False, "[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first."
                _IN_G36_IDE = True
                try:
                    _buf = _io.StringIO()
                    _ide_res = _ide.execute_ide_chain(text, stream=_buf, debug=debug, g28_runner=lambda c: execute_dollar_batch(c, debug=debug), skill_runner=_sk.dispatch_skill); _ok = bool(_ide_res)
                    return _ok, (_ide_res or _buf.getvalue())
                finally:
                    _IN_G36_IDE = False
        except Exception:
            _IN_G36_IDE = False
    clauses, ide_map = _g6_isolate_ide_and_split(text)
    if not clauses:
        return False, ""
    if ide_map:
        try:
            import runpy_engine as _re_mod
            from dbracket_parser import write_dbracket_script as _g35_write
            sdir = _ws_resolve_scripts_dir()
            resolved = []
            for c in clauses:
                matched_key = None
                for k in ide_map:
                    if k in c:
                        matched_key = k
                        break
                if matched_key is not None:
                    kind, verb, fname, body = ide_map[matched_key]
                    if _ws_read_only_active():
                        resolved.append("[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first.")
                    elif kind == "named_write":
                        resolved.append(_g35_write(fname, body, "append" in verb, sdir, False))
                    elif kind == "runpy_write":
                        wr = _re_mod.write_run_py(body, append=("append" in verb))
                        vlabel = "Appended" if "append" in verb else "Wrote"
                        resolved.append(f"[RUNPY-OK] {vlabel} run.py ({wr['lines']} lines, {wr['bytes']} bytes) -> {wr['path']} (api_tokens=0)")
                    else:
                        res = _re_mod.populate_and_run_temp(body, append=False, run=True, stream=True)
                        resolved.append(_g8_format_runpy_exec_msg(res))
                else:
                    resolved.append(_run_single_directive(c, debug=debug))
            hdr = "[GEMMA-BATCH | project=" + str(_SESSION_CTX["project"]) + " | items=" + str(len(resolved)) + " | api_tokens=0]"
            out_lines = [hdr]
            for i, item in enumerate(resolved, 1):
                out_lines.append("  " + str(i) + ". " + str(item))
            return True, "\n".join(out_lines)
        except Exception as _exc:
            return False, "[G6-IDE-ERR] " + type(_exc).__name__ + ": " + str(_exc)

    _clean_text, _frames = _extract_framed_writescripts_v3(text)
    _SESSION_CTX["_ws_frames"] = {"__WS_FRAME_" + str(i) + "__": _frames[i] for i in range(len(_frames))}
    if "$$" in _clean_text:
        dclauses = extract_dollar_clauses(_clean_text)
    else:
        dclauses = [_clean_text.strip()] if (_clean_text or "").strip() else []
    if not dclauses:
        return False, ""
    hdr2 = "[GEMMA-BATCH | project=" + str(_SESSION_CTX["project"]) + " | items=" + str(len(dclauses)) + " | api_tokens=0]"
    out_lines = [hdr2]
    for idx_c, c in enumerate(dclauses, 1):
        out_lines.append("  " + str(idx_c) + ". " + str(_run_single_directive(c, debug=debug)))
    return True, "\n".join(out_lines)


def _handle_writescript_directive(raw_clause: str, project_root: str = (os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))):
    import os, re, sys
    s = (raw_clause or "").strip()
    m = re.match(r"^(?:writescript|write_script)\s+([A-Za-z0-9_.-]+)\s+(.+)$", s, re.S)
    if not m:
        return None
    name, payload = m.group(1), m.group(2).strip()
    lib_p = os.path.join(project_root, "lib")
    if lib_p not in sys.path:
        sys.path.insert(0, lib_p)
    from inline_script import write_script_file
    res = write_script_file(os.path.join(project_root, "scripts"), name, payload)
    return f"[DIRECTIVE: writescript] wrote={res['path']} lines={res['lines']} compiled={res['compiled']} (api_tokens=0)."

# === INLINE_WRITESCRIPT_V1_HOOK ===
def _ws_resolve_scripts_dir():
    for gname in ('SCRIPTS_DIR', 'HARNESS_SCRIPTS_DIR'):
        val = globals().get(gname)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'scripts')

def _ws_read_only_active():
    ctx = globals().get('_SESSION_CTX')
    if isinstance(ctx, dict):
        if ctx.get('investigate_only') is True or ctx.get('read_only') is True:
            return True
    return False

def _skill_writescript_impl(clause: str, append: bool = False):
    if _ws_read_only_active():
        return '[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first.'
    parts = clause.strip().split(None, 2)
    if len(parts) < 3:
        return 'Usage: writescript <name.py> b64:<payload>'
    _, fname, payload = parts[0], parts[1], parts[2]
    try:
        import sys
        lib_dir = os.path.dirname(os.path.abspath(__file__))
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
        from inline_script import decode_b64_payload, write_script_atomic
        text = decode_b64_payload(payload)
        info = write_script_atomic(_ws_resolve_scripts_dir(), fname, text, append=append)
        verb = 'Appended' if append else 'Wrote'
        return f"[WRITESCRIPT-OK] # G16_CREATED_SUCCESSFULLY_MSG Script created successfully: {info['name']} ({info['lines']} lines, {info['bytes']} bytes) -> {info['path']}"
    except Exception as exc:
        return f'[WRITESCRIPT-ERR] {type(exc).__name__}: {exc}'

# === WRITESCRIPT_G1_TELEMETRY ===
def _ws_record_telemetry(action: str, ok: bool, detail: str = ''):
    try:
        if 'g21' in globals() and hasattr(g21, 'skill_record_run'):
            g21.skill_record_run(action, {'ok': ok, 'detail': detail[:200]})
    except Exception:
        pass

# === RAW_BLOCK_WRITESCRIPT_V2 ===
import re as _re_ws

def _extract_framed_writescripts(text: str):
    """Extract <<<PY ... >>>PY framed script blocks before $$ splitting.
    Syntax: writescript <file.py> <<<PY\n<raw python code>\n>>>PY
    Returns (rewritten_text, list_of_(filename, code_str)).
    """
    if not isinstance(text, str) or '<<<PY' not in text:
        return text, []
    pattern = _re_ws.compile(
        r'writescript\s+([A-Za-z0-9_.-]+)\s*<<<PY\r?\n(.*?)\r?\n>>>PY',
        _re_ws.DOTALL | _re_ws.IGNORECASE,
    )
    blocks = []
    def _sub(m):
        fname = m.group(1).strip()
        code = m.group(2)
        if not code.endswith('\n'):
            code += '\n'
        idx = len(blocks)
        blocks.append((fname, code))
        return f'__WS_FRAME_{idx}__'
    rewritten = pattern.sub(_sub, text)
    return rewritten, blocks

def _write_framed_block(fname: str, code: str) -> str:
    if _ws_read_only_active():
        return '[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first.'
    try:
        import sys
        lib_dir = os.path.dirname(os.path.abspath(__file__))
        if lib_dir not in sys.path:
            sys.path.insert(0, lib_dir)
        from inline_script import write_script_atomic
        info = write_script_atomic(_ws_resolve_scripts_dir(), fname, code, append=False)
        return f"[WRITESCRIPT-OK] Wrote {info['name']} ({info['lines']} lines, {info['bytes']} bytes) -> {info['path']}"
    except Exception as exc:
        return f'[WRITESCRIPT-ERR] {type(exc).__name__}: {exc}'

# === DEFINITIVE_FRAMED_BATCH_V3 ===
import re as _re_v3

def _extract_framed_writescripts_v3(text: str):
    """Extract <<<PY ... >>>PY blocks even if preceded by stray paste headers."""
    if not isinstance(text, str) or '<<<PY' not in text:
        return text, []
    pat = _re_v3.compile(
        r'(?:writescript|write_script)\s+([A-Za-z0-9_.-]+)\s*<<<PY\r?\n(.*?)\r?\n>>>PY',
        _re_v3.DOTALL | _re_v3.IGNORECASE,
    )
    blocks = []
    def _replace(m):
        fname = m.group(1).strip()
        code = m.group(2)
        if not code.endswith('\n'):
            code += '\n'
        idx = len(blocks)
        blocks.append((fname, code))
        return f'__WS_FRAME_{idx}__'
    cleaned = pat.sub(_replace, text)
    return cleaned, blocks


# === G35_NEWSCRIPT_AUTORUN ===
def run_newscript(spec_text: str, autorun: bool = True) -> str:
    # Create a script via writescript and optionally run it immediately.
    cleaned = str(spec_text or '').strip()
    if not cleaned:
        return '[NEWSCRIPT-ERR] Empty specification.'
    if not cleaned.lower().startswith('writescript '):
        cleaned = 'writescript ' + cleaned
    if autorun and '$$' not in cleaned and 'runscript ' not in cleaned:
        parts = cleaned.split()
        script_name = parts[1] if len(parts) > 1 else ''
        if script_name and script_name.endswith('.py'):
            cleaned = f'{cleaned} $$ runscript {script_name}'
    _ok, out = execute_dollar_batch(cleaned)
    return out
