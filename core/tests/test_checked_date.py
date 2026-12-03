"""核對日期、文中版本日（2026-12-01 起）：格式檢查與接在 CSV／20_規則庫 第 21 欄之後匯出。暫存假 repo。"""
import csv
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rules_support as sup  # noqa: E402
from ykkb import rules as rl  # noqa: E402

URL = "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=D0060013"


@pytest.fixture
def repo(tmp_path):
    return sup.build_repo(tmp_path / "repo")


def promoted(**ext):
    base = {"added_by": "HC", "reviewed_by": "HC", "reviewed_at": "2026-11-23", "review_mode": "self",
            "source_url": URL}
    base.update(ext)
    return sup.make_rule("GEN-003", **base)


def write_and_check(root, data):
    sup.write_rule(root, "national", data)
    sup.export(root)
    return sup.check(root)


def test_valid_values_pass(repo):
    code, out = write_and_check(repo, promoted(**{"核對日期": "2026-12-01", "文中版本日": "2026-02-05"}))
    assert code == 0, out


def test_null_values_pass(repo):
    code, out = write_and_check(repo, promoted(**{"核對日期": None, "文中版本日": None}))
    assert code == 0, out


@pytest.mark.parametrize("value", ["2026/12/01", "115.12.01", "2026-12-01 查證", "2026-13-01"])
def test_bad_checked_date_blocked(repo, value):
    code, out = write_and_check(repo, promoted(**{"核對日期": value}))
    assert code == 1 and "核對日期" in out and "YYYY-MM-DD" in out


@pytest.mark.parametrize("value", ["民國115.02.05", "115.02.05", "2026/02/05"])
def test_bad_version_date_blocked(repo, value):
    """文中版本日 2026-12-03 起一律西元 YYYY-MM-DD。"""
    code, out = write_and_check(repo, promoted(**{"文中版本日": value}))
    assert code == 1 and "文中版本日" in out and "YYYY-MM-DD" in out


def test_legacy_rule_can_add_dates_without_source_url(repo):
    """擴充欄不算進 21 欄內容指紋：匯入規則只補日期，不會被要求補 source_url。"""
    path = repo / "rules/national/GEN-001.yaml"
    data = rl.load_rule_text(path.read_text(encoding="utf-8"))
    data["核對日期"] = "2026-11-12"
    data["文中版本日"] = "2022-05-20"
    path.write_bytes(rl.dump_rule(data).encode("utf-8"))
    sup.export(repo)
    code, out = sup.check(repo)
    assert code == 0, out


def test_export_appends_two_columns(repo):
    sup.write_rule(repo, "national", promoted(**{"核對日期": "2026-12-01", "文中版本日": "2026-02-05"}))
    sup.export(repo)
    fields = rl.load_fields(repo)
    rows = list(csv.reader(io.StringIO((repo / "exports" / rl.CSV_NAME).read_text(encoding="utf-8-sig"))))
    assert rows[0][:21] == fields["columns"]
    assert rows[0][21:] == ["核對日期", "文中版本日"]
    row = next(r for r in rows[1:] if r[0] == "GEN-003")
    assert row[21:] == ["2026-12-01", "2026-02-05"]
    other = next(r for r in rows[1:] if r[0] == "GEN-001")
    assert other[21:] == ["", ""]
    grids = rl.read_workbook_grids(repo / "exports" / rl.XLSX_NAME)
    head = grids["20_規則庫"][0]
    assert head == rows[0]
    xrow = next(r for r in grids["20_規則庫"][1:] if r[0] == "GEN-003")
    assert list(xrow[21:23]) == ["2026-12-01", "2026-02-05"]
