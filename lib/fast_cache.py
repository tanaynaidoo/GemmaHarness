#!/usr/bin/env python3
"""Mtime+size keyed AST and symbol cache for Phase 2 repo health checks."""
import ast, os

_AST_CACHE = {}
_SYM_CACHE = {}

def clear_caches(path=None):
    if path is None:
        _AST_CACHE.clear()
        _SYM_CACHE.clear()
    else:
        ap = os.path.abspath(path)
        _AST_CACHE.pop(ap, None)
        _SYM_CACHE.pop(ap, None)

def cached_repo_scan(files, lint_undef=False, lint_fn=None):
    ast_errs = []
    undef_map = {}
    hits = 0
    misses = 0
    for p in files:
        ap = os.path.abspath(p)
        try:
            st = os.stat(ap)
            key = (st.st_mtime_ns, st.st_size)
        except OSError as e:
            ast_errs.append(f"{os.path.basename(ap)}:{e}")
            continue
        ent = _AST_CACHE.get(ap)
        if ent and ent[0] == key[0] and ent[1] == key[1]:
            ok, err = ent[2], ent[3]
            hits += 1
        else:
            misses += 1
            try:
                with open(ap, "r", encoding="utf-8", errors="replace") as f:
                    src = f.read()
                ast.parse(src, filename=ap)
                ok, err = True, ""
            except SyntaxError as se:
                ok, err = False, f"{os.path.basename(ap)}:{se.lineno}:{se.msg}"
            _AST_CACHE[ap] = (key[0], key[1], ok, err)
        if not ok:
            ast_errs.append(err)
        if lint_undef and callable(lint_fn):
            sent = _SYM_CACHE.get(ap)
            if sent and sent[0] == key[0] and sent[1] == key[1]:
                u = sent[2]
            else:
                with open(ap, "r", encoding="utf-8", errors="replace") as f:
                    u = list(lint_fn(f.read(), ap))
                _SYM_CACHE[ap] = (key[0], key[1], u)
            if u:
                undef_map[ap] = u
    return {"ast_errors": ast_errs, "undef_map": undef_map, "hits": hits, "misses": misses}
