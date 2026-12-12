"""Async HTTPX client with `Task`, `gather`, `Semaphore`, `timeout`, and `retry`."""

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
    """Perform an async GET request with exponential backoff on 5xx/429/network errors."""
    if attempts < 1:
        raise ValueError("Retry attempts must be >= 1")

    for attempt in range(1, attempts + 1):
        try:
            response = await client.get(url)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data
        except httpx.HTTPStatusError as exc:
            is_retryable = exc.response.status_code >= 500 or exc.response.status_code == 429
            if not is_retryable or attempt == attempts:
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
    """Fetch `GET /students/{student_id}/average` with optional concurrency limit."""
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
    """Concurrently fetch statistics for multiple students via `asyncio.Task` + `gather`."""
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
