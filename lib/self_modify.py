import os
import ast
import time
import shutil
import py_compile
from typing import Any, Dict

import memory as m1

HARNESS_ROOT = (os.environ.get('GHARNESS_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SELF_BACKUP_DIR = os.path.join(HARNESS_ROOT, "backups", "v1_self")


def backup_file(file_path: str) -> str:
    os.makedirs(SELF_BACKUP_DIR, exist_ok=True)
    base = os.path.basename(file_path)
    stamp = f"{int(time.time())}_{os.getpid()}"
    bak = os.path.join(SELF_BACKUP_DIR, f"{base}.{stamp}.bak")
    shutil.copy2(file_path, bak)
    return bak


def validate_python_file(file_path: str) -> Dict[str, Any]:
    try:
        src = open(file_path, "r", encoding="utf-8").read()
        ast.parse(src, filename=file_path)
        py_compile.compile(file_path, doraise=True)
        return {"ok": True, "error": ""}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def safe_replace_snippet(
    file_path: str,
    old_snippet: str,
    new_snippet: str,
    approved: bool = False,
    db_path: str = m1.DB_PATH,
) -> Dict[str, Any]:
    if not approved:
        return {
            "ok": False,
            "error": "explicit_operator_approval_required",
            "rolled_back": False,
        }
    if not os.path.isfile(file_path):
        return {"ok": False, "error": f"missing_file:{file_path}", "rolled_back": False}

    src = open(file_path, "r", encoding="utf-8").read()
    cnt = src.count(old_snippet)
    if cnt != 1:
        return {
            "ok": False,
            "error": f"expected_unique_match_got_{cnt}",
            "rolled_back": False,
        }

    bak = backup_file(file_path)
    patched = src.replace(old_snippet, new_snippet, 1)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(patched)

    chk = validate_python_file(file_path)
    if not chk["ok"]:
        shutil.copy2(bak, file_path)
        conn = m1.connect_db(db_path)
        m1.init_schema(conn)
        m1.add_observation(
            conn,
            category="self_modify_rollback",
            summary=f"Rolled back edit on {os.path.basename(file_path)} after validation failure: {chk['error'][:90]}",
            evidence=bak,
            confidence=0.99,
        )
        conn.close()
        return {"ok": False, "error": chk["error"], "rolled_back": True, "backup": bak}

    conn = m1.connect_db(db_path)
    m1.init_schema(conn)
    m1.index_code_symbols(conn)
    m1.add_observation(
        conn,
        category="self_modify_verified",
        summary=f"Applied approved edit on {os.path.basename(file_path)} with AST/compile check (0 API tokens).",
        evidence=bak,
        confidence=0.98,
    )
    conn.close()
    return {"ok": True, "backup": bak, "rolled_back": False}
