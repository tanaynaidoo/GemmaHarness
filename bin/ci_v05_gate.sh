#!/usr/bin/env bash
set -euo pipefail
python3 - << 'PYEOF'
import ast, os, py_compile, sys

gh_path = os.path.expanduser("~/Gemini/harness/bin/gharness.py")
lib_dir = os.path.expanduser("~/Gemini/harness/lib")
sys.path.insert(0, lib_dir)

src = open(gh_path, "r", encoding="utf-8", errors="replace").read()
ast.parse(src)
py_compile.compile(gh_path, doraise=True)

import debug_harness_v05 as dh
import token_harness_v05 as th

r1 = dh.run_modular_batch("memcheck $$ audit $$ token_audit $$ dev: ci gate check", session_id="ci_v05", verbose=True)
assert r1["ok"] is True and r1["failed"] == 0 and r1["api_tokens_used"] == 0

r2 = dh.run_modular_batch("recall_batch", session_id="ci_v05_recall", verbose=True)
assert r2["ok"] is True and "COHERENT BATCH REPORT" in r2["items"][0]["summary"]

snap = th.exact_token_snapshot()
assert snap["ok"] is True and snap["local_shell_api_tokens"] == 0

dbg = dh.emit_failure_breakdown("ci_probe", "non_fatal_probe_check", task="probe", mode="ci")
assert dbg["stage"] == "ci_probe"

print("CI_V05_GATE_PASS")
PYEOF


python3 -c "import importlib.util, os; gh=os.path.expanduser('~/Gemini/harness/bin/gharness.py'); spec=importlib.util.spec_from_file_location('gh_ci', gh); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); assert m.handle_text_input('/token')==0; assert m.handle_text_input('/history 1')==0; print('G9_CI_MENUS_OK')"
