"""team_rules.py가 팀 결과와 같은 값을 내는지 확인한다.

팀 FY2024 원자료(재무정보_2024_전체계정_2025매칭기업.csv)를 넣어
- 핵심 계정 10개 → 팀 core_계정 시트와 비교
- 재무비율 → 팀 model_raw 시트와 비교 (모형 변수 3개는 반드시 같아야 한다)
- 유상증자 여부 → 팀 통합 파일(model_dataset_v3)의 2024년 열과 비교

    python team/forecast/check_team_rules.py
"""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from team_rules import capital_increase, extract_core, ratios  # noqa: E402

TEAM = Path(__file__).resolve().parent.parent
SRC = TEAM / "source" / "notion"
CORE_COLS = {"assets": "자산", "liabilities": "부채", "equity": "자본", "capital": "자본금", "revenue": "매출액",
             "op": "영업이익", "ebt": "세전이익", "ni": "순이익", "ci": "총포괄이익", "cfo": "영업CF"}
MODEL_VARS = ["ROA_총포괄이익", "총부채회전율", "자본잠식률"]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    raw_p = next(p for p in SRC.glob("*.csv") if unicodedata.normalize("NFC", p.name) == "재무정보_2024_전체계정_2025매칭기업.csv")
    raw = pd.read_csv(raw_p, encoding="utf-8-sig", dtype=str)
    raw = raw.rename(columns={"종목코드": "code", "재무제표": "statement", "계정ID": "account_id", "계정명": "account_nm",
                              "계정상세": "account_detail", "당기(2024)": "cur", "전기(2023)": "prev"})
    raw["code"] = raw["code"].str.zfill(6)
    xl = pd.ExcelFile(SRC / "model_dataset_v2_2024.xlsx")
    core = xl.parse("core_계정", dtype={"종목코드": str}); core["code"] = core["종목코드"].str.zfill(6)
    mr = xl.parse("model_raw", dtype={"종목코드": str}); mr["code"] = mr["종목코드"].str.zfill(6)
    v3 = pd.read_excel(TEAM / "source" / "notion_1116" / "model_dataset_v3_2020_2024_v2.xlsx", sheet_name="model_raw", dtype={"종목코드": str})
    v3 = v3[v3["분석연도"] == 2024].copy(); v3["code"] = v3["종목코드"].str.zfill(6)

    rows = []
    for (code, pair), g in raw.groupby(["code", "쌍번호"]):
        c = extract_core(g, ["cur", "prev"])
        cur = {k: c[k]["cur"] for k in c}
        prev = {k: c[k]["prev"] for k in c}
        rows.append({"code": code, "pair": pair, **{f"{k}_cur": cur[k] for k in cur}, **{f"{k}_prev": prev[k] for k in prev},
                     **ratios(cur, prev), "유상증자_amt": capital_increase(g, "cur")})
    mine = pd.DataFrame(rows)
    print(f"회사 {len(mine)}곳 처리")

    ok_all = True
    print("\n[핵심 계정] 팀 core_계정과 비교 (상대오차 1e-9 이하 = 일치, 둘 다 비어 있음 = 일치)")
    m = mine.merge(core, left_on=["code", "pair"], right_on=["code", "쌍번호"])
    for k, kr in CORE_COLS.items():
        for per, yr in (("cur", 2024), ("prev", 2023)):
            col = f"core_{kr}_{yr}"
            if col not in m.columns:
                continue
            a, b = m[f"{k}_{per}"].astype(float), m[col].astype(float)
            same = ((a - b).abs() <= 1e-9 * b.abs().clip(lower=1)) | (a.isna() & b.isna())
            bad = m.loc[~same, ["code", f"{k}_{per}", col]]
            print(f"  {kr:6s} {yr}: {int(same.sum())}/{len(m)} 일치" + (f"  ← 다른 곳 예: {bad.head(3).to_dict('records')}" if len(bad) else ""))

    print("\n[재무비율] 팀 model_raw와 비교")
    m2 = mine.merge(mr, left_on=["code", "pair"], right_on=["code", "쌍번호"], suffixes=("", "_team"))
    for v in [c for c in mr.columns if c in mine.columns and c not in ("code",)]:
        a, b = m2[v].astype(float), m2[v + "_team"].astype(float) if v + "_team" in m2.columns else m2[v].astype(float)
        if v + "_team" not in m2.columns:
            continue
        same = ((a - b).abs() <= 1e-6 * b.abs().clip(lower=1)) | (a.isna() & b.isna())
        tag = "  ★모형 변수" if v in MODEL_VARS else ""
        if v in MODEL_VARS and same.sum() != len(m2):
            ok_all = False
        print(f"  {v:12s} {int(same.sum())}/{len(m2)} 일치{tag}" + ("" if same.all() else f"  ← 예: {m2.loc[~same, ['code', v, v + '_team']].head(2).to_dict('records')}"))

    print("\n[유상증자 여부] 팀 통합 파일 2024년 열과 비교 (금액 > 0 이면 1)")
    m3 = mine.merge(v3, on="code")
    team_d = m3["자본변동표__유상증자_별도재무제표_당기"].astype(int)
    my_d = (m3["유상증자_amt"] > 0).astype(int)
    same = (team_d == my_d)
    print(f"  {int(same.sum())}/{len(m3)} 일치" + ("" if same.all() else f"  ← 다른 곳: {m3.loc[~same, ['code', '종목명', '유상증자_amt']].to_dict('records')}"))
    if not same.all():
        ok_all = False
    print("\n결과:", "모형 변수와 유상증자 여부가 팀 값과 모두 같습니다" if ok_all else "팀 값과 다른 곳이 있습니다 (위 목록 확인)")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
