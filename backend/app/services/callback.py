"""回执核验领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class CallbackService(BaseModuleService):
    MODULE = "callback"
    ENTITY = "回执"
    OPERATION_TERM = "回执确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["回执编号", "关联租约", "轮次", "回执状态", "结案编号", "可退回", "回执时间", "负责人", "附注"]
    REQUIRED_FIELDS = ["回执编号", "关联租约", "轮次", "回执状态"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"回执确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
