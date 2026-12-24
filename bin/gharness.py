#!/usr/bin/env python3
import re
import argparse
import json
import os
import subprocess
import sys
from typing import Dict, List, Optional

LIB_DIR = os.path.expanduser("~/Gemini/harness/lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from io_parser import (
    sanitize_prompt,
    compact_prompt_text,
    inspect_batch_size,
    save_batch_artifact,
    build_large_batch_guidance,
    parse_input_to_json,
    parse_output_to_natural,
)
from notes_store import write_note, read_note, find_notes, compact_index_summary
from file_writer import write_sandbox_file
from token_tracker import summarize_basic, summarize_advanced, USAGE_LOG
from session_store import (
    load_settings,
    save_settings,
    save_chat_session,
    list_saved_chats,
    load_chat_session,
    build_local_summary,
    tail_file,
    SESSIONS_DIR,
)
from harness_runner import create_and_run_group, find_latest_cycle_log, extract_cycle_summary
from gemini_client import call_gemini, DEFAULT_MODEL

CUSTOM_TEST_SCRIPT = os.path.expanduser("~/Gemini/harness/tests/custom_gemini_test.sh")
HINT_TEXT = "Paste your prompt here , or / for commands."
SLASH_LIST_TEXT = "Slash commands: /new  /chat  /chatsave  /settings  /summarise  /tokens  /navigate  /history  /mode  /help"
GOODBYE_TEXT = "Goodbye! Harness session closed cleanly. See you next time."

# Exact palette locked per specification:
# - "Welcome to GemmaHarness" -> orange
# - "built" -> yellow/gold
# - "developers" -> Google-logo multi-color, repeated identically for "by developers"
# - "/help" and API output -> white with dark-gray fallback
COLOR_MAP = {
    "orange": "\033[38;5;208m",
    "gold": "\033[38;5;220m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "red": "\033[31m",
    "green": "\033[32m",
    "white": "\033[97m",
    "darkgray": "\033[90m",
    "grey": "\033[90m",
    "reset": "\033[0m",
}

GOOGLE_DEV_COLORS = ["blue", "red", "gold", "blue", "green", "red", "blue", "red", "gold", "green"]


def colorize(text: str, cname: str) -> str:
    if not sys.stdout.isatty():
        return text
    code = COLOR_MAP.get(cname, "")
    rst = COLOR_MAP["reset"] if code else ""
    return f"{code}{text}{rst}"


def style_developers_word(word: str) -> str:
    if not sys.stdout.isatty():
        return word
    return "".join(
        colorize(ch, GOOGLE_DEV_COLORS[i % len(GOOGLE_DEV_COLORS)])
        for i, ch in enumerate(word)
    )


def print_welcome() -> None:
    title = colorize("Welcome to GemmaHarness", "orange")
    built_word = colorize("built", "gold")
    devs_1 = style_developers_word("developers")
    devs_2 = style_developers_word("developers")
    print(f"{title} , {built_word} for {devs_1} by {devs_2}.")


def print_api_output(text: str) -> None:
    if not sys.stdout.isatty():
        print(text)
        return
    # White primary output with dark-gray fallback if bright white is suppressed
    print(f"\033[97m{text}\033[0m")


def print_goodbye() -> None:
    print(colorize(GOODBYE_TEXT, "darkgray"))


def read_line_with_ephemeral_hint(prefix_str: str, hint_str: str = ""):
    return g1_read_line(prefix_str, hint_str)

def run_custom_test() -> int:
    if not os.path.isfile(CUSTOM_TEST_SCRIPT):
        print(f"Missing test script: {CUSTOM_TEST_SCRIPT}", file=sys.stderr)
        return 1
    try:
        proc = subprocess.run(["bash", CUSTOM_TEST_SCRIPT], timeout=60)
        return proc.returncode
    except Exception as e:
        print(f"Test runner error: {e}", file=sys.stderr)
        return 1



# G4_OFFLINE_DEFAULT_GUARD
def _g4_force_offline_env():
    import os
    os.environ.setdefault('GEMMA_OFFLINE_ONLY', '1')
    os.environ.setdefault('HARNESS_OFFLINE', '1')
def handle_text_input(
    raw_text: str,
    model: str = DEFAULT_MODEL,
    target: str = "",
    use_cache: bool = False,
    context_summary: str = "",
    session_messages: List[Dict[str, str]] = None,
) -> int:
    try:
        _g4_force_offline_env()
        raw_len = len(raw_text or "")
        cleaned = sanitize_prompt(raw_text)
        if not cleaned:
            return 0

# === G10_DIRECTIVE_OFFLINE_INTERCEPT ===
        try:
            import dollar_directives as _g28_d
            _cand_text = raw_text if (_g28_d.has_project_directives(raw_text or "")) else cleaned
            if _g28_d.has_project_directives(_cand_text):
                _ok, _msg = _g28_d.execute_dollar_batch(_cand_text)
                if _msg:
                    print(_msg)
                    if session_messages is not None:
                        session_messages.append({"role": "user", "text": _cand_text[:240]})
                        session_messages.append({"role": "assistant", "text": _msg[:1000]})
                    return 0 if _ok else 1
        except Exception as _g10_exc:
            print(f"[g10-intercept-warn] {_g10_exc}", file=sys.stderr)

        is_large, meta = inspect_batch_size(cleaned)
        if is_large:
            art_path = save_batch_artifact(cleaned)
            print_api_output(build_large_batch_guidance(meta, art_path))
            return 0

        compacted = compact_prompt_text(cleaned)
        idx = compact_index_summary()
        q_json = parse_input_to_json(cleaned, op="ask", target=target, context_summary=context_summary)
        _off_env = (os.environ.get("GEMMA_OFFLINE_ONLY") == "1") or (os.environ.get("HARNESS_OFFLINE") == "1")
        _off_disc = False
        _hgui_rt = None
        try:
            import harness_group_ui as _hgui_rt
            _off_disc = bool(_hgui_rt.is_api_disconnected())
        except Exception:
            _hgui_rt = None
        if (_off_env or _off_disc) and _hgui_rt is not None and hasattr(_hgui_rt, "route_with_mode_policy"):
            _rt = _hgui_rt.route_with_mode_policy(cleaned, mode_state="offline", api_available=False)
            res = {"ok": True, "mode": _rt.get("route", "offline_local"), "model": model, "text": _rt.get("result", ""), "usage": {}}
        else:
            res = call_gemini(
                q_json,
                idx,
                model=model,
                dry_run_if_missing_key=True,
                use_cache=use_cache,
                raw_in_chars=raw_len,
            )
        out = parse_output_to_natural(res.get("text", ""))
        print_api_output(out)
        if session_messages is not None:
            session_messages.append({"role": "user", "text": compacted})
            session_messages.append({"role": "assistant", "text": out})

        usage = res.get("usage") or {}
        if usage:
            pt = usage.get("promptTokenCount", 0)
            ct = usage.get("candidatesTokenCount", 0)
            tt = usage.get("totalTokenCount", 0)
            print(f"[tokens: prompt={pt} out={ct} total={tt} | mode={res.get('mode')}]", file=sys.stderr)
        return 0 if res.get("ok") else 1
    except Exception as e:
        print(f"[recovered] Harness handled input error safely: {e}", file=sys.stderr)
        return 0


# === G1_GUARD_AND_EDITOR_BEGIN ===
import json as _g41_json
import os as _g41_os
import re as _g41_re
import select as _g41_select
import subprocess as _g41_subprocess

_G41_HISTORY_FILE = _g41_os.path.expanduser("~/.gemini/harness_history.json")
_G41_BLOCKED_HISTORY_TOKENS = (
    "batch_row_0123456789",
    "row_item_0123456789",
    "line_payload_0123456789",
    "short_paste_item_",
)
_G1_SLASH_CMDS = {
    "/", "/help", "/exit", "/quit", "/new", "/chat", "/chatsave",
    "/settings", "/summarise", "/summarize", "/tokens", "/navigate", "/history", "/mode"
}
_G2_ANSI_RE = _g41_re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]|\x1B\][^\x07]*(\x07|\x1B\\)")
_G5_BATCH_CHAR_THRESHOLD = 1000
_G41_CLIPBOARD = ""

def _g41_copy_to_clipboard(text: str) -> bool:
    global _G41_CLIPBOARD
    if not text:
        return False
    _G41_CLIPBOARD = text
    for cmd in (
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["wl-copy"],
    ):
        try:
            proc = _g41_subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                stdout=_g41_subprocess.DEVNULL,
                stderr=_g41_subprocess.DEVNULL,
                timeout=1.0,
            )
            if proc.returncode == 0:
                return True
        except Exception:
            continue
    return True

