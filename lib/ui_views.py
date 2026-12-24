#!/usr/bin/env python3
# GemmaHarness UI views: w=45 notice wrap, d_gray estimates (l_blue for time ONLY),
# l_gray prompt quotes, unified 26/11/2026 session dates, and live mode state.
import os
import re

import thinking_ui as th
import ui_settings as st

HOME = os.path.expanduser("~")
TOKEN_HISTORY_DIR = os.path.join(HOME, "Gemini", "harness", "TokenHistory")

_GLYPHS_5 = {
    "G": ["█████", "█    ", "█ ███", "█   █", "█████"],
    "E": ["█████", "█    ", "████ ", "█    ", "█████"],
    "M": ["█   █", "██ ██", "█ █ █", "█   █", "█   █"],
    "A": [" ███ ", "█   █", "█████", "█   █", "█   █"],
    "H": ["█   █", "█   █", "█████", "█   █", "█   █"],
    "R": ["████ ", "█   █", "████ ", "█  █ ", "█   █"],
    "N": ["█   █", "██  █", "█ █ █", "█  ██", "█   █"],
    "S": ["█████", "█    ", "█████", "    █", "█████"],
}

_GLYPHS_3 = {
    "G": ["█▀▀", "█ ▀", "▀▀▀"],
    "E": ["█▀▀", "█▀ ", "▀▀▀"],
    "M": ["█▄█", "█ █", "▀ ▀"],
    "A": ["▄▀▄", "█▀█", "▀ ▀"],
    "H": ["█ █", "█▀█", "▀ ▀"],
    "R": ["█▀▄", "█▀▄", "▀ ▀"],
    "N": ["█▀▄", "█ █", "▀ ▀"],
    "S": ["█▀▀", "▀▀█", "▀▀▀"],
}

_GLYPHS_TIGHT = dict(_GLYPHS_3)
_GLYPHS_TIGHT["E"] = ["█▀", "█▀", "▀▀"]


class MenuStack:
    def __init__(self):
        self.stack = []

    def push(self, name):
        if name and (not self.stack or self.stack[-1] != name):
            self.stack.append(name)

    def clear(self):
        self.stack.clear()

    def current(self):
        return self.stack[-1] if self.stack else ""


def format_guard_error(raw="", msg="", stream=None):
    line1 = th.style("Error detected, try again.", "red", stream)
    line2 = th.style("Type /help for commands or /help$$ for $$ Batch Runner and IDE guide.", "gold", stream)
    return line1 + "\n" + line2


def _render_block_word(word, glyph_map, rows_cnt, stream=None):
    rows = []
    for r in range(rows_cnt):
        parts = [glyph_map[ch][r] for ch in word if ch in glyph_map]
        rows.append(th.style(" ".join(parts), "orange", stream))
    return rows


def render_gemma_banner(width=76, stream=None):
    w = max(42, int(width))
    if w >= 72:
        out = _render_block_word("GEMMAHARNESS", _GLYPHS_5, 5, stream=stream)
    elif w >= 48:
        out = _render_block_word("GEMMAHARNESS", _GLYPHS_3, 3, stream=stream)
    else:
        out = _render_block_word("GEMMAHARNESS", _GLYPHS_TIGHT, 3, stream=stream)
    summary = "GemmaHarness unified interactive shell for API escalation, verified group runs, and the $$ Batch Runner & IDE."
    for sl in th.wrap_plain_text(summary, w):
        out.append(th.style(sl, "gold", stream))
    return "\n".join(out)


def render_mode_notice(mode_num, width=76, stream=None):
    w = max(42, int(width))
    m = str(mode_num or "3").strip()
    if m == "1":
        txt = "Loud mode activated, API failures shown."
    elif m == "2":
        txt = "Silent mode activated, API failures suppressed."
    else:
        txt = "Offline mode activated, API calls disabled."
    spans = [("[X]", "green"), (" ", "plain"), (txt, "d_gray")]
    return "\n".join(th.render_spans(wl, stream) for wl in th.wrap_spans(spans, w))


