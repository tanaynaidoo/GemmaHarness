from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List


@dataclass
class HarnessStateVars:
    group_id: str = "p0_g8"
    group_name: str = "Group 8"
    proposedaction: str = ""
    useracknowledge: str = "pending"
    groupfailedresponse: List[Dict[str, Any]] = field(default_factory=list)
    stageshowedus: List[str] = field(default_factory=list)
    passed_stages: List[str] = field(default_factory=list)
    failed_stages: List[str] = field(default_factory=list)
    rollback_count: int = 0
    api_state: str = "offline_first"
    mode_state: str = "offline"
    ci_gate_status: str = "not_run"
    proposed_group_plan: Dict[str, Any] = field(default_factory=dict)
    offline_batch_summary: Dict[str, Any] = field(
        default_factory=lambda: {"items": 0, "api_tokens": 0}
    )
    db_health: Dict[str, Any] = field(
        default_factory=lambda: {"ok": True, "open_impasses": 0}
    )
    memory_headroom_kb: int = 0
    debug_enabled: bool = False

    def record_observation(self, text: str) -> None:
        s = (text or "").strip()
        if s and s not in self.stageshowedus:
            self.stageshowedus.append(s)

    def record_stage_result(self, stage_id: str, passed: bool, summary: str = "") -> None:
        sid = str(stage_id)
        if passed:
            if sid not in self.passed_stages:
                self.passed_stages.append(sid)
        else:
            if sid not in self.failed_stages:
                self.failed_stages.append(sid)
        if summary:
            self.record_observation(summary)

    def record_failure(
        self,
        stage: str,
        category: str,
        plain_reason: str,
        recoverable: bool = True,
        rolled_back: bool = False,
        raw_detail: str = "",
    ) -> None:
        if rolled_back:
            self.rollback_count += 1
        self.groupfailedresponse.append({
            "stage": str(stage),
            "category": str(category),
            "plain_reason": str(plain_reason),
            "recoverable": bool(recoverable),
            "rolled_back": bool(rolled_back),
            "raw_detail": str(raw_detail),
        })

    def set_proposal(self, action: str, acknowledge: str = "pending") -> None:
        self.proposedaction = str(action)
        self.useracknowledge = str(acknowledge)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
