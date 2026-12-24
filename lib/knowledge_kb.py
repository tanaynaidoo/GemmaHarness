"""GemmaHarness v2 KB: SHA-12 versioned seed refresh + field-weighted IDF retrieval."""
import hashlib, json, math, re
import brain_db as db, kb_howtos as kbh, kb_taxonomy as kbt, engine_config as cfg

KB_DDL = (
 "CREATE TABLE IF NOT EXISTS subjects(subject_id TEXT PRIMARY KEY,title TEXT NOT NULL,domain TEXT NOT NULL,description TEXT NOT NULL,priority INT NOT NULL DEFAULT 50);"
 "CREATE TABLE IF NOT EXISTS topics(topic_id TEXT PRIMARY KEY,subject_id TEXT NOT NULL,title TEXT NOT NULL,summary TEXT NOT NULL,keywords_json TEXT NOT NULL,gotchas_json TEXT NOT NULL,FOREIGN KEY(subject_id) REFERENCES subjects(subject_id));"
 "CREATE TABLE IF NOT EXISTS howtos(howto_id TEXT PRIMARY KEY,topic_id TEXT NOT NULL,subject_id TEXT NOT NULL,title TEXT NOT NULL,when_to_use TEXT NOT NULL,steps_json TEXT NOT NULL,verify_cmd TEXT NOT NULL,pitfalls_json TEXT NOT NULL,risk_level TEXT NOT NULL,confidence REAL NOT NULL DEFAULT 0.85,status TEXT NOT NULL DEFAULT 'active',uses INT NOT NULL DEFAULT 0,FOREIGN KEY(topic_id) REFERENCES topics(topic_id),FOREIGN KEY(subject_id) REFERENCES subjects(subject_id));"
)
_SHA = hashlib.sha256(json.dumps([kbt.SUBJECTS,kbt.TOPICS,kbh.HOWTOS],sort_keys=True,separators=(",",":")).encode()).hexdigest()[:12]
def kb_sha12(): return _SHA
def _fresh(rp):
 if not cfg.brain_db_path(rp).is_file(): return False
 try:
  with db.connect(rp) as c: r=c.execute("SELECT value FROM meta WHERE key='kb_sha12'").fetchone()
  return bool(r and r[0]==_SHA)
 except Exception: return False
def ensure_kb(root=None):
 rp=cfg.repo_root(root)
 if _fresh(rp): return False
 init_kb(rp,force=True); return True
def init_kb(root=None,force=False):
 rp=cfg.repo_root(root); ref=False
 if force or not _fresh(rp):
  db.ensure_db(rp); now=db.utc_now()
  with db.connect(rp) as c:
   c.executescript(KB_DDL)
   for s in kbt.SUBJECTS: db._up(c,"subjects","subject_id",("title","domain","description","priority"),s)
   for t in kbt.TOPICS: db._up(c,"topics","topic_id",("subject_id","title","summary","keywords_json","gotchas_json"),(t[0],t[1],t[2],t[3],json.dumps(t[4]),json.dumps(t[5])))
   for h in kbh.HOWTOS: db._up(c,"howtos","howto_id",("topic_id","subject_id","title","when_to_use","steps_json","verify_cmd","pitfalls_json","risk_level","confidence"),(h[0],h[1],h[2],h[3],h[4],json.dumps(h[5]),h[6],json.dumps(h[7]),h[8],h[9]),"'active',0")
   c.execute("INSERT OR REPLACE INTO meta VALUES ('kb_sha12',?,?)",(_SHA,now))
  ref=True
 st=kb_stats(rp); st["refreshed"]=ref; st["kb_sha12"]=_SHA; return st
def kb_stats(root=None):
 with db.connect(cfg.repo_root(root)) as c:
  n=lambda s:int(c.execute(s).fetchone()[0])
  return {"subjects":n("SELECT COUNT(*) FROM subjects"),"topics":n("SELECT COUNT(*) FROM topics"),"howtos":n("SELECT COUNT(*) FROM howtos"),"proposed_howtos":n("SELECT COUNT(*) FROM howtos WHERE status='proposed'")}
def _score(toks,idf,fields):
 sc,hs=0.0,[]
 for fn,ft,w in fields:
  low=ft.lower()
  for tk in set(toks):
   if tk in low: sc+=w*idf.get(tk,1.0); hs.append(f"{tk}@{fn}")
 return round(sc,2),sorted(set(hs))
def lookup_knowledge(query,root=None,limit=4):
 rp=cfg.repo_root(root); ensure_kb(rp)
 toks=[t for t in re.findall(r"[a-z0-9_]+",str(query or "").lower()) if len(t)>=2]
 with db.connect(rp) as c:
  subs=int(c.execute("SELECT COUNT(*) FROM subjects").fetchone()[0])
  tops=[dict(r) for r in c.execute("SELECT * FROM topics").fetchall()]
  hts=[dict(r) for r in c.execute("SELECT * FROM howtos WHERE status='active'").fetchall()]
 docs=[f"{h['title']} {h['when_to_use']} {h['topic_id']} {h['subject_id']} {h['steps_json']}".lower() for h in hts]+[f"{t['title']} {t['summary']} {t['topic_id']} {t['keywords_json']}".lower() for t in tops]
 n=max(1,len(docs))
 idf={tk:round(math.log((n+1.0)/(sum(1 for d in docs if tk in d)+0.5))+0.5,3) for tk in set(toks)}
 rh=[]
 for h in hts:
  sc,hs=_score(toks,idf,[("title",h["title"],4.0),("id",f"{h['howto_id']} {h['topic_id']}",3.0),("when",h["when_to_use"],2.2),("steps",h["steps_json"],1.0),("subj",h["subject_id"],0.6)])
  if sc>0: rh.append({"howto_id":h["howto_id"],"title":h["title"],"subject":h["subject_id"],"score":sc,"hits":hs[:5],"steps":json.loads(h["steps_json"]),"pitfalls":json.loads(h["pitfalls_json"]),"verify":h["verify_cmd"],"risk":h["risk_level"]})
 rt=[]
 for t in tops:
  sc,hs=_score(toks,idf,[("title",t["title"],4.0),("kw",t["keywords_json"],2.8),("id",t["topic_id"],2.5),("sum",t["summary"],1.6),("subj",t["subject_id"],0.5)])
  if sc>0: rt.append({"topic_id":t["topic_id"],"subject":t["subject_id"],"title":t["title"],"score":sc,"hits":hs[:5],"gotchas":json.loads(t["gotchas_json"])})
 rh.sort(key=lambda x:(-x["score"],x["howto_id"])); rt.sort(key=lambda x:(-x["score"],x["topic_id"]))
 return {"engine":cfg.ENGINE_ID,"kb_version":"2.0","kb_sha12":_SHA,"query":query,"tokens":toks,"howtos":rh[:limit],"topics":rt[:limit],"subjects":subs}
def propose_howto(howto_id,topic_id,subject_id,title,when_to_use,steps,verify_cmd,root=None):
 rp=cfg.repo_root(root); ensure_kb(rp)
 with db.connect(rp) as c:
  c.execute("INSERT OR REPLACE INTO howtos VALUES (?,?,?,?,?,?,?,?,?,0.65,'proposed',0)",(howto_id,topic_id,subject_id,title,when_to_use,json.dumps(steps),verify_cmd,"[]","low"))
 return {"ok":True,"howto_id":howto_id,"status":"proposed"}
