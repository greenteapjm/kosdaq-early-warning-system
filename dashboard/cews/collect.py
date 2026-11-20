"""Data collection jobs (DART + KIND). 모든 DART 호출은 DartClient 캐시를 거친다."""
from __future__ import annotations

import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pandas as pd
from dateutil.relativedelta import relativedelta
from lxml import etree

from . import kind
from .classify import event_type, is_correction
from .dart import DartClient, DartError

# ------------------------------------------------------------------ utils

def month_windows(start: str, end: str, months: int = 3) -> list[tuple[str, str]]:
    """[start, end] 을 months 개월 단위 (bgn_de, end_de) YYYYMMDD 구간으로 나눈다.

    corp_code 없이 공시검색을 하면 검색 기간이 3개월로 제한되므로 3개월 이하로 자른다.
    """
    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    out = []
    cur = s
    while cur <= e:
        nxt = min(cur + relativedelta(months=months) - relativedelta(days=1), e)
        out.append((cur.strftime("%Y%m%d"), nxt.strftime("%Y%m%d")))
        cur = nxt + relativedelta(days=1)
    return out


def parse_amount(v) -> float | None:
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in ("", "-", "nan", "None"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


# ------------------------------------------------------------------ corp codes & universe

def corp_codes(client: DartClient) -> pd.DataFrame:
    blob = client.get_binary("corpCode.xml")
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        xml = zf.read(zf.namelist()[0])
    root = etree.fromstring(xml)
    rows = []
    for el in root.iter("list"):
        rows.append({
            "corp_code": el.findtext("corp_code"),
            "corp_name": (el.findtext("corp_name") or "").strip(),
            "stock_code": (el.findtext("stock_code") or "").strip() or None,
            "modify_date": el.findtext("modify_date"),
        })
    return pd.DataFrame(rows)


SPAC_PAT = re.compile(r"스팩|기업인수목적")


def build_universe(corps: pd.DataFrame) -> pd.DataFrame:
    """코스닥 모집단 = 현재 상장사 ∪ 상장폐지 기업 (생존 편향 방지)."""
    listed = kind.kosdaq_listed()
    delisted = kind.kosdaq_delisted("2010-01-01")

    a = pd.DataFrame({
        "stock_code": listed["종목코드"],
        "corp_name": listed["회사명"],
        "listed_date": listed["상장일"].dt.strftime("%Y-%m-%d"),
        "delisted_date": None,
        "delist_reason": None,
        "fiscal_month": listed["결산월"].astype(str),
        "industry_kind": listed["업종"],
    })
    b = pd.DataFrame({
        "stock_code": delisted["종목코드"],
        "corp_name": delisted["회사명"],
        "listed_date": None,
        "delisted_date": delisted["폐지일자"].dt.strftime("%Y-%m-%d"),
        "delist_reason": delisted["폐지사유"],
        "fiscal_month": None,
        "industry_kind": None,
    })
    # 같은 종목코드가 폐지 후 재상장한 경우 현재 상장 정보 우선
    b = b[~b["stock_code"].isin(a["stock_code"])].drop_duplicates("stock_code", keep="first")
    uni = pd.concat([a, b], ignore_index=True)

    by_stock = corps.dropna(subset=["stock_code"]).drop_duplicates("stock_code", keep="last")
    uni = uni.merge(by_stock[["stock_code", "corp_code"]], on="stock_code", how="left")
    # 종목코드로 못 찾으면 회사명으로 (상장폐지 기업은 고유번호 파일에 종목코드가 없을 수 있음)
    miss = uni["corp_code"].isna()
    if miss.any():
        by_name = corps.drop_duplicates("corp_name", keep="last").set_index("corp_name")["corp_code"]
        uni.loc[miss, "corp_code"] = uni.loc[miss, "corp_name"].map(by_name)
    uni["is_spac"] = uni["corp_name"].str.contains(SPAC_PAT).astype(int)
    uni["is_financial"] = 0
    return uni


# ------------------------------------------------------------------ disclosure lists

LIST_COLS = ["rcept_no", "corp_code", "corp_name", "stock_code", "corp_cls", "report_nm", "rcept_dt", "flr_nm"]


def _list_frame(rows: list[dict], detail_ty: str) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=LIST_COLS + ["detail_ty", "is_correction", "event_type"])
    df = pd.DataFrame(rows)
    for c in LIST_COLS:
        if c not in df.columns:
            df[c] = None
    df = df[LIST_COLS].copy()
    df["stock_code"] = df["stock_code"].replace("", None)
    df["rcept_dt"] = pd.to_datetime(df["rcept_dt"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    df["detail_ty"] = detail_ty
    df["is_correction"] = df["report_nm"].map(is_correction).astype(int)
    df["event_type"] = df["report_nm"].map(event_type)
    return df.drop_duplicates("rcept_no")


def collect_list(
    client: DartClient,
    detail_ty: str,
    start: str,
    end: str,
    corp_cls: str | None = None,
    progress=None,
    corp_filter: set | None = None,
    workers: int = 4,
) -> pd.DataFrame:
    """공시상세유형(detail_ty) 전체 목록을 3개월 창으로 수집 (corp_code 없이).

    corp_cls는 '현재' 시장구분이라 K로 거르면 상장폐지 기업이 빠진다 (DEVLOG #6).
    그래서 시장 필터 없이 받고 corp_filter(표본 기업 corp_code)로 거른다.
    """
    wins = month_windows(start, end, 3)

    def one(win):
        bgn, en = win
        params = {"bgn_de": bgn, "end_de": en, "pblntf_detail_ty": detail_ty}
        if corp_cls:
            params["corp_cls"] = corp_cls
        got = client.list_all(**params)
        if corp_filter is not None:
            got = [r for r in got if r.get("corp_code") in corp_filter]
        return got

    rows: list[dict] = []
    # 창(3개월)끼리는 서로 독립이라 동시에 받는다. 창 안의 페이지는 순서대로.
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, ((bgn, en), got) in enumerate(zip(wins, ex.map(one, wins)), 1):
            rows.extend(got)
            if progress:
                progress(f"{detail_ty} {bgn}-{en} ({i}/{len(wins)}) rows={len(rows)}")
    return _list_frame(rows, detail_ty)


def collect_list_by_corp(
    client: DartClient, corp_codes_: list[str], detail_ty: str, start: str, end: str, progress=None
) -> pd.DataFrame:
    """회사별 공시 목록 (corp_code가 있으면 기간 제한 없음)."""
    rows: list[dict] = []
    s, e = start.replace("-", ""), end.replace("-", "")
    for i, cc in enumerate(corp_codes_, 1):
        rows.extend(client.list_all(corp_code=cc, bgn_de=s, end_de=e, pblntf_detail_ty=detail_ty))
        if progress and i % 50 == 0:
            progress(f"{detail_ty} by corp {i}/{len(corp_codes_)} rows={len(rows)}")
    return _list_frame(rows, detail_ty)


# ------------------------------------------------------------------ financial statements

# 다중회사 주요계정 계정명 → 표준 컬럼
MULTI_MAP = {
    "자산총계": "total_assets",
    "부채총계": "total_liabilities",
    "자본총계": "total_equity",
    "자본금": "capital_stock",
    "유동자산": "current_assets",
    "유동부채": "current_liabilities",
    "매출액": "revenue",
    "영업이익": "operating_income",
    "법인세차감전순이익": "pretax_income",
    "당기순이익": "net_income",
}


def _norm_account(name: str) -> str:
    n = re.sub(r"\s+", "", name or "")
    n = re.sub(r"\(.*?\)", "", n)  # '당기순이익(손실)' → '당기순이익'
    return n


def multi_accounts(client: DartClient, corp_codes_: list[str], year: int, progress=None, workers: int = 4,
                   bad: list | None = None) -> pd.DataFrame:
    """다중회사 주요계정 API: 한 번에 최대 100개사. long 형태(행 = 회사·재무제표구분·계정).

    특정 회사가 섞인 묶음에서 DART가 JSON 대신 HTML 오류 페이지를 일관되게 돌려주는 경우가 있다
    (FY2021, DEVLOG #13). 그런 묶음은 반씩 쪼개 다시 요청해 문제 회사만 골라내 bad 목록에 남긴다.
    """
    chunks = [corp_codes_[i:i + 100] for i in range(0, len(corp_codes_), 100)]
    bad = bad if bad is not None else []

    def fetch(chunk, quick):
        body = client.get("fnlttMultiAcnt.json", _attempts=2 if quick else 6,
                          corp_code=",".join(chunk), bsns_year=str(year), reprt_code="11011")
        return body.get("list", []) or []

    def one(chunk, quick=False):
        try:
            return fetch(chunk, quick)
        except DartError as e:
            if e.status != "PARSE":
                raise
            if len(chunk) == 1:
                bad.append((chunk[0], year))
                return []
            mid = len(chunk) // 2
            return one(chunk[:mid], True) + one(chunk[mid:], True)

    out = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, got in enumerate(ex.map(one, chunks), 1):
            out.extend(got)
            if progress:
                progress(f"multi {year} chunk {i}/{len(chunks)} rows={len(out)}")
    return pd.DataFrame(out)


def standardize_multi(long_df: pd.DataFrame) -> pd.DataFrame:
    """long → wide (corp_code, fiscal_year, fs_div). 당기(thstrm) 금액만 사용."""
    if long_df.empty:
        return pd.DataFrame()
    df = long_df.copy()
    df["acc"] = df["account_nm"].map(_norm_account).map(MULTI_MAP)
    df = df.dropna(subset=["acc"])
    df["amount"] = df["thstrm_amount"].map(parse_amount)
    df["fiscal_year"] = df["bsns_year"].astype(int)
    key = "corp_code" if "corp_code" in df.columns else "stock_code"
    wide = (
        df.pivot_table(index=[key, "fiscal_year", "fs_div"], columns="acc", values="amount", aggfunc="first")
        .reset_index()
    )
    wide.columns.name = None
    return wide


def pick_fs(wide: pd.DataFrame) -> pd.DataFrame:
    """연결(CFS) 우선, 없으면 별도(OFS). 코스닥 관리종목 재무 요건은 연결 기준이 원칙."""
    wide = wide.copy()
    wide["_rank"] = wide["fs_div"].map({"CFS": 0, "OFS": 1}).fillna(2)
    key = "corp_code" if "corp_code" in wide.columns else "stock_code"
    return wide.sort_values("_rank").drop_duplicates([key, "fiscal_year"]).drop(columns="_rank")


CFO_IDS = {"ifrs-full_CashFlowsFromUsedInOperatingActivities", "ifrs_CashFlowsFromUsedInOperatingActivities"}


def single_cfo(client: DartClient, corp_code: str, year: int, fs_div: str) -> float | None:
    """단일회사 전체 재무제표에서 영업활동현금흐름(당기)."""
    body = client.get(
        "fnlttSinglAcntAll.json", corp_code=corp_code, bsns_year=str(year), reprt_code="11011", fs_div=fs_div
    )
    rows = body.get("list", []) or []
    cf = [r for r in rows if r.get("sj_div") == "CF"]
    for r in cf:
        if r.get("account_id") in CFO_IDS:
            return parse_amount(r.get("thstrm_amount"))
    for r in cf:
        n = re.sub(r"\s+", "", r.get("account_nm", ""))
        if "영업활동" in n and "현금흐름" in n:
            return parse_amount(r.get("thstrm_amount"))
    return None


def company_info(client: DartClient, corp_code: str) -> dict:
    body = client.get("company.json", corp_code=corp_code)
    return {
        "corp_code": corp_code,
        "induty_code": body.get("induty_code"),
        "acc_mt": body.get("acc_mt"),
        "corp_cls": body.get("corp_cls"),
        "est_dt": body.get("est_dt"),
    }
