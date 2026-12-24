import os, sys
from pathlib import Path

B = Path(os.environ.get("GHARNESS_HOME", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(B / "lib"))
import cycle_router as rt
import cycle_ui as ui

CMDS = (
    "/cycle v2 help",
    "/cycle v2 guide",
    "/cycle v2 status",
    "/cycle v2 runs",
    "/cycle v2 gaps",
    "/cycle v2 reports",
    "/cycle v2 plan audit core",
    "/cycle v2 pending",
    "/cycle v2 diag",
    "/cycle v2 preview manual",
    "/cycle v2 preview auto",
    "/cycle v2 dryrun probe beta",
    "/cycle v2 probe sandbox",
    "/cycle v2 approve",
    "/cycle v2 resume",
    "/cycle v2 selftest",
)

def main() -> int:
    for cmd in CMDS:
        out, rc = rt.handle_v2_command(cmd, width=60, root=B, plain=True)
        assert rc == 0, f"{cmd} rc={rc}"
        chk = ui.self_check(out, 60)
        assert chk.get("ok"), f"{cmd} bad card: {chk}"
    print(f"PASS test_cycle_router ({len(CMDS)} cmds)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
