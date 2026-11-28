"""控制点占用单与剖面编绘联动的端到端测试。

覆盖验收场景：
1. 按高程和复测时段查找可用测绘控制点；
2. 工程甲/乙各有同号测点 SP-A01，跨工程测点不可进入占用申请；
3. 起终点必须同坐标参考批次；同一张占用单并发提交只登记一次；
4. 同一剖面一次提交只有一套起终点生效；开始编绘消耗占用单；
5. 复测坐标变更（0.25m）后，重新提交剖面可看到端点版本差异与重新占用资格；
6. 重新占点后新占用单生效、原单作废，剖面可再次提交。
"""
from __future__ import annotations

import copy
import threading

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)

PROJ_A = "PROJ-0001"
PROJ_B = "PROJ-0002"

RESET_TABLES = [
    "survey_point",
    "survey_point_version",
    "control_point_occupancy",
    "profile_section",
]


@pytest.fixture
def isolated_domain():
    """每个用例前后还原占点领域相关表，避免复测版本累积污染其他用例。"""
    backup = {name: copy.deepcopy(store.rows(name)) for name in RESET_TABLES}
    yield
    for name in RESET_TABLES:
        store._tables[name] = backup[name]


def _point(project_code: str, code: str) -> dict:
    from app.services.survey_control import SurveyControlService

    point = SurveyControlService().find_point_in_project(project_code, code)
    assert point is not None, f"{project_code} 缺少测点 {code}"
    return point


def _make_profile(code: str = "PM-TEST-1") -> dict:
    rows = store.rows("profile_section")
    profile = {
        "id": store.next_id("profile_section"),
        "status": "待编绘", "pending": True, "abnormal": False,
        "剖面编号": code, "所属项目": PROJ_A,
        "剖面起点": "SP-A01", "剖面终点": "SP-A02",
        "水平比例尺": "1:500", "垂直比例尺": "1:200",
        "编绘人": "王制图", "备注说明": "占点联动测试剖面",
    }
    rows.append(profile)
    return profile


class TestAvailableControlPoints:
    def test_filter_by_elevation_and_resurvey_period(self, isolated_domain):
        response = client.post("/api/control-points/available", json={
            "project_code": PROJ_A,
            "elevation_min": 15.0,
            "resurvey_period": "2026-09上旬",
        })
        assert response.status_code == 200
        data = response.json()
        codes = [item["测点编号"] for item in data["items"]]
        assert "SP-A01" in codes          # 高程 15.20 命中
        assert "SP-A02" not in codes      # 高程 14.60 被区间过滤
        assert all(item["占用状态"] == "可用" for item in data["items"])

    def test_elevation_range_excludes_all(self, isolated_domain):
        response = client.post("/api/control-points/available", json={
            "project_code": PROJ_A, "elevation_min": 99.0,
        })
        assert response.json()["total"] == 0

    def test_project_scope_isolates_same_code_point(self, isolated_domain):
        a = client.post("/api/control-points/available", json={"project_code": PROJ_A}).json()
        b = client.post("/api/control-points/available", json={"project_code": PROJ_B}).json()
        a_codes = {(i["测点编号"], i["所属项目"]) for i in a["items"]}
        b_codes = {(i["测点编号"], i["所属项目"]) for i in b["items"]}
        assert ("SP-A01", PROJ_A) in a_codes
        assert ("SP-A01", PROJ_B) in b_codes
        assert a_codes.isdisjoint(b_codes)


