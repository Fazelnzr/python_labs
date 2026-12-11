"""Автоматизовані інтеграційні та асинхронні API-тести для Лабораторної роботи №8 (Варіант 7).

Перевіряють:
1. Усі обов'язкові endpoints Варіанта 7:
   - POST /students
   - POST /subjects
   - POST /grades
   - GET  /students/{id}/grades
   - GET  /students/{id}/average
   - PATCH /grades/{id}
   - DELETE /grades/{id}
   - GET  /students?min_average={value}
2. Додаткові endpoints (GET/PATCH/DELETE студентів, GET дисциплін та їх статистики, POST /grades/batch, GET /grades, GET /statistics/overall, API versioning /api/v1).
3. Pydantic validation (422), коди статусу HTTP (200, 201, 204, 400, 404, 409, 422, 502, 504), фонові завдання (BackgroundTasks).
4. Асинхронний HTTP-клієнт HTTPX (`external_api.py`):
   - `asyncio.Task` + `asyncio.gather()`;
   - обмеження паралелізму через `asyncio.Semaphore`;
   - обробка `timeout` (`asyncio.wait_for`);
   - повторні спроби `retry` з `exponential backoff` при HTTP 503 та `httpx.ConnectError`.
"""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
import httpx
import pytest

from grading.api import AUDIT_EVENTS, app, get_session
from grading.exceptions import GradingDatabaseError, InvalidGradeError
from grading.external_api import (
    fetch_many_student_statistics,
    fetch_student_average,
    fetch_with_retry,
)


def test_root_and_openapi_metadata(api_client: TestClient) -> None:
    """Перевіряє кореневий endpoint GET / та наявність OpenAPI документації."""
    response = api_client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["variant"] == "7"
    assert body["status"] == "running"

    openapi_resp = api_client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    schema = openapi_resp.json()
    assert "/students" in schema["paths"]
    assert "/api/v1/students" in schema["paths"]
    assert "/students/{student_id}/average" in schema["paths"]


