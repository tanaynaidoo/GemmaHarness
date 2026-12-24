import json
import os
import re
import urllib.error
import urllib.request
from typing import Dict, Optional

from notes_store import read_note, write_note
from file_writer import FILE_WRITE_RE, write_sandbox_file
from token_cache import get_cached, set_cached
from token_tracker import log_token_event

DEFAULT_MODEL = "gemini-2.5-flash"
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
ENV_CANDIDATES = [
    os.path.expanduser("~/.config/gemini/harness.env"),
    os.path.expanduser("~/.env"),
    os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.env'),
    os.path.join(os.getcwd(), ".env"),
]
NOTE_CMD_RE = re.compile(r"\[\[NOTE:(READ|WRITE):([^\]]+)\]\]")


def _load_key_from_files() -> Optional[str]:
    for path in ENV_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    if s.startswith("export "):
                        s = s[7:].strip()
                    for prefix in ("GEMINI_API_KEY=", "GOOGLE_API_KEY=", "API_KEY="):
                        if s.startswith(prefix):
                            val = s[len(prefix):].strip().strip('"').strip("'").strip()
                            if val and not val.startswith("YOUR_") and len(val) >= 20:
                                return val
        except OSError:
            continue
    return None


def get_gemini_api_key() -> Optional[str]:
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = (os.environ.get(name) or "").strip().strip('"').strip("'")
        if val and not val.startswith("YOUR_") and len(val) >= 20:
            return val
    return _load_key_from_files()


def build_system_instruction(index_json_compact: str) -> str:
    return (
        "You are GemmaHarness. Reply concisely in plain natural language.\n"
        "Be honest about exact capabilities: do not claim you cannot write notes or save state "
        "when the harness stores notes, observations, and chats locally per instance, and do not "
        "claim unverified shell/hardware actions outside what the harness provides.\n"
        "Inputs arrive as compact JSON; do not echo raw JSON back unless requested.\n"
        "External disk notes index: " + index_json_compact + "\n"
        "To read a note: [[NOTE:READ:key]]. To save a note: [[NOTE:WRITE:key|Title|Body]].\n"
        "To write a sandbox file: [[FILE:WRITE:filename.txt|content]]."
    )


