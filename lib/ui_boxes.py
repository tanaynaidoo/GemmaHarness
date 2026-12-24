"""GemmaHarness V2 UI renderer: frozen 12-colour palette, zero leak, RAW_CAP=60."""
import re

ANSI_RE = re.compile(r"\033\[[0-9;]*m")
RAW_CAP = 60
VIS_CAP = 48

# Exact 12-colour frozen palette (plus RESET)
PAL = {
    "CY": "\033[1;36m",      # Cyan: panel borders (═, ─)
    "YE": "\033[1;33m",      # Yellow: Cycle, group headers, LITE AGENT
    "GR": "\033[0;32m",      # Green: section name after ·
    "BGR": "\033[1;32m",     # Bright green: [auto], [status], |complete|, ✓, low risk
    "BL": "\033[0;34m",      # Blue: elapsed seconds, Expected
    "MA": "\033[1;35m",      # Magenta: reserved
    "GY": "\033[0;90m",      # Dark grey: colons, labels, |pending|, ○, report body
    "LG": "\033[0;37m",      # Light grey: stage names, values, risk text
    "WH": "\033[1;37m",      # White: Pre Run Thoughts body
    "RE": "\033[1;31m",      # Red: FINAL REPORT, Autonomous, |failed|, ⚠, ✗, high risk
    "TE": "\033[0;36m",      # Teal: stage IDs (1.1, 21.1)
    "OR": "\033[38;5;208m",  # Orange: GemmaHarness, [choice], [actions], thoughts/open
    "R": "\033[0m",
}

BOLD_KEYS = {"CY", "YE", "BGR", "MA", "WH", "RE"}


def vis_len(s: str) -> int:
    return len(ANSI_RE.sub("", s))


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def _norm_mode(ascii_only: bool = False, plain: bool = False) -> str:
    if plain:
        return "plain"
    if ascii_only:
        return "ascii"
    return "color"


def _tx(s: str, mode: str) -> str:
    if mode != "ascii":
        return s
    return (
        s.replace("═", "=").replace("─", "-").replace("│", "|")
         .replace("✓", "+").replace("✗", "x").replace("○", "o")
         .replace("⚠", "!").replace("·", ".").replace("—", "-")
    )


def span_line(parts, plain: bool = False, ascii_only: bool = False) -> str:
    """Render [(text, color_key_or_None), ...] with zero colour/bold leakage."""
    mode = _norm_mode(ascii_only, plain)
    if mode == "plain":
        return "".join(_tx(t, mode) for t, _ in parts)
    out = []
    cur_bold = False
    for text, key in parts:
        if not text:
            continue
        t = _tx(text, mode)
        if key is None:
            if out and not out[-1].endswith(PAL["R"]):
                out.append(PAL["R"])
            out.append(t)
            cur_bold = False
        else:
            # 256-colour OR does not clear bold in terminals; reset first if bold was active
            if key == "OR" and cur_bold:
                out.append(PAL["R"])
            out.append(PAL[key] + t)
            cur_bold = key in BOLD_KEYS
    if out and not out[-1].endswith(PAL["R"]):
        out.append(PAL["R"])
    return "".join(out)


def divider(ch: str = "─", width: int = VIS_CAP, plain: bool = False, ascii_only: bool = False) -> str:
    w = max(8, min(width, VIS_CAP))
    return span_line([(ch * w, "CY")], plain=plain, ascii_only=ascii_only)


def _wrap_words(text: str, width: int) -> list:
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def block(text: str, color: str = "GY", indent: str = "  ",
          plain: bool = False, ascii_only: bool = False) -> list:
    """Wrap body text strictly so raw len <= RAW_CAP."""
    overhead = (0 if plain else len(PAL[color]) + len(PAL["R"])) + len(indent)
    max_body = max(12, min(VIS_CAP - len(indent), RAW_CAP - overhead))
    return [span_line([(indent + ln, color)], plain=plain, ascii_only=ascii_only)
            for ln in _wrap_words(text, max_body)]