def test_full_variant7_rest_lifecycle(api_client: TestClient) -> None:
    """Перевіряє повний життєвий цикл ресурсів students, subjects, grades за Варіантом 7."""
    # 1. POST /students
    anna_resp = api_client.post(
        "/students",
        json={
            "full_name": "  Коваленко Анна Сергіївна  ",
            "group_name": "ПІ-21",
            "email": "anna@univ.ua",
        },
    )
    assert anna_resp.status_code == 201
    anna = anna_resp.json()
    assert anna["full_name"] == "Коваленко Анна Сергіївна"

    oleh_resp = api_client.post(
        "/students",
        json={"full_name": "Мельник Олег", "group_name": "ПІ-21", "email": "oleh@univ.ua"},
    )
    assert oleh_resp.status_code == 201
    oleh = oleh_resp.json()

    taras_resp = api_client.post(
        "/students",
        json={"full_name": "Шевченко Тарас", "group_name": "ПІ-22", "email": "taras@univ.ua"},
    )
    assert taras_resp.status_code == 201
    taras = taras_resp.json()

    # Duplicate email -> 409 Conflict
    dup_student = api_client.post(
        "/students",
        json={"full_name": "Інший Студент", "group_name": "ПІ-21", "email": "anna@univ.ua"},
    )
    assert dup_student.status_code == 409
    assert dup_student.json()["error"] == "DuplicateEntityError"

    # 2. POST /subjects
    py_resp = api_client.post(
        "/subjects",
        json={"code": "CS-101", "name": "Програмування на Python", "credits": 5},
    )
    assert py_resp.status_code == 201
    py_sub = py_resp.json()

    db_resp = api_client.post(
        "/subjects",
        json={"code": "CS-102", "name": "Реляційні бази даних", "credits": 4},
    )
    assert db_resp.status_code == 201
    db_sub = db_resp.json()

    # Duplicate subject code -> 409 Conflict
    dup_sub = api_client.post(
        "/subjects",
        json={"code": "CS-101", "name": "Дублікат", "credits": 3},
    )
    assert dup_sub.status_code == 409

    # 3. POST /grades (виставлення оцінок + фоновий аудит)
    g1_resp = api_client.post(
        "/grades",
        json={
            "student_id": anna["id"],
            "subject_id": py_sub["id"],
            "score": 96.0,
            "semester": 1,
            "assessment_type": "exam",
        },
    )
    assert g1_resp.status_code == 201
    g1 = g1_resp.json()
    assert g1["ects_letter"] == "A"
    assert g1["is_passing"] is True
    assert any("GRADE_CREATED" in event for event in AUDIT_EVENTS)

    g2_resp = api_client.post(
        "/grades",
        json={
            "student_id": anna["id"],
            "subject_id": db_sub["id"],
            "score": 90.0,
            "semester": 2,
            "assessment_type": "coursework",
        },
    )
    assert g2_resp.status_code == 201
    g2 = g2_resp.json()

    g3_resp = api_client.post(
        "/grades",
        json={
            "student_id": oleh["id"],
            "subject_id": py_sub["id"],
            "score": 72.0,
            "semester": 1,
            "assessment_type": "exam",
        },
    )
    assert g3_resp.status_code == 201
    g3 = g3_resp.json()

    # 4. GET /students/{id}/grades (без фільтрів і з query parameters)
    anna_grades_resp = api_client.get(f"/students/{anna['id']}/grades")
    assert anna_grades_resp.status_code == 200
    assert len(anna_grades_resp.json()) == 2

    filtered_grades_resp = api_client.get(
        f"/students/{anna['id']}/grades",
        params={"semester": 2, "assessment_type": "coursework", "min_score": 85.0},
    )
    assert filtered_grades_resp.status_code == 200
    assert len(filtered_grades_resp.json()) == 1
    assert filtered_grades_resp.json()[0]["id"] == g2["id"]

    # 5. GET /students/{id}/average
    avg_resp = api_client.get(f"/students/{anna['id']}/average")
    assert avg_resp.status_code == 200
    avg_data = avg_resp.json()
    assert avg_data["average_score"] == pytest.approx(93.0)
    assert avg_data["min_score"] == pytest.approx(90.0)
    assert avg_data["max_score"] == pytest.approx(96.0)
    assert avg_data["total_credits"] == 9
    assert avg_data["performance_level"] == "Відмінно (A)"
    assert avg_data["is_passing"] is True

    # Student with no grades -> average 0.0
    taras_avg = api_client.get(f"/students/{taras['id']}/average")
    assert taras_avg.status_code == 200
    assert taras_avg.json()["grades_count"] == 0

    # 6. PATCH /grades/{id}
    patch_resp = api_client.patch(
        f"/grades/{g3['id']}",
        json={"score": 84.0, "assessment_type": "retake"},
    )
    assert patch_resp.status_code == 200
    patched_g3 = patch_resp.json()
    assert patched_g3["score"] == pytest.approx(84.0)
    assert patched_g3["ects_letter"] == "B"
    assert patched_g3["assessment_type"] == "retake"
    assert any("GRADE_UPDATED" in event for event in AUDIT_EVENTS)

    # Empty PATCH payload -> 400 Bad Request
    empty_patch = api_client.patch(f"/grades/{g3['id']}", json={})
    assert empty_patch.status_code == 400

    # 7. GET /students?min_average={value} + sorting & filtering
    above_85 = api_client.get("/students", params={"min_average": 85.0})
    assert above_85.status_code == 200
    above_85_list = above_85.json()
    assert len(above_85_list) == 1
    assert above_85_list[0]["id"] == anna["id"]

    sorted_by_name = api_client.get(
        "/students",
        params={"sort_by": "full_name", "order": "asc", "group_name": "ПІ-21"},
    )
    assert sorted_by_name.status_code == 200
    assert [s["full_name"] for s in sorted_by_name.json()] == [
        "Коваленко Анна Сергіївна",
        "Мельник Олег",
    ]

    search_by_name_and_group = api_client.get(
        "/students",
        params={"name": "Мельник", "group_name": "ПІ-21", "sort_by": "id"},
    )
    assert search_by_name_and_group.status_code == 200
    assert len(search_by_name_and_group.json()) == 1

    # 8. DELETE /grades/{id}
    del_resp = api_client.delete(f"/grades/{g2['id']}")
    assert del_resp.status_code == 204
    assert any("GRADE_DELETED" in event for event in AUDIT_EVENTS)

    # Deleting same grade again -> 404 Not Found
    del_again = api_client.delete(f"/grades/{g2['id']}")
    assert del_again.status_code == 404


