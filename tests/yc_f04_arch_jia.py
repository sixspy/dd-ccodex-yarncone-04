"""yarncone-04 · 甲口径失败测：归档批的正式捻度列须零改。

规则句：纱批归档后禁改捻度点。
本机现状（复现靶）：`update_twist_point` 只把空桩 `enforce()` 抛成 409，
既没有事务内归档锁，也没有任何留痕，封存批的改捻度口仍被当作「报错退出」，
一旦有人把桩换成静默 check，正式列即被改写。此测在修复前见红。
"""
from __future__ import annotations

import pytest

from backend.workflow.lifecycle import lot_health_snapshot
from _yc04_helpers import (
    SEED_TWIST,
    authed_client,
    official_twist,
    reset_archived_lot,
    shadow_rows,
)


@pytest.fixture()
def archived_lot() -> int:
    return reset_archived_lot()


def test_archived_twist_edit_never_rewrites_official_column(archived_lot: int) -> None:
    """封存批改捻度：正式 `target_twist_cpm` 必须停在 740（甲口径的硬底线）。"""
    client = authed_client()
    resp = client.patch(
        f"/api/cones/{archived_lot}/twist", json={"twist_cpm": 760.0}
    )
    assert resp.status_code == 200, resp.text
    assert official_twist(archived_lot) == SEED_TWIST
    body = resp.json()
    assert body.get("shadow") is True, "归档态改口只许落在影子捻度笺"
    assert body.get("official_twist_cpm") == SEED_TWIST
    rows = shadow_rows(archived_lot)
    assert len(rows) == 1
    assert rows[0]["twist_cpm"] == 760.0


def test_repeat_edits_keep_official_at_zero_change(archived_lot: int) -> None:
    client = authed_client()
    for value in (760.0, 755.0, 750.0):
        resp = client.patch(
            f"/api/cones/{archived_lot}/twist", json={"twist_cpm": value}
        )
        assert resp.status_code == 200, resp.text
    assert official_twist(archived_lot) == SEED_TWIST
    rows = shadow_rows(archived_lot)
    assert len(rows) == 1
    assert rows[0]["twist_cpm"] == 750.0
    assert int(rows[0]["version"]) >= 3


def test_lifecycle_reports_archived_twist_readonly(archived_lot: int) -> None:
    """生命周期服务的归档态不可缺位，否则封存批在工作台看起来仍可改。"""
    snap = lot_health_snapshot(archived_lot)
    assert snap["lot"]["archived"] == 1
    assert snap["archived"] is True
    assert snap["twist_readonly"] is True
    assert snap["official_twist_cpm"] == SEED_TWIST
    assert "归档" in "".join(snap["blockers"])


def test_open_lot_still_updates_official_column() -> None:
    """非归档批不受影响：正式列照常改写，且不残留影子笺。"""
    from _yc04_helpers import OPEN_TWIST, reset_open_lot

    lot_id = reset_open_lot()
    client = authed_client()
    resp = client.patch(f"/api/cones/{lot_id}/twist", json={"twist_cpm": 810.0})
    assert resp.status_code == 200, resp.text
    assert resp.json().get("shadow") is False
    assert official_twist(lot_id) == 810.0
    assert shadow_rows(lot_id) == []
    assert official_twist(lot_id) != OPEN_TWIST
