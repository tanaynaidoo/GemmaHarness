"""Phase 5 Cycle v2 unified CLI router (/cycle v2 ...).

Bridges the live /cycle command (bin/gharness.py) to the Phase 4/5 stack
(planner, reports, cycle_engine, brain.sqlite, cycle_state.sqlite)
and renders every screen through locked cycle_ui cards.
Strictly read-only unless explicitly invoked by future execution subcommands.
"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import cycle_ui as _p5ui


def _default_root() -> Path:
    env = os.environ.get("GHARNESS_HOME", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


def _ro_connect(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.exists():
        return None
    try:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except Exception:
        return None


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _to_cycle_groups(groups: list[Any] | None) -> list[tuple[str, str, str, list[tuple[str, str, str]]]]:
    out: list[tuple[str, str, str, list[tuple[str, str, str]]]] = []
    for idx, g in enumerate(groups or [], 1):
        if isinstance(g, (tuple, list)) and len(g) == 4:
            out.append((str(g[0]), str(g[1]), str(g[2]), list(g[3])))
            continue
        if isinstance(g, dict):
            title = str(g.get("title") or g.get("name") or f"Group {idx}")
            items = g.get("items") or g.get("stages") or []
            steps: list[tuple[str, str, str]] = []
            for j, it in enumerate(items, 1):
                if isinstance(it, (tuple, list)) and len(it) == 3:
                    steps.append((str(it[0]), str(it[1]), str(it[2])))
                elif isinstance(it, dict):
                    lbl = str(it.get("label") or it.get("name") or f"item {j}")
                    st = str(it.get("status") or "OK").upper()
                    dt = str(it.get("detail") or "")
                    steps.append((lbl, st, dt))
                else:
                    steps.append((str(it), "OK", ""))
            g_ok = all(s[1] in ("OK", "PASS", "DONE") for s in steps) if steps else True
            out.append((f"G{idx}", title, "OK" if g_ok else "WARN", steps))
    return out


def _to_cycle_groups(groups: list[Any] | None) -> list[tuple[str, str, str, list[tuple[str, str, str]]]]:
    out: list[tuple[str, str, str, list[tuple[str, str, str]]]] = []
    for idx, g in enumerate(groups or [], 1):
        if isinstance(g, (tuple, list)) and len(g) == 4:
            out.append((str(g[0]), str(g[1]), str(g[2]), list(g[3])))
            continue
        if isinstance(g, dict):
            title = str(g.get("title") or g.get("name") or f"Group {idx}")
            items = g.get("items") or g.get("stages") or []
            steps: list[tuple[str, str, str]] = []
            for j, it in enumerate(items, 1):
                if isinstance(it, (tuple, list)) and len(it) == 3:
                    steps.append((str(it[0]), str(it[1]), str(it[2])))
                elif isinstance(it, dict):
                    lbl = str(it.get("label") or it.get("name") or f"item {j}")
                    st = str(it.get("status") or "OK").upper()
                    dt = str(it.get("detail") or "")
                    steps.append((lbl, st, dt))
                else:
                    steps.append((str(it), "OK", ""))
            g_ok = all(s[1] in ("OK", "PASS", "DONE") for s in steps) if steps else True
            out.append((f"G{idx}", title, "OK" if g_ok else "WARN", steps))
    return out


def _render_card(
    mode_label: str,
    *,
    cycle_id: str,
    outcome: str,
    elapsed: str,
    status: str = "complete",
    thoughts: str = "",
    groups: list[dict[str, Any]] | None = None,
    suggestions: list[str] | None = None,
    actions: list[str] | None = None,
    risk_level: str = "low",
    expected: str = "",
    purpose: str = "",
    pending_approval: bool = False,
    width: int = 60,
    plain: bool = False,
) -> str:
    cycle_groups = _to_cycle_groups(groups)
    data: dict[str, Any] = {
        "cycle_id": cycle_id,
        "actions": actions or ["Read-only inspection"],
        "risk_level": risk_level,
        "risk_note": "Read-only Phase 5 Cycle v2 view",
        "expected": expected or outcome,
        "pre_run_thoughts": thoughts or outcome,
        "purpose": purpose or "Unified Cycle v2 interface",
        "pending_approval": pending_approval,
        "groups": cycle_groups,
        "suggestions": suggestions or [],
        "status": status,
        "outcome": outcome,
        "elapsed": elapsed,
        "goal": outcome,
    }
    mode = "plain" if plain else "ansi"
    return _p5ui.render_cycle_card(mode_label, data, width=width, mode=mode)

def _brain_stats(root: Path) -> dict[str, Any]:
    out: dict[str, Any] = {
        "brain_ok": False,
        "state_ok": False,
        "counts": {},
        "gap_status": {},
        "proposed_gaps": [],
        "brain_runs": [],
        "state_runs": [],
    }
    bcon = _ro_connect(root / "state" / "p4" / "brain.sqlite")
    if bcon is not None:
        try:
            out["brain_ok"] = True
            for tbl in ("cycle_runs", "cycle_steps", "capability_gaps",
                        "error_signatures", "repo_files", "repo_symbols",
                        "playbooks", "howtos"):
                if _table_exists(bcon, tbl):
                    out["counts"][tbl] = bcon.execute(
                        f'SELECT COUNT(*) FROM "{tbl}"'
                    ).fetchone()[0]
            if _table_exists(bcon, "capability_gaps"):
                for st, n in bcon.execute(
                    "SELECT status, COUNT(*) FROM capability_gaps GROUP BY status"
                ).fetchall():
                    out["gap_status"][str(st)] = int(n)
                cols = [r[1] for r in bcon.execute("PRAGMA table_info(capability_gaps)")]
                tcol = "title" if "title" in cols else ("gap_key" if "gap_key" in cols else cols[0])
                out["proposed_gaps"] = [
                    str(r[0]) for r in bcon.execute(
                        f'SELECT "{tcol}" FROM capability_gaps WHERE status="proposed" ORDER BY rowid'
                    ).fetchall()
                ]
            if _table_exists(bcon, "cycle_runs"):
                for r in bcon.execute(
                    "SELECT run_id, mode, status, substr(goal,1,32) "
                    "FROM cycle_runs ORDER BY rowid DESC LIMIT 6"
                ).fetchall():
                    out["brain_runs"].append({
                        "id": str(r[0]), "mode": str(r[1]),
                        "status": str(r[2]), "goal": str(r[3]),
                    })
        finally:
            bcon.close()

    scon = _ro_connect(root / "state" / "p4" / "cycle_state.sqlite")
    if scon is not None:
        try:
            out["state_ok"] = True
            if _table_exists(scon, "cycle_runs"):
                out["counts"]["state_runs"] = scon.execute(
                    "SELECT COUNT(*) FROM cycle_runs"
                ).fetchone()[0]
                for r in scon.execute(
                    "SELECT run_id, mode, status, substr(goal,1,32) "
                    "FROM cycle_runs ORDER BY rowid DESC LIMIT 6"
                ).fetchall():
                    out["state_runs"].append({
                        "id": str(r[0]), "mode": str(r[1]),
                        "status": str(r[2]), "goal": str(r[3]),
                    })
        finally:
            scon.close()
    return out


def _cmd_help(root: Path, width: int, plain: bool, elapsed: str) -> str:
    st = _brain_stats(root)
    gc = st["gap_status"]
    lines = [
        "/cycle v2 status          - live brain & state card",
        "/cycle v2 runs            - recent cycle_runs",
        "/cycle v2 gaps            - proposed capability gaps",
        "/cycle v2 plan <goal>     - plan via planner",
        "/cycle v2 reports [query] - browse reports (ro)",
        "/cycle v2 pending         - approval queue (ro)",
        "/cycle v2 diag            - live seals & UI probe",
        "/cycle v2 dryrun <goal>   - simulated auto cycle",
        "/cycle v2 probe <goal>    - sandbox engine run",
        "/cycle v2 selftest        - run core Cycle tests",
        "/cycle v2 run <g> [--auto --save] - live RO run",
        "/cycle v2 approve|deny <id> [n] - gate decision",
        "/cycle v2 resume <run_id> - run approved cycle",
        "/cycle v2 guide           - quick command guide",
        "/cycle v2 preview [m|a]   - render P5 sample card",
    ]
    return _render_card(
        "Manual",
        cycle_id="v2-help",
        outcome="Cycle v2 router ready (read-only)",
        elapsed=elapsed,
        thoughts=(
            f"brain={'ok' if st['brain_ok'] else 'missing'}, "
            f"state={'ok' if st['state_ok'] else 'missing'}, "
            f"gaps={gc.get('proposed', 0)} open / {gc.get('resolved', 0)} resolved."
        ),
        groups=[{"title": "Subcommands", "items": [{"label": x, "status": "ok"} for x in lines]}],
        suggestions=["Run /cycle v2 status for live DB counts."],
        actions=["Read-only inspection only; no files modified."],
        expected="Unified P5 Cycle v2 card output",
        purpose="Entrypoint bridging /cycle to Phase 4/5 modules",
        width=width,
        plain=plain,
    )


def _cmd_status(root: Path, width: int, plain: bool, elapsed: str) -> str:
    st = _brain_stats(root)
    c = st["counts"]
    gc = st["gap_status"]
    items = [
        {"label": f"brain_runs={c.get('cycle_runs', 0)} steps={c.get('cycle_steps', 0)}", "status": "ok"},
        {"label": f"state_runs={c.get('state_runs', 0)} err_sigs={c.get('error_signatures', 0)}", "status": "ok"},
        {"label": f"repo_files={c.get('repo_files', 0)} symbols={c.get('repo_symbols', 0)}", "status": "ok"},
        {"label": f"playbooks={c.get('playbooks', 0)} howtos={c.get('howtos', 0)}", "status": "ok"},
        {"label": f"gaps proposed={gc.get('proposed', 0)} resolved={gc.get('resolved', 0)}", "status": "ok"},
    ]
    return _render_card(
        "Manual",
        cycle_id="v2-status",
        outcome="Phase 4/5 live Cycle status",
        elapsed=elapsed,
        thoughts="Read-only snapshot from state/p4/brain.sqlite and cycle_state.sqlite.",
        groups=[{"title": "Telemetry", "items": items}],
        suggestions=["/cycle v2 gaps to review open backlog."],
        actions=["No writes performed (mode=ro)."],
        expected="Accurate live DB counts",
        purpose="Unified Cycle v2 health view",
        width=width,
        plain=plain,
    )


def _cmd_runs(root: Path, width: int, plain: bool, elapsed: str) -> str:
    st = _brain_stats(root)
    groups = []
    if st["brain_runs"]:
        groups.append({
            "title": f"brain.sqlite ({len(st['brain_runs'])})",
            "items": [
                {"label": f"{r['id'][:10]} [{r['status']}] {r['goal']}", "status": "ok"}
                for r in st["brain_runs"]
            ],
        })
    if st["state_runs"]:
        groups.append({
            "title": f"cycle_state.sqlite ({len(st['state_runs'])})",
            "items": [
                {"label": f"{r['id'][:10]} [{r['status']}] {r['goal']}", "status": "ok"}
                for r in st["state_runs"]
            ],
        })
    if not groups:
        groups.append({"title": "Runs", "items": [{"label": "No recorded runs yet", "status": "ok"}]})
    return _render_card(
        "Manual",
        cycle_id="v2-runs",
        outcome=f"Recent Cycle runs ({len(st['brain_runs']) + len(st['state_runs'])})",
        elapsed=elapsed,
        thoughts="Combined read-only view across brain.sqlite and cycle_state.sqlite.",
        groups=groups,
        suggestions=["Use /cycle v2 plan <goal> to draft a next cycle."],
        actions=["Read-only query complete."],
        expected="Chronological run history",
        purpose="Inspect prior Phase 4/5 cycles",
        width=width,
        plain=plain,
    )


def _cmd_gaps(root: Path, width: int, plain: bool, elapsed: str) -> str:
    st = _brain_stats(root)
    pg = st["proposed_gaps"]
    items = [{"label": f"{i}. {g}", "status": "ok"} for i, g in enumerate(pg[:15], 1)]
    if not items:
        items = [{"label": "No proposed capability gaps", "status": "ok"}]
    return _render_card(
        "Manual",
        cycle_id="v2-gaps",
        outcome=f"Open capability gaps: {len(pg)}",
        elapsed=elapsed,
        thoughts="Showing proposed backlog items from brain.sqlite (read-only).",
        groups=[{"title": "Proposed Gaps", "items": items}],
        suggestions=["Wire/refactor orphaned modules or split large files."],
        actions=["Read-only query complete."],
        expected="Full proposed gap backlog",
        purpose="Guide next Cycle engineering batches",
        width=width,
        plain=plain,
    )


def _cmd_plan(goal: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    goal = goal.strip()
    if not goal:
        return _render_card(
            "Manual",
            cycle_id="v2-plan",
            outcome="Missing goal text",
            elapsed=elapsed,
            status="warn",
            thoughts="Usage: /cycle v2 plan <goal description>",
            groups=[],
            suggestions=["Example: /cycle v2 plan wire reports into cli"],
            width=width,
            plain=plain,
        )
    try:
        import planner
        try:
            plan = planner.plan_goal(goal, root=root)
        except TypeError:
            plan = planner.plan_goal(goal)
    except Exception as exc:
        return _render_card(
            "Manual",
            cycle_id="v2-plan",
            outcome=f"Planner error: {exc}",
            elapsed=elapsed,
            status="error",
            thoughts="planner.plan_goal raised an exception.",
            groups=[],
            width=width,
            plain=plain,
        )
    items: list[dict[str, Any]] = []
    if isinstance(plan, dict):
        for k in ("summary", "goal", "strategy", "risk", "confidence"):
            if k in plan and plan[k] not in (None, "", []):
                items.append({"label": f"{k}: {plan[k]}", "status": "ok"})
        steps = plan.get("steps") or plan.get("tasks") or plan.get("actions") or []
        for idx, s in enumerate(steps[:8], 1):
            label = s.get("title") or s.get("goal") or s.get("label") or str(s) if isinstance(s, dict) else str(s)
            items.append({"label": f"{idx}. {label}", "status": "ok"})
        tfiles = plan.get("target_files") or plan.get("files") or []
        if tfiles:
            items.append({"label": "files: " + ", ".join(str(x) for x in tfiles[:5]), "status": "ok"})
    elif isinstance(plan, list):
        items = [{"label": f"{i}. {x}", "status": "ok"} for i, x in enumerate(plan[:10], 1)]
    else:
        items = [{"label": str(plan)[:120], "status": "ok"}]
    if not items:
        items = [{"label": "Plan returned empty payload", "status": "ok"}]
    return _render_card(
        "Manual",
        cycle_id="v2-plan",
        outcome=f"Plan drafted for: {goal[:34]}",
        elapsed=elapsed,
        thoughts="Drafted via lib/planner.py (read-only; nothing executed).",
        groups=[{"title": "planner Output", "items": items}],
        suggestions=["Review steps before executing any write cycle."],
        actions=["No files modified."],
        expected="Structured Cycle plan",
        purpose="Integrate planner into live /cycle CLI",
        width=width,
        plain=plain,
    )


def _cmd_reports(query: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    try:
        import reports
        rpath = Path(reports.reports_db_path(root=root))
        if not rpath.exists():
            return _render_card(
                "Manual",
                cycle_id="v2-reports",
                outcome="No reports DB yet (read-only)",
                elapsed=elapsed,
                thoughts=f"Checked {rpath.name}; skipped creation in read-only mode.",
                groups=[{"title": "Reports", "items": [{"label": "No persisted reports yet", "status": "ok"}]}],
                suggestions=["Run a report-producing cycle to populate reports.sqlite."],
                actions=["No DB created."],
                expected="Safe read-only reports lookup",
                purpose="Integrate reports into live /cycle CLI",
                width=width,
                plain=plain,
            )
        rows = (
            reports.search_reports(query.strip(), limit=8, root=root)
            if query.strip()
            else reports.list_reports(limit=8, root=root)
        )
    except Exception as exc:
        return _render_card(
            "Manual",
            cycle_id="v2-reports",
            outcome=f"Reports error: {exc}",
            elapsed=elapsed,
            status="error",
            thoughts="reports lookup failed.",
            groups=[],
            width=width,
            plain=plain,
        )
    items = [
        {"label": f"[{r.get('kind', '?')}] {str(r.get('title', ''))[:36]}", "status": "ok"}
        for r in (rows or [])[:8]
    ]
    if not items:
        items = [{"label": "No matching reports", "status": "ok"}]
    return _render_card(
        "Manual",
        cycle_id="v2-reports",
        outcome=f"Reports found: {len(rows or [])}",
        elapsed=elapsed,
        thoughts=f"Query='{query.strip()}' via lib/reports.py (read-only).",
        groups=[{"title": "reports", "items": items}],
        actions=["Read-only query complete."],
        expected="Persisted Cycle reports list",
        purpose="Integrate reports into live /cycle CLI",
        width=width,
        plain=plain,
    )


def _cmd_preview(arg: str, width: int, plain: bool) -> str:
    mode = "plain" if plain else "ansi"
    if arg.strip().lower().startswith("a"):
        return _p5ui.render_autonomous_screen(_p5ui.sample_autonomous_data(), width=width, mode=mode)
    return _p5ui.render_manual_screen(_p5ui.sample_manual_data(), width=width, mode=mode)



# P5_B26_EXTENDED_CMDS
def _cmd_pending(root: Path, width: int, plain: bool, elapsed: str) -> str:
    items: list[dict[str, Any]] = []
    # Read-only check across state/p4/*.sqlite for approval_queue table
    for dbn in ("approvals.sqlite", "cycle_state.sqlite", "brain.sqlite"):
        con = _ro_connect(root / "state" / "p4" / dbn)
        if con is None:
            continue
        try:
            for tbl in ("approval_queue", "approvals"):
                if _table_exists(con, tbl):
                    cols = [r[1] for r in con.execute(f"PRAGMA table_info({tbl})")]
                    sc = "status" if "status" in cols else cols[0]
                    ac = "action" if "action" in cols else cols[0]
                    ic = "approval_id" if "approval_id" in cols else cols[0]
                    rows = con.execute(
                        f'SELECT "{ic}","{sc}","{ac}" FROM "{tbl}" ORDER BY rowid DESC LIMIT 8'
                    ).fetchall()
                    for rid, st, act in rows:
                        items.append({"label": f"{str(rid)[:10]} [{st}] {str(act)[:24]}", "status": "OK"})
        finally:
            con.close()
    if not items:
        items = [{"label": "No pending approval items", "status": "OK"}]
    return _render_card(
        "Manual",
        cycle_id="v2-pending",
        outcome=f"Approval queue items: {len(items) if items[0]['label'] != 'No pending approval items' else 0}",
        elapsed=elapsed,
        thoughts="Read-only scan of approval tables in state/p4/.",
        groups=[{"title": "Approvals", "items": items}],
        suggestions=["Use /cycle v2 status for overall DB state."],
        actions=["No approvals mutated (mode=ro)."],
        expected="Live approval queue visibility",
        purpose="Expose approval_queue in /cycle v2 UI",
        width=width,
        plain=plain,
    )


def _cmd_diag(root: Path, width: int, plain: bool, elapsed: str) -> str:
    import hashlib as _hl, json as _js
    checks: list[dict[str, Any]] = []
    # 1. Manifests
    for mf in ("core_manifest.json", "phase3_manifest.json", "engine_manifest.json"):
        if mf.startswith("phase3_manif") and (root / "config" / "engine_manifest.json").exists(): continue
        mp = root / "config" / mf
        if not mp.exists():
            checks.append({"label": f"{mf[:16]} missing", "status": "WARN"})
            continue
        try:
            d = _js.loads(mp.read_text(encoding="utf-8"))
            files = d.get("files", {})
            ok = 0
            for rel, exp in files.items():
                fp = root / rel
                eh = exp.get("sha256", "") if isinstance(exp, dict) else str(exp)
                if fp.exists():
                    ah = _hl.sha256(fp.read_bytes()).hexdigest()
                    if eh and (ah.startswith(eh) or eh.startswith(ah[:12])):
                        ok += 1
            st = "OK" if ok == len(files) else "WARN"
            checks.append({"label": f"{mf[:14]} {ok}/{len(files)}", "status": st})
        except Exception as e:
            checks.append({"label": f"{mf[:14]} err:{str(e)[:12]}", "status": "FAIL"})
    # 2. DB health (ro)
    bs = _brain_stats(root)
    checks.append({"label": f"brain.sqlite {'ok' if bs['brain_ok'] else 'miss'}", "status": "OK" if bs["brain_ok"] else "WARN"})
    checks.append({"label": f"cycle_state  {'ok' if bs['state_ok'] else 'miss'}", "status": "OK" if bs["state_ok"] else "WARN"})
    # 3. P5 UI self-check on both modes
    for lbl, fn in (("ui_manual", lambda: _p5ui.render_manual_screen(_p5ui.sample_manual_data(), width=width)),
                    ("ui_auto", lambda: _p5ui.render_autonomous_screen(_p5ui.sample_autonomous_data(), width=width))):
        try:
            ok = bool(_p5ui.self_check(fn(), width).get("ok"))
            checks.append({"label": f"{lbl} {'PASS' if ok else 'FAIL'}", "status": "OK" if ok else "FAIL"})
        except Exception:
            checks.append({"label": f"{lbl} ERR", "status": "FAIL"})
    # 4. Module imports
    for mn in ("planner", "reports", "feedback_loop", "cycle_engine"):
        try:
            __import__(mn)
            checks.append({"label": f"imp {mn[3:]} ok", "status": "OK"})
        except Exception:
            checks.append({"label": f"imp {mn[3:]} FAIL", "status": "FAIL"})
    n_ok = sum(1 for c in checks if c["status"] == "OK")
    return _render_card(
        "Manual",
        cycle_id="v2-diag",
        outcome=f"Cycle diagnostics: {n_ok}/{len(checks)} OK",
        elapsed=elapsed,
        thoughts="Live read-only audit: seals, SQLite, P5 UI geometry, imports.",
        groups=[{"title": "Diagnostics", "items": checks}],
        suggestions=["Run /cycle v2 dryrun <goal> to probe Autonomous card."],
        actions=["Read-only diagnostic; nothing modified."],
        expected="Zero FAIL checks across Cycle v2",
        purpose="In-UI health probe for Cycle system",
        width=width,
        plain=plain,
    )


def _cmd_dryrun(goal: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    goal = goal.strip() or "audit cycle v2 pipeline"
    steps: list[tuple[str, str, str]] = [
        ("1.1 load brain.sqlite (ro)", "OK", "0.01s"),
        ("1.2 plan via planner", "OK", "0.02s"),
    ]
    tfiles: list[str] = []
    try:
        import planner
        try:
            plan = planner.plan_goal(goal, root=root)
        except TypeError:
            plan = planner.plan_goal(goal)
        if isinstance(plan, dict):
            tfiles = [str(x) for x in (plan.get("target_files") or plan.get("files") or [])[:4]]
            for i, s in enumerate((plan.get("steps") or plan.get("tasks") or [])[:3], 3):
                lbl = s.get("title") or str(s) if isinstance(s, dict) else str(s)
                steps.append((f"1.{i} [sim] {lbl[:26]}", "OK", "0.00s"))
    except Exception as exc:
        steps.append((f"1.2 planner err: {str(exc)[:22]}", "WARN", "0.00s"))
    steps.append(("1.x approval gate (dryrun)", "OK", "skip"))
    return _render_card(
        "Autonomous",
        cycle_id="v2-dryrun",
        outcome=f"Dry-run simulated: {goal[:30]}",
        elapsed=elapsed,
        thoughts="Simulated Autonomous Cycle v2 execution; zero writes performed.",
        groups=[("G1", "Dry-Run Pipeline", "OK", steps)],
        suggestions=["Target files: " + (", ".join(tfiles) if tfiles else "none resolved")],
        actions=["Simulation only — repo files and SQLite untouched."],
        risk_level="low",
        expected="Verified Autonomous P5 card layout",
        purpose="Probe Cycle v2 execution flow safely inside UI",
        pending_approval=True,
        width=width,
        plain=plain,
    )



# P5_B28_PROBE_SELFTEST
def _cmd_probe(goal: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    import tempfile as _tf
    goal = goal.strip() or "cycle v2 sandbox probe"
    steps: list[tuple[str, str, str]] = []
    status = "complete"
    risk = "low"
    outcome = f"Sandbox probe ok: {goal[:28]}"
    try:
        import cycle_engine as _eng
        with _tf.TemporaryDirectory() as td:
            res = _eng.run_cycle(
                goal=goal,
                steps=[{"name": "inspect", "kind": "noop"}, {"name": "verify", "kind": "noop"}],
                executor=lambda s, *a, **kw: (True, "sandbox_ok", {"step": str(s)}),  # P5_B34_EXEC_TUPLE
                max_retries=1,
                approval_granted=False,
                mode="manual",
                root=Path(td),
            )
            if isinstance(res, dict):
                st = str(res.get("status") or res.get("outcome") or "ok")
                steps.append(("1.1 engine.run_cycle", "OK", st[:14]))
                rid = str(res.get("run_id") or "")
                if rid:
                    steps.append(("1.2 run_id recorded", "OK", rid[:12]))
                c_list = _eng.list_cycles(limit=5, root=Path(td))
                steps.append(("1.3 list_cycles(ro)", "OK", f"n={len(c_list or [])}"))
            else:
                steps.append(("1.1 engine.run_cycle", "OK", str(type(res).__name__)))
    except TypeError:
        try:
            import cycle_engine as _eng
            with _tf.TemporaryDirectory() as td:
                res = _eng.run_cycle(goal=goal, root=Path(td))
                steps.append(("1.1 engine(fallback)", "OK", str(res)[:12]))
        except Exception as exc2:
            status = "warn"
            risk = "medium"
            outcome = f"Probe fallback err: {str(exc2)[:26]}"
            steps.append(("1.1 engine.run_cycle", "FAIL", str(exc2)[:14]))
    except Exception as exc:
        status = "warn"
        risk = "medium"
        outcome = f"Probe error: {str(exc)[:30]}"
        steps.append(("1.1 engine.run_cycle", "FAIL", str(exc)[:14]))
    steps.append(("1.x sandbox cleanup", "OK", "isolated"))
    return _render_card(
        "Autonomous",
        cycle_id="v2-probe",
        outcome=outcome,
        elapsed=elapsed,
        status=status,
        thoughts="Real cycle_engine run inside TemporaryDirectory; live repo untouched.",
        groups=[("G1", "Sandboxed Engine Probe", "OK" if status == "complete" else "WARN", steps)],
        suggestions=["Run /cycle v2 selftest to verify live test suite."],
        actions=["Temp sandbox removed; live DBs/files untouched."],
        risk_level=risk,
        expected="Engine executes cleanly in isolation",
        purpose="Exercise real cycle_engine from /cycle v2 UI",
        width=width,
        plain=plain,
    )


def _cmd_selftest(root: Path, width: int, plain: bool, elapsed: str) -> str:
    import subprocess as _sp, sys as _sy
    checks: list[tuple[str, str, str]] = []
    if os.environ.get("GHARNESS_IN_SELFTEST") == "1":
        checks.append(("1.1 recursion guard", "OK", "skipped"))
    else:
        env = dict(os.environ, GHARNESS_IN_SELFTEST="1", GHARNESS_HOME=str(root),
                   PYTHONPATH=str(root / "lib") + os.pathsep + str(root))
        for i, (lbl, rel) in enumerate(
            (("test_cycle_router", "tests/test_cycle_router.py"),
             ("test_foundation", "tests/test_foundation.py")), 1
        ):
            fp = root / rel
            if not fp.exists():
                checks.append((f"1.{i} {lbl}", "WARN", "missing"))
                continue
            try:
                r = _sp.run([_sy.executable, str(fp)], stdin=_sp.DEVNULL,
                            capture_output=True, text=True, timeout=6, env=env, cwd=str(root))
                checks.append((f"1.{i} {lbl}", "OK" if r.returncode == 0 else "FAIL", f"rc={r.returncode}"))
            except _sp.TimeoutExpired:
                checks.append((f"1.{i} {lbl}", "FAIL", "timeout"))
    n_ok = sum(1 for c in checks if c[1] == "OK")
    return _render_card(
        "Manual",
        cycle_id="v2-selftest",
        outcome=f"In-UI selftest: {n_ok}/{len(checks)} PASS",
        elapsed=elapsed,
        status="complete" if n_ok == len(checks) else "warn",
        thoughts="Executed core Cycle unit tests from inside live /cycle v2 UI.",
        groups=[("G1", "Live Test Runner", "OK" if n_ok == len(checks) else "WARN", checks)],
        suggestions=["Run /cycle v2 diag for manifest & DB seals."],
        actions=["Subprocess tests isolated with stdin=DEVNULL."],
        expected="All core Cycle tests return rc=0",
        purpose="In-UI regression gate for Cycle v2",
        width=width,
        plain=plain,
    )



# P5_B32_FULL_OPS
def _cmd_run(args_raw: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    toks = args_raw.split()
    auto = "--auto" in toks
    save_rep = "--save" in toks
    goal = " ".join(t for t in toks if t not in ("--auto", "--save")).strip() or "cycle v2 check"
    mode = "autonomous" if auto else "manual"
    steps: list[tuple[str, str, str]] = []
    status = "complete"
    risk = "low" if not auto else "medium"
    outcome = f"{mode.title()} run: {goal[:28]}"
    rid = ""
    try:
        import cycle_engine as _eng
        def _ro_exec(step, *a, **kw):
            import ast as _ast, hashlib as _hl, json as _js
            nm = str((step or {}).get("name", "step") if isinstance(step, dict) else step)
            if "seal" in nm:
                mp = root / "config" / "engine_manifest.json"
                if not mp.exists():
                    return False, "engine_manifest.json missing", {"ok_files": 0, "total": 0}
                files = _js.loads(mp.read_text(encoding="utf-8")).get("files", {})
                bad = 0
                for rel, exp in files.items():
                    fp = root / rel
                    if not fp.exists():
                        bad += 1
                        continue
                    eh = exp.get("sha256", "") if isinstance(exp, dict) else str(exp)
                    ah = _hl.sha256(fp.read_bytes()).hexdigest()
                    if not eh or not (ah.startswith(eh) or eh.startswith(ah[:12])):
                        bad += 1
                ok_n = len(files) - bad
                return (bad == 0), f"seal {ok_n}/{len(files)}", {"ok_files": ok_n, "bad": bad}
            if "syntax" in nm:
                pyf = sorted((root / "lib").glob("cycle_*.py")) if (root / "lib").exists() else []
                for pf in pyf:
                    _ast.parse(pf.read_text(encoding="utf-8"))
                return True, f"ast ok ({len(pyf)} files)", {"files": len(pyf)}
            nl = len(list((root / "lib").glob("*.py"))) if (root / "lib").exists() else 0
            nt = len(list((root / "tests").glob("*.py"))) if (root / "tests").exists() else 0
            return True, f"lib={nl} tests={nt}", {"lib": nl, "tests": nt}
        res = _eng.run_cycle(
            goal=goal,
            steps=[
                {"seq": 1, "name": "inspect_scope", "kind": "readonly", "writes_code": False, "depends_on": []},
                {"seq": 2, "name": "verify_seal", "kind": "readonly", "writes_code": False, "depends_on": [1]},
                {"seq": 3, "name": "check_syntax", "kind": "readonly", "writes_code": False, "depends_on": [2]},
            ],
            executor=_ro_exec,
            max_retries=1,
            approval_granted=auto,
            mode=mode,
            root=root,
        )
        st = str(res.get("status") or "unknown") if isinstance(res, dict) else str(res)
        rid = str(res.get("run_id") or "") if isinstance(res, dict) else ""
        conf = res.get("confidence", "") if isinstance(res, dict) else ""
        ok_st = st.upper() in ("PASS", "PASSED", "COMPLETE", "COMPLETED", "OK", "DONE")
        steps.append(("1.1 engine.run_cycle", "OK" if ok_st else "WARN", st[:14]))
        if rid:
            steps.append(("1.2 run_id", "OK", rid[:14]))
        if conf != "":
            steps.append(("1.3 confidence", "OK", str(conf)[:10]))
        if not ok_st:
            status = "warn"
        outcome = f"{st}: {goal[:32]}"
        if save_rep:
            try:
                import reports as _rp
                rep = _rp.record_report(
                    kind="cycle_run",
                    title=f"Cycle {mode}: {goal[:36]}",
                    summary=f"run_id={rid} status={st} conf={conf}",
                    scope="cycle",
                    root=root,
                )
                r_id = str(rep.get("report_id") or rep) if isinstance(rep, dict) else str(rep)
                steps.append(("1.4 report saved", "OK", r_id[:12]))
            except Exception as rexc:
                steps.append(("1.4 report saved", "WARN", str(rexc)[:12]))
    except Exception as exc:
        status = "warn"
        outcome = f"Run error: {str(exc)[:32]}"
        steps.append(("1.1 engine.run_cycle", "FAIL", str(exc)[:14]))
    sugs = ["Run /cycle v2 runs to inspect history."]
    if not save_rep:
        sugs.append("Add --save to persist report to reports.sqlite.")
    return _render_card(
        "Autonomous" if auto else "Manual",
        cycle_id=rid or "v2-run",
        outcome=outcome,
        elapsed=elapsed,
        status=status,
        thoughts=f"Read-only DAG cycle executed via cycle_engine ({mode}).",
        groups=[("G1", "Cycle Execution", "OK" if status == "complete" else "WARN", steps)],
        suggestions=sugs,
        actions=["No source files modified (read-only default steps)."],
        risk_level=risk,
        expected="DAG executes cleanly and logs run_id",
        purpose="Real Cycle v2 execution via /cycle v2 UI",
        width=width,
        plain=plain,
    )


def _cmd_decide(args_raw: str, verb: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    parts = args_raw.split(None, 1)
    aid = parts[0] if parts else ""
    note = parts[1] if len(parts) > 1 else f"via /cycle v2 {verb}"
    if not aid:
        return _render_card(
            "Manual", cycle_id=f"v2-{verb}",
            outcome=f"Usage: /cycle v2 {verb} <approval_id> [note]",
            elapsed=elapsed, status="warn",
            thoughts="Approval ID required to record a decision.",
            groups=[("G1", "Approval Gate", "WARN", [("1.1 check id", "WARN", "missing")])],
            suggestions=["Run /cycle v2 pending to list open IDs."],
            actions=[], expected="Valid approval_id supplied",
            purpose="Human-in-the-loop approval control", width=width, plain=plain,
        )
    new_status = "approved" if verb == "approve" else "denied"
    steps: list[tuple[str, str, str]] = []
    status = "complete"
    outcome = f"{new_status.title()} {aid[:16]}"
    try:
        import approval_queue as _aq
        res = _aq.decide(aid, new_status, note=note, root=root)
        ok = bool(res.get("ok", True)) if isinstance(res, dict) else bool(res)
        steps.append(("1.1 aq.decide", "OK" if ok else "WARN", new_status))
        if not ok:
            status = "warn"
            outcome = str(res.get("error", "decide failed"))[:36]
    except Exception as exc:
        status = "warn"
        outcome = f"Decide err: {str(exc)[:30]}"
        steps.append(("1.1 aq.decide", "FAIL", str(exc)[:14]))
    sugs = (["Run /cycle v2 resume <run_id> if execution queued."]
            if verb == "approve" else ["Run /cycle v2 pending to review remaining items."])
    return _render_card(
        "Manual", cycle_id=aid[:16], outcome=outcome, elapsed=elapsed, status=status,
        thoughts=f"Recorded explicit human decision ({new_status}).",
        groups=[("G1", "Approval Gate", "OK" if status == "complete" else "WARN", steps)],
        suggestions=sugs, actions=[f"approval_id={aid} -> {new_status}"],
        expected="Decision persisted in approval queue",
        purpose="Explicit approval/denial for gated Cycle actions",
        width=width, plain=plain,
    )


def _cmd_resume(args_raw: str, root: Path, width: int, plain: bool, elapsed: str) -> str:
    rid = args_raw.strip().split()[0] if args_raw.strip() else ""
    if not rid:
        return _render_card(
            "Manual", cycle_id="v2-resume",
            outcome="Usage: /cycle v2 resume <run_id>",
            elapsed=elapsed, status="warn",
            thoughts="Provide a run_id from /cycle v2 runs.",
            groups=[("G1", "Resume Run", "WARN", [("1.1 check run_id", "WARN", "missing")])],
            suggestions=["Run /cycle v2 runs to view run IDs."],
            actions=[], expected="Valid run_id supplied",
            purpose="Resume an approved Cycle v2 run", width=width, plain=plain,
        )
    steps: list[tuple[str, str, str]] = []
    status = "complete"
    outcome = f"Resumed {rid[:16]}"
    try:
        import cycle_engine as _eng
        res = _eng.execute_approved_run(rid, root=root)
        st = str(res.get("status") or res.get("error") or "done") if isinstance(res, dict) else str(res)
        ok = bool(res.get("ok", True)) if isinstance(res, dict) else True
        steps.append(("1.1 execute_approved", "OK" if ok else "WARN", st[:14]))
        if not ok:
            status = "warn"
        outcome = f"Resume {rid[:12]}: {st[:22]}"
    except Exception as exc:
        status = "warn"
        outcome = f"Resume err: {str(exc)[:30]}"
        steps.append(("1.1 execute_approved", "FAIL", str(exc)[:14]))
    return _render_card(
        "Autonomous", cycle_id=rid[:16], outcome=outcome, elapsed=elapsed, status=status,
        thoughts="Invoked cycle_engine.execute_approved_run on run_id.",
        groups=[("G1", "Resume Run", "OK" if status == "complete" else "WARN", steps)],
        suggestions=["Run /cycle v2 runs to inspect updated status."],
        actions=[f"Attempted resume of {rid}"],
        risk_level="medium", expected="Approved run finishes cleanly",
        purpose="Execute previously approved Cycle v2 run",
        width=width, plain=plain,
    )


def _cmd_guide(root: Path, width: int, plain: bool, elapsed: str) -> str:
    steps = [
        ("1.1 Inspect", "OK", "status/runs/gaps/diag"),
        ("1.2 Execute", "OK", "run <g> [--auto] [--save]"),
        ("1.3 Sandbox", "OK", "probe <g> | selftest"),
        ("1.4 Gate", "OK", "pending/approve/deny/resume"),
        ("1.5 $$ Batch", "OK", "$create $run $edit $check"),
        ("1.6 Docs", "OK", "docs/CYCLE_MANUAL.md"),
    ]
    return _render_card(
        "Manual", cycle_id="v2-guide",
        outcome="Cycle v2 & $$ Batch quick reference",
        elapsed=elapsed, status="complete",
        thoughts="Use /cycle v2 for DAG cycles; use $$ for scripted batch ops.",
        groups=[("G1", "Quick Reference", "OK", steps)],
        suggestions=[
            "Read docs/CYCLE_MANUAL.md and docs/BATCH_MANUAL.md.",
            "Try: /cycle v2 run audit --save or /cycle v2 selftest.",
        ],
        actions=["Read-only help card; no state modified."],
        expected="Clear commands for Cycle & Batch workflows",
        purpose="Built-in operator guide for GemmaHarness",
        width=width, plain=plain,
    )


def handle_v2_command(
    raw: str,
    *,
    width: int = 60,
    root: str | Path | None = None,
    plain: bool = False,
) -> tuple[str, int]:
    """Handle `/cycle v2 ...` and return `(rendered_card, exit_code)`."""
    t0 = time.monotonic()
    rpath = Path(root) if root is not None else _default_root()
    w = max(44, min(int(width or 60), 78))
    parts = raw.strip().split(None, 3)
    # parts: ["/cycle", "v2", <sub?>, <rest?>]
    sub = parts[2].lower() if len(parts) >= 3 else "help"
    rest = parts[3] if len(parts) >= 4 else ""
    elapsed = f"{time.monotonic() - t0:.2f}s"

    if sub in ("help", "?"):
        out = _cmd_help(rpath, w, plain, elapsed)
    elif sub == "status":
        out = _cmd_status(rpath, w, plain, elapsed)
    elif sub == "runs":
        out = _cmd_runs(rpath, w, plain, elapsed)
    elif sub == "gaps":
        out = _cmd_gaps(rpath, w, plain, elapsed)
    elif sub == "plan":
        out = _cmd_plan(rest, rpath, w, plain, elapsed)
    elif sub == "reports":
        out = _cmd_reports(rest, rpath, w, plain, elapsed)
    elif sub == "pending":
        out = _cmd_pending(rpath, w, plain, elapsed)
    elif sub == "diag":
        out = _cmd_diag(rpath, w, plain, elapsed)
    elif sub == "dryrun":
        out = _cmd_dryrun(rest, rpath, w, plain, elapsed)
    elif sub == "probe":
        out = _cmd_probe(rest, rpath, w, plain, elapsed)
    elif sub == "selftest":
        out = _cmd_selftest(rpath, w, plain, elapsed)
    elif sub == "run":
        out = _cmd_run(rest, rpath, w, plain, elapsed)
    elif sub in ("approve", "deny"):
        out = _cmd_decide(rest, sub, rpath, w, plain, elapsed)
    elif sub == "resume":
        out = _cmd_resume(rest, rpath, w, plain, elapsed)
    elif sub in ("guide", "docs", "howto"):
        out = _cmd_guide(rpath, w, plain, elapsed)
    elif sub == "preview":
        out = _cmd_preview(rest, w, plain)
    else:
        out = _cmd_help(rpath, w, plain, elapsed)
    return out, 0
