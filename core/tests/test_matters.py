"""評估事項 × 辦理路徑對照表（rules/_matters.yaml）格式檢查與匯出（2026-12-02 起）。"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "core" / "tools"))
from ykkb import rules as rl  # noqa: E402

ROUTES = ["變更編定", "開發許可", "容許使用", "臨時使用", "都計變更", "興辦事業計畫變更", "農村社區土地重劃"]
BASE = {
    "routes": ROUTES, "statuses": ["適用", "不適用", "待查"],
    "roles": ["primary", "scope_support", "conditional_exception"],
    "matters": [{"代碼": "ENV-L1", "名稱": "第一級環敏", "路徑": {
        **{r: {"狀態": "待查", "理由": "缺原文"} for r in ROUTES},
        "變更編定": {"狀態": "適用", "規則": {"A-1": "primary"}, "核對依據": "§1"},
        "開發許可": {"狀態": "不適用", "理由": "§2 排除"}}}],
}
INDEX = {"A-1": ("national", "active"), "P-1": ("pending", "active"), "D-1": ("national", "deprecated")}


def test_valid():
    assert rl.validate_matters(BASE, INDEX) == []


def test_errors():
    def with_cell(route, cell):
        d = copy.deepcopy(BASE)
        d["matters"][0]["路徑"][route] = cell
        return d
    blank = copy.deepcopy(BASE)
    del blank["matters"][0]["路徑"]["臨時使用"]
    cases = [
        (blank, "不可留白"),
        (with_cell("變更編定", {"狀態": "適用", "規則": {"Z-9": "primary"}, "核對依據": "x"}), "不存在"),
        (with_cell("變更編定", {"狀態": "適用", "規則": {"P-1": "primary"}, "核對依據": "x"}), "已轉正"),
        (with_cell("變更編定", {"狀態": "適用", "規則": {"D-1": "primary"}, "核對依據": "x"}), "已轉正"),
        (with_cell("變更編定", {"狀態": "適用", "規則": {"A-1": "boss"}, "核對依據": "x"}), "角色"),
        (with_cell("變更編定", {"狀態": "適用", "規則": {"A-1": "primary"}}), "核對依據"),
        (with_cell("開發許可", {"狀態": "不適用"}), "理由"),
        (with_cell("開發許可", {"狀態": "待查", "理由": "x", "規則": {"A-1": "primary"}}), "不可列規則"),
        (with_cell("開發許可", {"狀態": "也許"}), "狀態須為"),
    ]
    for data, word in cases:
        msgs = rl.validate_matters(data, INDEX)
        assert any(word in m for m in msgs), (word, msgs)


def test_repo_matters_valid_and_exported():
    data = rl.load_matters(ROOT)
    index = {rf.rule_id: (rf.category, rf.data.get("status")) for rf in rl.load_all_rules(ROOT) if rf.data}
    assert rl.validate_matters(data, index) == []
    out = (ROOT / rl.EXPORT_DIR / rl.MATTERS_JSON_NAME).read_bytes()
    assert out == rl.render_matters_json(data).encode("utf-8")
    codes = [m["代碼"] for m in json.loads(out)["matters"]]
    assert {"ENV-L1", "ENV-L2", "SLOPE-MIN", "GREENBELT"} <= set(codes)
