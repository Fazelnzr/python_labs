"""Integration and async tests for FastAPI REST endpoints and `/health`."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from grade_service.api import AUDIT_EVENTS, app, get_session
from grade_service.exceptions import GradingDatabaseError, InvalidGradeError
from grade_service.external_api import (
    fetch_many_student_statistics,
    fetch_student_average,
    fetch_with_retry,
)


def test_health_and_root_endpoints(api_client: TestClient) -> None:
    """Verify production `GET /health`, `GET /`, and OpenAPI schema generation."""
    health_resp = api_client.get("/health")
    assert health_resp.status_code == 200
    health_body = health_resp.json()
    assert health_body["status"] == "ok"
    assert health_body["version"] == "1.0.0"
    assert health_body["environment"] in {"development", "test", "staging", "production"}

    root_resp = api_client.get("/")
    assert root_resp.status_code == 200
    root_body = root_resp.json()
    assert root_body["package"] == "grade-service"
    assert root_body["variant"] == "7"
    assert root_body["health_url"] == "/health"

    openapi_resp = api_client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    paths = openapi_resp.json()["paths"]
    assert "/health" in paths
    assert "/students" in paths
    assert "/subjects" in paths
    assert "/grades" in paths
    assert "/students/{student_id}/average" in paths
    assert "/analytics/vectorized" in paths


def test_full_variant7_rest_lifecycle(api_client: TestClient) -> None:
    """Verify full Variant 7 REST lifecycle for students, subjects, grades, and sorting."""
    anna = api_client.post(
        "/students",
        json={
            "full_name": "  Коваленко Анна Сергіївна  ",
            "group_name": "ПІ-21",
            "email": "anna@univ.ua",
        },
    ).json()
    assert anna["full_name"] == "Коваленко Анна Сергіївна"

    oleh = api_client.post(
        "/students",
        json={"full_name": "Мельник Олег", "group_name": "ПІ-21", "email": "oleh@univ.ua"},
    ).json()
    taras = api_client.post(
        "/students",
        json={"full_name": "Шевченко Тарас", "group_name": "ПІ-22", "email": "taras@univ.ua"},
    ).json()

    assert (
        api_client.post(
            "/students",
            json={"full_name": "Дублікат", "group_name": "ПІ-21", "email": "anna@univ.ua"},
        ).status_code
        == 409
    )

    py_sub = api_client.post(
        "/subjects",
        json={"code": "CS-101", "name": "Програмування на Python", "credits": 5},
    ).json()
    db_sub = api_client.post(
        "/subjects",
        json={"code": "CS-102", "name": "Реляційні бази даних", "credits": 4},
    ).json()
    assert (
        api_client.post(
            "/subjects",
            json={"code": "CS-101", "name": "Дублікат", "credits": 3},
        ).status_code
        == 409
    )

    g1 = api_client.post(
        "/grades",
        json={
            "student_id": anna["id"],
            "subject_id": py_sub["id"],
            "score": 96.0,
            "semester": 1,
            "assessment_type": "exam",
        },
    ).json()
    assert g1["ects_letter"] == "A"
    assert any("GRADE_CREATED" in event for event in AUDIT_EVENTS)

    g2 = api_client.post(
        "/grades",
        json={
            "student_id": anna["id"],
            "subject_id": db_sub["id"],
            "score": 90.0,
            "semester": 2,
            "assessment_type": "coursework",
        },
    ).json()
    g3 = api_client.post(
        "/grades",
        json={
            "student_id": oleh["id"],
            "subject_id": py_sub["id"],
            "score": 72.0,
            "semester": 1,
            "assessment_type": "exam",
        },
    ).json()

    assert len(api_client.get(f"/students/{anna['id']}/grades").json()) == 2
    filtered = api_client.get(
        f"/students/{anna['id']}/grades",
        params={"semester": 2, "assessment_type": "coursework", "min_score": 85.0},
    ).json()
    assert len(filtered) == 1

    avg_data = api_client.get(f"/students/{anna['id']}/average").json()
    assert avg_data["average_score"] == pytest.approx(93.0)
    assert avg_data["min_score"] == pytest.approx(90.0)
    assert avg_data["max_score"] == pytest.approx(96.0)
    assert avg_data["performance_level"] == "Відмінно (A)"

    assert api_client.get(f"/students/{taras['id']}/average").json()["grades_count"] == 0

    patched = api_client.patch(
        f"/grades/{g3['id']}",
        json={"score": 84.0, "assessment_type": "retake"},
    ).json()
    assert patched["ects_letter"] == "B"
    assert api_client.patch(f"/grades/{g3['id']}", json={}).status_code == 400

    above_85 = api_client.get("/students", params={"min_average": 85.0}).json()
    assert [item["id"] for item in above_85] == [anna["id"]]

    sorted_by_name = api_client.get(
        "/students",
        params={"sort_by": "full_name", "order": "asc", "group_name": "ПІ-21"},
    ).json()
    assert len(sorted_by_name) == 2

    by_name_group = api_client.get(
        "/students",
        params={"name": "Мельник", "group_name": "ПІ-21", "sort_by": "id"},
    ).json()
    assert len(by_name_group) == 1

    vec_resp = api_client.post(
        "/analytics/vectorized",
        json={"scores": [96.0, 90.0, 84.0, 72.0], "threshold": 85.0},
    )
    assert vec_resp.status_code == 200
    assert vec_resp.json()["above_threshold_count"] == 2

    assert api_client.delete(f"/grades/{g2['id']}").status_code == 204
    assert api_client.delete(f"/grades/{g2['id']}").status_code == 404


def test_secondary_endpoints_validation_and_error_handlers(api_client: TestClient) -> None:
    """Verify Pydantic 422 checks, `/api/v1` prefix, batch rollback, and exception handlers."""
    assert api_client.post("/students", json={"full_name": "A"}).status_code == 422
    assert api_client.post("/students", json={"full_name": "   "}).status_code == 422
    assert api_client.post("/subjects", json={"code": " ", "name": "Py"}).status_code == 422
    assert (
        api_client.post(
            "/grades",
            json={"student_id": 1, "subject_id": 1, "score": 150.0},
        ).status_code
        == 422
    )

    s_resp = api_client.post(
        "/api/v1/students",
        json={"full_name": "Леся Українка", "group_name": "ПІ-23"},
    )
    sid = s_resp.json()["id"]
    assert api_client.get(f"/api/v1/students/{sid}").status_code == 200
    assert (
        api_client.patch(f"/api/v1/students/{sid}", json={"group_name": "ПІ-24"}).json()[
            "group_name"
        ]
        == "ПІ-24"
    )
    assert api_client.patch(f"/api/v1/students/{sid}", json={"full_name": " "}).status_code == 422

    sub_id = api_client.post(
        "/api/v1/subjects",
        json={"code": "MATH-1", "name": "Вища математика", "credits": 4},
    ).json()["id"]
    assert len(api_client.get("/api/v1/subjects").json()) == 1
    assert api_client.get(f"/api/v1/subjects/{sub_id}").status_code == 200

    batch_ok = api_client.post(
        "/grades/batch",
        json={
            "entries": [
                {"student_id": sid, "subject_id": sub_id, "score": 91.0},
                {"student_id": sid, "subject_id": sub_id, "score": 87.0},
            ]
        },
    )
    assert batch_ok.status_code == 201

    batch_fail = api_client.post(
        "/grades/batch",
        json={
            "entries": [
                {"student_id": sid, "subject_id": sub_id, "score": 77.0},
                {"student_id": sid, "subject_id": 9999, "score": 80.0},
            ]
        },
    )
    assert batch_fail.status_code == 404
    assert len(api_client.get("/grades").json()) == 2

    assert api_client.get(f"/subjects/{sub_id}/statistics").json()["average"] == pytest.approx(89.0)
    assert api_client.get("/statistics/overall").json()["count"] == 2

    grade_id = batch_ok.json()[0]["id"]
    assert api_client.patch(f"/grades/{grade_id}", json={"semester": 3}).json()["semester"] == 3

    for missing_url in [
        "/students/9999",
        "/students/9999/grades",
        "/students/9999/average",
        "/subjects/9999",
        "/subjects/9999/statistics",
    ]:
        assert api_client.get(missing_url).status_code == 404

    assert api_client.patch("/students/9999", json={"group_name": "ПІ-99"}).status_code == 404
    assert api_client.delete("/students/9999").status_code == 404
    assert (
        api_client.post(
            "/grades", json={"student_id": 9999, "subject_id": sub_id, "score": 80.0}
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/grades", json={"student_id": sid, "subject_id": 9999, "score": 80.0}
        ).status_code
        == 404
    )
    assert api_client.patch("/grades/9999", json={"score": 80.0}).status_code == 404

    assert api_client.delete(f"/students/{sid}").status_code == 204

    gen = get_session()
    assert next(gen) is not None
    gen.close()

    @app.get("/_test/invalid-grade")
    async def _raise_invalid_grade() -> None:
        raise InvalidGradeError("Simulated invalid grade", score=120.0)

    @app.get("/_test/db-error")
    async def _raise_db_error() -> None:
        raise GradingDatabaseError("Simulated database failure")

    assert api_client.get("/_test/invalid-grade").status_code == 422
    assert api_client.get("/_test/db-error").status_code == 400


@pytest.mark.asyncio
async def test_async_batch_statistics_and_retry_logic(
    async_api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify async `POST /students/statistics/batch`, `Semaphore`, `retry`, and `timeout`."""
    s1 = (
        await async_api_client.post(
            "/students", json={"full_name": "Студент Перший", "group_name": "ПІ-21"}
        )
    ).json()
    s2 = (
        await async_api_client.post(
            "/students", json={"full_name": "Студент Другий", "group_name": "ПІ-21"}
        )
    ).json()
    sub = (
        await async_api_client.post(
            "/subjects", json={"code": "ASYNC-1", "name": "Async Python", "credits": 5}
        )
    ).json()

    await async_api_client.post(
        "/grades", json={"student_id": s1["id"], "subject_id": sub["id"], "score": 95.0}
    )
    await async_api_client.post(
        "/grades", json={"student_id": s2["id"], "subject_id": sub["id"], "score": 85.0}
    )

    batch_resp = await async_api_client.post(
        "/students/statistics/batch",
        json={"student_ids": [s1["id"], s2["id"]], "max_concurrency": 2},
    )
    assert batch_resp.status_code == 200
    assert batch_resp.json()["overall_batch_average"] == pytest.approx(90.0)

    assert (
        await async_api_client.post(
            "/students/statistics/batch",
            json={"student_ids": [s1["id"], 9999]},
        )
    ).status_code == 404

    attempts: dict[str, int] = {}

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        attempts[path] = attempts.get(path, 0) + 1
        if path.endswith("/2/average") and attempts[path] == 1:
            return httpx.Response(503, json={"detail": "overload"})
        if path.endswith("/3/average") and attempts[path] == 1:
            raise httpx.ConnectError("transient", request=request)
        sid = int(path.split("/")[2])
        return httpx.Response(
            200,
            json={
                "student_id": sid,
                "full_name": f"S{sid}",
                "group_name": "ПІ-21",
                "grades_count": 1,
                "average_score": 88.0,
                "weighted_average_score": 88.0,
                "min_score": 88.0,
                "max_score": 88.0,
                "total_credits": 4,
                "performance_level": "Добре (B/C)",
                "is_passing": True,
            },
        )

    transport = httpx.MockTransport(mock_handler)
    res = await fetch_many_student_statistics(
        [1, 2, 3],
        base_url="http://mock",
        max_concurrency=2,
        base_delay=0.005,
        transport=transport,
    )
    assert len(res) == 3

    async with httpx.AsyncClient(transport=transport) as direct_client:
        single = await fetch_student_average(direct_client, "http://mock", 1, semaphore=None)
        assert single["student_id"] == 1
        with pytest.raises(ValueError, match="attempts"):
            await fetch_with_retry(direct_client, "http://mock/students/1/average", attempts=0)

    with pytest.raises(ValueError, match="max_concurrency"):
        await fetch_many_student_statistics([1], max_concurrency=0)
    with pytest.raises(ValueError, match="timeout_seconds"):
        await fetch_many_student_statistics([1], timeout_seconds=0)

    import grade_service.api as api_module

    async def _fake_timeout(*_a: object, **_kw: object) -> list[dict[str, object]]:
        await asyncio.sleep(0)
        raise TimeoutError

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", _fake_timeout)
    assert (
        await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    ).status_code == 504

    async def _fake_503(*_a: object, **_kw: object) -> list[dict[str, object]]:
        req = httpx.Request("GET", "http://internal/students/1/average")
        raise httpx.HTTPStatusError("err", request=req, response=httpx.Response(503, request=req))

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", _fake_503)
    assert (
        await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    ).status_code == 502

    async def _fake_net(*_a: object, **_kw: object) -> list[dict[str, object]]:
        raise httpx.ConnectError("down", request=httpx.Request("GET", "http://internal"))

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", _fake_net)
    assert (
        await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    ).status_code == 502
