#!/usr/bin/env python3
# Slowed, typing-simulated, semantic-colored full-platform /demo for GemmaHarness.
import os
import sys
import tempfile
import time

import gemma_skills as skills
import batch_ide as ide
import thinking_ui as th
import ui_views as views


def _pace():
    try:
        return max(0.05, float(os.environ.get("GEMMA_DEMO_PACE", "1.0")))
    except ValueError:
        return 1.0


def _w(out, text):
    out.write(text + "\n")
    out.flush()


def _pause(animate, seconds):
    if animate and seconds > 0:
        time.sleep(seconds * _pace())


def _type_prompt(turn, cmd_text, out, width=76, animate=True, post_pause=0.40):
    prefix = "%d.>" % turn
    full = prefix + str(cmd_text)
    lines = th.wrap_spans([(prefix, "d_blue"), (str(cmd_text), "green")], width)
    if not animate:
        for wl in lines:
            _w(out, th.render_spans(wl, out))
        return

    char_delay = 0.052 * _pace()
    if len(full) <= width:
        out.write(th.style(prefix, "d_blue", out))
        out.flush()
        time.sleep(0.22 * _pace())
        for ch in str(cmd_text):
            out.write(th.style(ch, "green", out))
            out.flush()
            time.sleep(char_delay)
        out.write("\n")
        out.flush()
    else:
        for idx, wl in enumerate(lines):
            if idx == 0:
                out.write(th.style(prefix, "d_blue", out))
                out.flush()
                time.sleep(0.20 * _pace())
                for seg, ck in wl[1:]:
                    for ch in seg:
                        out.write(th.style(ch, ck, out))
                        out.flush()
                        time.sleep(char_delay * 0.75)
                out.write("\n")
                out.flush()
            else:
                for seg, ck in wl:
                    for ch in seg:
                        out.write(th.style(ch, ck, out))
                        out.flush()
                        time.sleep(char_delay * 0.65)
                out.write("\n")
                out.flush()
    _pause(animate, post_pause)


def _stream_stage_box(sid, title, status, dur_s, body_lines, out, width=76, animate=True):
    st_color = "green" if status == "PASS" else "red"
    tag = "PASS" if status == "PASS" else "FAIL (rc=1)"
    dash_top = "=" * min(width, 46)
    _w(out, th.style(dash_top, "d_gray", out))
    hdr_spans = [
        ("+-[ ", "d_gray"),
        (sid, "d_blue"),
        (" ", "plain"),
        (title, "orange"),
        (" ]-[ ", "d_gray"),
        (tag, st_color),
        (" ", "plain"),
        ("%.2fs" % dur_s, "l_blue"),
        (" ]", "d_gray"),
    ]
    for hl in th.wrap_spans(hdr_spans, width):
        _w(out, th.render_spans(hl, out))
    for btxt, bcol in body_lines:
        for wl in th.wrap_plain_text(btxt, max(20, width - 2)):
            _w(out, th.style("| ", "d_gray", out) + th.style(wl, bcol, out))
    _w(out, th.style("+" + "-" * min(width - 2, 44), "d_gray", out))
    _pause(animate, 0.55)



def _b40_save_ide_state():
    import os
    try:
        import batch_orchestrator as _bo
        sp = _bo.STATE_PATH
        raw = open(sp, 'rb').read() if os.path.isfile(sp) else None
    except Exception:
        sp, raw = None, None
    try:
        import batch_ide as _bi
        bn = _bi._STATE.get('batch_num', 0)
    except Exception:
        bn = None
    return sp, raw, bn
def _b40_restore_ide_state(snap):
    import os
    sp, raw, bn = snap
    try:
        if sp:
            if raw is None:
                if os.path.isfile(sp): os.remove(sp)
            else:
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                open(sp, 'wb').write(raw)
    except Exception: pass
    try:
        if bn is not None:
            import batch_ide as _bi
            _bi._STATE['batch_num'] = bn
    except Exception: pass