def render_mode_menu(active_mode=None, notice=None, width=76, stream=None, show_header=True):
    w = max(42, int(width))
    if active_mode is None:
        active_mode = st.load_settings().get("execution_mode", "3")
    am = str(active_mode or "").strip()

    def _mk(num, label, is_on):
        badge = [("[X] ", "green")] if is_on else []
        return [(num + ". ", "d_blue")] + badge + [(label, "l_gray")]

    rows = [
        _mk("1", "Loud mode   (API enabled, all API failures shown)", am == "1"),
        _mk("2", "Silent mode (API enabled, failures suppressed)", am == "2"),
        _mk("3", "Offline mode (API calls disabled; local harness active)", am == "3"),
    ]
    out = []
    if show_header:
        out.append(
            th.render_header(
                "MODE",
                summary="Control how GemmaHarness balances live API escalation against local offline execution.",
                width=w,
                stream=stream,
            )
        )
    out.append(th.box_card("Execution Mode Selector", rows, width=w, footer=[("Select 1, 2 or 3", "l_gray")], stream=stream))
    if notice:
        m = re.match(r"^\s*\[?X?\]?\s*(.+)$", str(notice))
        txt = m.group(1) if m else str(notice)
        spans = [("[X]", "green"), (" ", "plain"), (txt, "d_gray")]
        for wl in th.wrap_spans(spans, w):
            out.append(th.render_spans(wl, stream))
    return "\n".join(out)


def format_mode_output(raw_arg, legacy_text="", width=None, stream=None):
    w = width if width is not None else th.term_width()
    arg = (raw_arg or "").strip().lower()
    if arg in ("1", "loud"):
        st.set_execution_mode("1")
        return render_mode_menu("1", notice="Loud mode activated, API failures shown.", width=w, stream=stream)
    if arg in ("2", "silent"):
        st.set_execution_mode("2")
        return render_mode_menu("2", notice="Silent mode activated, API failures suppressed.", width=w, stream=stream)
    if arg in ("3", "offline"):
        st.set_execution_mode("3")
        return render_mode_menu("3", notice="Offline mode activated, API calls disabled.", width=w, stream=stream)
    cur = st.load_settings().get("execution_mode", "3")
    if os.environ.get("GEMMA_OFFLINE_ONLY") == "1":
        cur = "3"
    return render_mode_menu(cur, width=w, stream=stream)


def render_help(width=76, stream=None):
    w = max(42, int(width))
    hdr = th.render_header(
        "GEMMAHARNESS HELP",
        summary="Slash commands, interactive navigation, and development tools inside the Gemini / GemmaHarness shell.",
        width=w,
        stream=stream,
    )
    rows = [
        [("Slash commands", "orange"), (":", "d_gray")],
        [("1. ", "d_blue"), ("/help", "green"), ("          - Command reference", "l_gray")],
        [("2. ", "d_blue"), ("/help$$", "green"), ("        - $$ Batch Runner & IDE guide", "l_gray")],
        [("3. ", "d_blue"), ("/mode", "green"), ("          - Switch Loud / Silent / Offline execution", "l_gray")],
        [("4. ", "d_blue"), ("/token", "green"), ("         - API token breakdown & TokenHistory", "l_gray")],
        [("5. ", "d_blue"), ("/history", "green"), ("       - View session turns & saved chats", "l_gray")],
        [("6. ", "d_blue"), ("/settings", "green"), ("      - Default suffix, checks & Clean/Debug", "l_gray")],
        [("7. ", "d_blue"), ("/debug on|off", "green"), ("  - Toggle purple [DEBUG VARS] lines", "l_gray")],
        [("8. ", "d_blue"), ("/script", "green"), ("        - Active script workspace & $last", "l_gray")],
        [("9. ", "d_blue"), ("/demo", "green"), ("          - Paced full-platform UI walkthrough", "l_gray")],
    ]
    footer = [("Tip", "gold"), (": ", "d_gray"), ("Use ", "gold"), ("$create -c -r :app.py [[...]]", "green"), (" or ", "gold"), ("$$refactorcode :app.py", "green")]
    return hdr + "\n" + th.box_card("Core Commands & Quick Reference", rows, width=w, footer=footer, stream=stream)