def test_secondary_endpoints_and_validation_errors(api_client: TestClient) -> None:
    """Перевіряє валідацію Pydantic (422), 404 помилки, /api/v1 маршрути, /grades/batch та статистику."""
    # Pydantic validation errors (422)
    assert api_client.post("/students", json={"full_name": "A", "group_name": "ПІ-21"}).status_code == 422
    assert api_client.post("/students", json={"full_name": "   ", "group_name": "ПІ-21"}).status_code == 422
    assert api_client.post("/students", json={"full_name": "Іван Франко", "email": "not-an-email"}).status_code == 422
    assert api_client.post("/subjects", json={"code": " ", "name": "Python", "credits": 4}).status_code == 422
    assert api_client.post("/subjects", json={"code": "CS-1", "name": "Python", "credits": 0}).status_code == 422
    assert (
        api_client.post(
            "/grades",
            json={"student_id": 1, "subject_id": 1, "score": 150.0},
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/grades",
            json={"student_id": 1, "subject_id": 1, "score": -5.0},
        ).status_code
        == 422
    )

    # Create student & subject via /api/v1 versioned prefix
    s_resp = api_client.post("/api/v1/students", json={"full_name": "Леся Українка", "group_name": "ПІ-23"})
    assert s_resp.status_code == 201
    sid = s_resp.json()["id"]

    assert api_client.get(f"/api/v1/students/{sid}").status_code == 200
    assert (
        api_client.patch(f"/api/v1/students/{sid}", json={"group_name": "ПІ-24"}).json()["group_name"]
        == "ПІ-24"
    )
    assert api_client.patch(f"/api/v1/students/{sid}", json={"full_name": " "}).status_code == 422

    sub_resp = api_client.post("/api/v1/subjects", json={"code": "MATH-1", "name": "Вища математика", "credits": 4})
    assert sub_resp.status_code == 201
    sub_id = sub_resp.json()["id"]

    assert len(api_client.get("/api/v1/subjects").json()) == 1
    assert api_client.get(f"/api/v1/subjects/{sub_id}").status_code == 200

    # Transactional batch endpoint POST /grades/batch
    batch_ok = api_client.post(
        "/grades/batch",
        json={
            "entries": [
                {"student_id": sid, "subject_id": sub_id, "score": 91.0, "semester": 1, "assessment_type": "exam"},
                {"student_id": sid, "subject_id": sub_id, "score": 87.0, "semester": 2, "assessment_type": "credit"},
            ]
        },
    )
    assert batch_ok.status_code == 201
    assert len(batch_ok.json()) == 2

    # Rollback when non-existent subject in batch -> 404 and count stays 2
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

    # Subject & Overall statistics
    sub_stats = api_client.get(f"/subjects/{sub_id}/statistics")
    assert sub_stats.status_code == 200
    assert sub_stats.json()["average"] == pytest.approx(89.0)

    overall = api_client.get("/statistics/overall")
    assert overall.status_code == 200
    assert overall.json()["count"] == 2

    # PATCH grade without score (only semester)
    grade_id = batch_ok.json()[0]["id"]
    sem_patch = api_client.patch(f"/grades/{grade_id}", json={"semester": 3})
    assert sem_patch.status_code == 200
    assert sem_patch.json()["semester"] == 3

    # 404 cases
    assert api_client.get("/students/9999").status_code == 404
    assert api_client.patch("/students/9999", json={"group_name": "ПІ-99"}).status_code == 404
    assert api_client.delete("/students/9999").status_code == 404
    assert api_client.get("/students/9999/grades").status_code == 404
    assert api_client.get("/students/9999/average").status_code == 404
    assert api_client.get("/subjects/9999").status_code == 404
    assert api_client.get("/subjects/9999/statistics").status_code == 404
    assert api_client.post("/grades", json={"student_id": 9999, "subject_id": sub_id, "score": 80.0}).status_code == 404
    assert api_client.post("/grades", json={"student_id": sid, "subject_id": 9999, "score": 80.0}).status_code == 404
    assert api_client.patch("/grades/9999", json={"score": 80.0}).status_code == 404

    # Delete student cascades grades
    assert api_client.delete(f"/students/{sid}").status_code == 204
    assert api_client.get("/grades").json() == []


