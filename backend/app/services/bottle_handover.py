"""瓶样交接领域服务。

验收报告签发前，验收员、实验台和检验员围绕同一份委托的实物瓶做交接：
登记瓶号与铅封、凭复测回执核对铅封、领瓶/离心留样、读数、送错退回、
从原委托取消送检和归档。

硬规则集中在这里，路由层不做判断：
- 同一份报告、同一只实物瓶只能有一张可读数的复测。交样请求重试只返回原记录，
  不会追加第二张复测；瓶号按「编号笔误」更正时沿用原实物瓶，也不会新建复测。
- 瓶号更正必须说明是「换瓶复测」还是「编号笔误」，并保留更正原因。
- K2 已经读数后再更正为 K3，归档同时保留原修复报告、K2 瓶号和原读数结果。
- 登记号补正未签时，实验台可以先领瓶、离心留样，但不得读数签发正式浓度。
- 从原委托取消送检后，瓶子退回处和可随同一委托续用的留样准备记录都查得到。

本模块不进入固定 18 个业务模块的注册表，数据放在 Store 的旁路表里，
避免改变现有模块数量、概览统计和通用资源路由的语义。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

MODULE = "bottle_handover"

# 交接单状态
STATUS_WAIT_SEAL = "待核对"
STATUS_TESTABLE = "可送测"
STATUS_UNSENDABLE = "不可送测"
STATUS_CLAIMED = "已领瓶"
STATUS_PREP = "留样准备"
STATUS_READ = "已读数"
STATUS_RETURNED = "已退回"
STATUS_CANCELLED = "已取消"
STATUS_CORRECTED = "已更正"
STATUS_ARCHIVED = "已归档"

ACTIVE_STATUSES = {
    STATUS_WAIT_SEAL,
    STATUS_TESTABLE,
    STATUS_UNSENDABLE,
    STATUS_CLAIMED,
    STATUS_PREP,
    STATUS_READ,
}

CORRECTION_KINDS = {"换瓶复测", "编号笔误"}

# 动作别名：中文工作台和脚本调用都落到同一套规则。
ACTION_ALIASES = {
    "check-seal": "check_seal", "verify-seal": "check_seal", "seal": "check_seal",
    "核对铅封": "check_seal", "核对封条": "check_seal", "核对铅封编号": "check_seal",
    "claim": "claim", "take": "claim", "领瓶": "claim", "领瓶样": "claim", "领取实物": "claim",
    "prep": "prep", "prepare": "prep", "留样准备": "prep", "离心留样": "prep", "离心": "prep",
    "refresh": "refresh", "refresh-quality": "refresh", "刷新水质检测": "refresh", "刷新检测": "refresh",
    "reading": "reading", "record-reading": "reading", "读数": "reading", "录入读数": "reading",
    "return": "return_wrong", "return-wrong": "return_wrong", "send-back": "return_wrong",
    "退回": "return_wrong", "回传送错原因": "return_wrong", "送错退回": "return_wrong",
    "cancel": "cancel", "取消送检": "cancel", "取消本次送检": "cancel", "从原委托取消": "cancel",
    "archive": "archive", "归档": "archive",
    "sign-correction": "sign_correction", "登记号补正": "sign_correction", "签收补正": "sign_correction",
    "release": "release", "签发正式浓度": "release", "签发浓度": "release",
    "reopen": "reopen", "重新进入": "reopen", "恢复交接": "reopen",
}

LIST_FIELDS = [
    "交接单号", "报告登记号", "委托编号", "瓶号", "铅封编号", "回执编号",
    "交样类型", "更正类型", "状态",
]

# ------------------------------------------------------------
# 基础工具
# ------------------------------------------------------------


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _rows() -> list[dict[str, Any]]:
    return store.side_rows(MODULE)


def _next_id() -> int:
    return max((_int(row.get("id")) or 0 for row in _rows()), default=0) + 1


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _pick(payload: dict[str, Any] | None, *keys: str, default: Any = None) -> Any:
    """按多个别名取第一个非空值，兼容中文字段和接口字段。"""
    if not payload:
        return default
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        return value
    return default


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value > 0
    text = str(value).strip().casefold()
    return text not in {"", "false", "0", "no", "无", "否", "未提供", "none", "null"}


def _fail(message: str, handover: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    result = {"ok": False, "message": message, "handover": handover}
    result.update(extra)
    return result


def _ok(message: str, handover: dict[str, Any], report: dict[str, Any] | None = None,
        **extra: Any) -> dict[str, Any]:
    result = {"ok": True, "message": message, "handover": handover}
    if report is not None:
        result["report"] = report
    result.update(extra)
    return result


def _label(row: dict[str, Any]) -> str:
    return str(row.get("交接单号") or f"交接单{row.get('id')}")


def _find_handover(handover_id: Any) -> dict[str, Any] | None:
    hid = _int(handover_id)
    if hid is None:
        return None
    for row in _rows():
        if _int(row.get("id")) == hid:
            return row
    text = str(handover_id).strip()
    if text:
        for row in _rows():
            if text in {str(row.get("交接单号", "")), str(row.get("回执编号", ""))}:
                return row
    return None


def _report_ref(payload: dict[str, Any] | None) -> Any:
    return _pick(
        payload,
        "report_id", "报告ID", "restore_check_id", "验收报告ID", "验收报告",
        "报告登记号", "登记编号", "委托编号", "commission_no", "report_no", "验收编号",
    )


def _find_report(reference: Any) -> dict[str, Any] | None:
    """按内部 ID、登记编号、报告编号或委托编号定位验收报告。"""
    if reference is None:
        return None
    text = str(reference).strip()
    if not text:
        return None
    if text.isdigit():
        report = store.find("restore_check", int(text))
        if report is not None:
            return report
    for report in store.rows("restore_check"):
        identifiers = {
            str(report.get("登记编号", "")),
            str(report.get("委托编号", "")),
            str(report.get("报告编号", "")),
            str(report.get("验收编号", "")),
        }
        if text in identifiers:
            return report
    return None


def _handovers_of(report: dict[str, Any]) -> list[dict[str, Any]]:
    report_id = _int(report.get("id"))
    return [row for row in _rows() if _int(row.get("报告ID")) == report_id]


def _active_of(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [row for row in _handovers_of(report) if row.get("状态") in ACTIVE_STATUSES]


def _retest_for(report_id: int, physical_id: str) -> dict[str, Any] | None:
    for row in store.rows("water_quality"):
        if (
            _int(row.get("_restore_check_id")) == report_id
            and str(row.get("_physical_bottle_id", "")) == physical_id
        ):
            return row
    return None


def _readable_retest_for(report_id: int, physical_id: str) -> dict[str, Any] | None:
    row = _retest_for(report_id, physical_id)
    if row is not None and _truthy(row.get("可读数")):
        return row
    return None


def _count_readable_retests(report_id: int, physical_id: str) -> int:
    return sum(
        1 for row in store.rows("water_quality")
        if _int(row.get("_restore_check_id")) == report_id
        and str(row.get("_physical_bottle_id", "")) == physical_id
        and _truthy(row.get("可读数"))
    )


def _ensure_retest(
    report: dict[str, Any],
    handover: dict[str, Any],
    *,
    operator: str = "实验员",
) -> tuple[dict[str, Any], bool]:
    """每一只实物瓶只建一张复测；已存在则复用，绝不追加第二张。"""
    report_id = _int(report.get("id")) or 0
    physical_id = str(handover["_physical_bottle_id"])
    existing = _retest_for(report_id, physical_id)
    if existing is not None:
        # 上一次取消过但还没有读数，可以在同一委托下继续使用这张复测。
        if existing.get("status") == "已撤回" and not _truthy(existing.get("可读数")):
            existing["status"] = "草稿"
            existing["pending"] = True
        existing["_bottle_handover_id"] = handover.get("id")
        existing["_physical_bottle_id"] = physical_id
        existing["_委托编号"] = handover.get("委托编号", existing.get("_委托编号", ""))
        existing["瓶号"] = handover.get("瓶号", existing.get("瓶号", ""))
        if handover.get("更正类型"):
            existing["更正瓶号"] = handover.get("瓶号")
            existing["更正类型"] = handover.get("更正类型")
        return existing, False

    rows = store.rows("water_quality")
    wq_id = max((_int(row.get("id")) or 0 for row in rows), default=0) + 1
    retest = {
        "id": wq_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "采样日期": _today(),
        "pH值": "待检测",
        "溶解氧": "待检测",
        "氨氮浓度": "待检测",
        "所属水域": report.get("_restore_water") or report.get("备注说明", ""),
        "登记编号": f"WATE-R-{wq_id:04d}",
        "负责人": operator,
        "生效版本": "v1",
        "备注说明": (
            f"验收报告{report.get('登记编号', '')}的复测交样，"
            f"瓶号{handover.get('瓶号', '')}，实物瓶{physical_id}"
        ),
        "_source_restore_check_id": report_id,
        "_restore_check_id": report_id,
        "_bottle_handover_id": handover.get("id"),
        "_physical_bottle_id": physical_id,
        "_委托编号": handover.get("委托编号", ""),
        "瓶号": handover.get("瓶号", ""),
        "可读数": False,
        "读数": "",
        "正式浓度": "",
        "签发状态": "未签发",
        "回执编号": handover.get("回执编号", ""),
    }
    rows.append(retest)
    return retest, True


def _sync_report(report: dict[str, Any]) -> None:
    """把交接状态回写到验收报告，供验收端重新进入时直接看到。"""
    handovers = _handovers_of(report)
    report["_bottle_handover_ids"] = [row["id"] for row in handovers]

    active = _active_of(report)
    if active:
        report["瓶号"] = "、".join(
            str(row.get("瓶号", "")) for row in active if row.get("瓶号")
        )
    elif any(row.get("状态") == STATUS_CANCELLED for row in handovers):
        report["瓶号"] = ""
        report["本次送检"] = "已从原委托取消"
    else:
        report["瓶号"] = report.get("瓶号", "")

    if handovers:
        latest = max(handovers, key=lambda row: _int(row.get("id")) or 0)
        report["交样回执"] = latest.get("回执编号", report.get("交样回执", ""))
        relevant = [row for row in handovers if row.get("状态") not in {
            STATUS_CANCELLED, STATUS_RETURNED, STATUS_CORRECTED,
        }]
        pending = [
            row for row in relevant
            if (row.get("登记号补正") or {}).get("状态") == "待签"
        ]
        signed = [
            row for row in relevant
            if (row.get("登记号补正") or {}).get("状态") == "已签"
        ]
        if pending:
            report["登记号补正"] = "待签"
        elif signed:
            report["登记号补正"] = "已签"
        else:
            report["登记号补正"] = report.get("登记号补正", "无")

        parts: list[str] = []
        for row in active:
            text = f"{row.get('瓶号', '')}{row.get('状态', '')}"
            if (row.get("登记号补正") or {}).get("状态") == "待签":
                text += "（补正待签）"
            parts.append(text)
        if parts:
            report["瓶样交接"] = "；".join(parts)
        elif any(row.get("状态") == STATUS_CANCELLED for row in handovers):
            report["瓶样交接"] = "已取消送检"
        elif any(row.get("状态") == STATUS_ARCHIVED for row in handovers):
            report["瓶样交接"] = "已归档"
        else:
            report["瓶样交接"] = "无交样"
    else:
        report["瓶样交接"] = report.get("瓶样交接", "无交样")


def _history(handover: dict[str, Any], action: str, note: str = "") -> None:
    handover.setdefault("_状态历史", []).append({
        "动作": action,
        "状态": handover.get("状态", ""),
        "说明": note,
        "时间": _now(),
    })


def _new_handover_row(
    report: dict[str, Any],
    bottle_no: str,
    seal_no: str,
    commission_no: str,
    operator: str,
    handover_kind: str,
    request_id: str,
    physical_id: str,
) -> dict[str, Any]:
    row_id = _next_id()
    return {
        "id": row_id,
        "交接单号": f"BTL-{row_id:04d}",
        "报告ID": _int(report.get("id")),
        "报告登记号": report.get("登记编号", ""),
        "报告编号": report.get("报告编号", ""),
        "委托编号": commission_no,
        "瓶号": bottle_no,
        "铅封编号": seal_no,
        "回执编号": f"BHR-{row_id:04d}",
        "交样类型": handover_kind,
        "更正类型": "",
        "更正原因": "",
        "原瓶号": "",
        "关联原记录": None,
        "实物瓶ID": physical_id,
        "状态": STATUS_WAIT_SEAL,
        "可否送测": None,
        "核对说明": "",
        "领瓶人": "",
        "领瓶时间": "",
        "领瓶回执": "",
        "读数": "",
        "读数时间": "",
        "可读数": False,
        "复测记录ID": None,
        "送错原因": "",
        "登记号补正": {"状态": "无"},
        "留样准备": None,
        "退回信息": None,
        "取消信息": None,
        "归档快照": None,
        "归档保留": None,
        "封条证据": "",
        "双人交样单": "",
        "创建时间": _now(),
        "操作人": operator,
        "_request_id": request_id,
        "_physical_bottle_id": physical_id,
        "_status_history": [],
        "_superseded_by": None,
        "_legacy_handover_id": None,
    }


# ------------------------------------------------------------
# 交样登记
# ------------------------------------------------------------


def submit_handover(payload: dict[str, Any]) -> dict[str, Any]:
    """登记初次交样或续办交样，返回交接单与唯一一张复测记录。

    幂等：
    - 同一个 request_id 重试直接返回原交接单；
    - 同一报告、同一瓶号的普通交样已存在时返回原记录；
    - 复测按实物瓶唯一，重试不会出现第二张可读数复测。
    """
    report = _find_report(_report_ref(payload))
    if report is None:
        return _fail("验收报告不存在，无法登记瓶样交接", not_found=True)

    report_id = _int(report.get("id")) or 0
    bottle_no = str(_pick(payload, "bottle_no", "瓶号", "瓶编号", default="")).strip()
    seal_no = str(_pick(payload, "seal_no", "铅封编号", "封条编号", default="")).strip()
    request_id = str(_pick(payload, "request_id", "请求ID", "交样请求ID", default="")).strip()
    operator = str(_pick(payload, "operator", "操作人", "验收员", "交样人", default="验收员"))
    commission_no = str(_pick(
        payload, "commission_no", "委托编号", default=report.get("委托编号", ""),
    ))
    correction_kind = str(_pick(
        payload, "correction_kind", "更正类型", "瓶号更正类型", default="",
    )).strip()
    correction_reason = str(_pick(
        payload, "correction_reason", "更正原因", "原因", default="",
    )).strip()
    previous_bottle = str(_pick(payload, "previous_bottle_no", "原瓶号", default="")).strip()
    handover_kind = str(_pick(payload, "handover_kind", "交样类型", default="")).strip()

    if not bottle_no:
        return _fail("缺少瓶号，不能登记交样")
    if not seal_no:
        return _fail("缺少铅封编号，不能登记交样")

    # 1) 请求级重试：连接中断后原请求重发，直接返回原单。
    if request_id:
        for row in _handovers_of(report):
            if row.get("_request_id") == request_id:
                retest = _retest_for(report_id, str(row["_physical_bottle_id"]))
                return _ok(
                    "原交样请求已受理，本次为重试，未新增复测",
                    row, report, replayed=True, retest=retest,
                    duplicate_prevented=True,
                )

    # 2) 瓶号更正：必须说明是换瓶复测还是编号笔误，并保留原因。
    if correction_reason or previous_bottle:
        # 写了更正原因或原瓶号却没写更正类型，说明操作人想更正但信息不全，不能当成新交样。
        if not correction_kind:
            return _fail("瓶号更正必须说明是「换瓶复测」还是「编号笔误」")
    if correction_kind:
        if correction_kind not in CORRECTION_KINDS:
            return _fail(f"更正类型必须是「换瓶复测」或「编号笔误」，收到「{correction_kind}」")
        if not correction_reason:
            return _fail("瓶号更正必须保留明确原因")

        supersedes = _find_handover(_pick(payload, "supersedes_id", "关联原记录", "原交样ID"))
        if supersedes is None and previous_bottle:
            candidates = [
                row for row in _handovers_of(report)
                if str(row.get("瓶号", "")) == previous_bottle
                and row.get("状态") != STATUS_CANCELLED
            ]
            supersedes = max(candidates, key=lambda row: _int(row.get("id")) or 0, default=None)
        if supersedes is None:
            return _fail("找不到被更正的原交样记录，无法建立实物瓶对应关系")
        if supersedes.get("_superseded_by"):
            return _fail(
                f"原交样{_label(supersedes)}已由{supersedes.get('_superseded_by')}号交接单更正，"
                "如需再办请直接登记续办交样"
            )

        if correction_kind == "编号笔误":
            # 同一只实物瓶只是改标签，复测仍然唯一。
            physical_id = str(supersedes["_physical_bottle_id"])
        else:
            physical_id = str(_pick(
                payload, "physical_bottle_id", "实物瓶ID",
                default=f"{report_id}-{bottle_no}-{_next_id()}",
            ))

        new_row = _new_handover_row(
            report, bottle_no, seal_no, commission_no, operator,
            handover_kind or "续办交样", request_id, physical_id,
        )
        new_row["更正类型"] = correction_kind
        new_row["更正原因"] = correction_reason
        new_row["原瓶号"] = previous_bottle or supersedes.get("瓶号", "")
        new_row["关联原记录"] = supersedes.get("id")
        new_row["封条证据"] = str(_pick(
            payload, "封条证据", "原封条", "original_seal", default="",
        ))
        new_row["双人交样单"] = str(_pick(
            payload, "双人交样单", "dual_handover_slip", "handover_slip", default="",
        ))
        new_row["登记号补正"] = {
            "状态": "待签",
            "补正单号": f"CORR-{new_row['id']:04d}",
            "补正登记号": str(_pick(payload, "correction_no", "补正登记号", default="")),
            "原因": correction_reason,
            "签收人": "",
            "签收时间": "",
        }
        _rows().append(new_row)

        # K2 已完成读数时：原记录不删除，保留原报告、K2 瓶号与读数结果。
        if _truthy(supersedes.get("可读数")):
            legacy = {
                "修复报告": report.get("登记编号", ""),
                "报告登记号": report.get("登记编号", ""),
                "报告ID": report_id,
                "原瓶号": supersedes.get("瓶号", ""),
                "读数": supersedes.get("读数", ""),
                "读数时间": supersedes.get("读数时间", ""),
                "复测记录ID": supersedes.get("复测记录ID"),
            }
            supersedes["_superseded_by"] = new_row["id"]
            supersedes["状态"] = STATUS_ARCHIVED
            supersedes["归档快照"] = legacy
            new_row["归档保留"] = dict(legacy)
            new_row["_legacy_handover_id"] = supersedes.get("id")
        else:
            supersedes["_superseded_by"] = new_row["id"]
            supersedes["状态"] = STATUS_CORRECTED

        retest, created = _ensure_retest(report, new_row, operator="实验员")
        new_row["复测记录ID"] = retest["id"]
        if correction_kind == "编号笔误":
            # 复测上显示更正后的瓶号，但保留 K2 原始瓶号以免丢失证据。
            retest.setdefault("更正前瓶号", supersedes.get("瓶号", ""))
        retest["更正瓶号"] = bottle_no
        retest["更正类型"] = correction_kind
        _history(new_row, "续办交样", f"{correction_kind}：{previous_bottle or '?'}更正为{bottle_no}")
        report["本次送检"] = "进行中"
        report["可重新进入"] = False
        _sync_report(report)
        return _ok(
            f"已登记续办交样{bottle_no}（{correction_kind}），复测沿用实物瓶"
            f"{physical_id}，登记号补正待签",
            new_row, report, replayed=False, retest=retest,
            retest_created=created, duplicate_prevented=not created,
        )

    # 3) 普通初次/续办交样：同一报告同一瓶号已有活动记录时视为重试。
    if handover_kind not in {"", "初次交样", "续办交样"}:
        return _fail(f"未知交样类型「{handover_kind}」")
    existing = [
        row for row in _handovers_of(report)
        if str(row.get("瓶号", "")) == bottle_no
        and row.get("状态") in ACTIVE_STATUSES
    ]
    if existing:
        row = max(existing, key=lambda item: _int(item.get("id")) or 0)
        retest = _retest_for(report_id, str(row["_physical_bottle_id"]))
        return _ok(
            f"瓶号{bottle_no}的交样已在{_label(row)}登记，本次按重试处理，未新增复测",
            row, report, replayed=True, retest=retest, duplicate_prevented=True,
        )

    physical_id = str(_pick(
        payload, "physical_bottle_id", "实物瓶ID",
        default=f"{report_id}-{bottle_no}",
    ))
    row = _new_handover_row(
        report, bottle_no, seal_no, commission_no, operator,
        handover_kind or ("续办交样" if _handovers_of(report) else "初次交样"),
        request_id, physical_id,
    )
    row["封条证据"] = str(_pick(payload, "封条证据", "原封条", "original_seal", default=""))
    row["双人交样单"] = str(_pick(
        payload, "双人交样单", "dual_handover_slip", "handover_slip", default="",
    ))
    _rows().append(row)

    retest, created = _ensure_retest(report, row, operator="实验员")
    row["复测记录ID"] = retest["id"]
    _history(row, "登记交样", f"瓶号{bottle_no}")
    report["本次送检"] = "进行中"
    report["可重新进入"] = False
    _sync_report(report)
    return _ok(
        f"已登记{row['交样类型']}{bottle_no}，复测回执{row['回执编号']}，"
        "请刷新水质检测后凭回执核对铅封",
        row, report, replayed=False, retest=retest,
        retest_created=created, duplicate_prevented=not created,
    )


# ------------------------------------------------------------
# 实验台：刷新水质检测、凭回执核对铅封
# ------------------------------------------------------------


def refresh_quality(payload: dict[str, Any]) -> dict[str, Any]:
    """实验员刷新水质检测，把每只活动实物瓶的复测回执拉出来核对。"""
    report = _find_report(_report_ref(payload))
    if report is None:
        return _fail("验收报告不存在，无法刷新水质检测", not_found=True)

    report_id = _int(report.get("id")) or 0
    receipts: list[dict[str, Any]] = []
    retests: list[dict[str, Any]] = []
    for handover in _active_of(report):
        retest, _created = _ensure_retest(report, handover, operator="实验员")
        handover["复测记录ID"] = retest["id"]
        receipts.append({
            "交接单号": handover.get("交接单号"),
            "回执编号": handover.get("回执编号"),
            "瓶号": handover.get("瓶号"),
            "铅封编号": handover.get("铅封编号"),
            "交样类型": handover.get("交样类型"),
            "状态": handover.get("状态"),
            "可否送测": handover.get("可否送测"),
            "复测记录ID": retest["id"],
            "复测登记编号": retest.get("登记编号"),
            "可读数": _truthy(retest.get("可读数")),
            "登记号补正": (handover.get("登记号补正") or {}).get("状态", "无"),
        })
        retests.append(retest)

    _sync_report(report)
    return _ok(
        f"已刷新水质检测：{len(receipts)} 张复测交样回执待核对铅封",
        None, report, receipts=receipts, retests=retests,
    )


def check_seal(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """凭复测交样回执核对铅封编号，并逐瓶给出能否送测的结论。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)

    if handover.get("状态") in {STATUS_CANCELLED, STATUS_RETURNED, STATUS_ARCHIVED,
                                STATUS_CORRECTED, STATUS_UNSENDABLE}:
        return _fail(f"交接单{_label(handover)}当前为{handover.get('状态')}，不能重新判定送测", handover)

    receipt_no = str(_pick(payload, "receipt_no", "回执编号", "交样回执", default="")).strip()
    if receipt_no and receipt_no != handover.get("回执编号"):
        handover["可否送测"] = False
        handover["状态"] = STATUS_UNSENDABLE
        handover["核对说明"] = f"回执编号{receipt_no}与交接单不符"
        _history(handover, "核对铅封", "回执不符")
        _sync_report(report)
        return _ok(
            f"回执编号{receipt_no}与{_label(handover)}的回执{handover.get('回执编号')}不符，不可送测",
            handover, report, sendable=False, allowed=False,
        )

    seal_no = str(_pick(payload, "seal_no", "铅封编号", "封条编号", default="")).strip()
    if not seal_no:
        return _fail("缺少铅封编号，无法核对", handover)

    if seal_no != handover.get("铅封编号"):
        handover["可否送测"] = False
        handover["状态"] = STATUS_UNSENDABLE
        handover["核对说明"] = f"现场铅封{seal_no}与交样回执{handover.get('铅封编号')}不符"
        _history(handover, "核对铅封", "铅封不符")
        _sync_report(report)
        return _ok(
            f"铅封编号{seal_no}与回执{handover.get('铅封编号')}不符，"
            f"瓶{handover.get('瓶号')}不可送测",
            handover, report, sendable=False, allowed=False,
        )

    if handover.get("状态") == STATUS_TESTABLE:
        _sync_report(report)
        return _ok(
            f"瓶{handover.get('瓶号')}铅封已核对，可送测",
            handover, report, sendable=True, allowed=True, replayed=True,
        )

    handover["可否送测"] = True
    handover["状态"] = STATUS_TESTABLE
    handover["核对说明"] = f"铅封{seal_no}与回执一致"
    _history(handover, "核对铅封", "铅封一致")
    _sync_report(report)
    return _ok(
        f"瓶{handover.get('瓶号')}铅封编号核对一致，可送测",
        handover, report, sendable=True, allowed=True,
    )


