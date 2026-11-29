"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RestoreCheckService(BaseModuleService):
    MODULE = "restore_check"
    ENTITY = "验收报告"
    OPERATION_TERM = "签发验收"
    LIST_FIELDS = [
        "验收日期", "水质复测", "植被覆盖率", "生态评分",
        "瓶号", "瓶样交接", "登记号补正",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["验收日期", "水质复测", "植被覆盖率"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"签发验收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
