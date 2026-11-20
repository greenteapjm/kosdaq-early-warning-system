"""forecast_ttm.py 결과 점검 (DART 캐시만 읽는다. 새 호출 없음).

1. 분기보고서 손익 줄에 누적 금액(thstrm_add_amount)이 비어 3개월치로 대신 들어간 회사가 있는지
2. 최근 4개 분기로 만든 모형 변수가 2025년 연간(사업보고서)으로 만든 값과 얼마나 비슷한지
3. 극단값·확률 분포

    python team/forecast/check_ttm.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import forecast_ttm as F  # noqa: E402
from team_rules import PL, extract_core, ratios  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    client = F.DartClient(F.load_api_key(), offline=True)
    res = pd.read_csv(F.OUT / f"forecast_{F.TAG}.csv", encoding="utf-8-sig", dtype={"종목코드": str})
    uni, _ = F.universe(client, refresh=False)
    uni = uni[uni["code"].isin(res["종목코드"])]

    no_add, rows = [], []
    for u in uni.itertuples():
        body = {k: client.get("fnlttSinglAcntAll.json", corp_code=u.corp_code, bsns_year=str(y), reprt_code=rc, fs_div="OFS")
                for k, (y, rc) in F.REPORTS.items()}
        for k in ("q26", "q25"):
            pl = [r for r in body[k].get("list") or [] if r.get("sj_nm") in PL]
            if pl and all(r.get("thstrm_add_amount") in (None, "") for r in pl):
                no_add.append((u.code, u.name, k))
        a = F.to_long(body["a25"].get("list") or [], quarterly=False)
        c = extract_core(a, ["cum", "prev_cum"])
        cur = {k: c[k]["cum"] for k in c}
        prev = {k: c[k]["prev_cum"] for k in c}
        r = ratios(cur, prev)
        rows.append({"종목코드": u.code, "연간_ROA": r["ROA_총포괄이익"], "연간_총부채회전율": r["총부채회전율"], "연간_자본잠식률": r["자본잠식률"]})

    print(f"[1] 분기 손익에 누적 금액이 없는 보고서: {len(no_add)}건")
    for x in no_add[:15]:
        print("   ", x)
    cmp_ = res.merge(pd.DataFrame(rows), on="종목코드")
    print("\n[2] 최근 4개 분기 값 vs 2025년 연간 값 (같은 회사)")
    for t, an in (("ROA_총포괄이익(%)", "연간_ROA"), ("총부채회전율(회)", "연간_총부채회전율"), ("자본잠식률", "연간_자본잠식률")):
        a, b = cmp_[t].astype(float), cmp_[an].astype(float)
        ok = a.notna() & b.notna()
        rho = pd.Series(a[ok]).rank().corr(pd.Series(b[ok]).rank())
        print(f"   {t:16s} 비교 {int(ok.sum())}곳, 순위상관 {rho:.3f}, 중앙값 최근4분기 {a.median():.3f} / 연간 {b.median():.3f}")
    print("\n[3] 분포")
    for t in ("ROA_총포괄이익(%)", "총부채회전율(회)", "자본잠식률"):
        s = res[t].astype(float)
        print(f"   {t:16s} 결측 {int(s.isna().sum())}, 1%/50%/99% = {s.quantile(.01):.2f} / {s.median():.2f} / {s.quantile(.99):.2f}, 최소 {s.min():.2f}, 최대 {s.max():.2f}")
    p = res["예측확률"].astype(float)
    print(f"   예측확률: 0.5 이상 {int((p >= .5).sum())}곳 ({(p >= .5).mean():.1%}), 0.9 이상 {int((p >= .9).sum())}곳, 중앙값 {p.median():.3f}")
    print(f"   유상증자 있음 {int(res['유상증자 여부'].sum())}곳, 통화 KRW 아님 {int((res['통화'] != 'KRW').sum())}곳, 모형 변수 보간 {int(res['보간한 모형 변수'].notna().sum())}곳")
    print("\n[4] 예측확률 상위 15곳")
    print(res.head(15)[["순위", "종목코드", "회사명", "예측확률", "ROA_총포괄이익(%)", "총부채회전율(회)", "자본잠식률", "유상증자 여부"]].to_string(index=False))


if __name__ == "__main__":
    main()
