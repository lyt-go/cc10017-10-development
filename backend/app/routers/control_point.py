"""控制点占点专用接口：可用控制点筛选、坐标版本/复测更正、占用单与剖面提交核对。

这些接口承载通用资源路由无法表达的领域规则（配对、幂等、同批次校核、
复测后重新占点），路径统一挂在 /api/control-points 前缀下，
不会被 /api/{module} 动态路由抢占。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.control_point_occupancy import ControlPointOccupancyService
from app.services.profile_section import ProfileSectionService
from app.services.survey_control import SurveyControlService

router = APIRouter(prefix="/api/control-points", tags=["控制点占点"])

survey_service = SurveyControlService()
occupancy_service = ControlPointOccupancyService()
profile_service = ProfileSectionService()


class AvailableQuery(BaseModel):
    project_code: str
    elevation_min: float | None = None
    elevation_max: float | None = None
    resurvey_period: str = ""
    keyword: str = ""


class ResurveyPayload(BaseModel):
    point_id: int
    coord_x: str
    coord_y: str
    elevation: str
    coord_batch: str
    resurvey_period: str
    source: str = "复测更正"
    remark: str = ""


class OccupancyPayload(BaseModel):
    project_code: str
    profile_id: int
    start_point_id: int
    end_point_id: int
    applicant: str
    request_id: str = ""
    remark: str = ""


class ReoccupyPayload(BaseModel):
    previous_occupancy_id: int
    start_point_id: int
    end_point_id: int
    applicant: str
    request_id: str = ""
    remark: str = ""


class ProfileRef(BaseModel):
    profile_id: int


def _ok(message: str, entry: dict[str, Any] | None = None, detail: dict[str, Any] | None = None):
    return ActionResult(ok=True, message=message, entry=entry, detail=detail)


def _fail(message: str, detail: dict[str, Any] | None = None):
    return ActionResult(ok=False, message=message, detail=detail)


@router.post("/available", response_model=dict)
def available_control_points(payload: AvailableQuery) -> dict[str, Any]:
    """按工程 + 高程区间 + 复测时段查找可占用测绘控制点。"""
    items = survey_service.list_available(
        project_code=payload.project_code,
        elevation_min=payload.elevation_min,
        elevation_max=payload.elevation_max,
        resurvey_period=payload.resurvey_period,
        keyword=payload.keyword,
    )
    return {"items": items, "total": len(items), "project_code": payload.project_code}


@router.get("/points/{point_id}/versions")
def point_versions(point_id: int) -> dict[str, Any]:
    point = survey_service.find_point(point_id)
    if point is None:
        return ActionResult(ok=False, message=f"测点 {point_id} 不存在").model_dump()
    return {
        "point": point,
        "versions": survey_service.versions_of(point_id),
        "total": len(survey_service.versions_of(point_id)),
    }


@router.post("/resurvey", response_model=ActionResult)
def apply_resurvey(payload: ResurveyPayload) -> ActionResult:
    detail, message = survey_service.apply_resurvey(
        payload.point_id,
        coord_x=payload.coord_x,
        coord_y=payload.coord_y,
        elevation=payload.elevation,
        coord_batch=payload.coord_batch,
        resurvey_period=payload.resurvey_period,
        source=payload.source,
        remark=payload.remark,
    )
    if detail is None:
        return _fail(message)
    return _ok(message, entry=detail["point"], detail=detail)


@router.post("/occupancies", response_model=ActionResult)
def create_occupancy(payload: OccupancyPayload) -> ActionResult:
    """登记起终点配对占用单；并发重复提交幂等返回同一条记录。"""
    occupancy, message, deduplicated = occupancy_service.apply_occupancy(
        project_code=payload.project_code,
        profile_id=payload.profile_id,
        start_point_id=payload.start_point_id,
        end_point_id=payload.end_point_id,
        applicant=payload.applicant,
        request_id=payload.request_id,
        remark=payload.remark,
    )
    if occupancy is None:
        return _fail(message)
    return ActionResult(
        ok=True, message=message, entry=occupancy,
        detail={"deduplicated": deduplicated},
    )


@router.get("/occupancies", response_model=dict)
def list_occupancies(project_code: str = "", profile_id: int | None = None) -> dict[str, Any]:
    items = occupancy_service.list_occupancies(project_code=project_code, profile_id=profile_id)
    return {"items": items, "total": len(items)}


@router.get("/occupancies/{occupancy_id}", response_model=dict)
def get_occupancy(occupancy_id: int) -> dict[str, Any]:
    occupancy = occupancy_service.get_occupancy(occupancy_id)
    if occupancy is None:
        return ActionResult(ok=False, message=f"占用单 {occupancy_id} 不存在").model_dump()
    return occupancy


@router.post("/occupancies/reoccupy", response_model=ActionResult)
def reoccupy(payload: ReoccupyPayload) -> ActionResult:
    occupancy, message = occupancy_service.reoccupy(
        previous_occupancy_id=payload.previous_occupancy_id,
        start_point_id=payload.start_point_id,
        end_point_id=payload.end_point_id,
        applicant=payload.applicant,
        request_id=payload.request_id,
        remark=payload.remark,
    )
    if occupancy is None:
        return _fail(message)
    return _ok(message, entry=occupancy)


@router.post("/occupancies/{occupancy_id}/void", response_model=ActionResult)
def void_occupancy(occupancy_id: int) -> ActionResult:
    occupancy, message = occupancy_service.void_occupancy(occupancy_id)
    if occupancy is None:
        return _fail(message)
    return _ok(message, entry=occupancy)


@router.post("/profiles/{profile_id}/submission-check")
def submission_check(profile_id: int) -> dict[str, Any]:
    """提交剖面预演：查看端点版本差异、能否保留原选点、是否具备重新占用资格。"""
    return profile_service.evaluate_submission(profile_id)