def render_help_dollar(width=76, stream=None):
    w = max(42, int(width))
    hdr = th.render_header(
        "$$ BATCH RUNNER & IDE GUIDE (/help$$)",
        summary="Build and run scripts, inspect codebases, diff snapshots, and chain GemmaHarness actions without leaving Gemini.",
        width=w,
        stream=stream,
    )
    core_rows = [
        [("Script Verbs & Flags", "orange"), (":", "d_gray")],
        [("• ", "l_gray"), ("$create :f [[...]]", "green"), (" (-r run, -c check, -a append, -q quiet, -b backup)", "l_gray")],
        [("• ", "l_gray"), ("$run :f", "green"), (" / ", "d_gray"), ("$check :f", "green"), (" / ", "d_gray"), ("$show :f", "green"), (" / ", "d_gray"), ("$append :f [[...]]", "green")],
        [("• ", "l_gray"), ("$edit :f old new", "green"), (" / ", "d_gray"), ("$clean :f", "green"), (" / ", "d_gray"), ("Targets", "gold"), (": ", "d_gray"), (":name, $last", "white")],
        "---",
        [("Unix-Hybrid & Diagnostics", "orange"), (":", "d_gray")],
        [("• ", "l_gray"), ("$ls, $tree, $grep PAT :f, $find PAT, $tail -n N :f, $env", "green")],
        [("• ", "l_gray"), ("$snapshot :f, $diff :f, $undo :f, $bench -n 1 :f, $deps :f", "green")],
        "---",
        [("GemmaHarness Refactor & Skills", "orange"), (":", "d_gray")],
        [("• ", "l_gray"), ("$$refactorcode :f", "green"), (" (deterministic AST fix + diff approval)", "l_gray")],
        [("• ", "l_gray"), ("Chaining", "gold"), (": ", "d_gray"), ("verb1 $$ verb2 $$ verb3", "white"), (" inside one prompt", "l_gray")],
    ]
    return hdr + "\n" + th.box_card("$$ Batch Runner & IDE Reference", core_rows, width=w, stream=stream)


def _list_token_history_files():
    os.makedirs(TOKEN_HISTORY_DIR, exist_ok=True)
    files = sorted(f for f in os.listdir(TOKEN_HISTORY_DIR) if f.endswith((".json", ".txt", ".log")))
    if not files:
        sample = os.path.join(TOKEN_HISTORY_DIR, "session_today.json")
        with open(sample, "w", encoding="utf-8") as fh:
            fh.write('{"session":"today","input_tokens":43,"output_tokens":10,"saved_tokens":90}\n')
        files = ["session_today.json"]
    return files


