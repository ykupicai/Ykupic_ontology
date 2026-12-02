"""觸發條件_結構：格式檢查與 JSON 匯出（2026-12-01 起）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "core" / "tools"))
from ykkb import rules as rl  # noqa: E402
import rulebook_export  # noqa: E402

SPEC = rl.load_fields(ROOT)["trigger_structure"]


def test_valid_examples():
    ok = {"組合": "任一", "條件": [{"地區": "都市計畫區", "面積_公頃": "0.2", "門檻方向": "達"},
                                 {"使用分區": ["特定農業區"], "農地重劃": "是"}],
          "須人工判斷": "但書另查"}
    assert rl.validate_trigger(ok, SPEC) == []
    assert rl.validate_trigger({"須人工判斷": "全部人工"}, SPEC) == []


def test_invalid_examples():
    cases = [
        ("x", "對照表"),
        ({"條件": [{"面積_公頃": "1", "門檻方向": "達"}]}, "組合"),
        ({"組合": "全部", "條件": [{"面積_公頃": 1, "門檻方向": "達"}]}, "正數字串"),
        ({"組合": "全部", "條件": [{"面積_公頃": "1"}]}, "同時出現"),
        ({"組合": "全部", "條件": [{"地區": "都市"}]}, "地區"),
        ({"組合": "全部", "條件": [{"使用分區": "特定農業區"}]}, "文字清單"),
        ({"組合": "全部", "條件": [{"坡度": "30"}]}, "無法辨識"),
        ({"組合": "全部", "條件": []}, "非空清單"),
        ({}, "至少"),
        ({"組合": "全部", "條件": [{"地區": "不限"}], "備註": "x"}, "無法辨識的鍵"),
    ]
    for value, word in cases:
        msgs = rl.validate_trigger(value, SPEC)
        assert any(word in m for m in msgs), (value, msgs)


def test_route_and_use_keys():
    ok = {"組合": "全部", "條件": [{"辦理路徑": ["開發許可"], "用途": ["太陽光電", "儲能設施"]}]}
    assert rl.validate_trigger(ok, SPEC) == []
    for bad, word in [({"辦理路徑": "開發許可"}, "清單"), ({"用途": ["光電"]}, "值限"),
                      ({"用途": ["停車場", "停車場"]}, "不重複"), ({"辦理路徑": []}, "清單")]:
        msgs = rl.validate_trigger({"組合": "全部", "條件": [bad]}, SPEC)
        assert any(word in m for m in msgs), (bad, msgs)


def test_scale_threshold():
    ok = {"條件": [{"地區": "非都市"}], "組合": "全部", "規模門檻": [
        {"用途": ["學校"], "面積_公頃": "10", "門檻方向": "達"},
        {"用途": ["填海造地"], "固定路徑": "開發許可", "說明": "§11Ⅲ"},
        {"用途": ["其他"], "面積_公頃": "2", "門檻方向": "達"}]}
    assert rl.validate_trigger(ok, SPEC) == []
    assert rl.validate_trigger({"規模門檻": ok["規模門檻"]}, SPEC) == []
    cases = [
        ([{"用途": ["學校"], "面積_公頃": "10", "門檻方向": "達"}], "其他"),
        ([{"用途": ["其他"], "面積_公頃": "2", "門檻方向": "達"}, {"用途": ["其他"], "面積_公頃": "1", "門檻方向": "達"}], "已出現"),
        ([{"用途": ["其他"], "固定路徑": "開發許可"}], "說明"),
        ([{"用途": ["其他"], "固定路徑": "開發許可", "說明": "x", "面積_公頃": "2", "門檻方向": "達"}], "擇一"),
        ([{"用途": ["其他"], "面積_公頃": 2, "門檻方向": "達"}], "正數字串"),
        ([{"用途": ["光電"], "面積_公頃": "2", "門檻方向": "達"}, {"用途": ["其他"], "面積_公頃": "2", "門檻方向": "達"}], "值限"),
        ([{"用途": ["其他"], "面積_公頃": "2", "門檻方向": "達", "備註": "x"}], "無法辨識"),
    ]
    for scale, word in cases:
        msgs = rl.validate_trigger({"規模門檻": scale}, SPEC)
        assert any(word in m for m in msgs), (scale, msgs)


def test_json_only_filled_rules():
    rules = [{"rule_id": "A-1", "status": "active", "觸發條件": "t", rl.TRIGGER_FIELD: {"須人工判斷": "x"}},
             {"rule_id": "B-1", "status": "active", "觸發條件": "u"}]
    data = json.loads(rl.render_trigger_json(rules))
    assert [r["rule_id"] for r in data["rules"]] == ["A-1"]
    assert data["rules"][0][rl.TRIGGER_FIELD] == {"須人工判斷": "x"}


def test_repo_export_in_sync():
    path = ROOT / rl.EXPORT_DIR / rl.TRIGGER_JSON_NAME
    assert path.read_bytes() == rulebook_export.render_trigger(ROOT)
    ids = [r["rule_id"] for r in json.loads(path.read_text(encoding="utf-8"))["rules"]]
    assert {"WRA-002", "WRA-002-1", "SW-005-1", "SW-005-2", "SW-005-3"} <= set(ids)
