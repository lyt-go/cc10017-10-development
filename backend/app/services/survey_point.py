"""测绘布点领域服务"""
from __future__ import annotations

from app.services.base import BaseModuleService


class SurveyPointService(BaseModuleService):
    MODULE = "survey_point"
    ENTITY = "测点档案"
    LIST_FIELDS = [
        "测点编号", "所属项目", "坐标X(m)", "坐标Y(m)", "高程(m)", "测点类型",
        "布设人", "坐标参考批次", "复测时段", "当前版本号", "备注说明",
    ]
    REQUIRED_FIELDS = ["测点编号", "所属项目", "坐标X(m)"]
    STATUS_ORDER = ["待布设", "已布设", "已复测", "已废弃"]
    ACTION_RULES = {"确认测点": "已布设", "复测坐标": "已复测", "废弃测点": "已废弃"}
    NEGATIVE_ACTIONS = []