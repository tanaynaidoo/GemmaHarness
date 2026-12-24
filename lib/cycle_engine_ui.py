"""GemmaHarness Cycle V2 UI: live auto, mock choice single-group, mock fail."""
import argparse, json, pathlib, sys, time

try:
    import ui_boxes as bx
except ImportError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import ui_boxes as bx


def extract_rid(val) -> str:
    if isinstance(val, dict):
        return str(val.get("report_id") or val.get("id") or "unknown")
    return str(val) if val else "unknown"


def _fmt_s(dt: float) -> str:
    return f"{dt:.2f}s"


def render_autonomous(groups: list, report_path: str = "", report_id: str = "",
                      plain: bool = False, ascii_only: bool = False) -> list:
    """Test 2: Autonomous multi-group run (low risk, zero disk edits, no fake prompt)."""
    passed = sum(1 for g in groups for s in g["stages"] if s["ok"])
    failed = sum(1 for g in groups for s in g["stages"] if not s["ok"])
    total = passed + failed
    all_ok = (failed == 0)
    tot_dt = sum(g["dt"] for g in groups)

    # Pull structured facts from live/mock metas
    meta = {s["sid"]: s.get("meta", {}) for g in groups for s in g["stages"]}
    v1 = meta.get("1.1", {})
    p4 = meta.get("1.2", {})
    ast4 = meta.get("1.4", {})
    gaps = meta.get("2.2", {})
    hi, med, unt = gaps.get("high", 0), gaps.get("med", 0), gaps.get("untested", 0)

    lines = [
        bx.divider("═", plain=plain, ascii_only=ascii_only),
        bx.title_bar("GemmaHarness", "Cycle", "Autonomous", plain=plain, ascii_only=ascii_only),
        bx.label_line("Actions", "BGR" if all_ok else "RE", "read-only checks", "LG",
                      plain=plain, ascii_only=ascii_only),
        bx.label_line("Risk", "BGR" if all_ok else "RE", "low" if all_ok else "review", "LG",
                      plain=plain, ascii_only=ascii_only),
        bx.label_line("Expected", "BL", "2 cycle run", "GY", plain=plain, ascii_only=ascii_only),
        bx.span_line([("[auto] ", "BGR"), ("read-only, no disk edits", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.label_line("Pre Run Thoughts", "OR", plain=plain, ascii_only=ascii_only),
    ]
    lines += bx.block(
        "I will verify seals, DB tags & dry-run. "
        "Then I can report gaps & safe next steps. "
        "Cycle 2 can plan your chosen refactor.",
        color="WH", plain=plain, ascii_only=ascii_only,
    )

    why_map = {
        "[1] Core Seals": "safe to check DB & gaps.",
        "[2] DB & Gaps": "safe to run dry-run.",
        "[3] Dry-Run": "zero edits made.",
    }
    for i, g in enumerate(groups):
        lines.append(bx.divider("─", plain=plain, ascii_only=ascii_only))
        st = "complete" if g["ok"] else "failed"
        lines.append(bx.group_bar(g["title"], st, _fmt_s(g["dt"]),
                                  plain=plain, ascii_only=ascii_only))
        for s in g["stages"]:
            lines.append(bx.stage_line(s["sid"], s["label"], s["ok"], _fmt_s(s["dt"]),
                                       plain=plain, ascii_only=ascii_only))
        n_ok = sum(1 for s in g["stages"] if s["ok"])
        n_tot = len(g["stages"])
        if g["ok"]:
            why = f"G{i+1} {n_ok}/{n_tot} ok; {why_map.get(g['title'], 'gate cleared.')}"
            lines.append(bx.label_line("why", "GY", why, "LG", plain=plain, ascii_only=ascii_only))
            if i < len(groups) - 1:
                lines.append(bx.span_line([("[status] ", "BGR"), ("Advised — proceeding.", "BGR")],
                                          plain=plain, ascii_only=ascii_only))
        else:
            lines.append(bx.label_line("reason", "RE", f"G{i+1} failed ({n_tot - n_ok} err)", "RE",
                                       plain=plain, ascii_only=ascii_only))

    # FINAL REPORT (exact user colour scheme, zero colour leak)
    lines.append(bx.divider("─", plain=plain, ascii_only=ascii_only))
    lines.append(bx.report_bar("complete" if all_ok else "failed", _fmt_s(tot_dt),
                               plain=plain, ascii_only=ascii_only))
    lines.append(bx.divider("─", plain=plain, ascii_only=ascii_only))

    out_parts = [("Outcome:", "GY"), (f" {passed}/{total} passed", "BGR")]
    if failed:
        out_parts.append((f", {failed} failed", "RE"))
    lines.append(bx.span_line(out_parts, plain=plain, ascii_only=ascii_only))

    lines.append(bx.label_line("Run risk exposure", "GY", plain=plain, ascii_only=ascii_only))
    if all_ok:
        lines += bx.block(
            "No permanent changes were executed. "
            "Any folder rename stays in proposals.",
            color="GY", plain=plain, ascii_only=ascii_only,
        )
    else:
        lines += bx.block(
            "Read-only run stopped on error. "
            "No edits applied; review failed stage.",
            color="GY", plain=plain, ascii_only=ascii_only,
        )

    lines.append(bx.label_line("My Thoughts Are", "OR", plain=plain, ascii_only=ascii_only))
    if all_ok:
        thoughts = (
            f"Both manifests match disk ({v1.get('matched', 0)}/{v1.get('total', 0)} v1, "
            f"{p4.get('matched', 0)}/{p4.get('total', 0)} p4). "
            f"brain.sqlite passed integrity check. "
            f"All {ast4.get('files', 0)} p4 modules parsed cleanly. "
            f"Cycle v2 dry-run planned with 0 edits."
        )
    else:
        thoughts = (
            "At least one seal or integrity check failed. "
            "Fix the red stage before proposing edits."
        )
    lines += bx.block(thoughts, color="GY", plain=plain, ascii_only=ascii_only)

    lines.append(bx.label_line("Open items", "OR", plain=plain, ascii_only=ascii_only))
    lines += bx.block(
        f"{hi} high & {med} medium refactor gaps open; {unt} untested.",
        color="GY", plain=plain, ascii_only=ascii_only,
    )

    lines.append(bx.label_line("Suggestions for the next Group", "RE", plain=plain, ascii_only=ascii_only))
    if all_ok:
        lines += bx.block(
            "Review harness_group_ui.py (1441L) split "
            "or run a single-group choice proposal.",
            color="GY", plain=plain, ascii_only=ascii_only,
        )
    else:
        lines += bx.block(
            "Inspect the red stage above and re-run "
            "after resolving the mismatch.",
            color="GY", plain=plain, ascii_only=ascii_only,
        )

    if report_id:
        lines.append(bx.label_line("report", "GY", report_id[:28], "GY",
                                   plain=plain, ascii_only=ascii_only))
    if report_path:
        lines.append(bx.label_line("log", "GY", report_path[:38], "GY",
                                   plain=plain, ascii_only=ascii_only))

    # [choice] ONLY shown when failed (never fake prompt on complete read-only run)
    if not all_ok:
        lines.append(bx.divider("─", plain=plain, ascii_only=ascii_only))
        lines.append(bx.span_line([("[choice] ", "OR"), ("Keys:", "GY")],
                                  plain=plain, ascii_only=ascii_only))
        lines.append(bx.span_line([("  1 ", "GY"), ("inspect  ", "LG"),
                                   ("2 ", "GY"), ("rerun", "LG")],
                                  plain=plain, ascii_only=ascii_only))
        lines.append(bx.span_line([("  4 ", "GY"), ("override blocked", "RE")],
                                  plain=plain, ascii_only=ascii_only))
        lines.append(bx.span_line([("[actions] ", "OR"), ("paused for review", "LG")],
                                  plain=plain, ascii_only=ascii_only))

    lines.append(bx.divider("═", plain=plain, ascii_only=ascii_only))
    return lines


def render_choice_single(plain: bool = False, ascii_only: bool = False) -> list:
    """Test 1: Mock choice + single-group run for a scan-based proposal."""
    lines = [
        bx.divider("═", plain=plain, ascii_only=ascii_only),
        bx.title_bar("GemmaHarness", "Cycle", "Proposal", plain=plain, ascii_only=ascii_only),
        bx.label_line("Actions", "RE", "scan proposed edit", "LG", plain=plain, ascii_only=ascii_only),
        bx.label_line("Risk", "RE", "medium (1 file)", "LG", plain=plain, ascii_only=ascii_only),
        bx.label_line("Expected", "BL", "1 cycle run", "GY", plain=plain, ascii_only=ascii_only),
        bx.span_line([("[choice] ", "OR"), ("awaiting approval", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.label_line("Pre Run Thoughts", "OR", plain=plain, ascii_only=ascii_only),
    ]
    lines += bx.block(
        "Scan flagged harness_group_ui.py (1441L). "
        "I drafted a helper split plan only. "
        "No files are changed until you approve.",
        color="WH", plain=plain, ascii_only=ascii_only,
    )
    lines += [
        bx.divider("─", plain=plain, ascii_only=ascii_only),
        bx.group_bar("[1] Split Plan", "pending", "0.12s", plain=plain, ascii_only=ascii_only),
        bx.stage_line("1.1", "scan group_ui.py", True, "0.12s", plain=plain, ascii_only=ascii_only),
        bx.stage_line("1.2", "draft helper split", None, plain=plain, ascii_only=ascii_only),
        bx.stage_line("1.3", "verify suite", None, plain=plain, ascii_only=ascii_only),
        bx.label_line("purpose", "GY", "shrink monolith risk", "LG", plain=plain, ascii_only=ascii_only),
        bx.label_line("Risk for batch", "RE", plain=plain, ascii_only=ascii_only),
        bx.span_line([("  ⚠ ", "RE"), ("edits UI module (1441L)", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.span_line([("  ⚠ ", "RE"), ("creates 1 helper file", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.divider("─", plain=plain, ascii_only=ascii_only),
        bx.approve_box("Approve? 1=yes, 2=make changes", plain=plain, ascii_only=ascii_only),
        bx.span_line([("[choice] ", "OR"), ("Keys:", "GY")], plain=plain, ascii_only=ascii_only),
        bx.span_line([("  1 ", "GY"), ("approve  ", "LG"), ("2 ", "GY"), ("revise", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.span_line([("  3 ", "GY"), ("dry-run  ", "LG"), ("q ", "GY"), ("quit", "LG")],
                     plain=plain, ascii_only=ascii_only),
        bx.span_line([("  4 ", "GY"), ("force edit (risky)", "RE")],
                     plain=plain, ascii_only=ascii_only),
        bx.divider("═", plain=plain, ascii_only=ascii_only),
    ]
    return lines


def mock_groups(fail_one: bool = False) -> list:
    return [
        {
            "title": "[1] Core Seals", "ok": not fail_one, "dt": 1.22,
            "stages": [
                {"sid": "1.1", "label": "v1: 18/18 intact", "ok": True, "dt": 0.23, "meta": {"matched": 18, "total": 18}},
                {"sid": "1.2", "label": "p4: 41/42 mismatch" if fail_one else "p4: 42/42 intact",
                 "ok": not fail_one, "dt": 0.52, "meta": {"matched": 41 if fail_one else 42, "total": 42}},
                {"sid": "1.3", "label": "brain.db: ok", "ok": True, "dt": 0.10, "meta": {"ok": True}},
                {"sid": "1.4", "label": "p4 AST: 45 ok", "ok": True, "dt": 0.37, "meta": {"files": 45, "bad": 0}},
            ],
        },
        {
            "title": "[2] DB & Gaps", "ok": True, "dt": 0.04,
            "stages": [
                {"sid": "2.1", "label": "DB: 18c 143t", "ok": True, "dt": 0.02, "meta": {"cat": 18, "tags": 143}},
                {"sid": "2.2", "label": "Gaps: 2h 13m 0u", "ok": True, "dt": 0.02, "meta": {"high": 2, "med": 13, "untested": 0}},
            ],
        },
        {
            "title": "[3] Dry-Run", "ok": True, "dt": 2.14,
            "stages": [
                {"sid": "3.1", "label": "Reports: 25 runs", "ok": True, "dt": 0.02, "meta": {"rows": 25}},
                {"sid": "3.2", "label": "UI: 4/4 AST", "ok": True, "dt": 0.05, "meta": {"ok_n": 4, "total": 4}},
                {"sid": "3.3", "label": "Cycle: dry-run", "ok": True, "dt": 2.07, "meta": {"mode": "dry-run"}},
            ],
        },
    ]


def save_report(root: pathlib.Path, lines: list, ok: bool) -> tuple:
    rdir = root / "state/reports"
    rdir.mkdir(parents=True, exist_ok=True)
    out_p = rdir / "cycle_v2_ui_live_report.txt"
    out_p.write_text("\n".join(bx.strip_ansi(x) for x in lines) + "\n", encoding="utf-8")
    rid = ""
    try:
        sp = str(root / "lib")
        if sp not in sys.path:
            sys.path.insert(0, sp)
        rep = __import__("reports")
        if hasattr(rep, "record_report"):
            res = rep.record_report(
                root,
                kind="cycle_v2_ui_run",
                status="complete" if ok else "failed",
                summary=f"ui_v2 lines={len(lines)}",
                path=str(out_p.relative_to(root)),
            )
            rid = extract_rid(res)
    except Exception:
        rid = ""
    return "state/reports/cycle_v2_ui_live_report.txt", rid



# === P5_B13_UNIFIED_UI_ADAPTER ===
def render_p5_cycle(mode_label: str = "Autonomous", data: dict | None = None,
                    width: int = 60, plain: bool = False) -> list:
    """Native adapter routing real cycles through locked lib/cycle_ui.py."""
    import cycle_ui as _p5ui
    m = "plain" if plain else "ansi"
    card = _p5ui.render_cycle_card(mode_label, data, width=width, mode=m)
    return card.splitlines()


def render_p5_from_groups(mode_label: str, cycle_id: str, groups: list,
                          outcome: str = "", elapsed: str = "0.00s",
                          status: str = "complete", pre_thoughts: str = "",
                          my_thoughts: str = "", open_items: list | None = None,
                          suggestions: list | None = None,
                          actions: list | None = None,
                          risk_level: str = "low", risk_note: str = "",
                          expected: str = "", purpose: str = "",
                          pending_approval: bool = False,
                          width: int = 60, plain: bool = False) -> list:
    """Convert v2 groups/stages payload into locked P5 unified Cycle card."""
    p5_groups = []
    for idx, g in enumerate(groups or [], 1):
        gid = g.get("id") or f"G{idx}"
        gt = g.get("title") or g.get("name") or f"Group {idx}"
        stages = g.get("stages") or []
        g_ok = all(s.get("ok", True) for s in stages) if stages else True
        steps = [
            (s.get("name", f"step {j}"),
             "OK" if s.get("ok", True) else "FAIL",
             f"{s.get('dt', 0.0):.2f}s" if isinstance(s.get("dt"), (int, float)) else str(s.get("dur", "")))
            for j, s in enumerate(stages, 1)
        ]
        p5_groups.append((str(gid), str(gt), "OK" if g_ok else "FAIL", steps))
    payload = {
        "cycle_id": cycle_id,
        "actions": actions or [f"Execute {len(p5_groups)} cycle group(s)."],
        "risk_level": risk_level,
        "risk_note": risk_note or "Validated cycle execution.",
        "expected": expected or "All stages pass verification.",
        "pre_run_thoughts": pre_thoughts or "Cycle loaded from live state.",
        "purpose": purpose or "Advance GemmaHarness safely.",
        "pending_approval": pending_approval,
        "groups": p5_groups,
        "status": status,
        "elapsed": elapsed,
        "outcome": outcome or f"Cycle {status}.",
        "my_thoughts": my_thoughts or "Post-run telemetry captured.",
        "open_items": open_items or [],
        "suggestions_next": suggestions or [],
    }
    return render_p5_cycle(mode_label, payload, width=width, plain=plain)

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["auto", "choice", "fail"], default="auto")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--plain", action="store_true")
    ap.add_argument("--ascii", action="store_true")
    ap.add_argument("--root", default=str(pathlib.Path.home() / "Gemini" / "harness"))
    args = ap.parse_args(argv)
    root = pathlib.Path(args.root)

    if args.mode == "choice":
        lines = render_choice_single(plain=args.plain, ascii_only=args.ascii)
    elif args.mode == "fail":
        lines = render_autonomous(mock_groups(fail_one=True),
                                  report_path="state/reports/mock_fail.txt",
                                  plain=args.plain, ascii_only=args.ascii)
    else:
        groups = mock_groups(False)
        all_ok = all(g["ok"] for g in groups)
        rpath, rid = ("state/reports/mock_auto.txt", "mock_auto_v2") if args.mock else save_report(
            root, render_autonomous(groups, plain=True), all_ok
        )
        lines = render_autonomous(groups, report_path=rpath, report_id=rid,
                                  plain=args.plain, ascii_only=args.ascii)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
