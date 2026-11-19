"""공시 제목(report_nm) 분류: 관리종목 지정/해제/사유추가, 공시 이벤트.

공시 제목은 띄어쓰기와 가운뎃점(·, ㆍ, ・) 표기가 제각각이라 비교 전에 정규화한다.
정정공시([기재정정], [첨부정정] 등)는 같은 사건의 중복이므로 별도 표시한다.
"""
from __future__ import annotations

import re

_CORRECTION = re.compile(r"^\s*\[(기재정정|첨부정정|첨부추가|변경등록|연장결정|발행조건확정|정정명령부과|정정제출요구|자진정정)\]")
_PREFIX = re.compile(r"^\s*\[[^\]]*\]\s*")
_DOTS = re.compile(r"[·ㆍ・･.ㆍ·]")


def is_correction(title: str) -> bool:
    return bool(_CORRECTION.match(title or ""))


def normalize(title: str) -> str:
    """접두 태그 제거, 공백 제거, 가운뎃점 통일."""
    t = title or ""
    while _PREFIX.match(t):
        t = _PREFIX.sub("", t, count=1)
    t = _DOTS.sub("", t)
    return re.sub(r"\s+", "", t)


# ---------------------------------------------------------------- 관리종목
# KIND 거래소 공시 제목 형식 (2019년 실제 검색 결과로 확인, DEVLOG #7):
#   관리종목지정(사업보고서 미제출)              → designate
#   관리종목지정사유추가(분기보고서 미제출)      → additional
#   관리종목지정사유추가및일부해제(...)          → additional
#   관리종목지정사유일부해제(파산 신청 사유 해소) → partial_release (지정 상태 유지)
#   관리종목 해제(상장폐지 사유 해소)            → release
# '관리종목'으로 시작하지 않는 제목(기타시장안내(관리종목 지정우려 예고),
# 주권매매거래정지(관리종목지정사유발생), 회사 자율공시 '내부결산시점관리종목지정...사유발생',
# 소속부변경(소속부제외 관리종목 지정))은 지정 자체가 아니므로 None.
def designation_kind(title: str) -> str | None:
    """'designate' | 'additional' | 'partial_release' | 'release' | None."""
    t = normalize(title)
    if not t.startswith("관리종목"):
        return None
    if "우려" in t or "예고" in t:
        return None
    if t.startswith("관리종목지정사유추가"):
        return "additional"
    if t.startswith("관리종목지정사유일부해제"):
        return "partial_release"
    if t.startswith("관리종목해제") or t.startswith("관리종목지정해제"):
        return "release"
    if t.startswith("관리종목지정"):
        return "designate"
    return None


def designation_reason(title: str) -> str:
    """'관리종목…(사유)'에서 첫 여는 괄호부터 끝 괄호까지. 없으면 빈 문자열."""
    t = re.sub(r"^\s*\[[^\]]*\]\s*", "", title or "")
    m = re.match(r"\s*관리종목[^(]*\((.*)\)\s*$", t)
    return m.group(1).strip() if m else ""


# 부실과 거리가 먼 지정 사유 (10/12 설계: 주식분산·거래량·사외이사 요건 제외)
NON_DISTRESS_KEYWORDS = (
    "주식분산", "소액주주", "거래량", "사외이사", "감사위원회", "지배구조",
    "주가미달", "동전주", "공시서류",  # 2026.7 신설 주가 요건 / 단순 공시서류 지연
)

DISTRESS_GROUPS = {  # 순서가 우선순위: '자기자본 50% 초과 법인세비용차감전손실'은 loss
    "audit": ("감사의견", "감사범위", "의견거절", "부적정", "한정", "검토의견", "검토(감사)의견"),
    "loss": ("법인세비용차감전", "계속사업손실", "영업손실"),
    "capital": ("자본잠식", "자기자본"),
    "sales": ("매출액",),
    "market_cap": ("시가총액",),
    "report": ("사업보고서", "반기보고서", "분기보고서", "미제출"),
    "default": ("부도", "회생", "파산", "은행거래정지"),
    "substantive": ("실질심사", "상장적격성", "횡령", "배임", "불성실공시"),
    "delisting_cause": ("상장폐지사유",),
}


def reason_group(reason: str) -> str:
    r = normalize(reason)
    if not r:
        return "unknown"
    if any(k in r for k in NON_DISTRESS_KEYWORDS):
        return "non_distress"
    for group, keys in DISTRESS_GROUPS.items():
        if any(k in r for k in keys):
            return group
    return "other"


# ---------------------------------------------------------------- 공시 이벤트
# 실제 제목 분포 점검(DEVLOG #12)에서 나온 오분류를 막는 공통 제외 규칙:
#   자회사·종속회사 공시(모회사 자신의 사건이 아님), 결정 철회, 풍문 조회공시, 진행사항·판결 등 후속 공시
_NOT_OWN_EVENT = ("종속회사의주요경영사항", "자회사의주요경영사항", "철회", "조회공시", "풍문")


def event_type(title: str) -> str | None:
    """공시 이벤트 유형. 회사 자신의 '발생' 공시만 센다."""
    t = normalize(title)
    if any(k in t for k in _NOT_OWN_EVENT):
        return None
    if "전환사채권발행결정" in t or "신주인수권부사채권발행결정" in t:
        return "cb_bw"
    if "교환사채권발행결정" in t:
        return "eb"
    if "유상증자결정" in t:
        return "rights_offering"
    if "횡령" in t or "배임" in t:
        if any(k in t for k in ("진행사항", "판결", "해소", "종결", "혐의설")):
            return None
        return "embezzlement"
    if "최대주주" in t and "변경" in t:
        # '최대주주변경을수반하는주식양수도계약체결' 등은 계약 단계 (실제 변경 아님)
        if any(k in t for k in ("수반하는", "계약", "담보")):
            return "owner_change_contract"
        # 실제 변경 공시만: '최대주주변경', 최대주주가 명목회사·조합일 때 그 최대주주의 변경
        if t.startswith("최대주주변경") or t.startswith("최대주주인명목회사"):
            return "owner_change"
        return None  # 변경 추진, 우선협상대상자 선정, 변경 관련 안내 등
    return None
