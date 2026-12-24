#!/usr/bin/env python3
"""Non-interactive test harness for GemmaHarnessBeta (Linux/Windows/VM)."""
import argparse, hashlib, io, json, os, re, shutil, sqlite3
import subprocess, sys, tempfile, time
from pathlib import Path

def beta_root():
    env = os.environ.get("GHARNESS_HOME")
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def check_cli_help(root):
    res = []
    for rel in ("bin/gharness_win.py", "bin/gharness.py"):
        fp = os.path.join(root, rel)
        if not os.path.exists(fp):
            res.append((rel, False, "missing"))
            continue
        env = dict(os.environ, GHARNESS_HOME=root,
                   PYTHONPATH=os.path.join(root, "lib") + os.pathsep + root)
        try:
            r = subprocess.run(
                [sys.executable, "-u", fp, "--help"],
                stdin=subprocess.DEVNULL, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=15, env=env, cwd=root,
            )
            ok = (r.returncode == 0 and "Traceback" not in (r.stdout + r.stderr))
            res.append((rel, ok, f"rc={r.returncode}"))
        except Exception as e:
            res.append((rel, False, str(e)[:40]))
    ok_all = all(x[1] for x in res)
    detail = " ".join(f"{os.path.basename(a)}:{c}" for a, _, c in res)
    return {"name": "cli_help", "ok": ok_all, "detail": detail}

def _manifest_items(data):
    for k in ("files", "entries", "hashes"):
        v = data.get(k)
        if isinstance(v, dict):
            for p, h in v.items():
                if isinstance(h, dict):
                    yield p, h.get("sha256") or h.get("hash") or h.get("digest") or ""
                else:
                    yield p, str(h)
            return
        if isinstance(v, list):
            for it in v:
                if isinstance(it, dict):
                    yield it.get("path", ""), it.get("sha256") or it.get("hash") or it.get("digest") or ""
            return

def check_seals(root):
    parts, all_ok = [], True
    for name in ("core_manifest.json", "engine_manifest.json"):
        mp = os.path.join(root, "config", name)
        if not os.path.exists(mp):
            parts.append(f"{name[:6]}:miss")
            all_ok = False
            continue
        data = json.load(open(mp, encoding="utf-8"))
        ok = bad = miss = 0
        for rel, exp in _manifest_items(data):
            fp = os.path.join(root, rel.replace("\\", "/").lstrip("./"))
            if not os.path.exists(fp):
                miss += 1
                continue
            got = hashlib.sha256(open(fp, "rb").read()).hexdigest()
            if exp and not (got == exp or (len(exp) >= 12 and got.startswith(exp))):
                bad += 1
            else:
                ok += 1
        tag = "c1" if "cycle" in name else "p4"
        parts.append(f"{tag}={ok}/{ok+bad+miss}")
        if bad or miss:
            all_ok = False
    return {"name": "seals", "ok": all_ok, "detail": " ".join(parts)}

def check_demo_x2(root):
    env = dict(os.environ, GHARNESS_HOME=root,
               PYTHONPATH=os.path.join(root, "lib") + os.pathsep + root)
    code = (
        "import io,json,os\n"
        "import ui_demos as d\n"
        "out=[]\n"
        "for i in (1,2):\n"
        "    b=io.StringIO()\n"
        "    d.run_demo_tour(stream=b, animate=False)\n"
        "    t=b.getvalue()\n"
        "    left=[f for f in os.listdir('.') if 'demo_tour' in f]\n"
        "    out.append({'c42':('DEMO_CALC=42' in t or '42' in t),"
        "'ref':('Applied 2 fixes' in t or 'demo_tour_broken' in t),"
        "'fat':('Traceback' in t or 'FATAL' in t),"
        "'att':('AttributeError' in t),"
        "'dbg':('[DEBUG VARS]' in t),"
        "'left':len(left),'len':len(t)})\n"
        "print(json.dumps(out))\n"
    )
    td = tempfile.mkdtemp(prefix="gh_demo_")
    try:
        r = subprocess.run(
            [sys.executable, "-c", code],
            stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=30, env=env, cwd=td,
        )
        if r.returncode != 0:
            err = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
            return {"name": "demo_x2", "ok": False, "detail": f"rc={r.returncode} {err[0][:40]}"}
        runs = json.loads(r.stdout.strip().splitlines()[-1])
        ok = all(x["c42"] and x["ref"] and not x["fat"] and not x["att"] and x["left"] == 0 for x in runs)
        dbg = any(x["dbg"] for x in runs)
        det = f"c42={runs[0]['c42']} ref={runs[0]['ref']} dbg={dbg} left={runs[1]['left']}"
        return {"name": "demo_x2", "ok": ok and not dbg, "warn_dbg": dbg, "detail": det}
    except Exception as e:
        return {"name": "demo_x2", "ok": False, "detail": str(e)[:45]}
    finally:
        shutil.rmtree(td, ignore_errors=True)

