#!/usr/bin/env python3
import argparse
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import time

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def extract_cr_segments(text: str) -> list:
    cleaned = strip_ansi(text)
    segs = [s.strip() for s in re.split(r"[\r\n]+", cleaned) if s.strip()]
    return segs


def summarize_pty_output(text: str, max_lines: int = 8, max_chars: int = 260, from_tail: bool = True, exclude_prompts: bool = False) -> str:
    cleaned = extract_cr_segments(text)
    if exclude_prompts:
        cleaned = [
            ln for ln in cleaned
            if not ln.startswith("1.>")
            and "Welcome to GemmaHarness" not in ln
            and "Paste your prompt here" not in ln
        ]
    if not cleaned:
        return "[no-non-echo-lines]" if exclude_prompts else ""
    picked = cleaned[-max_lines:] if from_tail else cleaned[:max_lines]
    sample = " | ".join(picked)
    return sample[-max_chars:] if from_tail else sample[:max_chars]


def diagnose_pty_buffer(text: str) -> dict:
    raw = text or ""
    stripped = strip_ansi(raw)
    segs = extract_cr_segments(raw)
    non_echo = [
        s for s in segs
        if not s.startswith("1.>")
        and "Welcome to GemmaHarness" not in s
        and "Paste your prompt here" not in s
    ]
    return {
        "raw_len": len(raw),
        "stripped_len": len(stripped),
        "cr_count": stripped.count("\r"),
        "lf_count": stripped.count("\n"),
        "segments": len(segs),
        "non_echo_segments": len(non_echo),
        "first_non_echo": non_echo[0][:80] if non_echo else None,
    }


def run_interactive_cli(commands, gemini_bin=None, timeout_s=26.0):
    gem = gemini_bin or shutil.which("gemini") or os.path.expanduser("~/.local/bin/gemini")
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        [gem],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
        text=False,
    )
    os.close(slave_fd)

    chunks = []
    deadline = time.monotonic() + timeout_s
    time.sleep(0.95)
    cmd_idx = 0
    last_send = time.monotonic() - 0.95
    step_delay = 1.00

    try:
        while time.monotonic() < deadline:
            rlist, _, _ = select.select([master_fd], [], [], 0.08)
            if master_fd in rlist:
                try:
                    data = os.read(master_fd, 4096)
                    if not data:
                        break
                    chunks.append(data.decode("utf-8", errors="replace"))
                except OSError:
                    break
            now = time.monotonic()
            if cmd_idx < len(commands) and (now - last_send) >= step_delay:
                cmd_str = commands[cmd_idx].rstrip("\r\n")
                payload = (cmd_str + "\r\n").encode("utf-8")
                try:
                    os.write(master_fd, payload)
                except OSError:
                    break
                cmd_idx += 1
                last_send = now
                if cmd_str.strip() == "/exit":
                    wait_end = time.monotonic() + 1.5
                    while time.monotonic() < wait_end and proc.poll() is None:
                        r2, _, _ = select.select([master_fd], [], [], 0.08)
                        if master_fd in r2:
                            try:
                                d2 = os.read(master_fd, 4096)
                                if not d2:
                                    break
                                chunks.append(d2.decode("utf-8", errors="replace"))
                            except OSError:
                                break
                    break
            if proc.poll() is not None and cmd_idx >= len(commands):
                break
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()

    rc = proc.returncode if proc.returncode is not None else 0
    out_str = strip_ansi("".join(chunks))
    if rc == -15 and ("Goodbye" in out_str or cmd_idx >= len(commands)):
        rc = 0
    return rc, out_str


def main():
    ap = argparse.ArgumentParser(description="Interactive PTY CLI probe for GemmaHarness")
    ap.add_argument("--cmd", action="append", default=[], help="Command line to feed sequentially")
    ap.add_argument("--timeout", type=float, default=26.0)
    args = ap.parse_args()
    cmds = args.cmd if args.cmd else ["/mode", "/exit"]
    rc, out = run_interactive_cli(cmds, timeout_s=args.timeout)
    print(f"PTY_RC={rc} BYTES={len(out)} LINES={len(out.splitlines())}")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
