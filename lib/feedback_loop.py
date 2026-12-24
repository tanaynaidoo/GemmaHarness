"""Feedback & impasse memory loop + approval-queue-backed diff execution."""
from datetime import datetime, timezone
import brain_db as db, diff_exec as dex, engine_config as cfg
def _now(): return datetime.now(timezone.utc).isoformat()
def _cols(c, t): return {r[1] for r in c.execute(f"PRAGMA table_info({t})").fetchall()}
def _ins(c, t, pairs):
 cs = _cols(c, t); row = {k: v for k, v in pairs if k in cs}
 if t == "capability_gaps" and "suggested_build" in cs and not row.get("suggested_build"): row["suggested_build"] = row.get("proposed_fix") or "none"
 if row: ks = list(row); c.execute(f"INSERT INTO {t}({','.join(ks)}) VALUES({','.join('?'*len(ks))})", [row[k] for k in ks])
def record_playbook_outcome(playbook_id, ok, note="", root=None):
 with db.connect(cfg.repo_root(root)) as c:
  r = c.execute("SELECT prior_conf,runs_ok,runs_fail FROM playbooks WHERE playbook_id=?", (playbook_id,)).fetchone()
  if not r: return {"ok": False, "error": "playbook_not_found", "playbook_id": playbook_id}
  oc = float(r[0] if r[0] is not None else 0.5)
  nok, nf = int(r[1] or 0) + (1 if ok else 0), int(r[2] or 0) + (0 if ok else 1)
  emp = (nok + 1.0) / (nok + nf + 2.0)
  nc = round(max(0.15, min(0.99, 0.8 * oc + (0.2 if ok else 0.0))), 4)
  c.execute("UPDATE playbooks SET prior_conf=?,runs_ok=?,runs_fail=? WHERE playbook_id=?", (nc, nok, nf, playbook_id))
  now, s = _now(), str(note)[:300]
  _ins(c, "feedback", (("created_at", now), ("kind", "playbook_outcome"), ("target", str(playbook_id)),
       ("outcome", "ok" if ok else "fail"), ("rating", 1 if ok else -1), ("note", s), ("summary", s)))
 return {"ok": True, "playbook_id": playbook_id, "old_conf": round(oc, 4), "new_conf": nc, "empirical": round(emp, 4), "runs_ok": nok, "runs_fail": nf}
def _promote(c, sig, ec, tgt, rc, ev, ps):
 gc = _cols(c, "capability_gaps")
 if "gap_key" not in gc: return None
 gk, sev, now = f"impasse:{sig}", ("high" if rc >= 3 else "medium"), _now()
 if c.execute("SELECT 1 FROM capability_gaps WHERE gap_key=?", (gk,)).fetchone():
  st, vl = ["severity=?"], [sev]
  if "updated_at" in gc: st.append("updated_at=?"); vl.append(now)
  if "evidence" in gc: st.append("evidence=?"); vl.append(ev[:300])
  c.execute(f"UPDATE capability_gaps SET {','.join(st)} WHERE gap_key=?", vl + [gk]); return gk
 _ins(c, "capability_gaps", (("gap_key", gk), ("subsystem", "impasse"), ("category", "recurring_impasse"),
      ("severity", sev), ("title", f"Recurring impasse: {ec} ({rc}x)"), ("evidence", ev[:300]), ("summary", ev[:300]),
      ("target", str(tgt)), ("proposed_fix", str(ps or "investigate_root_cause")), ("status", "proposed"), ("created_at", now), ("updated_at", now)))
 return gk