def _g41_sanitize_history_entry(entry: str) -> str:
    if not isinstance(entry, str):
        return ""
    s = entry.strip()
    if not s:
        return ""
    if any(tok in s for tok in _G41_BLOCKED_HISTORY_TOKENS):
        return ""
    # G12_PRESERVE_BATCH_HISTORY_V1
    _is_cmd = ('$$' in s or 'writescript' in s.lower() or 'appendscript' in s.lower() or ('[[' in s and ']]' in s))
    if len(s) >= _G5_BATCH_CHAR_THRESHOLD and not _is_cmd:
        line_cnt = s.count("\n") + 1
        return f"[BATCH PASTE: {len(s):,} chars, {line_cnt:,} lines]"
    _norm = s.replace(chr(13) + chr(10), chr(10)).replace(chr(13), chr(10)).strip()
    _low = _norm.lower()
    if _low in ("/exit", "/quit"):
        return ""
    if _norm.startswith('[[') and ']]' not in _norm:
        return ''
    if _is_cmd and (chr(10) in _norm or len(_norm) > 240):
        if len(_norm) > 2000 or _norm.count(chr(10)) > 25:
            return f"[BATCH CMD: {len(_norm):,} chars, {_norm.count(chr(10))+1:,} lines]"
        return _norm
    # G17_SAFE_HISTORY_SANITIZE
    _flat = _norm.replace(chr(10), ' ').strip()
    return _flat[:240]

def _g41_load_history() -> list:
    try:
        if _g41_os.path.isfile(_G41_HISTORY_FILE):
            with open(_G41_HISTORY_FILE, "r", encoding="utf-8") as fh:
                data = _g41_json.load(fh)
            if isinstance(data, list):
                cleaned = []
                for x in data:
                    sx = _g41_sanitize_history_entry(x)
                    if sx and (not cleaned or cleaned[-1] != sx):
                        cleaned.append(sx)
                return cleaned[-200:]
    except Exception:
        pass
    return []

def _g41_save_history(items: list) -> None:
    try:
        parent = _g41_os.path.dirname(_G41_HISTORY_FILE)
        if parent:
            _g41_os.makedirs(parent, exist_ok=True)
        tmp_path = _G41_HISTORY_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            _g41_json.dump(items[-200:], fh, ensure_ascii=False, indent=2)
        _g41_os.replace(tmp_path, _G41_HISTORY_FILE)
    except Exception:
        pass

_G1_INPUT_HISTORY = _g41_load_history()

def g1_visible_len(s: str) -> int:
    if not s:
        return 0
    clean = _G2_ANSI_RE.sub("", s)
    return len(clean)

def g1_record_history(line: str, from_submit: bool = True) -> None:
    if not from_submit:
        return
    sx = _g41_sanitize_history_entry(line)
    if not sx:
        return
    if not _G1_INPUT_HISTORY or _G1_INPUT_HISTORY[-1] != sx:
        _G1_INPUT_HISTORY.append(sx)
        if len(_G1_INPUT_HISTORY) > 200:
            del _G1_INPUT_HISTORY[:-200]
        _g41_save_history(_G1_INPUT_HISTORY)

def g1_format_guard_error(msg: str = "Error detected, try again.") -> str:
    return f"\033[37m{msg}\033[0m"

def is_meaningless_single_input(text: str, pending_mode: str = "") -> bool:
    s = (text or "").strip()
    if not s:
        return False
    mode = (pending_mode or "").strip()
    if mode in ("tokens_menu", "chat_pick", "settings_pick", "nav_pick", "mode_pick", "offline_choice"):
        return False
    low = s.lower()
    if low in _G1_SLASH_CMDS or any(low.startswith(cmd + " ") for cmd in _G1_SLASH_CMDS):
        return False
    tokens = s.split()
    if len(tokens) == 1:
        tok = tokens[0]
        if tok.isdigit():
            return True
        alpha_clean = tok.strip(".,!?;:'\"()[]")
        if alpha_clean.isalpha() and len(alpha_clean) <= 18:
            return True
    return False

def g4_is_batch_paste(buf: str, from_paste: bool = True) -> bool:
    if not buf or not from_paste:
        return False
    return len(buf) >= _G5_BATCH_CHAR_THRESHOLD

def g6_format_batch_banner(batch_text: str) -> str:
    line_cnt = batch_text.count("\n") + 1
    return f"[BATCH PASTE: {len(batch_text):,} chars, {line_cnt:,} lines]"

def _g9_compose_submission(batch_text: str, tail_text: str, pre_text: str = "") -> str:
    if pre_text and batch_text and tail_text:
        return pre_text + " " + batch_text + " " + tail_text
    if pre_text and batch_text:
        return pre_text + " " + batch_text
    if batch_text and tail_text:
        return batch_text + " " + tail_text
    return batch_text or tail_text or pre_text

def _g3_count_rows(vis_prefix_len: int, text: str, cols: int) -> int:
    cols = max(20, cols)
    total = vis_prefix_len + len(text)
    if total <= 0:
        return 1
    return (total - 1) // cols + 1

def _g3_cursor_row_col(vis_prefix_len: int, text: str, cursor_pos: int, cols: int):
    cols = max(20, cols)
    clamped = max(0, min(cursor_pos, len(text)))
    abs_pos = vis_prefix_len + clamped
    if abs_pos <= 0:
        return 0, 0
    row = (abs_pos - 1) // cols
    col = abs_pos - row * cols
    return row, col

def _g41_format_batch_line(batch_text: str, pre_text: str, post_text: str) -> str:
    clean_pre = pre_text.replace("\r", "").replace("\n", " ")
    clean_post = post_text.replace("\r", "").replace("\n", " ")
    banner = g6_format_batch_banner(batch_text)
    out = ""
    if clean_pre:
        out += clean_pre + " "
    out += banner
    if clean_post:
        out += " " + clean_post
    return out

def _g41_sentence_left(text: str, pos: int) -> int:
    if pos <= 0 or not text:
        return 0
    idx = max(0, min(pos, len(text))) - 1
    while idx > 0 and text[idx] in ".!?\n ":
        idx -= 1
    while idx > 0 and text[idx - 1] not in ".!?\n":
        idx -= 1
    return idx

def _g41_sentence_right(text: str, pos: int) -> int:
    n = len(text)
    if pos >= n or n == 0:
        return n
    idx = max(0, min(pos, n))
    while idx < n and text[idx] not in ".!?\n":
        idx += 1
    while idx < n and text[idx] in ".!?\n":
        idx += 1
    while idx < n and text[idx] == " ":
        idx += 1
    return idx

def g1_render_line_buffer(
    prefix_str: str,
    buf: str,
    cursor: int,
    prev_rows: int,
    batch_active: bool = False,
    batch_text: str = "",
    tail_text: str = "",
    hint_len: int = 0,
    prev_plain_len: int = 0,
    tail_cursor: int = 0,
    cur_row_offset: int = 0,
    pre_text: str = "",
    batch_focus: str = "post",
    sel_anchor=None,
) -> int:
    import shutil, sys
    term_sz = shutil.get_terminal_size((80, 24))
    cols = max(20, term_sz.columns)
    term_rows = max(4, term_sz.lines)
    vis_prefix_len = g1_visible_len(prefix_str)

    if batch_active and batch_text:
        clean_pre = pre_text.replace("\r", "").replace("\n", " ")
        clean_post = tail_text.replace("\r", "").replace("\n", " ")
        banner = g6_format_batch_banner(batch_text)
        line_str = _g41_format_batch_line(batch_text, clean_pre, clean_post)
        if batch_focus == "pre":
            c_pos = max(0, min(tail_cursor, len(clean_pre)))
        elif batch_focus == "on_batch":
            c_pos = (len(clean_pre) + 1) if clean_pre else 0
        else:
            clamped_post = max(0, min(tail_cursor, len(clean_post)))
            pre_len = (len(clean_pre) + 1) if clean_pre else 0
            post_gap = 1 if clean_post else 0
            c_pos = pre_len + len(banner) + post_gap + clamped_post
    else:
        norm_buf = buf.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ").replace("\t", " ")
        line_str = norm_buf
        c_pos = max(0, min(cursor, len(line_str)))

    rendered_text = line_str
    if not (batch_active and batch_text) and sel_anchor is not None and isinstance(sel_anchor, int):
        lo = max(0, min(sel_anchor, c_pos))
        hi = max(0, max(sel_anchor, c_pos))
        if lo < hi:
            rendered_text = line_str[:lo] + "\033[7m" + line_str[lo:hi] + "\033[27m" + line_str[hi:]

    total_rows = _g3_count_rows(vis_prefix_len, line_str, cols)
    safe_prev = max(1, int(prev_rows or 1))
    # Only step up within rows actually owned by the current prompt buffer (never above prompt start)
    max_prompt_up = max(0, min(int(cur_row_offset or 0), safe_prev - 1, term_rows - 2))
    rows_to_clear = max(1, min(max(safe_prev, total_rows), term_rows - 1))
    extra_rows = max(0, rows_to_clear - 1)

    sys.stdout.write("\r")
    if max_prompt_up > 0:
        # G16_PROMPT_UP_EXACT_V2
        actual_up = max(0, int(max_prompt_up))
        if actual_up > 0:
            sys.stdout.write(f"\033[{actual_up}A")

    sys.stdout.write("\r\033[2K\033[K")
    moved_down = 0
    for _ in range(extra_rows):
        # AS_G3_NEWLINE_SCROLL_CLEAR
        sys.stdout.write("\r\n\033[2K\033[K")
        moved_down += 1

    if moved_down > 0:
        sys.stdout.write(f"\r\033[{moved_down}A")
    else:
        sys.stdout.write("\r")

    # G23_SAFE_PREFIX_PASS_THROUGH
    sys.stdout.write((prefix_str or '') + rendered_text + '[K')

    end_row, end_col = _g3_cursor_row_col(vis_prefix_len, line_str, len(line_str), cols)
    target_row, target_col = _g3_cursor_row_col(vis_prefix_len, line_str, c_pos, cols)
    up_from_end = max(0, end_row - target_row)
    if up_from_end > 0 or target_col != end_col:
        sys.stdout.write("\r")
        if up_from_end > 0:
            sys.stdout.write(f"\033[{up_from_end}A")
        if target_col > 0:
            sys.stdout.write(f"\033[{target_col}C")

    sys.stdout.flush()
    return total_rows

def _g3_drain_paste_chunk(fd: int, first_ch: str, strip_brackets: bool = True) -> str:
    parts = [first_ch]
    total_bytes = len(first_ch)
    in_bracket = "\x1b[200~" in first_ch
    while True:
        _tail_joined = ''.join(parts[-4:])
        _head_joined = ''.join(parts[:4])
        if in_bracket:
            wait_s = 0.25
        elif total_bytes < 16 and _head_joined.startswith('\x1b') and (_head_joined.startswith('\x1b[2') or _head_joined in ('\x1b', '\x1b[')):
            wait_s = 0.14
        elif '[[' in ''.join(parts[:2]) and ']]' not in _tail_joined:
            wait_s = 0.085
        elif total_bytes >= 256:
            wait_s = 0.065
        else:
            wait_s = 0.010
        rlist, _, _ = _g41_select.select([fd], [], [], wait_s)
        if not rlist:
            break
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        dec = chunk.decode("utf-8", errors="replace")
        parts.append(dec)
        total_bytes += len(chunk)
        if "\x1b[200~" in dec or "\x1b[200~" in "".join(parts[-2:]):
            in_bracket = True
        if "\x1b[201~" in dec or "\x1b[201~" in "".join(parts[-2:]):
            in_bracket = False
        if len(parts) > 2048 or total_bytes > 4_000_000:
            break
    raw_chunk = "".join(parts)
    if strip_brackets:
        raw_chunk = raw_chunk.replace("\x1b[200~", "").replace("\x1b[201~", "")
    raw_chunk = raw_chunk.replace("\r\n", "\n").replace("\r", "\n")
    return raw_chunk

def _g41_read_escape_action(fd: int) -> str:
    b1 = os.read(fd, 1)
    if b1 != b"[":
        return ""
    seq = bytearray()
    while len(seq) < 16:
        nxt = os.read(fd, 1)
        if not nxt:
            break
        seq.extend(nxt)
        if 64 <= nxt[0] <= 126:
            break
    if not seq:
        return ""
    s_txt = seq.decode("latin-1", errors="ignore")
    final_ch = s_txt[-1]
    if s_txt == "3~":
        return "DEL"
    if s_txt in ("1;2D", "2D"):
        return "S_LEFT"
    if s_txt in ("1;2C", "2C"):
        return "S_RIGHT"
    if s_txt in ("1;2A", "2A"):
        return "S_UP"
    if s_txt in ("1;2B", "2B"):
        return "S_DOWN"
    if final_ch in ("A", "B", "C", "D"):
        return final_ch
    return ""

_G7_DID_STARTUP_FLUSH = False

def _g7_flush_startup_input(fd: int) -> None:
    global _G7_DID_STARTUP_FLUSH
    if _G7_DID_STARTUP_FLUSH:
        return
    _G7_DID_STARTUP_FLUSH = True
    try:
        import termios
        termios.tcflush(fd, termios.TCIFLUSH)
    except Exception:
        pass
    while True:
        rlist, _, _ = _g41_select.select([fd], [], [], 0.0)
        if not rlist:
            break
        try:
            data = os.read(fd, 4096)
            if not data:
                break
        except OSError:
            break

