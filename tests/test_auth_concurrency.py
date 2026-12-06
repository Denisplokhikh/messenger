"""Нагрузочная проверка авторизации: 10 и 20 одновременных пользователей.

bcrypt — синхронный и CPU-bound. В приложении он вызывается через
run_in_threadpool, поэтому конкурентные запросы не должны блокировать event loop
и должны выполняться параллельно (насколько позволяет CPU).

Важно: conftest включает TESTING=1, а в этом режиме SQLAlchemy использует
NullPool — каждый запрос открывает новое соединение с PostgreSQL. В Docker на
Windows одно такое подключение занимает ~2 секунды, поэтому абсолютные цифры
этих тестов больше про подключение к БД, чем про bcrypt. Чистые задержки
реального сервера меряет tests/bench_auth.py (по HTTP, с пулом соединений).

Запуск с отчётом по задержкам:

    .venv\\Scripts\\python.exe -m pytest tests/test_auth_concurrency.py -s -q
"""

import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Coroutine

import pytest
from httpx import AsyncClient

from app.utils.security import get_password_hash, verify_password

PASSWORD = "valid_password_123"
USER_COUNTS = (10, 20)

# Порог намеренно щедрый: тест проверяет, что сервер не завис и не сериализовал
# запросы, а не скорость конкретной CI-машины.
P95_LIMIT_SECONDS = 10.0


@dataclass
class CallResult:
    latency: float
    status_code: int | None
    error: str | None = None


