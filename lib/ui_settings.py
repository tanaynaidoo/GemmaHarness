#!/usr/bin/env python3
# Offline settings store & Clean/Debug $variable translator for GemmaHarness.
import json
import os

HOME = os.path.expanduser("~")
SETTINGS_DIR = os.path.join(os.environ.get("GHARNESS_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state")
SETTINGS_PATH = os.path.join(SETTINGS_DIR, "harness_settings.json")

ALLOWED_SUFFIXES = (".py", ".sh", ".js", ".ts", ".txt", ".json", ".sql", ".html", ".css")

DEFAULT_SETTINGS = {
    "preferred_suffix": ".py",
    "debug_mode": False,
    "auto_check": True,
    "compact_cards": False,
    "execution_mode": "3",
}

_VAR_LABELS = {
    "$proposedaction": "Proposed next action",
    "$useracknowledge": "Confirmation for next actions",
    "$groupfailedresponse": "Comments and observations",
    "$stageshowedus": "What verification showed",
}


def load_settings():
    data = dict(DEFAULT_SETTINGS)
    try:
        if os.path.isfile(SETTINGS_PATH):
            with open(SETTINGS_PATH, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                for k in DEFAULT_SETTINGS:
                    if k in loaded:
                        data[k] = loaded[k]
    except Exception:
        pass
    if data.get("preferred_suffix") not in ALLOWED_SUFFIXES:
        data["preferred_suffix"] = ".py"
    data["debug_mode"] = bool(data.get("debug_mode", False))
    data["auto_check"] = bool(data.get("auto_check", True))
    data["compact_cards"] = bool(data.get("compact_cards", False))
    em = str(data.get("execution_mode", "3") or "3").strip()
    data["execution_mode"] = em if em in ("1", "2", "3") else "3"
    return data


def save_settings(cfg):
    os.makedirs(SETTINGS_DIR, exist_ok=True)
    clean = dict(DEFAULT_SETTINGS)
    for k in DEFAULT_SETTINGS:
        if k in cfg:
            clean[k] = cfg[k]
    if clean["preferred_suffix"] not in ALLOWED_SUFFIXES:
        clean["preferred_suffix"] = ".py"
    if str(clean.get("execution_mode")) not in ("1", "2", "3"):
        clean["execution_mode"] = "3"
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2, sort_keys=True)
    os.replace(tmp, SETTINGS_PATH)
    return clean


def set_execution_mode(mode_num):
    m = str(mode_num or "3").strip()
    if m not in ("1", "2", "3"):
        raise ValueError("Unsupported mode: %s" % m)
    cfg = load_settings()
    cfg["execution_mode"] = m
    return save_settings(cfg)


def set_preferred_suffix(suffix):
    s = (suffix or "").strip().lower()
    if s and not s.startswith("."):
        s = "." + s
    if s not in ALLOWED_SUFFIXES:
        raise ValueError("Unsupported suffix: %s" % s)
    cfg = load_settings()
    cfg["preferred_suffix"] = s
    return save_settings(cfg)


def set_debug_mode(enabled):
    cfg = load_settings()
    cfg["debug_mode"] = bool(enabled)
    return save_settings(cfg)


def toggle_setting(key):
    cfg = load_settings()
    if key not in ("debug_mode", "auto_check", "compact_cards"):
        raise ValueError("Unsupported boolean setting: %s" % key)
    cfg[key] = not bool(cfg.get(key, False))
    return save_settings(cfg)


def resolve_target_name(raw_name, settings=None):
    cfg = settings if settings is not None else load_settings()
    name = (raw_name or "").strip()
    if name.startswith(":"):
        name = name[1:].strip()
    if name.startswith("new:"):
        name = name[4:].strip()
    if not name:
        name = "script"
    base = os.path.basename(name)
    if "." not in base:
        name = name + cfg.get("preferred_suffix", ".py")
    return name


def compose_clean_response(var_values, debug_mode=False):
    rows = []
    ordered_keys = (
        "$stageshowedus",
        "$groupfailedresponse",
        "$proposedaction",
        "$useracknowledge",
    )
    if debug_mode:
        parts = []
        for k in ordered_keys:
            v = str(var_values.get(k, "") or "").strip()
            if v:
                parts.append("%s=%s" % (k, v))
        if parts:
            rows.append(("debug", "[DEBUG VARS]", " | ".join(parts)))
    for k in ordered_keys:
        val = str(var_values.get(k, "") or "").strip()
        if not val:
            continue
        label = _VAR_LABELS.get(k, k)
        tag = "notice" if k == "$useracknowledge" else "field"
        rows.append((tag, label, val))
    return rows


def render_clean_lines(var_values, debug_mode=False):
    lines = []
    for tag, label, val in compose_clean_response(var_values, debug_mode=debug_mode):
        if tag == "debug":
            lines.append("%s %s" % (label, val))
        else:
            lines.append("%s: %s" % (label, val))
    return lines