def g1_read_line(prefix_str: str, hint_str: str = ""):
    import shutil, sys
    if not sys.stdin.isatty():
        line = sys.stdin.readline()
        if not line:
            return None
        return line.rstrip("\r\n")

    import termios, tty
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    _g7_flush_startup_input(fd)

    buf = ""
    cursor = 0
    sel_anchor = None
    rendered_rows = 1
    cur_row_offset = 0
    batch_active = False
    batch_text = ""
    pre_text = ""
    tail_text = ""
    batch_focus = "post"
    tail_cursor = 0
    prev_plain_len = 0
    hist_idx = len(_G1_INPUT_HISTORY)
    draft_buf = ""
    draft_batch = None
    hint_len = g1_visible_len(hint_str)
    hint_active = bool(hint_str)
    vis_prefix_len = g1_visible_len(prefix_str)

    sys.stdout.write("\r\033[2K" + prefix_str)
    if hint_active:
        _h_cols = max(20, shutil.get_terminal_size((80, 24)).columns)
        _h_max = max(0, _h_cols - vis_prefix_len - 1)
        _h_show = hint_str if len(hint_str) <= _h_max else hint_str[:_h_max]
        if _h_show:
            sys.stdout.write(f"\033[90m{_h_show}\033[0m\r")
            if vis_prefix_len > 0:
                sys.stdout.write(f"\033[{vis_prefix_len}C")
    sys.stdout.flush()

    def current_display_len() -> int:
        if batch_active and batch_text:
            return vis_prefix_len + len(_g41_format_batch_line(batch_text, pre_text, tail_text))
        return vis_prefix_len + len(buf.replace("\r\n", "\n").replace("\r", "\n"))

    def compute_cur_row_offset() -> int:
        cols = max(20, shutil.get_terminal_size((80, 24)).columns)
        if batch_active and batch_text:
            clean_pre = pre_text.replace("\r", "").replace("\n", " ")
            clean_post = tail_text.replace("\r", "").replace("\n", " ")
            banner = g6_format_batch_banner(batch_text)
            line_str = _g41_format_batch_line(batch_text, clean_pre, clean_post)
            if batch_focus == "pre":
                c_pos = max(0, min(tail_cursor, len(clean_pre)))
            elif batch_focus == "on_batch":
                c_pos = (len(clean_pre) + 1) if clean_pre else 0
            else:
                clamped_post = max(0, min(tail_cursor, len(clean_post)))
                pre_len = (len(clean_pre) + 1) if clean_pre else 0
                post_gap = 1 if clean_post else 0
                c_pos = pre_len + len(banner) + post_gap + clamped_post
            r_idx, _ = _g3_cursor_row_col(vis_prefix_len, line_str, c_pos, cols)
            return r_idx
        norm = buf.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ").replace("\t", " ")
        r_idx, _ = _g3_cursor_row_col(vis_prefix_len, norm, cursor, cols)
        return r_idx

    def sync_buf():
        nonlocal buf, cursor
        if batch_active:
            buf = _g9_compose_submission(batch_text, tail_text, pre_text)
            cursor = len(buf)

    def redraw():
        nonlocal rendered_rows, prev_plain_len, cur_row_offset
        rendered_rows = g1_render_line_buffer(
            prefix_str, buf, cursor, rendered_rows,
            batch_active, batch_text, tail_text,
            hint_len, prev_plain_len, tail_cursor, cur_row_offset,
            pre_text, batch_focus, sel_anchor
        )
        prev_plain_len = current_display_len()
        cur_row_offset = compute_cur_row_offset()

    def clear_hint_if_needed():
        nonlocal hint_active, prev_plain_len
        if hint_active:
            hint_active = False
            prev_plain_len = max(prev_plain_len, vis_prefix_len + hint_len)
            redraw()

    def get_selected_text() -> str:
        if sel_anchor is None or batch_active:
            return ""
        lo = max(0, min(sel_anchor, cursor))
        hi = max(0, max(sel_anchor, cursor))
        if lo < hi:
            return buf[lo:hi]
        return ""

    def delete_selection_if_any() -> bool:
        nonlocal buf, cursor, sel_anchor
        if sel_anchor is None or batch_active:
            return False
        lo = max(0, min(sel_anchor, cursor))
        hi = max(0, max(sel_anchor, cursor))
        if lo < hi:
            buf = buf[:lo] + buf[hi:]
            cursor = lo
            sel_anchor = None
            redraw()
            return True
        sel_anchor = None
        return False

    def _activate_batch_from_current_buf(pasted_payload: str):
        nonlocal batch_active, batch_text, pre_text, tail_text, batch_focus, tail_cursor, sel_anchor
        sel_anchor = None
        before = buf[:cursor]
        after = buf[cursor:]
        batch_active = True
        batch_text = pasted_payload
        pre_text = before
        tail_text = after
        batch_focus = "post"
        tail_cursor = len(tail_text)
        sync_buf()

    def _insert_into_batch(insert_str: str):
        nonlocal pre_text, tail_text, batch_focus, tail_cursor
        if batch_focus == "pre":
            pos = max(0, min(tail_cursor, len(pre_text)))
            pre_text = pre_text[:pos] + insert_str + pre_text[pos:]
            tail_cursor = pos + len(insert_str)
        elif batch_focus == "on_batch":
            pre_text = (pre_text + " " + insert_str) if pre_text else insert_str
            batch_focus = "pre"
            tail_cursor = len(pre_text)
        else:
            pos = max(0, min(tail_cursor, len(tail_text)))
            tail_text = tail_text[:pos] + insert_str + tail_text[pos:]
            tail_cursor = pos + len(insert_str)
        sync_buf()

    def handle_action(act: str):
        nonlocal cursor, sel_anchor, tail_cursor, batch_focus, hist_idx, buf, draft_buf, draft_batch
        nonlocal batch_active, batch_text, pre_text, tail_text
        clear_hint_if_needed()

        if act == "DEL":
            if batch_active:
                if batch_focus == "on_batch":
                    kept_pre = pre_text
                    kept_post = tail_text
                    batch_active = False
                    batch_text = ""
                    pre_text = ""
                    tail_text = ""
                    batch_focus = "post"
                    tail_cursor = 0
                    buf = (kept_pre + " " + kept_post) if (kept_pre and kept_post) else (kept_pre or kept_post)
                    cursor = len(kept_pre) if kept_pre else 0
                    redraw()
                elif batch_focus == "post" and tail_cursor < len(tail_text):
                    tail_text = tail_text[:tail_cursor] + tail_text[tail_cursor + 1:]
                    sync_buf()
                    redraw()
                elif batch_focus == "pre" and tail_cursor < len(pre_text):
                    pre_text = pre_text[:tail_cursor] + pre_text[tail_cursor + 1:]
                    sync_buf()
                    redraw()
            elif delete_selection_if_any():
                return
            elif cursor < len(buf):
                buf = buf[:cursor] + buf[cursor + 1:]
                redraw()
            return

        if act == "S_LEFT":
            if not batch_active and len(buf) > 0:
                if sel_anchor is None:
                    sel_anchor = cursor
                cursor = _g41_sentence_left(buf, cursor)
                redraw()
            return

        if act == "S_RIGHT":
            if not batch_active and len(buf) > 0:
                if sel_anchor is None:
                    sel_anchor = cursor
                cursor = _g41_sentence_right(buf, cursor)
                redraw()
            return

        if act == "S_UP":
            if not batch_active and len(buf) > 0:
                if sel_anchor is None:
                    sel_anchor = cursor
                cursor = 0
                redraw()
            return

        if act == "S_DOWN":
            if not batch_active and len(buf) > 0:
                if sel_anchor is None:
                    sel_anchor = cursor
                cursor = len(buf)
                redraw()
            return

        sel_anchor = None
        if act == "D":  # Left
            if batch_active:
                if batch_focus == "post":
                    if tail_cursor > 0:
                        tail_cursor -= 1
                    else:
                        batch_focus = "on_batch"
                        tail_cursor = 0
                elif batch_focus == "on_batch":
                    if pre_text:
                        batch_focus = "pre"
                        tail_cursor = len(pre_text)
                elif batch_focus == "pre":
                    if tail_cursor > 0:
                        tail_cursor -= 1
                redraw()
            elif cursor > 0:
                cursor -= 1
                redraw()
        elif act == "C":  # Right
            if batch_active:
                if batch_focus == "pre":
                    if tail_cursor < len(pre_text):
                        tail_cursor += 1
                    else:
                        batch_focus = "on_batch"
                        tail_cursor = 0
                elif batch_focus == "on_batch":
                    batch_focus = "post"
                    tail_cursor = 0
                elif batch_focus == "post":
                    if tail_cursor < len(tail_text):
                        tail_cursor += 1
                redraw()
            elif cursor < len(buf):
                cursor += 1
                redraw()
        elif act == "A":  # Up (history)
            if _G1_INPUT_HISTORY and hist_idx > 0:
                if hist_idx == len(_G1_INPUT_HISTORY):
                    if batch_active and batch_text:
                        draft_batch = {
                            "batch_text": batch_text,
                            "pre_text": pre_text,
                            "tail_text": tail_text,
                            "batch_focus": batch_focus,
                            "tail_cursor": tail_cursor,
                        }
                        draft_buf = ""
                    else:
                        draft_batch = None
                        draft_buf = _g41_sanitize_history_entry(buf)
                hist_idx -= 1
                buf = _g41_sanitize_history_entry(_G1_INPUT_HISTORY[hist_idx])
                batch_active = False
                batch_text = ""
                pre_text = ""
                tail_text = ""
                batch_focus = "post"
                tail_cursor = 0
                cursor = len(buf)
                redraw()
        elif act == "B":  # Down (history)
            if hist_idx < len(_G1_INPUT_HISTORY):
                hist_idx += 1
                if hist_idx == len(_G1_INPUT_HISTORY):
                    if draft_batch is not None:
                        batch_active = True
                        batch_text = draft_batch["batch_text"]
                        pre_text = draft_batch["pre_text"]
                        tail_text = draft_batch["tail_text"]
                        batch_focus = draft_batch["batch_focus"]
                        tail_cursor = draft_batch["tail_cursor"]
                        sync_buf()
                    else:
                        batch_active = False
                        batch_text = ""
                        pre_text = ""
                        tail_text = ""
                        batch_focus = "post"
                        tail_cursor = 0
                        buf = _g41_sanitize_history_entry(draft_buf)
                        cursor = len(buf)
                else:
                    buf = _g41_sanitize_history_entry(_G1_INPUT_HISTORY[hist_idx])
                    batch_active = False
                    batch_text = ""
                    pre_text = ""
                    tail_text = ""
                    batch_focus = "post"
                    tail_cursor = 0
                    cursor = len(buf)
                redraw()

    try:
        tty.setraw(fd)
        while True:
            # G21_TTY_FLUSH_AND_NORMAL_CHAR_GUARD
            sys.stdout.flush()
            raw_b = os.read(fd, 1)
            if not raw_b:
                return None
            ch = raw_b.decode("utf-8", errors="replace")
            if not ch:
                continue
            code = ord(ch[0])

            # G23_DIRECT_PRINTABLE_CHAR_FASTPATH
            if 32 <= code <= 126 and len(ch) == 1:
                _burst_r, _, _ = _g41_select.select([fd], [], [], 0.001)
                if not _burst_r:
                    clear_hint_if_needed()
                    delete_selection_if_any()
                    if batch_active:
                        _insert_into_batch(ch)
                    else:
                        buf = buf[:cursor] + ch + buf[cursor:]
                        cursor += 1
                        if len(buf) >= _G5_BATCH_CHAR_THRESHOLD:
                            _full_b = buf
                            buf = ""
                            cursor = 0
                            _activate_batch_from_current_buf(_full_b)
                    redraw()
                    continue
            rlist, _, _ = _g41_select.select([fd], [], [], 0.004)
            if rlist:
                pasted_raw = _g3_drain_paste_chunk(fd, ch, strip_brackets=False)
                if pasted_raw.startswith("\x1b[") and not (
                    pasted_raw.startswith("\x1b[200~") or pasted_raw.startswith("\x1b[201~")
                ):
                    tail_seq = pasted_raw[2:]
                    if tail_seq == "3~":
                        handle_action("DEL")
                        continue
                    if tail_seq in ("1;2D", "2D"):
                        handle_action("S_LEFT")
                        continue
                    if tail_seq in ("1;2C", "2C"):
                        handle_action("S_RIGHT")
                        continue
                    if tail_seq in ("1;2A", "2A"):
                        handle_action("S_UP")
                        continue
                    if tail_seq in ("1;2B", "2B"):
                        handle_action("S_DOWN")
                        continue
                    if len(pasted_raw) <= 8 and pasted_raw[-1:] in ("A", "B", "C", "D"):
                        handle_action(pasted_raw[-1:])
                        continue

                if pasted_raw:
                    _bs_strip = pasted_raw.rstrip('\r\n')
                    if _bs_strip and all(c in ('\x7f', '\x08') for c in _bs_strip):
                        clear_hint_if_needed()
                        for _ in _bs_strip:
                            if not delete_selection_if_any() and cursor > 0:
                                buf = buf[:cursor - 1] + buf[cursor:]
                                cursor -= 1
                        redraw()
                        if pasted_raw.endswith(('\r', '\n')):
                            sync_buf()
                            _down_end = max(0, rendered_rows - 1 - cur_row_offset)
                            if _down_end > 0:
                                sys.stdout.write(f'\033[{_down_end}B')
                            sys.stdout.write('\r\n')
                            sys.stdout.flush()
                            g1_record_history(buf, from_submit=True)
                            return buf
                        continue
                    # G8_CR_TO_LF_AND_BR_SUBMIT
                    _had_br = ("\x1b[200~" in pasted_raw) or ("\x1b[201~" in pasted_raw)
                    _after_201 = pasted_raw.split("\x1b[201~")[-1] if "\x1b[201~" in pasted_raw else ""
                    pasted = pasted_raw.replace("\x1b[200~", "").replace("\x1b[201~", "")
                    pasted_nl = pasted.replace("\r\n", "\n").replace("\r", "\n")
                    if _had_br:
                        _ends_ln = _after_201.endswith("\r") or _after_201.endswith("\n")
                    else:
                        _ends_ln = pasted.endswith("\r") or pasted.endswith("\n")
                    clear_hint_if_needed()
                    delete_selection_if_any()
                    clean_paste = "".join(
                        c for c in pasted_nl
                        if c in ("\n", "\t") or (ord(c) >= 32 and ord(c) != 127)
                    ).rstrip("\r\n")
                    if clean_paste:
                        if batch_active:
                            _insert_into_batch(clean_paste)
                        elif len(clean_paste) >= _G5_BATCH_CHAR_THRESHOLD:
                            if buf and not buf[:cursor].endswith((" ", "\t", "\n")) and not clean_paste[0].isspace():
                                _merged_b = buf[:cursor] + clean_paste + buf[cursor:]
                                buf = ""
                                cursor = 0
                                _activate_batch_from_current_buf(_merged_b)
                            else:
                                _activate_batch_from_current_buf(clean_paste)
                        else:
                            buf = buf[:cursor] + clean_paste + buf[cursor:]
                            cursor += len(clean_paste)
                            if len(buf) >= _G5_BATCH_CHAR_THRESHOLD:
                                _full_b = buf
                                buf = ""
                                cursor = 0
                                _activate_batch_from_current_buf(_full_b)
                        redraw()
                    if _ends_ln:
                        sync_buf()
                        _down_end = max(0, rendered_rows - 1 - cur_row_offset)
                        if _down_end > 0:
                            sys.stdout.write(f"\033[{_down_end}B")
                        sys.stdout.write("\r\n")
                        sys.stdout.flush()
                        g1_record_history(buf, from_submit=True)
                        return buf
                continue

            if code == 3:  # Ctrl+C -> copy selection if active, otherwise interrupt
                selected = get_selected_text()
                if selected:
                    _g41_copy_to_clipboard(selected)
                    sel_anchor = None
                    redraw()
                    continue
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                raise KeyboardInterrupt
            if code == 4:  # Ctrl+D
                if not buf:
                    return None
                if batch_active:
                    batch_active = False
                    batch_text = ""
                    pre_text = ""
                    tail_text = ""
                    batch_focus = "post"
                    tail_cursor = 0
                    sel_anchor = None
                    buf = ""
                    cursor = 0
                    prev_plain_len = 0
                    redraw()
                elif cursor < len(buf):
                    buf = buf[:cursor] + buf[cursor + 1:]
                    sel_anchor = None
                    redraw()
                continue
            if ch in ("\r", "\n") or code in (10, 13):  # Enter -> submit buffer
                sync_buf()
                _down_end = max(0, rendered_rows - 1 - cur_row_offset)
                if _down_end > 0:
                    sys.stdout.write(f"\033[{_down_end}B")
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                g1_record_history(buf, from_submit=True)
                return buf
            if code in (127, 8):  # Backspace
                clear_hint_if_needed()
                if batch_active:
                    if batch_focus == "on_batch":
                        kept_pre = pre_text
                        kept_post = tail_text
                        batch_active = False
                        batch_text = ""
                        pre_text = ""
                        tail_text = ""
                        batch_focus = "post"
                        tail_cursor = 0
                        buf = (kept_pre + " " + kept_post) if (kept_pre and kept_post) else (kept_pre or kept_post)
                        cursor = len(kept_pre) if kept_pre else 0
                        redraw()
                    elif batch_focus == "post":
                        if tail_cursor > 0 and tail_text:
                            idx = min(tail_cursor, len(tail_text))
                            tail_text = tail_text[:idx - 1] + tail_text[idx:]
                            tail_cursor = idx - 1
                            sync_buf()
                            redraw()
                        else:
                            batch_focus = "on_batch"
                            tail_cursor = 0
                            redraw()
                    elif batch_focus == "pre":
                        if tail_cursor > 0 and pre_text:
                            idx = min(tail_cursor, len(pre_text))
                            pre_text = pre_text[:idx - 1] + pre_text[idx:]
                            tail_cursor = idx - 1
                            sync_buf()
                            redraw()
                elif delete_selection_if_any():
                    continue
                elif cursor > 0:
                    buf = buf[:cursor - 1] + buf[cursor:]
                    cursor -= 1
                    redraw()
                continue
            if ch == "\x1b":  # Escape sequence
                act = _g41_read_escape_action(fd)
                if act:
                    handle_action(act)
                continue
            # G26_EXPLICIT_DEL_127_BACKSPACE
            if code == 127:
                clear_hint_if_needed()
                if not delete_selection_if_any() and cursor > 0:
                    buf = buf[:cursor - 1] + buf[cursor:]
                    cursor -= 1
                    redraw()
                continue
            if code >= 32:
                clear_hint_if_needed()
                delete_selection_if_any()
                if batch_active:
                    _insert_into_batch(ch)
                else:
                    buf = buf[:cursor] + ch + buf[cursor:]
                    cursor += len(ch)
                redraw()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
