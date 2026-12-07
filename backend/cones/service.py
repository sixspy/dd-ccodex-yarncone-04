"""纱批络筒核心业务：查询、时间线、米数登记、捻度维护。"""
from __future__ import annotations

from typing import Any

from backend.db import row_to_dict, session, utc_now
from backend.pending_cuts import archived_lot_blocks_twist_edit
from backend.pending_cuts import bobbin_misalign_blocks_meters
from backend.pending_cuts import finished_missing_dual_stamp
from backend.pending_cuts import lot_cross_vat_wrong_hang
from backend.pending_cuts import moisture_over_limit_blocks_winding
from backend.pending_cuts import up_down_meters_same_transaction


MOISTURE_WINDING_CAP = 7.5


class ConflictError(ValueError):
    """并发改口/升正冲突：调用方应 409 重试。"""


def list_lots(
    *,
    status: str | None = None,
    search: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if search:
        clauses.append("(lot_code LIKE ? OR color_name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id, lot_code, color_name, fiber_blend, target_twist_cpm, moisture_pct, "
        "colorfast_pending, archived, sale_grade, upper_meters, lower_meters, vat_code, "
        "dye_case_closed, status, created_at FROM yarn_lots "
        f"{where} ORDER BY created_at DESC LIMIT ?"
    )
    params.append(limit)
    with session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get_lot(lot_id: int) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return row_to_dict(row)


def get_lot_by_code(lot_code: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE lot_code=?", (lot_code,)).fetchone()
    return row_to_dict(row)


def timeline_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT id, lot_id, seq, event_kind, title, detail, occurred_at, actor "
            "FROM dye_timeline WHERE lot_id=? ORDER BY seq ASC, id ASC",
            (lot_id,),
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def append_timeline_event(
    conn,
    lot_id: int,
    event_kind: str,
    title: str,
    detail: str,
    actor: str,
) -> None:
    seq_row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM dye_timeline WHERE lot_id=?",
        (lot_id,),
    ).fetchone()
    seq = int(seq_row["n"])
    conn.execute(
        "INSERT INTO dye_timeline(lot_id,seq,event_kind,title,detail,occurred_at,actor) "
        "VALUES(?,?,?,?,?,?,?)",
        (lot_id, seq, event_kind, title, detail, utc_now(), actor),
    )


def preview_winding_gate(lot_id: int) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        return {"allowed": False, "reason": "纱批不存在"}
    moisture_check = moisture_over_limit_blocks_winding.check({"lot": lot})
    if lot["moisture_pct"] > MOISTURE_WINDING_CAP:
        return {
            "allowed": False,
            "reason": moisture_over_limit_blocks_winding.RULE_LABEL,
            "moisture_pct": lot["moisture_pct"],
            "pending_stub": moisture_check,
        }
    return {"allowed": True, "moisture_pct": lot["moisture_pct"]}


def record_winding_meters(
    lot_id: int,
    *,
    upper_meters: float,
    lower_meters: float,
    bobbin_aligned: bool,
    actor: str,
) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    gate = preview_winding_gate(lot_id)
    if not gate.get("allowed"):
        raise ValueError(gate.get("reason", "禁上络筒"))
    if not bobbin_aligned:
        stub = bobbin_misalign_blocks_meters.check({"lot_id": lot_id})
        raise ValueError(bobbin_misalign_blocks_meters.RULE_LABEL)
    txn_id = f"MET-{lot_id}-{utc_now()}"
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET upper_meters=?, lower_meters=?, meters_txn_id=?, "
            "status=? WHERE id=?",
            (upper_meters, lower_meters, txn_id, "wound", lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "winding",
            "络筒米数入账",
            f"上筒 {upper_meters:.1f} m / 下筒 {lower_meters:.1f} m 同笔 {txn_id}",
            actor,
        )
    alignment_stub = up_down_meters_same_transaction.check(
        {"txn_id": txn_id, "upper": upper_meters, "lower": lower_meters}
    )
    return {
        "ok": True,
        "meters_txn_id": txn_id,
        "alignment_stub": alignment_stub,
    }


def update_twist_point(
    lot_id: int,
    twist_cpm: float,
    actor: str,
    *,
    expected_shadow_version: int | None = None,
) -> dict[str, Any]:
    """改捻度点（乙口径）。

    归档批：正式 target_twist_cpm 零改，改口只落影子捻度笺；
    非归档批：正式列照常改写，且不残留影子笺。
    整个「读归档态—写库」在 BEGIN IMMEDIATE 事务内完成。
    """
    with session(immediate=True) as conn:
        row = conn.execute(
            "SELECT id, archived, target_twist_cpm FROM yarn_lots WHERE id=?",
            (lot_id,),
        ).fetchone()
        if not row:
            raise ValueError("纱批不存在")
        if row["archived"]:
            gate = archived_lot_blocks_twist_edit.check({"archived": True})
            if not gate["shadow_note_only"]:
                archived_lot_blocks_twist_edit.enforce({"archived": True})
            shadow = conn.execute(
                "SELECT id, version, twist_cpm FROM twist_shadow_notes WHERE lot_id=?",
                (lot_id,),
            ).fetchone()
            if expected_shadow_version is not None:
                current = int(shadow["version"]) if shadow else 0
                if current != expected_shadow_version:
                    raise ConflictError("影子捻度笺已被他人改写，请刷新后重试")
            now = utc_now()
            if shadow:
                version = int(shadow["version"]) + 1
                conn.execute(
                    "UPDATE twist_shadow_notes SET twist_cpm=?, version=?, actor=?, updated_at=? "
                    "WHERE lot_id=?",
                    (twist_cpm, version, actor, now, lot_id),
                )
            else:
                version = 1
                conn.execute(
                    "INSERT INTO twist_shadow_notes(lot_id,twist_cpm,version,actor,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (lot_id, twist_cpm, version, actor, now, now),
                )
            append_timeline_event(
                conn,
                lot_id,
                "twist_shadow",
                "捻度改口入影子笺",
                f"归档批改口 {twist_cpm:.2f} cpm 只落影子笺 v{version}，正式捻度保持 "
                f"{row['target_twist_cpm']:.2f} cpm",
                actor,
            )
            return {
                "ok": True,
                "shadow": True,
                "official_twist_cpm": float(row["target_twist_cpm"]),
                "shadow_twist_cpm": twist_cpm,
                "shadow_version": version,
            }
        conn.execute(
            "UPDATE yarn_lots SET target_twist_cpm=? WHERE id=?",
            (twist_cpm, lot_id),
        )
        conn.execute("DELETE FROM twist_shadow_notes WHERE lot_id=?", (lot_id,))
        append_timeline_event(
            conn,
            lot_id,
            "twist",
            "捻度点调整",
            f"目标捻度改为 {twist_cpm:.2f} cpm",
            actor,
        )
        return {
            "ok": True,
            "shadow": False,
            "official_twist_cpm": twist_cpm,
            "target_twist_cpm": twist_cpm,
        }


def promote_shadow_twist(lot_id: int, actor: str) -> dict[str, Any]:
    """档案解封后由影子捻度笺原子升正；并发升正只放一笔。"""
    with session(immediate=True) as conn:
        row = conn.execute(
            "SELECT id, archived, lot_code, target_twist_cpm FROM yarn_lots WHERE id=?",
            (lot_id,),
        ).fetchone()
        if not row:
            raise ValueError("纱批不存在")
        if row["archived"]:
            archived_lot_blocks_twist_edit.enforce({"archived": True})
        shadow = conn.execute(
            "SELECT id, twist_cpm, version FROM twist_shadow_notes WHERE lot_id=?",
            (lot_id,),
        ).fetchone()
        if not shadow:
            raise ConflictError("无待升正的影子捻度笺")
        old = float(row["target_twist_cpm"])
        new = float(shadow["twist_cpm"])
        conn.execute(
            "UPDATE yarn_lots SET target_twist_cpm=? WHERE id=?", (new, lot_id)
        )
        conn.execute("DELETE FROM twist_shadow_notes WHERE lot_id=?", (lot_id,))
        append_timeline_event(
            conn,
            lot_id,
            "twist_promote",
            "影子捻度升正",
            f"解封升正 v{int(shadow['version'])}：{old:.2f} cpm → {new:.2f} cpm",
            actor,
        )
        return {
            "ok": True,
            "shadow": False,
            "official_twist_cpm": new,
            "previous_twist_cpm": old,
            "promoted_version": int(shadow["version"]),
        }


def twist_state(lot_id: int) -> dict[str, Any]:
    """工作台/详情用的捻度态：归档只读 + 影子改口笺。"""
    with session() as conn:
        lot = conn.execute(
            "SELECT id, archived, target_twist_cpm FROM yarn_lots WHERE id=?",
            (lot_id,),
        ).fetchone()
        if not lot:
            return {}
        shadow = conn.execute(
            "SELECT twist_cpm, version, actor, updated_at FROM twist_shadow_notes WHERE lot_id=?",
            (lot_id,),
        ).fetchone()
    archived = bool(lot["archived"])
    gate = archived_lot_blocks_twist_edit.check({"archived": archived})
    return {
        "archived": archived,
        "readonly": archived,
        "editable": not archived,
        "official_twist_cpm": float(lot["target_twist_cpm"]),
        "shadow": (
            {
                "twist_cpm": float(shadow["twist_cpm"]),
                "version": int(shadow["version"]),
                "actor": shadow["actor"],
                "updated_at": shadow["updated_at"],
            }
            if shadow
            else None
        ),
        "gate": gate,
    }


def attach_vat(lot_id: int, vat_code: str, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    cross_stub = lot_cross_vat_wrong_hang.check({"lot": lot, "vat_code": vat_code})
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET vat_code=? WHERE id=?", (vat_code, lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "vat_hang",
            "挂缸登记",
            f"染缸 {vat_code} 挂批 {lot['lot_code']}",
            actor,
        )
    return {"ok": True, "vat_code": vat_code, "cross_vat_stub": cross_stub}


def mark_finished_dual_stamp(lot_id: int, dye_ok: bool, cone_ok: bool, actor: str) -> dict[str, Any]:
    stub = finished_missing_dual_stamp.check({"dye_ok": dye_ok, "cone_ok": cone_ok})
    if not (dye_ok and cone_ok):
        raise ValueError(finished_missing_dual_stamp.RULE_LABEL)
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("finished", lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "finish",
            "成品双戳齐全",
            "染色戳与络筒戳均已确认",
            actor,
        )
    return {"ok": True, "dual_stamp_stub": stub}


def lot_summary_cards() -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM yarn_lots GROUP BY status ORDER BY cnt DESC
            """
        ).fetchall()
    return [{"status": r["status"], "count": r["cnt"]} for r in rows]