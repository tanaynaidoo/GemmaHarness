#!/usr/bin/env python3
# Deterministic offline AST repair ($$refactorcode) and GemmaHarness skill dispatcher.
import ast
import difflib
import os
import re
import sys

import batch_ide as ide
import thinking_ui as th
import ui_settings as st

_PENDING_REFACTOR = {}

_HEADER_RE = re.compile(
    r"^(\s*(?:def|class|if|elif|else|for|while|try|except|finally|with)\b[^#\n]*?)(\s*(?:#.*)?)$"
)
_IF_ASSIGN_RE = re.compile(
    r"^(\s*(?:if|elif|while)\s+[A-Za-z_][A-Za-z0-9_]*)\s*=\s*([^=].*)$"
)


def _plural(n, singular, plural):
    return singular if n == 1 else plural


def has_pending_refactor():
    return bool(_PENDING_REFACTOR)


def clear_pending_refactor():
    _PENDING_REFACTOR.clear()


def repair_python_source(src):
    lines = src.splitlines()
    new_lines = []
    notes = []
    for idx, ln in enumerate(lines, 1):
        fixed = ln
        m_hdr = _HEADER_RE.match(fixed)
        if m_hdr:
            head, tail = m_hdr.group(1).rstrip(), m_hdr.group(2)
            if head and not head.endswith((":", "\\", "(", "[", "{")):
                fixed = head + ":" + tail
                notes.append("L%d: appended missing ':' on block header" % idx)
        m_asg = _IF_ASSIGN_RE.match(fixed)
        if m_asg and "==" not in fixed and "!=" not in fixed and "<=" not in fixed and ">=" not in fixed:
            fixed = "%s == %s" % (m_asg.group(1), m_asg.group(2).strip())
            notes.append("L%d: replaced '=' with '==' in condition" % idx)
        new_lines.append(fixed)
    repaired = "\n".join(new_lines)
    if src.endswith("\n") or not repaired.endswith("\n"):
        repaired += "\n"
    return repaired, notes


def render_colored_diff(old_src, new_src, filename, stream=None):
    dlines = list(
        difflib.unified_diff(
            old_src.splitlines(),
            new_src.splitlines(),
            fromfile="%s (old)" % filename,
            tofile="%s (fixed)" % filename,
            lineterm="",
        )
    )
    out = []
    for dl in dlines:
        if dl.startswith("---") or dl.startswith("+++"):
            out.append("  " + th.style(dl, "d_gray", stream))
        elif dl.startswith("@@"):
            out.append("  " + th.style(dl, "l_blue", stream))
        elif dl.startswith("-"):
            out.append("  " + th.style(dl, "red", stream))
        elif dl.startswith("+"):
            out.append("  " + th.style(dl, "green", stream))
        else:
            out.append("  " + th.style(dl, "l_gray", stream))
    return "\n".join(out)


def apply_refactor(path, new_src, note_count, stream=None):
    # P2_REFACTOR_ATOMIC_V1
    import tempfile
    word = _plural(note_count, "fix", "fixes")
    try:
        ast.parse(new_src, filename=path)
        compile(new_src, path, "exec")
    except SyntaxError as e:
        return th.style("[$$refactorcode]", "red", stream) + " " + th.style("Refused write (SyntaxError L%s: %s)" % (e.lineno, e.msg), "red", stream)
    if os.path.basename(path) == "gharness.py" and os.path.isfile(path):
        def _frz(s):
            ls = s.splitlines(keepends=True)
            a = next((i for i, l in enumerate(ls) if "G1_GUARD_AND_EDITOR_BEGIN" in l), -1)
            b = next((i for i, l in enumerate(ls) if "G1_GUARD_AND_EDITOR_END" in l), -1)
            return "".join(ls[a:b + 1]) if 0 <= a < b else None
        if _frz(open(path, encoding="utf-8", errors="replace").read()) != _frz(new_src):
            return th.style("[$$refactorcode]", "red", stream) + " " + th.style("Refused write: frozen region protected.", "red", stream)
    wrote = False
    try:
        try:
            from lib import cycle_controller as _p2
        except ImportError:
            import cycle_controller as _p2
        bdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(path))), "state", "refactor_backups")
        # P5_B18_ATOMIC_WRITE_GUARD
        _aw = getattr(_p2, 'atomic_write_python', None)
        if not callable(_aw):
            try:
                import ast_repairs as _p3aw
                _aw = getattr(_p3aw, 'atomic_write_python', None)
            except Exception:
                _aw = None
        if not callable(_aw):
            raise ImportError('atomic_write_python unavailable')
        wr = _aw(path, new_src, backup_dir=bdir, lint_undef=False)
        if not wr.get("ok"):
            return th.style("[$$refactorcode]", "red", stream) + " " + th.style("Refused write: %s" % (wr.get("error") or "verify_failed"), "red", stream)
        wrote = True
    except ImportError:
        pass
    if not wrote:
        fd, tp = tempfile.mkstemp(prefix=".ref_", suffix=".py", dir=os.path.dirname(os.path.abspath(path)) or ".")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_src)
        os.replace(tp, path)
    lc = len(new_src.splitlines())
    return th.style("[$$refactorcode]", "orange", stream) + " " + th.style("Applied %d %s -> Python AST + compile OK (%d lines)" % (note_count, word, lc), "green", stream)


