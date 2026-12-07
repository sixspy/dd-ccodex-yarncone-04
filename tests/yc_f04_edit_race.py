"""yarncone-04 · 争用失败测：两名档员同时改同一封存批的捻度。

规则句：纱批归档后禁改捻度点。
本机现状（复现靶）：归档批改捻度口直接 409 退出，两名档员并发各打一枪
两枪全红；而按乙口径，归档态改口只落影子捻度笺、正式捻度列零改，
两笔改口都应成功留痕。并发升正口则必须只放一笔（原子升正）。
"""
from __future__ import annotations

import asyncio

import pytest

import race_yc_f04_archive_twist as race
from _yc04_helpers import (
    SEED_TWIST,
    authed_client,
    official_twist,
    reset_archived_lot,
    set_archived,
    shadow_rows,
)


@pytest.fixture()
def archived_lot() -> int:
    return reset_archived_lot()


def test_two_archivists_both_land_shadow_notes(archived_lot: int) -> None:
    """并发双请求都应 200：归档态只写影子笺，正式列停 740。"""
    results = asyncio.run(
        race.run_double_twist(
            archived_lot, values=(760.0, 750.0), expected_shadow_version=None
        )
    )
    statuses = [status for status, _ in results]
    assert statuses == [200, 200], results
    for _, body in results:
        assert body.get("shadow") is True
        assert body.get("official_twist_cpm") == SEED_TWIST
    assert official_twist(archived_lot) == SEED_TWIST
    rows = shadow_rows(archived_lot)
    assert len(rows) == 1, "同一纱批只保留一张改口笺"
    assert int(rows[0]["version"]) == 2, "两笔改口都要留痕、版本单调递增"


def test_concurrent_promote_releases_only_once(archived_lot: int) -> None:
    """解封后并发升正：只许一笔把影子捻度原子写正。"""
    client = authed_client()
    resp = client.patch(
        f"/api/cones/{archived_lot}/twist", json={"twist_cpm": 760.0}
    )
    assert resp.status_code == 200, resp.text
    set_archived(archived_lot, False)
    results = asyncio.run(race.run_double_promote(archived_lot))
    statuses = sorted(status for status, _ in results)
    assert statuses == [200, 409], results
    assert official_twist(archived_lot) == 760.0
    assert shadow_rows(archived_lot) == []
    from backend.db import session

    with session() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM dye_timeline WHERE lot_id=? AND event_kind='twist_promote'",
            (archived_lot,),
        ).fetchone()["c"]
    assert n == 1
