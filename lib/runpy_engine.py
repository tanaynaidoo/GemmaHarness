#!/usr/bin/env python3
import ast
import os
import py_compile
import subprocess
import sys
import tempfile
import textwrap
import time

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HARNESS_RUN_PY = os.path.join(HARNESS_ROOT, "run.py")
LIB_DIR = os.path.join(HARNESS_ROOT, "lib")
BIN_DIR = os.path.join(HARNESS_ROOT, "bin")


def _scan_dbracket_spans(text: str) -> tuple[list[tuple[int, int, int, int]], int | None]:
    # Quote-safe, triple-quote-safe, and #-comment-safe [[...]] scanner.
    s = text or ""
    n = len(s)
    i = 0
    in_str = None
    in_comment = False
    depth = 0
    outer_start = -1
    inner_start = -1
    spans = []

    while i < n:
        ch = s[i]
        if in_comment:
            if ch == "\n":
                in_comment = False
            i += 1
            continue

        if in_str is not None:
            if ch == "\\":
                i += 2
                continue
            if len(in_str) == 3:
                if s.startswith(in_str, i):
                    in_str = None
                    i += 3
                    continue
            else:
                if ch == in_str:
                    in_str = None
                    i += 1
                    continue
                if ch == "\n":
                    in_str = None
            i += 1
            continue

        if ch == "#":
            in_comment = True
            i += 1
            continue

        if s.startswith(chr(34) * 3, i) or s.startswith(chr(39) * 3, i):
            in_str = s[i:i + 3]
            i += 3
            continue

        if ch in (chr(34), chr(39)):
            in_str = ch
            i += 1
            continue

        if depth == 0 and s.startswith("[[", i):
            outer_start = i
            inner_start = i + 2
            depth = 1
            i += 2
            continue

        if depth > 0:
            if s.startswith("[[", i):
                depth += 1
                i += 2
                continue
            if s.startswith("]]", i):
                depth -= 1
                if depth == 0:
                    spans.append((outer_start, inner_start, i, i + 2))
                    outer_start = -1
                    inner_start = -1
                i += 2
                continue

        i += 1

    return spans, (outer_start if depth > 0 else None)


def has_unclosed_dbracket(text: str) -> bool:
    _, unclosed = _scan_dbracket_spans(text)
    return unclosed is not None


def extract_dbracket_spans(text: str) -> list[dict]:
    spans, unclosed = _scan_dbracket_spans(text)
    out = []
    for o0, i0, i1, o1 in spans:
        out.append({
            "outer_start": o0,
            "outer_end": o1,
            "code": (text or "")[i0:i1],
            "unclosed": False,
        })
    if unclosed is not None:
        out.append({
            "outer_start": unclosed,
            "outer_end": len(text or ""),
            "code": (text or "")[unclosed + 2:],
            "unclosed": True,
        })
    return out


def normalize_script_source(code: str) -> str:
    raw = (code or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    body = textwrap.dedent("\n".join(lines))
    if body and not body.endswith("\n"):
        body += "\n"
    return body


def write_run_py(source_text: str, append: bool = False, run_py_path: str | None = None) -> dict:
    target = os.path.abspath(os.path.expanduser(run_py_path or HARNESS_RUN_PY))
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)

    norm = normalize_script_source(source_text)
    if append and os.path.isfile(target):
        existing = open(target, encoding="utf-8", errors="replace").read()
        if existing and not existing.endswith("\n"):
            existing += "\n"
        combined = existing + norm
    else:
        combined = norm

    if not combined.strip():
        raise ValueError("Empty script payload for run.py")

    ast.parse(combined, filename=target)

    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_runpy_", suffix=".py", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(combined)
        py_compile.compile(tmp_path, doraise=True)
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    return {
        "ok": True,
        "path": target,
        "lines": len(combined.splitlines()),
        "bytes": len(combined.encode("utf-8")),
        "mode": "append" if append else "replace",
    }