class TestOccupancyRules:
    def test_reject_point_from_other_project(self, isolated_domain):
        profile = _make_profile()
        foreign = _point(PROJ_B, "SP-A01")  # 工程乙的同号测点
        start = _point(PROJ_A, "SP-A01")
        response = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": foreign["id"],
            "applicant": "王制图", "request_id": "req-cross-project",
        })
        data = response.json()
        assert data["ok"] is False
        assert "其他工程" in data["message"]
        assert store.rows("control_point_occupancy") == []

    def test_reject_different_coord_batches(self, isolated_domain):
        profile = _make_profile()
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        # 把终点改到新批次，制造跨批次端点
        end["坐标参考批次"] = "CB-2026-02"
        response = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": "req-mixed-batch",
        })
        data = response.json()
        assert data["ok"] is False
        assert "坐标参考批次不一致" in data["message"]

    def test_same_request_id_is_idempotent(self, isolated_domain):
        profile = _make_profile()
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        payload = {
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": "req-idem-1",
        }
        first = client.post("/api/control-points/occupancies", json=payload).json()
        second = client.post("/api/control-points/occupancies", json=payload).json()
        assert first["ok"] is True and second["ok"] is True
        assert first["entry"]["id"] == second["entry"]["id"]
        assert second["detail"]["deduplicated"] is True
        assert len(store.rows("control_point_occupancy")) == 1

    def test_concurrent_duplicate_submission_registers_once(self, isolated_domain):
        profile = _make_profile()
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        results: list[dict] = []
        barrier = threading.Barrier(2)

        def submit() -> None:
            barrier.wait()
            resp = client.post("/api/control-points/occupancies", json={
                "project_code": PROJ_A, "profile_id": profile["id"],
                "start_point_id": start["id"], "end_point_id": end["id"],
                "applicant": "王制图",  # 不带 request_id，走服务端兜底幂等键
            })
            results.append(resp.json())

        threads = [threading.Thread(target=submit) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        occupancies = store.rows("control_point_occupancy")
        assert len(occupancies) == 1, "两名制图员同时提交同一张单只能登记一次端点占用"
        assert all(item["ok"] for item in results)
        assert len({item["entry"]["id"] for item in results}) == 1

    def test_one_profile_only_one_effective_endpoint_pair(self, isolated_domain):
        profile = _make_profile()
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        first = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": "req-pair-1",
        }).json()
        assert first["ok"] is True
        second = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "李制图", "request_id": "req-pair-2",
        }).json()
        assert second["ok"] is False
        assert "只有一套起终点生效" in second["message"]

    def test_occupied_point_cannot_be_taken_by_other_profile(self, isolated_domain):
        profile_1 = _make_profile("PM-TEST-1")
        profile_2 = _make_profile("PM-TEST-2")
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile_1["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": "req-hold-1",
        })
        blocked = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile_2["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "李制图", "request_id": "req-hold-2",
        }).json()
        assert blocked["ok"] is False
        assert "已被占用单" in blocked["message"]


