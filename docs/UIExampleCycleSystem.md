# GemmaHarness Cycle UI Handover Specification (Phase 5 Lock)

**Status:** Locked & verified live on host (`Batch Run 6`, 14/14 OK, `manual L=33 w=[60] n=0 u=0`, `auto L=31 w=[60] n=0 u=0`)  
**Host location:** `~/Gemini/harness/lib/p5_cycle_ui.py` (`374` lines, `13,871` bytes)  
**Passthrough hook:** `~/Gemini/harness/lib/g36_script_ide.py` inside `_render_run_card(...)`  
**Backup of pre-hook `g36_script_ide.py`:** `backups/g36_script_ide.py.pre_p5b1.1797947715.bak`  
**Seal status:** Both `lib/p5_cycle_ui.py` and `lib/g36_script_ide.py` are **unsealed** (not in `config/cycle_v1_manifest.json` 18/18 or `config/phase4_manifest.json` 42/42). Frozen G1 (`bin/gharness.py` L200–L1131) is untouched.

---

## 1. Core Design Goals & Anti-Bleed Architecture

1. **Single unified layout** (`render_cycle_card`) for both `(Manual)` and `(Autonomous)` runs so the operator only learns one visual grammar and mode differences stay slight.
2. **Zero ANSI bleed** (fixes the legacy `g36_script_ide.py:289` outer `(ln, "green")` wrap):
   - Every visible text span is emitted independently as `{pal[role]}{strip_ansi(txt)}{RST}` with `RST = "\033[0m"`.
   - Never wrap a multi-span line or full card in an outer ANSI color.
   - `strip_ansi()` runs before every styled span and before width calculations (`ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")`).
3. **Zero `RUN` header / zero `EXIT` footer** on cycle cards when emitted through `$run` via the `@@GH_UI_RAW@@` passthrough hook.
4. **Native palette only:** Loads live tokens from `lib/g36_thinking.py:COLOR_TOKENS` with exact fallback values. Off-palette dark cyan (`\033[0;36m`) is strictly forbidden.
5. **No warning glyphs:** Strips `\u26a0` (`⚠`) everywhere during wrapping and line rendering.

---

## 2. Exact Color Palette (`g36_thinking.COLOR_TOKENS`)

Loaded dynamically at render time via `_load_pal()`; falls back identically to:

| Token | ANSI Escape | Primary Usage |
| :--- | :--- | :--- |
| `orange` | `\033[38;5;208m` | `GemmaHarness`, `Pre Run Thoughts`, `My Thoughts Are`, `Open items` |
| `gold` | `\033[38;5;220m` | `Cycle`, `1.`/`2.` prompt numbers, `G1` group IDs, `med`/`mod` risk, non-OK/non-FAIL status |
| `green` | `\033[32m` | `(Manual)` tag, `Approve`, `low` risk, `OK`, `\|complete\|` |
| `red` | `\033[91m` | `(Autonomous)` tag, `Risk for batch`, `FINAL REPORT`, `Suggestions next`, `hi`/`crit` risk, `FAIL`, non-complete `\|status\|` |
| `l_blue` | `\033[96m` | Cycle ID (`P5-B5`), step durations (`0.09s`), report elapsed (`(0.33s)`) |
| `l_gray` | `\033[37m` | Standard body text: `Actions` bullets, `Risk` note, `Expected`, `Purpose`, `Outcome`, step names |
| `d_gray` | `\033[90m` | Box borders (`╭╮├┤╰╯─│`), colons `:`, bullet/risk dashes `-`, secondary labels (`Actions:`, `Expected:`, `Purpose:`, `Outcome:`, `New Instructions`) |
| `white` | `\033[1;37m` | High-priority body text: `Pre Run Thoughts`, `My Thoughts Are`, `Open items` bullets, `Suggestions next` bullets, group title text (`UI + Probe`) |
| `plain` | `""` | Unstyled spaces separating colored spans |

> Note: When `g36_thinking.COLOR_TOKENS` is imported on host, only keys in `("orange", "gold", "green", "red", "l_blue", "l_gray", "d_gray", "white")` whose values contain `"\x1b["` override `_FALLBACK_PAL`.

