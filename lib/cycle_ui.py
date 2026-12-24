"""GemmaHarness Phase 5 unified zero-leak Cycle Run UI renderer.

Single shared layout for both (Manual) and (Autonomous) so differences stay
slight: title badge + color, and the approval prompt on Manual pending runs.
Uses native thinking_ui.COLOR_TOKENS with zero bleed and zero EXIT footer.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
RST = "\033[0m"
PASSTHROUGH_TAG = "@@GH_UI_RAW@@"
DEFAULT_WIDTH = 60

_FALLBACK_PAL = {
    "orange": "\033[38;5;208m",
    "gold": "\033[38;5;220m",
    "green": "\033[32m",
    "red": "\033[91m",
    "l_blue": "\033[96m",
    "l_gray": "\033[37m",
    "d_gray": "\033[90m",
    "white": "\033[1;37m",
    "plain": "",
}

Span = Tuple[str, str]


def _load_pal() -> dict:
    pal = dict(_FALLBACK_PAL)
    try:
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import thinking_ui as th  # type: ignore
        toks = getattr(th, "COLOR_TOKENS", None)
        if isinstance(toks, dict):
            for k in ("orange", "gold", "green", "red", "l_blue", "l_gray", "d_gray", "white"):
                v = toks.get(k)
                if isinstance(v, str) and "\x1b[" in v:
                    pal[k] = v
    except Exception:
        pass
    return pal


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s or "")


def vis_len(s: str) -> int:
    return len(strip_ansi(s))


def _st(txt: str, role: str, pal: dict, col: bool) -> str:
    if not txt:
        return ""
    if not col or role == "plain" or not pal.get(role):
        return txt
    return f"{pal[role]}{strip_ansi(txt)}{RST}"


def _wrap(text: str, w: int) -> List[str]:
    clean = strip_ansi(text or "").replace("\u26a0", "").strip()
    if not clean:
        return [""]
    if w <= 4:
        return [clean[:w]]
    lines, cur = [], ""
    for wd in clean.split():
        if len(wd) > w:
            if cur:
                lines.append(cur)
                cur = ""
            while len(wd) > w:
                lines.append(wd[:w])
                wd = wd[w:]
            cur = wd
            continue
        cand = wd if not cur else f"{cur} {wd}"
        if len(cand) <= w:
            cur = cand
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines or [""]


def _bline(spans: Sequence[Span], inner: int, pal: dict, col: bool) -> str:
    trimmed: List[Span] = []
    used = 0
    for txt, role in spans:
        c = strip_ansi(txt).replace("\u26a0", "")
        if not c:
            continue
        rem = inner - used
        if rem <= 0:
            break
        if len(c) <= rem:
            trimmed.append((c, role))
            used += len(c)
        else:
            trimmed.append((c[: max(0, rem - 1)] + "~", role))
            used = inner
            break
    pad = " " * max(0, inner - used)
    vb = _st("│", "d_gray", pal, col)
    body = "".join(_st(t, r, pal, col) for t, r in trimmed)
    return f"{vb} {body}{pad} {vb}"


def _kv(
    out: List[str],
    lab: Sequence[Span],
    body: str,
    inner: int,
    pal: dict,
    col: bool,
    body_role: str = "l_gray",
    lead_span: Optional[Span] = None,
) -> None:
    prefix_sp = list(lab)
    lw = sum(len(strip_ansi(t)) for t, _ in prefix_sp)
    if lead_span:
        prefix_sp.extend([(" ", "plain"), lead_span, (" ", "plain"), ("-", "d_gray")])
        lw += 3 + len(strip_ansi(lead_span[0]))
    av = inner - lw - 1
    if av >= 18:
        ws = _wrap(body, av)
        out.append(_bline(prefix_sp + [(" " + ws[0], body_role)], inner, pal, col))
        if len(ws) > 1:
            for ln in _wrap(" ".join(ws[1:]), inner - 2):
                out.append(_bline([("  " + ln, body_role)], inner, pal, col))
    else:
        out.append(_bline(prefix_sp, inner, pal, col))
        for ln in _wrap(body, inner - 2):
            out.append(_bline([("  " + ln, body_role)], inner, pal, col))


def _bullets(out: List[str], items: Sequence[str], inner: int, pal: dict, col: bool, role: str = "l_gray") -> None:
    for it in items:
        for i, ln in enumerate(_wrap(str(it), inner - 4)):
            if i == 0:
                out.append(_bline([("  ", "plain"), ("-", "d_gray"), (" ", "plain"), (ln, role)], inner, pal, col))
            else:
                out.append(_bline([("    " + ln, role)], inner, pal, col))


def _rule(ch_l: str, ch_r: str, inner: int, pal: dict, col: bool) -> str:
    return _st(ch_l + ("─" * (inner + 2)) + ch_r, "d_gray", pal, col)


def _title(mode_label: str, cid: str) -> List[Span]:
    is_man = mode_label == "Manual"
    tag = "(Manual)" if is_man else "(Autonomous)"
    tc = "green" if is_man else "red"
    sp: List[Span] = [("GemmaHarness", "orange"), (" ", "plain"), ("Cycle", "gold"), (" ", "plain"), (tag, tc)]
    if cid:
        sp.extend([("  ", "plain"), (cid, "l_blue")])
    return sp


def _risk_color(lvl: str) -> str:
    v = (lvl or "").strip().lower()
    if v.startswith(("hi", "crit")):
        return "red"
    if v.startswith(("med", "mod")):
        return "gold"
    return "green"


def _counts(root: Optional[Path]) -> dict:
    c = {"reports": 27, "thoughts": 25, "gaps": 69}
    if not root:
        return c
    try:
        r = root / "state" / "p4" / "reports.sqlite"
        if r.is_file():
            con = sqlite3.connect(f"file:{r}?mode=ro", uri=True)
            c["reports"] = con.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
            con.close()
        b = root / "state" / "p4" / "brain.sqlite"
        if b.is_file():
            con = sqlite3.connect(f"file:{b}?mode=ro", uri=True)
            c["thoughts"] = con.execute("SELECT COUNT(*) FROM thoughts").fetchone()[0]
            c["gaps"] = con.execute("SELECT COUNT(*) FROM capability_gaps").fetchone()[0]
            con.close()
    except Exception:
        pass
    return c


def render_cycle_card(
    mode_label: str,
    data: Optional[dict] = None,
    width: int = DEFAULT_WIDTH,
    mode: str = "ansi",
) -> str:
    is_man = mode_label == "Manual"
    d = data or (sample_manual_data() if is_man else sample_autonomous_data())
    col, pal, inner = (mode != "plain"), _load_pal(), max(44, int(width)) - 4
    out = [
        _rule("╭", "╮", inner, pal, col),
        _bline(_title("Manual" if is_man else "Autonomous", str(d.get("cycle_id", ""))), inner, pal, col),
        _rule("├", "┤", inner, pal, col),
    ]
    # Shared pre-run block (Actions / Risk for batch / Expected / Pre Run Thoughts / Purpose)
    out.append(_bline([("Actions:", "d_gray")], inner, pal, col))
    _bullets(out, d.get("actions") or [], inner, pal, col, role="l_gray")
    rlvl = str(d.get("risk_level", "low"))
    rnote = str(d.get("risk_note", d.get("risk", "")))
    _kv(out, [("Risk for batch", "red"), (":", "d_gray")], rnote, inner, pal, col, body_role="l_gray", lead_span=(rlvl, _risk_color(rlvl)))
    _kv(out, [("Expected:", "d_gray")], str(d.get("expected", "")), inner, pal, col, body_role="l_gray")
    out.append(_rule("├", "┤", inner, pal, col))
    _kv(out, [("Pre Run Thoughts", "orange"), (":", "d_gray")], str(d.get("pre_run_thoughts", "")), inner, pal, col, body_role="white")
    _kv(out, [("Purpose:", "d_gray")], str(d.get("purpose", "")), inner, pal, col, body_role="l_gray")

    # Slight difference #2: approval prompt only on Manual pending runs
    if is_man and d.get("pending_approval", True):
        out.append(_rule("├", "┤", inner, pal, col))
        out.append(
            _bline(
                [("1.", "gold"), (" ", "plain"), ("Approve", "green"), ("     ", "plain"), ("2.", "gold"), (" ", "plain"), ("New Instructions", "d_gray")],
                inner, pal, col,
            )
        )

    # Shared execution groups (when present)
    groups = d.get("groups") or []
    if groups:
        out.append(_rule("├", "┤", inner, pal, col))
        for gid, gt, gs, steps in groups:
            gc = "green" if gs == "OK" else ("red" if gs == "FAIL" else "gold")
            gp = max(1, inner - len(gid) - 1 - len(gt) - len(gs))
            out.append(_bline([(gid, "gold"), (" ", "plain"), (gt, "white"), (" " * gp, "plain"), (gs, gc)], inner, pal, col))
            for sn, ss, sd in steps:
                sc = "green" if ss == "OK" else ("red" if ss == "FAIL" else "gold")
                lft = f"  {sn}"
                gp2 = max(1, inner - len(lft) - len(ss) - (len(sd) + 1 if sd else 0))
                sp: List[Span] = [(lft, "l_gray"), (" " * gp2, "plain"), (ss, sc)]
                if sd:
                    sp.extend([(" ", "plain"), (sd, "l_blue")])
                out.append(_bline(sp, inner, pal, col))

    # Shared FINAL REPORT block (both Manual and Autonomous)
    out.append(_rule("├", "┤", inner, pal, col))
    rs = str(d.get("status", "complete"))
    out.append(
        _bline(
            [("FINAL REPORT", "red"), (" ", "plain"), (f"|{rs}|", "green" if rs == "complete" else "red"), (" ", "plain"), (f"({d.get('elapsed', '0.00s')})", "l_blue")],
            inner, pal, col,
        )
    )
    _kv(out, [("Outcome:", "d_gray")], str(d.get("outcome", "")), inner, pal, col, body_role="l_gray")
    out.append(_rule("├", "┤", inner, pal, col))
    _kv(out, [("My Thoughts Are", "orange"), (":", "d_gray")], str(d.get("my_thoughts", "")), inner, pal, col, body_role="white")
    oi = d.get("open_items") or []
    out.append(_bline([("Open items", "orange"), (":", "d_gray")], inner, pal, col))
    _bullets(out, oi if oi else ["none"], inner, pal, col, role="white")
    sg = d.get("suggestions_next") or []
    if sg:
        out.append(_bline([("Suggestions next", "red"), (":", "d_gray")], inner, pal, col))
        _bullets(out, sg, inner, pal, col, role="white")
    out.append(_rule("╰", "╯", inner, pal, col))
    return "\n".join(out)


def render_manual_screen(data: Optional[dict] = None, width: int = DEFAULT_WIDTH, mode: str = "ansi") -> str:
    return render_cycle_card("Manual", data, width=width, mode=mode)


def render_autonomous_screen(data: Optional[dict] = None, width: int = DEFAULT_WIDTH, mode: str = "ansi") -> str:
    return render_cycle_card("Autonomous", data, width=width, mode=mode)


def sample_manual_data(root: Optional[Path] = None) -> dict:
    c = _counts(root)
    return {
        "cycle_id": "P5-B5",
        "actions": [
            "Unify Manual & Autonomous UI layout cleanly.",
            "Highlight thoughts, open items, suggestions white.",
            "Probe cycle modules and failing/slow tests.",
        ],
        "risk_level": "low",
        "risk_note": "UI update + read-only probes; G1 intact.",
        "expected": "Matching unified cards, exact test diagnosis.",
        "pre_run_thoughts": (
            f"State live ({c['reports']} reports, {c['thoughts']} thoughts, "
            f"{c['gaps']} gaps). Inspecting core before edits."
        ),
        "purpose": "Lock unified UI & map cycle internals.",
        "pending_approval": True,
        "groups": [
            ("G1", "UI + Probe", "OK", [("1.1 unify cycle_ui.py", "OK", "0.09s"), ("1.2 audit cycle + tests", "OK", "0.24s")]),
        ],
        "status": "complete",
        "elapsed": "0.33s",
        "outcome": "Unified Manual UI & probe complete.",
        "my_thoughts": "Ready to switch to GemmaHarness cycle testing.",
        "open_items": [
            "Wire cycle_ui into cycle_engine_ui.py.",
            "Fix phase_b/phase_c (rc=5) & 2 slow test suites.",
        ],
        "suggestions_next": [
            "Batch 6: wire UI + probe real cycle weaknesses.",
            "Batch 7: upgrade nl_parser & error_diagnoser.",
        ],
    }


def sample_autonomous_data(root: Optional[Path] = None) -> dict:
    d = sample_manual_data(root)
    d["pending_approval"] = False
    d["outcome"] = "Unified Autonomous UI & probe complete."
    return d


def wrap_ansi_passthrough(rendered: str) -> str:
    return f"{PASSTHROUGH_TAG}\n{rendered}"


def self_check(rendered: str, expected_width: int = DEFAULT_WIDTH) -> dict:
    lines = rendered.splitlines()
    widths = sorted(set(vis_len(ln) for ln in lines))
    has_warn = "\u26a0" in rendered
    has_exit = "EXIT rc=" in strip_ansi(rendered)
    nested = unclosed = 0
    for ln in lines:
        op = False
        for m in ANSI_RE.finditer(ln):
            if m.group(0) == RST:
                op = False
            else:
                if op:
                    nested += 1
                op = True
        if op:
            unclosed += 1
    ok = (widths == [expected_width]) and not has_warn and not has_exit and nested == 0 and unclosed == 0
    return {"ok": ok, "lines": len(lines), "widths": widths, "has_warn": has_warn, "has_exit": has_exit, "nested": nested, "unclosed": unclosed}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", choices=("manual", "auto"), default="manual")
    ap.add_argument("--width", type=int, default=DEFAULT_WIDTH)
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    mode = "plain" if a.plain else "ansi"
    out = render_manual_screen(sample_manual_data(root), a.width, mode) if a.demo == "manual" else render_autonomous_screen(sample_autonomous_data(root), a.width, mode)
    if a.check:
        res = self_check(out, a.width)
        print(json.dumps(res, sort_keys=True))
        return 0 if res["ok"] else 1
    print(wrap_ansi_passthrough(out) if a.raw else out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