def _run_demo_tour_inner(stream=None, width=None, animate=None):
    out = stream if stream is not None else sys.stdout
    w = width if width is not None else th.term_width()
    if animate is None:
        is_anim = bool(hasattr(out, "isatty") and out.isatty())
    else:
        is_anim = bool(animate)

    bar = th.ThinkingBar(stream=out, animate=is_anim, width=w)
    step_t = 0.48 * _pace()

    # 1. Single-row Block-ASCII Header (ONLY in /demo)
    _w(out, views.render_gemma_banner(width=w, stream=out))
    _pause(is_anim, 2.4)

    # 2. Interactive /mode flow (Loud [X] -> type 3 -> instant [X] Offline mode activated -> pause)
    _w(out, "")
    _type_prompt(1, "/mode", out, width=w, animate=is_anim)
    _w(out, views.render_mode_menu("1", width=w, stream=out))
    _pause(is_anim, 2.2)
    _type_prompt(1, "3", out, width=w, animate=is_anim, post_pause=0.0)
    _w(out, views.render_mode_notice("3", width=w, stream=out))
    _pause(is_anim, 1.8)

    # 3. Group 1 Proposal & User Approval
    _w(out, "")
    _type_prompt(1, "Hi, please create a group to investigate our GemmaHarness.", out, width=w, animate=is_anim)
    bar.think_sequence(
        [
            "Checking group manager launcher & offline DB status",
            "Mapping 4 read-only AST & KB verification stages",
            "Present group investigation plan and seek confirmation.",
        ],
        "Present group investigation plan and seek confirmation.",
        step_dur=step_t,
    )
    _w(out, th.render_header("Output", width=w, stream=out))
    g1_vars = {
        "$stageshowedus": "Group manager launcher verified offline",
        "$proposedaction": "Run Group 1 investigation (4 read-only & AST checks)",
        "$useracknowledge": "Awaiting 1 (approve) or 2 (make changes)",
    }
    for ln in th.render_clean_var_lines(g1_vars, debug_mode=False, width=w, stream=out):
        _w(out, ln)
    g1_bullets = [
        [("• Stage ", "l_gray"), ("1.1", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Inspect impasses & mode tables", "l_gray")],
        [("• Stage ", "l_gray"), ("1.2", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Inspect gharness input loop", "l_gray")],
        [("• Stage ", "l_gray"), ("1.3", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Verify KB & math determinism", "l_gray")],
        [("• Stage ", "l_gray"), ("1.4", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Run AST & py_compile gate", "l_gray")],
    ]
    _w(out, th.render_approval_card("Group 1 Investigation Plan", g1_bullets, width=w, stream=out))
    _pause(is_anim, 3.8)

    _type_prompt(1, "1", out, width=w, animate=is_anim, post_pause=0.15)
    for ln in th.wrap_plain_text("Proceeding with Group 1 UI creation and running now.", w):
        _w(out, th.style(ln, "white", out))
    _w(out, th.render_header("GROUP 1", width=w, stream=out))

    _stream_stage_box("1.1", "Inspect Impasses & Modes", "PASS", 0.17, [("Mode tables and impasse hooks verified cleanly", "white"), ("1.1_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("1.2", "Inspect Gharness Loop", "PASS", 0.09, [("REPL input loop & prompt guards healthy", "white"), ("1.2_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("1.3", "Verify Math & KB Rules", "FAIL", 0.33, [("SyntaxError on line 1031: missing ':' in def verify_rule(n)", "red")], out, width=w, animate=is_anim)
    _stream_stage_box("1.4", "AST & Compile Gate", "PASS", 0.83, [("All other modules compiled clean", "white"), ("1.4_OK", "green")], out, width=w, animate=is_anim)

    r1_rows = [
        [("Duration", "l_gray"), (": ", "d_gray"), ("1.42s", "l_blue"), (" | ", "d_gray"), ("Passed", "l_gray"), (": ", "d_gray"), ("3/4", "red")],
        [("1.1", "d_blue"), (" | ", "d_gray"), ("Inspect Impasses & Modes", "l_gray"), (" | ", "d_gray"), ("PASS", "green"), (" ", "l_gray"), ("(0.17s)", "l_blue")],
        [("1.2", "d_blue"), (" | ", "d_gray"), ("Inspect Gharness Loop", "l_gray"), ("    | ", "d_gray"), ("PASS", "green"), (" ", "l_gray"), ("(0.09s)", "l_blue")],
        [("1.3", "d_blue"), (" | ", "d_gray"), ("Verify Math & KB Rules", "l_gray"), ("   | ", "d_gray"), ("FAIL rc=1", "red"), (" ", "l_gray"), ("(0.33s)", "l_blue")],
        [("1.4", "d_blue"), (" | ", "d_gray"), ("AST & Compile Gate", "l_gray"), ("       | ", "d_gray"), ("PASS", "green"), (" ", "l_gray"), ("(0.83s)", "l_blue")],
    ]
    _w(out, th.box_card("GEMMAHARNESS BATCH REPORT (p0_g1)", r1_rows, width=w, stream=out))
    _pause(is_anim, 3.2)

    # 4. Post-Group Thinking + Debug Vars + User Edit Request (2)
    bar.think_sequence(
        [
            "Collecting stdout/stderr across Stages 1.1 to 1.4",
            "Isolating SyntaxError in verify_rule(n) L1031",
            "Generate remediation proposal from Group 1 findings.",
        ],
        "Generate remediation proposal from Group 1 findings.",
        step_dur=step_t,
    )
    post_vars = {
        "$groupfailedresponse": "SyntaxError on Stage 1.3 line 1031",
        "$stageshowedus": "Gharness loop & AST checks are healthy",
        "$proposedaction": "Inspect target before patching in Group 2",
        "$useracknowledge": "Awaiting 1 (approve) or 2 (make changes)",
    }
    for ln in th.render_clean_var_lines(post_vars, debug_mode=False, width=w, stream=out):
        _w(out, ln)
    g2_bullets = [
        [("• Stage ", "l_gray"), ("2.1", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Read AST around Stage 1.3 L1031", "l_gray")],
        [("• Stage ", "l_gray"), ("2.2", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Inspect dependent KB rule callers", "l_gray")],
        [("• Stage ", "l_gray"), ("2.3", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Stage read-only diff candidate", "l_gray")],
        [("• Stage ", "l_gray"), ("2.4", "d_blue"), (" ", "plain"), (":", "d_gray"), (" Verify rollback & backup invariants", "l_gray")],
    ]
    _w(out, th.render_approval_card("Post-Group Report & Next Group 2", g2_bullets, width=w, stream=out))
    _pause(is_anim, 3.8)

    _type_prompt(2, "2 Keep investigation read-only before patching.", out, width=w, animate=is_anim)
    bar.pulse("Revised Group 2 (p0_g2) approved and executing.", dur_s=step_t)
    _w(out, th.render_header("GROUP 2", width=w, stream=out))
    _stream_stage_box("2.1", "Read AST around L1031", "PASS", 0.14, [("Confirmed missing ':' on def verify_rule(n)", "white"), ("2.1_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("2.2", "Inspect KB Callers", "PASS", 0.19, [("3 downstream callers verified read-only", "white"), ("2.2_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("2.3", "Stage Diff Candidate", "PASS", 0.21, [("1-line patch candidate isolated safely", "white"), ("2.3_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("2.4", "Verify Rollback Invariant", "PASS", 0.28, [("Snapshot & backup path verified", "white"), ("2.4_OK", "green")], out, width=w, animate=is_anim)

    r2_rows = [
        [("Duration", "l_gray"), (": ", "d_gray"), ("0.82s", "l_blue"), (" | ", "d_gray"), ("Passed", "l_gray"), (": ", "d_gray"), ("4/4", "green")],
        [("2.1-2.4", "d_blue"), (" | ", "d_gray"), ("Read-Only Diagnosis Complete", "l_gray"), (" | ", "d_gray"), ("PASS", "green"), (" ", "l_gray"), ("(0.82s)", "l_blue")],
    ]
    _w(out, th.box_card("GEMMAHARNESS BATCH REPORT (p0_g2)", r2_rows, width=w, stream=out))
    _w(out, th.style("Group 2 complete.", "green", out))
    _pause(is_anim, 2.4)

    # 5. Multi-Cycle Auto-Approval -> Group 3 -> Final Run Report (no next actions!)
    bar.think_sequence(
        [
            "Validating Group 2 diff candidate & backup invariant",
            "Auto-approving suggested Group 3 patch & verification cycle.",
        ],
        "Auto-approving suggested Group 3 patch & verification cycle.",
        step_dur=step_t,
    )
    for _wl in th.wrap_spans([("Auto-Approval", "d_gray"), (": ", "d_gray"), ("Applying Group 2 diagnosis automatically in Group 3 (p0_g3).", "gold")], w):
        _w(out, th.render_spans(_wl, out))
    _w(out, th.render_header("GROUP 3", width=w, stream=out))
    _stream_stage_box("3.1", "Backup & Apply Fix", "PASS", 0.16, [("Applied missing ':' fix on L1031 with backup", "white"), ("3.1_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("3.2", "Verify KB & Math", "PASS", 0.24, [("All KB & math determinism checks GREEN", "white"), ("3.2_OK", "green")], out, width=w, animate=is_anim)
    _stream_stage_box("3.3", "Full AST & SQLite Gate", "PASS", 0.54, [("0 syntax errors, SQLite integrity OK", "white"), ("3.3_OK", "green")], out, width=w, animate=is_anim)

    final_rows = [
        [("Cycles Completed", "l_gray"), (": ", "d_gray"), ("3", "d_blue"), (" | ", "d_gray"), ("Total Duration", "l_gray"), (": ", "d_gray"), ("3.18s", "l_blue"), (" | ", "d_gray"), ("Status", "l_gray"), (": ", "d_gray"), ("ALL PASS", "green")],
        "---",
        [("• Group 1 (p0_g1)", "orange"), (": ", "d_gray"), ("Audited harness & isolated SyntaxError in Stage 1.3 (L1031).", "white")],
        [("• Group 2 (p0_g2)", "orange"), (": ", "d_gray"), ("Executed user-revised read-only AST diagnosis (4/4 PASS).", "white")],
        [("• Group 3 (p0_g3)", "orange"), (": ", "d_gray"), ("Auto-approved patch & verified full KB + AST gate (3/3 PASS).", "white")],
        "---",
        [("Summary", "l_gray"), (": ", "d_gray"), ("All requested checks and repairs accomplished cleanly.", "green")],
    ]
    _w(out, th.box_card("FINAL RUN REPORT (Cycles 1-3 Complete)", final_rows, width=w, stream=out))
    _pause(is_anim, 3.6)

    # 6. Live $$ Batch Paste Run
    _w(out, "")
    for ln in th.wrap_plain_text("Now demonstrating a $$ batch paste run with script creation.", w):
        _w(out, th.style(ln, "gold", out))
    _pause(is_anim, 1.2)
    tmp_dir = tempfile.mkdtemp(prefix="gemma_demo_")
    old_cwd = os.getcwd()
    try:
        os.chdir(tmp_dir)
        _sc_d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts')
        os.makedirs(_sc_d, exist_ok=True)
        broken_path = os.path.join(tmp_dir, 'demo_tour_broken.py')
        _sc_broken = os.path.join(_sc_d, 'demo_tour_broken.py')
        for _bp in (broken_path, _sc_broken):
            with open(_bp, 'w', encoding='utf-8') as bfh:
                bfh.write("def check_val(x)\n    if x = 1:\n        return x\n")

        batch_cmd = '$create -c -r :demo_tour_calc.py [[import math\nprint("DEMO_CALC=" + str(math.isqrt(1764)))]] $$ $grep "DEMO_CALC" :demo_tour_calc.py $$ $deps :demo_tour_calc.py'
        _type_prompt(1, batch_cmd, out, width=w, animate=is_anim)
        _w(out, ide.handle_ide_line(batch_cmd, width=w, stream=out, animate=is_anim))
        _pause(is_anim, 3.2)

        _type_prompt(2, "$$refactorcode :demo_tour_broken.py", out, width=w, animate=is_anim)
        _w(out, skills.handle_refactor_command("$$refactorcode :demo_tour_broken.py", width=w, animate=is_anim, stream=out))
        _pause(is_anim, 3.2)
        _type_prompt(2, "1", out, width=w, animate=is_anim, post_pause=0.0)
        _w(out, skills.resolve_pending_refactor("1", stream=out))
        _pause(is_anim, 2.2)
    finally:
        os.chdir(old_cwd)
        _sc_c = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts')
        for _rd in (tmp_dir, _sc_c):
            for fn in ('demo_tour_calc.py', 'demo_tour_broken.py', 'demo_tour_broken.py.bak'):
                fp = os.path.join(_rd, fn)
                if os.path.isfile(fp): os.remove(fp)
        try:
            os.rmdir(tmp_dir)
        except OSError:
            pass

    # 7. Interactive /token (Menu -> 1) and /history (Menu -> 1)
    _w(out, "")
    _type_prompt(1, "/token", out, width=w, animate=is_anim)
    _w(out, views.render_token_menu("", width=w, stream=out, show_header=True))
    _pause(is_anim, 2.4)
    _type_prompt(1, "1", out, width=w, animate=is_anim, post_pause=0.0)
    _w(out, views.render_token_menu("1", width=w, stream=out, show_header=False))
    _pause(is_anim, 3.8)

    _w(out, "")
    _type_prompt(2, "/history", out, width=w, animate=is_anim)
    _w(out, views.render_history_menu("", width=w, stream=out, show_header=True))
    _pause(is_anim, 2.4)
    _type_prompt(2, "1", out, width=w, animate=is_anim, post_pause=0.0)
    _w(out, views.render_history_menu("1", width=w, stream=out, show_header=False))
    _pause(is_anim, 3.0)

    _w(out, "")
    _w(out, th.style("...demo complete", "gold", out))
    _pause(is_anim, 1.0)
    return 0

def run_demo_tour(*args, **kwargs):
    _snap = _b40_save_ide_state()
    try:
        return _run_demo_tour_inner(*args, **kwargs)
    finally:
        _b40_restore_ide_state(_snap)