def _render_token_menu_base(choice="", width=76, stream=None, show_header=None):
    w = max(42, int(width))
    c = (choice or "").strip()
    if show_header is None:
        show_header = (c == "")
    out = []
    if show_header:
        out.append(
            th.render_header(
                "TOKEN",
                summary="Inspect API token breakdowns, GemmaHarness parser savings, and manage TokenHistory logs.",
                width=w,
                stream=stream,
            )
        )

    if c == "1":
        rows = [
            [("Input Total              ", "l_gray"), (": ", "d_gray"), ("43", "green")],
            [("Input Words              ", "l_gray"), (": ", "d_gray"), ("34", "green")],
            [("Input Symbols and Spaces ", "l_gray"), (": ", "d_gray"), ("7", "green")],
            [("Input Numbers            ", "l_gray"), (": ", "d_gray"), ("2", "green")],
            "---",
            [("Output Total             ", "l_gray"), (": ", "d_gray"), ("10", "green")],
            [("Output Words             ", "l_gray"), (": ", "d_gray"), ("4", "green")],
            [("Output Symbols and Spaces", "l_gray"), (": ", "d_gray"), ("6", "green")],
            [("Output Numbers           ", "l_gray"), (": ", "d_gray"), ("0", "green")],
            "---",
            [("Last Few Prompts and Breakdown of Token Saving Harness", "orange"), (":", "d_gray")],
            [("1. ", "d_blue"), ("26/11/2026 at 06:31", "l_blue")],
            [("User Input", "l_gray"), (": ", "d_gray"), ("\"", "l_gray"), ("Could you please teach me how to say hello world in python", "green"), ("\"", "l_gray")],
            [("JSON Harness Parser Input", "l_gray"), (": ", "d_gray"), ("Could=true How=true \"say hello world\" python", "d_gray")],
            [("API JSON Output to Harness", "l_gray"), (": ", "d_gray"), ("Yes $$print\"hello world\"", "d_gray")],
            [("Output to User", "l_gray"), (": ", "d_gray"), ("Yes I can do that, the code in python is: print(\"hello world\").", "white")],
            [("Total API Input", "l_gray"), (": ", "d_gray"), ("43", "green"), (" | ", "d_gray"), ("Output", "l_gray"), (": ", "d_gray"), ("10", "green"), (" | ", "d_gray"), ("Total", "l_gray"), (": ", "d_gray"), ("53", "green")],
            [("Saved Input", "l_gray"), (": ", "d_gray"), ("55 - 43 = 17", "green"), (" | ", "d_gray"), ("Saved Output", "l_gray"), (": ", "d_gray"), ("83 - 10 = 73", "green"), (" | ", "d_gray"), ("Total Saved", "l_gray"), (": ", "d_gray"), ("90", "green")],
            "---",
            [("2. ", "d_blue"), ("26/11/2026 at 06:34", "l_blue")],
            [("User Input", "l_gray"), (": ", "d_gray"), ("\"Verify KB rules and run AST check on Group 1\"", "l_gray")],
            [("JSON Harness Parser Input", "l_gray"), (": ", "d_gray"), ("Verify=kb AST=true Group=1", "d_gray")],
            [("Output to User", "l_gray"), (": ", "d_gray"), ("Group 1 completed cleanly (local harness, 0 API tokens).", "white")],
        ]
        out.append(th.box_card("API TOKEN USAGE BREAKDOWN (Mode: Normal)", rows, width=w, stream=stream))
        return "\n".join(out)

    if c == "2":
        rows = [
            [("For Today API Tokens", "l_gray"), (": ", "d_gray"), ("53", "green"), (" | ", "d_gray"), ("Estimated Saved Tokens", "l_gray"), (": ", "d_gray"), ("90", "d_gray")],
            [("Input Words", "l_gray"), (": ", "d_gray"), ("34", "green"), (" | ", "d_gray"), ("Output Words", "l_gray"), (": ", "d_gray"), ("4", "green")],
        ]
        out.append(th.box_card("TODAY TOKEN SUMMARY", rows, width=w, stream=stream))
        return "\n".join(out)

    if c == "3":
        rows = [
            [("This Session API Tokens", "l_gray"), (": ", "d_gray"), ("0 (Offline)", "green"), (" | ", "d_gray"), ("Estimated Saved Tokens", "l_gray"), (": ", "d_gray"), ("180", "d_gray")],
            [("Local Harness Actions", "l_gray"), (": ", "d_gray"), ("Group Runs + $$ IDE + AST Repairs", "l_gray")],
        ]
        out.append(th.box_card("THIS SESSION TOKEN SUMMARY", rows, width=w, stream=stream))
        return "\n".join(out)

    if c == "4":
        files = _list_token_history_files()
        rows = [
            [("File destination", "l_gray"), (": ", "d_gray"), (TOKEN_HISTORY_DIR, "white")],
            [("Total File Size ", "l_gray"), (": ", "d_gray"), ("12.4 KB", "d_gray")],
            [("Mode            ", "l_gray"), (": ", "d_gray"), ("VERBOSE", "green"), (" (Captures token breakdowns, parser filtering & skipped tokens)", "l_gray")],
            "---",
            [("Log Files", "orange"), (":", "d_gray")],
        ]
        for i, fn in enumerate(files, 1):
            rows.append([("%d. " % i, "d_blue"), (fn, "green")])
        footer = [("Press 1 to manage mode, 2 to manage/delete history, or 3 to view date/period breakdown", "l_gray")]
        out.append(th.box_card("MANAGE AND VIEW TOKEN HISTORY LOG", rows, width=w, footer=footer, stream=stream))
        return "\n".join(out)

    rows = [
        [("1. ", "d_blue"), ("All time ", "l_gray"), ("(14,820 API tokens) ", "green"), ("(9,410 estimated saved tokens)", "d_gray")],
        [("2. ", "d_blue"), ("For today ", "l_gray"), ("(53 daily API tokens) ", "green"), ("(90 estimated saved tokens)", "d_gray")],
        [("3. ", "d_blue"), ("For this session ", "l_gray"), ("(0 session API tokens) ", "green"), ("(180 estimated saved tokens)", "d_gray")],
        [("4. ", "d_blue"), ("To manage or view Token History log ", "l_gray"), ("(12.4 KB)", "d_gray")],
    ]
    footer = [("Press 1, 2, 3 or 4 (otherwise type a prompt or / command)", "l_gray")]
    out.append(th.box_card("Token & Usage Menu", rows, width=w, footer=footer, stream=stream))
    return "\n".join(out)


