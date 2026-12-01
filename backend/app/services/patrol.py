"""区域巡逻领域服务。

在原有的单条记录签认处置之外，增加「路段」粒度的整组复查：
多条路段可以一起打开一个复查批次、批量确认，办结后按路段签发通行核查联。
批次与核查联的细节放在 `patrol_clearance`，这里只负责把动作分派过去。
"""
from __future__ import annotations

from typing import Any

from app.services import patrol_clearance
from app.services.base import BaseModuleService


class PatrolService(BaseModuleService):
    MODULE = "patrol"
    ENTITY = "巡逻记录"
    OPERATION_TERM = "签认处置"
    LIST_FIELDS = ["巡逻区域", "巡逻人员", "巡逻时间", "发现隐患", "处置措施", "复查状态", "巡逻结论", "备注说明"]
    # 路段复查专用字段：不占列表列，但登记和动作都要能写入。
    EXTRA_FIELDS = ["路段", "所属线路", "现场结果", "复查结果", "复查结论", "复查批次", "通行核查联"]
    REQUIRED_FIELDS = ["巡逻区域", "巡逻人员", "巡逻时间"]
    STATUS_ORDER = ["草稿", "待签认", "已处置", "已复查"]
    ACTION_RULES = {"签认处置": "已处置", "追加整改": "待签认", "复查通过": "已复查"}
    NEGATIVE_ACTIONS = []

    # 路段整组复查的动作不在 ACTION_RULES 里，由下面的处理函数分派。
    SEGMENT_ACTIONS = {
        "发起路段复查": "_open_segment_batch",
        "批量确认复查": "_confirm_segment_batch",
        "复查通过": "_review_segment",
        "登记整改": "_review_segment",
        "补登现场结果": "_record_scene",
    }

    def _open_segment_batch(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        ids = values.get("patrol_ids") or values.get("segment_ids")
        if ids:
            patrol_ids = [int(item) for item in ids]
        else:
            # 在路段记录上直接发起时，至少包含它自己。
            patrol_ids = [entry_id]
        names = values.get("segments") or values.get("路段")
        if isinstance(names, str):
            names = patrol_clearance._split_route(names)
        try:
            batch = patrol_clearance.open_batch(
                patrol_ids=patrol_ids,
                segments=names or [],
                line=values.get("line") or values.get("线路"),
                force_new=bool(values.get("force_new")),
            )
        except ValueError as exc:
            return None, str(exc)
        return patrol_clearance.serialize_batch(patrol_clearance.BATCHES[batch["batch_no"]]), (
            f"复查批次 {batch['batch_no']} 已打开，共 {len(batch['segments'])} 段路段"
        )

    def _confirm_segment_batch(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        batch = patrol_clearance.find_batch_for_segment(entry_id)
        batch_no = values.get("batch_no") or values.get("批次号")
        if batch_no:
            batch = patrol_clearance.BATCHES.get(str(batch_no))
        if batch is None:
            # 没有显式批次时，服务端按“同一线路的待复查路段”补齐这一组。
            anchor = self.get_entry(entry_id)
            if anchor is None:
                return None, f"巡逻记录 {entry_id} 不存在"
            line = anchor.get("所属线路")
            patrol_ids = [
                int(row["id"]) for row in patrol_clearance.segment_rows()
                if str(row.get("路段") or "")
                and row.get("复查结果") not in ("通行", "整改")
                and (not line or row.get("所属线路") == line)
            ]
            if entry_id not in patrol_ids:
                patrol_ids.append(entry_id)
            try:
                batch = patrol_clearance.BATCHES[
                    patrol_clearance.open_batch(patrol_ids=patrol_ids)["batch_no"]
                ]
            except ValueError as exc:
                return None, str(exc)
        results = values.get("results") or values.get("复查结果")
        if isinstance(results, dict):
            # 允许 {"甲段": "通行", "乙段": "整改"} 这种路段名到结果的映射。
            results = [
                {"路段": name, "复查结果": result} for name, result in results.items()
            ]
        if not results:
            results = [{"patrol_id": entry_id, "现场结果": values.get("现场结果"),
                        "复查结果": values.get("复查结果"),
                        "复查结论": values.get("复查结论")}]
        try:
            detail = patrol_clearance.confirm_batch(
                batch["batch_no"],
                results,
                operator=values.get("operator") or values.get("复查人员"),
                remark=values.get("remark") or values.get("备注说明"),
            )
        except ValueError as exc:
            return None, str(exc)
        return detail, f"复查批次 {detail['batch_no']} 已{detail['status']}"

    def _review_segment(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"巡逻记录 {entry_id} 不存在或已归档"
        if not str(entry.get("路段") or "").strip():
            return None, "该巡逻记录没有路段信息，不能按路段复查；请先登记路段"
        result = values.get("复查结果") or values.get("结果")
        if not result:
            result = "通行" if values.get("action") == "复查通过" else "整改"
        try:
            detail = patrol_clearance.review_segment(
                entry_id,
                result,
                scene=values.get("现场结果"),
                conclusion=values.get("复查结论"),
                operator=values.get("operator") or values.get("复查人员"),
            )
        except ValueError as exc:
            return None, str(exc)
        seg = next(
            (item for item in detail["segments"] if int(item["patrol_id"]) == entry_id),
            {},
        )
        return detail, f"{detail['batch_no']} 中的「{entry.get('路段')}」已登记为{seg.get('复查结果', result)}"

    def _record_scene(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        scene = values.get("现场结果")
        if not scene:
            return None, "补登现场结果需要填写现场结果"
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"巡逻记录 {entry_id} 不存在或已归档"
        entry["现场结果"] = str(scene).strip()
        entry["pending"] = True
        batch = patrol_clearance.find_batch_for_segment(entry_id)
        if batch is None:
            return entry, f"{entry.get('路段') or '巡逻记录'} 现场结果已补登"

        # 补登现场结果后，按现场描述判断该路段通行还是仍需整改；
        # 能判断时立即落结果，这一组检查也随之办结。
        result = patrol_clearance.infer_result(entry["现场结果"])
        if not result:
            for seg in batch["segments"]:
                if int(seg["patrol_id"]) == entry_id:
                    seg["现场结果"] = entry["现场结果"]
            return entry, f"{entry.get('路段')} 现场结果已补登，尚不能判断复查结果"
        try:
            detail = patrol_clearance.confirm_batch(
                batch["batch_no"],
                [{"patrol_id": entry_id, "现场结果": entry["现场结果"], "复查结果": result}],
                operator=values.get("operator") or values.get("复查人员"),
                remark=values.get("remark"),
            )
        except ValueError as exc:
            return None, str(exc)
        return detail, (
            f"{entry.get('路段')} 补登「{entry['现场结果']}」，复查结果为{result}；"
            f"批次 {detail['batch_no']} 状态为{detail['status']}"
        )

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = dict(values or {})
        values.setdefault("action", action)
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        handler_name = self.SEGMENT_ACTIONS.get(action)
        is_segment = bool(str(entry.get("路段") or "").strip())
        should_route = handler_name is not None and (
            is_segment
            or action in ("发起路段复查", "批量确认复查")
            or values.get("patrol_ids")
        )
        if should_route:
            return getattr(self, handler_name)(entry_id, values)
        return super().run_action(entry_id, action, values)

    def extra_payload(self, entry: dict[str, Any], action: str) -> dict[str, Any]:
        # 批量动作返回的是批次详情（没有单条 id），直接作为 detail 透出。
        if "segments" in entry and "batch_no" in entry:
            return {"batch": entry}
        entry_id = entry.get("id")
        if entry_id is None:
            return {}
        segment_name = str(entry.get("路段") or "")
        clearances = patrol_clearance.list_clearances(segment=segment_name) if segment_name else []
        batch = patrol_clearance.find_batch_for_segment(int(entry_id))
        if batch is None:
            return {"核查联": clearances}
        detail = patrol_clearance.serialize_batch(batch)
        segment = next(
            (seg for seg in detail["segments"] if int(seg["patrol_id"]) == int(entry_id)),
            None,
        )
        return {
            "batch": detail,
            "segment": segment,
            "核查联": clearances,
        }

    def delete_batch_state(self) -> None:  # pragma: no cover - 仅测试与演练使用
        patrol_clearance.reset_state()
