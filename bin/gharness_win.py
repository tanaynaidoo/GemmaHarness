"""Cross-platform launcher for GemmaHarness (Windows-safe).

Enables UTF-8 I/O, Windows VT ANSI colors, and pure-Python
compatibility shims without modifying Frozen G1 in bin/gharness.py.
"""
from __future__ import annotations

import os
import runpy
import sys
import types


def _enable_windows_console() -> None:
    if os.name != "nt":
        return
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        for std_id in (-11, -12):
            handle = k32.GetStdHandle(std_id)
            mode = ctypes.c_uint32()
            if handle and k32.GetConsoleMode(handle, ctypes.byref(mode)):
                k32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VT
    except Exception:
        pass


def _install_posix_shims() -> None:
    if os.name != "nt":
        return
    if "termios" not in sys.modules:
        t = types.ModuleType("termios")
        t.TCSADRAIN = 1
        t.ICANON = 2
        t.ECHO = 8
        t.tcgetattr = lambda fd: [0, 0, 0, 0, 0, 0, []]
        t.tcsetattr = lambda fd, when, attrs: None
        sys.modules["termios"] = t
    if "tty" not in sys.modules:
        tt = types.ModuleType("tty")
        tt.setraw = lambda fd, when=None: None
        tt.setcbreak = lambda fd, when=None: None
        sys.modules["tty"] = tt
    if "readline" not in sys.modules:
        rl = types.ModuleType("readline")
        rl.parse_and_bind = lambda s: None
        rl.set_history_length = lambda n: None
        rl.read_history_file = lambda p=None: None
        rl.write_history_file = lambda p=None: None
        rl.get_current_history_length = lambda: 0
        rl.get_history_item = lambda i: ""
        rl.add_history = lambda s: None
        rl.set_completer = lambda fn=None: None
        rl.set_completer_delims = lambda s: None
        sys.modules["readline"] = rl
    # Windows select.select cannot poll console stdin fd (WinError 10038).
    import select as _real_select
    if not getattr(_real_select, "_gh_win_wrapped", False):
        _orig_select = _real_select.select
        def _win_select(rlist, wlist, xlist, timeout=None):
            try:
                stdin_fd = sys.stdin.fileno() if sys.stdin else -1
            except Exception:
                stdin_fd = -1
            has_stdin = any(x == stdin_fd or x is sys.stdin for x in (rlist or ()))
            if has_stdin:
                try:
                    import msvcrt, time
                    wait = 0.0 if timeout is None else max(0.0, float(timeout))
                    end = time.monotonic() + wait
                    while True:
                        if msvcrt.kbhit():
                            return ([stdin_fd], [], [])
                        if timeout is not None and time.monotonic() >= end:
                            return ([], [], [])
                        time.sleep(0.01)
                except Exception:
                    return ([], [], [])
            return _orig_select(rlist, wlist, xlist, timeout)
        _real_select.select = _win_select
        _real_select._gh_win_wrapped = True


def main() -> int:
    _enable_windows_console()
    _install_posix_shims()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.environ.setdefault("GHARNESS_HOME", root)
    os.environ.setdefault("PYTHONUTF8", "1")
    lib_dir = os.path.join(root, "lib")
    for p in (lib_dir, root):
        if p not in sys.path:
            sys.path.insert(0, p)
    target = os.path.join(root, "bin", "gharness.py")
    if len(sys.argv) > 1:
        sys.argv[0] = target
    else:
        sys.argv = [target]
    runpy.run_path(target, run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