def check_batch_pipe(root):
    env = dict(os.environ, GHARNESS_HOME=root,
               PYTHONPATH=os.path.join(root, "lib") + os.pathsep + root)
    td = tempfile.mkdtemp(prefix="gh_batch_")
    try:
        p = os.path.join(td, "smoke.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write("print('GH_NI_SMOKE_OK')\n")
        pf = os.path.join(td, "fail.py")
        with open(pf, "w", encoding="utf-8") as f:
            f.write("import sys; sys.exit(3)\n")
        code = (
            "import json, batch_ide as s\n"
            "def _rc(r):\n"
            "    if isinstance(r, dict):\n"
            "        for k in ('returncode','rc','exit_code'):\n"
            "            if k in r and r[k] is not None: return r[k]\n"
            "    if isinstance(r, (tuple, list)):\n        for el in r:\n            if isinstance(el, int) and not isinstance(el, bool): return el\n            if isinstance(el, dict):\n                for k in ('returncode','rc','exit_code'):\n                    if k in el and isinstance(el[k], int): return el[k]\n        return None\n    if isinstance(r, int): return r\n"
            "    return None\n"
            f"r1=s.run_script_file({p!r})\n"
            f"r2=s.run_script_file({pf!r})\n"
            "print(json.dumps({'ok_rc':_rc(r1),'ok_out':'GH_NI_SMOKE_OK' in str(r1),'fail_rc':_rc(r2),'type':type(r1).__name__}))\n"
        )
        r = subprocess.run(
            [sys.executable, "-c", code],
            stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=20, env=env, cwd=td,
        )
        if r.returncode != 0:
            err = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
            return {"name": "batch_pipe", "ok": False, "detail": f"rc={r.returncode} {err[0][:36]}"}
        d = json.loads(r.stdout.strip().splitlines()[-1])
        ok = (d["ok_rc"] == 0 and d["ok_out"] and d["fail_rc"] == 3)
        return {"name": "batch_pipe", "ok": ok, "detail": f"ok_rc={d['ok_rc']} fail_rc={d['fail_rc']} t={d['type']}"}
    except Exception as e:
        return {"name": "batch_pipe", "ok": False, "detail": str(e)[:45]}
    finally:
        shutil.rmtree(td, ignore_errors=True)

def check_repl_eof(root):
    fp = os.path.join(root, "bin", "gharness_win.py")
    if not os.path.exists(fp):
        return {"name": "repl_eof", "ok": False, "detail": "no gharness_win.py"}
    env = dict(os.environ, GHARNESS_HOME=root,
               PYTHONPATH=os.path.join(root, "lib") + os.pathsep + root)
    td = tempfile.mkdtemp(prefix="gh_repl_")
    try:
        r = subprocess.run(
            [sys.executable, "-u", fp],
            input="/help\n/exit\n", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15, env=env, cwd=td,
        )
        combo = r.stdout + r.stderr
        bad = ("Traceback" in combo) or ("termios.error" in combo)
        return {"name": "repl_eof", "ok": (not bad and r.returncode in (0, None)),
                "detail": f"rc={r.returncode} tb={bad}"}
    except subprocess.TimeoutExpired:
        return {"name": "repl_eof", "ok": False, "detail": "timeout(15s)"}
    except Exception as e:
        return {"name": "repl_eof", "ok": False, "detail": str(e)[:45]}
    finally:
        shutil.rmtree(td, ignore_errors=True)

def check_brain_ro(root):
    bp = os.path.join(root, "state", "p4", "brain.sqlite")
    if not os.path.exists(bp):
        return {"name": "brain_ro", "ok": True, "detail": "fresh clone (no local db)"}
    con = sqlite3.connect(Path(bp).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        tbls = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        leg_t = [t for t in tbls if re.search(r"(?:^|_)(?:g\d+|p\d+|phase\d+)(?:_|$)", t, re.I)]
        sigs = con.execute("SELECT COUNT(*) FROM error_signatures").fetchone()[0]
        hcols = [r[1] for r in con.execute("PRAGMA table_info(howtos)").fetchall()]
        hk = "howto_id" if "howto_id" in hcols else ("id" if "id" in hcols else hcols[0])
        hts = {r[0] for r in con.execute(f"SELECT {hk} FROM howtos").fetchall()}
        bad_ht = 0
        for (hid,) in con.execute("SELECT howto_id FROM error_signatures").fetchall():
            if hid and hid not in hts:
                bad_ht += 1
        ok = (bad_ht == 0 and len(leg_t) == 0)
        return {"name": "brain_ro", "ok": ok,
                "detail": f"sigs={sigs} bad_ht={bad_ht} leg_tbl={len(leg_t)}"}
    finally:
        con.close()

def check_paths(root):
    pat = re.compile(r"(?:/home/tanay|~/Gemini/harness|Gemini/harness)")
    sealed = set()
    for mn in ("core_manifest.json", "engine_manifest.json"):
        mp = os.path.join(root, "config", mn)
        if os.path.exists(mp):
            md = json.load(open(mp, encoding="utf-8"))
            for p, _ in _manifest_items(md):
                sealed.add(p.replace("\\", "/").lstrip("./"))
    unsealed = sg = 0
    for sub in ("lib", "bin"):
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith(".py"):
                continue
            rel = f"{sub}/{fn}"
            txt = open(os.path.join(d, fn), encoding="utf-8", errors="ignore").read()
            n = sum(1 for ln in txt.splitlines() if pat.search(ln))
            if rel in sealed or rel == "bin/gharness.py":
                sg += n
            else:
                unsealed += n
    return {"name": "paths", "ok": unsealed == 0,
            "detail": f"unsealed={unsealed} sealed_g1={sg}"}

def check_tests(root, full=False):
    tdir = os.path.join(root, "tests")
    if not os.path.isdir(tdir):
        return {"name": "tests", "ok": False, "detail": "tests/ missing"}
    if full:
        files = sorted(f for f in os.listdir(tdir) if re.match(r"test_p4_.*\.py$", f))
    else:
        files = [f for f in (
            "test_dag.py", "test_error_sigs.py",
            "test_cycle_exec.py", "test_cycle_ui.py",
            "test_foundation.py", "test_engine.py",
        ) if os.path.exists(os.path.join(tdir, f))]
    env = dict(os.environ, GHARNESS_HOME=root,
               PYTHONPATH=os.path.join(root, "lib") + os.pathsep + root)
    passed = failed = timed = 0
    bad_names = []
    for fn in files:
        try:
            r = subprocess.run(
                ([sys.executable, os.path.join(tdir, fn)] if "TestCase" not in open(os.path.join(tdir, fn), encoding="utf-8", errors="ignore").read() else [sys.executable, "-m", "unittest", "discover", "-s", tdir, "-p", fn]),
                stdin=subprocess.DEVNULL, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=15, env=env, cwd=root,
            )
            if r.returncode == 0:
                passed += 1
            else:
                failed += 1
                nm = fn.replace("test_p4_", "").replace(".py", "")
                bad_names.append(nm)
                err_ls = [x.strip() for x in (r.stderr + "\n" + r.stdout).splitlines() if x.strip()]
                print(f"  [TEST_FAIL] {nm} rc={r.returncode}: {(err_ls[-1] if err_ls else '')[:120]}")
        except subprocess.TimeoutExpired:
            timed += 1
            bad_names.append(fn.replace("test_p4_", "").replace(".py", "") + ":TO")
    det = f"pass={passed} fail={failed} to={timed}"
    if bad_names:
        det += " [" + ",".join(bad_names[:6]) + "]"
    return {"name": "tests", "ok": (failed == 0 and timed == 0 and passed > 0), "detail": det}

def main():
    ap = argparse.ArgumentParser(description="Non-interactive GemmaHarnessBeta harness")
    ap.add_argument("--root", default="", help="Override GHARNESS_HOME")
    ap.add_argument("--full", action="store_true", help="Run all test_p4_*.py")
    ap.add_argument("--fast", action="store_true", help="Run core non-interactive checks")
    ap.add_argument("--skip-repl", action="store_true", help="Skip REPL EOF pipe check")
    ap.add_argument("--skip-tests", action="store_true", help="Skip unit tests")
    ap.add_argument("--only", default="", help="Comma-separated check names")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = ap.parse_args()
    root = os.path.abspath(args.root) if args.root else beta_root()
    t0 = time.monotonic()
    results = [
        check_cli_help(root),
        check_seals(root),
        check_demo_x2(root),
        check_batch_pipe(root),
        check_brain_ro(root),
        check_paths(root),
    ]
    if not args.skip_tests and (not args.only or "tests" in args.only):
        results.append(check_tests(root, full=args.full))
    if not args.skip_repl:
        results.insert(4, check_repl_eof(root))
    if args.skip_tests:
        results = [r for r in results if r["name"] != "tests"]
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        results = [r for r in results if r["name"] in want]
    dur = round(time.monotonic() - t0, 2)
    passed = sum(1 for r in results if r["ok"])
    total = len(results)
    if args.json:
        print(json.dumps({"root": root, "passed": passed, "total": total,
                          "dur_s": dur, "checks": results}, indent=2))
    else:
        print(f"== GH BETA NON-INTERACTIVE HARNESS ({dur}s) ==")
        for r in results:
            tag = "PASS" if r["ok"] else "FAIL"
            print(f"[{tag}] {r['name']:<10} {r['detail'][:38]}")
        print(f"SUMMARY: {passed}/{total} checks passed")
    sys.exit(0 if passed == total else 1)

if __name__ == "__main__":
    main()
