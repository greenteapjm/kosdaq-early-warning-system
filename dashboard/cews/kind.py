"""KRX KIND downloads (no login needed): 상장법인목록, 상장폐지현황, 현재 관리종목.

KIND는 엑셀이라고 하지만 실제로는 EUC-KR HTML 표를 돌려준다.
원본 HTML을 data/raw/kind/ 에 저장한 뒤 파싱한다 (재현성).
"""
from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .config import RAW

KIND_DIR = RAW / "kind"
UA = {"User-Agent": "Mozilla/5.0 (cews-research)"}


def _fetch(name: str, method: str, url: str, data: dict | None = None, refresh: bool = False) -> str:
    KIND_DIR.mkdir(parents=True, exist_ok=True)
    path = KIND_DIR / f"{name}.html"
    if path.exists() and not refresh:
        return path.read_bytes().decode("euc-kr", errors="replace")
    if method == "GET":
        resp = requests.get(url, params=data, headers=UA, timeout=60)
    else:
        resp = requests.post(url, data=data, headers=UA, timeout=120)
    resp.raise_for_status()
    path.write_bytes(resp.content)
    return resp.content.decode("euc-kr", errors="replace")


def _read_table(html: str) -> pd.DataFrame:
    tables = pd.read_html(io.StringIO(html), flavor="lxml", converters={"종목코드": str})
    return tables[0]


def kosdaq_listed(refresh: bool = False) -> pd.DataFrame:
    """현재 코스닥 상장법인 목록: 회사명, 종목코드, 업종, 상장일, 결산월 ..."""
    html = _fetch(
        "kosdaq_listed",
        "GET",
        "https://kind.krx.co.kr/corpgeneral/corpList.do",
        {"method": "download", "searchType": "13", "marketType": "kosdaqMkt"},
        refresh,
    )
    df = _read_table(html)
    df["종목코드"] = df["종목코드"].astype(str).str.zfill(6)
    df["상장일"] = pd.to_datetime(df["상장일"], errors="coerce")
    return df


def kosdaq_delisted(start: str = "2010-01-01", end: str | None = None, refresh: bool = False) -> pd.DataFrame:
    """코스닥 상장폐지 기업: 회사명, 종목코드, 폐지일자, 폐지사유."""
    end = end or date.today().isoformat()
    html = _fetch(
        "kosdaq_delisted",
        "POST",
        "https://kind.krx.co.kr/investwarn/delcompany.do",
        {
            "method": "searchDelCompanySub",
            "currentPageSize": "5000",
            "pageIndex": "1",
            "orderMode": "1",
            "orderStat": "D",
            "searchMode": "",
            "searchCodeType": "",
            "searchCorpName": "",
            "repIsuSrtCd": "",
            "isurCd": "",
            "forward": "delcompany_down",
            "marketType": "2",  # 2 = 코스닥
            "fromDate": start,
            "toDate": end,
        },
        refresh,
    )
    df = _read_table(html)
    df["종목코드"] = df["종목코드"].astype(str).str.zfill(6)
    df["폐지일자"] = pd.to_datetime(df["폐지일자"], errors="coerce")
    return df


def kosdaq_admin_current(refresh: bool = False) -> pd.DataFrame:
    """현재 지정 중인 코스닥 관리종목 (지정일, 지정사유). 과거 이력은 DART 공시로 만든다."""
    html = _fetch(
        "kosdaq_admin_current",
        "POST",
        "https://kind.krx.co.kr/investwarn/adminissue.do",
        {
            "method": "searchAdminIssueSub",
            "currentPageSize": "3000",
            "pageIndex": "1",
            "orderMode": "1",
            "orderStat": "D",
            "searchMode": "",
            "searchCodeType": "",
            "searchCorpName": "",
            "repIsuSrtCd": "",
            "forward": "adminissue_down",
            "marketType": "2",
        },
        refresh,
    )
    df = _read_table(html)
    df["종목코드"] = df["종목코드"].astype(str).str.zfill(6)
    df["지정일"] = pd.to_datetime(df["지정일"], errors="coerce")
    return df


# ---------------------------------------------------------------- 관리종목 지정·해제 이력
# KIND 상세검색(코스닥, 보고서명 '관리종목지정'/'관리종목해제', 2014-01-01~)을 브라우저에서 조회해
# 저장한 결과. KIND 상세검색은 브라우저가 아닌 요청을 막아 수집 경로가 다르다 (DEVLOG #7, #9).
# 압축 형식 (admin_notices_compact.txt, 구분자 '|'):
#   R|idx|사유                       사유 사전
#   C|isur_cd|회사명|이벤트들         이벤트 = YYMMDD + 종류(D/A/P/R) + 사유idx(36진수 2자리, '--'=없음)
# 원본 3,713건 중 지정·사유추가·일부해제·해제 2,418건만 남겼다 (지정우려 예고, 매매정지 등 제외).
ADMIN_NOTICES_COMPACT = RAW / "kind" / "admin_notices_compact.txt"
ADMIN_NOTICES = RAW / "kind" / "admin_notices.tsv"
_KIND_CODE = {"D": "designate", "A": "additional", "P": "partial_release", "R": "release"}


def expand_admin_notices(compact: Path = ADMIN_NOTICES_COMPACT, out: Path = ADMIN_NOTICES) -> pd.DataFrame:
    reasons: dict[str, str] = {}
    rows = []
    for line in compact.read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if parts[0] == "R":
            reasons[parts[1]] = parts[2]
        elif parts[0] == "C":
            isur, name, events = parts[1], parts[2], parts[3]
            for n, ev in enumerate(events.split(",")):
                ymd, k, ridx = "20" + ev[:6], ev[6], ev[7:9]
                rows.append(dict(acpt_no=f"KIND{ymd}{isur}{k}{n:02d}", rcept_dt=f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}",
                                 isur_cd=isur, corp_name=name, kind=_KIND_CODE[k], reason=reasons.get(ridx, "")))
    df = pd.DataFrame(rows).sort_values(["rcept_dt", "acpt_no"]).reset_index(drop=True)
    df.to_csv(out, sep="	", index=False, encoding="utf-8")
    return df


def admin_notices() -> pd.DataFrame:
    if not ADMIN_NOTICES.exists():
        return expand_admin_notices()
    return pd.read_csv(ADMIN_NOTICES, sep="\t", dtype=str, keep_default_na=False)
