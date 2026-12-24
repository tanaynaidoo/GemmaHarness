import hashlib
import json
import os
import re
import time
from typing import Any, Dict, Tuple

ANSI_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]|\x1B\][^\x07]*(\x07|\x1B\\)")
CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
FILLER_RE = re.compile(r"\b(please|kindly|basically|actually|just|like|you know|in order to)\b", re.IGNORECASE)

SANDBOX_BATCH_DIR = os.path.join((os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'sandbox', 'batches')
BATCH_TOKEN_THRESHOLD = 50000


def strip_ansi(text: str) -> str:
    if not text:
        return ""
    return ANSI_RE.sub("", text)


def collapse_repeated_phrases(text: str) -> str:
    if not text:
        return ""
    s = re.sub(r"\s+", " ", text).strip()
    # Collapse repeated substring chunks (e.g., pasted/echoed loops)
    m = re.match(r"^(.{12,140}?)\1{2,}", s)
    if m:
        return m.group(1).strip()
    words = s.split()
    if len(words) >= 12:
        half = len(words) // 2
        left = " ".join(words[:half])
        right = " ".join(words[half:])
        if left == right:
            return left
    return s


def sanitize_prompt(text: str) -> str:
    if not text:
        return ""
    cleaned = strip_ansi(text)
    cleaned = CONTROL_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = collapse_repeated_phrases(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def compact_prompt_text(text: str) -> str:
    s = sanitize_prompt(text)
    if not s:
        return ""
    s = FILLER_RE.sub("", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    return s.strip()


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def inspect_batch_size(text: str) -> Tuple[bool, Dict[str, Any]]:
    raw = text or ""
    char_count = len(raw)
    line_count = raw.count("\n") + (1 if raw else 0)
    est_tokens = max(1, (char_count + 3) // 4) if char_count > 0 else 0
    digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:12]
    meta = {
        "chars": char_count,
        "lines": line_count,
        "est_tokens": est_tokens,
        "sha12": digest,
        "threshold_tokens": BATCH_TOKEN_THRESHOLD,
    }
    return (est_tokens >= BATCH_TOKEN_THRESHOLD), meta


def save_batch_artifact(text: str) -> str:
    os.makedirs(SANDBOX_BATCH_DIR, exist_ok=True)
    digest = hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()[:12]
    fname = f"batch_{int(time.time())}_{digest}.txt"
    fpath = os.path.join(SANDBOX_BATCH_DIR, fname)
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(text or "")
    return fpath


def build_large_batch_guidance(meta: Dict[str, Any], artifact_path: str) -> str:
    return (
        f"[LARGE BATCH DETECTED: ~{meta['est_tokens']:,} est. tokens / {meta['lines']:,} lines / {meta['chars']:,} chars]\n"
        f"Saved safely to: {artifact_path}\n"
        "Avoid sending a 50k+ token payload in one turn. Inspect slices locally or process in smaller chunks."
    )


def parse_input_to_json(raw_text: str, op: str = "ask", target: str = "", context_summary: str = "") -> str:
    compacted = compact_prompt_text(raw_text)
    payload: Dict[str, Any] = {"op": op, "q": compacted}
    if target:
        payload["target"] = target.strip()
    if context_summary:
        payload["ctx"] = context_summary.strip()[:600]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def parse_output_to_natural(model_text: str) -> str:
    if not model_text:
        return ""
    cleaned = strip_ansi(model_text).strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned
