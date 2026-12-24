"""Two-axis read-only self-model: 25 v2 modules, 3 seed SHA-12 locks & false_pos_untested."""
import importlib
from datetime import datetime, timezone
import brain_db as db, test_coverage as tc, engine_config as cfg

MODS = (
 "engine_config","brain_ddl","brain_seeds","brain_db","repo_graph","nl_parser",
 "thinking_center","cycle_runtime","kb_taxonomy","kb_howtos","knowledge_kb",
 "gap_analyzer","error_sigs","error_seeds","error_diagnoser","error_hints","grammar",
 "cycle_exec","dag","cycle_engine","self_model","approval_queue",
 "brain_bridge","payload_guard","diff_exec","feedback_loop","suite_runner","pipeline","stage","readiness_audit","test_coverage","coverage_planner",
)
TBLS = ("intents","lexicon","action_knowledge","playbooks","repo_files","repo_symbols",
 "thoughts","impasse_log","capability_gaps","feedback","cycle_runs","cycle_steps",
 "subjects","topics","howtos","error_signatures","coding_patterns","approval_queue")
SHAS = ("brain_seeds_sha12","kb_sha12","error_kb_sha12")

def _ts(s):
 try: return datetime.fromisoformat(str(s).replace("Z","+00:00")).astimezone(timezone.utc).timestamp()
 except Exception: return 0.0

