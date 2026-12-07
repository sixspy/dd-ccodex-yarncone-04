"""yarncone-04 夹具助手：归档批 YC-2602-15 的重置与直读。"""
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi.testclient import TestClient

from backend.db import session

SEED_LOT_CODE = "YC-2602-15"
SEED_TWIST = 740.0
NEIGHBOR_TWIST = 760.0
OPEN_LOT_CODE = "YC-2604-01"
OPEN_TWIST = 820.5


def lot_id_by_code(code: str = SEED_LOT_CODE) -> int:
    with session() as conn:
        row = conn.execute("SELECT id FROM yarn_lots WHERE lot_code=?", (code,)).fetchone()
    if not row:
        raise RuntimeError(f"夹具缺失种子批 {code}")
    return int(row["id"])


def _clear_shadow(conn: sqlite3.Connection, lot_id: int) -> None:
    # 影子表在修复前尚不存在；存在则清空，保证每个测试起点一致。
    try:
        conn.execute("DELETE FROM twist_shadow_notes WHERE lot_id=?", (lot_id,))
    except sqlite3.OperationalError:
        pass


def reset_archived_lot(
    code: str = SEED_LOT_CODE,
    twist: float = SEED_TWIST,
    *,
    archived: bool = True,
) -> int:
    """把种子批恢复成「已归档、正式捻度 740、无影子笺」的封存态。"""
    lot_id = lot_id_by_code(code)
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET archived=?, target_twist_cpm=?, status='shipped' WHERE id=?",
            (1 if archived else 0, twist, lot_id),
        )
        _clear_shadow(conn, lot_id)
    return lot_id


def reset_open_lot(code: str = OPEN_LOT_CODE, twist: float = OPEN_TWIST) -> int:
    lot_id = lot_id_by_code(code)
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET archived=0, target_twist_cpm=? WHERE id=?",
            (twist, lot_id),
        )
        _clear_shadow(conn, lot_id)
    return lot_id


def set_archived(lot_id: int, archived: bool) -> None:
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET archived=? WHERE id=?",
            (1 if archived else 0, lot_id),
        )


def official_twist(lot_id: int) -> float:
    with session() as conn:
        row = conn.execute(
            "SELECT target_twist_cpm FROM yarn_lots WHERE id=?", (lot_id,)
        ).fetchone()
    if not row:
        raise RuntimeError("纱批不存在")
    return float(row["target_twist_cpm"])


def shadow_rows(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        try:
            rows = conn.execute(
                "SELECT id, lot_id, twist_cpm, version, actor, created_at, updated_at "
                "FROM twist_shadow_notes WHERE lot_id=? ORDER BY id",
                (lot_id,),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [dict(r) for r in rows]


def login(client: TestClient) -> None:
    resp = client.post("/api/auth/login", json={"username": "yarn01", "password": "yarn01"})
    assert resp.status_code == 200, resp.text


def authed_client() -> TestClient:
    from backend.main import app

    client = TestClient(app)
    login(client)
    return client
