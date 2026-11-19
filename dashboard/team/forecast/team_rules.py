"""팀 노션 'Step2 · 전처리 파이프라인 총정리'에 적힌 규칙을 그대로 옮긴 코드.

팀의 전처리 코드는 받지 못해서 문서의 규칙으로 다시 구현했다.
check_team_rules.py가 팀 FY2024 원자료를 이 코드에 넣어 팀 결과 파일(model_dataset_v2_2024.xlsx)과
같은 값이 나오는지 확인한다.

입력은 DART '단일회사 전체 재무제표'(fnlttSinglAcntAll) 형식의 긴 표:
  code, statement(재무상태표/손익계산서/포괄손익계산서/현금흐름표/자본변동표), account_id, account_nm, account_detail, 기간별 금액 열
"""
from __future__ import annotations

import math
import re

import numpy as np
import pandas as pd

PL = {"손익계산서", "포괄손익계산서"}   # 문서 STEP 2: 손익 항목은 두 제표를 하나로 본다


def norm_name(s) -> str:
    """문서 STEP 3-1: 앞번호(IX., ., (1), Ⅱ., 가.)와 끝 마침표를 지우고 띄어쓰기·기호 차이를 무시한다."""
    s = str(s or "")
    s = re.sub(r"^\s*(?:[IVXⅠ-Ⅻ]+\.|\d+\.|\(\d+\)|[가-하]\.|\.)\s*", "", s)
    s = re.sub(r"\s+", "", s).rstrip(".")
    return s


# 문서 §4 '핵심 계정' 표: 1순위 계정ID, 2순위 계정명
CORE_ID = {
    "assets": ("재무상태표", ["ifrs-full_Assets"]),
    "liabilities": ("재무상태표", ["ifrs-full_Liabilities"]),
    "equity": ("재무상태표", ["ifrs-full_Equity"]),
    "revenue": ("PL", ["ifrs-full_Revenue"]),
    "op": ("PL", ["dart_OperatingIncomeLoss"]),
    "ebt": ("PL", ["ifrs-full_ProfitLossBeforeTax"]),
    "ni": ("PL", ["ifrs-full_ProfitLoss"]),
    "ci": ("PL", ["ifrs-full_ComprehensiveIncome"]),
    "cfo": ("현금흐름표", ["ifrs-full_CashFlowsFromUsedInOperatingActivities"]),
}
CORE_NAME = {
    "assets": [r"^자산총계$"],
    "liabilities": [r"^부채총계$"],
    "equity": [r"^자본총계$", r"^기말자본$"],
    "revenue": [r"^매출액$", r"^영업수익$", r"^매출$", r"^수익\(매출액\)$", r"^매출액\(영업수익\)$", r"^영업수익\(매출액\)$"],
    "op": [r"^영업이익(\(손실\))?$", r"^영업손실(\(이익\))?$", r"^영업이익\(손실\)$"],
    "ebt": [r"^법인세비용차감전(계속사업)?(순)?(이익|손실|손익)(\((이익|손실)\))?$"],
    "ni": [r"^당기순(이익|손실|손익)(\((이익|손실)\))?$"],
    "ci": [r"^(당기)?총포괄(이익|손실|손익)(\((이익|손실)\))?$"],
    "cfo": [r"^영업활동(으로인한|에서발생한|으로부터의)?(순)?현금흐름$", r"^영업활동현금흐름$"],
}


def _stmt_mask(df: pd.DataFrame, stmt: str) -> pd.Series:
    return df["statement"].isin(PL) if stmt == "PL" else (df["statement"] == stmt)


def extract_core(df: pd.DataFrame, cols: list[str]) -> dict[str, dict[str, float | None]]:
    """한 회사의 긴 표에서 핵심 계정 10개를 기간(cols)별로 뽑는다. 반환: {계정: {기간열: 값}}."""
    df = df.copy()
    df["_n"] = df["account_nm"].map(norm_name)
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    out: dict[str, dict[str, float | None]] = {}

    def first(rows: pd.DataFrame, c: str):
        v = rows[c].dropna()
        return float(v.iloc[0]) if len(v) else None

    for key, (stmt, ids) in CORE_ID.items():
        m = _stmt_mask(df, stmt)
        rec = {}
        for c in cols:
            v = first(df[m & df["account_id"].isin(ids)], c)
            if v is None:
                for pat in CORE_NAME[key]:
                    v = first(df[m & df["_n"].str.match(pat)], c)
                    if v is not None:
                        break
            rec[c] = v
        out[key] = rec

    # 총포괄이익 대체 규칙: 지배+비지배 → 당기순이익 + 기타포괄손익 → 기타포괄손익이 없으면 당기순이익
    pl = df[df["statement"].isin(PL)]
    for c in cols:
        if out["ci"][c] is not None:
            continue
        own = first(pl[pl["account_id"] == "ifrs-full_ComprehensiveIncomeAttributableToOwnersOfParent"], c)
        nci = first(pl[pl["account_id"] == "ifrs-full_ComprehensiveIncomeAttributableToNonControllingInterests"], c)
        if own is not None:
            out["ci"][c] = own + (nci or 0.0)
            continue
        oci = first(pl[pl["account_id"] == "ifrs-full_OtherComprehensiveIncome"], c)
        if out["ni"][c] is not None:
            out["ci"][c] = out["ni"][c] + (oci or 0.0)

    # 자본금: 문서 '(예외) 이름 "자본금" 우선 → 없으면 보통주+우선주 자본금 합'
    bs = df[df["statement"] == "재무상태표"]
    rec = {}
    for c in cols:
        v = first(bs[bs["_n"] == "자본금"], c)
        if v is None:
            com = first(bs[bs["_n"].str.contains("보통주자본금")], c)
            pre = first(bs[bs["_n"].str.contains("우선주자본금")], c)
            v = (com or 0.0) + (pre or 0.0) if (com is not None or pre is not None) else None
        rec[c] = v
    out["capital"] = rec
    return out