def build_self_model(root=None, guard_cache=None):
 rp=cfg.repo_root(root); g=guard_cache if guard_cache is not None else cfg.guard_v1_and_g1(rp)
 subs={}
 for m in MODS:
  try: importlib.import_module(m); subs[m]=True
  except Exception: subs[m]=False
 subs["v1_seal"],subs["frozen_g1"]=bool(g.get("v1_ok")),bool(g.get("g1_ok"))
 miss_t,rf,lpb,oimp=[],[],[],[]; pht=pg=hg=pa=0; chk,tcm,msha="missing_db",{t:-1 for t in TBLS},list(SHAS)
 if cfg.brain_db_path(rp).is_file():
  with db.connect(rp) as c:
   n=lambda s:int(c.execute(s).fetchone()[0]); q=lambda s:[dict(r) for r in c.execute(s).fetchall()]
   chk=c.execute("PRAGMA quick_check").fetchone()[0]
   ex={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
   for t in TBLS:
    if t in ex: tcm[t]=n(f"SELECT COUNT(*) FROM {t}")
    else: miss_t.append(t)
   if "repo_files" in ex: rf=q("SELECT rel_path,syntax_ok,updated_at FROM repo_files")
   if "playbooks" in ex: lpb=q("SELECT playbook_id,prior_conf,runs_ok,runs_fail FROM playbooks WHERE prior_conf<0.65 OR runs_fail>runs_ok")
   if "impasse_log" in ex: oimp=q("SELECT signature,error_class,recurrence_count,proposed_system FROM impasse_log WHERE status='open' ORDER BY recurrence_count DESC LIMIT 10")
   if "howtos" in ex: pht=n("SELECT COUNT(*) FROM howtos WHERE status='proposed'")
   if "capability_gaps" in ex:
    pg=n("SELECT COUNT(*) FROM capability_gaps WHERE status='proposed'")
    hg=n("SELECT COUNT(*) FROM capability_gaps WHERE status='proposed' AND severity IN ('high','critical')")
   if "approval_queue" in ex: pa=n("SELECT COUNT(*) FROM approval_queue WHERE status='pending'")
   if "meta" in ex:
    hv={r[0] for r in c.execute("SELECT key FROM meta ").fetchall()}
    msha=[k for k in SHAS if k not in hv]
 else: miss_t=list(TBLS)
 fp_cnt=len(tc.reconcile_untested_gaps(rp,apply=False).get("false_positives",[]))
 st,midx,bsyn=[],[],[]
 for r in rf:
  fp=rp/r["rel_path"]
  if not fp.is_file(): midx.append(r["rel_path"])
  elif fp.stat().st_mtime>_ts(r["updated_at"])+2.0: st.append(r["rel_path"])
  if not r["syntax_ok"]: bsyn.append(r["rel_path"])
 unidx=sorted({f"{s}/{f.name}" for s in ("bin","lib","tests") if (rp/s).is_dir() for f in (rp/s).glob("*.py")}-{r["rel_path"] for r in rf})
 B,R="brain_health","repo_coverage"; ax,deds={B:1.0,R:1.0},[]
 ms=sum(1 for k,v in subs.items() if not v and k not in ("v1_seal","frozen_g1"))
 for nm,cd,rs,am in (
  (B,not g.get("ok"),"v1_seal_or_frozen_g1_failed",0.35),(B,chk!="ok",f"sqlite_quick_check={chk}",0.30),
  (B,miss_t,f"missing_tables={len(miss_t)}",min(0.25,0.04*len(miss_t))),(B,ms,f"missing_subsystems={ms}",min(0.25,0.05*ms)),
  (B,bsyn,f"syntax_errors={len(bsyn)}",min(0.25,0.08*len(bsyn))),(B,unidx,f"unindexed_py={len(unidx)}",min(0.15,0.02*len(unidx))),
  (B,st,f"stale_repo_files={len(st)}",min(0.10,0.01*len(st))),(B,oimp,f"open_impasses={len(oimp)}",min(0.15,0.03*len(oimp))),
  (B,lpb,f"low_conf_playbooks={len(lpb)}",min(0.10,0.02*len(lpb))),(R,hg,f"high_sev_gaps={hg}",min(0.40,0.05*hg)),
  (R,pg>hg,f"other_proposed_gaps={pg-hg}",min(0.20,0.005*(pg-hg))),(R,pa,f"pending_approvals={pa}",min(0.10,0.02*pa)),
  (R,msha,f"missing_seed_sha={','.join(msha)}",0.05*len(msha)),
 ):
  if cd: ax[nm]=max(0.0,ax[nm]-am); deds.append({"axis":nm,"reason":rs,"amount":round(am,3)})
 bh,rc=round(ax[B],3),round(ax[R],3)
 return {"engine":cfg.ENGINE_ID,"sqlite_integrity":chk,"subsystems":subs,"table_counts":tcm,"missing_tables":miss_t,
  "missing_seed_shas":msha,"false_pos_untested":fp_cnt,"stale_files":st[:15],"missing_indexed":midx[:15],
  "unindexed_modules":unidx[:20],"bad_syntax":bsyn[:10],"low_conf_playbooks":lpb,"open_impasses":oimp,
  "pending_approvals":{"proposed_howtos":pht,"proposed_gaps":pg,"high_sev_gaps":hg,"approval_queue":pa},
  B:bh,R:rc,"readiness_score":bh,"deductions":deds}

def render_self_model(rep):
 ok=sum(1 for v in rep["subsystems"].values() if v); pa=rep["pending_approvals"]
 return "\n".join([
  f"SELF_MODEL brain_health={rep['brain_health']:.2f} repo_coverage={rep['repo_coverage']:.2f} db={rep['sqlite_integrity']}",
  f"  subsystems={ok}/{len(rep['subsystems'])} miss_sha={len(rep['missing_seed_shas'])} false_pos_untested={rep['false_pos_untested']} missing_t={len(rep['missing_tables'])}",
  f"  unindexed={len(rep['unindexed_modules'])} stale={len(rep['stale_files'])} high_gaps={pa.get('high_sev_gaps',0)} tot_gaps={pa.get('proposed_gaps',0)} pending_app={pa.get('approval_queue',0)}",
 ]+[f"  [{d['axis']}] -{d['amount']:.2f}: {d['reason']}" for d in rep["deductions"][:6]])