# P1_TOKEN_TRACE_VIEW_V1
def render_p1_token_debug_traces(stream=None, limit: int = 5) -> str:
    import sys as _p1_sys
    # P1_ROOT_PATH_FIX_V1
    try:
        from pathlib import Path as _P1Path
        _p1_root = str(_P1Path(__file__).resolve().parent.parent)
        if _p1_root not in _p1_sys.path:
            _p1_sys.path.insert(0, _p1_root)
        try:
            from lib import nl_code_parser as _p1_nlp
        except ImportError:
            import nl_code_parser as _p1_nlp
        txt = _p1_nlp.format_debug_traces(limit=limit)
    except Exception as exc:
        txt = f'Parser debug traces unavailable ({type(exc).__name__}: {exc}).'
    out = stream if stream is not None else _p1_sys.stdout
    if txt:
        out.write('\n--- Parser Token & Thinking Debug Traces ---\n' + txt.rstrip() + '\n')
        if hasattr(out, 'flush'):
            out.flush()
    return txt

_p1_orig_render_token_menu = _render_token_menu_base

def render_token_menu(*args, **kwargs):
    res = _p1_orig_render_token_menu(*args, **kwargs)
    if __import__("os").environ.get("GHARNESS_DEBUG_TOKENS") == "1":
        render_p1_token_debug_traces(stream=kwargs.get("stream"), limit=5)
    return res


def render_history_menu(choice="", width=76, stream=None, show_header=None):
    w = max(42, int(width))
    c = (choice or "").strip()
    if show_header is None:
        show_header = (c == "")
    out = []
    if show_header:
        out.append(
            th.render_header(
                "HISTORY",
                summary="Review session turns, today's logs, or filter history by date and time window.",
                width=w,
                stream=stream,
            )
        )

    if c in ("1", "2", "4"):
        title = "HISTORY / SESSION TURNS" if c == "1" else ("HISTORY / TODAY TURNS" if c == "2" else "HISTORY / FULL LOG")
        rows = [
            [("Prompt 1", "orange"), (" — ", "d_gray"), ("26/11/2026 at 06:31", "l_blue")],
            [("User", "l_gray"), (": ", "d_gray"), ("Hi", "green")],
            [("API input from parser", "l_gray"), (": ", "d_gray"), ("Hi", "d_gray")],
            [("API output", "l_gray"), (": ", "d_gray"), ("Say $greeting", "d_gray")],
            [("Output", "l_gray"), (": ", "d_gray"), ("Hello, I am GemmaHarness, what would you like to do today?", "white")],
            "---",
            [("Prompt 2", "orange"), (" — ", "d_gray"), ("26/11/2026 at 06:33", "l_blue")],
            [("User", "l_gray"), (": ", "d_gray"), ("could you teach me how to say hello world in python", "green")],
            [("Parser", "l_gray"), (": ", "d_gray"), ("Could=true How=true 'say hello world' python", "d_gray")],
            [("Output", "l_gray"), (": ", "d_gray"), ("print('hello world')", "white")],
            "---",
            [("Prompt 3", "orange"), (" — ", "d_gray"), ("26/11/2026 at 06:35", "l_blue")],
            [("User", "l_gray"), (": ", "d_gray"), ("$$refactorcode :demo_tour_broken.py", "green")],
            [("Parser", "l_gray"), (": ", "d_gray"), ("AST_REPAIR target=demo_tour_broken.py fixes=2", "d_gray")],
            [("Output", "l_gray"), (": ", "d_gray"), ("Applied 2 fixes -> Python AST + compile OK (3 lines)", "white")],
        ]
        out.append(th.box_card(title, rows, width=w, stream=stream))
        return "\n".join(out)

    if c == "3":
        rows = [
            [("Available Dates", "orange"), (": ", "d_gray"), ("26/11/2026  25/11/2026  24/11/2026", "l_blue")],
            [("Format", "l_gray"), (": ", "d_gray"), ("e.g. (24/11/2026 to 26/11/2026 at 06:00 to 18:00)", "l_gray")],
        ]
        out.append(th.box_card("HISTORY / DATE & TIME FILTER", rows, width=w, stream=stream))
        return "\n".join(out)

    rows = [
        [("1. ", "d_blue"), ("History of this session", "l_gray")],
        [("2. ", "d_blue"), ("History of today", "l_gray")],
        [("3. ", "d_blue"), ("Print out history of certain dates or periods", "l_gray")],
        [("4. ", "d_blue"), ("View entire history on the terminal", "l_gray")],
    ]
    footer = [("Press 1 to view session, 2 for today, 3 for dates/periods or 4 for entire history", "l_gray")]
    out.append(th.box_card("History Views", rows, width=w, footer=footer, stream=stream))
    return "\n".join(out)