# === G1_GUARD_AND_EDITOR_END ===

def repl(model: str = DEFAULT_MODEL, use_cache: bool = False) -> int:
    cfg = load_settings()
    if cfg.get("cwd") and os.path.isdir(cfg["cwd"]):
        try:
            os.chdir(cfg["cwd"])
        except Exception:
            pass

    _g4_force_offline_env()
    print_welcome()
    turn = 1
    session_api_calls = 0
    messages: List[Dict[str, str]] = []
    summary = ""
    pending_mode: Optional[str] = None
    pending_mode_arg: str = ""
    pending_chats: List[Dict] = []
    pending_token_views: Dict[str, Dict] = {}
    # G36_LAYER2_WIRED: Modular UI + Live GeminiCommand Script IDE
    import ui_settings as _g36_cfg
    import thinking_ui as _g36_th
    import batch_ide as _g36_ide
    import gemma_skills as _g36_sk
    import ui_views as _g36_views
    import ui_demos as _g36_demos
    _g36_menu = _g36_views.MenuStack()

    try:
        while True:
            prefix = colorize(f"{turn}.>", "blue")
            try:
                line = read_line_with_ephemeral_hint(prefix, HINT_TEXT)
            except (EOFError, KeyboardInterrupt):
                print_goodbye()
                return 0
            except Exception as e:
                print(f"[input-guard] {e}", file=sys.stderr)
                continue

            if line is None:
                print_goodbye()
                return 0
                        # === G35_REPL_DBRACKET_COLLECT ===
            # G8_REPL_DBRACKET_QUOTE_SAFE
            def _g5_has_unclosed_dbracket(txt: str) -> bool:
                if not isinstance(txt, str) or '[[' not in txt:
                    return False
                try:
                    import runpy_engine as _g28_eng
                    return _g28_eng.has_unclosed_dbracket(txt)
                except Exception:
                    return txt.count('[[') > txt.count(']]')
            if isinstance(line, str) and _g5_has_unclosed_dbracket(line):
                _g35_buf = [line]
                _g17_steps = 0
                while _g5_has_unclosed_dbracket(chr(10).join(_g35_buf)) and _g17_steps < 600:
                    _g17_steps += 1
                    try:
                        _g35_nxt = read_line_with_ephemeral_hint('', '')
                    except Exception:
                        _g35_nxt = None
                    if _g35_nxt is None:
                        break
                    _g35_buf.append(_g35_nxt)
                _joined_ml = chr(10).join(_g35_buf)
                if _g5_has_unclosed_dbracket(_joined_ml):
                    print('[bracket-guard] Closed unclosed [[ block safely.', file=sys.stderr)
                line = _joined_ml
                g1_record_history(line, from_submit=True)
            raw = line.strip()
            _g36_tok = raw.lower().split()[0] if raw else ""
            _g36_known_slashes = {
                "/", "/help", "/help$$", "/batch", "/setbatch", "/demo", "/debug", "/token", "/cycle", "/tokens",
                "/history", "/settings", "/script", "/mode", "/navigate",
                "/exit", "/quit", "/new", "/chat", "/chatsave", "/summarise", "/clear", "/reset",
            }
            # Clear stale nav/settings/menu pending state when user issues a known /command
            if _g36_tok in _g36_known_slashes:
                pending_mode = None
                _g36_menu.clear()
                _g36_sk.clear_pending_refactor()
            if _g36_sk.has_pending_refactor():
                if raw in ("1", "2"):
                    print(_g36_sk.resolve_pending_refactor(raw))
                    continue
                _g36_sk.clear_pending_refactor()
            # Active G36 submenu choice routing (1-4)
            # P2_CYCLE_GATE_WIRE_V1
            if pending_mode is None and raw in ("1", "2", "3", "4"):
                try:
                    import cycle_controller as _p2_cg
                    if _p2_cg.CycleGroupController().has_pending_gate():
                        _p2_gr = _p2_cg.handle_cycle_command(raw)
                        print(_p2_gr[0] if isinstance(_p2_gr, tuple) else _p2_gr.get("text", ""), flush=True)
                        continue
                except Exception:
                    pass
            if pending_mode in ("g36_token", "g36_history", "g36_settings", "g36_script"):
                if raw in ("1", "2", "3", "4"):
                    _pm = pending_mode
                    if _pm == "g36_token":
                        print(_g36_views.render_token_menu(raw))
                        continue
                    if _pm == "g36_history":
                        print(_g36_views.render_history_menu(raw))
                        continue
                    if _pm == "g36_settings":
                        _s = _g36_cfg.load_settings()
                        if raw == "1":
                            _suf = _g36_cfg.ALLOWED_SUFFIXES
                            _nxt = _suf[(_suf.index(_s["preferred_suffix"]) + 1) % len(_suf)]
                            _g36_cfg.set_preferred_suffix(_nxt)
                        elif raw == "2":
                            _g36_cfg.set_debug_mode(not _s["debug_mode"])
                        elif raw == "3":
                            _g36_cfg.save_settings({"auto_check": not _s["auto_check"]})
                        elif raw == "4":
                            _g36_cfg.save_settings({"compact_cards": not _s["compact_cards"]})
                        print(_g36_views.render_settings_menu(_g36_cfg.load_settings(), notice="Setting updated."))
                        continue
                    if _pm == "g36_script":
                        _map = {"1": "$show $last", "2": "$check $last", "3": "$run $last", "4": "$diff $last"}
                        _s_fn = getattr(_g36_ide, "execute_ide_clause", _g36_ide.execute_ide_chain)
                        _s_out = _s_fn(_map[raw], skill_runner=_g36_sk.dispatch_skill)
                        if _s_out:
                            print(_s_out)
                        continue
                else:
                    pending_mode = None
                    _g36_menu.clear()
            _g36_is_slash = _g36_tok in _g36_known_slashes
            # === P1_PASTE_GUARD_BEGIN ===
            # _g2_strip_bp: normalize CRLF & bracketed-paste markers safely
            if not raw.lstrip().startswith('$') and not re.match(r'^set\s*\$\$', raw, re.I) and not re.match(r'^\s*1\.\s*\$\$?', raw):
                _p1_paste_hits = 0
                if '[BATCH PASTE:' in raw or '══ $$ Batch Run' in raw or '• Parsing $$' in raw or '[OFFLINE-HONEST]' in raw or '[HONEST-SCOPE]' in raw:
                    _p1_paste_hits += 2
                if re.search(r'(?:^|\n)\s*\d+\.\s*>', raw):
                    _p1_paste_hits += 2
                if ('╭──' in raw and '│' in raw) or ('╰──' in raw and 'RUN ' in raw):
                    _p1_paste_hits += 2
                if _p1_paste_hits >= 2:
                    print('\033[91mError detected, try again.\033[0m')
                    continue
            # === P1_PASTE_GUARD_END ===
            _g36_is_ide = _g36_ide.is_ide_invocation(raw)
            if raw.strip().lower() in ("/batch", "/setbatch") or raw.strip().lower().startswith(("/batch ", "/setbatch ")):
                _bp = raw.strip().split()
                if len(_bp) >= 2 and _bp[1].lstrip("-").isdigit():
                    try:
                        import batch_ide as _g36i
                        print(f"[batch] Next $$ Batch Run set to #{_g36i.set_current_batch(int(_bp[1]))}.")
                    except Exception as _be:
                        print(f"[batch] Error: {_be}")
                else:
                    import batch_orchestrator as _g37t
                    _bs = _g37t.get_batch_state()
                    _bn = _bs.get("pending_next_batch") or ((_bs.get("batch_counter") or 0) + 1)
                    print(f"[batch] Next $$ Batch Run: #{_bn} (usage: /batch <N>)")
                continue
            if raw.startswith("/") and not _g36_is_slash:
                print(_g36_views.format_guard_error())
                continue
            if raw.startswith("$") and not _g36_is_ide and " " not in raw:
                print(_g36_views.format_guard_error())
                continue
            if not _g36_is_slash and not _g36_is_ide and is_meaningless_single_input(raw, locals().get("pending_mode", "")):
                print(_g36_views.format_guard_error())
                continue
            if not raw:
                continue

            # Sticky token menu: 1, 2, or 3 always shows detailed breakdown + token saving examples
            # without sending "1"/"2"/"3" to the API, remaining active until a full prompt or /command.
            if pending_mode == "tokens_menu":
                if raw in ("1", "2", "3"):
                    chosen = pending_token_views.get(raw)
                    if chosen is not None:
                        print(json.dumps(chosen, indent=2))
                    continue
                if not raw.startswith("/"):
                    # Treat multi-word / full prompt as a real prompt and exit tokens_menu
                    if len(raw.split()) >= 2:
                        pending_mode = None
                    else:
                        print("Enter 1, 2, or 3 for token breakdown, or type a full prompt / /command.")
                        continue
                else:
                    pending_mode = None

            if pending_mode == "chat_pick" and raw.isdigit():
                idx_num = int(raw) - 1
                pending_mode = None
                if 0 <= idx_num < len(pending_chats):
                    try:
                        loaded = load_chat_session(pending_chats[idx_num]["path"])
                        messages = list(loaded.get("messages", []))
                        summary = str(loaded.get("summary", ""))
                        print(f"Loaded chat ({len(messages)} messages).")
                    except Exception as e:
                        print(f"Could not load chat: {e}")
                continue

            if pending_mode == "settings_pick" and raw in ("1", "2", "3"):
                key_map = {"1": "instructions_dir", "2": "notes_dir", "3": "home_dir"}
                k = key_map[raw]
                print(f"Current {k}: {cfg.get(k)}")
                print("Enter new path starting with ~/ or / (or type any prompt to cancel).")
                pending_mode = f"settings_path:{k}"
                continue

            if pending_mode and pending_mode.startswith("settings_path:") and (raw.startswith("~/") or raw.startswith("/")):
                k = pending_mode.split(":", 1)[1]
                pending_mode = None
                target_dir = os.path.expanduser(raw)
                os.makedirs(target_dir, exist_ok=True)
                cfg[k] = target_dir
                cfg = save_settings(cfg)
                print(f"Updated {k} -> {target_dir}")
                continue

            if pending_mode == "nav_pick" and (raw.startswith("~/") or raw.startswith("/")):
                pending_mode = None
                target_dir = os.path.expanduser(raw)
                if os.path.isdir(target_dir):
                    os.chdir(target_dir)
                    cfg["cwd"] = target_dir
                    save_settings(cfg)
                    print(f"Current directory: {os.getcwd()}")
                else:
                    print(f"Directory not found: {target_dir}")
                continue

            if pending_mode == "mode_pick" and raw in ("1", "2", "3", "4"):
                pending_mode = None
                try:
                    import harness_group_ui as _hgui_m
                    if pending_mode_arg == "menu":
                        if raw == "4":
                            os.environ["GEMMA_OFFLINE_ONLY"] = "0"
                            os.environ["HARNESS_OFFLINE"] = "0"
                            _hgui_m.set_api_disconnected(False)
                            try: from lib import cycle_controller as _p2_mp; (_p2_mp.apply_mode_policy if hasattr(_p2_mp, "apply_mode_policy") else _p2_mp.set_mode_policy)("4")  # P2_MODE_POLICY_WIRE_V1
                            except Exception: pass
                            print("Mode set to API (online enabled for this session).")
                        else:
                            if raw == "3":
                                os.environ["GEMMA_OFFLINE_ONLY"] = "1"
                                os.environ["HARNESS_OFFLINE"] = "1"
                            else:
                                os.environ["GEMMA_OFFLINE_ONLY"] = "0"
                                os.environ["HARNESS_OFFLINE"] = "0"
                            import ui_views as _g36_vm
                            _g36_cfg.set_execution_mode(raw)
                            try: from lib import cycle_controller as _p2_mp; (_p2_mp.apply_mode_policy if hasattr(_p2_mp, "apply_mode_policy") else _p2_mp.set_mode_policy)(raw)  # P2_MODE_POLICY_WIRE_V1
                            except Exception: pass
                            _legacy_m = _hgui_m.handle_mode_cmd(f"/mode {raw}")
                            print(_g36_vm.format_mode_output(raw, _legacy_m))
                    else:
                        print(_hgui_m.handle_mode_cmd(f"/mode {pending_mode_arg or '1'}", reply_text=raw))
                except Exception as _me:
                    print(f"[mode-err] {_me}", file=sys.stderr)
                continue

            pending_mode = None

            if raw in ("/", "/help"):
                print(colorize(SLASH_LIST_TEXT, "white"))
                print(_g36_views.render_help())
                continue
            if raw.lower().replace(" ", "") == "/help$$":
                print(_g36_views.render_help_dollar())
                continue
            # P2_CYCLE_REPL_WIRE_V1
            if raw.lower() == "/v2" or raw.lower().startswith("/v2 "):
                import repl_engine_ext as _p4rv2
                print(_p4rv2.dispatch_v2(raw))
                continue
            if raw.lower() == "/cycle v2" or raw.lower().startswith("/cycle v2 "):  # CYCLE_V2_ROUTE
                try:
                    import cycle_router as _cr
                    _co, _crc = _cr.handle_v2_command(raw, width=60)
                    print(_co)
                except Exception as _ce:
                    print(f"[cycle v2] error: {_ce}")
                continue
            if raw.lower() == "/cycle" or raw.lower().startswith("/cycle ") or raw.lower().startswith("cycle:"):  # P2_CYCLE_NL_WIRE_V1
                try:
                    import os as _p2_os, shutil as _p2_sh
                    import cycle_controller as _p2_cyc
                    _p2_m = None  # P2_MODE_RESPECT_USER_V1
                    _p2_w = _p2_sh.get_terminal_size((78, 24)).columns
                    _p2_r = _p2_cyc.handle_cycle_command(raw, mode=_p2_m, width=_p2_w)
                    print(_p2_r[0] if isinstance(_p2_r, tuple) else _p2_r.get("text", ""), flush=True)
                except Exception as _p2_e:
                    print(f"[CYCLE-ERR] {_p2_e}", flush=True)
                continue
            if raw.lower() == "/demo":
                _g36_demos.run_demo_tour()
                continue
            if raw.lower() == "/debug" or raw.lower().startswith("/debug "):
                _darg = raw[6:].strip().lower()
                _cur_d = bool(_g36_cfg.load_settings().get("debug_mode", False))
                _new_d = (not _cur_d) if not _darg else (_darg in ("on", "1", "true"))
                _g36_cfg.set_debug_mode(_new_d)
                print(f"View mode set to {'DEBUG' if _new_d else 'CLEAN'}.")
                continue
            if raw.lower() == "/token" or raw.lower().startswith("/token ") or raw.lower().startswith("/tokens "):
                _targ = raw.split(None, 1)[1].strip() if len(raw.split()) > 1 else ""
                if _targ in ("1", "2", "3", "4"):
                    print(_g36_views.render_token_menu(_targ))
                else:
                    pending_mode = "g36_token"
                    _g36_menu.push("token")
                    print(_g36_views.render_token_menu(None))
                continue
            if raw.lower() == "/history" or raw.lower() in ("/history 1", "/history 2", "/history 3", "/history 4"):
                _harg = raw.split(None, 1)[1].strip() if len(raw.split()) > 1 else ""
                if _harg in ("1", "2", "3", "4"):
                    print(_g36_views.render_history_menu(_harg))
                else:
                    pending_mode = "g36_history"
                    _g36_menu.push("history")
                    print(_g36_views.render_history_menu(None))
                continue
            if raw.lower() == "/settings":
                pending_mode = "g36_settings"
                _g36_menu.push("settings")
                print(_g36_views.render_settings_menu(_g36_cfg.load_settings()))
                continue
            if raw.lower() == "/script":
                _ls_fn = getattr(_g36_ide, "execute_ide_clause", _g36_ide.execute_ide_chain)
                _ls_out = _ls_fn("$ls scripts")
                if _ls_out:
                    print(_ls_out)
                print(_g36_views.render_script_menu(last_file=getattr(_g36_ide, "_STATE", {}).get("last_file", ""), cfg=_g36_cfg.load_settings()))
                pending_mode = "g36_script"
                _g36_menu.push("script")
                continue
            if _g36_ide.is_ide_invocation(raw):
                try:
                    import dollar_directives as _g28_dd
                    if getattr(_g28_dd, "_SESSION_CTX", {}).get("investigate_only") and any(k in raw.lower() for k in ("$create", "$append", "$edit", "$clean", "$$refactor", "$$refractor", "$undo")):
                        print("[BLOCKED-READONLY] Read-only / investigate_only mode is active; run writable first.")
                        continue
                    _g28_fn = lambda c: _g28_dd.execute_dollar_batch(c, debug=bool(_g36_cfg.load_settings().get("debug_mode", False)))
                except Exception:
                    _g28_fn = None
                _ide_out = _g36_ide.execute_ide_chain(raw, g28_runner=_g28_fn, skill_runner=_g36_sk.dispatch_skill)
                if _ide_out:
                    print(_ide_out)
                turn += 1
                continue

            if raw in ("/exit", "/quit"):
                print_goodbye()
                return 0

            if raw == "/new":
                messages = []
                summary = ""
                session_api_calls = 0
                turn = 1
                print("Started a fresh instance (active history and context summary cleared locally).")
                continue

            if raw == "/chatsave":
                saved_path = save_chat_session(messages, summary=summary)
                print(f"Saved chat locally: {saved_path}")
                continue

            if raw.startswith("/chat"):
                arg = raw[5:].strip()
                chats = list_saved_chats()
                if not chats:
                    print("No saved chats found. Type a prompt or / command.")
                    continue
                if not arg:
                    for i, c in enumerate(chats, 1):
                        print(f"{i}. {c['file']} (turns={c['turns']}, summary={c['has_summary']})")
                    print("To load a chat enter the ID number (e.g 1) , otherwise type a prompt or / command.")
                    pending_mode = "chat_pick"
                    pending_chats = chats
                    continue
                chosen_path = chats[int(arg) - 1]["path"] if (arg.isdigit() and 1 <= int(arg) <= len(chats)) else arg
                try:
                    loaded = load_chat_session(chosen_path)
                    messages = list(loaded.get("messages", []))
                    summary = str(loaded.get("summary", ""))
                    print(f"Loaded chat ({len(messages)} messages).")
                except Exception as e:
                    print(f"Could not load chat: {e}")
                continue

            if raw.startswith("/settings"):
                arg = raw[9:].strip()
                if not arg:
                    print(f"1.Instructions Directory. {cfg.get('instructions_dir')}")
                    print(f"2.Notes Directory. {cfg.get('notes_dir')}")
                    print(f"3.Home Directory. {cfg.get('home_dir')}")
                    print("To make a change enter 1 , 2 or 3 otherwise type a prompt or / command.")
                    pending_mode = "settings_pick"
                else:
                    target_dir = os.path.expanduser(arg)
                    os.makedirs(target_dir, exist_ok=True)
                    cfg["instructions_dir"] = target_dir
                    cfg = save_settings(cfg)
                    print(f"Updated instructions_dir -> {target_dir}")
                continue

            if raw in ("/summarise", "/summarize"):
                summary = build_local_summary(messages, prev_summary=summary)
                messages = []
                print(f"Summarised history locally and reset active history. Summary: {summary or '(empty)'}")
                continue

            if raw == "/tokens":
                adv = summarize_advanced(session_calls=session_api_calls)
                pending_token_views = {
                    "1": {
                        "option": "1. Total of All Time: (Total API Tokens)",
                        "total": adv.get("total", {}),
                        "breakdown": adv.get("breakdown", {}),
                        "token_saving_examples": adv.get("token_saving_examples", []),
                    },
                    "2": {
                        "option": "2. Today (Date) (Total Days API Tokens)",
                        "today": adv.get("today", {}),
                        "breakdown": adv.get("breakdown", {}),
                        "token_saving_examples": adv.get("token_saving_examples", []),
                    },
                    "3": {
                        "option": "3. Recent Session. (Total Sessions API Tokens)",
                        "recent_session": adv.get("recent_session", {}),
                        "token_saving_examples": adv.get("token_saving_examples", []),
                    },
                }
                print("1. Total of All Time:  (Total API Tokens)")
                print("2. Today (Date) (Total Days API Tokens)")
                print("3. Recent Session. (Total Sessions API Tokens)")
                print("To view a detailed breakdown with token saving examples enter 1 , 2 or 3 otherwise type a prompt or enter a / command.")
                pending_mode = "tokens_menu"
                continue

            if raw.startswith("/navigate"):
                arg = raw[9:].strip()
                if not arg:
                    print(f"Current directory: {os.getcwd()}")
                    print("to change type a new directory using ~/ (costs no tokens)")
                    pending_mode = "nav_pick"
                else:
                    target_dir = os.path.expanduser(arg)
                    if os.path.isdir(target_dir):
                        os.chdir(target_dir)
                        cfg["cwd"] = target_dir
                        save_settings(cfg)
                        print(f"Current directory: {os.getcwd()}")
                    else:
                        print(f"Directory not found: {target_dir}")
                continue

            if raw.startswith("/history"):
                arg = raw[8:].strip().lower()
                if arg == "tokens":
                    print(f"Token log: {USAGE_LOG}")
                    for ln in tail_file(USAGE_LOG, 12):
                        print(" ", ln)
                elif arg == "chat":
                    print(f"Chats dir: {SESSIONS_DIR}")
                    for c in list_saved_chats()[:12]:
                        print(f"  {c['file']} (turns={c['turns']})")
                else:
                    print("History types: '/history tokens' (token consumption log) or '/history chat' (saved chat files)")
                continue

            if raw == "/mode" or raw.startswith("/mode "):
                _m_arg = raw[5:].strip()
                try:
                    import harness_group_ui as _hgui_m
                    if _m_arg.lower() in ("4", "api", "online"):
                        os.environ["GEMMA_OFFLINE_ONLY"] = "0"
                        os.environ["HARNESS_OFFLINE"] = "0"
                        _hgui_m.set_api_disconnected(False)
                        try: from lib import cycle_controller as _p2_mp; (_p2_mp.apply_mode_policy if hasattr(_p2_mp, "apply_mode_policy") else _p2_mp.set_mode_policy)("4")  # P2_MODE_POLICY_WIRE_V1
                        except Exception: pass
                        print("Mode set to API (online enabled for this session).")
                    else:
                        import ui_views as _g36_vm
                        _m_low = _m_arg.lower()
                        _mode_map = {"1": "1", "loud": "1", "2": "2", "silent": "2", "3": "3", "offline": "3"}
                        if _m_low == "":
                            print(_g36_vm.render_mode_menu())
                            pending_mode = "mode_pick"
                            pending_mode_arg = "menu"
                        elif _m_low in _mode_map:
                            _num = _mode_map[_m_low]
                            if _num == "3":
                                os.environ["GEMMA_OFFLINE_ONLY"] = "1"
                                os.environ["HARNESS_OFFLINE"] = "1"
                            else:
                                os.environ["GEMMA_OFFLINE_ONLY"] = "0"
                                os.environ["HARNESS_OFFLINE"] = "0"
                            _g36_cfg.set_execution_mode(_num)
                            _legacy_m = _hgui_m.handle_mode_cmd(f"/mode {_num}")
                            print(_g36_vm.format_mode_output(_num, _legacy_m))
                        else:
                            _legacy_m = _hgui_m.handle_mode_cmd(raw)
                            print(_g36_vm.format_mode_output(_m_arg, _legacy_m))
                except Exception as _me:
                    print(f"[mode-err] {_me}", file=sys.stderr)
                continue

            session_api_calls += 1
            try:
                handle_text_input(
                    raw,
                    model=model,
                    use_cache=use_cache,
                    context_summary=summary,
                    session_messages=messages,
                )
            except KeyboardInterrupt:
                print("\n[interrupted]", file=sys.stderr)
            turn += 1
    finally:
        pass