def test_custom_exception_handlers_and_session_generator() -> None:
    """Перевіряє генератор get_session() та custom exception handlers для InvalidGradeError і GradingDatabaseError."""
    gen = get_session()
    db_sess = next(gen)
    assert db_sess is not None
    gen.close()

    @app.get("/_test/invalid-grade")
    async def _raise_invalid_grade() -> None:
        raise InvalidGradeError("Simulated invalid grade", score=120.0)

    @app.get("/_test/db-error")
    async def _raise_db_error() -> None:
        raise GradingDatabaseError("Simulated database failure")

    with TestClient(app) as local_client:
        r1 = local_client.get("/_test/invalid-grade")
        assert r1.status_code == 422
        assert r1.json()["error"] == "InvalidGradeError"

        r2 = local_client.get("/_test/db-error")
        assert r2.status_code == 400
        assert r2.json()["error"] == "GradingDatabaseError"


@pytest.mark.asyncio
async def test_async_batch_statistics_endpoint_with_httpx(async_api_client: httpx.AsyncClient) -> None:
    """Перевіряє асинхронний endpoint POST /students/statistics/batch через httpx.AsyncClient."""
    s1 = (await async_api_client.post("/students", json={"full_name": "Студент Перший", "group_name": "ПІ-21"})).json()
    s2 = (await async_api_client.post("/students", json={"full_name": "Студент Другий", "group_name": "ПІ-21"})).json()
    s3 = (await async_api_client.post("/students", json={"full_name": "Студент Третій", "group_name": "ПІ-22"})).json()
    sub = (await async_api_client.post("/subjects", json={"code": "ASYNC-1", "name": "Async Python", "credits": 5})).json()

    await async_api_client.post("/grades", json={"student_id": s1["id"], "subject_id": sub["id"], "score": 95.0})
    await async_api_client.post("/grades", json={"student_id": s2["id"], "subject_id": sub["id"], "score": 85.0})
    await async_api_client.post("/grades", json={"student_id": s3["id"], "subject_id": sub["id"], "score": 75.0})

    batch_resp = await async_api_client.post(
        "/students/statistics/batch",
        json={
            "student_ids": [s1["id"], s2["id"], s3["id"]],
            "max_concurrency": 2,
            "timeout_seconds": 5.0,
            "retry_attempts": 3,
        },
    )
    assert batch_resp.status_code == 200
    payload = batch_resp.json()
    assert payload["requested_count"] == 3
    assert payload["max_concurrency"] == 2
    assert payload["overall_batch_average"] == pytest.approx(85.0)
    assert [r["average_score"] for r in payload["results"]] == [95.0, 85.0, 75.0]

    # Non-existent student in batch returns 404
    missing_resp = await async_api_client.post(
        "/students/statistics/batch",
        json={"student_ids": [s1["id"], 9999], "max_concurrency": 2},
    )
    assert missing_resp.status_code == 404


