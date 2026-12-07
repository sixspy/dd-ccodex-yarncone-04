"""yarncone-04 争用复现：以并发双请求对打归档批的改捻度口。

用法（独立运行，默认使用 YARNCONE_DB 指向的库）：
    python race_yc_f04_archive_twist.py
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Sequence

import httpx

LOGIN = {"username": "yarn01", "password": "yarn01"}


async def _login_and_gather(
    path_builder,
    n: int,
) -> list[tuple[int, Any]]:
    from backend.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        await client.post("/api/auth/login", json=LOGIN)

        async def attempt(i: int) -> tuple[int, Any]:
            resp = await path_builder(client, i)
            try:
                body: Any = resp.json()
            except Exception:  # pragma: no cover - 非 JSON 兜底
                body = {"raw": resp.text}
            return resp.status_code, body

        return list(await asyncio.gather(*(attempt(i) for i in range(n))))


async def run_double_twist(
    lot_id: int,
    values: Sequence[float] = (760.0, 750.0),
    *,
    expected_shadow_version: int | None = 0,
) -> list[tuple[int, Any]]:
    """同一归档批的改捻度口并发打两枪，返回 [(status, body), ...]。"""

    async def builder(client: httpx.AsyncClient, i: int):
        payload: dict[str, Any] = {"twist_cpm": float(values[i])}
        if expected_shadow_version is not None:
            payload["expected_shadow_version"] = expected_shadow_version
        return await client.patch(f"/api/cones/{lot_id}/twist", json=payload)

    return await _login_and_gather(builder, len(values))


async def run_double_promote(lot_id: int) -> list[tuple[int, Any]]:
    """归档态下同一改口笺的升正口并发打两枪。"""

    async def builder(client: httpx.AsyncClient, _i: int):
        return await client.post(f"/api/cones/{lot_id}/twist/promote")

    return await _login_and_gather(builder, 2)


def _bootstrap(lot_code: str = "YC-2602-15") -> int:
    from backend.config import db_path

    if not db_path().exists():
        from backend.db import init_db
        from backend.seed_loader import load_seed

        init_db()
        load_seed()
    from backend.db import session

    with session() as conn:
        row = conn.execute(
            "SELECT id FROM yarn_lots WHERE lot_code=?", (lot_code,)
        ).fetchone()
        if not row:
            raise SystemExit(f"种子批 {lot_code} 不存在，请先灌库")
        lot_id = int(row["id"])
        conn.execute(
            "UPDATE yarn_lots SET archived=1, target_twist_cpm=740.0 WHERE id=?",
            (lot_id,),
        )
        try:
            conn.execute("DELETE FROM twist_shadow_notes WHERE lot_id=?", (lot_id,))
        except Exception:
            pass
    return lot_id


if __name__ == "__main__":
    import time

    lot_id = _bootstrap()
    print(f"归档批 id={lot_id}，并发双请求开打 …")
    started = time.perf_counter()
    results = asyncio.run(run_double_twist(lot_id))
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    print(json.dumps({"elapsed_ms": elapsed, "results": results}, ensure_ascii=False, indent=2))