def label_line(label: str, label_color: str = "GY", value: str = "",
               value_color: str = "LG", plain: bool = False, ascii_only: bool = False) -> str:
    """Emit '<label>:<value>' with colon ALWAYS in GY to stop colour leak."""
    parts = [(label + ":", "GY")] if label_color == "GY" else [(label, label_color), (":", "GY")]
    if value:
        parts.append((" " + value, value_color))
    ln = span_line(parts, plain=plain, ascii_only=ascii_only)
    if len(ln) <= RAW_CAP or not value:
        return ln
    trim = max(4, len(value) - (len(ln) - RAW_CAP) - 2)
    parts[-1] = (" " + value[:trim] + "..", value_color)
    return span_line(parts, plain=plain, ascii_only=ascii_only)


def title_bar(left: str = "GemmaHarness", mid: str = "Cycle", right: str = "Autonomous",
              plain: bool = False, ascii_only: bool = False) -> str:
    """OR left, YE mid, RE right — spaces folded into tokens to stay <= 60 raw chars."""
    return span_line(
        [(left + " ", "OR"), (mid + " ", "YE"), (right, "RE")],
        plain=plain, ascii_only=ascii_only,
    )


def group_bar(title: str, state: str = "complete", elapsed: str = "",
              plain: bool = False, ascii_only: bool = False) -> str:
    st_col = "BGR" if state == "complete" else ("RE" if state == "failed" else "GY")
    parts = [(title + " ", "YE"), (f"|{state}|", st_col)]
    if elapsed:
        parts.append((" " + elapsed, "BL"))
    return span_line(parts, plain=plain, ascii_only=ascii_only)


def stage_line(sid: str, label: str, ok, elapsed: str = "",
               plain: bool = False, ascii_only: bool = False) -> str:
    """TE id, LG label, BGR ✓ / RE ✗ / GY ○, BL elapsed; auto-fits RAW_CAP=60."""
    mark = "○" if ok is None else ("✓" if ok else "✗")
    mcol = "GY" if ok is None else ("BGR" if ok else "RE")
    tail = (" " + elapsed, "BL") if elapsed else None
    def build(lbl: str) -> str:
        p = [(sid + " ", "TE"), (lbl + " ", "LG"), (mark, mcol)]
        if tail:
            p.append(tail)
        return span_line(p, plain=plain, ascii_only=ascii_only)
    ln = build(label)
    if len(ln) <= RAW_CAP:
        return ln
    trim = max(4, len(label) - (len(ln) - RAW_CAP) - 2)
    return build(label[:trim] + "..")


def report_bar(state: str = "complete", elapsed: str = "",
               plain: bool = False, ascii_only: bool = False) -> str:
    st_col = "BGR" if state == "complete" else ("RE" if state == "failed" else "GY")
    parts = [("FINAL REPORT ", "RE"), (f"|{state}|", st_col)]
    if elapsed:
        parts.append((" " + elapsed, "BL"))
    return span_line(parts, plain=plain, ascii_only=ascii_only)


def approve_box(text: str = "Approve? 1=yes, 2=make changes",
                plain: bool = False, ascii_only: bool = False) -> str:
    return span_line([(f"  │ {text} │", "LG")], plain=plain, ascii_only=ascii_only)


def validate_palette(lines: list) -> dict:
    """Verify zero unclosed ANSI, zero disallowed codes, max raw <= RAW_CAP."""
    allowed = set(PAL.values())
    bad_codes, unclosed, over = [], [], []
    for i, ln in enumerate(lines, 1):
        codes = ANSI_RE.findall(ln)
        for c in codes:
            if c not in allowed:
                bad_codes.append((i, c))
        if codes and not ln.endswith(PAL["R"]):
            unclosed.append(i)
        if len(ln) > RAW_CAP:
            over.append((i, len(ln), strip_ansi(ln)))
    return {
        "ok": not (bad_codes or unclosed or over),
        "bad_codes": bad_codes,
        "unclosed": unclosed,
        "over": over,
        "max_raw": max((len(x) for x in lines), default=0),
        "max_vis": max((vis_len(x) for x in lines), default=0),
    }