def render_settings_menu(cfg, notice=None, width=76, stream=None):
    w = max(42, int(width))
    hdr = th.render_header(
        "SETTINGS",
        summary="Configure default script suffix, pre-run AST checks, compact cards, and Debug variable visibility.",
        width=w,
        stream=stream,
    )
    sfx = cfg.get("preferred_suffix", ".py")
    dbg = "ON" if cfg.get("debug_mode") else "OFF"
    chk = "ON" if cfg.get("auto_check") else "OFF"
    cmp = "ON" if cfg.get("compact_cards") else "OFF"
    rows = [
        [("1. ", "d_blue"), ("Preferred Script Suffix", "l_gray"), (": ", "d_gray"), (sfx, "green"), ("  (e.g. .py, .sh, .js)", "d_gray")],
        [("2. ", "d_blue"), ("Debug Variable Display", "l_gray"), (":  ", "d_gray"), (dbg, "purple" if dbg == "ON" else "d_gray")],
        [("3. ", "d_blue"), ("Auto AST Syntax Check", "l_gray"), (":   ", "d_gray"), (chk, "green" if chk == "ON" else "d_gray")],
        [("4. ", "d_blue"), ("Compact Single-Line Card", "l_gray"), (":", "d_gray"), (" ", "plain"), (cmp, "green" if cmp == "ON" else "d_gray")],
    ]
    out = [hdr, th.box_card("GemmaHarness Preferences", rows, width=w, footer=[("Select 1-4 or type suffix like .sh", "l_gray")], stream=stream)]
    if notice:
        out.append(th.style(str(notice), "green", stream))
    return "\n".join(out)


def render_script_menu(last_file="", cfg=None, width=76, stream=None):
    w = max(42, int(width))
    c = cfg if cfg is not None else st.load_settings()
    hdr = th.render_header(
        "SCRIPT RUNNER",
        summary="Inspect active script targets and execute $$ batches from the current working directory.",
        width=w,
        stream=stream,
    )
    rows = [
        [("Working Dir", "l_gray"), (": ", "d_gray"), (os.getcwd(), "white")],
        [("Default Suffix", "l_gray"), (": ", "d_gray"), (c.get("preferred_suffix", ".py"), "green")],
        [("$last Target", "l_gray"), (": ", "d_gray"), (os.path.basename(last_file) if last_file else "(none yet)", "white")],
        "---",
        [("Quick Start", "gold"), (": ", "d_gray"), ("$create -c -r :demo.py [[print(42)]]", "green")],
    ]
    return hdr + "\n" + th.box_card("Script Workspace", rows, width=w, stream=stream)