# ------------------------------------------------------------
# 领瓶 / 离心留样
# ------------------------------------------------------------


def claim(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """检验员凭复测交样回执领可测实物；补正未签时只能领瓶做留样准备。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)

    if handover.get("状态") in {STATUS_CANCELLED, STATUS_RETURNED, STATUS_ARCHIVED,
                                STATUS_CORRECTED}:
        return _fail(f"交接单{_label(handover)}当前为{handover.get('状态')}，不能领瓶", handover)

    receipt_no = str(_pick(payload, "receipt_no", "回执编号", "交样回执", default="")).strip()
    if receipt_no and receipt_no != handover.get("回执编号"):
        return _fail(f"回执编号{receipt_no}与交接单{_label(handover)}不符，不能领瓶", handover)

    if handover.get("状态") in {STATUS_CLAIMED, STATUS_PREP, STATUS_READ}:
        return _ok(
            f"瓶{handover.get('瓶号')}已由{handover.get('领瓶人') or '实验台'}领取，本次不重复领瓶",
            handover, report, replayed=True,
            claim_receipt=handover.get("领瓶回执"),
        )

    correction_state = (handover.get("登记号补正") or {}).get("状态", "无")
    requested_mode = str(_pick(payload, "mode", "领瓶方式", "用途", default="")).strip()
    if requested_mode not in {"", "送测", "检测", "可测实物", "留样准备"}:
        return _fail(f"未知领瓶方式「{requested_mode}」", handover)

    if handover.get("状态") == STATUS_WAIT_SEAL:
        # 补正待签的续办瓶可以先领去做留样准备，其余情况必须先核对铅封。
        if not (correction_state == "待签" and requested_mode in {"", "留样准备"}):
            return _fail(
                f"瓶{handover.get('瓶号')}尚未凭复测回执核对铅封，不能领瓶；"
                "请先刷新水质检测并核对铅封编号",
                handover,
            )
    if handover.get("状态") == STATUS_UNSENDABLE:
        return _fail(
            f"瓶{handover.get('瓶号')}铅封核对不通过，不可送测，不能领瓶",
            handover,
        )

    claimant = str(_pick(payload, "claimant", "领瓶人", "检验员", "实验员", default="实验台"))
    handover["领瓶人"] = claimant
    handover["领瓶时间"] = _now()
    handover["领瓶回执"] = f"CLAIM-{handover['id']:04d}"
    if requested_mode == "留样准备" or correction_state == "待签":
        handover["状态"] = STATUS_PREP
        handover["留样准备"] = _prep_details(payload, claimant, handover)
        _history(handover, "领瓶留样准备", f"{claimant}领瓶离心留样")
        _sync_report(report)
        return _ok(
            f"{claimant}已领取瓶{handover.get('瓶号')}做离心留样准备；"
            "登记号补正待签，暂不读数、不签发正式浓度",
            handover, report, claim_receipt=handover["领瓶回执"],
            can_read=False, prep=handover["留样准备"],
        )

    handover["状态"] = STATUS_CLAIMED
    _history(handover, "领瓶", f"{claimant}领取可测实物")
    _sync_report(report)
    return _ok(
        f"{claimant}已凭回执{handover.get('回执编号')}领取瓶{handover.get('瓶号')}，可送测",
        handover, report, claim_receipt=handover["领瓶回执"], can_read=True,
    )


def _prep_details(payload: dict[str, Any], claimant: str, handover: dict[str, Any]) -> dict[str, Any]:
    return {
        "准备人": claimant,
        "方式": str(_pick(payload, "prep_method", "留样方式", default="离心留样")),
        "离心参数": str(_pick(payload, "centrifuge", "离心参数", "转速", default="4000rpm/10min")),
        "留样位置": str(_pick(payload, "storage_location", "留样位置", "存放位置", default="实验台4℃留样柜")),
        "留样量": str(_pick(payload, "sample_volume", "留样量", default="50mL")),
        "准备时间": _now(),
        "委托编号": handover.get("委托编号", ""),
        "报告ID": handover.get("报告ID"),
        "交接单号": handover.get("交接单号"),
        "可随原委托续用": False,
    }


def prep(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """已领瓶后补记离心留样准备；补正未签时允许，但正式浓度仍不得签发。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    if handover.get("状态") in {STATUS_CANCELLED, STATUS_RETURNED, STATUS_ARCHIVED,
                                STATUS_CORRECTED}:
        return _fail(f"交接单{_label(handover)}当前为{handover.get('状态')}，不能留样", handover)
    if handover.get("状态") not in {STATUS_CLAIMED, STATUS_PREP, STATUS_READ}:
        return _fail(f"瓶{handover.get('瓶号')}尚未领瓶，不能做留样准备", handover)
    if handover.get("状态") == STATUS_READ:
        return _fail(f"瓶{handover.get('瓶号')}已读数，留样准备记录已固化", handover)

    claimant = str(_pick(payload, "claimant", "准备人", "实验员", "领瓶人",
                         default=handover.get("领瓶人") or "实验台"))
    handover["留样准备"] = _prep_details(payload, claimant, handover)
    if handover.get("状态") == STATUS_CLAIMED:
        handover["状态"] = STATUS_PREP
    _history(handover, "留样准备", "离心留样")
    _sync_report(report)
    return _ok(
        f"瓶{handover.get('瓶号')}已离心留样；登记号补正未签时只做留样，不读数",
        handover, report, prep=handover["留样准备"],
    )


# -------------------------------------------------------------
# 读数 / 补正 / 签发正式浓度
# ------------------------------------------------------------


def reading(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """实验台录入读数。补正待签时禁止读数；同一实物瓶只允许一张可读数复测。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    correction_state = (handover.get("登记号补正") or {}).get("状态", "无")
    if correction_state == "待签":
        return _fail(
            f"瓶{handover.get('瓶号')}的登记号补正待签，只能离心留样；"
            "正式浓度须经委托核对后签发",
            handover,
        )
    if handover.get("状态") in {STATUS_CANCELLED, STATUS_RETURNED, STATUS_ARCHIVED,
                                STATUS_CORRECTED, STATUS_UNSENDABLE}:
        return _fail(f"交接单{_label(handover)}当前为{handover.get('状态')}，不能读数", handover)
    if handover.get("状态") not in {STATUS_CLAIMED, STATUS_PREP, STATUS_READ}:
        return _fail(f"瓶{handover.get('瓶号')}尚未领瓶，不能读数", handover)

    report_id = _int(report.get("id")) or 0
    physical_id = str(handover["_physical_bottle_id"])
    existing = _readable_retest_for(report_id, physical_id)
    if existing is not None:
        handover["状态"] = STATUS_READ
        handover["可读数"] = True
        handover["读数"] = existing.get("读数", handover.get("读数", ""))
        handover["读数时间"] = existing.get("读数时间", handover.get("读数时间", ""))
        handover["复测记录ID"] = existing.get("id")
        _sync_report(report)
        return _ok(
            f"实物瓶{physical_id}已有可读数复测，沿用原读数，未新增第二张",
            handover, report, replayed=True, retest=existing,
            duplicate_prevented=True,
        )

    reading_text = _reading_text(payload)
    if not reading_text:
        return _fail("缺少读数或检测指标值", handover)

    retest, _created = _ensure_retest(report, handover, operator="实验员")
    retest["可读数"] = True
    retest["读数"] = reading_text
    retest["读数时间"] = _now()
    retest["status"] = "已确认"
    retest["pending"] = False
    for field in ("pH值", "溶解氧", "氨氮浓度"):
        value = _pick(payload, field, field.lower())
        if value is not None:
            retest[field] = str(value)
    existing_physical = _count_readable_retests(report_id, physical_id)
    handover["复测记录ID"] = retest["id"]
    handover["读数"] = reading_text
    handover["读数时间"] = retest["读数时间"]
    handover["可读数"] = True
    handover["状态"] = STATUS_READ
    _history(handover, "读数", reading_text)
    _sync_report(report)
    return _ok(
        f"瓶{handover.get('瓶号')}已录入读数；正式浓度须经登记号补正签收后签发",
        handover, report, retest=retest, duplicate_prevented=existing_physical <= 1,
    )


def _reading_text(payload: dict[str, Any]) -> str:
    explicit = _pick(payload, "reading", "读数", "result", "结果")
    if explicit is not None:
        return str(explicit)
    parts: list[str] = []
    ph = _pick(payload, "pH值", "ph", "ph_value")
    do = _pick(payload, "溶解氧", "do", "do_value")
    ammonia = _pick(payload, "氨氮浓度", "氨氮", "nh3n", "nh3_n")
    if ph is not None:
        parts.append(f"pH{ph}")
    if do is not None:
        parts.append(f"DO{do}")
    if ammonia is not None:
        parts.append(f"NH3-N{ammonia}")
    return " ".join(parts)


def sign_correction(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """签收登记号补正；签收后该瓶的读数与正式浓度才可签发。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    correction = handover.get("登记号补正") or {}
    if correction.get("状态") != "待签":
        if correction.get("状态") == "已签":
            _sync_report(report)
            return _ok("登记号补正已签收，无需重复签收", handover, report, replayed=True)
        return _fail(f"交接单{_label(handover)}没有待签的登记号补正", handover)

    signer = str(_pick(payload, "signer", "签收人", "委托人", "核对人", default="委托核对人"))
    correction["状态"] = "已签"
    correction["签收人"] = signer
    correction["签收时间"] = _now()
    if _pick(payload, "correction_no", "补正登记号"):
        correction["补正登记号"] = str(_pick(payload, "correction_no", "补正登记号"))
    _history(handover, "登记号补正", f"{signer}签收")
    _sync_report(report)
    return _ok(
        f"登记号补正{correction.get('补正单号')}已由{signer}签收，瓶{handover.get('瓶号')}可继续读数",
        handover, report,
    )


def release(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """经委托核对后签发正式浓度。补正未签或未读数时禁止签发。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    correction_state = (handover.get("登记号补正") or {}).get("状态", "无")
    if correction_state == "待签":
        return _fail("登记号补正未签，正式浓度不得签发", handover)
    if not _truthy(handover.get("可读数")):
        return _fail(f"瓶{handover.get('瓶号')}尚未读数，无法签发正式浓度", handover)

    retest = _retest_for(_int(report.get("id")) or 0, str(handover["_physical_bottle_id"]))
    official = str(_pick(payload, "official_concentration", "正式浓度", "浓度", default="")
                   or handover.get("读数", ""))
    handover["正式浓度"] = official
    if retest is not None:
        retest["正式浓度"] = official
        retest["签发状态"] = "已签发"
    report["水质复测"] = official
    _history(handover, "签发正式浓度", official)
    _sync_report(report)
    return _ok(
        f"瓶{handover.get('瓶号')}正式浓度已签发：{official}",
        handover, report, official_concentration=official,
    )


# -------------------------------------------------------------
# 送错退回 / 取消本次送检 / 重新进入
# -------------------------------------------------------------


def return_wrong(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """检验员回传送错原因，瓶子退回原委托的验收端；同一报告仍可继续办。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    if handover.get("状态") in {STATUS_CANCELLED, STATUS_RETURNED, STATUS_ARCHIVED,
                                STATUS_CORRECTED}:
        return _fail(f"交接单{_label(handover)}当前为{handover.get('状态')}，不能退回", handover)

    reason = str(_pick(payload, "reason", "送错原因", "退回原因", "原因", default="")).strip()
    if not reason:
        return _fail("退回必须回传送错原因", handover)

    receiver = str(_pick(payload, "receiver", "接收人", "验收员", default="验收岗"))
    handover["送错原因"] = reason
    handover["状态"] = STATUS_RETURNED
    handover["退回信息"] = {
        "退回处": f"{handover.get('委托编号') or report.get('委托编号', '')}原委托验收端",
        "报告登记号": report.get("登记编号", ""),
        "接收人": receiver,
        "原因": reason,
        "时间": _now(),
    }
    # 送错的实物瓶不保留可读数复测；同一报告其余瓶不受影响。
    physical_id = str(handover["_physical_bottle_id"])
    retest = _retest_for(_int(report.get("id")) or 0, physical_id)
    if retest is not None and not _truthy(retest.get("可读数")):
        retest["status"] = "已撤回"
        retest["pending"] = False
        retest["备注说明"] = f"{retest.get('备注说明', '')}；送错退回：{reason}"
    report["可重新进入"] = True
    report["重新进入提示"] = f"瓶{handover.get('瓶号')}送错已退回，可继续办同一报告"
    _history(handover, "送错退回", reason)
    _sync_report(report)
    return _ok(
        f"瓶{handover.get('瓶号')}已退回{handover['退回信息']['退回处']}，原因：{reason}；"
        "验收端可重新进入继续办同一报告",
        handover, report, return_info=handover["退回信息"],
    )


def cancel(handover_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """验收岗从原委托取消本次送检；留样准备记录保留并可随原委托续用。"""
    handover = _find_handover(handover_id)
    if handover is None:
        return _fail("瓶样交接单不存在", not_found=True)
    report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("交接单对应的验收报告不存在", handover)
    if handover.get("状态") in {STATUS_CANCELLED, STATUS_ARCHIVED}:
        return _ok("本次送检已取消，无需重复取消", handover, report, replayed=True)

    operator = str(_pick(payload, "operator", "操作人", "验收员", default="验收岗"))
    reason = str(_pick(payload, "reason", "取消原因", "原因", default="从原委托取消本次送检"))
    report_id = _int(report.get("id")) or 0
    cancelled: list[dict[str, Any]] = []
    reusable: list[dict[str, Any]] = []
    for row in _active_of(report):
        retest = _retest_for(report_id, str(row["_physical_bottle_id"]))
        row["状态"] = STATUS_CANCELLED
        row["取消信息"] = {
            "操作人": operator,
            "原因": reason,
            "原委托": row.get("委托编号") or report.get("委托编号", ""),
            "时间": _now(),
        }
        # 取消后也要能查到瓶子该退哪处：退回原委托验收端，等交接恢复再核对。
        row["退回信息"] = {
            "退回处": f"{row.get('委托编号') or report.get('委托编号', '')}原委托验收端",
            "报告登记号": report.get("登记编号", ""),
            "接收人": operator,
            "原因": f"取消本次送检：{reason}",
            "退回状态": "待退回",
            "时间": _now(),
        }
        prep_record = row.get("留样准备")
        if isinstance(prep_record, dict):
            prep_record["可随原委托续用"] = True
            prep_record["续用委托"] = row.get("委托编号") or report.get("委托编号", "")
            reusable.append({
                "交接单号": row.get("交接单号"),
                "瓶号": row.get("瓶号"),
                "委托编号": prep_record.get("续用委托"),
                **prep_record,
            })
        if retest is not None and not _truthy(retest.get("可读数")):
            retest["status"] = "已撤回"
            retest["pending"] = False
        cancelled.append(row)

    report["本次送检"] = "已从原委托取消"
    report["可重新进入"] = True
    report["取消信息"] = {
        "操作人": operator, "原因": reason, "原委托": report.get("委托编号", ""), "时间": _now(),
    }
    report["重新进入提示"] = "本次送检已从原委托取消，可重新进入继续办同一报告"
    _sync_report(report)
    return _ok(
        f"已从原委托{report.get('委托编号', '') or report.get('登记编号', '')}取消本次送检；"
        "留样准备记录保留并可随同一委托续用",
        handover, report, cancelled=[row["id"] for row in cancelled],
        reusable_prep=reusable,
        return_location=f"{report.get('委托编号', '')}原委托验收端",
    )


def reopen(payload: dict[str, Any]) -> dict[str, Any]:
    """验收端重新进入同一份报告，看到退回处与可续用的留样准备记录。"""
    report = _find_report(_report_ref(payload))
    if report is None:
        return _fail("验收报告不存在，无法重新进入", not_found=True)
    if report.get("归档状态") == "已归档":
        return _fail(f"验收报告{report.get('登记编号', '')}已归档，不能重新进入", not_found=False)
    report["可重新进入"] = True
    report["重新进入时间"] = _now()
    handovers = _handovers_of(report)
    returns = [row["退回信息"] for row in handovers if row.get("退回信息")]
    reusable = [
        row["留样准备"] for row in handovers
        if isinstance(row.get("留样准备"), dict)
        and row["留样准备"].get("可随原委托续用")
    ]
    _sync_report(report)
    return _ok(
        f"已重新进入验收报告{report.get('登记编号', '')}，可继续办同一报告",
        None, report, handovers=handovers, returns=returns, reusable_prep=reusable,
    )


# -------------------------------------------------------------
# 归档
# ------------------------------------------------------------


def archive(payload: dict[str, Any]) -> dict[str, Any]:
    """归档报告及交接记录。

    K2 已完成读数时，归档必须保留原修复报告、K2 瓶号和结果；
    原始复测记录只标记状态，不删除。
    """
    report = _find_report(_report_ref(payload))
    handover = None
    if report is None:
        handover = _find_handover(_pick(payload, "handover_id", "交接单ID", "id"))
        if handover is not None:
            report = store.find("restore_check", _int(handover.get("报告ID")) or 0)
    if report is None:
        return _fail("验收报告不存在，无法归档", not_found=True)

    snapshots: list[dict[str, Any]] = []
    for row in _handovers_of(report):
        legacy = row.get("归档保留") if isinstance(row.get("归档保留"), dict) else None
        snapshot = {
            "修复报告": report.get("登记编号", ""),
            "报告登记号": report.get("登记编号", ""),
            "报告ID": report.get("id"),
            "委托编号": row.get("委托编号", ""),
            "交接单号": row.get("交接单号"),
            "瓶号": row.get("瓶号"),
            "原瓶号": (legacy or {}).get("原瓶号", row.get("原瓶号", "")),
            "更正类型": row.get("更正类型", ""),
            "读数": (legacy or {}).get("读数", row.get("读数", "")),
            "读数时间": (legacy or {}).get("读数时间", row.get("读数时间", "")),
            "复测记录ID": (legacy or {}).get("复测记录ID", row.get("复测记录ID")),
            "状态": row.get("状态", ""),
        }
        if legacy:
            snapshot["原修复报告快照"] = legacy
            snapshot["原瓶号"] = legacy.get("原瓶号", snapshot["原瓶号"])
            snapshot["读数"] = legacy.get("读数", snapshot["读数"])
        row["归档快照"] = snapshot
        if row.get("状态") != STATUS_CANCELLED:
            row["状态"] = STATUS_ARCHIVED
        snapshots.append(snapshot)

    report["归档状态"] = "已归档"
    report["归档时间"] = _now()
    report["归档快照"] = snapshots
    report.setdefault("历史登记号", [report.get("登记编号", "")])
    report["可重新进入"] = False
    _sync_report(report)
    return _ok(
        f"验收报告{report.get('登记编号', '')}已归档，保留{len(snapshots)}条瓶样结果",
        handover, report, snapshots=snapshots,
    )


# -------------------------------------------------------------
# 查询
# ------------------------------------------------------------


def list_handovers(report_ref: Any = None) -> dict[str, Any]:
    report = _find_report(report_ref) if report_ref is not None else None
    rows = _handovers_of(report) if report is not None else list(_rows())
    return {
        "items": rows,
        "total": len(rows),
        "report": report,
        "claimable": claimable_items(report) if report is not None else claimable_items(),
        "reports_with_k2": reports_with_bottle("K2", report),
    }


def get_handover(handover_id: Any) -> dict[str, Any] | None:
    return _find_handover(handover_id)


def claimable_items(report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """谁可以领瓶：仅已核对铅封、允许送测、尚未领走的实物。"""
    rows = _handovers_of(report) if report is not None else list(_rows())
    return [
        {
            "交接单号": row.get("交接单号"),
            "报告登记号": row.get("报告登记号"),
            "委托编号": row.get("委托编号"),
            "瓶号": row.get("瓶号"),
            "回执编号": row.get("回执编号"),
            "状态": row.get("状态"),
            "可否送测": row.get("可否送测"),
            "登记号补正": (row.get("登记号补正") or {}).get("状态", "无"),
        }
        for row in rows
        if row.get("可否送测") and row.get("状态") == STATUS_TESTABLE
    ]


def reports_with_bottle(bottle_no: str, report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """哪些报告仍挂着某个瓶号（例如 K2）。"""
    rows = _handovers_of(report) if report is not None else list(_rows())
    result = []
    for row in rows:
        if str(row.get("瓶号", "")) != bottle_no:
            continue
        if row.get("状态") not in ACTIVE_STATUSES and row.get("状态") != STATUS_READ:
            continue
        result.append({
            "报告登记号": row.get("报告登记号"),
            "报告编号": row.get("报告编号"),
            "委托编号": row.get("委托编号"),
            "交接单号": row.get("交接单号"),
            "瓶号": row.get("瓶号"),
            "状态": row.get("状态"),
            "可读数": _truthy(row.get("可读数")),
        })
    return result


def summary(report_ref: Any = None) -> dict[str, Any]:
    report = _find_report(report_ref) if report_ref is not None else None
    rows = _handovers_of(report) if report is not None else list(_rows())
    return {
        "report": report,
        "items": rows,
        "claimable": claimable_items(report),
        "reports_with_k2": reports_with_bottle("K2", report),
        "returns": [
            {
                "交接单号": row.get("交接单号"),
                "瓶号": row.get("瓶号"),
                **(row.get("退回信息") or {}),
            }
            for row in rows
            if row.get("退回信息")
        ],
        "return_location": next(
            (row["退回信息"].get("退回处") for row in rows if row.get("退回信息")), None
        ),
        "reusable_prep": [
            {
                "交接单号": row.get("交接单号"),
                "瓶号": row.get("瓶号"),
                "委托编号": row.get("委托编号"),
                **(row.get("留样准备") or {}),
            }
            for row in rows
            if isinstance(row.get("留样准备"), dict)
            and row["留样准备"].get("可随原委托续用")
        ],
        "cancelled": [row for row in rows if row.get("状态") == STATUS_CANCELLED],
        "archived": [row for row in rows if row.get("状态") == STATUS_ARCHIVED],
    }


# -------------------------------------------------------------
# 动作分派
# -------------------------------------------------------------


def run_action(handover_id: Any, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(payload or {})
    key = ACTION_ALIASES.get(str(action).strip())
    if key is None:
        return _fail(f"动作「{action}」不属于瓶样交接可执行范围")
    if key in {"refresh", "reopen", "archive"}:
        # 报告级动作：带上交接单所属报告，仍然作用于整份报告。
        handover = _find_handover(handover_id)
        if handover is not None:
            payload.setdefault("report_id", handover.get("报告ID"))
        if key == "refresh":
            return refresh_quality(payload)
        if key == "reopen":
            return reopen(payload)
        return archive(payload)
    if key == "check_seal":
        return check_seal(handover_id, payload)
    if key == "claim":
        return claim(handover_id, payload)
    if key == "prep":
        return prep(handover_id, payload)
    if key == "reading":
        return reading(handover_id, payload)
    if key == "return_wrong":
        return return_wrong(handover_id, payload)
    if key == "cancel":
        return cancel(handover_id, payload)
    if key == "sign_correction":
        return sign_correction(handover_id, payload)
    if key == "release":
        return release(handover_id, payload)
    return _fail(f"动作「{action}」不属于瓶样交接可执行范围")