def record_impasse(signature, stage, error_class, target, evidence, attempted_playbook="",
                   confidence_after=0.0, proposed_system="", root=None, promote_threshold=2):
 now, ev = _now(), str(evidence or "")[:400]
 with db.connect(cfg.repo_root(root)) as c:
  r = c.execute("SELECT id,recurrence_count FROM impasse_log WHERE signature=? AND status='open' LIMIT 1", (signature,)).fetchone()
  if r:
   rc = int(r[1] or 1) + 1
   c.execute("UPDATE impasse_log SET recurrence_count=?,evidence=?,attempted_playbook=?,confidence_after=?,proposed_system=?,last_seen=? WHERE id=?",
             (rc, ev, attempted_playbook, float(confidence_after), proposed_system, now, r[0]))
  else:
   rc = 1
   c.execute("INSERT INTO impasse_log(signature,stage,error_class,target,evidence,attempted_playbook,confidence_after,proposed_system,recurrence_count,status,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,1,'open',?,?)",
             (signature, stage, error_class, target, ev, attempted_playbook, float(confidence_after), proposed_system, now, now))
  gk = _promote(c, signature, error_class, target, rc, ev, proposed_system) if rc >= int(promote_threshold) else None
 return {"ok": True, "signature": signature, "recurrence_count": rc, "promoted_gap": bool(gk), "gap_key": gk, "escalated_gap": bool(gk)}
def record_cycle_feedback(run_id, status, playbook_id="", signature="", error_class="",
                          target="", evidence="", stage="cycle_exec", root=None):
 st = str(status or "").upper(); ok = st in ("COMMITTED", "PASS", "OK", "PASSED")
 out = {"run_id": run_id, "status": st, "ok": ok, "playbook": None, "impasse": None}
 if playbook_id: out["playbook"] = record_playbook_outcome(playbook_id, ok, note=f"{run_id}:{st}", root=root)
 if not ok:
  sig = signature or f"{error_class or 'cycle_fail'}:{target or run_id}"
  cf = out["playbook"]["new_conf"] if (out["playbook"] and out["playbook"].get("ok")) else 0.0
  out["impasse"] = record_impasse(sig, stage, error_class or st.lower(), target or run_id,
                                  evidence or f"{run_id}:{st}", attempted_playbook=playbook_id, confidence_after=cf, root=root)
 return out
def execute_approved_tx(run_id, approval_id, edits, playbook_id="", gate_fn=None, gate_cmd=None, gate_timeout_s=10, root=None):
 rp = cfg.repo_root(root)
 with db.connect(rp) as c:
  row = c.execute("SELECT run_id,status FROM approval_queue WHERE approval_id=?", (approval_id,)).fetchone()
 if not row or str(row[1]) != "approved" or str(row[0]) != str(run_id):
  why = "missing" if not row else ("run_id_mismatch" if str(row[0]) != str(run_id) else f"status={row[1]}")
  return {"ok": False, "status": "BLOCKED_APPROVAL_QUEUE", "approval_id": approval_id, "run_id": run_id, "reason": why}
 tx = dex.apply_transaction(edits, run_id, approval_granted=True, gate_fn=gate_fn, gate_cmd=gate_cmd, gate_timeout_s=gate_timeout_s, root=rp)
 with db.connect(rp) as c:
  c.execute("UPDATE approval_queue SET status='consumed' WHERE approval_id=? AND status='approved'", (approval_id,))
 err = tx.get("error", "")
 tx["feedback"] = record_cycle_feedback(run_id, tx.get("status", "FAILED"), playbook_id=playbook_id,
  error_class=err.split("=")[0] if err else tx.get("status", ""), target=edits[0]["path"] if edits else run_id,
  evidence=err or f"applied={len(tx.get('applied', []))}", stage="diff_exec", root=rp)
 return tx
def summarize_feedback(root=None):
 with db.connect(cfg.repo_root(root)) as c:
  low = [dict(r) for r in c.execute("SELECT playbook_id,prior_conf,runs_ok,runs_fail FROM playbooks WHERE prior_conf<0.65 OR runs_fail>runs_ok ORDER BY prior_conf ASC").fetchall()]
  imp = [dict(r) for r in c.execute("SELECT signature,error_class,recurrence_count,target FROM impasse_log WHERE status='open' ORDER BY recurrence_count DESC LIMIT 8").fetchall()]
  pg = c.execute("SELECT COUNT(*) FROM capability_gaps WHERE gap_key LIKE 'impasse:%' AND status='proposed'").fetchone()[0]
 return {"low_conf_playbooks": low, "open_impasses": imp, "promoted_impasse_gaps": int(pg)}