@pytest.mark.asyncio
async def test_semaphore_concurrency_retry_and_timeout_logic() -> None:
    """Перевіряє обмеження паралелізму Semaphore, механізм retry при 503/RequestError та обробку timeout."""
    active_requests = 0
    peak_concurrency = 0
    attempts_per_url: dict[str, int] = {}

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_requests, peak_concurrency
        active_requests += 1
        peak_concurrency = max(peak_concurrency, active_requests)
        path = request.url.path
        attempts_per_url[path] = attempts_per_url.get(path, 0) + 1

        try:
            await asyncio.sleep(0.03)
            # Перші 2 спроби для студента 2 повертають тимчасову помилку 503 Service Unavailable
            if path.endswith("/2/average") and attempts_per_url[path] < 3:
                return httpx.Response(503, json={"detail": "Temporary overload"})
            # Перша спроба для студента 3 імітує мережевий збій ConnectError
            if path.endswith("/3/average") and attempts_per_url[path] == 1:
                raise httpx.ConnectError("Temporary socket glitch", request=request)

            sid = int(path.split("/")[2])
            return httpx.Response(
                200,
                json={
                    "student_id": sid,
                    "full_name": f"Student {sid}",
                    "group_name": "ПІ-21",
                    "grades_count": 2,
                    "average_score": 80.0 + sid,
                    "weighted_average_score": 80.0 + sid,
                    "min_score": 80.0,
                    "max_score": 80.0 + sid * 2,
                    "total_credits": 8,
                    "performance_level": "Добре (B/C)",
                    "is_passing": True,
                },
            )
        finally:
            active_requests -= 1

    mock_transport = httpx.MockTransport(mock_handler)
    results = await fetch_many_student_statistics(
        [1, 2, 3, 4, 5, 6],
        base_url="http://mock-service",
        max_concurrency=2,
        timeout_seconds=5.0,
        retry_attempts=3,
        base_delay=0.01,
        transport=mock_transport,
    )

    assert len(results) == 6
    assert peak_concurrency <= 2  # Semaphore суворо обмежив одночасні запити до 2
    assert attempts_per_url["/students/2/average"] == 3  # 2 невдалі 503 + 1 успішна
    assert attempts_per_url["/students/3/average"] == 2  # 1 ConnectError + 1 успішна

    # Direct fetch_student_average without semaphore + invalid args checks
    async with httpx.AsyncClient(transport=mock_transport) as direct_client:
        single = await fetch_student_average(direct_client, "http://mock-service", 1, semaphore=None)
        assert single["student_id"] == 1
        with pytest.raises(ValueError, match="attempts"):
            await fetch_with_retry(direct_client, "http://mock-service/students/1/average", attempts=0)

    with pytest.raises(ValueError, match="max_concurrency"):
        await fetch_many_student_statistics([1], max_concurrency=0)
    with pytest.raises(ValueError, match="timeout_seconds"):
        await fetch_many_student_statistics([1], timeout_seconds=0)

    # Exhausted retries on persistent 503
    async def always_503(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "Down"})

    with pytest.raises(httpx.HTTPStatusError):
        await fetch_many_student_statistics(
            [1, 2],
            base_url="http://down-service",
            retry_attempts=2,
            base_delay=0.005,
            transport=httpx.MockTransport(always_503),
        )

    # Exhausted retries on persistent ConnectError
    async def always_connect_error(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Unreachable", request=req)

    with pytest.raises(httpx.ConnectError):
        await fetch_many_student_statistics(
            [1],
            base_url="http://unreachable",
            retry_attempts=2,
            base_delay=0.005,
            transport=httpx.MockTransport(always_connect_error),
        )

    # Timeout test: повільний сервер викликає asyncio.TimeoutError
    async def slow_handler(_req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.3)
        return httpx.Response(200, json={})

    with pytest.raises(asyncio.TimeoutError):
        await fetch_many_student_statistics(
            [1, 2],
            base_url="http://slow-service",
            timeout_seconds=0.05,
            retry_attempts=1,
            transport=httpx.MockTransport(slow_handler),
        )


@pytest.mark.asyncio
async def test_batch_endpoint_error_mappings(monkeypatch: pytest.MonkeyPatch, async_api_client: httpx.AsyncClient) -> None:
    """Перевіряє мапінг TimeoutError -> 504 та Upstream HTTP/Network помилок -> 502 в endpoint /students/statistics/batch."""
    import grading.api as api_module

    async def fake_timeout(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
        raise asyncio.TimeoutError

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", fake_timeout)
    r_timeout = await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    assert r_timeout.status_code == 504

    async def fake_503(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
        req = httpx.Request("GET", "http://internal/students/1/average")
        resp = httpx.Response(503, request=req)
        raise httpx.HTTPStatusError("Service unavailable", request=req, response=resp)

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", fake_503)
    r_502 = await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    assert r_502.status_code == 502

    async def fake_net_err(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
        req = httpx.Request("GET", "http://internal/students/1/average")
        raise httpx.ConnectError("Connection refused", request=req)

    monkeypatch.setattr(api_module, "fetch_many_student_statistics", fake_net_err)
    r_net = await async_api_client.post("/students/statistics/batch", json={"student_ids": [1]})
    assert r_net.status_code == 502
