#!/usr/bin/env python3
# Semantic AI Studio color engine, span-aware box renderer, and ThinkingBar.
import os
import re
import shutil
import sys
import time

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

D_BLUE = "\033[1;34m"      # numbering, prompt turn N.>, stage IDs
L_BLUE = "\033[96m"        # times, dates, durations ONLY
ORANGE = "\033[38;5;208m"  # headers, card titles, primary field labels, Prompt N
GOLD = "\033[38;5;220m"    # explanation text & tutorials ONLY
GREEN = "\033[32m"         # user input, user/cmd output, PASS, [X], approve 1, token counts
WHITE = "\033[97m"         # GemmaHarness / API response & Current Action text
L_GRAY = "\033[37m"        # general output, User:/Parser:/Output:, Select orders, quotes
D_GRAY = "\033[90m"        # borders, rule bars, colons ':', notices, parser details, est saved
RED = "\033[91m"           # alerts, warnings, FAIL, confirmation label, make changes 2
PURPLE = "\033[95m"        # [DEBUG VARS] lines
RESET = "\033[0m"

COLOR_TOKENS = {
    "d_blue": D_BLUE,
    "l_blue": L_BLUE,
    "orange": ORANGE,
    "gold": GOLD,
    "green": GREEN,
    "white": WHITE,
    "l_gray": L_GRAY,
    "d_gray": D_GRAY,
    "red": RED,
    "purple": PURPLE,
    "plain": "",
}


def supports_color(stream=None):
    st = stream if stream is not None else sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("GEMMA_FORCE_COLOR") == "1":
        return True
    try:
        if hasattr(st, "isatty") and st.isatty():
            return True
    except Exception:
        pass
    try:
        return sys.stdout.isatty()
    except Exception:
        return False


def style(text, color_key="plain", stream=None):
    s = str(text)
    if not s or color_key == "plain":
        return s
    if not supports_color(stream):
        return s
    code = COLOR_TOKENS.get(color_key, "")
    if not code:
        return s
    return code + s + RESET


def strip_ansi(text):
    return ANSI_RE.sub("", str(text))


def visible_len(text):
    return len(strip_ansi(text))


def term_width(default=76, min_w=42, max_w=108):
    try:
        cols = shutil.get_terminal_size((default, 24)).columns
    except Exception:
        cols = default
    return max(min_w, min(max_w, int(cols or default)))


def _tokenize_spans(spans):
    tokens = []
    for text, ck in spans:
        s = str(text)
        if not s:
            continue
        pos = 0
        for m in re.finditer(r"(\s+|\S+)", s):
            if m.start() > pos:
                tokens.append((s[pos:m.start()], ck))
            tokens.append((m.group(0), ck))
            pos = m.end()
    return tokens


def _split_long_word(word, ck, max_len):
    out = []
    idx = 0
    while idx < len(word):
        out.append((word[idx:idx + max_len], ck))
        idx += max_len
    return out


def wrap_spans(spans, width):
    w = max(12, int(width))
    tokens = _tokenize_spans(spans)
    if not tokens:
        return [[("", "plain")]]
    lines = []
    cur = []
    cur_len = 0

    for tok_txt, ck in tokens:
        is_ws = tok_txt.isspace()
        if not cur and is_ws:
            continue
        if cur_len + len(tok_txt) <= w:
            cur.append((tok_txt, ck))
            cur_len += len(tok_txt)
        else:
            if cur:
                while cur and cur[-1][0].isspace():
                    cur_len -= len(cur[-1][0])
                    cur.pop()
                if cur:
                    lines.append(cur)
                cur = []
                cur_len = 0
            if is_ws:
                continue
            if len(tok_txt) <= w:
                cur = [(tok_txt, ck)]
                cur_len = len(tok_txt)
            else:
                parts = _split_long_word(tok_txt, ck, w)
                for p in parts[:-1]:
                    lines.append([p])
                cur = [parts[-1]]
                cur_len = len(parts[-1][0])

    if cur:
        while cur and cur[-1][0].isspace():
            cur.pop()
        if cur:
            lines.append(cur)
    if not lines:
        lines.append([("", "plain")])
    return lines


