"""剖面图编绘领域服务

编绘流程与控制点占用单联动：
- 开始编绘：必须存在生效占用单，动作执行即消耗占用单并把端点版本快照挂到剖面。
- 提交剖面：按实选坐标（占用单快照）与测点当前最新版本比对——
  * 坐标未变 → 保留原选点，剖面进入已提交；
  * 复测已变更 → 不允许沿用旧坐标，剖面留在编绘中并进入重新占点流程。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.control_point_occupancy import ControlPointOccupancyService
from app.services.survey_control import SurveyControlService
from app.store import store


class ProfileSectionService(BaseModuleService):
    MODULE = "profile_section"
    ENTITY = "剖面资料"
    LIST_FIELDS = ["剖面编号", "所属项目", "剖面起点", "剖面终点", "水平比例尺", "垂直比例尺", "编绘人", "备注说明"]
    REQUIRED_FIELDS = ["剖面编号", "所属项目", "剖面起点"]
    STATUS_ORDER = ["待编绘", "编绘中", "已提交", "已审核"]
    ACTION_RULES = {"开始编绘": "编绘中", "提交剖面": "已提交", "审核通过": "已审核"}
    NEGATIVE_ACTIONS = []

    def __init__(self) -> None:
        self.occupancy = ControlPointOccupancyService()
        self.survey = SurveyControlService()

    # ------------------------------------------------------------------
    # 状态流转：覆写通用动作，加入占用单领域规则
    # ------------------------------------------------------------------
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        profile = store.find(self.MODULE, entry_id)
        if profile is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "开始编绘":
            return self._start_drafting(profile)
        if action == "提交剖面":
            return self._submit_profile(profile)
        # 审核通过沿用通用状态机
        profile["status"] = self.ACTION_RULES[action]
        profile["pending"] = profile["status"] != self.STATUS_ORDER[-1]
        return profile, f"{self.ENTITY}已{action}"

    def _start_drafting(self, profile: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        occupancy, message = self.occupancy.consume_for_drafting(profile["id"])
        if occupancy is None:
            return None, message
        # 把实选端点版本固化到剖面，编绘全程以这套已校核控制点为准
        profile["status"] = "编绘中"
        profile["pending"] = True
        profile["占用单id"] = occupancy["id"]
        profile["占用单编号"] = occupancy["占用单编号"]
        profile["起点快照"] = occupancy["起点快照"]
        profile["终点快照"] = occupancy["终点快照"]
        profile["坐标参考批次"] = occupancy["坐标参考批次"]
        return profile, f"{message}；剖面 {profile['剖面编号']} 开始编绘"

    def _submit_profile(self, profile: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if profile.get("status") != "编绘中":
            return None, f"剖面当前状态为 {profile.get('status')}，仅编绘中的剖面可提交"
        decision = self.evaluate_submission(profile["id"])
        if decision["can_submit"]:
            profile["status"] = "已提交"
            profile["pending"] = True
            profile["提交结论"] = "保留原选点"
            return profile, decision["message"]
        # 坐标已变：保留编绘中状态，等待重新占点；返回 None 表示本次提交未生效
        profile["提交结论"] = "需重新占点"
        return None, decision["message"]

    # ------------------------------------------------------------------
    # 提交前/提交时的实选坐标核对（也供路由做预演查询）
    # ------------------------------------------------------------------
    def evaluate_submission(self, profile_id: int) -> dict[str, Any]:
        """比对占用单快照端点与测点当前最新版本，给出保留原选点或重新占点结论。"""
        profile = store.find(self.MODULE, profile_id)
        if profile is None:
            return {"can_submit": False, "message": f"剖面资料 {profile_id} 不存在"}

        occupancy_id = profile.get("占用单id")
        occupancy = self.occupancy.get_occupancy(int(occupancy_id)) if occupancy_id else None
        if occupancy is None:
            return {
                "can_submit": False,
                "profile_id": profile_id,
                "剖面编号": profile.get("剖面编号"),
                "message": "剖面未消耗控制点占用单，请先完成占点并开始编绘",
                "endpoints": [],
            }

        endpoints: list[dict[str, Any]] = []
        stale = occupancy.get("状态") == "待重新占点"
        for role, snapshot_key in (("起点", "起点快照"), ("终点", "终点快照")):
            snapshot = occupancy.get(snapshot_key) or {}
            point = self.survey.find_point(int(snapshot.get("point_id", 0)))
            latest = self.survey.latest_version(int(snapshot.get("point_id", 0))) if point else None
            current = latest or {}
            coords_changed = bool(
                current
                and (
                    str(current.get("坐标X(m)")) != str(snapshot.get("坐标X(m)"))
                    or str(current.get("坐标Y(m)")) != str(snapshot.get("坐标Y(m)"))
                    or str(current.get("高程(m)")) != str(snapshot.get("高程(m)"))
                )
            )
            batch_changed = bool(
                current
                and current.get("坐标参考批次") != snapshot.get("坐标参考批次")
            )
            endpoints.append({
                "端点": role,
                "测点编号": snapshot.get("测点编号"),
                "占用时版本号": snapshot.get("版本号"),
                "占用时坐标批次": snapshot.get("坐标参考批次"),
                "占用时坐标": self._coord_text(snapshot),
                "当前版本号": current.get("版本号"),
                "当前坐标批次": current.get("坐标参考批次"),
                "当前坐标": self._coord_text(current),
                "复测时段": current.get("复测时段"),
                "坐标是否变更": coords_changed,
                "批次是否变更": batch_changed,
            })
            stale = stale or coords_changed or batch_changed

        if stale:
            message = (
                f"剖面 {profile['剖面编号']} 的端点存在复测新版本或坐标参考批次变化，"
                f"原占用单 {occupancy['占用单编号']} 进入待重新占点，"
                "本次提交不能保留原选点，请按最新坐标批次重新占点后再提交"
            )
        else:
            message = (
                f"剖面 {profile['剖面编号']} 实选坐标与最新复测结果一致，"
                f"占用单 {occupancy['占用单编号']} 端点版本有效，可保留原选点继续提交"
            )
        return {
            "can_submit": not stale,
            "profile_id": profile_id,
            "剖面编号": profile.get("剖面编号"),
            "占用单编号": occupancy.get("占用单编号"),
            "占用单状态": occupancy.get("状态"),
            "重新占用资格": occupancy.get("状态") == "待重新占点",
            "待重新占点原因": occupancy.get("重新占点原因", ""),
            "endpoints": endpoints,
            "message": message,
        }

    @staticmethod
    def _coord_text(version: dict[str, Any]) -> str:
        if not version:
            return ""
        return (
            f"X={version.get('坐标X(m)', '')}, Y={version.get('坐标Y(m)', '')}, "
            f"H={version.get('高程(m)', '')}"
        )