def capital_increase(df: pd.DataFrame, col: str) -> float:
    """자본변동표 '유상증자' 줄의 자본 합계 열(계정상세가 '...재무제표 [member]') 금액. 없으면 0."""
    sce = df[(df["statement"] == "자본변동표") & (df["account_nm"].map(norm_name) == "유상증자")
             & df["account_detail"].astype(str).str.contains(r"재무제표 \[member\]", regex=True)]
    v = pd.to_numeric(sce[col], errors="coerce").dropna()
    return float(v.iloc[0]) if len(v) else 0.0


def _div(a, b):
    if a is None or b is None or (isinstance(b, float) and math.isnan(b)) or b == 0:
        return np.nan
    return a / b


def _avg(a, b):
    return None if a is None or b is None else (a + b) / 2


def _ln(a):
    return math.log(a) if a is not None and a > 0 else np.nan


def ratios(cur: dict, prev: dict, flow_prev: dict | None = None) -> dict[str, float]:
    """문서 '재무비율 29개' (평균 잔액 = (당기 + 전기) / 2, 분모가 0이거나 결측이면 결측).
    cur/prev: 기말(시점) 값과 기간(흐름) 값이 함께 든 사전 {assets, liabilities, equity, capital, revenue, op, ebt, ni, ci, cfo}.
    prev는 비교 시점의 시점 값(평균·증가율용), flow_prev는 비교 기간의 흐름 값(매출액증가율용, 없으면 prev 사용).
    EBITDA마진율·현금흐름_총차입부채는 문서에 계정 목록이 없어 계산하지 않는다 (모형에서 결측률·후보로만 쓰임)."""
    fp = flow_prev or prev
    A, L, E, K = cur["assets"], cur["liabilities"], cur["equity"], cur["capital"]
    R, OP, EBT, NI, CI, CFO = cur["revenue"], cur["op"], cur["ebt"], cur["ni"], cur["ci"], cur["cfo"]
    aA, aL, aE, aK = _avg(A, prev["assets"]), _avg(L, prev["liabilities"]), _avg(E, prev["equity"]), _avg(K, prev["capital"])
    pct = lambda x: x * 100 if x == x else np.nan
    return {
        "ROA_영업이익": pct(_div(OP, aA)), "ROA_세전이익": pct(_div(EBT, aA)), "ROA_당기순이익": pct(_div(NI, aA)),
        "ROA_총포괄이익": pct(_div(CI, aA)),
        "ROE_영업이익": pct(_div(OP, aE)), "ROE_세전이익": pct(_div(EBT, aE)), "ROE_당기순이익": pct(_div(NI, aE)),
        "영업이익률": pct(_div(OP, R)), "당기순이익률": pct(_div(NI, R)), "EBITDA마진율": np.nan,
        "부채비율": pct(_div(L, E)), "자기자본비율": pct(_div(E, A)), "자기자본현금흐름률": pct(_div(CFO, E)),
        "현금흐름_영업수익": pct(_div(CFO, R)), "현금흐름_총부채": pct(_div(CFO, L)), "현금흐름_총자본": pct(_div(CFO, E)),
        "현금흐름_총자산": pct(_div(CFO, A)), "현금흐름_총차입부채": np.nan,
        "총자산회전율": _div(R, aA), "총부채회전율": _div(R, aL), "총자본회전율": _div(R, aE), "자본금회전율": _div(R, aK),
        "자기자본회전율": _div(R, aE),
        "총자산증가율": pct(_div(A, prev["assets"]) - 1) if _div(A, prev["assets"]) == _div(A, prev["assets"]) else np.nan,
        "총부채증가율": pct(_div(L, prev["liabilities"]) - 1) if _div(L, prev["liabilities"]) == _div(L, prev["liabilities"]) else np.nan,
        "매출액증가율": pct(_div(R, fp["revenue"]) - 1) if _div(R, fp["revenue"]) == _div(R, fp["revenue"]) else np.nan,
        "log_총자산": _ln(A), "log_매출액": _ln(R),
        "자본잠식률": 1 - _div(E, K) if _div(E, K) == _div(E, K) else np.nan,
    }
