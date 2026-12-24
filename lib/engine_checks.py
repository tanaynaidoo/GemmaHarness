"""Read-only checks with human-readable summaries for Cycle V2 UI."""
import ast,hashlib,inspect,json,pathlib,sqlite3,sys,time
def _sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def _ent(d):
    if not isinstance(d,dict):return {}
    for k in("files","modules","hashes","entries"):
        v=d.get(k)
        if isinstance(v,dict):
            o={str(a):(b if isinstance(b,str) else b["sha256"]) for a,b in v.items() if isinstance(b,str) or isinstance(b,dict) and isinstance(b.get("sha256"),str)}
            if o:return o
        if isinstance(v,list):
            o={str(i.get("path") or i.get("rel") or i.get("file")):str(i.get("sha256") or i.get("sha")) for i in v if isinstance(i,dict) and (i.get("path") or i.get("rel") or i.get("file")) and (i.get("sha256") or i.get("sha"))}
            if o:return o
    return {str(a):b for a,b in d.items() if isinstance(b,str) and len(b)>=12 and("/" in a or a.endswith(".py"))}
def _check_manifest(root,rel):
    p=root/rel
    if not p.is_file():return False,"missing",{}
    try:e=_ent(json.loads(p.read_text("utf-8")))
    except Exception as x:return False,f"json:{type(x).__name__}",{}
    if not e:return False,"empty",{}
    ok=sum(1 for f,s in e.items() if (root/f).is_file() and((a:=_sha(root/f)).startswith(s) or s.startswith(a[:12])))
    return ok==len(e),f"{ok}/{len(e)} intact",{"ok":ok,"total":len(e)}
def _q(dbp,fn):
    if not dbp.is_file():return False,"missing",{}
    c=sqlite3.connect(f"file:{dbp}?mode=ro",uri=True,timeout=5.0)
    try:return fn(c)
    except Exception as x:return False,type(x).__name__,{}
    finally:c.close()
def _tbls(c):return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
def _check_ast_glob(root,pat):
    fs=sorted((root/"lib").glob(pat)) if (root/"lib").is_dir() else []
    if not fs:return False,"0 files",{"files":0,"bad":0}
    bad=0
    for fp in fs:
        try:ast.parse(fp.read_text("utf-8"),str(fp))
        except Exception:bad+=1
    return bad==0,(f"{bad} bad/{len(fs)}" if bad else f"{len(fs)} files ok"),{"files":len(fs),"bad":bad}
def _gaps(c):
    if "capability_gaps" not in _tbls(c):return False,"no table",{}
    cs={r[1] for r in c.execute("PRAGMA table_info(capability_gaps)")}
    sc="severity" if "severity" in cs else None;st="status" if "status" in cs else None
    kc="kind" if "kind" in cs else("category" if "category" in cs else None)
    hi=med=u=0
    if sc:
        w=("WHERE "+st+"='proposed'") if st else ""
        for s,n in c.execute(f"SELECT {sc},COUNT(*) FROM capability_gaps {w} GROUP BY {sc}"):
            sl=str(s or "").lower();hi+=int(n) if sl=="high" else 0;med+=int(n) if sl=="medium" else 0
    if kc:
        w2=("AND "+st+"='proposed'") if st else ""
        r=c.execute(f"SELECT COUNT(*) FROM capability_gaps WHERE lower({kc})='untested' {w2}").fetchone()
        u=int(r[0]) if r else 0
    return True,f"{hi} hi, {med} med, {u} unt",{"hi":hi,"med":med,"untested":u}
def _reg(c):
    ts=_tbls(c)
    ca=c.execute("SELECT COUNT(*) FROM db_catalog").fetchone()[0] if "db_catalog" in ts else -1
    tg=c.execute("SELECT COUNT(*) FROM db_tags").fetchone()[0] if "db_tags" in ts else -1
    return ca>=0 and tg>=0,f"{ca} cat, {tg} tags",{"cat":ca,"tags":tg}
def _rep(c):
    ts=_tbls(c);tb="reports" if "reports" in ts else next(iter(sorted(ts)),None)
    if not tb:return False,"empty",{}
    n=int(c.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0])
    return True,f"{n} stored runs",{"rows":n}
def _ui_ast(root):
    rs=("lib/ui_boxes.py","lib/engine_checks.py","lib/cycle_engine_ui.py","tests/test_cycle_ui.py");ok=0
    for r in rs:
        try:ast.parse((root/r).read_text("utf-8"),r);ok+=1
        except Exception:pass
    return ok==4,f"{ok}/4 AST ok",{"ok":ok,"total":4}
def _dry(root):
    ld=str(root/"lib")
    if ld not in sys.path:sys.path.insert(0,ld)
    try:
        import cycle_runtime as m
        ps=inspect.signature(m.run_cycle).parameters
        res=m.run_cycle(**{k:v for k,v in(("mode","instructed"),("goal","v2 ui dry-run"),("apply",False),("root",root)) if k in ps})
        if isinstance(res,dict):
            st=str(res.get("status") or res.get("outcome") or res.get("phase") or "ok")
            lbl="dry-run ok" if "dry" in st else st
            return bool(res.get("ok",st not in("failed","error"))),lbl,{"status":st}
        return True,str(res)[:16],{"status":str(res)[:16]}
    except Exception as x:return False,f"err:{type(x).__name__}",{"err":type(x).__name__}
def _st(i,n,fn):
    t0=time.perf_counter();ok,d,meta=fn();return {"id":i,"name":n,"ok":bool(ok),"detail":str(d),"meta":meta,"elapsed":time.perf_counter()-t0}
def run_groups(root):
    p4=root/"state"/"p4"
    sp=[("1","Core Seals",[("1.1","v1",lambda:_check_manifest(root,"config/core_manifest.json")),("1.2","p4",lambda:_check_manifest(root,"config/engine_manifest.json")),("1.3","brain.db",lambda:_q(p4/"brain.sqlite",lambda c:((v:=str(c.execute("PRAGMA integrity_check").fetchone()[0]))=="ok",v,{"integrity":v}))),("1.4","p4 AST",lambda:_check_ast_glob(root,"p4_*.py"))]),("2","DB & Gaps",[("2.1","DBs",lambda:_q(p4/"db_registry.sqlite",_reg)),("2.2","Gaps",lambda:_q(p4/"brain.sqlite",_gaps))]),("3","Dry-Run",[("3.1","Reports",lambda:_q(p4/"reports.sqlite",_rep)),("3.2","UI",lambda:_ui_ast(root)),("3.3","Cycle v2",lambda:_dry(root))])]
    return [{"id":g,"title":t,"status":"complete" if all(x["ok"] for x in s) else "failed","ok":all(x["ok"] for x in s),"elapsed":sum(x["elapsed"] for x in s),"stages":s} for g,t,it in sp for s in[[_st(a,b,c) for a,b,c in it]]]