def render_spans(spans, stream=None):
    parts = []
    use_color = supports_color(stream)
    for txt, ck in spans:
        if not txt:
            continue
        code = COLOR_TOKENS.get(ck, "") if use_color else ""
        if code:
            parts.append(code + txt + RESET)
        else:
            parts.append(txt)
    return "".join(parts)


def wrap_plain_text(text, width):
    w = max(16, int(width))
    out = []
    for raw_line in str(text).splitlines() or [""]:
        wrapped = wrap_spans([(raw_line, "plain")], w)
        for line_spans in wrapped:
            out.append("".join(t for t, _ in line_spans))
    return out


def render_header(title, summary=None, width=76, stream=None):
    w = max(42, int(width))
    bar = style("══", "d_gray", stream)
    hdr = style(str(title).strip(), "orange", stream)
    lines = ["%s %s %s" % (bar, hdr, bar)]
    if summary:
        for sl in wrap_plain_text(summary, w):
            lines.append(style(sl, "gold", stream))
    return "\n".join(lines)


def _normalize_row(row):
    if isinstance(row, list):
        return row
    if isinstance(row, tuple) and len(row) == 2 and isinstance(row[1], str):
        return [(str(row[0]), row[1])]
    return [(strip_ansi(str(row)), "l_gray")]


def box_card(title, rows, width=76, footer=None, summary=None, prefix_badge=None, stream=None, **_ignored):
    w = max(42, int(width))
    pref_w = visible_len(prefix_badge) if prefix_badge else 0
    box_w = max(36, w - pref_w)
    inner = box_w - 4

    b_tl = style("╭" + ("─" * (box_w - 2)) + "╮", "d_gray", stream)
    b_sep = style("├" + ("─" * (box_w - 2)) + "┤", "d_gray", stream)
    b_bot = style("╰" + ("─" * (box_w - 2)) + "╯", "d_gray", stream)
    vb = style("│", "d_gray", stream)

    out = []
    if summary:
        for sl in wrap_plain_text(summary, w):
            out.append(style(sl, "gold", stream))

    box_lines = [b_tl]
    for tline in wrap_spans([(strip_ansi(str(title)), "orange")], inner):
        vlen = sum(len(t) for t, _ in tline)
        pad = " " * max(0, inner - vlen)
        box_lines.append("%s %s%s %s" % (vb, render_spans(tline, stream), pad, vb))

    box_lines.append(b_sep)
    if not rows:
        rows = [[("", "l_gray")]]
    for row in rows:
        if row == "---":
            box_lines.append(b_sep)
            continue
        spans = _normalize_row(row)
        split_groups = [[]]
        for txt, ck in spans:
            segs = str(txt).split("\n")
            for i, seg in enumerate(segs):
                if i > 0:
                    split_groups.append([])
                if seg:
                    split_groups[-1].append((seg, ck))
        for grp in split_groups:
            for wline in wrap_spans(grp, inner):
                vlen = sum(len(t) for t, _ in wline)
                pad = " " * max(0, inner - vlen)
                box_lines.append("%s %s%s %s" % (vb, render_spans(wline, stream), pad, vb))

    if footer is not None:
        box_lines.append(b_sep)
        f_list = footer if (isinstance(footer, list) and footer and isinstance(footer[0], list)) else [footer]
        for fitem in f_list:
            fspans = _normalize_row(fitem)
            for wline in wrap_spans(fspans, inner):
                vlen = sum(len(t) for t, _ in wline)
                pad = " " * max(0, inner - vlen)
                box_lines.append("%s %s%s %s" % (vb, render_spans(wline, stream), pad, vb))

    box_lines.append(b_bot)

    if prefix_badge:
        blank_pref = " " * pref_w
        for idx, bl in enumerate(box_lines):
            out.append((prefix_badge if idx == 0 else blank_pref) + bl)
    else:
        out.extend(box_lines)
    return "\n".join(out)


def render_clean_var_lines(var_values, debug_mode=False, width=76, stream=None):
    import ui_settings as st
    out = []
    for tag, label, val in st.compose_clean_response(var_values, debug_mode=debug_mode):
        if tag == "debug":
            line_txt = "%s %s" % (label, val)
            for wl in wrap_plain_text(line_txt, width):
                out.append(style(wl, "purple", stream))
        elif tag == "notice":
            spans = [(label, "red"), (": ", "d_gray"), (val, "l_gray")]
            for wline in wrap_spans(spans, width):
                out.append(render_spans(wline, stream))
        else:
            spans = [(label, "orange"), (": ", "d_gray"), (val, "white")]
            for wline in wrap_spans(spans, width):
                out.append(render_spans(wline, stream))
    return out


