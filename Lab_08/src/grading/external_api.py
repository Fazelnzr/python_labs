"""Асинхронний HTTP-клієнт (HTTPX) та паралельна агрегація статистики студентів (Варіант 7).

Реалізує:
- асинхронні HTTP-запити через `httpx.AsyncClient`;
- механізм повторних спроб (`retry`) з експоненційною затримкою (`exponential backoff`) при помилках мережі або HTTP 5xx;
- обмеження кількості одночасних запитів через `asyncio.Semaphore`;
- створення конкурентних задач через `asyncio.create_task()` (`asyncio.Task`);
- паралельне очікування результатів за допомогою `asyncio.gather()`;
- обмеження загального часу виконання пакетної операції через `asyncio.wait_for(..., timeout=...)`.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx


async def fetch_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    attempts: int = 3,
    base_delay: float = 0.05,
) -> dict[str, Any]:
    """Виконує GET-запит через `httpx.AsyncClient` із повторними спробами (retry + exponential backoff).

    Повторює спробу лише при тимчасових мережевих збоях (`httpx.RequestError`)
    або серверних помилках (`status_code >= 500` чи `429 Too Many Requests`).
    Клієнтські помилки (наприклад, `404 Not Found` або `422 Unprocessable Entity`) прокидаються одразу.
    """
    if attempts < 1:
        raise ValueError("Retry attempts must be >= 1")

    for attempt in range(1, attempts + 1):
        try:
            response = await client.get(url)
            if response.status_code >= 500 or response.status_code == 429:
                response.raise_for_status()
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data
        except httpx.HTTPStatusError as exc:
            is_retryable_status = exc.response.status_code >= 500 or exc.response.status_code == 429
            if not is_retryable_status or attempt == attempts:
                raise
            await asyncio.sleep(base_delay * (2 ** (attempt - 1)))
        except httpx.RequestError:
            if attempt == attempts:
                raise
            await asyncio.sleep(base_delay * (2 ** (attempt - 1)))

    raise RuntimeError("Unexpected retry loop termination")  # pragma: no cover


async def fetch_student_average(
    client: httpx.AsyncClient,
    base_url: str,
    student_id: int,
    *,
    semaphore: asyncio.Semaphore | None = None,
    attempts: int = 3,
    base_delay: float = 0.05,
) -> dict[str, Any]:
    """Отримує академічну статистику одного студента (`GET /students/{id}/average`) із контролем `Semaphore` та `retry`."""
    url = f"{base_url.rstrip('/')}/students/{student_id}/average"
    if semaphore is None:
        return await fetch_with_retry(
            client,
            url,
            attempts=attempts,
            base_delay=base_delay,
        )
    async with semaphore:
        return await fetch_with_retry(
            client,
            url,
            attempts=attempts,
            base_delay=base_delay,
        )


async def fetch_many_student_statistics(
    student_ids: list[int],
    *,
    base_url: str = "http://127.0.0.1:8000",
    max_concurrency: int = 3,
    timeout_seconds: float = 5.0,
    retry_attempts: int = 3,
    base_delay: float = 0.05,
    transport: httpx.AsyncBaseTransport | None = None,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Паралельно завантажує академічну статистику декількох студентів.

    Використовує:
    - `asyncio.Semaphore(max_concurrency)` для обмеження одночасних запитів;
    - `asyncio.create_task(...)` для планування кожної корутини як `asyncio.Task`;
    - `asyncio.gather(*tasks)` для конкурентного збору результатів;
    - `asyncio.wait_for(..., timeout=timeout_seconds)` для захисту від зависання.
    """
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be >= 1")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be > 0")

    semaphore = asyncio.Semaphore(max_concurrency)

    async def _run_batch(active_client: httpx.AsyncClient) -> list[dict[str, Any]]:
        tasks: list[asyncio.Task[dict[str, Any]]] = [
            asyncio.create_task(
                fetch_student_average(
                    active_client,
                    base_url,
                    student_id,
                    semaphore=semaphore,
                    attempts=retry_attempts,
                    base_delay=base_delay,
                ),
                name=f"fetch-student-stats-{student_id}",
            )
            for student_id in student_ids
        ]
        try:
            results = await asyncio.gather(*tasks)
            return list(results)
        except Exception:
            for pending_task in tasks:
                if not pending_task.done():
                    pending_task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    if client is not None:
        return await asyncio.wait_for(_run_batch(client), timeout=timeout_seconds)

    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as managed_client:
        return await asyncio.wait_for(_run_batch(managed_client), timeout=timeout_seconds)