---

## 3. Box Geometry & Wrapping Rules

- **Default width:** `DEFAULT_WIDTH = 60`
- **Minimum width clamp:** `inner = max(44, int(width)) - 4` (`inner = 56` when `width = 60`)
- **Horizontal rule (`_rule`):** `ch_l + ("─" * (inner + 2)) + ch_r` styled `d_gray` -> total visible width `inner + 4 = 60`
- **Content line (`_bline`):** `{│} {body}{pad} {│}` where `│` is `d_gray`, left/right padding is 1 space each, and `pad = " " * max(0, inner - used)`
- **Overflow guard:** If a span sequence exceeds `inner`, `_bline` truncates at `rem - 1` and appends `~` so borders never break or wrap past `width`.
- **Word wrapping (`_wrap`):**
  - Strips ANSI codes and `\u26a0`, trims outer whitespace.
  - Hard-splits single tokens longer than `w`.
  - `_kv` computes remaining first-line width `av = inner - lw - 1`; if `av >= 18`, text starts inline on the label line and continuation lines indent by 2 spaces (`inner - 2`). Otherwise text starts on the next line indented by 2 spaces.
  - `_bullets` wraps each item at `inner - 4`; line 0 renders `  - {line}` (`-` in `d_gray`), continuations indent 4 spaces.
- **Right-aligned statuses:**
  - Group rows: `gp = max(1, inner - len(gid) - 1 - len(gt) - len(gs))`
  - Step rows: `lft = f"  {sn}"`; `gp2 = max(1, inner - len(lft) - len(ss) - (len(sd) + 1 if sd else 0))`

---

## 4. Section Order & Per-Element Styling

Every card uses the exact order below (horizontal `├────┤` divider shown as `---`):

1. **Header**
   - `GemmaHarness` (`orange`) + ` ` + `Cycle` (`gold`) + ` ` + `(Manual)` (`green`) *or* `(Autonomous)` (`red`) + optional `  {cycle_id}` (`l_blue`)
2. `---`
3. **Pre-Run Block** (present on **both** Manual and Autonomous)
   - `Actions:` (`d_gray`), followed by bullet list (`l_gray`)
   - `Risk for batch` (`red`) + `:` (`d_gray`) + ` ` + `{risk_level}` (`green` for low, `gold` for `med`/`mod`, `red` for `hi`/`crit`) + ` - ` (`-` `d_gray`) + `{risk_note}` (`l_gray`)
   - `Expected:` (`d_gray`) + `{expected}` (`l_gray`)
4. `---`
5. **Intent Block** (present on **both** Manual and Autonomous)
   - `Pre Run Thoughts` (`orange`) + `:` (`d_gray`) + `{pre_run_thoughts}` (**`white`**)
   - `Purpose:` (`d_gray`) + `{purpose}` (`l_gray`)
6. **Approval Prompt** *(only slight structural difference)*
   - Shown **only** when `mode_label == "Manual"` and `pending_approval` is truthy (`True` by default).
   - `---`
   - `1.` (`gold`) ` ` `Approve` (`green`) `     ` (5 spaces) `2.` (`gold`) ` ` `New Instructions` (`d_gray`)
7. **Execution Groups** *(rendered when `groups` is non-empty)*
   - `---`
   - Group line: `{gid}` (`gold`) ` ` `{title}` (`white`) + padding + `{status}` (`OK`=`green`, `FAIL`=`red`, other=`gold`)
   - Step line: `  {name}` (`l_gray`) + padding + `{status}` (`OK`=`green`, `FAIL`=`red`, other=`gold`) + optional ` {dur}` (`l_blue`)
8. **Final Report** (present on **both** Manual and Autonomous)
   - `---`
   - `FINAL REPORT` (`red`) ` ` `|{status}|` (`green` if `"complete"`, else `red`) ` ` `({elapsed})` (`l_blue`)
   - `Outcome:` (`d_gray`) + `{outcome}` (`l_gray`)
