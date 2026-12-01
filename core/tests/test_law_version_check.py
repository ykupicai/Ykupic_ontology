"""law_version_check：官方日期解析、狀態判定、結果檔、待重核標記（不連網）。"""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "tools"))
sys.path.insert(0, str(ROOT / "core"))
import law_version_check as lv  # noqa: E402
from ykkb import rules as rl  # noqa: E402


@pytest.mark.parametrize("html,expected", [
    ("<td>修正日期：</td><td>民國 115 年 01 月 14 日</td>", (date(2026, 1, 14), "修正日期")),
    ("公布日期：\t民國 104 年 02 月 04 日", (date(2015, 2, 4), "公布日期")),
    ("公發布日：民國 111 年 05 月 20 日", (date(2022, 5, 20), "公發布日")),
    ("發文日期 108/12/17 發文文號 農企字第1080013640號", (date(2019, 12, 17), "發文日期")),
    ("發文日期：中華民國114年11月3日", (date(2025, 11, 3), "發文日期")),
    ("修正日期 &#x6C11;&#x570B; 114 &#x5E74; 07 &#x6708; 09 &#x65E5;", (date(2025, 7, 9), "修正日期")),
    ("沒有日期", (None, "")),
])
def test_page_date(html, expected):
    assert lv.page_date(html) == expected


def test_modified_date_preferred_over_publish():
    assert lv.page_date("公布日期：民國 90 年 1 月 1 日 修正日期：民國 100 年 2 月 3 日")[1] == "修正日期"


def test_compare():
    d1, d2 = date(2020, 1, 1), date(2021, 1, 1)
    assert lv.compare("", d1, d1) == "無官方網址"
    assert lv.compare("u", None, d1) == "抓取失敗"
    assert lv.compare("u", d1, None) == "無基準日"
    assert lv.compare("u", d2, d1) == "官方已更新"
    assert lv.compare("u", d1, d1) == "一致"


def make_repo(tmp_path, rows):
    (tmp_path / "law_sources").mkdir()
    (tmp_path / "exports").mkdir()
    head = "法規代碼,法規名稱,官方網址,最新修正或發布日期,rule_id\n"
    (tmp_path / lv.LIST_REL).write_text("﻿" + head + "".join(",".join(r) + "\n" for r in rows), encoding="utf-8")
    return tmp_path


def test_check_and_write(tmp_path):
    repo = make_repo(tmp_path, [
        ("A1", "甲法", "http://a", "民國 110 年 01 月 01 日", "AAA-1;AAA-2"),
        ("B1", "乙法", "http://b", "民國 110 年 01 月 01 日", "BBB-1"),
        ("C1", "丙法", "http://c", "110/1/1", "CCC-1"),
        ("D1", "丁要點", "http://d", "110/1/1", "DDD-1"),
        ("E1", "戊計畫", "", "", ""),
    ])
    pages = {"http://a": "修正日期：民國 112 年 3 月 4 日", "http://b": "修正日期：民國 110 年 1 月 1 日"}

    def fake(url):
        if url == "http://c":
            raise OSError("boom")
        if url == "http://d":
            raise lv.NeedsManual("官方來源為 PDF 檔，需人工核對")
        return pages[url]

    res = lv.check(repo, fetcher=fake, today=date(2026, 12, 1), pause=0)
    st = {r["法規代碼"]: r["狀態"] for r in res}
    assert st == {"A1": "官方已更新", "B1": "一致", "C1": "抓取失敗", "D1": "需人工核對", "E1": "無官方網址"}
    out = lv.write_result(res, repo)
    text = out.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == ",".join(lv.FIELDS)
    assert "2023-03-04" in text and "2026-12-01" in text


class FakeRF:
    def __init__(self, path, data):
        self.path, self.data, self.category = path, data, "national"

    @property
    def rule_id(self):
        return self.data["rule_id"]


def test_mark_rules_idempotent(tmp_path, monkeypatch):
    p = tmp_path / "AAA-1.yaml"
    data = {"rule_id": "AAA-1", "核對狀態": "已核對(原文)", "source_url": None}
    monkeypatch.setattr(rl, "load_all_rules", lambda repo: [FakeRF(p, dict(data))])
    written = {}
    monkeypatch.setattr(rl, "dump_rule", lambda d: (written.update(d) or "x"))
    res = [{"狀態": "官方已更新", "rule_id": "AAA-1;ZZZ-9", "官方最新修正日": "2023-03-04",
            "官方日期類型": "修正日期", "基準日": "2021-01-01", "官方網址": "https://law.moj.gov.tw/x"}]
    assert lv.mark_rules(res, tmp_path, today=date(2026, 12, 1)) == ["AAA-1"]
    assert written["核對狀態"].startswith("已核對(原文)；2026-12-01 法規修正日比對：官方 2023-03-04")
    assert written["source_url"] == "https://law.moj.gov.tw/x"
    # 已標過同一官方日期 → 不重複加註
    monkeypatch.setattr(rl, "load_all_rules", lambda repo: [FakeRF(p, dict(written))])
    assert lv.mark_rules(res, tmp_path, today=date(2026, 12, 8)) == []