def main() -> int:
    try:
        parser = argparse.ArgumentParser(prog="gharness", description="Gemini-only token-saving harness CLI")
        parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model name")
        parser.add_argument("--cache", action="store_true", help="Enable response cache for repeated prompts")
        sub = parser.add_subparsers(dest="cmd")

        p_ask = sub.add_parser("ask", help="Send compact JSON query to Gemini")
        p_ask.add_argument("prompt", nargs="*", help="User prompt text")
        p_ask.add_argument("--target", default="", help="Optional target scope")

        sub.add_parser("chat", help="Interactive /command & natural language chat loop")
        sub.add_parser("batch", help="Read multi-line/large batch from stdin and inspect/handle safely")

        p_stats = sub.add_parser("stats", help="Print token usage stats (basic or --detail)")
        p_stats.add_argument("--detail", action="store_true", help="Show advanced breakdown & recent calls")

        sub.add_parser("test", help="Run custom Gemini test script")

        p_fw = sub.add_parser("file-write", help="Write a file inside ~/Gemini/harness/sandbox")
        p_fw.add_argument("path", help="Relative path inside sandbox")
        p_fw.add_argument("content", help="File content")

        p_rg = sub.add_parser("run-group", help="Generate & execute a group via group_manager.py")
        p_rg.add_argument("title", help="Group title")
        p_rg.add_argument("cmds", nargs="+", help="Shell command(s) for stages")

        p_re = sub.add_parser("run-extract", help="Extract summary from latest Cycle_*.txt log")
        p_re.add_argument("which", nargs="?", default="latest")

        p_nw = sub.add_parser("note-write", help="Save a note and update INDEX.json")
        p_nw.add_argument("key", help="Note key")
        p_nw.add_argument("title", help="Note title")
        p_nw.add_argument("body", help="Note body")
        p_nw.add_argument("--tags", default="", help="Comma-separated tags")

        p_nr = sub.add_parser("note-read", help="Read a note by key")
        p_nr.add_argument("key", help="Note key")

        p_nf = sub.add_parser("note-find", help="Search note index by keyword")
        p_nf.add_argument("query", help="Keyword")

        sub.add_parser("index", help="Print compact notes index")
        p_cyc = sub.add_parser('cycle', help='Autonomous cycle, scan, report & self-model')  # P3_CLI_CYCLE_CMD_V1
        p_cyc.add_argument('cycle_action', nargs='?', default='report', choices=['scan', 'auto', 'report', 'self-model', 'plan', 'spec', 'reflect', 'chain', 'suite', 'doctor', 'batch'])
        p_cyc.add_argument('cycle_goal', nargs='*')
        p_cyc.add_argument('--budget', type=int, default=6)
        p_cyc.add_argument('--apply', action='store_true')
        p_cyc.add_argument('--archive-baks', action='store_true')
        p_cyc.add_argument('--json', action='store_true', dest='cycle_json')

        args = parser.parse_args()
        if args.cmd is None or args.cmd == "chat":
            return repl(model=args.model, use_cache=args.cache)
        if args.cmd == "batch":
            return handle_text_input(sys.stdin.read(), model=args.model, use_cache=args.cache)
        if args.cmd == "stats":
            if getattr(args, "detail", False):
                print(json.dumps(summarize_advanced(), indent=2))
            else:
                print(json.dumps(summarize_basic(), separators=(",", ":")))
            return 0
        if args.cmd == "test":
            return run_custom_test()
        if args.cmd == "file-write":
            print(json.dumps(write_sandbox_file(args.path, args.content), separators=(",", ":")))
            return 0
        if args.cmd == "run-group":
            res = create_and_run_group(args.title, args.cmds)
            print(json.dumps(res, indent=2))
            return 0
        if args.cmd == "run-extract":
            lp = find_latest_cycle_log()
            print(json.dumps(extract_cycle_summary(lp), indent=2))
            return 0
        if args.cmd == "note-write":
            tags = [t.strip() for t in args.tags.split(",") if t.strip()]
            entry = write_note(args.key, args.title, args.body, tags=tags)
            print(json.dumps(entry, separators=(",", ":")))
            return 0
        if args.cmd == "note-read":
            content = read_note(args.key)
            if content is None:
                print(f"NOT_FOUND: {args.key}", file=sys.stderr)
                return 1
            print(content, end="")
            return 0
        if args.cmd == "note-find":
            print(json.dumps(find_notes(args.query), separators=(",", ":")))
            return 0
        if args.cmd == "index":
            print(compact_index_summary())
            return 0
        if args.cmd == 'cycle':
            from pathlib import Path as _P3Path
            _rp = _P3Path(__file__).resolve().parent.parent
            if str(_rp / 'lib') not in sys.path: sys.path.insert(0, str(_rp / 'lib'))
            import cycle_orchestrator as _po
            return _po.cli_cycle_dispatch(args, _rp)
        if args.cmd == "ask":
            text_arg = " ".join(args.prompt).strip()
            if not text_arg and not sys.stdin.isatty():
                text_arg = sys.stdin.read()
            return handle_text_input(text_arg, model=args.model, target=args.target, use_cache=args.cache)
        return 0
    except Exception as e:
        import traceback as _p1_tb  # P1_FATAL_LOG_GUARD
        from pathlib import Path as _P1Path
        _p1_flog = _P1Path(__file__).resolve().parent.parent / 'logs' / 'fatal_recovered.log'
        _p1_flog.parent.mkdir(parents=True, exist_ok=True)
        _p1_flog.open('a', encoding='utf-8').write(_p1_tb.format_exc() + '\n')
        print(f"[fatal-recovered] {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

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