9. `---`
10. **Post-Run Reflection**
    - `My Thoughts Are` (`orange`) + `:` (`d_gray`) + `{my_thoughts}` (**`white`**)
    - `Open items` (`orange`) + `:` (`d_gray`), followed by bullet list (**`white`**, defaults to `["none"]`)
    - *(If `suggestions_next` non-empty)* `Suggestions next` (`red`) + `:` (`d_gray`), followed by bullet list (**`white`**)
11. **Bottom Border:** `╰────╯` (`d_gray`)

### Intentional Removals (Do Not Re-Add)
- Legacy `Gate:` row removed.
- Legacy duplicate `Thoughts:` row removed.
- Outer green `$run` wrapping removed via passthrough hook.
- `RUN <file>` header and `EXIT rc=...` footer suppressed on passthrough cards.
- `⚠` warning glyphs stripped globally.

### Manual vs Autonomous Differences (Complete List)
| Aspect | Manual | Autonomous |
| :--- | :--- | :--- |
| Title tag & color | `(Manual)` in `green` | `(Autonomous)` in `red` |
| Approval prompt row | Shown when `pending_approval=True` | Never shown |
| Everything else | Identical | Identical |

---

## 5. Data Schema (`data: dict`)

```python
{
    "cycle_id": "P5-B5",                        # str, optional
    "actions": ["..."],                         # list[str]
    "risk_level": "low",                        # "low" | "med" | "mod" | "high" | "crit"
    "risk_note": "...",                         # str (fallback key: "risk")
    "expected": "...",                          # str
    "pre_run_thoughts": "...",                  # str (body rendered white)
    "purpose": "...",                           # str
    "pending_approval": True,                   # bool (Manual only)
    "groups": [                                 # list of (gid, title, status, steps)
        (
            "G1",
            "UI + Probe",
            "OK",                               # "OK" | "FAIL" | other
            [("1.1 unify p5_cycle_ui.py", "OK", "0.09s")],
        ),
    ],
    "status": "complete",                       # "complete" (green) | other (red)
    "elapsed": "0.33s",                         # str
    "outcome": "...",                           # str
    "my_thoughts": "...",                       # str (body rendered white)
    "open_items": ["..."],                      # list[str] (white; empty -> ["none"])
    "suggestions_next": ["..."],                # list[str] (white; omitted if empty)
}
```

### Live Read-Only SQLite Counts (`_counts(root)`)
Opens read-only URI connections (`mode=ro`) with fallback defaults `{"reports": 27, "thoughts": 25, "gaps": 69}`:
- `state/p4/reports.sqlite` -> `SELECT COUNT(*) FROM reports`
- `state/p4/brain.sqlite` -> `SELECT COUNT(*) FROM thoughts`, `SELECT COUNT(*) FROM capability_gaps`

---

## 6. Passthrough Hook Contract (`lib/g36_script_ide.py`)

Inside `_render_run_card(...)` in `lib/g36_script_ide.py`, a 4-line passthrough hook intercepts pre-rendered UI cards so `$run` emits them raw without adding `RUN`, `EXIT`, or green wrapping:

- **Trigger tag:** `PASSTHROUGH_TAG = "@@GH_UI_RAW@@"` (must be exact first line: `stdout.startswith("@@GH_UI_RAW@@\n")`).
- **Required conditions:** `rc == 0 and not quiet and not stderr.strip()`.
- **Fail-safe behavior:** Any error (`rc != 0`), any `stderr` text, or any normal `$run` command without the exact prefix falls through to the standard `RUN`/`EXIT` card unchanged.
- **Note for REPL changes:** After patching `g36_script_ide.py`, the running `gharness` process must be restarted once to load the updated module into memory.

---

## 7. Public API & CLI (`lib/p5_cycle_ui.py`)

- `render_cycle_card(mode_label, data=None, width=60, mode="ansi") -> str`
- `render_manual_screen(data=None, width=60, mode="ansi") -> str`
- `render_autonomous_screen(data=None, width=60, mode="ansi") -> str`
- `sample_manual_data(root=None) -> dict`
- `sample_autonomous_data(root=None) -> dict`
- `wrap_ansi_passthrough(rendered) -> str`
- `self_check(rendered, expected_width=60) -> dict`  
  Returns `{"ok", "lines", "widths", "has_warn", "has_exit", "nested", "unclosed"}`. Passes iff:
  - `widths == [expected_width]`
  - `has_warn is False`
  - `has_exit is False`
  - `nested == 0`
  - `unclosed == 0`

