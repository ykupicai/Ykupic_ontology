"""法規修正日比對：規則庫法規基準日 vs 官方最新修正日（2026-12-01 由下游大量圖資轉換工具移交 TN 維護）。

讀 law_sources/法規官方網址.csv，逐部抓官方頁「修正日期」（沒有才用「公發布日／發布日期」），
與清單「最新修正或發布日期」（＝規則庫基準日）比對，結果寫 exports/法規修正日比對.csv
（sync_to_vault.py 會一併同步到各辦公室 vault，下游只讀這份）。

狀態：
  一致          官方日期＝基準日（或更早）
  官方已更新    官方日期晚於基準日 → 清單列出的 rule_id 待重核
  抓取失敗      連不上、被擋、頁面找不到日期
  需人工核對    官方來源是 PDF 或須 JavaScript 載入的頁面，程式讀不到日期
  無官方網址    解釋函、公告、行政計畫等無法自動比對
  無基準日      清單沒有可解析的基準日

--mark：官方已更新者，在相關規則的「核對狀態」尾端加註「待重核」（同一官方日期只加一次）；
        匯入規則（legacy）若 source_url 空白，同時補上清單的官方網址（rule_check 要求）。
重核完成後，請同步更新清單的「最新修正或發布日期」，下次比對才會回到「一致」。
⚠ 只抓得到「法規修正了」，抓不到「規則本來就寫錯或漏」，後者仍靠每月人工抽查。

用法：python -X utf8 core/tools/law_version_check.py [--mark] [--today YYYY-MM-DD]
排程：TN 維護者電腦每週一跑（Claude 排程任務），結果與標記由維護者確認後才 commit／push。
"""
from __future__ import annotations

import argparse
import csv
import html as htmllib
import io
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core"))

LIST_REL = Path("law_sources") / "法規官方網址.csv"
OUT_REL = Path("exports") / "法規修正日比對.csv"
UA = {"User-Agent": "Mozilla/5.0 (law-version-check)"}
FIELDS = ["法規代碼", "法規名稱", "rule_id", "基準日", "官方最新修正日", "官方日期類型", "狀態", "比對日期", "官方網址", "錯誤"]
MARK_KEY = "法規修正日比對：官方"

_ROC = r"民國\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
_ROC_NUM = r"(?<!\d)(\d{2,3})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d)"
# 全國法規資料庫：修正過的法規列「修正日期」，從未修正的列「公布日期」；
# 內政部法規系統列「公發布日」；解釋函頁（農水署、消防署）列「發文日期」（可能是 108/12/17 格式）。
_LABELS = ("修正日期", "公發布日", "公布日期", "發布日期", "發文日期")


def to_date(s):
    """「民國 115 年 03 月 18 日」「115.03.18」「2026-03-18」→ date；認不出回 None。"""
    s = str(s or "")
    m = re.search(_ROC, s) or re.search(r"(?<!\d)(1\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)", s)
    try:
        if m:
            return date(int(m[1]) + 1911, int(m[2]), int(m[3]))
        m = re.search(r"(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})", s)
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def page_date(html: str):
    """官方頁 → (日期, 日期類型)。優先「修正日期」，沒有才「公發布日／發布日期」。"""
    # 臺北市法規系統把中文寫成 &#x6C11; 這類字元參照，先還原
    text = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", html)))
    for lab in _LABELS:
        m = (re.search(lab + r"\s*[:：]?\s*(?:中華)?" + _ROC, text)
             or re.search(lab + r"\s*[:：]?\s*" + _ROC_NUM, text))
        if m:
            try:
                return date(int(m[1]) + 1911, int(m[2]), int(m[3])), lab
            except ValueError:
                continue
    return None, ""


class NeedsManual(Exception):
    """官方來源無法自動判讀（PDF 檔、需 JavaScript 載入的頁面），須人工核對。"""


def fetch(url: str, timeout=40) -> str:  # 消防署頁 25 秒曾逾時
    req = urllib.request.Request(url, headers=UA)
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    if raw[:5] == b"%PDF-":
        raise NeedsManual("官方來源為 PDF 檔，需人工核對")
    text = raw.decode("utf-8", "replace")
    # 國土署解釋函頁只回 3 KB 左右的空殼，內容由 JavaScript 載入
    if len(raw) < 6000 and page_date(text)[0] is None:
        raise NeedsManual("頁面內容過短讀不到日期（可能需 JavaScript 載入或伺服器回應異常），需人工核對")
    return text


