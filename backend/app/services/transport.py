"""交通调度领域服务。

「确认发车」不再只是把状态从待确认推到运输中：必须先按车辆的实际通行路线
逐段核验区域巡逻的复查结果与对应的通行核查联，并在发车时消耗本车的车辆联。
任何一段没有通行资格，整辆车都不放行，状态保持待确认。
"""
from __future__ import annotations

from typing import Any

from app.services import patrol_clearance
from app.services.base import BaseModuleService


class TransportService(BaseModuleService):
    MODULE = "transport"
    ENTITY = "交通单"
    OPERATION_TERM = "确认发车"
    LIST_FIELDS = ["车辆编号", "车辆类型", "出发地点", "目的地", "运输任务", "驾驶员", "调度状态", "备注说明"]
    EXTRA_FIELDS = ["通行路线", "需求路段"]
    REQUIRED_FIELDS = ["车辆编号", "车辆类型", "出发地点"]
    STATUS_ORDER = ["草稿", "待确认", "运输中", "已完成"]
    ACTION_RULES = {"确认发车": "运输中", "改派任务": "待确认", "完成运输": "已完成"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = dict(values or {})
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action != "确认发车":
            return super().run_action(entry_id, action, values)

        # 发车前才登记/更正通行路线的，也要先落到交通单上再核对。
        for field in ("通行路线", "实际路线", "需求路段"):
            if field in values and values.get(field) is not None:
                entry[field] = values.get(field)

        route = patrol_clearance.route_segments(entry)
        if not route:
            return None, "交通单未填写通行路线，无法核对实际路线和复查结果，不得发车"

        actual = patrol_clearance.actual_segments(entry)
        requested = patrol_clearance.requested_segments(entry)
        if actual and requested and set(actual) != set(requested):
            return None, (
                f"通行路线与需求路段不一致：实际「{'、'.join(actual)}」，"
                f"需求「{'、'.join(requested)}」，不得发车"
            )

        outcome = patrol_clearance.verify_dispatch(entry, consume=True)
        if not outcome["ok"]:
            return None, outcome["message"]

        entry["status"] = "运输中"
        entry["调度状态"] = "运输中"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["通行路线"] = "、".join(outcome["route"])
        entry["发车核查联"] = outcome["核查联"]
        entry["发车时间"] = outcome.get("checked_at") or ""
        entry["通行资格"] = "已核验"
        return entry, outcome["message"]

    def preflight(self, entry_id: int) -> dict[str, Any] | None:
        """只核验不发车，供发车前预览用。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        return patrol_clearance.verify_dispatch(entry, consume=False)

    def extra_payload(self, entry: dict[str, Any], action: str) -> dict[str, Any]:
        return {
            "核验": patrol_clearance.verify_dispatch(entry, consume=False),
            "通行核查联": patrol_clearance.list_clearances(
                vehicle_no=str(entry.get("车辆编号") or ""),
                include_copies=True,
            ),
            "原件核查联": [
                cert for cert in patrol_clearance.list_clearances(include_copies=False)
                if cert.get("路段") in patrol_clearance.route_segments(entry)
            ],
        }
