"""控制点占用单领域：起终点配对占点、幂等登记与剖面编绘联动。

业务规则：
- 项目是筛选和占点的共同范围：只能占用本工程测点，另一工程的同号测点不可进入申请。
- 一张占用单固定一对起终点，且两端必须来自同一个坐标参考批次（同一组已校核控制点）。
- 同一张占用单（同剖面 + 同起终点 + 同申请幂等键）并发提交只登记一次端点占用。
- 同一剖面一次提交只有一套起终点生效：已存在有效占用单时拒绝再占，
  只有原占用单进入「待重新占点」后才允许重新占点。
- 剖面开始编绘即消耗占用单；复测更正使快照过期时，占用单转为「待重新占点」。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store
from app.services.survey_control import SurveyControlService

# 占用单状态：已占用 → 已消耗（剖面开始编绘）→ 待重新占点（复测更正后）；作废为终态
ACTIVE_STATUSES = {"已占用", "已消耗"}
OCCUPANCY_STATUSES = ["已占用", "已消耗", "待重新占点", "已作废"]


class ControlPointOccupancyService:
    MODULE = "control_point_occupancy"
    ENTITY = "控制点占用单"

    def __init__(self) -> None:
        self.survey = SurveyControlService()

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def list_occupancies(
        self, *, project_code: str = "", profile_id: int | None = None
    ) -> list[dict[str, Any]]:
        rows = list(store.rows(self.MODULE))
        if project_code:
            rows = [r for r in rows if r.get("所属项目") == project_code]
        if profile_id is not None:
            rows = [r for r in rows if r.get("剖面id") == profile_id]
        return sorted(rows, key=lambda r: int(r.get("id", 0)), reverse=True)

    def get_occupancy(self, occupancy_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, occupancy_id)

    def active_occupancy_of_point(self, point_id: int) -> dict[str, Any] | None:
        """测点是否已被有效占用单占用（已占用/已消耗都仍占用端点）。"""
        for row in store.rows(self.MODULE):
            if row.get("状态") not in ACTIVE_STATUSES:
                continue
            for endpoint in (row.get("起点快照") or {}, row.get("终点快照") or {}):
                if endpoint.get("point_id") == point_id:
                    return row
        return None

    def effective_occupancy_of_profile(self, profile_id: int) -> dict[str, Any] | None:
        """剖面当前生效的一套起终点（已占用/已消耗），同一剖面至多一套。"""
        for row in store.rows(self.MODULE):
            if row.get("剖面id") == profile_id and row.get("状态") in ACTIVE_STATUSES:
                return row
        return None

    # ------------------------------------------------------------------
    # 登记占用单（含并发幂等）
    # ------------------------------------------------------------------
    def apply_occupancy(
        self,
        *,
        project_code: str,
        profile_id: int,
        start_point_id: int,
        end_point_id: int,
        applicant: str,
        request_id: str = "",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str, bool]:
        """登记一张起终点配对占用单。

        返回 (占用单或None, 说明, 是否幂等命中)。两名制图员并发提交同一张单时，
        第二个请求拿到第一条记录并标记 deduplicated=True，不再产生第二次端点占用。
        """
        with store.lock:
            # 1) 剖面存在且属于该工程
            profile = store.find("profile_section", profile_id)
            if profile is None:
                return None, f"剖面资料 {profile_id} 不存在或已归档", False
            if profile.get("所属项目") != project_code:
                return None, "剖面不属于该工程，占用申请被拒绝", False

            # 2) 起终点必须是两个不同测点，且都属于本工程
            if start_point_id == end_point_id:
                return None, "起终点必须选择两个不同的测点", False
            start_point = self.survey.find_point(start_point_id)
            end_point = self.survey.find_point(end_point_id)
            if start_point is None or end_point is None:
                return None, "起终点测点不存在或已归档", False
            for point in (start_point, end_point):
                if point.get("所属项目") != project_code:
                    return (
                        None,
                        f"测点 {point.get('测点编号')} 属于其他工程，"
                        "项目是筛选和占点的共同范围，不可进入本工程占用申请",
                        False,
                    )
                if point.get("测点类型") != "剖面控制点":
                    return None, f"测点 {point.get('测点编号')} 不是剖面控制点，不能作为剖面端点", False
                if point.get("status") not in {"已布设", "已复测"}:
                    return None, f"测点 {point.get('测点编号')} 当前状态 {point.get('status')}，不可占用", False

            # 3) 两端必须来自同一个坐标参考批次（同一组已校核控制点）
            start_batch = start_point.get("坐标参考批次")
            end_batch = end_point.get("坐标参考批次")
            if not start_batch or start_batch != end_batch:
                return (
                    None,
                    f"起终点坐标参考批次不一致（{start_batch or '无批次'} / "
                    f"{end_batch or '无批次'}），不能作为同一组已校核控制点",
                    False,
                )

            # 4) 幂等：同剖面 + 同起终点 + 同申请键，只登记一次
            idem_key = request_id.strip() or self._fallback_key(
                profile_id, start_point_id, end_point_id, applicant
            )
            for existing in store.rows(self.MODULE):
                if existing.get("幂等键") == idem_key and existing.get("剖面id") == profile_id:
                    return existing, f"占用单 {existing['占用单编号']} 已登记，重复提交不再重复占用端点", True

            # 5) 同一剖面一次提交只有一套起终点生效
            effective = self.effective_occupancy_of_profile(profile_id)
            if effective is not None:
                return (
                    None,
                    f"剖面已有生效占用单 {effective['占用单编号']}（状态：{effective['状态']}），"
                    "同一剖面一次提交只有一套起终点生效；如需换点请先进入重新占点流程",
                    False,
                )

            # 6) 端点不得已被其他剖面的有效占用单占用
            for point in (start_point, end_point):
                holder = self.active_occupancy_of_point(point["id"])
                if holder is not None and holder.get("剖面id") != profile_id:
                    return (
                        None,
                        f"测点 {point.get('测点编号')} 已被占用单 {holder['占用单编号']} 占用，不可重复占用",
                        False,
                    )

            occupancy = self._build_occupancy(
                project_code=project_code,
                profile=profile,
                start_point=start_point,
                end_point=end_point,
                applicant=applicant,
                idem_key=idem_key,
                remark=remark,
            )
            store.rows(self.MODULE).append(occupancy)
            return occupancy, f"占用单 {occupancy['占用单编号']} 已登记端点占用", False

    def _build_occupancy(
        self, *, project_code, profile, start_point, end_point, applicant, idem_key, remark
    ) -> dict[str, Any]:
        occupancy_id = store.next_id(self.MODULE)
        return {
            "id": occupancy_id,
            "占用单编号": f"CPO-{profile['剖面编号']}-{occupancy_id:03d}",
            "所属项目": project_code,
            "剖面id": profile["id"],
            "剖面编号": profile["剖面编号"],
            "起点快照": self._snapshot(start_point),
            "终点快照": self._snapshot(end_point),
            "坐标参考批次": start_point.get("坐标参考批次"),
            "申请人": applicant,
            "申请时间": datetime.now().strftime("%Y-%m-%dT%H:%M"),
            "状态": "已占用",
            "待重新占点": False,
            "重新占点原因": "",
            "幂等键": idem_key,
            "备注说明": remark,
        }

    def _snapshot(self, point: dict[str, Any]) -> dict[str, Any]:
        """占用瞬间固化端点坐标版本，后续复测不改写历史快照。"""
        latest = self.survey.latest_version(point["id"]) or {}
        return {
            "point_id": point["id"],
            "测点编号": point.get("测点编号"),
            "版本号": point.get("当前版本号"),
            "坐标X(m)": point.get("坐标X(m)"),
            "坐标Y(m)": point.get("坐标Y(m)"),
            "高程(m)": point.get("高程(m)"),
            "坐标参考批次": point.get("坐标参考批次"),
            "复测时段": point.get("复测时段"),
            "版本登记时间": latest.get("登记时间", ""),
        }

    @staticmethod
    def _fallback_key(profile_id: int, start_id: int, end_id: int, applicant: str) -> str:
        return f"auto:profile-{profile_id}:{start_id}-{end_id}:{applicant}"

    # ------------------------------------------------------------------
    # 剖面编绘联动
    # ------------------------------------------------------------------
    def consume_for_drafting(self, profile_id: int) -> tuple[dict[str, Any] | None, str]:
        """剖面开始编绘：消耗当前生效占用单（已占用 → 已消耗）。"""
        with store.lock:
            occupancy = self.effective_occupancy_of_profile(profile_id)
            if occupancy is None:
                return None, "剖面尚未登记控制点占用单，不能开始编绘"
            if occupancy["状态"] == "已消耗":
                return occupancy, f"占用单 {occupancy['占用单编号']} 已随编绘消耗"
            occupancy["状态"] = "已消耗"
            return occupancy, f"占用单 {occupancy['占用单编号']} 已消耗，剖面进入编绘"

    def reoccupy(
        self,
        *,
        previous_occupancy_id: int,
        start_point_id: int,
        end_point_id: int,
        applicant: str,
        request_id: str = "",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """重新占点：原占用单必须处于待重新占点，新单按同一套规则登记并接回剖面。"""
        with store.lock:
            previous = self.get_occupancy(previous_occupancy_id)
            if previous is None:
                return None, f"占用单 {previous_occupancy_id} 不存在"
            if previous.get("状态") != "待重新占点":
                return None, f"原占用单状态为 {previous.get('状态')}，不满足重新占点条件"
            occupancy, message, deduplicated = self.apply_occupancy(
                project_code=previous["所属项目"],
                profile_id=previous["剖面id"],
                start_point_id=start_point_id,
                end_point_id=end_point_id,
                applicant=applicant,
                request_id=request_id,
                remark=remark or "复测更正后重新占点",
            )
            if occupancy is None:
                return None, message
            previous["状态"] = "已作废"
            previous["重新占点原因"] = previous.get("重新占点原因") or "已由新占用单替代"
            self._sync_profile_snapshot(previous["剖面id"], occupancy)
            return occupancy, (
                f"重新占点完成：新占用单 {occupancy['占用单编号']} 生效，原单已作废"
                if not deduplicated else message
            )

    def void_occupancy(self, occupancy_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.lock:
            occupancy = self.get_occupancy(occupancy_id)
            if occupancy is None:
                return None, f"占用单 {occupancy_id} 不存在"
            if occupancy["状态"] == "已作废":
                return occupancy, "占用单已是作废状态"
            occupancy["状态"] = "已作废"
            occupancy["待重新占点"] = False
            return occupancy, f"占用单 {occupancy['占用单编号']} 已作废，端点释放"

    def _sync_profile_snapshot(self, profile_id: int, occupancy: dict[str, Any]) -> None:
        profile = store.find("profile_section", profile_id)
        if profile is None:
            return
        profile["占用单id"] = occupancy["id"]
        profile["起点快照"] = occupancy["起点快照"]
        profile["终点快照"] = occupancy["终点快照"]
        profile["坐标参考批次"] = occupancy["坐标参考批次"]