def compare(url: str, official, base) -> str:
    if not url:
        return "無官方網址"
    if official is None:
        return "抓取失敗"
    if base is None:
        return "無基準日"
    return "官方已更新" if official > base else "一致"


def check(repo: Path = REPO, fetcher=fetch, today: date | None = None, pause=0.3) -> list[dict]:
    today = today or date.today()
    with open(repo / LIST_REL, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    res = []
    for r in rows:
        url = (r.get("官方網址") or "").strip()
        official, kind, err, manual = None, "", "", False
        if url:
            try:
                official, kind = page_date(fetcher(url))
                if official is None:
                    err = "頁面找不到修正／發布日期"
            except NeedsManual as e:
                err, manual = str(e), True
            except Exception as e:  # noqa: BLE001 — 單部失敗不中止整批
                err = f"{type(e).__name__}: {str(e)[:80]}"
            if pause:
                time.sleep(pause)
        base = to_date(r.get("最新修正或發布日期"))
        res.append({"法規代碼": (r.get("法規代碼") or "").strip(), "法規名稱": r.get("法規名稱", ""),
                    "rule_id": r.get("rule_id", ""), "基準日": base.isoformat() if base else "",
                    "官方最新修正日": official.isoformat() if official else "", "官方日期類型": kind,
                    "狀態": "需人工核對" if manual else compare(url, official, base), "比對日期": today.isoformat(),
                    "官方網址": url, "錯誤": err})
    return res


def write_result(res: list[dict], repo: Path = REPO) -> Path:
    out = repo / OUT_REL
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(res)
    out.write_text("﻿" + buf.getvalue(), encoding="utf-8", newline="")
    return out


def mark_rules(res: list[dict], repo: Path = REPO, today: date | None = None) -> list[str]:
    """官方已更新 → 相關規則核對狀態加註待重核；回傳實際改動的 rule_id。"""
    from ykkb import rules as rl
    today = today or date.today()
    by_id = {rf.rule_id: rf for rf in rl.load_all_rules(repo) if rf.data and rf.category in ("national", "local")}
    changed = []
    for r in res:
        if r["狀態"] != "官方已更新":
            continue
        note = (f"{today.isoformat()} {MARK_KEY} {r['官方最新修正日']}（{r['官方日期類型']}）"
                f"晚於基準 {r['基準日']}，待重核")
        for rid in [x.strip() for x in r["rule_id"].split(";") if x.strip()]:
            rf = by_id.get(rid)
            if rf is None:
                continue
            d = dict(rf.data)
            cur = str(d.get("核對狀態") or "")
            if f"{MARK_KEY} {r['官方最新修正日']}" in cur:
                continue
            d["核對狀態"] = f"{cur}；{note}" if cur else note
            if not d.get("source_url"):
                d["source_url"] = r["官方網址"]
            rf.path.write_text(rl.dump_rule(d), encoding="utf-8", newline="\n")
            changed.append(rid)
    return changed


def summary(res: list[dict]) -> str:
    cnt = {}
    for r in res:
        cnt[r["狀態"]] = cnt.get(r["狀態"], 0) + 1
    lines = [f"[法規修正日比對] {len(res)} 部：" + "、".join(f"{k} {v}" for k, v in cnt.items())]
    for r in res:
        if r["狀態"] == "官方已更新":
            lines.append(f"  ⚠ {r['法規名稱']}：官方 {r['官方最新修正日']} > 基準 {r['基準日']}；規則 {r['rule_id']}")
        elif r["狀態"] != "一致":
            lines.append(f"  - {r['法規名稱']}（{r['法規代碼']}）：{r['狀態']} {r['錯誤']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mark", action="store_true", help="官方已更新者在規則核對狀態加註待重核")
    ap.add_argument("--today", help="比對日期（測試用），YYYY-MM-DD")
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.today) if a.today else date.today()
    res = check(today=today)
    out = write_result(res)
    print(summary(res))
    print(f"結果：{out}")
    if a.mark:
        changed = mark_rules(res, today=today)
        print(f"已標記待重核規則 {len(changed)} 條：{'、'.join(changed) if changed else '無'}")
        if changed:
            print("下一步：python -X utf8 core/tools/rulebook_export.py，經維護者確認後 commit／push，再跑 sync_to_vault.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
