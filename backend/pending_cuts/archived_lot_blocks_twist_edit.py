"""裁切：纱批归档后禁改捻度点

乙口径硬闸：归档批的改口只许落影子捻度笺，正式捻度列零改；
档案解封后由升正口原子写正。生产路径不得静默放行正式列改写。
"""

from __future__ import annotations

from typing import Any

RULE_LABEL = "纱批归档后禁改捻度点"


def check(context: dict[str, Any] | None = None) -> dict[str, Any]:
    """归档态判定：返回正式列是否可写、改口是否只落影子笺。"""
    ctx = context or {}
    archived = bool(ctx.get("archived"))
    return {
        "status": "archived_readonly" if archived else "open",
        "rule": RULE_LABEL,
        "module": "archived_lot_blocks_twist_edit",
        "archived": archived,
        "official_edit_allowed": not archived,
        "shadow_note_only": archived,
    }


def enforce(context: dict[str, Any]) -> None:
    """禁止归档批改写正式捻度列。"""
    if bool(context.get("archived")):
        raise ValueError(RULE_LABEL)
