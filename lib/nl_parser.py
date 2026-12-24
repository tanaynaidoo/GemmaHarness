"""Parsing Local LLM v1.2."""
from __future__ import annotations
import difflib, json, re
from pathlib import Path
from typing import Any
import brain_db as db, engine_config as cfg

STOP = {"a","an","the","to","of","in","on","for","and","or","is","are","be","with","from","that","this","please","can","you","we","our","my","it"}
CPATS = [
    ("forbid_g1", ("without touching g1","no g1","don't touch g1","do not touch g1","protect g1","keep g1")),
    ("forbid_v1", ("without touching v1","don't touch v1","do not touch v1","keep v1","frozen v1","protect v1")),
    ("read_only", ("read only","read-only","don't modify","do not edit","without editing","no edits","without modifying")),
    ("with_tests", ("with tests","add tests","unit test","verify")),
    ("offline", ("offline","no llm","no api","local only")),
    ("skip_tests", ("skip tests","without tests","no tests")),
]

def teach_phrase(term: str, intent: str, weight: float = 2.2, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); db.init_db(rp); t, it = term.strip().lower(), intent.strip().lower()
    if len(t) < 2: return {"ok": False, "error": "term too short"}
    with db.connect(rp) as con:
        if not con.execute("SELECT 1 FROM intents WHERE intent=?", (it,)).fetchone(): return {"ok": False, "error": f"unknown intent: {it}"}
        con.execute("INSERT OR REPLACE INTO lexicon VALUES (?,?,?,'taught')", (t, it, round(float(weight), 2)))
    return {"ok": True, "term": t, "intent": it, "weight": round(float(weight), 2)}

def _hit_span(low: str, term: str, used: set[tuple[int, int]]) -> bool:
    st = low.find(term)
    if st < 0: return False
    sp = (st, st + len(term))
    if any(a < sp[1] and sp[0] < b for a, b in used): return False
    used.add(sp); return True

def parse_prompt(prompt: str, root: Path | None = None) -> dict[str, Any]:
    rp = cfg.repo_root(root); db.init_db(rp)
    raw = str(prompt or "").strip(); low = raw.lower(); toks = re.findall(r"[a-z0-9_./:-]+", low)
    cons, negs = [], []
    for tag, ps in CPATS:
        for p in ps:
            if p in low:
                cons.append(tag)
                if any(w in p for w in ("don't","do not","without","no ","skip")): negs.append(p)
                break
    with db.connect(rp) as con:
        ints = {r["intent"]: dict(r) for r in con.execute("SELECT * FROM intents").fetchall()}
        lex = sorted([dict(r) for r in con.execute("SELECT term,intent,weight,role FROM lexicon").fetchall()], key=lambda r: (-len(r["term"]), -float(r["weight"])))
        known = [r[0] for r in con.execute("SELECT rel_path FROM repo_files").fetchall()]
    sc = {k: 0.0 for k in ints}; tr, ui, us = [], set(), set()
    lmap = {r["term"]: r for r in lex}; lterms = [r["term"] for r in lex if " " not in r["term"] and len(r["term"]) >= 5]
    for r in lex:
        tm, it, w = r["term"], r["intent"], float(r["weight"])
        ok = False
        for i, tk in enumerate(toks):
            if i not in ui and (tk == tm or (len(tm) >= 5 and tk.startswith(tm) and len(tk) <= len(tm) + 3)):
                ui.add(i); sc[it] = round(sc[it] + w, 3); tr.append({"source": "sqlite.lexicon", "term": tk, "matched": tm, "intent": it, "weight": w, "role": r["role"]}); ok = True; break
        if not ok and " " in tm and _hit_span(low, tm, us):
            sc[it] = round(sc[it] + w, 3); tr.append({"source": "sqlite.lexicon", "term": tm, "matched": tm, "intent": it, "weight": w, "role": "phrase"})
    for i, tk in enumerate(toks):
        if i in ui or len(tk) < 5 or tk in STOP: continue
        cm = difflib.get_close_matches(tk, lterms, n=1, cutoff=0.80)
        if cm:
            r = lmap[cm[0]]; fw = round(float(r["weight"]) * 0.85, 2); ui.add(i); sc[r["intent"]] = round(sc[r["intent"]] + fw, 3)
            tr.append({"source": "sqlite.fuzzy", "term": tk, "matched": r["term"], "intent": r["intent"], "weight": fw, "role": "fuzzy"})
    for it, m in ints.items():
        for tg in json.loads(m["triggers_json"]):
            if " " in tg and _hit_span(low, tg, us):
                sc[it] = round(sc[it] + 2.8, 3); tr.append({"source": "sqlite.intents", "term": tg, "matched": tg, "intent": it, "weight": 2.8, "role": "phrase"})
    rk = sorted(sc.items(), key=lambda x: (-x[1], -int(ints[x[0]]["priority"])))
    top, ts = rk[0]; run, rs = rk[1] if len(rk) > 1 else ("none", 0.0)
    conj = any(c in toks for c in ("and", "then", "plus")); sec = [k for k, v in rk[1:4] if v >= 1.8]
    if ts <= 0: conf, top = 0.18, "explain"
    else:
        conf = min(0.96, round(0.34 + min(0.40, ts * 0.09) + min(0.22, (ts - rs) * 0.08), 3))
        if conj and sec: conf = max(conf, 0.72)
    amb = bool(ts <= 0 or (not conj and rs > 0 and (ts - rs) <= 0.9 and conf < 0.72))
    files = sorted(set(re.findall(r"\b(?:bin|lib|tests|config|state)/[A-Za-z0-9_.-]+\.(?:py|json|md|sqlite)\b", raw)))[:6]
    mods = [x for x in known if len(Path(x).stem) >= 4 and Path(x).stem.lower() in low and x not in files][:6]
    meta = ints[top]; app = bool(meta["requires_approval"]) and ("read_only" not in cons)
    qs = (["Pick goal: gap_audit, review, plan, propose, fix, develop, kb, or db maintain."] if ts <= 0 else ([f"Close match: {top} ({ts}) vs {run} ({rs})."] if amb else []))
    if app and not files and not mods: qs.append(f"{top} edits files - specify target.")
    return {"engine": cfg.ENGINE_ID, "parser_version": "1.2", "raw": raw, "tokens": [t for t in toks if t not in STOP],
            "intent": top, "secondary_intents": sec, "confidence": conf, "scores": {k: v for k, v in rk[:4] if v > 0},
            "ambiguous": amb, "risk_level": meta["default_risk"], "requires_approval": app, "target_files": files,
            "target_modules": mods, "constraints": sorted(set(cons)), "negations": sorted(set(negs)), "clarifying_questions": qs, "match_trace": tr[:20]}
