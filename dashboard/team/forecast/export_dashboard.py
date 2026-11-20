"""2027년 관리종목 예측 결과(output/forecast_2026Q3.csv 등)를 대시보드 자료(dashboard_v2/data/forecast.json)로 옮기고
단일 HTML을 다시 묶는다.

    python team/forecast/forecast_ttm.py        # 예측 다시 계산 (필요할 때)
    python team/forecast/export_dashboard.py    # → dashboard_v2/data/forecast.json + CEWS_팀모형_대시보드_v2.html
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
TEAM = HERE.parent
sys.path.insert(0, str(TEAM))
import build_dashboard_v2 as B  # noqa: E402

TAG = "2026Q3"
PERIOD = {"period": "2025년 4분기~2026년 3분기", "period_to": "2026년 3분기", "asof": "2026년 9월 말"}  # forecast_ttm.REPORTS와 같은 기간
OUT = HERE / "output"
DEST = B.OUT_DIR / "data" / "forecast.json"
MODELS = {"logit": "", "rf": "RF ", "xgb": "XGB "}  # CSV 열 이름 앞부분
XCOLS = {"ROA_총포괄이익": "ROA_총포괄이익(%)", "총부채회전율": "총부채회전율(회)", "자본잠식률": "자본잠식률", "유상증자": "유상증자 여부"}
FIN = {"revenue": "최근1년 매출(원)", "op": "최근1년 영업이익(원)", "ni": "최근1년 당기순이익(원)", "ci": "최근1년 총포괄이익(원)",
       "cfo": "최근1년 영업현금흐름(원)", "assets": "자산(원,9월말)", "liabilities": "부채(원,9월말)", "equity": "자본(원,9월말)",
       "capital": "자본금(원,9월말)"}


def num(v, nd=None):
    if v is None or pd.isna(v):
        return None
    v = float(v)
    if not math.isfinite(v):
        return None
    return round(v, nd) if nd is not None else (int(v) if v.is_integer() else v)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    r = pd.read_csv(OUT / f"forecast_{TAG}.csv", encoding="utf-8-sig", dtype={"종목코드": str})
    s = json.loads((OUT / f"summary_{TAG}.json").read_text(encoding="utf-8"))
    sk = pd.read_csv(OUT / f"skipped_{TAG}.csv", encoding="utf-8-sig", dtype={"종목코드": str})
    rank_col = {"logit": "순위", "rf": "RF 순위", "xgb": "XGB 순위"}
    top_col = {"logit": "상위N 경보", "rf": "RF 상위N 경보", "xgb": "XGB 상위N 경보"}
    contrib = [c for c in r.columns if c.startswith("기여_")]
    companies = []
    for row in r.to_dict("records"):
        imp = row.get("보간한 모형 변수")
        companies.append({
            "code": row["종목코드"], "name": row["회사명"], "industry": row["업종"] if isinstance(row["업종"], str) else "",
            "p": {m: num(row[f"{pre}예측확률"], 6) for m, pre in MODELS.items()},
            "rank": {m: int(row[rank_col[m]]) for m in MODELS},
            "top": {m: row[top_col[m]] == "경보" for m in MODELS},
            "x": {k: num(row[c], 6) for k, c in XCOLS.items()},
            "contrib": {c[len("기여_"):]: num(row[c], 4) for c in contrib},
            "imputed": [v.strip() for v in imp.split(",")] if isinstance(imp, str) and imp.strip() else [],
            "fin": {k: num(row[c]) for k, c in FIN.items()},
            "currency": row["통화"] if isinstance(row["통화"], str) else "KRW",
        })
    tn = s["top_n"]
    data = {
        "meta": {"tag": TAG, **PERIOD, "generated_at": s["generated_at"], "basis": s["basis"], "target": s["target"], "model": s["model"],
                 "universe": s["universe"], "predicted": s["predicted"], "skipped": s["skipped"], "skipped_reasons": s["skipped_reasons"],
                 "alarms_05": s["alarms"]},
        "top_n": tn,
        "companies": companies,
        "skipped": [{"code": x["종목코드"], "name": x["회사명"], "reason": x["사유"]} for x in sk.to_dict("records")],
    }
    DEST.parent.mkdir(parents=True, exist_ok=True)
    DEST.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    print(f"예측 자료: {DEST} ({len(companies)}개사, 상위 {tn['n']}곳)")
    print(f"대시보드: {B.bundle()}")


if __name__ == "__main__":
    main()
