#!/usr/bin/env bash
set +e; set +u
export PATH="$HOME/.local/bin:$HOME/Gemini/harness/bin:$PATH"
[ -f "$HOME/.config/gemini/harness.env" ] && . "$HOME/.config/gemini/harness.env"
GH="$HOME/Gemini/harness/bin/gharness.py"
PASS=0
FAIL=0

run_check() {
  local name="$1"
  shift
  echo "--- Test: $name ---"
  if "$@"; then
    echo "[PASS] $name"
    PASS=$((PASS + 1))
  else
    echo "[FAIL] $name"
    FAIL=$((FAIL + 1))
  fi
}

run_check "T1: Parser compact JSON & ANSI strip" python3 -c '
import sys, os
sys.path.insert(0, os.path.expanduser("~/Gemini/harness/lib"))
from io_parser import parse_input_to_json, parse_output_to_natural
j = parse_input_to_json("\x1b[32m  hello harness  \x1b[0m", op="ping")
assert "\x1b" not in j and "\"op\":\"ping\"" in j
o = parse_output_to_natural("\x1b[33m  ok  \x1b[0m")
assert o == "ok"
'

run_check "T2: External note write & read" python3 -c '
import sys, os
sys.path.insert(0, os.path.expanduser("~/Gemini/harness/lib"))
from notes_store import write_note, read_note
write_note("g5_check", "Group 5 Check", "External note verified.", tags=["g5"])
txt = read_note("g5_check")
assert txt and "External note verified." in txt
'

run_check "T3: Compact index generation" python3 "$GH" index

run_check "T4: Cache & usage telemetry log" python3 -c '
import sys, os
sys.path.insert(0, os.path.expanduser("~/Gemini/harness/lib"))
from token_cache import set_cached, get_cached
set_cached("g5", "k", {"status": "ok"})
assert get_cached("g5", "k") == {"status": "ok"}
'

run_check "T5: Live Gemini API roundtrip" python3 -c '
import sys, os
sys.path.insert(0, os.path.expanduser("~/Gemini/harness/lib"))
from gemini_client import get_gemini_api_key, call_gemini
from notes_store import compact_index_summary
from io_parser import parse_input_to_json
key = get_gemini_api_key()
assert key, "GEMINI_API_KEY missing"
res = call_gemini(parse_input_to_json("Reply with HARNESS_5_OK.", op="test"), compact_index_summary(), dry_run_if_missing_key=False)
assert res.get("ok") is True, f"API error: {res}"
print("  Gemini reply:", res.get("text", "").strip())
'

echo "Summary: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
exit $?
