"""최근 4개 분기(2025년 4분기 + 2026년 1~3분기) 재무로 코스닥 상장사의
'앞으로 12개월 안 관리종목 신규 지정' 예측확률을 구한다.

    python team/forecast/forecast_ttm.py                 # 수집(캐시 이어받기) → 계산 → 결과 저장
    python team/forecast/forecast_ttm.py --refresh-kind  # KIND 상장·관리종목 목록을 오늘 기준으로 다시 받기
    python team/forecast/forecast_ttm.py --limit 30      # 시험 실행 (앞 30개사만)

- 대상: KIND 현재 코스닥 상장법인 중 SPAC 제외, 12월 결산, 지금 관리종목이 아닌 회사
  (1:1 매칭은 실제 지정 결과를 알아야 만들 수 있어 미래 예측에는 쓰지 않는다)
- 자료: DART 단일회사 전체 재무제표(별도) — 2026년 3분기보고서, 2025년 3분기보고서, 2025년 사업보고서
- 1년치 만들기: 흐름 값(매출·이익·영업현금흐름) = 2026년 1~9월 누적 + (2025년 연간 − 2025년 1~9월 누적)
               시점 값(자산·부채·자본·자본금) = 2026년 9월 말, 평균·증가율의 비교 시점 = 2025년 9월 말
               유상증자 여부 = 2025년 4분기 ~ 2026년 3분기에 유상증자 금액이 있으면 1
- 전처리: team_rules.py (팀 문서 규칙. check_team_rules.py로 팀 FY2024 결과와 같은 값이 나오는 것을 확인함)
- 모형: 팀 최종 로지스틱 회귀 그대로 — 팀 학습 데이터로 다시 적합하고 계수가 팀 표와 같은지 확인한 뒤 적용
        (결측 보간 MICE·표준화도 학습 데이터 기준 그대로)
- 경보: 팀 기준(확률 0.5 이상)과 함께 '상위 N곳'도 표시한다.
        N = 예측한 회사 수 × 코스닥에서 해마다 관리종목으로 새로 지정된 비율(2021~2025 평균, designation_rate 참고)
결과: team/forecast/output/forecast_2026Q3.csv (엑셀에서 바로 열림), summary_2026Q3.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import unicodedata
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
TEAM = HERE.parent
CEWS = TEAM.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(TEAM))
sys.path.insert(0, str(CEWS))

from team_rules import PL, capital_increase, extract_core, ratios  # noqa: E402
import build_dashboard_v2 as B  # noqa: E402
from cews import kind  # noqa: E402
from cews.collect import SPAC_PAT, corp_codes, parse_amount  # noqa: E402
from cews.config import load_api_key  # noqa: E402
from cews.dart import DartClient, QuotaExceeded  # noqa: E402

OUT = HERE / "output"
TAG = "2026Q3"
REPORTS = {  # 이름: (사업연도, 보고서 코드)
    "q26": (2026, "11014"),   # 2026년 3분기보고서
    "q25": (2025, "11014"),   # 2025년 3분기보고서
    "a25": (2025, "11011"),   # 2025년 사업보고서
}
FLOWS = ["revenue", "op", "ebt", "ni", "ci", "cfo"]
POINTS = ["assets", "liabilities", "equity", "capital"]


def log(m: str = "") -> None:
    print(m, flush=True)


# ---------------------------------------------------------------- 대상 회사
def universe(client: DartClient, refresh: bool) -> tuple[pd.DataFrame, dict]:
    listed = kind.kosdaq_listed(refresh=refresh)
    admin = kind.kosdaq_admin_current(refresh=refresh)
    n0 = len(listed)
    df = listed.rename(columns={"회사명": "name", "종목코드": "code", "업종": "industry", "결산월": "fiscal_month", "상장일": "listed_on"})
    df["spac"] = df["name"].str.contains(SPAC_PAT)
    df["fy12"] = df["fiscal_month"].astype(str).str.replace(" ", "").isin(["12월", "12"])
    df["admin_now"] = df["code"].isin(set(admin["종목코드"]))
    counts = {"코스닥 상장법인": n0, "SPAC 제외": int(df["spac"].sum()), "12월 결산 아님 제외": int((~df["spac"] & ~df["fy12"]).sum()),
              "현재 관리종목 제외": int((~df["spac"] & df["fy12"] & df["admin_now"]).sum())}
    df = df[~df["spac"] & df["fy12"] & ~df["admin_now"]].copy()
    cc = corp_codes(client).dropna(subset=["stock_code"]).drop_duplicates("stock_code", keep="last")
    df = df.merge(cc[["stock_code", "corp_code"]], left_on="code", right_on="stock_code", how="left")
    counts["DART 고유번호 없음 제외"] = int(df["corp_code"].isna().sum())
    df = df.dropna(subset=["corp_code"])
    counts["대상"] = len(df)
    return df[["code", "name", "industry", "listed_on", "corp_code"]].reset_index(drop=True), counts


DESIG_CSV = "지정내역_2021-2025_코스닥_SPAC제외_업종.csv"  # 팀 노션 자료 (파일 이름 끝부분)


def designation_rate(refresh: bool = False) -> dict:
    """코스닥에서 해마다 관리종목으로 새로 지정된 회사의 비율 (2021~2025).

    분자: 팀 지정내역 CSV(코스닥, SPAC 제외)의 연도별 지정 회사 수 (한 해에 두 번 지정돼도 1곳)
    분모: 그해 1월 1일 코스닥 상장 회사 수(SPAC 제외, KIND)
          = 지금 상장 중이고 상장일이 그 전인 회사 + 그날 이후 상장폐지된 회사
    """
    f = next(p for p in (TEAM / "source" / "notion").glob("*.csv") if unicodedata.normalize("NFC", p.name).endswith(DESIG_CSV))
    d = pd.read_csv(f, encoding="utf-8-sig", dtype=str)
    d.columns = [unicodedata.normalize("NFC", c) for c in d.columns]
    new = d.groupby("연도")["종목코드"].nunique()
    L = kind.kosdaq_listed(refresh=refresh)
    D = kind.kosdaq_delisted(refresh=refresh)
    L = L[~L["회사명"].astype(str).str.contains(SPAC_PAT)]
    D = D[~D["회사명"].astype(str).str.contains(SPAC_PAT)]
    years = []
    for y, n in new.sort_index().items():
        jan1 = pd.Timestamp(f"{int(y)}-01-01")
        listed = int((L["상장일"] < jan1).sum() + (D["폐지일자"] >= jan1).sum())
        years.append({"연도": int(y), "신규 지정 회사": int(n), "1월 1일 상장 회사": listed, "비율": round(n / listed, 5)})
    return {"years": years, "rate": float(np.mean([r["비율"] for r in years])),
            "source": f"팀 {f.name} / KIND 상장법인·상장폐지 목록"}


# ---------------------------------------------------------------- DART 수집 → 긴 표
def to_long(rows: list[dict], quarterly: bool) -> pd.DataFrame:
    """DART 응답을 team_rules가 읽는 긴 표로. cum = 이번 기간(분기보고서 손익은 누적), prev_cum = 비교 기간."""
    recs = []
    for r in rows:
        st = r.get("sj_nm", "")
        if quarterly and st in PL:
            cum = parse_amount(r.get("thstrm_add_amount")) if r.get("thstrm_add_amount") not in (None, "") else parse_amount(r.get("thstrm_amount"))
            prev = parse_amount(r.get("frmtrm_add_amount")) if r.get("frmtrm_add_amount") not in (None, "") else parse_amount(r.get("frmtrm_amount"))
        else:
            cum, prev = parse_amount(r.get("thstrm_amount")), parse_amount(r.get("frmtrm_amount"))
        recs.append({"statement": st, "account_id": r.get("account_id", ""), "account_nm": r.get("account_nm", ""),
                     "account_detail": r.get("account_detail", ""), "cum": cum, "prev_cum": prev, "currency": r.get("currency", "")})
    return pd.DataFrame(recs, columns=["statement", "account_id", "account_nm", "account_detail", "cum", "prev_cum", "currency"])


def fetch_all(client: DartClient, uni: pd.DataFrame, workers: int = 4) -> dict:
    jobs = [(row.corp_code, k) for row in uni.itertuples() for k in REPORTS]
    got: dict = {}

    def one(job):
        corp, k = job
        yr, rc = REPORTS[k]
        body = client.get("fnlttSinglAcntAll.json", corp_code=corp, bsns_year=str(yr), reprt_code=rc, fs_div="OFS")
        return job, (body.get("list") or []) if body.get("status") == "000" else []

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(one, j) for j in jobs]
        for f in as_completed(futs):
            try:
                job, rows = f.result()
            except QuotaExceeded as e:
                raise SystemExit(f"DART 일일 호출 한도에 닿았습니다: {e}. 내일 다시 실행하면 캐시된 부분은 건너뛰고 이어서 받습니다.")
            got[job] = rows
            done += 1
            if done % 300 == 0 or done == len(jobs):
                log(f"  DART {done}/{len(jobs)} (새로 호출 {client.calls_this_run}, 캐시 {client.cache_hits})")
    return got


# ---------------------------------------------------------------- 1년치(최근 4개 분기) 값 만들기
def ttm_row(rep: dict[str, pd.DataFrame]) -> tuple[dict | None, str]:
    missing = [k for k in REPORTS if rep[k].empty]
    if missing:
        names = {"q26": "2026년 3분기보고서", "q25": "2025년 3분기보고서", "a25": "2025년 사업보고서"}
        return None, "보고서 없음: " + ", ".join(names[k] for k in missing)
    q26 = extract_core(rep["q26"], ["cum"])
    q25 = extract_core(rep["q25"], ["cum", "prev_cum"])
    a25 = extract_core(rep["a25"], ["cum", "prev_cum"])

    def add(*xs):
        return None if any(x is None for x in xs) else sum(xs)

    cur = {k: q26[k]["cum"] for k in POINTS}
    for k in FLOWS:  # 2026 1~9월 + (2025 연간 − 2025 1~9월)
        a, b, c = q26[k]["cum"], a25[k]["cum"], q25[k]["cum"]
        cur[k] = None if None in (a, b, c) else a + b - c
    prev = {k: q25[k]["cum"] for k in POINTS}
    r_prev = None if None in (q25["revenue"]["cum"], a25["revenue"]["prev_cum"], q25["revenue"]["prev_cum"]) else \
        q25["revenue"]["cum"] + a25["revenue"]["prev_cum"] - q25["revenue"]["prev_cum"]
    flow_prev = {"revenue": r_prev}
    rights = capital_increase(rep["q26"], "cum") > 0 or (capital_increase(rep["a25"], "cum") - capital_increase(rep["q25"], "cum")) > 0
    currency = next((c for c in rep["q26"]["currency"] if c), "KRW")
    rat = ratios(cur, prev, flow_prev)
    if currency != "KRW":  # 팀 규칙: 외화 공시는 비율은 그대로, log 규모 변수만 결측(환율 미입력)
        rat["log_총자산"] = np.nan
        rat["log_매출액"] = np.nan
    return {**rat, "유상증자": int(rights), "currency": currency,
            **{f"ttm_{k}": cur[k] for k in FLOWS}, **{f"pt_{k}": cur[k] for k in POINTS}}, ""


# ---------------------------------------------------------------- 팀 모형 (다시 적합하고 팀 결과와 대조)
# Random Forest · XGBoost 설정: 팀 GitHub 노트북 notebooks/distress_pipeline_v5.ipynb (2026-11-15)의
# 모형 생성 고정값 + RandomizedSearchCV best_params_ 출력값 그대로. 노트북에 라이브러리 버전이 없어
# 이 컴퓨터의 버전으로 학습한다 (2024 테스트: XGB 지표는 팀과 같고, RF AUC는 0.9019로 팀 0.9008과 0.0011 차이).
RF_PARAMS = dict(random_state=42, n_jobs=-1, bootstrap=True, class_weight="balanced", max_depth=3, max_features="log2",
                 min_samples_leaf=4, min_samples_split=13, n_estimators=609)
XGB_PARAMS = dict(objective="binary:logistic", eval_metric="logloss", tree_method="hist", random_state=42, n_jobs=1,
                  colsample_bytree=0.9594216754108317, gamma=3.0321452982979498, learning_rate=0.010317753795327886, max_depth=7,
                  min_child_weight=9, n_estimators=198, reg_alpha=7.846127244566433, reg_lambda=0.08654294183839553,
                  subsample=0.7221455441377573)


def team_model() -> dict:
    warnings.filterwarnings("ignore")
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.experimental import enable_iterative_imputer  # noqa: F401
    from sklearn.impute import IterativeImputer
    from sklearn.linear_model import BayesianRidge
    from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score
    from xgboost import XGBClassifier
    import statsmodels.api as sm

    team = json.loads(B.TEAM.read_text(encoding="utf-8"))
    full = B.load_panel(B.find_panel(None))
    # 노트북과 같은 순서: 분석연도 → 종목코드(숫자) 순으로 정렬한 뒤 같은 회사는 첫 해만 (트리 모형은 학습 행 순서에 따라 무작위 추출이 달라진다)
    full = full.assign(_c=full["code"].astype(int)).sort_values(["year", "_c"]).reset_index(drop=True)
    df = full[~full.duplicated("code", keep="first")]
    tr = df[df.year.isin(team["split"]["train_years"])].reset_index(drop=True)
    te = df[df.year.isin(team["split"]["test_years"])].reset_index(drop=True)
    cont = [c for c in full.columns if c not in B.ID and c != "_c"]
    keep = [c for c in cont if tr[c].isna().mean() <= team["missing"]["max_missing_rate"]]
    mp = team["mice"]["params"]
    imp = IterativeImputer(estimator=BayesianRidge(), initial_strategy=mp["initial_strategy"], imputation_order=mp["imputation_order"],
                           tol=mp["tol"], max_iter=mp["max_iter"], random_state=mp["random_state"],
                           min_value=tr[keep].min().values, max_value=tr[keep].max().values)
    Xtr = pd.DataFrame(imp.fit_transform(tr[keep]), columns=keep)
    Xte = pd.DataFrame(imp.transform(te[keep]), columns=keep)
    base = [v for v in B.SELECTED if v in keep]
    mu, sd = Xtr[base].mean(), Xtr[base].std(ddof=0)

    def design(X, dummy):
        Z = (X[base] - mu) / sd
        Z["유상증자"] = np.asarray(dummy, dtype=int)
        Z["자본잠식률×유상증자"] = Z["자본잠식률"] * Z["유상증자"]
        return Z[B.SELECTED]

    Ztr, Zte = design(Xtr, tr["유상증자"]), design(Xte, te["유상증자"])
    res = sm.Logit(tr.y.values, sm.add_constant(Ztr)).fit(disp=0, maxiter=500)
    for row in team["coefs"]["rows"]:
        if abs(res.params[row["var"]] - row["coef"]) > 5e-5:
            raise SystemExit(f"다시 적합한 계수가 팀 표와 다릅니다: {row['var']} {res.params[row['var']]:.4f} vs {row['coef']}")
    rf = RandomForestClassifier(**RF_PARAMS).fit(Ztr, tr.y.values)
    xgb = XGBClassifier(**XGB_PARAMS).fit(Ztr, tr.y.values)

    check = {}
    for key, p in (("logit", res.predict(sm.add_constant(Zte, has_constant="add")).values),
                   ("rf", rf.predict_proba(Zte)[:, 1]), ("xgb", xgb.predict_proba(Zte)[:, 1])):
        yh = (p >= 0.5).astype(int)
        got = {"auc": roc_auc_score(te.y, p), "pr_auc": average_precision_score(te.y, p), "recall": recall_score(te.y, yh),
               "precision": precision_score(te.y, yh), "f1": f1_score(te.y, yh)}
        check[key] = {k: {"재현": round(float(v), 4), "팀": team["metrics"][key][k]} for k, v in got.items()}
    return {"imp": imp, "keep": keep, "base": base, "mu": mu, "sd": sd, "logit": res, "rf": rf, "xgb": xgb,
            "design": design, "check": check}


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-kind", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    import statsmodels.api as sm

    log("[1] 팀 모형 다시 적합 (로지스틱 + 노트북 설정의 Random Forest · XGBoost)")
    M = team_model()
    imp, keep, base, res = M["imp"], M["keep"], M["base"], M["logit"]
    log("  로지스틱 계수가 팀 표와 같습니다: " + ", ".join(f"{k} {res.params[k]:+.4f}" for k in res.params.index))
    log("  2024 테스트 성능 (재현 / 팀):")
    for key, lab in (("logit", "로지스틱"), ("rf", "RF"), ("xgb", "XGB")):
        log("    " + lab.ljust(6) + " " + "  ".join(f"{k} {v['재현']:.4f}/{v['팀']:.4f}" for k, v in M["check"][key].items()))

    log("\n[2] 대상 회사 (KIND 코스닥 상장법인)")
    client = DartClient(load_api_key())
    uni, counts = universe(client, a.refresh_kind)
    for k, v in counts.items():
        log(f"  {k}: {v}")
    if a.limit:
        uni = uni.head(a.limit)

    log(f"\n[3] DART 별도재무제표 수집 ({len(uni)}개사 × 보고서 3종, 이미 받은 것은 캐시)")
    got = fetch_all(client, uni)

    log("\n[4] 최근 4개 분기 값 계산 → 팀 모형 적용")
    rows, skipped = [], []
    for u in uni.itertuples():
        rep = {k: to_long(got.get((u.corp_code, k), []), quarterly=REPORTS[k][1] != "11011") for k in REPORTS}
        r, why = ttm_row(rep)
        if r is None:
            skipped.append({"종목코드": u.code, "회사명": u.name, "사유": why})
            continue
        rows.append({"code": u.code, "name": u.name, "industry": u.industry, **r})
    if not rows:  # 예: --limit로 고른 회사가 모두 갓 상장해 보고서가 없을 때
        log(f"  계산할 수 있는 회사가 없습니다 (제외 {len(skipped)}곳: {', '.join(sorted({s['사유'] for s in skipped}))}). 결과 파일은 그대로 둡니다.")
        return
    X = pd.DataFrame(rows)
    need = [c for c in keep if c not in X.columns]
    for c in need:
        X[c] = np.nan
    raw_missing = X[base].isna()
    Xi = pd.DataFrame(imp.transform(X[keep]), columns=keep, index=X.index)
    Z = M["design"](Xi, X["유상증자"].values)
    p = res.predict(sm.add_constant(Z, has_constant="add")).values
    p_rf = M["rf"].predict_proba(Z)[:, 1]
    p_xgb = M["xgb"].predict_proba(Z)[:, 1]
    contrib = Z.mul(res.params[B.SELECTED], axis=1)
    rank = lambda v: pd.Series(-v).rank(method="min").astype(int).values  # 같은 확률이면 같은 순위

    log("\n[5] 상위 N곳 경보: N = 예측한 회사 수 × 해마다 새로 지정된 비율")
    dr = designation_rate(a.refresh_kind)
    for y in dr["years"]:
        log(f"  {y['연도']}년: 신규 지정 {y['신규 지정 회사']}곳 / 1월 1일 상장 {y['1월 1일 상장 회사']}곳 = {y['비율']:.2%}")
    n_top = int(round(dr["rate"] * len(X)))
    log(f"  평균 {dr['rate']:.2%} × {len(X)}곳 = N {n_top}곳 (경계에서 확률이 같으면 함께 포함)")
    r_lg, r_rf, r_xgb = rank(p), rank(p_rf), rank(p_xgb)
    t_lg, t_rf, t_xgb = r_lg <= n_top, r_rf <= n_top, r_xgb <= n_top
    mark = lambda t: np.where(t, "경보", "")

    out = pd.DataFrame({
        "순위": r_lg,
        "종목코드": X["code"], "회사명": X["name"], "업종": X["industry"],
        "예측확률": np.round(p, 6), "상위N 경보": mark(t_lg), "판정(임계값 0.5)": np.where(p >= 0.5, "경보", "정상"),
        "RF 예측확률": np.round(p_rf, 6), "RF 순위": r_rf, "RF 상위N 경보": mark(t_rf), "RF 판정": np.where(p_rf >= 0.5, "경보", "정상"),
        "XGB 예측확률": np.round(p_xgb, 6), "XGB 순위": r_xgb, "XGB 상위N 경보": mark(t_xgb), "XGB 판정": np.where(p_xgb >= 0.5, "경보", "정상"),
        "세 모형 모두 상위N": np.where(t_lg & t_rf & t_xgb, "예", ""),
        "세 모형 모두 경보": np.where((p >= 0.5) & (p_rf >= 0.5) & (p_xgb >= 0.5), "예", ""),
        "ROA_총포괄이익(%)": X["ROA_총포괄이익"].round(4), "총부채회전율(회)": X["총부채회전율"].round(4),
        "자본잠식률": X["자본잠식률"].round(6), "유상증자 여부": X["유상증자"],
        "보간한 모형 변수": raw_missing.apply(lambda r: ", ".join(c for c in base if r[c]), axis=1),
        **{f"기여_{k}": contrib[k].round(4) for k in B.SELECTED},
        "최근1년 매출(원)": X["ttm_revenue"], "최근1년 총포괄이익(원)": X["ttm_ci"], "자본(원,9월말)": X["pt_equity"], "자본금(원,9월말)": X["pt_capital"],
        "최근1년 영업이익(원)": X["ttm_op"], "최근1년 당기순이익(원)": X["ttm_ni"], "최근1년 영업현금흐름(원)": X["ttm_cfo"],
        "자산(원,9월말)": X["pt_assets"], "부채(원,9월말)": X["pt_liabilities"],
        "통화": X["currency"],
    }).sort_values("순위")
    OUT.mkdir(parents=True, exist_ok=True)
    csv = OUT / f"forecast_{TAG}.csv"
    out.to_csv(csv, index=False, encoding="utf-8-sig")
    pd.DataFrame(skipped).to_csv(OUT / f"skipped_{TAG}.csv", index=False, encoding="utf-8-sig")
    summary = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "basis": "2025년 4분기 + 2026년 1~3분기 (별도재무제표)",
        "target": "앞으로 12개월 안 코스닥 관리종목 신규 지정",
        "model": "팀 최종 모형 3개 (변수 5개, 임계값 0.5): 로지스틱 회귀 / Random Forest · XGBoost는 팀 GitHub 노트북 설정 그대로",
        "test2024_check": M["check"],
        "universe": counts, "predicted": len(out), "skipped": len(skipped),
        "skipped_reasons": pd.Series([s["사유"] for s in skipped]).value_counts().to_dict() if skipped else {},
        "alarms": {"logit": int((p >= 0.5).sum()), "rf": int((p_rf >= 0.5).sum()), "xgb": int((p_xgb >= 0.5).sum()),
                   "all_three": int(((p >= 0.5) & (p_rf >= 0.5) & (p_xgb >= 0.5)).sum())},
        "top_n": {"n": n_top, "rate": round(dr["rate"], 5), "rate_by_year": dr["years"], "rate_source": dr["source"],
                  "rule": "예측한 회사 수 × 2021~2025년 평균 신규 지정 비율, 반올림. 경계에서 확률이 같은 회사는 함께 포함",
                  "alarms": {"logit": int(t_lg.sum()), "rf": int(t_rf.sum()), "xgb": int(t_xgb.sum()),
                             "all_three": int((t_lg & t_rf & t_xgb).sum()), "any": int((t_lg | t_rf | t_xgb).sum())},
                  "cutoff_prob": {"logit": float(p[t_lg].min()), "rf": float(p_rf[t_rf].min()), "xgb": float(p_xgb[t_xgb].min())}},
        "imputed_any": int((out["보간한 모형 변수"] != "").sum()),
        "dart_calls_this_run": client.calls_this_run,
    }
    (OUT / f"summary_{TAG}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    al = summary["alarms"]
    log(f"  예측 {len(out)}개사, 자료 부족으로 제외 {len(skipped)}개사, 모형 변수 보간 {summary['imputed_any']}개사")
    log(f"  경보(0.5 이상): 로지스틱 {al['logit']}, RF {al['rf']}, XGB {al['xgb']}, 세 모형 모두 {al['all_three']}")
    tn = summary["top_n"]
    log(f"  상위 {n_top}곳 경보: 로지스틱 {tn['alarms']['logit']}, RF {tn['alarms']['rf']}, XGB {tn['alarms']['xgb']}, "
        f"세 모형 모두 {tn['alarms']['all_three']}, 하나라도 {tn['alarms']['any']}")
    log("  상위 N곳 마지막 확률: " + ", ".join(f"{k} {v:.4f}" for k, v in tn["cutoff_prob"].items()))
    log(f"\n결과: {csv}")


if __name__ == "__main__":
    main()
