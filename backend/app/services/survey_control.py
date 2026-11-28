"""测绘控制点领域：可用控制点筛选与坐标版本（坐标参考批次/复测时段）管理。

控制点是测绘布点模块中承担剖面起终点的测点。每次首测或复测都在
``survey_point_version`` 留一个不可变版本，测点主表的当前坐标随最新版本更新；
已被占用单快照的历史版本不受影响，供剖面提交时比对“实选坐标”。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

# 占用单只会选择剖面控制点；已废弃/待布设且无有效坐标的测点不能作为端点
POINT_USABLE_STATUSES = {"已布设", "已复测"}


class SurveyControlService:
    POINT_MODULE = "survey_point"
    VERSION_MODULE = "survey_point_version"

    # ------------------------------------------------------------------
    # 测点与版本读取
    # ------------------------------------------------------------------
    def find_point(self, point_id: int) -> dict[str, Any] | None:
        return store.find(self.POINT_MODULE, point_id)

    def find_point_in_project(self, project_code: str, point_code: str) -> dict[str, Any] | None:
        """按工程编号 + 测点编号定位：同号测点在不同工程下是不同记录。"""
        for row in store.rows(self.POINT_MODULE):
            if row.get("测点编号") == point_code and row.get("所属项目") == project_code:
                return row
        return None

    def versions_of(self, point_id: int) -> list[dict[str, Any]]:
        rows = [v for v in store.rows(self.VERSION_MODULE) if v.get("测点id") == point_id]
        return sorted(rows, key=lambda v: int(v.get("版本号", 0)))

    def latest_version(self, point_id: int) -> dict[str, Any] | None:
        versions = self.versions_of(point_id)
        return versions[-1] if versions else None

    def version_at(self, point_id: int, version_no: int) -> dict[str, Any] | None:
        for version in self.versions_of(point_id):
            if int(version.get("版本号", 0)) == int(version_no):
                return version
        return None

    # ------------------------------------------------------------------
    # 可用控制点筛选（按高程与复测时段查找）
    # ------------------------------------------------------------------
    def list_available(
        self,
        *,
        project_code: str,
        elevation_min: float | None = None,
        elevation_max: float | None = None,
        resurvey_period: str = "",
        keyword: str = "",
    ) -> list[dict[str, Any]]:
        """返回某工程下可被占用单选择的控制点，含占用状态与当前坐标批次。"""
        result: list[dict[str, Any]] = []
        occupancy_service = self._occupancy_service()
        for point in store.rows(self.POINT_MODULE):
            if point.get("所属项目") != project_code:
                continue
            if point.get("测点类型") != "剖面控制点":
                continue
            if point.get("status") not in POINT_USABLE_STATUSES:
                continue
            if not str(point.get("坐标X(m)") or "").strip():
                continue
            elevation = self._to_float(point.get("高程(m)"))
            if elevation_min is not None and (elevation is None or elevation < elevation_min):
                continue
            if elevation_max is not None and (elevation is None or elevation > elevation_max):
                continue
            if resurvey_period and resurvey_period not in str(point.get("复测时段", "")):
                continue
            if keyword and keyword.casefold() not in str(point.get("测点编号", "")).casefold():
                continue
            active = occupancy_service.active_occupancy_of_point(point["id"])
            result.append({
                "point_id": point["id"],
                "测点编号": point.get("测点编号"),
                "所属项目": point.get("所属项目"),
                "坐标X(m)": point.get("坐标X(m)"),
                "坐标Y(m)": point.get("坐标Y(m)"),
                "高程(m)": point.get("高程(m)"),
                "坐标参考批次": point.get("坐标参考批次"),
                "复测时段": point.get("复测时段"),
                "当前版本号": point.get("当前版本号"),
                "status": point.get("status"),
                "占用状态": "已占用" if active else "可用",
                "占用单编号": active.get("占用单编号") if active else "",
            })
        return result

    # ------------------------------------------------------------------
    # 复测更正：登记新版本并推进当前坐标批次
    # ------------------------------------------------------------------
    def apply_resurvey(
        self,
        point_id: int,
        *,
        coord_x: str,
        coord_y: str,
        elevation: str,
        coord_batch: str,
        resurvey_period: str,
        source: str = "复测更正",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """复测坐标到达：新增坐标版本，更新主表当前坐标，并评估已占用快照是否过期。"""
        with store.lock:
            point = self.find_point(point_id)
            if point is None:
                return None, f"测点 {point_id} 不存在或已归档"
            if not coord_batch.strip():
                return None, "复测更正必须给出坐标参考批次"
            latest = self.latest_version(point_id)
            new_version_no = int(latest.get("版本号", 0)) + 1 if latest else 1
            version = {
                "id": store.next_id(self.VERSION_MODULE),
                "测点id": point_id,
                "版本号": new_version_no,
                "坐标X(m)": coord_x,
                "坐标Y(m)": coord_y,
                "高程(m)": elevation,
                "坐标参考批次": coord_batch,
                "复测时段": resurvey_period,
                "登记时间": datetime.now().strftime("%Y-%m-%dT%H:%M"),
                "来源": source,
                "备注说明": remark,
            }
            store.rows(self.VERSION_MODULE).append(version)

            point["坐标X(m)"] = coord_x
            point["坐标Y(m)"] = coord_y
            point["高程(m)"] = elevation
            point["坐标参考批次"] = coord_batch
            point["复测时段"] = resurvey_period
            point["当前版本号"] = new_version_no
            point["status"] = "已复测"

            changed = bool(latest and (
                str(latest.get("坐标X(m)")) != coord_x
                or str(latest.get("坐标Y(m)")) != coord_y
                or str(latest.get("高程(m)")) != elevation
            ))
            stale_occupancies = self._mark_stale_occupancies(point_id, new_version_no)
            return {
                "version": version,
                "point": point,
                "坐标是否变更": changed,
                "受影响占用单": [item["占用单编号"] for item in stale_occupancies],
            }, f"测点 {point.get('测点编号')} 已登记 {coord_batch} 第 {new_version_no} 版坐标"

    def _mark_stale_occupancies(
        self, point_id: int, latest_version_no: int
    ) -> list[dict[str, Any]]:
        """占用单快照的端点版本落后于当前版本时，置为待重新占点。"""
        from app.services.control_point_occupancy import ControlPointOccupancyService

        point = self.find_point(point_id) or {}
        stale: list[dict[str, Any]] = []
        for occupancy in store.rows(ControlPointOccupancyService.MODULE):
            if occupancy.get("状态") not in {"已占用", "已消耗"}:
                continue
            for endpoint in (occupancy.get("起点快照") or {}, occupancy.get("终点快照") or {}):
                if endpoint.get("point_id") != point_id:
                    continue
                if int(endpoint.get("版本号", 0)) < latest_version_no:
                    occupancy["状态"] = "待重新占点"
                    occupancy["待重新占点"] = True
                    occupancy["重新占点原因"] = (
                        f"端点 {endpoint.get('测点编号')} 新复测版本到达，"
                        f"占用快照为第 {endpoint.get('版本号')} 版（批次 "
                        f"{endpoint.get('坐标参考批次') or '无'}），当前为第 "
                        f"{latest_version_no} 版（批次 {point.get('坐标参考批次')}），"
                        "同一剖面不能跨坐标参考批次沿用端点"
                    )
                    stale.append(occupancy)
                    break
        return stale

    @staticmethod
    def _occupancy_service():
        # 局部导入，避免与占用单服务形成模块级循环依赖
        from app.services.control_point_occupancy import ControlPointOccupancyService

        return ControlPointOccupancyService()

    @staticmethod
    def _to_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