class TestProfileDraftingAndResurvey:
    def _occupancy(self, profile: dict, request_id: str = "req-flow") -> dict:
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        data = client.post("/api/control-points/occupancies", json={
            "project_code": PROJ_A, "profile_id": profile["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": request_id,
        }).json()
        assert data["ok"] is True, data["message"]
        return data["entry"]

    def test_start_drafting_consumes_occupancy(self, isolated_domain):
        profile = _make_profile()
        occupancy = self._occupancy(profile)
        assert occupancy["状态"] == "已占用"

        resp = client.post(f"/api/profile_section/{profile['id']}/actions",
                           json={"action": "开始编绘"})
        assert resp.json()["ok"] is True
        stored = client.get(f"/api/control-points/occupancies/{occupancy['id']}").json()
        assert stored["状态"] == "已消耗"
        profile_row = client.get(f"/api/profile_section/{profile['id']}").json()
        assert profile_row["status"] == "编绘中"
        assert profile_row["占用单编号"] == occupancy["占用单编号"]
        assert profile_row["起点快照"]["版本号"] == 1

    def test_cannot_start_drafting_without_occupancy(self, isolated_domain):
        profile = _make_profile()
        resp = client.post(f"/api/profile_section/{profile['id']}/actions",
                           json={"action": "开始编绘"})
        data = resp.json()
        assert data["ok"] is False
        assert "占用单" in data["message"]

    def test_submit_keeps_original_points_when_coords_unchanged(self, isolated_domain):
        profile = _make_profile()
        occupancy = self._occupancy(profile)
        client.post(f"/api/profile_section/{profile['id']}/actions",
                    json={"action": "开始编绘"})

        check = client.post(
            f"/api/control-points/profiles/{profile['id']}/submission-check").json()
        assert check["can_submit"] is True
        assert check["重新占用资格"] is False
        assert all(e["坐标是否变更"] is False for e in check["endpoints"])

        submit = client.post(f"/api/profile_section/{profile['id']}/actions",
                             json={"action": "提交剖面"}).json()
        assert submit["ok"] is True
        assert submit["entry"]["status"] == "已提交"
        assert submit["detail"]["can_submit"] is True
        assert occupancy["占用单编号"] in submit["detail"]["占用单编号"]

    def test_resurvey_change_forces_reoccupancy_then_resubmit(self, isolated_domain):
        profile = _make_profile()
        occupancy = self._occupancy(profile)
        start = _point(PROJ_A, "SP-A01")

        # 开始编绘，占用单被消耗
        client.post(f"/api/profile_section/{profile['id']}/actions",
                    json={"action": "开始编绘"})

        # 复测更正到达：SP-A01 坐标变化 0.25m，启用新的坐标参考批次
        resurvey = client.post("/api/control-points/resurvey", json={
            "point_id": start["id"],
            "coord_x": "512400.250", "coord_y": "3456900.000", "elevation": "15.20",
            "coord_batch": "CB-2026-02", "resurvey_period": "2026-09下旬",
            "remark": "复测坐标迟到，X 方向修正 0.25m",
        }).json()
        assert resurvey["ok"] is True
        assert resurvey["detail"]["坐标是否变更"] is True
        # 工程乙同号测点不受影响
        twin = _point(PROJ_B, "SP-A01")
        assert twin["坐标X(m)"] == "520300.000"
        assert twin["当前版本号"] == 1

        # 原占用单自动进入待重新占点
        stored = client.get(f"/api/control-points/occupancies/{occupancy['id']}").json()
        assert stored["状态"] == "待重新占点"
        assert stored["待重新占点"] is True

        # 重新发起剖面提交：看到端点版本差异与重新占用资格，且不能保留原选点
        check = client.post(
            f"/api/control-points/profiles/{profile['id']}/submission-check").json()
        assert check["can_submit"] is False
        assert check["重新占用资格"] is True
        assert "CB-2026-02" in check["待重新占点原因"] or "待重新占点" in check["message"]
        start_view = next(e for e in check["endpoints"] if e["端点"] == "起点")
        assert start_view["占用时版本号"] == 1
        assert start_view["当前版本号"] == 2
        assert start_view["坐标是否变更"] is True
        end_view = next(e for e in check["endpoints"] if e["端点"] == "终点")
        assert end_view["坐标是否变更"] is False

        submit = client.post(f"/api/profile_section/{profile['id']}/actions",
                             json={"action": "提交剖面"}).json()
        assert submit["ok"] is False
        assert "重新占点" in submit["message"]
        assert client.get(f"/api/profile_section/{profile['id']}").json()["status"] == "编绘中"

        # 重新占点：按最新批次选择端点（SP-A02 也需要与 SP-A01 同批次，先复测到同批次）
        end = _point(PROJ_A, "SP-A02")
        client.post("/api/control-points/resurvey", json={
            "point_id": end["id"],
            "coord_x": "512560.000", "coord_y": "3456960.000", "elevation": "14.60",
            "coord_batch": "CB-2026-02", "resurvey_period": "2026-09下旬",
            "remark": "同批次复核，坐标不变",
        })
        reoccupy = client.post("/api/control-points/occupancies/reoccupy", json={
            "previous_occupancy_id": occupancy["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图", "request_id": "req-reoccupy-1",
        }).json()
        assert reoccupy["ok"] is True, reoccupy["message"]
        new_occupancy = reoccupy["entry"]
        assert new_occupancy["id"] != occupancy["id"]
        assert new_occupancy["坐标参考批次"] == "CB-2026-02"
        assert new_occupancy["起点快照"]["版本号"] == 2

        old_stored = client.get(f"/api/control-points/occupancies/{occupancy['id']}").json()
        assert old_stored["状态"] == "已作废"

        # 新占用单生效后剖面可再次提交并保留新选点
        profile_row = client.get(f"/api/profile_section/{profile['id']}").json()
        assert profile_row["占用单id"] == new_occupancy["id"]
        second_check = client.post(
            f"/api/control-points/profiles/{profile['id']}/submission-check").json()
        assert second_check["can_submit"] is True
        resubmit = client.post(f"/api/profile_section/{profile['id']}/actions",
                               json={"action": "提交剖面"}).json()
        assert resubmit["ok"] is True
        assert resubmit["entry"]["status"] == "已提交"
        assert resubmit["entry"]["提交结论"] == "保留原选点"

    def test_reoccupy_rejected_when_not_stale(self, isolated_domain):
        profile = _make_profile()
        occupancy = self._occupancy(profile)
        start = _point(PROJ_A, "SP-A01")
        end = _point(PROJ_A, "SP-A02")
        resp = client.post("/api/control-points/occupancies/reoccupy", json={
            "previous_occupancy_id": occupancy["id"],
            "start_point_id": start["id"], "end_point_id": end["id"],
            "applicant": "王制图",
        }).json()
        assert resp["ok"] is False
        assert "不满足重新占点条件" in resp["message"]

    def test_point_versions_records_every_resurvey(self, isolated_domain):
        start = _point(PROJ_A, "SP-A01")
        client.post("/api/control-points/resurvey", json={
            "point_id": start["id"],
            "coord_x": "512400.250", "coord_y": "3456900.000", "elevation": "15.20",
            "coord_batch": "CB-2026-02", "resurvey_period": "2026-09下旬",
        })
        versions = client.get(f"/api/control-points/points/{start['id']}/versions").json()
        assert versions["total"] == 2
        assert [v["版本号"] for v in versions["versions"]] == [1, 2]
        assert versions["point"]["当前版本号"] == 2
