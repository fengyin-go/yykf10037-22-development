"""路段整组复查、通行核查联与发车核验的领域逻辑。

这里的台账不放进 `Store` 的业务模块表：核查联和复查批次是区域巡逻与交通调度
之间的协同凭证，不属于任何一个需要单独出现在运营概览里的业务模块。批次、
核查联都保存在进程内存中，和现有示例数据仓库的生命周期一致。

关键约束：
- 同一组路段重复打开/重试时返回原批次，不另起一组；
- 同一批次内已经签发的核查联沿用原件，不因重试重新编号；
- 某路段复查不通过时作废该路段的核查联，车辆联一并作废；
- 交通确认发车按车辆实际路线逐段核验，并消耗该车自己的车辆联。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Iterable

from app.store import store

_LOCK = threading.RLock()
BATCHES: dict[str, dict[str, Any]] = {}
CLEARANCES: list[dict[str, Any]] = []
_SEQ = {"batch": 0, "cert": 0}

ROUTE_FIELDS = ("通行路线", "实际路线", "路线", "需求路段", "途经路段")
PASS_WORDS = ("畅通", "通行", "已清除", "清除", "已修复", "修复", "安全", "正常", "无异常", "放行")
FAIL_WORDS = ("塌方", "阻断", "中断", "积水", "损毁", "损坏", "未清除", "整改", "危险", "封闭", "待处理")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def reset_state() -> None:
    """清空批次与核查联台账，供测试或重新演练使用。"""
    with _LOCK:
        BATCHES.clear()
        CLEARANCES.clear()
        _SEQ["batch"] = 0
        _SEQ["cert"] = 0


# ---------------------------------------------------------------------------
# 通用解析
# ---------------------------------------------------------------------------

def _split_route(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = [str(item).strip() for item in value]
    else:
        text = str(value)
        for sep in ("，", "、", "；", ";", "/", "|", "\\", "\n", "\t"):
            text = text.replace(sep, ",")
        raw = [item.strip() for item in text.split(",")]
    result: list[str] = []
    for item in raw:
        if item and item not in result:
            result.append(item)
    return result


def route_segments(transport: dict[str, Any]) -> list[str]:
    """取车辆的实际通行路线；优先「通行路线」，没有时退回需求/途经路段。"""
    for field in ("通行路线", "实际路线", "路线"):
        segments = _split_route(transport.get(field))
        if segments:
            return segments
    for field in ("需求路段", "途经路段"):
        segments = _split_route(transport.get(field))
        if segments:
            return segments
    return []


def requested_segments(transport: dict[str, Any]) -> list[str]:
    return _split_route(transport.get("需求路段"))


def actual_segments(transport: dict[str, Any]) -> list[str]:
    for field in ("通行路线", "实际路线", "路线"):
        segments = _split_route(transport.get(field))
        if segments:
            return segments
    return []


def segment_rows() -> list[dict[str, Any]]:
    return [row for row in store.rows("patrol") if str(row.get("路段") or "").strip()]


def find_segment(name: str) -> dict[str, Any] | None:
    target = str(name or "").strip()
    if not target:
        return None
    rows = segment_rows()
    for row in rows:
        if str(row.get("路段") or "").strip() == target:
            return row
    # 允许使用「甲段」「北环甲」这类省略写法，但仍要求唯一命中。
    alias = target.replace("路段", "")
    matches = [
        row for row in rows
        if str(row.get("路段") or "").replace("路段", "") == alias
        or str(row.get("路段") or "").endswith(target)
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def infer_result(text: Any) -> str:
    """从现场描述推断复查结果；显式传入的“通行/整改”优先于本函数。"""
    value = str(text or "")
    if not value:
        return ""
    if any(word in value for word in FAIL_WORDS):
        return "整改"
    if any(word in value for word in PASS_WORDS):
        return "通行"
    return ""


def _normalize_result(value: Any, scene: Any = None) -> str:
    text = str(value or "").strip()
    if text in ("通行", "畅通", "通过", "合格", "已复查", "放行", "可以通行"):
        return "通行"
    if text in ("整改", "不通", "阻断", "塌方", "不合格", "待整改", "未通过"):
        return "整改"
    return infer_result(text) or infer_result(scene)


def _resolve_ids(payload: dict[str, Any]) -> tuple[list[int], list[str]]:
    raw_ids: list[Any] = []
    for key in ("patrol_ids", "segment_ids", "ids", "路段ID", "路段ids"):
        value = payload.get(key)
        if isinstance(value, (list, tuple)):
            raw_ids.extend(value)
        elif value not in (None, ""):
            raw_ids.append(value)
    names: list[str] = []
    for key in ("segments", "路段", "segment_names"):
        value = payload.get(key)
        if isinstance(value, (list, tuple)):
            names.extend(str(item) for item in value if str(item).strip())
        elif value not in (None, ""):
            names.extend(_split_route(value))
    ids: list[int] = []
    for raw in raw_ids:
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            names.append(str(raw))
    return ids, names


# ---------------------------------------------------------------------------
# 批次
# ---------------------------------------------------------------------------

def _batch_line(rows: list[dict[str, Any]], line: str | None) -> str:
    if line:
        return line
    lines = [str(row.get("所属线路")) for row in rows if row.get("所属线路")]
    return lines[0] if lines else "区域"


def _next_batch_no(line: str) -> str:
    _SEQ["batch"] += 1
    day = datetime.now().strftime("%Y%m%d")
    return f"FH-{line}-{day}-{_SEQ['batch']:03d}"


def _next_cert_no(segment: str) -> str:
    _SEQ["cert"] += 1
    return f"HCL-{_SEQ['cert']:04d}-{segment}"


def _segment_entry(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "patrol_id": int(row["id"]),
        "路段": str(row.get("路段") or ""),
        "巡逻区域": row.get("巡逻区域", ""),
        "现场结果": row.get("现场结果", ""),
        "复查结果": row.get("复查结果", ""),
        "复查结论": row.get("复查结论", "") or row.get("巡逻结论", ""),
        "核查联号": row.get("通行核查联", ""),
        "复查时间": row.get("复查时间", ""),
        "复查状态": row.get("复查状态", ""),
        "status": row.get("status", ""),
    }


def _all_done(batch: dict[str, Any]) -> bool:
    return all(seg.get("复查结果") in ("通行", "整改") for seg in batch["segments"])


def serialize_batch(batch: dict[str, Any]) -> dict[str, Any]:
    segments = []
    for seg in batch["segments"]:
        item = dict(seg)
        certs = [c for c in CLEARANCES
                 if c.get("batch_no") == batch["batch_no"]
                 and c.get("路段") == seg["路段"]
                 and c.get("status") != "已作废"]
        item["核查联"] = [dict(c) for c in certs]
        segments.append(item)
    return {
        "batch_no": batch["batch_no"],
        "批次号": batch["batch_no"],
        "线路": batch.get("线路", ""),
        "status": batch.get("status", "待复查"),
        "状态": batch.get("status", "待复查"),
        "segment_ids": [seg["patrol_id"] for seg in batch["segments"]],
        "segments": segments,
        "done": _all_done(batch),
        "created_at": batch.get("created_at", ""),
        "completed_at": batch.get("completed_at", ""),
        "operator": batch.get("operator", ""),
        "remark": batch.get("remark", ""),
    }


def open_batch(
    *,
    patrol_ids: Iterable[int] | None = None,
    segments: Iterable[str] | None = None,
    line: str | None = None,
    force_new: bool = False,
) -> dict[str, Any]:
    """打开一组路段的复查批次。

    同一组路段（集合相同）默认复用已经打开的批次：回包中断后重试、
    重新进入列表继续处理时都会回到原来那组路段，不会生成第二组。
    """
    with _LOCK:
        ids = [int(item) for item in (patrol_ids or [])]
        names = [str(item) for item in (segments or [])]
        rows: list[dict[str, Any]] = []
        for patrol_id in ids:
            row = store.find("patrol", patrol_id)
            if row is None or not str(row.get("路段") or "").strip():
                raise ValueError(f"巡逻记录 {patrol_id} 不存在或不是路段记录")
            rows.append(row)
        for name in names:
            row = find_segment(name)
            if row is None:
                raise ValueError(f"未找到路段「{name}」的巡逻记录")
            if row not in rows:
                rows.append(row)
        if not rows:
            raise ValueError("请选择至少一个需要复查的路段")

        wanted = {int(row["id"]) for row in rows}
        if not force_new:
            for existing in reversed(list(BATCHES.values())):
                if set(existing["segment_ids"]) == wanted:
                    return serialize_batch(existing)

        batch_no = _next_batch_no(_batch_line(rows, line))
        batch = {
            "batch_no": batch_no,
            "线路": _batch_line(rows, line),
            "segment_ids": [int(row["id"]) for row in rows],
            "segments": [_segment_entry(row) for row in rows],
            "status": "待复查",
            "created_at": _now(),
            "completed_at": "",
            "operator": "",
            "remark": "",
        }
        BATCHES[batch_no] = batch
        for row in rows:
            row["复查批次"] = batch_no
        return serialize_batch(batch)


def get_batch(batch_no: str) -> dict[str, Any] | None:
    batch = BATCHES.get(batch_no)
    return serialize_batch(batch) if batch else None


def list_batches() -> list[dict[str, Any]]:
    return [serialize_batch(batch) for batch in BATCHES.values()]


def find_batch_for_segment(patrol_id: int) -> dict[str, Any] | None:
    row = store.find("patrol", patrol_id)
    if row and row.get("复查批次") in BATCHES:
        return BATCHES[str(row["复查批次"])]
    for batch in reversed(list(BATCHES.values())):
        if int(patrol_id) in batch["segment_ids"]:
            return batch
    return None


# ---------------------------------------------------------------------------
# 核查联
# ---------------------------------------------------------------------------

def _active_master(batch_no: str, segment: str) -> dict[str, Any] | None:
    """某批次某路段当前可用的原件核查联。

    已消耗的原件仍然算“可用原件”：它已经随首辆车发出，车辆联就是它本身；
    后续车辆需要同一路段时另发非原件的车辆联，而不是把原件重签一遍。
    """
    for cert in reversed(CLEARANCES):
        if (cert.get("batch_no") == batch_no
                and cert.get("路段") == segment
                and cert.get("原件")
                and cert.get("status") in ("有效", "已消耗")):
            return cert
    return None


def _ensure_master(
    batch_no: str,
    row: dict[str, Any],
    *,
    reuse_consumed: bool = False,
) -> dict[str, Any]:
    """取该路段本批次的原件核查联。

    `reuse_consumed=True` 用于重复确认同一条“通行”结果：已经随车发出的原件
    继续沿用，不重签，保证「甲段已签发的放行凭据沿用」。路段先整改、后重新
    复查为通行时则不复用旧联，另签新版本。
    """
    segment = str(row.get("路段") or "")
    existing = _active_master(batch_no, segment)
    if existing and (existing.get("status") == "有效" or reuse_consumed):
        return existing
    previous = [
        cert for cert in CLEARANCES
        if cert.get("batch_no") == batch_no and cert.get("路段") == segment and cert.get("原件")
    ]
    version = max((int(cert.get("version", 1)) for cert in previous), default=0) + 1
    master = {
        "id": len(CLEARANCES) + 1,
        "cert_no": _next_cert_no(segment),
        "核查联号": "",
        "原件": True,
        "是否原件": True,
        "parent_no": None,
        "车辆编号": None,
        "路段": segment,
        "patrol_id": int(row["id"]),
        "batch_no": batch_no,
        "status": "有效",
        "version": version,
        "issued_at": _now(),
        "consumed_at": "",
        "consumed_by": "",
        "note": "路段复查通过后签发的通行核查联原件",
    }
    master["核查联号"] = master["cert_no"]
    CLEARANCES.append(master)
    return master


def _vehicle_copy(master: dict[str, Any], vehicle_no: str) -> dict[str, Any]:
    """同一路段第二辆及以后的车，领非原件的车辆联。"""
    for cert in reversed(CLEARANCES):
        if (cert.get("parent_no") == master["cert_no"]
                and cert.get("车辆编号") == vehicle_no
                and cert.get("status") != "已作废"):
            return cert
    copy = {
        "id": len(CLEARANCES) + 1,
        "cert_no": f"{master['cert_no']}-{vehicle_no}",
        "核查联号": "",
        "原件": False,
        "是否原件": False,
        "parent_no": master["cert_no"],
        "车辆编号": vehicle_no,
        "路段": master["路段"],
        "patrol_id": master["patrol_id"],
        "batch_no": master["batch_no"],
        "status": "有效",
        "version": master["version"],
        "issued_at": _now(),
        "consumed_at": "",
        "consumed_by": "",
        "note": "原件已随前车发出，按车辆路线补发的通行核查联车辆联",
    }
    copy["核查联号"] = copy["cert_no"]
    CLEARANCES.append(copy)
    return copy


def _cert_for_vehicle(
    master: dict[str, Any],
    vehicle_no: str,
    *,
    create: bool = True,
) -> dict[str, Any]:
    """选出这辆车应使用的核查联：优先原件，原件已随别的车走再发车辆联。

    `create=False` 时只做预演，不落一张新的车辆联到台账里。
    """
    if master.get("status") == "有效":
        return master
    if master.get("status") == "已消耗":
        if master.get("consumed_by") == vehicle_no:
            return master
        if create:
            return _vehicle_copy(master, vehicle_no)
        return {
            "cert_no": f"{master['cert_no']}-{vehicle_no}",
            "原件": False,
            "parent_no": master["cert_no"],
            "车辆编号": vehicle_no,
            "路段": master["路段"],
            "status": "预签",
            "consumed_by": "",
            "version": master.get("version", 1),
        }
    return master


def _pending_transports_for(segment: str) -> list[dict[str, Any]]:
    transports = []
    for row in store.rows("transport"):
        if row.get("status") not in ("草稿", "待确认"):
            continue
        if segment in route_segments(row):
            transports.append(row)
    return transports


def _revoke_segment(batch_no: str, segment: str) -> None:
    for cert in CLEARANCES:
        if cert.get("batch_no") != batch_no or cert.get("路段") != segment:
            continue
        if cert.get("status") == "已消耗":
            # 已经随车发出的联保留发车事实，不追溯抹掉；只作废尚未使用的联。
            continue
        cert["status"] = "已作废"


def _apply_result(
    batch: dict[str, Any],
    seg: dict[str, Any],
    result: str,
    scene: str | None,
    conclusion: str | None,
) -> None:
    row = store.find("patrol", int(seg["patrol_id"]))
    if row is None:
        raise ValueError(f"巡逻记录 {seg['patrol_id']} 不存在")
    if scene is not None and str(scene).strip():
        seg["现场结果"] = str(scene).strip()
        row["现场结果"] = seg["现场结果"]
    seg["复查结果"] = result
    if conclusion is not None and str(conclusion).strip():
        seg["复查结论"] = str(conclusion).strip()
    seg["复查时间"] = _now()

    row["复查结果"] = result
    row["复查状态"] = "已复查" if result == "通行" else "整改中"
    row["status"] = "已复查" if result == "通行" else "已处置"
    row["pending"] = result != "通行"
    row["abnormal"] = result != "通行"
    row["复查批次"] = batch["batch_no"]
    row["复查时间"] = seg["复查时间"]
    if seg.get("复查结论"):
        row["复查结论"] = seg["复查结论"]
    row["通行资格"] = "已签发" if result == "通行" else "整改中"

    if result == "通行":
        existing = next(
            (cert for cert in CLEARANCES
             if cert.get("batch_no") == batch["batch_no"]
             and cert.get("路段") == row.get("路段")
             and cert.get("原件")),
            None,
        )
        # 同一条“通行”重复确认时沿用已经签发的原件（哪怕已随车发出）；
        # 先整改后重新复查通行则签新版本。
        master = _ensure_master(
            batch["batch_no"], row,
            reuse_consumed=bool(existing and existing.get("status") in ("有效", "已消耗")),
        )
        seg["核查联号"] = master["cert_no"]
        row["通行核查联"] = master["cert_no"]
        # 车辆联在交通确认发车时按车辆路线领取，路段这边只保留原件。
        row["车辆联"] = [
            cert["cert_no"] for cert in CLEARANCES
            if cert.get("parent_no") == master["cert_no"] and cert.get("status") != "已作废"
        ]
    else:
        _revoke_segment(batch["batch_no"], str(row.get("路段")))
        seg["核查联号"] = ""
        row["通行核查联"] = ""
        row["车辆联"] = []


def confirm_batch(
    batch_no: str,
    results: Iterable[dict[str, Any]] | None = None,
    *,
    operator: str | None = None,
    remark: str | None = None,
    fill_missing_from_scene: bool = True,
) -> dict[str, Any]:
    """批量确认复查。

    - 每条结果可以带 patrol_id 或路段名；
    - 显式「复查结果」优先，其次按现场结果推断；
    - 批次内所有路段都有结果后自动办结；
    - 重复提交沿用原批次与原核查联，不会重新签发。
    """
    with _LOCK:
        batch = BATCHES.get(batch_no)
        if batch is None:
            raise ValueError(f"复查批次 {batch_no} 不存在")
        if operator:
            batch["operator"] = operator
        if remark:
            batch["remark"] = remark

        items = list(results or [])
        if not items and fill_missing_from_scene:
            # 未显式给结果时，用每条路段已登记的现场结果补齐。
            items = [{"patrol_id": seg["patrol_id"]} for seg in batch["segments"]]

        for item in items:
            if not isinstance(item, dict):
                continue
            patrol_id = item.get("patrol_id") or item.get("segment_id") or item.get("id")
            if patrol_id is None:
                raw_name = item.get("路段") or item.get("segment")
                row = find_segment(str(raw_name)) if raw_name else None
                patrol_id = int(row["id"]) if row else None
            if patrol_id is None:
                raise ValueError("复查结果缺少 patrol_id 或路段")
            try:
                patrol_id = int(patrol_id)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"patrol_id 不合法：{patrol_id}") from exc

            seg = next(
                (entry for entry in batch["segments"] if int(entry["patrol_id"]) == patrol_id),
                None,
            )
            if seg is None:
                raise ValueError(f"巡逻记录 {patrol_id} 不属于批次 {batch_no}")

            scene = item.get("现场结果") if "现场结果" in item else item.get("scene")
            explicit = item.get("复查结果", item.get("结果", item.get("result")))
            result = _normalize_result(explicit, scene)
            if not result and fill_missing_from_scene:
                result = _normalize_result(None, seg.get("现场结果"))
            if not result:
                # 只登记了现场结果、还无法判断通行与否时，保留该路段待复查。
                if scene:
                    seg["现场结果"] = str(scene).strip()
                    row = store.find("patrol", patrol_id)
                    if row is not None:
                        row["现场结果"] = seg["现场结果"]
                continue
            _apply_result(
                batch, seg, result, scene,
                item.get("复查结论") or item.get("结论") or item.get("conclusion"),
            )

        if _all_done(batch):
            if batch.get("status") != "已办结":
                batch["completed_at"] = _now()
            batch["status"] = "已办结"
        else:
            batch["status"] = "待复查"

        return serialize_batch(batch)


def review_segment(
    patrol_id: int,
    result: str,
    *,
    scene: str | None = None,
    conclusion: str | None = None,
    operator: str | None = None,
) -> dict[str, Any]:
    """逐条跟进某个路段；如果它属于已有批次，就在原批次内更新。"""
    row = store.find("patrol", patrol_id)
    if row is None or not str(row.get("路段") or "").strip():
        raise ValueError(f"路段巡逻记录 {patrol_id} 不存在")
    batch = find_batch_for_segment(patrol_id)
    if batch is None:
        batch = BATCHES[open_batch(patrol_ids=[patrol_id])["batch_no"]]
    return confirm_batch(
        batch["batch_no"],
        [{
            "patrol_id": patrol_id,
            "复查结果": result,
            "现场结果": scene if scene is not None else row.get("现场结果"),
            "复查结论": conclusion,
        }],
        operator=operator,
    )


def list_clearances(
    *,
    segment: str | None = None,
    vehicle_no: str | None = None,
    status: str | None = None,
    include_copies: bool = True,
    originals_only: bool = False,
) -> list[dict[str, Any]]:
    result = []
    for cert in CLEARANCES:
        if (not include_copies or originals_only) and not cert.get("原件"):
            continue
        if segment and cert.get("路段") != segment:
            continue
        if vehicle_no and cert.get("车辆编号") != vehicle_no:
            continue
        if status and cert.get("status") != status:
            continue
        item = dict(cert)
        item["是否原件"] = bool(cert.get("原件"))
        result.append(item)
    return result


def find_clearance(cert_no: str) -> dict[str, Any] | None:
    for cert in CLEARANCES:
        if cert.get("cert_no") == cert_no or cert.get("核查联号") == cert_no:
            item = dict(cert)
            item["是否原件"] = bool(cert.get("原件"))
            return item
    return None


# ---------------------------------------------------------------------------
# 发车核验
# ---------------------------------------------------------------------------

def verify_dispatch(transport: dict[str, Any], *, consume: bool = False) -> dict[str, Any]:
    """按车辆实际路线逐段核对复查结果与核查联。

    `consume=True` 时消耗该车辆对应的车辆联；核验失败不会消耗任何联。
    """
    with _LOCK:
        vehicle_no = str(transport.get("车辆编号") or "").strip()
        route = route_segments(transport)
        if not route:
            return {
                "ok": False,
                "message": "交通单未填写通行路线，无法核对实际路线和复查结果，不得发车",
                "route": [],
                "checks": [],
            }

        actual = actual_segments(transport)
        requested = requested_segments(transport)
        if actual and requested and set(actual) != set(requested):
            return {
                "ok": False,
                "message": (
                    "通行路线与需求路段不一致：实际路线为"
                    f"「{'、'.join(actual)}」，需求路段为「{'、'.join(requested)}」，不得发车"
                ),
                "route": route,
                "checks": [],
            }

        checks: list[dict[str, Any]] = []
        planned: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for segment_name in route:
            row = find_segment(segment_name)
            if row is None:
                checks.append({
                    "路段": segment_name,
                    "是否放行": False,
                    "原因": "没有对应的路段复查记录",
                })
                continue
            result = str(row.get("复查结果") or "")
            if result != "通行":
                reason = f"复查结果为「{result or '待复查'}」"
                if row.get("现场结果"):
                    reason += f"（现场：{row.get('现场结果')}）"
                checks.append({
                    "路段": str(row.get("路段")),
                    "是否放行": False,
                    "原因": f"{reason}，未获本路段通行资格",
                })
                continue
            master = _active_master(str(row.get("复查批次") or ""), str(row.get("路段")))
            if master is None:
                checks.append({
                    "路段": str(row.get("路段")),
                    "是否放行": False,
                    "原因": "复核结果虽为通行，但没有有效的通行核查联",
                })
                continue
            copy = _cert_for_vehicle(master, vehicle_no, create=consume) if vehicle_no else None
            if copy is None:
                checks.append({
                    "路段": str(row.get("路段")),
                    "是否放行": False,
                    "原因": "车辆编号为空，无法领取通行核查联",
                })
                continue
            if copy.get("status") == "已作废":
                checks.append({
                    "路段": str(row.get("路段")),
                    "是否放行": False,
                    "原因": f"核查联 {copy['cert_no']} 已作废",
                })
                continue
            if copy.get("status") == "已消耗" and copy.get("consumed_by") != vehicle_no:
                checks.append({
                    "路段": str(row.get("路段")),
                    "是否放行": False,
                    "原因": f"核查联 {copy['cert_no']} 已被其他车辆消耗",
                })
                continue
            checks.append({
                "路段": str(row.get("路段")),
                "是否放行": True,
                "原因": "复查通行，核查联有效",
                "原件核查联": master["cert_no"],
                "车辆核查联": copy["cert_no"],
                "是否原件": bool(copy.get("原件")),
                "车辆核查联状态": copy.get("status"),
            })
            planned.append((copy, master))

        blocked = [item for item in checks if not item["是否放行"]]
        if blocked:
            reasons = "；".join(f"{item['路段']}：{item['原因']}" for item in blocked)
            return {
                "ok": False,
                "message": f"车辆 {vehicle_no or '（未编号）'} 未获全部路段通行资格，不得发车。{reasons}",
                "route": route,
                "checks": checks,
            }

        cert_nos: list[str] = []
        originals: list[str] = []
        if consume:
            for copy, master in planned:
                if copy.get("status") != "已消耗":
                    copy["status"] = "已消耗"
                    copy["consumed_at"] = _now()
                copy["consumed_by"] = vehicle_no
                cert_nos.append(copy["cert_no"])
                originals.append(master["cert_no"])
        else:
            cert_nos = [item["车辆核查联"] for item in checks]
            originals = [item["原件核查联"] for item in checks]

        return {
            "ok": True,
            "message": f"车辆 {vehicle_no} 路线「{'、'.join(route)}」已逐段核验通过",
            "route": route,
            "checks": checks,
            "核查联": cert_nos,
            "原件核查联": originals,
            "checked_at": _now(),
            "consumed": bool(consume),
        }
