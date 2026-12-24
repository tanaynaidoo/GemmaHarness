#!/usr/bin/env python3
# Live $$ Batch Runner & Unix-Hybrid IDE for GemmaHarness / Gemini CLI.
import ast
import json
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

import thinking_ui as th
import ui_settings as st

IDE_VERBS = {
    "$create", "$run", "$check", "$show", "$append", "$edit", "$clean",
    "$ls", "$tree", "$grep", "$find", "$diff", "$snapshot", "$undo",
    "$bench", "$fixtrace", "$deps", "$tail", "$env"}

_STATE = {
    "last_file": "",
    "batch_num": 0,
    "snapshots": {},
}

_BLOCK_RE = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)


HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS_DIR = os.path.join(HARNESS_ROOT, "scripts")
_LIB_DIR = os.path.join(HARNESS_ROOT, "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)


def _scripts_root():
    os.makedirs(SCRIPTS_DIR, exist_ok=True)
    return SCRIPTS_DIR


def _default_search_root():
    cwd = os.getcwd()
    if os.path.abspath(cwd) == os.path.abspath(os.path.expanduser("~")) and os.path.isdir(HARNESS_ROOT):
        return HARNESS_ROOT
    return cwd


def _decode_inline_payload(code, pos):
    if code is not None:
        return code, pos
    new_pos = []
    decoded = None
    for tok in pos:
        if decoded is None and tok.startswith("b64:"):
            raw_b64 = "".join(tok[4:].split())
            decoded = base64.b64decode(raw_b64).decode("utf-8", errors="replace")
        else:
            new_pos.append(tok)
    return decoded, new_pos


def _norm_path(tok, cfg=None):
    cwd = os.getcwd()
    raw = (tok or "").strip()
    if raw == "$last":
        if _STATE.get("last_file"):
            return _STATE["last_file"]
        raise ValueError("No $last script yet. Create or run a script with :filename first.")
    dir_map = {
        "scripts": _scripts_root(), "./scripts": _scripts_root(), ":scripts": _scripts_root(),
        "lib": os.path.join(HARNESS_ROOT, "lib"), ":lib": os.path.join(HARNESS_ROOT, "lib"),
        "bin": os.path.join(HARNESS_ROOT, "bin"), ":bin": os.path.join(HARNESS_ROOT, "bin"),
        "data": os.path.join(HARNESS_ROOT, "data"), ":data": os.path.join(HARNESS_ROOT, "data"),
        ":root": HARNESS_ROOT,
    }
    if raw in dir_map:
        return dir_map[raw]
    if raw.startswith(":"):
        name = st.resolve_target_name(raw, cfg)
        return os.path.join(_scripts_root(), name) if not os.path.isabs(name) else name
    if raw.startswith("new:"):
        name = st.resolve_target_name(raw, cfg)
        return os.path.join(_scripts_root(), name)
    return os.path.join(cwd, raw) if not os.path.isabs(raw) else raw


def _save_snapshot(path, write_backup=False):
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            data = fh.read()
        _STATE["snapshots"][path] = data
        try:
            snap_dir = os.path.join(_scripts_root(), "snapshots")
            os.makedirs(snap_dir, exist_ok=True)
            with open(os.path.join(snap_dir, os.path.basename(path) + ".snap"), "w", encoding="utf-8") as sfh:
                sfh.write(data)
            if write_backup:
                bak_dir = os.path.join(_scripts_root(), "backups")
                os.makedirs(bak_dir, exist_ok=True)
                stamp = time.strftime("%Y%m%d_%H%M%S")
                with open(os.path.join(bak_dir, f"{os.path.basename(path)}.{stamp}.bak"), "w", encoding="utf-8") as bfh:
                    bfh.write(data)
        except Exception:
            pass


def is_ide_invocation(line: str) -> bool:
    s = (line or "").strip()
    if not s:
        return False
    if s.startswith("$$"):
        return True
    if not s.startswith("$"):
        return False
    tok = s.split(None, 1)[0].lower()
    verbs = {v.lower() if v.startswith("$") else "$" + v.lower() for v in globals().get("IDE_VERBS", ())}
    verbs |= {
        "$check", "$create", "$edit", "$snapshot", "$restore",
        "$diff", "$deps", "$run", "$clean", "$ls", "$find", "$grep", "$cat",
        "$head", "$tail", "$test", "$lint", "$ast", "$tree", "$undo", "$redo",
        "$help", "$clear", "$status", "$history"
    }
    return tok in verbs




def _split_chain(line: str) -> list[str]:
    verbs = {v.lstrip("$").lower() for v in globals().get("IDE_VERBS", ())} | {
        "check", "create", "edit", "snapshot", "restore", "diff", "deps",
        "run", "clean", "ls", "find", "grep", "cat", "head", "tail", "test", "lint", "ast", "tree", "undo", "redo", "help", "clear", "status", "history"
    }
    s = line.strip()
    if not s: return []
    parts, cur, in_sq, in_dq, br, i, n = [], [], False, False, 0, 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and (in_sq or in_dq) and i + 1 < n: cur.append(s[i:i + 2]); i += 2; continue
        if ch == "'" and not in_dq and br == 0: in_sq = not in_sq; cur.append(ch); i += 1; continue
        if ch == '"' and not in_sq and br == 0: in_dq = not in_dq; cur.append(ch); i += 1; continue
        if not in_sq and not in_dq:
            if s[i:i + 2] == "[[": br += 1; cur.append("[["); i += 2; continue
            if s[i:i + 2] == "]]" and br > 0: br -= 1; cur.append("]]"); i += 2; continue
            if br == 0 and (i == 0 or s[i - 1].isspace()):
                if s[i:i + 2] == "$$":
                    seg = "".join(cur).strip()
                    if seg: parts.append(seg)
                    cur = []; i += 2; continue
                if ch == "$" and s[i:i + 2] != "$$":
                    m = re.match(r"^\$([A-Za-z_][A-Za-z0-9_-]*)(?=\s|$)", s[i:])
                    if m and m.group(1).lower() in verbs:
                        seg = "".join(cur).strip()
                        if seg: parts.append(seg)
                        cur = ["$"]; i += 1; continue
        cur.append(ch); i += 1
    tail = "".join(cur).strip()
    if tail: parts.append(tail)
    return parts



def _extract_block_and_rest(cmd_str):
    m = _BLOCK_RE.search(cmd_str)
    if not m:
        return None, cmd_str
    code = m.group(1)
    if code.startswith("\n"):
        code = code[1:]
    rest = (cmd_str[:m.start()] + " " + cmd_str[m.end():]).strip()
    return code, rest


def _parse_flags_and_args(tokens):
    flags = set()
    opts = {}
    pos = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("-n", "-t") and i + 1 < len(tokens):
            flags.add(t)
            opts[t] = tokens[i + 1]
            i += 2
            continue
        if t.startswith("-") and len(t) > 1 and not t.startswith("--"):
            for ch in t[1:]:
                flags.add("-" + ch)
            i += 1
            continue
        pos.append(t)
        i += 1
    return flags, opts, pos


def check_syntax_file(path):
    if not os.path.isfile(path):
        return False, "File not found: %s" % path
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        try:
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            ast.parse(src, filename=path)
            r = subprocess.run(
                [sys.executable, "-m", "py_compile", path],
                capture_output=True, text=True, timeout=10
            )
            if r.returncode != 0:
                return False, (r.stderr or r.stdout).strip()
            return True, "Python AST + py_compile OK"
        except SyntaxError as e:
            return False, "SyntaxError line %s: %s" % (e.lineno, e.msg)
    elif ext == ".sh":
        r = subprocess.run(["bash", "-n", path], capture_output=True, text=True, timeout=10)
        return (r.returncode == 0), (r.stderr.strip() or "bash -n OK")
    elif ext in (".js", ".mjs"):
        if shutil.which("node"):
            r = subprocess.run(["node", "--check", path], capture_output=True, text=True, timeout=10)
            return (r.returncode == 0), (r.stderr.strip() or "node --check OK")
        return True, "No node binary; skipped"
    return True, "Static file OK (%s)" % (ext or "text")


def run_script_file(path, timeout_s=None):
    # P5_B10_TIMEOUT: configurable via GHARNESS_SCRIPT_TIMEOUT (default 60s)
    if timeout_s is None:
        try:
            timeout_s = max(15, int(os.environ.get("GHARNESS_SCRIPT_TIMEOUT", "60")))
        except Exception:
            timeout_s = 60
    if not os.path.isfile(path):
        return 1, "", "File not found: %s" % path, 0
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        cmd = [sys.executable, "-u", path]
    elif ext == ".sh":
        cmd = ["bash", path]
    elif ext in (".js", ".mjs") and shutil.which("node"):
        cmd = ["node", path]
    else:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return 0, fh.read(), "", 1
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        dur_ms = max(1, int((time.monotonic() - t0) * 1000))
        return r.returncode, r.stdout, r.stderr, dur_ms
    except subprocess.TimeoutExpired:
        dur_ms = max(1, int((time.monotonic() - t0) * 1000))
        return 124, "", "Timed out after %ss" % timeout_s, dur_ms


def _g0m_step_header(stage_idx, verb_label, detail="", detail_color="green", width=76, stream=None):
    spans = [("%d. " % stage_idx, "d_blue"), ("[%s]" % verb_label, "orange")]
    if detail:
        spans.append((" " + str(detail), detail_color))
    lines = []
    for sl in th.wrap_spans(spans, width):
        lines.append(th.render_spans(sl, stream).rstrip())
    return "\n".join(lines)

def _g0m_card_with_header(stage_idx, verb_label, target_label, title, rows, width=76, footer=None, stream=None):
    hdr = _g0m_step_header(stage_idx, verb_label, target_label, "white", width=width, stream=stream)
    card = th.box_card(title, rows, width=width, footer=footer, prefix_badge="   ", stream=stream)
    card_lines = [ln.rstrip() for ln in card.splitlines()]
    return hdr + "\n" + "\n".join(card_lines)


def _render_run_card(path, rc, stdout, stderr, dur_ms, quiet=False, width=76, prefix_badge=None, stream=None):
    name = os.path.basename(path)
    out_lines = [ln for ln in (stdout or "").splitlines()]
    err_lines = [ln for ln in (stderr or "").splitlines()]
    if quiet:
        status = "PASS" if rc == 0 else "FAIL"
        ck = "green" if rc == 0 else "red"
        return (
            (prefix_badge or "")
            + th.style("[", "d_gray", stream)
            + th.style(status, ck, stream)
            + th.style("]", "d_gray", stream)
            + " "
            + th.style(name, "orange", stream)
            + " "
            + th.style("rc=%d" % rc, ck, stream)
            + " "
            + th.style("%dms" % dur_ms, "l_blue", stream)
            + " "
            + th.style("lines=%d" % len(out_lines), "l_gray", stream)
        )
    rows = []
    max_out = 40
    for ln in out_lines[:max_out]:
        rows.append([(ln, "green")])
    for ln in err_lines[:20]:
        rows.append([(ln, "red")])
    if not rows:
        rows.append([("(no stdout)", "d_gray")])
    lines_lbl = " lines=%d/%d (truncated)" % (max_out, len(out_lines)) if len(out_lines) > max_out else " lines=%d" % len(out_lines)
    footer = [
        ("EXIT ", "d_gray"),
        ("rc=%d" % rc, "green" if rc == 0 else "red"),
        (" dur=", "d_gray"),
        ("%dms" % dur_ms, "l_blue"),
        (lines_lbl, "gold" if len(out_lines) > max_out else "d_gray"),
    ]
    return th.box_card("RUN %s" % name, rows, width=width, footer=footer, prefix_badge=prefix_badge, stream=stream)


def _exec_single_step(seg, cfg, stage_idx=1, width=76, bar=None, stream=None):
    badge = th.style("%d. " % stage_idx, "d_blue", stream)
    if seg.lower().startswith("$$refactorcode") or seg.lower().startswith("$$refractorcode"):
        import gemma_skills as skills
        return badge + skills.handle_refactor_command(seg, width=width, stream=stream)

    code, rest = _extract_block_and_rest(seg)
    try:
        tokens = shlex.split(rest)
    except ValueError:
        tokens = rest.split()
    if not tokens:
        return badge + th.style("Empty IDE step.", "red", stream)

    verb = tokens[0].lower()
    if verb not in IDE_VERBS:
        return badge + th.style("Unknown IDE verb '%s'. Type /help$$." % verb, "red", stream)

    flags, opts, pos = _parse_flags_and_args(tokens[1:])
    quiet = ("-q" in flags) or bool(cfg.get("compact_cards", False))
    timeout_s = max(15, int(os.environ.get("GHARNESS_SCRIPT_TIMEOUT", "60")))
    if "-t" in opts:
        try:
            timeout_s = max(1, int(opts["-t"]))
        except ValueError:
            pass

    try:
        if verb == "$create":
            target = _norm_path(pos[0] if pos else "new:script", cfg)
            if "-b" in flags and os.path.isfile(target):
                _save_snapshot(target)
                with open(target + ".bak", "w", encoding="utf-8") as bfh:
                    bfh.write(_STATE["snapshots"][target])
            elif os.path.isfile(target):
                _save_snapshot(target)
            dec_code, pos_clean = _decode_inline_payload(code, pos[1:] if len(pos) > 1 else [])
            body = dec_code if dec_code is not None else ""
            if body and not body.endswith("\n"):
                body += "\n"
            mode = "a" if ("-a" in flags and os.path.isfile(target)) else "w"
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            with open(target, mode, encoding="utf-8") as fh:
                fh.write(body)
            _STATE["last_file"] = target
            out_parts = []
            if "-c" in flags or cfg.get("auto_check", True):
                ok, msg = check_syntax_file(target)
                if not ok:
                    return badge + th.style("[$create] Syntax check FAILED: %s" % msg, "red", stream)
                save_spans = [
                    ("%d. " % stage_idx, "d_blue"),
                    ("[$create] ", "orange"),
                    (os.path.basename(target), "white"),
                    (" saved (%s)" % msg, "green"),
                ]
            else:
                save_spans = [
                    ("%d. " % stage_idx, "d_blue"),
                    ("[$create] ", "orange"),
                    (os.path.basename(target), "white"),
                    (" saved", "green"),
                ]
            for sl in th.wrap_spans(save_spans, width):
                out_parts.append(th.render_spans(sl, stream))
            if "-r" in flags:
                rc, so, se, dms = run_script_file(target, timeout_s=timeout_s)
                out_parts.append(_render_run_card(target, rc, so, se, dms, quiet=quiet, width=width, prefix_badge="   ", stream=stream))
            return "\n".join(out_parts)

        if verb == "$append":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            _save_snapshot(target)
            dec_app, app_rest = _decode_inline_payload(code, pos[1:])
            body = dec_app if dec_app is not None else (" ".join(app_rest) + "\n")
            if body and not body.endswith("\n"):
                body += "\n"
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(body)
            _STATE["last_file"] = target
            msg = badge + th.style("[$append]", "orange", stream) + " " + th.style("appended to %s" % os.path.basename(target), "green", stream)
            if "-r" in flags:
                rc, so, se, dms = run_script_file(target, timeout_s=timeout_s)
                msg += "\n" + _render_run_card(target, rc, so, se, dms, quiet=quiet, width=width, prefix_badge="   ", stream=stream)
            return msg

        if verb == "$run":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            _STATE["last_file"] = target
            if "-c" in flags:
                ok, cmsg = check_syntax_file(target)
                if not ok:
                    return _g0m_step_header(stage_idx, "$run -c FAILED", cmsg, "red", width=width, stream=stream)
            rc, so, se, dms = run_script_file(target, timeout_s=timeout_s)
            if quiet:
                return _render_run_card(target, rc, so, se, dms, quiet=True, width=width, prefix_badge=badge, stream=stream)
            hdr = _g0m_step_header(stage_idx, "$run", os.path.basename(target), "white", width=width, stream=stream)
            card = _render_run_card(target, rc, so, se, dms, quiet=False, width=width, prefix_badge="   ", stream=stream)
            return hdr + "\n" + card

        if verb == "$check":
            if pos:
                _tp = _norm_path(pos[0], cfg)
                _STATE["last_file"] = _tp
                _ok_s, _msg_s = check_syntax_file(_tp)
                _ok_c, _msg_c = _g0h_run_full_check()
                _all_ok = _ok_s and _ok_c
                _core = _msg_c.replace("[$check] ", "")
                if quiet:
                    return _g0m_step_header(stage_idx, "$check", "%s: %s | %s" % (os.path.basename(_tp), _msg_s, _core), "green" if _all_ok else "red", width=width, stream=stream)
                rows = [
                    [(os.path.basename(_tp) + ": ", "white"), (_msg_s, "green" if _ok_s else "red")],
                    [(_core, "green" if _ok_c else "red")],
                ]
                return _g0m_card_with_header(stage_idx, "$check", os.path.basename(_tp), "$CHECK %s" % os.path.basename(_tp), rows, width=width, stream=stream)
            _ok_c, _msg_c = _g0h_run_full_check()
            _det = _msg_c[9:] if _msg_c.startswith("[$check] ") else _msg_c
            if quiet:
                return _g0m_step_header(stage_idx, "$check", _det, "green" if _ok_c else "red", width=width, stream=stream)
            return _g0m_card_with_header(stage_idx, "$check", "core", "$CHECK CORE", [[(_det, "green" if _ok_c else "red")]], width=width, stream=stream)

        if verb in ("$batch"):
            import batch_orchestrator as _g37
            if not pos:
                _st = _g37.get_batch_state()
                _bc = _st.get("batch_counter") or 0
                _pend = _st.get("pending_next_batch")
                _nxt = _pend if (isinstance(_pend, int) and _pend >= 1) else (int(_bc) + 1)
                return badge + th.style("[$batch]", "orange", stream) + " " + th.style("next_batch=%s" % _nxt, "l_blue", stream)
            try:
                _val = set_current_batch(int(pos[0]))
                return badge + th.style("[$setbatch]", "orange", stream) + " " + th.style("Next batch run set to #%d (persisted)." % _val, "green", stream)
            except Exception as _ex:
                return badge + th.style("[$setbatch]", "red", stream) + " " + th.style("Error: %s" % _ex, "red", stream)

        if verb in ("$show", "$tail"):
            target = _norm_path(pos[0] if pos else "$last", cfg)
            _STATE["last_file"] = target
            with open(target, "r", encoding="utf-8", errors="replace") as fh:
                all_lines = fh.read().splitlines()
            total_lines = len(all_lines)
            if verb == "$tail":
                n_tail = max(1, int(opts.get("-n", "12")))
                start_idx = max(0, total_lines - n_tail)
                shown = all_lines[start_idx:]
                rows = [[("%3d | " % (start_idx + i + 1), "d_blue"), (ln, "l_gray")] for i, ln in enumerate(shown)]
                ftr = [("showing lines %d..%d of %d" % (start_idx + 1, total_lines, total_lines), "d_gray")]
            else:
                limit = total_lines if ("-a" in flags or "--all" in tokens) else max(1, int(opts.get("-n", "50")))
                shown = all_lines[:limit]
                rows = [[("%3d | " % (i + 1), "d_blue"), (ln, "l_gray")] for i, ln in enumerate(shown)]
                if total_lines > len(shown):
                    ftr = [("truncated: showing 1..%d of %d lines (use -n %d)" % (len(shown), total_lines, total_lines), "gold")]
                else:
                    ftr = [("lines 1..%d of %d" % (total_lines, total_lines), "d_gray")]
            return _g0m_card_with_header(stage_idx, verb, os.path.basename(target), "%s %s" % (verb.upper(), os.path.basename(target)), rows, width=width, footer=ftr, stream=stream)

        if verb == "$edit":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            _eblocks = [b[1:] if b.startswith("\n") else b for b in _BLOCK_RE.findall(seg)]
            if len(_eblocks) >= 2:
                old_s, new_s = _eblocks[0], _eblocks[1]
            elif code is not None and len(pos) >= 2:
                _p1 = pos[1]
                if _p1.startswith("[[") and _p1.endswith("]]"):
                    _p1 = _p1[2:-2]
                    if _p1.startswith("\n"):
                        _p1 = _p1[1:]
                old_s, new_s = code, _p1
            elif len(pos) >= 3:
                old_s, new_s = pos[1], pos[2]
            else:
                return badge + th.style("Usage: $edit :file old_text new_text", "red", stream)
            _save_snapshot(target, write_backup=True)
            with open(target, "r", encoding="utf-8") as fh:
                txt = fh.read()
            if old_s not in txt:
                return badge + th.style("[$edit] Pattern not found in %s" % os.path.basename(target), "red", stream)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(txt.replace(old_s, new_s, 1))
            _STATE["last_file"] = target
            if "-c" in flags or cfg.get("auto_check", True):
                ok_e, msg_e = check_syntax_file(target)
                if not ok_e:
                    return _g0m_step_header(stage_idx, "$edit", "updated %s (SYNTAX ERR: %s)" % (os.path.basename(target), msg_e), "red", width=width, stream=stream)
                return _g0m_step_header(stage_idx, "$edit", "updated %s (%s)" % (os.path.basename(target), msg_e), "green", width=width, stream=stream)
            return _g0m_step_header(stage_idx, "$edit", "updated %s" % os.path.basename(target), "green", width=width, stream=stream)

        if verb == "$clean":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            if os.path.isfile(target):
                os.remove(target)
                return badge + th.style("[$clean]", "orange", stream) + " " + th.style("removed %s" % os.path.basename(target), "l_gray", stream)
            return badge + th.style("[$clean] Nothing to remove.", "d_gray", stream)

        if verb == "$ls":
            d = _norm_path(pos[0], cfg) if pos else _default_search_root()
            items = sorted(os.listdir(d))[:25]
            rows = [[(it, "l_gray" if not it.endswith(".py") else "green")] for it in items]
            return _g0m_card_with_header(stage_idx, "$ls", os.path.basename(d) or d, "$LS %s" % d, rows, width=width, stream=stream)

        if verb == "$tree":
            d = _norm_path(pos[0], cfg) if pos else os.getcwd()
            rows = []
            for root, dirs, files in os.walk(d):
                dirs[:] = sorted(dirs)[:8]
                depth = root[len(d):].count(os.sep)
                if depth > 2:
                    continue
                indent = "  " * depth
                rows.append([(indent + os.path.basename(root) + "/", "orange")])
                for fn in sorted(files)[:10]:
                    rows.append([(indent + "  " + fn, "l_gray")])
                if len(rows) > 30:
                    break
            return _g0m_card_with_header(stage_idx, "$tree", os.path.basename(d) or d, "$TREE %s" % d, rows, width=width, stream=stream)

        if verb == "$grep":
            if not pos:
                return badge + th.style("Usage: $grep PATTERN [:file|dir]", "red", stream)
            pat = pos[0]
            target = _norm_path(pos[1], cfg) if len(pos) > 1 else _default_search_root()
            rx = re.compile(pat)
            hits = []
            if os.path.isfile(target):
                targets = [target]
            else:
                targets = []
                for r, dirs, fs in os.walk(target):
                    dirs[:] = sorted(d for d in dirs if d not in ("backups", "__pycache__", ".git", "node_modules"))
                    for fn in sorted(fs):
                        if os.path.splitext(fn)[1] in (".py", ".sh", ".js", ".ts", ".txt", ".json"):
                            targets.append(os.path.join(r, fn))
                            if len(targets) >= 120:
                                break
                    if len(targets) >= 120:
                        break
            for fp in targets:
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                        for idx, ln in enumerate(fh, 1):
                            if rx.search(ln):
                                hits.append([(os.path.basename(fp), "orange"), (":", "d_gray"), ("%d" % idx, "d_blue"), (": ", "d_gray"), (ln.strip(), "l_gray")])
                                if len(hits) >= 25:
                                    break
                except Exception:
                    pass
                if len(hits) >= 25:
                    break
            if not hits:
                hits = [[("No matches for '%s'" % pat, "d_gray")]]
            return _g0m_card_with_header(stage_idx, "$grep", pat, "$GREP %s" % pat, hits, width=width, stream=stream)

        if verb == "$find":
            pat = pos[0] if pos else "*"
            root = _norm_path(pos[1], cfg) if len(pos) > 1 else _default_search_root()
            hits = []
            for r, dirs, fs in os.walk(root):
                dirs[:] = sorted(d for d in dirs if d not in ("backups", "__pycache__", ".git", "node_modules"))
                for fn in sorted(fs):
                    if pat == "*" or pat in fn:
                        hits.append([(os.path.relpath(os.path.join(r, fn), root), "l_gray")])
                        if len(hits) >= 25:
                            break
                if len(hits) >= 25:
                    break
            return _g0m_card_with_header(stage_idx, "$find", pat, "$FIND %s" % pat, hits or [[("No files found.", "d_gray")]], width=width, stream=stream)

        if verb == "$snapshot":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            _save_snapshot(target)
            return _g0m_step_header(stage_idx, "$snapshot", "captured %s" % os.path.basename(target), "green", width=width, stream=stream)

        if verb == "$undo":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            snap_txt = _STATE["snapshots"].get(target)
            if snap_txt is None:
                snap_file = os.path.join(_scripts_root(), "snapshots", os.path.basename(target) + ".snap")
                if os.path.isfile(snap_file):
                    with open(snap_file, "r", encoding="utf-8", errors="replace") as sfh:
                        snap_txt = sfh.read()
            if snap_txt is None:
                return _g0m_step_header(stage_idx, "$undo", "No snapshot stored for %s" % os.path.basename(target), "red", width=width, stream=stream)
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(snap_txt)
            return _g0m_step_header(stage_idx, "$undo", "restored %s" % os.path.basename(target), "green", width=width, stream=stream)

        if verb == "$diff":
            import difflib
            target = _norm_path(pos[0] if pos else "$last", cfg)
            prev = _STATE["snapshots"].get(target)
            if prev is None:
                return badge + th.style("[$diff] No baseline snapshot for %s" % os.path.basename(target), "d_gray", stream)
            with open(target, "r", encoding="utf-8", errors="replace") as fh:
                cur = fh.read()
            dlines = list(difflib.unified_diff(prev.splitlines(), cur.splitlines(), fromfile="snapshot", tofile=os.path.basename(target), lineterm=""))
            rows = []
            for dl in dlines[:40]:
                ck = "red" if dl.startswith("-") else ("green" if dl.startswith("+") else ("l_blue" if dl.startswith("@@") else "d_gray"))
                rows.append([(dl, ck)])
            return _g0m_card_with_header(stage_idx, "$diff", os.path.basename(target), "$DIFF %s" % os.path.basename(target), rows or [[("No changes.", "d_gray")]], width=width, stream=stream)

        if verb == "$bench":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            runs = max(1, min(10, int(opts.get("-n", "1"))))
            rows = [[("Script", "orange"), (": ", "d_gray"), (os.path.basename(target), "white")]]
            for ridx in range(1, runs + 1):
                rc, so, se, dms = run_script_file(target, timeout_s=timeout_s)
                out_preview = (so or se or "(no output)").strip().splitlines()[0]
                rows.append([
                    ("Run %d " % ridx, "d_blue"),
                    ("(%dms)" % dms, "l_blue"),
                    (": ", "d_gray"),
                    (out_preview, "green" if rc == 0 else "red"),
                ])
            return _g0m_card_with_header(stage_idx, "$bench", os.path.basename(target), "$BENCH %s" % os.path.basename(target), rows, width=width, stream=stream)

        if verb == "$deps":
            target = _norm_path(pos[0] if pos else "$last", cfg)
            with open(target, "r", encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=target)
            mods = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        mods.add(a.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods.add(node.module.split(".")[0])
            rows = [[("Imports (%d)" % len(mods), "l_gray"), (": ", "d_gray"), (", ".join(sorted(mods)) or "none", "white")]]
            return _g0m_card_with_header(stage_idx, "$deps", os.path.basename(target), "$DEPS %s" % os.path.basename(target), rows, width=width, stream=stream)

        if verb == "$fixtrace":
            return badge + th.style("[$fixtrace]", "orange", stream) + " " + th.style("Paste traceback or run $$refactorcode :file to inspect/fix.", "gold", stream)

        if verb == "$env":
            rows = [
                [("cwd", "l_gray"), (": ", "d_gray"), (os.getcwd(), "white")],
                [("python", "l_gray"), (": ", "d_gray"), (sys.executable, "white")],
                [("suffix", "l_gray"), (": ", "d_gray"), (cfg.get("preferred_suffix", ".py"), "green"), (" | ", "d_gray"), ("debug", "l_gray"), (": ", "d_gray"), (str(cfg.get("debug_mode")), "d_gray")],
            ]
            return _g0m_card_with_header(stage_idx, "$env", "runtime", "$ENV", rows, width=width, stream=stream)

    except Exception as exc:
        return badge + th.style("[%s ERROR]" % verb, "red", stream) + " " + th.style(str(exc), "white", stream)

    return badge + th.style("Unhandled IDE verb.", "red", stream)


def _run_g28_fallback_step(seg, stage_idx, width, stream, g28_runner):
    badge = th.style("%d. " % stage_idx, "d_blue", stream)
    if not callable(g28_runner):
        return badge + th.style("[UNHANDLED] %s" % seg, "red", stream)
    _g28_mod = sys.modules.get('dollar_directives')
    _prev_in = getattr(_g28_mod, '_IN_G36_IDE', None) if _g28_mod is not None else None
    try:
        if _g28_mod is not None:
            _g28_mod._IN_G36_IDE = True
        res = g28_runner("$$ " + seg)
        ok, msg = res if isinstance(res, tuple) and len(res) == 2 else (True, str(res))
        lines = [l.strip() for l in str(msg).splitlines() if l.strip()]
        body_lines = [l for l in lines if not l.startswith("[GEMMA-BATCH")]
        rows = []
        for bl in (body_lines or ["ok"])[:12]:
            cleaned = re.sub(r"^\d+\.\s*", "", bl)
            ck = "green" if ok and "ERR" not in cleaned else ("red" if "ERR" in cleaned or not ok else "white")
            rows.append([(cleaned, ck)])
        title = "$$ %s" % (seg.split()[0] if seg.split() else "DIRECTIVE")
        return _g0m_card_with_header(stage_idx, title, "", title[:36], rows, width=width, stream=stream)
    except Exception as exc:
        return badge + th.style("[DIRECTIVE ERROR] %s" % exc, "red", stream)
    finally:
        if _g28_mod is not None and _prev_in is not None:
            _g28_mod._IN_G36_IDE = _prev_in


def handle_ide_line(line, width=None, stream=None, animate=False, g28_runner=None, skill_runner=None):
    t0 = time.monotonic()
    w = width if width is not None else th.term_width()
    cfg = st.load_settings()
    _STATE["batch_num"] += 1
    bnum = _STATE["batch_num"]
    stripped = (line or "").strip()
    if stripped.lower().startswith("$$refactorcode") or stripped.lower().startswith("$$refractorcode"):
        if callable(skill_runner):
            sret = skill_runner(stripped, width=w, animate=animate, stream=stream)
            if sret is not None:
                return sret
        import gemma_skills as skills
        return skills.handle_refactor_command(stripped, width=w, animate=animate, stream=stream)
    steps = _split_chain(stripped)
    bnum = _g0i_resolve_bnum(bnum) if '_g0i_resolve_bnum' in globals() else bnum
    out = [
        th.render_header(
            "$$ Batch Run %d (of the current session)" % bnum,
            summary="",
            width=w,
            stream=stream,
        )
    ]
    bar = th.ThinkingBar(stream=stream, animate=animate, width=w) if animate else None
    if bar and steps:
        bar.think_sequence(
            ["Parsing $$ batch stages & checking syntax"],
            "Executing %d batch stage%s..." % (len(steps), "" if len(steps) == 1 else "s"),
            step_dur=0.20,
        )
    ok_cnt = 0
    for idx, seg in enumerate(steps, 1):
        low_seg = seg.strip().lower()
        head = low_seg.split(None, 1)[0] if low_seg else ""
        if head in ("$$refactorcode", "$$refractorcode", "refactorcode", "refractorcode"):
            target_cmd = seg if low_seg.startswith("$$") else ("$$" + seg)
            import gemma_skills as skills
            step_out = skills.handle_refactor_command(target_cmd, width=w, animate=animate, stream=stream)
        elif head in IDE_VERBS:
            step_out = _exec_single_step(seg, cfg, stage_idx=idx, width=w, bar=bar, stream=stream)
        elif g28_runner is not None:
            step_out = _run_g28_fallback_step(seg, idx, w, stream, g28_runner)
        else:
            step_out = _exec_single_step(seg, cfg, stage_idx=idx, width=w, bar=bar, stream=stream)
        plain_step = th.strip_ansi(step_out)
        if ("_p1b10_step_ok" in globals() and _p1b10_step_ok(plain_step)) or ("_p1b10_step_ok" not in globals() and "FAILED" not in plain_step):
            ok_cnt += 1
        out.append(step_out)
    if _STATE.get("last_file"):
        try:
            import batch_orchestrator as _g37_lf
            _g37_lf.save_batch_state({"last_script": _STATE["last_file"]})
        except Exception:
            pass
    dur_s = time.monotonic() - t0
    f_spans = [
        ("Batch %d complete" % bnum, "gold"),
        (": ", "d_gray"),
        ("%d/%d steps OK" % (ok_cnt, len(steps)), "green" if ok_cnt == len(steps) else "red"),
        (" (%.2fs)" % dur_s, "l_blue"),
    ]
    for fl in th.wrap_spans(f_spans, w):
        out.append(th.render_spans(fl, stream).rstrip())
    return "\n".join(ln.rstrip() for ln in "\n".join(out).splitlines())


def execute_ide_chain(line, *args, **kwargs):
    w = kwargs.get("width", th.term_width())
    st_obj = kwargs.get("stream", sys.stdout if sys.stdout.isatty() else None)
    anim = kwargs.get("animate", sys.stdout.isatty())
    return handle_ide_line(
        line,
        width=w,
        stream=st_obj,
        animate=anim,
        g28_runner=kwargs.get("g28_runner"),
        skill_runner=kwargs.get("skill_runner"),
    )


def execute_ide_clause(line, *args, **kwargs):
    return execute_ide_chain(line, *args, **kwargs)

# === G0H_BATCH_DEV_QOL_BEGIN ===
import hashlib as _g0h_hl
import py_compile as _g0h_pyc
import shutil as _g0h_sh
import time as _g0h_tm

_G0H_HARNESS_ROOT = os.path.realpath((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_G0H_BACKUP_DIR = os.path.expanduser('~/aistudio_runner/backups')
_G0H_FROZEN_HASH = '8e4f5728385b'

def _g0h_frozen_hash(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as _fh:
        _ls = _fh.read().splitlines()
    _b = [i for i, l in enumerate(_ls) if 'G1_GUARD_AND_EDITOR_BEGIN' in l]
    _e = [i for i, l in enumerate(_ls) if 'G1_GUARD_AND_EDITOR_END' in l]
    if not _b or not _e or _e[0] <= _b[0]:
        return None
    return _g0h_hl.sha256('\n'.join(_ls[_b[0]:_e[0] + 1]).encode('utf-8')).hexdigest()[:12]

def _g0h_run_full_check():
    _gh = os.path.join(_G0H_HARNESS_ROOT, 'bin', 'gharness.py')
    _fh = _g0h_frozen_hash(_gh) if os.path.isfile(_gh) else None
    _f_ok = (_fh == _G0H_FROZEN_HASH)
    _errs = []
    _cnt = 0
    for _sub in ('bin', 'lib'):
        _d = os.path.join(_G0H_HARNESS_ROOT, _sub)
        if not os.path.isdir(_d):
            continue
        for _fn in sorted(os.listdir(_d)):
            if _fn.endswith('.py'):
                _fp = os.path.join(_d, _fn)
                _cnt += 1
                try:
                    with open(_fp, 'r', encoding='utf-8') as _f:
                        ast.parse(_f.read(), filename=_fp)
                    _g0h_pyc.compile(_fp, doraise=True)
                except Exception as _ex:
                    _errs.append(f'{_sub}/{_fn}: {_ex}')
    if _f_ok and not _errs:
        return True, f'[$check] FROZEN_OK ({_fh}) | AST+PYC={_cnt}/{_cnt} OK | ERRORS=0'
    return False, f'[$check] FAIL | FROZEN={_fh} | CHECKED={_cnt} | ERRORS={len(_errs)} | {_errs[:2]}'

def _g0h_backup_if_core(path):
    if not path:
        return None
    _rp = os.path.realpath(path)
    _bin_d = os.path.join(_G0H_HARNESS_ROOT, 'bin') + os.sep
    _lib_d = os.path.join(_G0H_HARNESS_ROOT, 'lib') + os.sep
    if not (_rp.startswith(_bin_d) or _rp.startswith(_lib_d)) or not os.path.isfile(_rp):
        return None
    os.makedirs(_G0H_BACKUP_DIR, exist_ok=True)
    _bak = os.path.join(_G0H_BACKUP_DIR, f'{os.path.basename(_rp)}.batch_{_g0h_tm.strftime("%Y%m%d_%H%M%S")}.bak')
    _g0h_sh.copy2(_rp, _bak)
    return _bak

_g0h_orig_resolver = _norm_path
def _norm_path(token, *r_args, **r_kwargs):
    _tok = (token or '').strip()
    for _prefix, _sub in (('new:lib/', 'lib'), ('new:bin/', 'bin'), (':lib/', 'lib'), (':bin/', 'bin'), ('lib:', 'lib'), ('bin:', 'bin')):
        if _tok.lower().startswith(_prefix):
            _rel = _tok[len(_prefix):].lstrip('/')
            _cand = os.path.realpath(os.path.join(_G0H_HARNESS_ROOT, _sub, _rel))
            _base = os.path.realpath(os.path.join(_G0H_HARNESS_ROOT, _sub))
            if _cand == _base or _cand.startswith(_base + os.sep):
                return _cand
    return _g0h_orig_resolver(token, *r_args, **r_kwargs)

if 'IDE_VERBS' in globals():
    if isinstance(IDE_VERBS, (set, frozenset)):
        IDE_VERBS = set(IDE_VERBS) | {'$check'}
    elif isinstance(IDE_VERBS, list) and '$check' not in IDE_VERBS:
        IDE_VERBS.append('$check')
    elif isinstance(IDE_VERBS, tuple) and '$check' not in IDE_VERBS:
        IDE_VERBS = IDE_VERBS + ('$check',)

_g0h_orig_is_ide_invocation = is_ide_invocation
def is_ide_invocation(text):
    if re.search(r'(?:^|\s)\$check(?:\s|$)', text or '', re.I):
        return True
    return _g0h_orig_is_ide_invocation(text)

_g0h_orig_execute_ide_chain = execute_ide_chain
def execute_ide_chain(text, *args, **kwargs):
    _txt = text or ''
    _muts = re.findall(r'\$(?:create|append|edit|undo)\s+(?:-\w+\s+)*(\S+)', _txt, re.I)
    _core_baks = {}
    for _tok in _muts:
        try:
            _rp = _norm_path(_tok)
            _b = _g0h_backup_if_core(_rp)
            if _b:
                _core_baks[os.path.realpath(_rp)] = _b
        except Exception:
            pass
    _res = _g0h_orig_execute_ide_chain(_txt, *args, **kwargs) or ''
    _gh_real = os.path.realpath(os.path.join(_G0H_HARNESS_ROOT, 'bin', 'gharness.py'))
    if _gh_real in _core_baks and _g0h_frozen_hash(_gh_real) != _G0H_FROZEN_HASH:
        _g0h_sh.copy2(_core_baks[_gh_real], _gh_real)
        _rev_msg = '[FROZEN-BLOCKED] Reverted edit to G1_GUARD_AND_EDITOR frozen slice in gharness.py.'
        _res = (_res.rstrip() + '\n' + _rev_msg) if _res else _rev_msg
    return _res

if 'execute_ide_clause' in globals():
    execute_ide_clause = execute_ide_chain

# === G0H_BATCH_DEV_QOL_END ===

_g0h_exec_chain_core = execute_ide_chain
# === P1_BATCH_CTRL_BEGIN ===
def _sync_batch_globals(prev_c: int):
    g = globals()
    for _k, _v in list(g.items()):
        if isinstance(_v, int) and not isinstance(_v, bool) and "batch" in _k.lower() and "depth" not in _k.lower():
            g[_k] = prev_c
    for _k in ("_STATE", "STATE", "_IDE_STATE", "_SESSION"):
        if _k in g and isinstance(g[_k], dict):
            for _ck, _cv in list(g[_k].items()):
                if isinstance(_cv, int) and not isinstance(_cv, bool) and "batch" in str(_ck).lower():
                    g[_k][_ck] = prev_c

def _g0l_write_ide_state_clear_pending(_g37, new_counter: int):
    _g37.save_batch_state({"pending_next_batch": 0, "batch_counter": int(new_counter)})
    st_chk = _g37.get_batch_state()
    if st_chk.get("pending_next_batch") not in (None, 0) or st_chk.get("batch_counter") != int(new_counter):
        for _attr in ("STATE_PATH", "STATE_FILE", "IDE_STATE_PATH", "_STATE_PATH"):
            _p = getattr(_g37, _attr, None)
            if _p and os.path.isfile(str(_p)):
                try:
                    with open(str(_p), "r", encoding="utf-8") as _f:
                        _d = json.load(_f)
                    _d["pending_next_batch"] = None
                    _d["batch_counter"] = int(new_counter)
                    with open(str(_p), "w", encoding="utf-8") as _f:
                        json.dump(_d, _f, indent=2)
                except Exception:
                    pass

def set_current_batch(val: int) -> int:
    import batch_orchestrator as _g37
    iv = int(val)
    _g37.set_next_batch(iv)
    _sync_batch_globals(iv - 1)
    return iv

_G0K_BATCH_DEPTH = 0
_G0K_ACTIVE_BNUM = 0
_orig_handle_ide_g0k = handle_ide_line
def handle_ide_line(*args, **kwargs):
    global _G0K_BATCH_DEPTH
    _G0K_BATCH_DEPTH += 1
    try:
        return _orig_handle_ide_g0k(*args, **kwargs)
    finally:
        _G0K_BATCH_DEPTH -= 1

def _g0j_resolve_bnum(cur_bnum=0, *args):
    global _G0K_ACTIVE_BNUM
    if _G0K_BATCH_DEPTH > 1 and _G0K_ACTIVE_BNUM:
        return _G0K_ACTIVE_BNUM
    try:
        import batch_orchestrator as _g37
        st = _g37.get_batch_state()
        pend = st.get("pending_next_batch")
        if isinstance(pend, int) and pend >= 1:
            _sync_batch_globals(pend)
            _g0l_write_ide_state_clear_pending(_g37, pend)
            _G0K_ACTIVE_BNUM = pend
            return pend
        bc = st.get("batch_counter") or 0
        nxt = int(bc) + 1
        _sync_batch_globals(nxt)
        _g0l_write_ide_state_clear_pending(_g37, nxt)
        _G0K_ACTIVE_BNUM = nxt
        return nxt
    except Exception:
        _G0K_ACTIVE_BNUM = max(1, int(cur_bnum or 1))
        return _G0K_ACTIVE_BNUM

_g0i_resolve_bnum = _g0j_resolve_bnum

def execute_ide_chain(line: str, *args, **kwargs):
    import batch_orchestrator as _g37
    s = (line or "").strip()
    m1 = re.match(r"^\$__removed_legacy_batch__(?:\s+(-?\d+))?\s*$", s, re.I)
    if m1:
        if m1.group(1) is None:
            st = _g37.get_batch_state()
            bc = st.get("batch_counter") or 0
            pend = st.get("pending_next_batch")
            nxt = pend if (isinstance(pend, int) and pend >= 1) else (int(bc) + 1)
            return "[$batch] next_batch=%s" % nxt
        try:
            val = set_current_batch(int(m1.group(1)))
            return "[$setbatch] Next batch run set to #%d (persisted)." % val
        except Exception as _ex:
            return "[$setbatch] Error: %s" % _ex
    segs = _split_chain(s)
    if segs:
        mh = re.match(r"^\$__removed_legacy_batch__\s+(-?\d+)\s*$", segs[0].strip(), re.I)
        if mh:
            val = set_current_batch(int(mh.group(1)))
            rest = " ".join(segs[1:]).strip()
            if not rest:
                return "[$setbatch] Next batch run set to #%d (persisted)." % val
            return _g0h_exec_chain_core(rest, *args, **kwargs)
    return _g0h_exec_chain_core(line, *args, **kwargs)

if not getattr(execute_ide_chain, '_g0l_bound', False):
    execute_ide_chain._g0l_bound = True
execute_ide_clause = execute_ide_chain
# === P1_BATCH_CTRL_END ===

# === P1_B10_WORKFLOW_BEGIN ===
_P1B10_LOG_PATH = os.path.join(SCRIPTS_DIR, "_last_run.log")

_p1b10_prev_render_run_card = _render_run_card
def _render_run_card(target, rc, stdout, stderr, dur_ms, quiet=False, width=None, prefix_badge="", stream=None):
    if rc == 0 and not quiet and not (stderr or "").strip() and (stdout or "").startswith("@@GH_UI_RAW@@\n"):
        _gh_raw = (stdout or "").split("\n", 1)[1].rstrip("\n")
        if _gh_raw:
            return _gh_raw
    out_lines = (stdout or "").splitlines()
    err_lines = (stderr or "").splitlines()
    if len(out_lines) > 40 or len(err_lines) > 20:
        try:
            os.makedirs(os.path.dirname(_P1B10_LOG_PATH) or ".", exist_ok=True)
            with open(_P1B10_LOG_PATH, "w", encoding="utf-8") as _lf:
                _lf.write("=== RUN %s rc=%s dur=%dms stdout=%dL stderr=%dL ===\n" % (
                    os.path.basename(target), rc, dur_ms, len(out_lines), len(err_lines)
                ))
                if stdout:
                    _lf.write(stdout.rstrip("\n") + "\n")
                if stderr:
                    _lf.write("--- STDERR ---\n" + stderr.rstrip("\n") + "\n")
        except Exception:
            pass
    rendered = _p1b10_prev_render_run_card(
        target, rc, stdout, stderr, dur_ms, quiet=quiet, width=width, prefix_badge=prefix_badge, stream=stream
    )
    if (len(out_lines) > 40 or len(err_lines) > 20) and not quiet:
        note = th.style("   [full output saved: $tail :_last_run.log -n 60]", "d_gray", stream)
        rendered = rendered + "\n" + note
    return rendered


def _p1b10_step_ok(plain_step: str) -> bool:
    p = plain_step or ""
    lines = [ln.strip() for ln in p.splitlines() if ln.strip()]
    hdr = "\n".join(lines[:4])
    is_box = any(ln.startswith("│") or ln.startswith("╭") for ln in lines[:4])
    is_inspect_card = is_box and bool(
        re.search(r"\$(?:DIFF|GREP|SHOW|TAIL|DEPS|FIND|TREE|LS|CAT|HEAD|ENV)\b", hdr)
    )
    if is_inspect_card:
        return True
    m_rc = re.search(r"\bEXIT\s+rc=(-?\d+)", p)
    if m_rc:
        # P5_B10_TRUE_RC: trust actual process exit code, not stdout text
        return int(m_rc.group(1)) == 0
    for pat in (
        "Traceback (most recent call last):",
        "Error detected, try again.",
        "Syntax check FAILED",
        "[$run -c FAILED]",
        "[$edit] Pattern not found",
        "SYNTAX ERR:",
        "ERROR]",
        "[WRITESCRIPT-ERR]",
        "[DIRECTIVE ERROR]",
        "[UNHANDLED]",
        "Timed out after",
        "Unknown IDE verb",
    ):
        if pat in p:
            return False
    if re.search(r"(?:^|\n|\s)FAIL\s*\|", p):
        return False
    if re.search(r"(?:^|\||\s)FAILED(?!=0)(?:\s|$|:|\])", p):
        return False
    return True


_p1b10_prev_handle = handle_ide_line
def handle_ide_line(line, width=None, stream=None, animate=False, g28_runner=None, skill_runner=None):
    res = _p1b10_prev_handle(
        line, width=width, stream=stream, animate=animate, g28_runner=g28_runner, skill_runner=skill_runner
    )
    return res
# === P1_B10_WORKFLOW_END ===

# === P1_B2_GUARDS_BEGIN ===
_P1B2_ERR = "Error detected, try again."

if "IDE_VERBS" in globals():
    if isinstance(IDE_VERBS, (set, frozenset)):
        IDE_VERBS = set(IDE_VERBS) - {"$batch", "$setbatch"}
    elif isinstance(IDE_VERBS, list):
        IDE_VERBS = [v for v in IDE_VERBS if v not in ("$batch", "$setbatch")]
    elif isinstance(IDE_VERBS, tuple):
        IDE_VERBS = tuple(v for v in IDE_VERBS if v not in ("$batch", "$setbatch"))


def _p1b2_parse_batch_control(line: str):
    s = (line or "").strip()
    if not s:
        return None
    if re.match(r"^(?:set[ \t]*)?\$\$[ \t]*(?:setbatch|set[ \t]+batch)(?:[ \t]+.*)?$", s, re.I):
        return ("err", _P1B2_ERR)
    m = re.match(r"^(?:set[ \t]*)?\$\$[ \t]*batch(?:[ \t]+(.*))?$", s, re.I)
    if not m:
        return None
    arg = (m.group(1) or "").strip()
    import batch_orchestrator as _g37
    if not arg:
        st = _g37.get_batch_state()
        bc = st.get("batch_counter") or 0
        pend = st.get("pending_next_batch")
        nxt = pend if (isinstance(pend, int) and pend >= 1) else (int(bc) + 1)
        return ("ok", "[$$batch] next_batch=%s" % nxt)
    if not re.fullmatch(r"\d+", arg):
        return ("err", _P1B2_ERR)
    val = int(arg)
    if val < 1:
        return ("err", _P1B2_ERR)
    try:
        out_val = set_current_batch(val)
        return ("ok", "[$$batch] Next $$ batch run set to #%d (persisted)." % out_val)
    except Exception:
        return ("err", _P1B2_ERR)


def _p1b2_seg_is_batch_ctrl(seg: str, next_seg: str = "") -> bool:
    low = (seg or "").strip().lower()
    if not low:
        return False
    low = re.sub(r"^(?:set[ \t]*)?\$\$[ \t]*", "", low)
    if low == "batch" or low.startswith("batch ") or low.startswith("batch\t"):
        return True
    if low == "setbatch" or low.startswith("setbatch ") or low.startswith("setbatch\t"):
        return True
    if low == "set batch" or low.startswith("set batch ") or low.startswith("set batch\t"):
        return True
    if low == "set" and next_seg:
        nlow = re.sub(r"^(?:set[ \t]*)?\$\$[ \t]*", "", (next_seg or "").strip().lower())
        if nlow == "batch" or nlow.startswith("batch ") or nlow.startswith("batch\t"):
            return True
        if nlow == "setbatch" or nlow.startswith("setbatch ") or nlow.startswith("setbatch\t"):
            return True
    return False


def _p1b2_has_inbatch_ctrl(line: str) -> bool:
    s = (line or "").strip()
    if not s:
        return False
    segs = _split_chain(s)
    if not segs:
        return False
    for idx, seg in enumerate(segs):
        nxt = segs[idx + 1] if idx + 1 < len(segs) else ""
        if _p1b2_seg_is_batch_ctrl(seg, nxt):
            return True
    return False


_p1b2_prev_is_ide = is_ide_invocation
def is_ide_invocation(line: str) -> bool:
    s = (line or "").strip()
    if not s:
        return False
    if re.match(r"^(?:set[ \t]*)?\$\$[ \t]*(?:batch|setbatch|set[ \t]+batch)(?:\s|$)", s, re.I):
        return True
    if re.match(r"^\$(?:batch|setbatch)(?:\s|$)", s, re.I):
        return False
    return bool(_p1b2_prev_is_ide(line))


_p1b2_prev_exec_step = _exec_single_step
def _exec_single_step(seg, cfg, stage_idx=1, width=None, bar=None, stream=None):
    if _p1b2_seg_is_batch_ctrl(seg):
        badge = th.style("%d. " % stage_idx, "d_blue", stream)
        return badge + th.style(_P1B2_ERR, "red", stream)
    return _p1b2_prev_exec_step(seg, cfg, stage_idx=stage_idx, width=width, bar=bar, stream=stream)


_p1b2_prev_g28_fallback = _run_g28_fallback_step
def _run_g28_fallback_step(seg, stage_idx, width, stream, g28_runner):
    if _p1b2_seg_is_batch_ctrl(seg):
        badge = th.style("%d. " % stage_idx, "d_blue", stream)
        return badge + th.style(_P1B2_ERR, "red", stream)
    res_out = _p1b2_prev_g28_fallback(seg, stage_idx, width, stream, g28_runner)
    if not th.strip_ansi(str(res_out or "")).strip():
        badge = th.style("%d. " % stage_idx, "d_blue", stream)
        return badge + th.style(_P1B2_ERR, "red", stream)
    return res_out


_p1b2_prev_exec_chain = execute_ide_chain
def execute_ide_chain(line: str, *args, **kwargs):
    s = (line or "").strip()
    parsed = _p1b2_parse_batch_control(s)
    if parsed is not None:
        return parsed[1]
    if _p1b2_has_inbatch_ctrl(s):
        return _P1B2_ERR
    if re.match(r"^\$(?:batch|setbatch)(?:\s|$)", s, re.I):
        return _P1B2_ERR
    res = _p1b2_prev_exec_chain(line, *args, **kwargs)
    if not th.strip_ansi(str(res or "")).strip():
        return _P1B2_ERR
    return res


execute_ide_clause = execute_ide_chain
# === P1_B2_GUARDS_END ===

# === P1_B14_STRICT_B64_BEGIN ===
import ast as _p14_ast, base64 as _p14_b64, warnings as _p14_warn
from pathlib import Path as _p14_Path

def _p14_chk_txt(t: str, lbl: str = "payload") -> None:
    if "\ufffd" in t:
        raise ValueError(f"STRICT_GUARD({lbl}): replacement char U+FFFD")
    for i, c in enumerate(t):
        o = ord(c)
        if o == 27 and i + 1 < len(t) and t[i + 1] == "[":
            continue
        if o < 32 and c not in ("\t", "\n", "\r"):
            raise ValueError(f"STRICT_GUARD({lbl}): ctrl 0x{o:02x}@{i}")

if "_p14_orig_dec" not in globals() and "_decode_inline_payload" in globals():
    _p14_orig_dec = _decode_inline_payload
    def _decode_inline_payload(spec, *a, **kw):
        if isinstance(spec, str) and spec.startswith("b64:"):
            t = _p14_b64.b64decode("".join(spec[4:].split()).encode("ascii"), validate=True).decode("utf-8", errors="strict")
            _p14_chk_txt(t, "b64")
            return t
        t = _p14_orig_dec(spec, *a, **kw)
        if isinstance(t, str):
            _p14_chk_txt(t, "payload")
        return t

def _p14_chk_py(path) -> None:
    p = _p14_Path(path)
    if p.suffix != ".py" or not p.exists():
        return
    t = p.read_bytes().decode("utf-8", errors="strict")
    _p14_chk_txt(t, p.name)
    with _p14_warn.catch_warnings():
        _p14_warn.simplefilter("error", SyntaxWarning)
        _p14_warn.simplefilter("error", DeprecationWarning)
        _p14_ast.parse(t, filename=str(p))
        compile(t, str(p), "exec")

if "_p14_orig_csf" not in globals() and "check_syntax_file" in globals():
    _p14_orig_csf = check_syntax_file
    def check_syntax_file(path, *a, **kw):
        try:
            _p14_chk_py(path)
        except Exception as e:
            r = _p14_orig_csf(path, *a, **kw)
            if isinstance(r, tuple) and r and isinstance(r[0], bool):
                return (False, f"STRICT_SYNTAX_GUARD: {type(e).__name__}: {e}")
            if isinstance(r, bool):
                return False
            raise ValueError(f"STRICT_SYNTAX_GUARD: {type(e).__name__}: {e}") from e
        return _p14_orig_csf(path, *a, **kw)
# === P1_B14_STRICT_B64_END ===
