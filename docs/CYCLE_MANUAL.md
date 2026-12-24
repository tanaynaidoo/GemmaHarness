# GemmaHarness Cycle v2 Manual

Cycle v2 is an offline, SQLite-backed DAG task runner with integrity preflight
checks, explicit human approval gates, structured error diagnosis, persistent
reports, and locked 60-column terminal UI cards.

**License:** GNU GPLv3 (`GPL-3.0-or-later`)

## 1. Architecture

| Module | Role |
| --- | --- |
| `lib/cycle_engine.py` | DAG state-machine runner (`run_cycle`, `execute_approved_run`, `list_cycles`) |
| `lib/cycle_exec.py` | Cycle planner & `dry_run_preflight` (`config/core_manifest.json`) |
| `lib/dag.py` | Step normalization, topological ordering, cycle detection, resume |
| `lib/error_diagnoser.py` | Error classification and impasse logging via `feedback_loop` |
| `lib/feedback_loop.py` | Impasse recurrence tracking and `capability_gaps` escalation |
| `lib/approval_queue.py` | Explicit human approval queue (`enqueue`, `list_pending`, `decide`, `is_approved`) |
| `lib/reports.py` | Persistent run reports (`state/p4/reports.sqlite`) |
| `lib/cycle_router.py` | Opt-in `/cycle v2` command router (18 commands) |
| `lib/cycle_ui.py` | Locked 60-column Manual / Autonomous card renderer + `self_check` |

## 2. Quick Start

```text
/cycle v2 guide
/cycle v2 status
/cycle v2 diag
/cycle v2 selftest
/cycle v2 run audit --auto --save
```

## 3. Command Reference

### Inspection
- `/cycle v2 help` — Command list.
- `/cycle v2 guide` (`docs`, `howto`) — Operator card for Cycle v2 & `$$` Batch.
- `/cycle v2 status` — Cycle v2, DB, and manifest summary.
- `/cycle v2 runs` — Recent cycle runs.
- `/cycle v2 gaps` — Open capability gaps.
- `/cycle v2 reports` — Saved reports.
- `/cycle v2 plan <goal>` — Generates a plan via `planner.plan_goal`.
- `/cycle v2 diag` — Integrity and health scorecard.
- `/cycle v2 preview manual` / `/cycle v2 preview auto` — Card previews.

### Execution & Testing
- `/cycle v2 dryrun <goal>` — Simulated autonomous run card (no state changes).
- `/cycle v2 probe <goal>` — Runs `cycle_engine.run_cycle` inside a `TemporaryDirectory`.
- `/cycle v2 selftest` — Runs `test_cycle_router.py` and `test_foundation.py` (`GHARNESS_IN_SELFTEST=1`).
- `/cycle v2 run <goal> [--auto] [--save]` — Runs a real read-only 3-step DAG (`inspect_scope` -> `verify_seal` -> `check_syntax`). `--save` persists a report to `reports.sqlite`.

### Approval Gate
- `/cycle v2 pending` — List pending approval IDs.
- `/cycle v2 approve <approval_id> [note]` — Approve gated action.
- `/cycle v2 deny <approval_id> [note]` — Deny gated action.
- `/cycle v2 resume <run_id>` — Execute an approved run via `cycle_engine.execute_approved_run`.

## 4. Executor Contract

Custom step executors **must** return a **3-tuple**:

```python
def executor(step: dict, strategy: str, ctx: dict) -> tuple[bool, str, dict]:
    return True, "ok", {"checked": 1}
```

### Status Codes
- `PASS` — All DAG steps succeeded.
- `AWAITING_APPROVAL` — Halted before a `writes_code=True` step or gated recovery candidate.
- `IMPASSE` — Failed after retries; diagnosed via `error_diagnoser` and recorded via `feedback_loop`.
- `PARTIAL` — Non-stopping failure skipped downstream dependent steps.
- `BLOCKED_PREFLIGHT` — `core_manifest.json` preflight failed.
- `BLOCKED_DAG_CYCLE` — `depends_on` graph contains a cycle.

## 5. Known Limitations

- `cycle_exec.py` preflight checks `config/core_manifest.json`; `/cycle v2 run` step 2 checks `config/engine_manifest.json`. Unifying them is an open contributor task.
- Default `/cycle v2 run` steps are read-only; write executors require explicit approval-gate wiring.