def render_approval_card(title, bullets, width=76, stream=None):
    rows = []
    for b in bullets:
        if isinstance(b, list):
            rows.append(b)
        else:
            rows.append([("• " + str(b), "l_gray")])
    footer = [
        ("Do you approve? ", "l_gray"),
        ("1", "green"),
        (" to approve, ", "l_gray"),
        ("2", "red"),
        (" to make changes", "l_gray"),
    ]
    return box_card(title, rows, width=width, footer=footer, stream=stream)


def resolve_approval(choice):
    c = (choice or "").strip().lower()
    if c in ("1", "y", "yes", "ok", "approve", "go"):
        return ("approved", "")
    if c == "2":
        return ("changes", "User requested changes.")
    if c.startswith("2 "):
        return ("changes", c[2:].strip())
    return ("changes", (choice or "").strip())


class ThinkingBar:
    FRAMES = ("|", "/", "-", "\\")

    def __init__(self, stream=None, animate=None, width=None):
        self.stream = stream if stream is not None else sys.stdout
        if animate is None:
            self.animate = supports_color(self.stream)
        else:
            self.animate = bool(animate)
        self.width = width
        self.history = []
        self._last_action = None

    def _w(self):
        return int(self.width) if self.width is not None else term_width(default=76, min_w=36, max_w=120)

    def format_done_lines(self, action_text, elapsed_s=0.55):
        spans = [
            ("Thinking Done", "green"),
            (". ", "l_gray"),
            ("Current Action", "l_gray"),
            (": ", "d_gray"),
            (str(action_text), "white"),
            (" ", "plain"),
            ("(%.2fs)" % max(0.01, float(elapsed_s)), "l_blue"),
        ]
        return [render_spans(wl, self.stream) for wl in wrap_spans(spans, self._w())]

    def format_done(self, action_text, elapsed_s=0.55):
        return "\n".join(self.format_done_lines(action_text, elapsed_s))

    def _fit_single_row(self, spinner_char, action_text):
        cols = self._w()
        prefix = "[%s] Thinking... " % spinner_char
        max_act = max(8, cols - len(prefix) - 3)
        act = str(action_text)
        if len(act) > max_act:
            act = act[:max_act - 3] + "..."
        return (
            "\r\033[2K"
            + style(prefix, "d_gray", self.stream)
            + style(act, "l_gray", self.stream)
        )

    def think_sequence(self, thoughts, final_action, step_dur=0.45):
        seen = []
        for th_txt in thoughts:
            t = str(th_txt).strip()
            if t and t not in seen:
                seen.append(t)
        t0 = time.monotonic()
        if self.animate and seen:
            for th_txt in seen:
                steps = max(4, int(round(step_dur / 0.11)))
                delay = step_dur / float(steps)
                for i in range(steps):
                    msg = self._fit_single_row(self.FRAMES[i % len(self.FRAMES)], th_txt)
                    try:
                        self.stream.write(msg)
                        self.stream.flush()
                    except Exception:
                        break
                    time.sleep(delay)
        elapsed = max(0.35, time.monotonic() - t0) if self.animate else max(0.45, step_dur * max(1, len(seen)))

        lines_out = []
        for idx, th_txt in enumerate(seen):
            if idx == len(seen) - 1 and th_txt == final_action:
                continue
            for wl in wrap_spans([("  • ", "d_gray"), (th_txt, "l_gray")], self._w()):
                lines_out.append(render_spans(wl, self.stream))
        lines_out.extend(self.format_done_lines(final_action, elapsed))

        block = "\n".join(lines_out) + "\n"
        if self.animate:
            block = "\r\033[2K" + block
        try:
            self.stream.write(block)
            self.stream.flush()
        except Exception:
            pass
        self.history.extend(seen)
        self._last_action = str(final_action)
        return block

    def pulse(self, action_text, dur_s=0.55):
        return self.think_sequence([action_text], action_text, step_dur=dur_s)