def unique(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


async def _request_after(
    gate: asyncio.Event, make_request: Callable[[], Coroutine]
) -> CallResult:
    """Дожидается стартового сигнала и замеряет один запрос."""
    await gate.wait()
    started = time.perf_counter()
    try:
        response = await make_request()
        return CallResult(time.perf_counter() - started, response.status_code)
    except Exception as exc:  # noqa: BLE001 — для отчёта нужны любые сбои, а не падение теста
        return CallResult(time.perf_counter() - started, None, repr(exc))


async def _burst(requests: list[Callable[[], Coroutine]]) -> tuple[list[CallResult], float]:
    """Отправляет все запросы одновременно и возвращает результаты и общее время."""
    gate = asyncio.Event()
    tasks = [
        asyncio.create_task(_request_after(gate, make_request))
        for make_request in requests
    ]
    started = time.perf_counter()
    gate.set()
    results = await asyncio.gather(*tasks)
    return list(results), time.perf_counter() - started


def _percentile(sorted_values: list[float], p: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * p
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (
        position - lower
    )


def _report(name: str, results: list[CallResult], wall: float) -> dict[str, float]:
    latencies = sorted(result.latency for result in results)
    total = sum(latencies)
    p50 = _percentile(latencies, 0.50)
    p95 = _percentile(latencies, 0.95)
    statuses: dict[str, int] = {}
    for result in results:
        key = str(result.status_code) if result.error is None else "ERROR"
        statuses[key] = statuses.get(key, 0) + 1

    print(
        f"\n  {name}: {len(results)} запросов, статусы={statuses}\n"
        f"    wall={wall * 1000:.0f} мс, RPS={len(results) / wall:.1f}\n"
        f"    задержка: min={latencies[0] * 1000:.0f} мс, "
        f"p50={p50 * 1000:.0f} мс, p95={p95 * 1000:.0f} мс, "
        f"max={latencies[-1] * 1000:.0f} мс\n"
        f"    сумма последовательно={total * 1000:.0f} мс, "
        f"параллелизм x{total / wall:.1f}"
    )
    return {"wall": wall, "p50": p50, "p95": p95, "max": latencies[-1]}


@pytest.mark.parametrize("user_count", USER_COUNTS)
async def test_concurrent_register_and_login(
    client: AsyncClient, user_count: int
):
    """N пользователей одновременно регистрируются, затем одновременно логинятся."""
    print(f"\n=== Авторизация: {user_count} пользователей одновременно ===")

    users = [
        {
            "username": unique("load"),
            "email": f"{unique('load')}@example.com",
            "password": PASSWORD,
        }
        for _ in range(user_count)
    ]

    register_requests = [
        lambda payload=payload: client.post("/api/v1/auth/register", json=payload)
        for payload in users
    ]
    register_results, register_wall = await _burst(register_requests)
    register_stats = _report("Регистрация", register_results, register_wall)

    assert all(result.status_code == 201 for result in register_results), [
        (result.status_code, result.error) for result in register_results
    ]

    login_requests = [
        lambda payload=payload: client.post(
            "/api/v1/auth/login",
            data={
                "username": payload["username"],
                "password": payload["password"],
            },
        )
        for payload in users
    ]
    login_results, login_wall = await _burst(login_requests)
    login_stats = _report("Логин", login_results, login_wall)

    assert all(result.status_code == 200 for result in login_results), [
        (result.status_code, result.error) for result in login_results
    ]
    assert all(result.error is None for result in register_results + login_results)
    assert register_stats["p95"] < P95_LIMIT_SECONDS
    assert login_stats["p95"] < P95_LIMIT_SECONDS


@pytest.mark.parametrize("user_count", USER_COUNTS)
async def test_concurrent_login_only(client: AsyncClient, user_count: int):
    """Чистый замер логина: пользователи созданы заранее, N логинов стартуют вместе."""
    print(f"\n=== Только логин: {user_count} пользователей одновременно ===")

    users = [
        {
            "username": unique("login"),
            "email": f"{unique('login')}@example.com",
            "password": PASSWORD,
        }
        for _ in range(user_count)
    ]

    # Подготовка вне замера: пользователи должны уже существовать в БД.
    setup_requests = [
        lambda payload=payload: client.post("/api/v1/auth/register", json=payload)
        for payload in users
    ]
    setup_results, _ = await _burst(setup_requests)
    assert all(result.status_code == 201 for result in setup_results), [
        (result.status_code, result.error) for result in setup_results
    ]

    login_requests = [
        lambda payload=payload: client.post(
            "/api/v1/auth/login",
            data={
                "username": payload["username"],
                "password": payload["password"],
            },
        )
        for payload in users
    ]
    login_results, login_wall = await _burst(login_requests)
    stats = _report("Логин", login_results, login_wall)

    assert all(result.status_code == 200 for result in login_results), [
        (result.status_code, result.error) for result in login_results
    ]
    assert stats["p95"] < P95_LIMIT_SECONDS


async def test_concurrent_login_wrong_password(client: AsyncClient):
    """20 неверных паролей одновременно: bcrypt отрабатывает, ответы — 401, без 500."""
    print("\n=== Неверный пароль: 20 пользователей одновременно ===")

    users = [
        {
            "username": unique("bad"),
            "email": f"{unique('bad')}@example.com",
            "password": PASSWORD,
        }
        for _ in range(20)
    ]
    setup_results, _ = await _burst(
        [
            lambda payload=payload: client.post("/api/v1/auth/register", json=payload)
            for payload in users
        ]
    )
    assert all(result.status_code == 201 for result in setup_results)

    login_results, login_wall = await _burst(
        [
            lambda payload=payload: client.post(
                "/api/v1/auth/login",
                data={"username": payload["username"], "password": "not_the_password"},
            )
            for payload in users
        ]
    )
    stats = _report("Логин с неверным паролем", login_results, login_wall)

    assert all(result.status_code == 401 for result in login_results), [
        (result.status_code, result.error) for result in login_results
    ]
    assert stats["p95"] < P95_LIMIT_SECONDS


async def test_bcrypt_hashes_in_parallel():
    """20 bcrypt-хэшей одновременно: bcrypt отпускает GIL и масштабируется по ядрам."""
    print("\n=== bcrypt: 20 хэшей одновременно, без БД и HTTP ===")

    started = time.perf_counter()
    await asyncio.to_thread(get_password_hash, PASSWORD)
    single_time = time.perf_counter() - started

    count = 20
    started = time.perf_counter()
    hashes = await asyncio.gather(
        *(asyncio.to_thread(get_password_hash, PASSWORD) for _ in range(count))
    )
    wall = time.perf_counter() - started

    print(
        f"  один хэш: {single_time * 1000:.0f} мс\n"
        f"  20 параллельно: wall={wall * 1000:.0f} мс, "
        f"ускорение x{count * single_time / wall:.1f} (идеал — по числу ядер)"
    )

    # Соль случайная, поэтому все хэши должны быть разными
    assert len(set(hashes)) == count
    assert all(verify_password(PASSWORD, hashed) for hashed in hashes[:3])
    assert wall < P95_LIMIT_SECONDS