def _http_generate(api_key: str, model: str, sys_inst: str, user_text: str, timeout: int = 35) -> Dict:
    url = f"{API_BASE}/{model}:generateContent?key={api_key}"
    body = {
        "systemInstruction": {"parts": [{"text": sys_inst}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw)
            cands = parsed.get("candidates", [])
            parts = cands[0].get("content", {}).get("parts", []) if cands else []
            out_text = "".join(pt.get("text", "") for pt in parts if isinstance(pt, dict))
            usage = parsed.get("usageMetadata", {})
            return {"ok": True, "mode": "live_gemini", "model": model, "text": out_text, "usage": usage}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")[:350]
        return {"ok": False, "mode": "http_error", "model": model, "code": e.code, "text": f"HTTP {e.code}: {err_body}"}
    except Exception as e:
        return {"ok": False, "mode": "error", "model": model, "text": f"Request error: {e}"}


def build_lean_system_instruction(index_json_compact: str = "", lean_mode: bool = True) -> str:
    if lean_mode:
        idx_brief = (index_json_compact or "")[:60]
        return (
            "Reply directly in plain natural language. Never output raw JSON or quote {\"op\":...}. "
            "Use short session context if given. Notes/files: [[NOTE:READ:k]], [[NOTE:WRITE:k|T|B]], [[FILE:WRITE:f|c]]. "
            "Idx:" + idx_brief
        )
    return build_system_instruction(index_json_compact)


def call_gemini(
    compact_json_prompt: str,
    index_json_compact: str,
    model: str = DEFAULT_MODEL,
    timeout: int = 35,
    dry_run_if_missing_key: bool = True,
    max_note_hops: int = 2,
    use_cache: bool = False,
    raw_in_chars: int = 0,
) -> Dict:
    _p_txt = (compact_json_prompt or "").strip()
    _needs_full_ctx = any(k in _p_txt.lower() for k in ("[[note:", "[[file:", "disk note", "notes index")) or len(_p_txt) > 420
    if not _needs_full_ctx and "build_lean_system_instruction" in globals():
        sys_inst = build_lean_system_instruction(index_json_compact, lean_mode=True)
    else:
        sys_inst = build_system_instruction(index_json_compact)
    raw_len = raw_in_chars if raw_in_chars > 0 else len(compact_json_prompt)

    try:
        _force_off = (os.environ.get("GEMMA_OFFLINE_ONLY") == "1") or (os.environ.get("HARNESS_OFFLINE") == "1")
        _disc = False
        _hgui_mod = None
        try:
            import harness_group_ui as _hgui_mod
            _disc = bool(_hgui_mod.is_api_disconnected())
        except Exception:
            _hgui_mod = None
        if _force_off or _disc:
            _raw_q = _p_txt
            if _p_txt.startswith("{"):
                try:
                    _parsed_q = json.loads(_p_txt)
                    if isinstance(_parsed_q, dict):
                        _raw_q = str(_parsed_q.get("q") or _parsed_q.get("prompt") or _parsed_q.get("text") or _p_txt)
                except Exception:
                    pass
            if _hgui_mod is not None and hasattr(_hgui_mod, "evaluate_offline_item"):
                _off_msg = _hgui_mod.evaluate_offline_item(_raw_q)
            else:
                _off_msg = f"[OFFLINE-HONEST] Offline mode active (api_tokens=0): {_raw_q[:80]}"
            log_token_event("offline_local", model, raw_len, len(compact_json_prompt), len(sys_inst), len(_off_msg), 0, {})
            return {"ok": True, "mode": "offline_local", "model": model, "text": _off_msg, "usage": {}}
        if use_cache:
            cached = get_cached("gemini_resp", f"{model}|{index_json_compact}|{compact_json_prompt}")
            if isinstance(cached, dict) and cached.get("ok"):
                out = dict(cached)
                out["mode"] = "cached"
                log_token_event("cached", model, raw_len, len(compact_json_prompt), len(sys_inst), len(out.get("text", "")), 0, {})
                return out

        api_key = get_gemini_api_key()
        if not api_key:
            msg = "[dry-run: GEMINI_API_KEY not set] Ready with compact JSON + disk notes index."
            log_token_event("dry_run_no_key", model, raw_len, len(compact_json_prompt), len(sys_inst), len(msg), 0, {})
            return {"ok": True, "mode": "dry_run_no_key", "model": model, "text": msg}

        current_input = compact_json_prompt
        total_usage: Dict[str, int] = {}
        hops_used = 0
        last_res: Dict = {}

        for _ in range(max_note_hops + 1):
            res = _http_generate(api_key, model, sys_inst, current_input, timeout=timeout)
            last_res = res
            if not res.get("ok"):
                log_token_event(res.get("mode", "error"), model, raw_len, len(current_input), len(sys_inst), len(res.get("text", "")), hops_used, {})
                return res

            for k, v in (res.get("usage") or {}).items():
                if isinstance(v, int):
                    total_usage[k] = total_usage.get(k, 0) + v

            text = res.get("text", "")

            f_matches = list(FILE_WRITE_RE.finditer(text))
            file_results = []
            for fm in f_matches:
                rel_p, f_body = fm.group(1), fm.group(2)
                try:
                    file_results.append(write_sandbox_file(rel_p, f_body))
                except Exception as fe:
                    file_results.append({"ok": False, "error": str(fe)})
            if f_matches:
                text = FILE_WRITE_RE.sub("", text).strip()

            n_matches = list(NOTE_CMD_RE.finditer(text))
            if not n_matches:
                res["text"] = text
                if total_usage:
                    res["usage"] = total_usage
                log_token_event("live_gemini", model, raw_len, len(compact_json_prompt), len(sys_inst), len(text), hops_used, total_usage)
                if use_cache and text:
                    set_cached("gemini_resp", f"{model}|{index_json_compact}|{compact_json_prompt}", res)
                return res

            hops_used += 1
            note_results = []
            for m in n_matches:
                action, spec = m.group(1), m.group(2)
                if action == "READ":
                    key = spec.strip()
                    content = read_note(key)
                    note_results.append({"read": key, "found": content is not None, "body": (content or "")[:1200]})
                elif action == "WRITE":
                    parts = spec.split("|", 2)
                    key = parts[0].strip() if len(parts) >= 1 else "note"
                    title = parts[1].strip() if len(parts) >= 2 and parts[1].strip() else key
                    body = parts[2].strip() if len(parts) >= 3 else ""
                    entry = write_note(key, title, body, tags=["model_note"])
                    note_results.append({"wrote": entry["key"], "path": entry["path"]})

            clean_partial = NOTE_CMD_RE.sub("", text).strip()
            current_input = json.dumps(
                {"op": "note_ctx", "partial": clean_partial, "notes": note_results, "files": file_results},
                separators=(",", ":"),
                ensure_ascii=False,
            )

        last_res["text"] = NOTE_CMD_RE.sub("", last_res.get("text", "")).strip()
        if total_usage:
            last_res["usage"] = total_usage
        log_token_event("live_gemini", model, raw_len, len(compact_json_prompt), len(sys_inst), len(last_res.get("text", "")), hops_used, total_usage)
        return last_res
    except Exception as e:
        log_token_event("client_exception", model, raw_len, len(compact_json_prompt), len(sys_inst), 0, 0, {})
        return {"ok": False, "mode": "exception", "model": model, "text": f"Harness client recovered from error: {e}"}