**CLI flags:**
```text
python3 lib/p5_cycle_ui.py [--demo manual|auto] [--width 60] [--plain] [--raw] [--check]
```
- `--plain`: disables ANSI escape output (`mode="plain"`).
- `--raw`: prepends `@@GH_UI_RAW@@\n` for `$run` passthrough.
- `--check`: prints JSON result of `self_check()` and exits `0` on pass, `1` on fail.

---

## 8. Verified Reference Output (Width 60)

```text
╭──────────────────────────────────────────────────────────╮
│ GemmaHarness Cycle (Manual)  P5-B5                       │
├──────────────────────────────────────────────────────────┤
│ Actions:                                                 │
│   - Unify Manual & Autonomous UI layout cleanly.         │
│   - Highlight thoughts, open items, suggestions white.   │
│   - Probe cycle modules and failing/slow tests.          │
│ Risk for batch: low - UI update + read-only probes; G1   │
│   intact.                                                │
│ Expected: Matching unified cards, exact test diagnosis.  │
├──────────────────────────────────────────────────────────┤
│ Pre Run Thoughts: State live (27 reports, 25 thoughts,   │
│   69 gaps). Inspecting core before edits.                │
│ Purpose: Lock unified UI & map cycle internals.          │
├──────────────────────────────────────────────────────────┤
│ 1. Approve     2. New Instructions                       │
├──────────────────────────────────────────────────────────┤
│ G1 UI + Probe                                         OK │
│   1.1 unify p5_cycle_ui.py                      OK 0.09s │
│   1.2 audit cycle + tests                       OK 0.24s │
├──────────────────────────────────────────────────────────┤
│ FINAL REPORT |complete| (0.33s)                          │
│ Outcome: Unified Manual UI & probe complete.             │
├──────────────────────────────────────────────────────────┤
│ My Thoughts Are: Ready to switch to GemmaHarness cycle   │
│   testing.                                               │
│ Open items:                                              │
│   - Wire p5_cycle_ui into p4_cycle_v2_ui.py.             │
│   - Fix phase_b/phase_c (rc=5) & 2 slow test suites.     │
│ Suggestions next:                                        │
│   - Batch 6: wire UI + probe real cycle weaknesses.      │
│   - Batch 7: upgrade p4_nl_parser & error_diagnoser.     │
╰──────────────────────────────────────────────────────────╯
```
*(Autonomous card is identical except `(Autonomous)` in `red` and no `1. Approve     2. New Instructions` divider/row.)*

---

## 9. Rebuild Checklist (From Scratch)

1. Confirm `lib/g36_thinking.py` exposes `COLOR_TOKENS` with keys `orange`, `gold`, `green`, `red`, `l_blue`, `l_gray`, `d_gray`, `white`.
2. Create `lib/p5_cycle_ui.py` implementing Sections 1–7 (`DEFAULT_WIDTH = 60`, `PASSTHROUGH_TAG = "@@GH_UI_RAW@@"`, span-by-span `_bline`, unified `render_cycle_card`, `self_check`).
3. Back up `lib/g36_script_ide.py` and add the 4-line `@@GH_UI_RAW@@` passthrough inside `_render_run_card(...)` conditioned on `rc == 0 and not quiet and not stderr.strip() and stdout.startswith("@@GH_UI_RAW@@\n")`.
4. Restart `gharness` once so the updated `g36_script_ide.py` is loaded in memory.
5. Verify with `self_check()` on both `manual` and `auto` demos: `widths == [60]`, `nested == 0`, `unclosed == 0`, `has_warn == False`, `has_exit == False`, and confirm live white text on `Pre Run Thoughts`, `My Thoughts Are`, `Open items`, and `Suggestions next`.
6. Next integration target: wire `render_cycle_card()` directly into unsealed `lib/p4_cycle_v2_ui.py` so real cycles render natively without requiring a `$run` wrapper.
