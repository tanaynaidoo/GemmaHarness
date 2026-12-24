import os
from typing import Any, Dict


class MemoryConstraintError(RuntimeError):
    """Raised when available RAM or swap falls below safe operating floors."""


def read_meminfo() -> Dict[str, int]:
    info: Dict[str, int] = {}
    if not os.path.isfile("/proc/meminfo"):
        return info
    with open("/proc/meminfo", "r", encoding="utf-8") as f:
        for line in f:
            parts = line.split(":", 1)
            if len(parts) != 2:
                continue
            key = parts[0].strip()
            val_tokens = parts[1].strip().split()
            if val_tokens and val_tokens[0].isdigit():
                info[key] = int(val_tokens[0])
    return info


def check_memory_headroom(
    min_avail_kb: int = 160000,
    min_swap_free_kb: int = 1024,
    warn_avail_kb: int = 240000,
) -> Dict[str, Any]:
    info = read_meminfo()
    avail_kb = info.get("MemAvailable", 0)
    swap_free_kb = info.get("SwapFree", 0)
    total_kb = info.get("MemTotal", 0)

    if avail_kb < min_avail_kb or swap_free_kb < min_swap_free_kb:
        status = "critical"
        ok = False
        reason = (
            f"low_memory_guard: MemAvailable={avail_kb}kB (floor={min_avail_kb}kB), "
            f"SwapFree={swap_free_kb}kB (floor={min_swap_free_kb}kB)"
        )
    elif avail_kb < warn_avail_kb:
        status = "tight"
        ok = True
        reason = f"tight_memory: MemAvailable={avail_kb}kB (<{warn_avail_kb}kB); keep context compact"
    else:
        status = "healthy"
        ok = True
        reason = "ok"

    return {
        "ok": ok,
        "status": status,
        "reason": reason,
        "mem_total_kb": total_kb,
        "mem_available_kb": avail_kb,
        "swap_free_kb": swap_free_kb,
    }


def require_memory_headroom(
    min_avail_kb: int = 160000,
    min_swap_free_kb: int = 1024,
) -> Dict[str, Any]:
    res = check_memory_headroom(min_avail_kb=min_avail_kb, min_swap_free_kb=min_swap_free_kb)
    if not res["ok"]:
        raise MemoryConstraintError(res["reason"])
    return res
