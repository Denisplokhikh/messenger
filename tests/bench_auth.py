"""Замер авторизации по HTTP: N пользователей одновременно.

Скрипт бьёт по уже запущенному серверу (uvicorn), а не по ASGI-транспорту,
поэтому в задержку входит реальная сеть, сериализация и работа пула БД.

Сервер должен быть запущен с доверием к X-Forwarded-For (как в docker-compose.yml):
    uvicorn app.main:app --proxy-headers --forwarded-allow-ips "*"

Каждому виртуальному пользователю выдаётся свой IP, чтобы не упираться
в лимиты 3/мин на регистрацию и 5/мин на логин.

Запуск:
    .venv\\Scripts\\python.exe tests\\bench_auth.py
    .venv\\Scripts\\python.exe tests\\bench_auth.py --users 10 20 --rounds 5
"""

import argparse
import asyncio
import itertools
import statistics
import time
import uuid

import httpx

PASSWORD = "valid_password_123"

# Счётчик и случайная база дают уникальный IP на каждый запрос и между запусками.
# Иначе повторные прогоны попадают в тот же bucket slowapi (3/мин на регистрацию).
_IP_COUNTER = itertools.count()
_IP_BASE = uuid.uuid4().int % (254**3)


def ip_for() -> str:
    """Уникальный валидный IPv4 на каждый запрос — свой rate-limit bucket."""
    value = (_IP_BASE + next(_IP_COUNTER)) % (254**3)
    third, remainder = divmod(value, 254 * 254)
    fourth, fifth = divmod(remainder, 254)
    return f"10.{third + 1}.{fourth + 1}.{fifth + 1}"


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * p
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


async def _timed(client: httpx.AsyncClient, request: dict) -> tuple[int | None, float, str | None]:
    started = time.perf_counter()
    try:
        response = await client.request(**request)
        return response.status_code, time.perf_counter() - started, None
    except Exception as exc:  # noqa: BLE001
        return None, time.perf_counter() - started, repr(exc)


async def burst(client: httpx.AsyncClient, requests: list[dict]) -> tuple[list, float]:
    """Все запросы ждут общего старта и уходят одновременно."""
    gate = asyncio.Event()

    async def run(request: dict):
        await gate.wait()
        return await _timed(client, request)

    tasks = [asyncio.create_task(run(request)) for request in requests]
    started = time.perf_counter()
    gate.set()
    results = await asyncio.gather(*tasks)
    return list(results), time.perf_counter() - started


def summarize(label: str, results: list, walls: list[float]) -> None:
    latencies = [latency for _, latency, _ in results]
    statuses: dict[str, int] = {}
    for status, _, error in results:
        key = str(status) if error is None else "ERROR"
        statuses[key] = statuses.get(key, 0) + 1
    p50 = percentile(latencies, 0.50)
    p95 = percentile(latencies, 0.95)
    avg_wall = statistics.mean(walls)
    print(
        f"  {label}: n={len(results)}, статусы={statuses}\n"
        f"    wall по раундам: avg={avg_wall * 1000:.0f} мс, "
        f"min={min(walls) * 1000:.0f}, max={max(walls) * 1000:.0f}\n"
        f"    задержка запроса: p50={p50 * 1000:.0f} мс, p95={p95 * 1000:.0f} мс, "
        f"min={min(latencies) * 1000:.0f}, max={max(latencies) * 1000:.0f}\n"
        f"    средний RPS по раундам={len(results) / sum(walls):.1f}"
    )


async def baseline(client: httpx.AsyncClient, count: int = 5) -> None:
    """Последовательные одиночные регистрации и логины — точка отсчёта."""
    register_latencies = []
    login_latencies = []
    for _ in range(count):
        name = f"base_{uuid.uuid4().hex[:10]}"
        headers = {"X-Forwarded-For": ip_for()}
        payload = {
            "username": name,
            "email": f"{name}@example.com",
            "password": PASSWORD,
        }
        started = time.perf_counter()
        response = await client.post("/api/v1/auth/register", json=payload, headers=headers)
        register_latencies.append(time.perf_counter() - started)
        assert response.status_code == 201, response.text

        started = time.perf_counter()
        response = await client.post(
            "/api/v1/auth/login",
            data={"username": name, "password": PASSWORD},
            headers={"X-Forwarded-For": ip_for()},
        )
        login_latencies.append(time.perf_counter() - started)
        assert response.status_code == 200, response.text

    print(
        f"  одна регистрация подряд: p50={statistics.median(register_latencies) * 1000:.0f} мс, "
        f"min={min(register_latencies) * 1000:.0f}, max={max(register_latencies) * 1000:.0f}"
    )
    print(
        f"  один логин подряд:       p50={statistics.median(login_latencies) * 1000:.0f} мс, "
        f"min={min(login_latencies) * 1000:.0f}, max={max(login_latencies) * 1000:.0f}"
    )


async def run(args: argparse.Namespace) -> None:
    limits = httpx.Limits(max_connections=max(args.users) + 10, max_keepalive_connections=10)
    async with httpx.AsyncClient(
        base_url=args.base_url, timeout=60.0, limits=limits
    ) as client:
        health = await client.get("/api/health")
        health.raise_for_status()
        print(f"Сервер: {args.base_url} {health.json()}")
        print(f"Раундов на каждый размер: {args.rounds}, пароль: {PASSWORD!r}\n")
        await baseline(client)
        print()

        for user_count in args.users:
            print(f"=== {user_count} одновременных пользователей ===")
            all_register_results: list = []
            all_login_results: list = []
            register_walls: list[float] = []
            login_walls: list[float] = []

            for round_no in range(args.rounds):
                users = [
                    {
                        "username": f"bench_{uuid.uuid4().hex[:10]}",
                        "email": f"bench_{uuid.uuid4().hex[:10]}@example.com",
                        "password": PASSWORD,
                        "ip": ip_for(),
                    }
                    for _ in range(user_count)
                ]

                register_requests = [
                    {
                        "method": "POST",
                        "url": "/api/v1/auth/register",
                        "json": {
                            "username": user["username"],
                            "email": user["email"],
                            "password": user["password"],
                        },
                        "headers": {"X-Forwarded-For": user["ip"]},
                    }
                    for user in users
                ]
                results, wall = await burst(client, register_requests)
                all_register_results.extend(results)
                register_walls.append(wall)

                login_requests = [
                    {
                        "method": "POST",
                        "url": "/api/v1/auth/login",
                        "data": {
                            "username": user["username"],
                            "password": user["password"],
                        },
                        "headers": {"X-Forwarded-For": user["ip"]},
                    }
                    for user in users
                ]
                results, wall = await burst(client, login_requests)
                all_login_results.extend(results)
                login_walls.append(wall)

                statuses = [status for status, _, _ in results]
                print(
                    f"  раунд {round_no + 1}: register wall={register_walls[-1] * 1000:.0f} мс, "
                    f"login wall={login_walls[-1] * 1000:.0f} мс, "
                    f"login статусы={statuses}"
                )

            summarize("Регистрация", all_register_results, register_walls)
            summarize("Логин", all_login_results, login_walls)
            print()

            bad = [
                (status, error)
                for status, _, error in all_register_results + all_login_results
                if error or status not in (200, 201)
            ]
            if bad:
                raise SystemExit(f"Ошибки запросов: {bad}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--users", nargs="+", type=int, default=[10, 20])
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
