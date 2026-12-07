"""yarncone-04 · 乙口径失败测：纱批工作台的捻度格不得对封存批画成可编辑。

规则句：纱批归档后禁改捻度点。
本机现状（复现靶）：工作台把 `target_twist_cpm` 当成纯文本直出，
既没有归档只读态，也没有影子改口笺的展示；封存批的捻度格在页面上不带任何
只读标识，等于给了「可改」的落点。此测在修复前见红。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TWIST_CELL_JS = ROOT / "frontend" / "assets" / "js" / "lib" / "twistCell.js"
BENCH_JS = ROOT / "frontend" / "assets" / "js" / "views" / "MasterDetailBench.js"
FORMATTERS_JS = ROOT / "frontend" / "assets" / "js" / "lib" / "formatters.js"

_NODE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.window.YarnTwistCell;
if (!api || typeof api.stateFor !== 'function') {
  throw new Error('YarnTwistCell.stateFor 缺失');
}
const out = {
  archived: api.stateFor({ archived: 1, target_twist_cpm: 740 }, { readonly: true }),
  open: api.stateFor({ archived: 0, target_twist_cpm: 820.5 }, { readonly: false }),
  shadow: api.stateFor({ archived: 1, target_twist_cpm: 740 }, {
    readonly: true,
    shadow: { twist_cpm: 760, version: 2 },
  }),
};
process.stdout.write(JSON.stringify(out));
"""


def _node() -> str:
    node = shutil.which("node")
    if not node:
        pytest.fail("缺少 node，无法校验纱批工作台捻度格")
    return node


def test_archived_lot_twist_cell_is_readonly() -> None:
    """封存批的捻度格必须是只读，不能给出可编辑控件。"""
    assert TWIST_CELL_JS.exists(), "工作台缺少捻度格状态模块 twistCell.js"
    proc = subprocess.run(
        [_node(), "-e", _NODE_HARNESS, str(TWIST_CELL_JS)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    states = json.loads(proc.stdout)
    assert states["archived"]["readonly"] is True
    assert states["archived"]["editable"] is False
    assert states["open"]["editable"] is True
    assert states["open"]["readonly"] is False
    assert states["shadow"]["shadowPending"] is True
    assert states["shadow"]["officialCpm"] == 740


def test_bench_wires_readonly_guard_and_no_official_prefill() -> None:
    """工作台必须经 YarnTwistCell 判定可编辑性，不得直接放行编辑。"""
    src = BENCH_JS.read_text(encoding="utf-8")
    assert "YarnTwistCell" in src, "工作台未接入捻度格只读判定"
    assert "readonly" in src or "readOnly" in src
    assert "archived" in src
    assert "shadowPending" in src
    # 影子改口笺只能展示，不得回填成正式捻度
    formatters = FORMATTERS_JS.read_text(encoding="utf-8") if FORMATTERS_JS.exists() else ""
    assert not ("官方" in formatters and "shadow" in formatters)