def check_run_py(run_py_path: str | None = None) -> dict:
    target = os.path.abspath(os.path.expanduser(run_py_path or HARNESS_RUN_PY))
    if not os.path.isfile(target):
        return {"ok": False, "path": target, "error": "run.py does not exist yet"}
    src = open(target, encoding="utf-8", errors="replace").read()
    ast.parse(src, filename=target)
    py_compile.compile(target, doraise=True)
    return {"ok": True, "path": target, "lines": len(src.splitlines()), "bytes": len(src.encode("utf-8"))}


def execute_run_py(run_py_path: str | None = None, timeout_s: int = 120, stream: bool = True) -> dict:
    target = os.path.abspath(os.path.expanduser(run_py_path or HARNESS_RUN_PY))
    if not os.path.isfile(target):
        return {"ok": False, "rc": 1, "stdout": "", "stderr": f"Missing {target}", "duration_s": 0.0, "path": target, "api_tokens_used": 0}
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["GEMMA_OFFLINE_ONLY"] = "1"
    env["HARNESS_OFFLINE"] = "1"
    old_pp = env.get("PYTHONPATH", "")
    pp_parts = [p for p in (LIB_DIR, BIN_DIR, old_pp) if p]
    env["PYTHONPATH"] = os.pathsep.join(pp_parts)

    t0 = time.monotonic()
    out_lines = []
    proc = subprocess.Popen(
        [sys.executable, "-u", target],
        cwd=HARNESS_ROOT if os.path.isdir(HARNESS_ROOT) else os.path.dirname(target),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )
    timed_out = False
    try:
        if proc.stdout is not None:
            for raw_ln in proc.stdout:
                clean_ln = raw_ln.replace("\r", "").rstrip()
                if clean_ln:
                    out_lines.append(clean_ln)
                    if stream:
                        print(f"[stream:run.py] {clean_ln}", flush=True)
                if (time.monotonic() - t0) > timeout_s:
                    timed_out = True
                    proc.kill()
                    out_lines.append(f"[stream-timeout] Exceeded {timeout_s}s limit")
                    break
        proc.wait(timeout=15)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
    stdout_txt = "\n".join(out_lines)
    rc = -1 if timed_out else int(proc.returncode or 0)
    return {
        "ok": (rc == 0) and not timed_out,
        "rc": rc,
        "stdout": stdout_txt,
        "out_lines": out_lines,
        "stderr": "",
        "duration_s": round(time.monotonic() - t0, 3),
        "path": target,
        "api_tokens_used": 0,
    }


def populate_and_run_temp(source_text: str, append: bool = False, run: bool = True, run_py_path: str | None = None, timeout_s: int = 120, stream: bool = True) -> dict:
    wr = write_run_py(source_text, append=append, run_py_path=run_py_path)
    if not run:
        return {"ok": True, "write": wr, "exec": None, "api_tokens_used": 0}
    ex = execute_run_py(run_py_path=wr["path"], timeout_s=timeout_s, stream=stream)
    return {"ok": bool(ex["ok"]), "write": wr, "exec": ex, "api_tokens_used": 0}


def run_sequential_scripts(scripts: list[str], run_py_path: str | None = None, timeout_s: int = 120, stream: bool = True) -> dict:
    steps = []
    all_ok = True
    for idx, src in enumerate(scripts, 1):
        res = populate_and_run_temp(src, append=False, run=True, run_py_path=run_py_path, timeout_s=timeout_s, stream=stream)
        steps.append({"step": idx, "ok": res["ok"], "bytes": res["write"]["bytes"], "stdout": res["exec"]["stdout"], "rc": res["exec"]["rc"]})
        if not res["ok"]:
            all_ok = False
    return {"ok": all_ok, "steps": steps, "final_path": os.path.abspath(os.path.expanduser(run_py_path or HARNESS_RUN_PY)), "api_tokens_used": 0}
