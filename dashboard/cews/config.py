"""Project paths and research-design parameters.

All design choices that the team may still change (기준일, 예측 기간, 공시 집계 창)
live here so the whole pipeline can be re-run with a different design.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
DB_PATH = DATA / "cews.db"
DASHBOARD = ROOT / "dashboard"
DASHBOARD_DATA = DASHBOARD / "data"

for _p in (DATA, CACHE, RAW, PROCESSED):
    _p.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Design:
    # 정보기준일 방식: 예측 시점 = t년 4월 30일, t-1 사업연도 재무제표 사용,
    # 예측 대상 = t년 5월 1일 ~ t+1년 4월 30일 관리종목 신규 지정.
    first_pred_year: int = 2016   # FY2015 재무제표(DART 제공 시작 연도) 사용
    last_labeled_pred_year: int = 2025  # 2025-05-01 ~ 2026-04-30 창까지 결과 확정
    pred_month: int = 4
    pred_day: int = 30
    horizon_months: int = 12
    event_window_months: int = 24
    # 2026년 7월 주가 요건(동전주) 관리종목 신설 이전까지만 라벨로 사용
    label_cutoff: str = "2026-04-30"
    # 이벤트·라벨 수집 범위 (첫 예측 시점의 24개월 전부터)
    collect_start: str = "2014-01-01"


DESIGN = Design()


def load_api_key() -> str:
    """Read DART_API_KEY from the environment or from ROOT/.env (no extra dependency)."""
    key = os.environ.get("DART_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DART_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
                if key:
                    return key
    raise RuntimeError(
        "DART_API_KEY가 없습니다. .env.example을 .env로 복사하고 키를 넣어 주세요."
    )