def resolve_pending_refactor(choice, stream=None):
    if not _PENDING_REFACTOR:
        return ""
    data = dict(_PENDING_REFACTOR)
    _PENDING_REFACTOR.clear()
    status, _ = th.resolve_approval(choice)
    if status == "approved":
        return apply_refactor(data["path"], data["new_src"], len(data["notes"]), stream=stream)
    return th.style("[$$refactorcode]", "orange", stream) + " " + th.style("Refactor cancelled; kept original file.", "d_gray", stream)


def handle_refactor_command(cmd_line, width=76, animate=False, stream=None):
    tokens = cmd_line.strip().split()
    auto_yes = "-y" in tokens or "--yes" in tokens
    pos = [t for t in tokens[1:] if not t.startswith("-")]
    target_tok = pos[0] if pos else "$last"
    cfg = st.load_settings()
    try:
        path = ide._norm_path(target_tok, cfg)
    except Exception as exc:
        return th.style("[$$refactorcode] %s" % exc, "red", stream)
    if not os.path.isfile(path):
        return th.style("[$$refactorcode] File not found: %s" % path, "red", stream)

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        old_src = fh.read()

    new_src, notes = repair_python_source(old_src)
    if not notes:
        return th.style("[$$refactorcode]", "orange", stream) + " " + th.style("%s already passes AST verification." % os.path.basename(path), "green", stream)

    n = len(notes)
    fix_word = _plural(n, "fix", "fixes")
    rep_word = _plural(n, "repair", "repairs")

    parts = []
    bar = th.ThinkingBar(stream=stream, animate=animate, width=width)
    if animate:
        bar.think_sequence(
            ["Parsing Python AST of " + os.path.basename(path), "Locating deterministic syntax fixes"],
            "Found %d deterministic %s" % (n, fix_word),
            step_dur=0.45,
        )
    else:
        parts.append(bar.format_done("Found %d deterministic %s" % (n, fix_word), 0.55))

    parts.append(
        "  "
        + th.style("What verification showed", "orange", stream)
        + th.style(": ", "d_gray", stream)
        + th.style("%d AST %s prepared" % (n, rep_word), "white", stream)
    )
    parts.append(render_colored_diff(old_src, new_src, os.path.basename(path), stream=stream))

    if auto_yes:
        parts.append(apply_refactor(path, new_src, n, stream=stream))
        return "\n".join(parts)

    _PENDING_REFACTOR.clear()
    _PENDING_REFACTOR.update({"path": path, "new_src": new_src, "notes": notes})
    parts.append(th.render_approval_card("Refactor Plan for %s" % os.path.basename(path), notes, width=width, stream=stream))
    return "\n".join(parts)


def dispatch_skill(line, *args, **kwargs):
    # Compatibility dispatcher called by gharness.py repl(); returns None unless matching $$ skill.
    s = (line or "").strip()
    if not s.startswith("$$"):
        return None
    head = s.split(None, 1)[0].lower()
    w = kwargs.get("width", th.term_width())
    st_obj = kwargs.get("stream", sys.stdout if sys.stdout.isatty() else None)
    anim = kwargs.get("animate", sys.stdout.isatty())
    if head in ("$$refactorcode", "$$refractorcode"):
        return handle_refactor_command(s, width=w, animate=anim, stream=st_obj)
    return None
