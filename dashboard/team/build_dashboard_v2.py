"""팀 최종 모형 대시보드(v2) 데이터를 만든다.

    python team/build_dashboard_v2.py            # 데이터 → dashboard_v2/data/dashboard.json + 단일 HTML
    python team/build_dashboard_v2.py --bundle-only   # 화면 파일만 고쳤을 때: 단일 HTML만 다시 만든다

2026-11-16 팀 노션 'Step2: Statistics & Modeling'의 절차를 그대로 따른다.
  1. 통합 파일 model_raw 시트 → 같은 회사가 여러 해에 나오면 첫 해 행만 남김 (446행 → 395행)
  2. 분석연도로 학습(2020~2023) / 테스트(2024) 분할
  3. 학습 데이터 결측률 50% 초과 변수 제외 (EBITDA마진율)
  4. MICE (IterativeImputer + BayesianRidge, median, ascending, tol 0.001, 12회, 학습 범위로 제한), 학습 fit → 테스트 transform
  5. 팀이 단계선택으로 고른 5개 변수로 로지스틱 회귀
     (연속형은 표준화, 유상증자 더미는 0/1 그대로, 상호작용 = 유상증자 더미 × 표준화한 자본잠식률)
  6. 2024년 테스트 기업 예측

이 스크립트가 직접 계산하는 것은 로지스틱 회귀뿐이고, 그 결과(계수·적합도·테스트 성능)가
team_reported_v2.json 의 팀 표와 소수 넷째 자리까지 같지 않으면 멈춘다.
Random Forest·XGBoost는 노션에 하이퍼파라미터가 없어 다시 돌리지 않는다.
두 모형의 성능표·SHAP·ROC는 팀이 적은 값(team_reported_v2.json)만 싣는다.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import sys
import unicodedata
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SRC_NEW = HERE / "source" / "notion_1116"      # 11/16 export에서 바뀐 파일
SRC_OLD = HERE / "source" / "notion"           # 11/13 export (연도별 파일·매칭 파일은 그대로)
TEAM = HERE / "team_reported_v2.json"
NB_PROBS = HERE / "source" / "github" / "test2024_probs_v5.csv"  # 팀 GitHub 노트북에 저장된 테스트 회사별 확률 (source/github/README.md)
OUT_DIR = HERE / "dashboard_v2"
BUNDLE_NAME = "CEWS_팀모형_대시보드_v2.html"

# 패널 파일: --panel로 지정하지 않으면 아래 위치에서 가장 최근에 수정된 파일을 쓴다.
# 새 패널(예: FY2025가 들어간 통합 파일)을 받으면 source/panel/에 넣고 다시 빌드하면 된다.
PANEL_GLOBS = ["source/panel/*.xlsx", "source/notion_1116/model_dataset_v3_*.xlsx"]
COL = {"분석연도": "year", "종목코드": "code", "종목명": "name", "그룹": "group", "쌍번호": "pair",
       "전환사채의 발행_당기": "전환사채", "자본변동표__유상증자_별도재무제표_당기": "유상증자"}
EVENTS = {"유상증자": {"label": "유상증자", "source": "자본변동표 · 유상증자 (별도재무제표, 당기)"},
          "전환사채": {"label": "전환사채 발행", "source": "전환사채의 발행 (당기)"}}
ID = ["year", "code", "name", "group", "pair", "y"] + list(EVENTS)
X_SEP = "×"
SELECTED = ["ROA_총포괄이익", "총부채회전율", "자본잠식률", "유상증자", "자본잠식률×유상증자"]

CATEGORIES = {
    "수익성": ["ROA_영업이익", "ROA_세전이익", "ROA_당기순이익", "ROA_총포괄이익", "ROE_영업이익", "ROE_세전이익", "ROE_당기순이익",
            "영업이익률", "당기순이익률", "EBITDA마진율"],
    "안정성": ["부채비율", "자기자본비율", "자기자본현금흐름률", "현금흐름_영업수익", "현금흐름_총부채", "현금흐름_총자본", "현금흐름_총자산",
            "현금흐름_총차입부채"],
    "활동성": ["총자산회전율", "총부채회전율", "총자본회전율", "자본금회전율", "자기자본회전율"],
    "성장성": ["총자산증가율", "총부채증가율", "매출액증가율"],
    "기업규모": ["log_총자산", "log_매출액"],
    "부가": ["자본잠식률"],
}
# 정의는 연도별 모델 파일의 core_계정 시트 값으로 다시 계산해 model_raw 값과 같은지 확인한 것 (2024 파일 102개사 전부 일치)
DESC = {
    "ROA_영업이익": "영업이익 ÷ 평균 총자산 × 100", "ROA_세전이익": "세전이익 ÷ 평균 총자산 × 100",
    "ROA_당기순이익": "당기순이익 ÷ 평균 총자산 × 100", "ROA_총포괄이익": "총포괄이익 ÷ 평균 총자산 × 100",
    "ROE_영업이익": "영업이익 ÷ 평균 자본 × 100", "ROE_세전이익": "세전이익 ÷ 평균 자본 × 100", "ROE_당기순이익": "당기순이익 ÷ 평균 자본 × 100",
    "영업이익률": "영업이익 ÷ 매출액 × 100", "당기순이익률": "당기순이익 ÷ 매출액 × 100", "EBITDA마진율": "(영업이익 + 감가상각비) ÷ 매출액 × 100",
    "부채비율": "부채 ÷ 자본 × 100", "자기자본비율": "자본 ÷ 총자산 × 100", "자기자본현금흐름률": "영업현금흐름 ÷ 자본 × 100",
    "현금흐름_영업수익": "영업현금흐름 ÷ 매출액 × 100", "현금흐름_총부채": "영업현금흐름 ÷ 부채 × 100",
    "현금흐름_총자본": "영업현금흐름 ÷ 자본 × 100", "현금흐름_총자산": "영업현금흐름 ÷ 총자산 × 100",
    "현금흐름_총차입부채": "영업현금흐름 ÷ 총차입부채 × 100",
    "총자산회전율": "매출액 ÷ 평균 총자산", "총부채회전율": "매출액 ÷ 평균 부채", "총자본회전율": "매출액 ÷ 평균 자본",
    "자본금회전율": "매출액 ÷ 평균 자본금", "자기자본회전율": "매출액 ÷ 평균 자본",
    "총자산증가율": "(당기 총자산 ÷ 전기 총자산 − 1) × 100", "총부채증가율": "(당기 부채 ÷ 전기 부채 − 1) × 100",
    "매출액증가율": "(당기 매출액 ÷ 전기 매출액 − 1) × 100",
    "log_총자산": "ln(총자산)", "log_매출액": "ln(매출액)", "자본잠식률": "(1 − 자본 ÷ 자본금) × 100",
}
LABEL = {"ROA_총포괄이익": "ROA (총포괄이익)", "유상증자": "유상증자 여부", "자본잠식률×유상증자": "자본잠식률 × 유상증자"}
UNIT = {"총자산회전율": "회", "총부채회전율": "회", "총자본회전율": "회", "자본금회전율": "회", "자기자본회전율": "회",
        "log_총자산": "", "log_매출액": ""}
SCALE = {"자본잠식률": 100.0}      # 화면 표시 배율 (모델 파일 값 0.5 = 50%)
CORE_NAMES = {"매출액": "revenue", "영업이익": "op", "세전이익": "ebt", "순이익": "ni", "총포괄이익": "ci",
              "영업CF": "cfo", "자산": "assets", "부채": "liabilities", "자본": "equity", "자본금": "capital"}
MATCH_COL = {"pair": "쌍번호", "code": "종목코드", "label_year": "연도", "industry": "업종(KRX)", "sector": "산업 대분류",
             "match_level": "매칭수준", "designated_on": "지정일", "reason": "지정사유", "listed_on": "상장일",
             "status": "현재 상태", "url": "공시URL"}
FIGURES = {"roc": "fig_roc.png", "shap_rf": "fig_shap_rf.png", "shap_xgb": "fig_shap_xgb.png"}


def log(msg: str = "") -> None:
    print(msg, flush=True)


def nfc(s) -> str:
    return unicodedata.normalize("NFC", str(s))


def find_file(folder: Path, pattern: str) -> Path:
    """노션 export 파일 이름은 한글 자모가 풀려 있을 수 있어(NFD) 정규화한 뒤 찾는다."""
    rx = re.compile(pattern)
    hits = [p for p in folder.iterdir() if rx.search(nfc(p.name))]
    if len(hits) != 1:
        raise SystemExit(f"{folder.name}에서 '{pattern}' 파일을 정확히 하나 찾지 못했습니다 ({len(hits)}개)")
    return hits[0]


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def r(v, n=4):
    return None if v is None or pd.isna(v) or not math.isfinite(float(v)) else round(float(v), n)


def same(a, b, tol=5e-5) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol + 1e-12


# ---------------------------------------------------------------- data
def find_panel(arg: str | None) -> Path:
    if arg:
        p = Path(arg)
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.exists():
            raise SystemExit(f"패널 파일이 없습니다: {p}")
        return p
    hits = [p for g in PANEL_GLOBS for p in HERE.glob(g) if not p.name.startswith("~$")]
    if not hits:
        raise SystemExit("패널 파일을 찾지 못했습니다 (team/source/panel/ 또는 team/source/notion_1116/)")
    return max(hits, key=lambda p: p.stat().st_mtime)


def load_panel(p: Path) -> pd.DataFrame:
    df = pd.read_excel(p, sheet_name="model_raw", dtype={"종목코드": str}).rename(columns=COL)
    missing = [c for c in ID if c not in df.columns]
    if missing:
        raise SystemExit(f"{p.name} [model_raw]에 열이 없습니다: {missing}")
    df["code"] = df["code"].astype(str).str.zfill(6)
    df["y"] = df["y"].astype(int)
    df["pair"] = df["pair"].astype(str)
    return df


def load_core(year: int) -> dict:
    """연도별 모델 파일의 core_계정 시트 (재무 요약용). 통합 파일에는 이 시트가 없다."""
    p = SRC_OLD / f"model_dataset_v2_{year}.xlsx"
    if not p.exists():
        return {}
    c = pd.read_excel(p, sheet_name="core_계정", dtype={"종목코드": str})
    out = {}
    for _, row in c.iterrows():
        rec = {}
        for col, v in row.items():
            m = re.match(r"core_(.+)_(\d{4})$", str(col))
            if not m or m.group(1) not in CORE_NAMES:
                continue
            k, cy = CORE_NAMES[m.group(1)], int(m.group(2))
            slot = "cur" if cy == year else "prev" if cy == year - 1 else None
            if slot:
                rec.setdefault(k, {})[slot] = None if pd.isna(v) else float(v)
        out[(str(row["종목코드"]).zfill(6), str(row["쌍번호"]))] = rec
    return out


def load_matching() -> dict:
    p = find_file(SRC_OLD, r"매칭_2021-2025_전체\.csv$")
    m = pd.read_csv(p, encoding="utf-8-sig", dtype=str)
    m.columns = [nfc(c) for c in m.columns]
    out = {}
    for _, row in m.iterrows():
        rec = {k: (None if pd.isna(row.get(col)) else str(row.get(col)).strip()) for k, col in MATCH_COL.items() if k not in ("pair", "code")}
        out[(str(row[MATCH_COL["pair"]]), str(row[MATCH_COL["code"]]).zfill(6))] = rec
    return out


# ---------------------------------------------------------------- build
def build(panel: Path, strict: bool = False) -> dict:
    warnings.filterwarnings("ignore")
    from sklearn.experimental import enable_iterative_imputer  # noqa: F401
    from sklearn.impute import IterativeImputer
    from sklearn.linear_model import BayesianRidge
    from sklearn.metrics import average_precision_score, f1_score, precision_score, recall_score, roc_auc_score, roc_curve
    import statsmodels.api as sm
    from statsmodels.stats.outliers_influence import variance_inflation_factor

    team = json.loads(TEAM.read_text(encoding="utf-8"))
    problems: list[str] = []

    def check(ok: bool, msg: str, fatal: bool = True) -> None:
        log(f"  {'일치' if ok else '차이'}  {msg}")
        if not ok and fatal:
            problems.append(msg)

    full = load_panel(panel)
    cont = [c for c in full.columns if c not in ID]
    log(f"데이터: {panel.name} model_raw {len(full)}행, 재무비율 {len(cont)}개")

    # 1. 중복 기업 제거 — 같은 회사는 첫 해 행만
    full = full.sort_values("year", kind="stable").reset_index(drop=True)
    df = full[~full.duplicated("code", keep="first")].copy()
    log("\n[중복 기업 제거] 팀 표(3.2)와 비교")
    dd = team["dedupe"]
    check(len(full) == dd["rows_before"] and len(df) == dd["unique_companies"] and len(full) - len(df) == dd["rows_removed"]
          and int((full.groupby("code").size() > 1).sum()) == dd["dup_companies"],
          f"원본 {len(full)}행 → {len(df)}행 (제거 {len(full) - len(df)}행, 중복 회사 {int((full.groupby('code').size() > 1).sum())}개)")
    dedupe_out = {"rule": dd["rule"], "rows_before": int(len(full)), "unique_companies": int(len(df)), "rows_removed": int(len(full) - len(df)),
                  "dup_companies": int((full.groupby("code").size() > 1).sum())}
    by_year = []
    sp = team["split"]
    team_by = {t["year"]: t for t in dd["by_year"]}
    for y_ in sorted(int(v) for v in full.year.unique()):
        b, a = full[full.year == y_], df[df.year == y_]
        got = {"before_n": len(b), "before_pos": int(b.y.sum()), "after_n": len(a), "after_pos": int(a.y.sum())}
        t = team_by.get(y_)
        check(t is not None and all(got[k] == t[k] for k in got), f"{y_}: 제거 전 {got['before_n']}/{got['before_pos']} → 제거 후 {got['after_n']}/{got['after_pos']}")
        by_year.append({"year": y_, "label_year": y_ + 1, **got,
                        "split": "학습" if y_ in sp["train_years"] else "테스트" if y_ in sp["test_years"] else "미사용"})

    # 2. 분할
    tr = df[df.year.isin(sp["train_years"])].copy()
    te = df[df.year.isin(sp["test_years"])].copy()

    # 3. 결측률
    miss = tr[cont].isna().mean()
    dropped_missing = [c for c in cont if miss[c] > team["missing"]["max_missing_rate"]]
    log("\n[결측·중복 변수]")
    check(dropped_missing == team["missing"]["dropped"], f"결측률 50% 초과 제외: {dropped_missing}")
    keep = [c for c in cont if c not in dropped_missing]

    # 4. MICE
    mp = team["mice"]["params"]
    imp = IterativeImputer(estimator=BayesianRidge(), initial_strategy=mp["initial_strategy"], imputation_order=mp["imputation_order"],
                           tol=mp["tol"], max_iter=mp["max_iter"], random_state=mp["random_state"],
                           min_value=tr[keep].min().values, max_value=tr[keep].max().values)
    Xtr = pd.DataFrame(imp.fit_transform(tr[keep]), columns=keep, index=tr.index)
    Xte = pd.DataFrame(imp.transform(te[keep]), columns=keep, index=te.index)

    # 상관관계 (학습, 보간 후) — 완전 중복 변수
    cabs = Xtr.corr().abs()
    dup_pairs = [(a, b) for i, a in enumerate(keep) for b in keep[i + 1:] if cabs.loc[a, b] > team["correlation"]["dup_threshold"]]
    dups = team["correlation"]["dropped_duplicates"]
    check(len(dup_pairs) == len(dups) and all(any(d in pr for d in dups) for pr in dup_pairs),
          f"|r| > {team['correlation']['dup_threshold']} 쌍: {dup_pairs}")
    fin = [c for c in keep if c not in dups]
    check(len(fin) == team["correlation"]["n_remaining"], f"남은 연속형 변수 {len(fin)}개")
    corr = Xtr[fin].corr()

    # 5. 로지스틱 회귀 — 팀이 고른 5개 변수
    base = [v for v in SELECTED if v in fin]
    mu, sd = Xtr[base].mean(), Xtr[base].std(ddof=0)

    def design(X: pd.DataFrame, src: pd.DataFrame) -> pd.DataFrame:
        Z = (X[base] - mu) / sd
        Z["유상증자"] = src["유상증자"].values
        Z["자본잠식률×유상증자"] = Z["자본잠식률"] * Z["유상증자"]
        return Z[SELECTED]

    Ztr, Zte = design(Xtr, tr), design(Xte, te)
    ytr, yte = tr.y.values, te.y.values
    res = sm.Logit(ytr, sm.add_constant(Ztr)).fit(disp=0, maxiter=500)
    p_te = res.predict(sm.add_constant(Zte, has_constant="add")).values
    ci = res.conf_int()
    Zc = sm.add_constant(Ztr)
    vif = {c: variance_inflation_factor(Zc.values, i) for i, c in enumerate(Zc.columns) if c != "const"}

    log("\n[로지스틱 회귀] 팀 계수표(9.2)와 비교")
    for row in team["coefs"]["rows"]:
        v = row["var"]
        got = {"coef": res.params[v], "se": res.bse[v], "z": res.tvalues[v], "p": res.pvalues[v], "or": math.exp(res.params[v])}
        ok = all(same(got[k], row[k]) for k in got)
        ok_ci = same(math.exp(ci.loc[v, 0]), row["or_low"], 6e-5) and same(math.exp(ci.loc[v, 1]), row["or_high"], 6e-5)
        check(ok and ok_ci, f"{v:12s} 계수 {got['coef']:+.4f} · 표준오차 {got['se']:.4f} · p {got['p']:.4f} · 오즈비 {got['or']:.4f}")
        if row["vif"] is not None:
            check(same(vif[v], row["vif"]), f"{'':12s} VIF {vif[v]:.4f} (팀 {row['vif']:.4f})", fatal=False)
    tf = team["logit_fit"]
    check(same(res.prsquared, tf["pseudo_r2"]) and same(res.aic, tf["aic"], 0.05) and same(res.bic, tf["bic"], 0.05)
          and abs(res.llr_pvalue / tf["llr_p"] - 1) < 5e-3,
          f"적합도 Pseudo R² {res.prsquared:.4f} · AIC {res.aic:.1f} · BIC {res.bic:.1f} · LLR p {res.llr_pvalue:.2e}")

    thr = team["threshold"]
    yh = (p_te >= thr).astype(int)
    got_m = {"auc": roc_auc_score(yte, p_te), "pr_auc": average_precision_score(yte, p_te), "recall": recall_score(yte, yh),
             "precision": precision_score(yte, yh), "f1": f1_score(yte, yh)}
    def sig_mark(p):
        return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.1 else ""
    coef_rows = [{"var": v, "coef": r(res.params[v]), "se": r(res.bse[v]), "z": r(res.tvalues[v]), "p": r(res.pvalues[v]),
                  "or": r(math.exp(res.params[v])), "or_low": r(math.exp(ci.loc[v, 0])), "or_high": r(math.exp(ci.loc[v, 1])),
                  "sig": sig_mark(float(res.pvalues[v])), "vif": r(vif[v]) if v in vif else None} for v in res.params.index]
    fit_out = {"pseudo_r2": r(res.prsquared), "aic": r(res.aic, 1), "bic": r(res.bic, 1), "llr_p": float(res.llr_pvalue), "n": int(res.nobs)}

    log("\n[테스트 성능] 팀 표(8.3)와 비교")
    tm = team["metrics"]["logit"]
    check(all(same(got_m[k], tm[k]) for k in tm),
          "로지스틱 " + " · ".join(f"{k} {got_m[k]:.4f}" for k in tm))
    n_neg, n_pos = int((yte == 0).sum()), int((yte == 1).sum())

    # ROC: 로지스틱은 직접 계산, RF·XGBoost는 팀 그림에서 읽은 꼭짓점. 읽은 값은 팀 표의 AUC·임계값 0.5 지점과 맞는지 확인한다.
    fpr, tpr, _ = roc_curve(yte, p_te, drop_intermediate=False)
    roc_logit = [[int(round(a * n_neg)), int(round(b * n_pos))] for a, b in zip(fpr, tpr)]
    gx, gy = team["roc"]["grid"]
    check(gx == n_neg and gy == n_pos, f"테스트 일반종목 {n_neg}곳 · 관리종목 {n_pos}곳 (ROC 격자 {gx}×{gy})")

    def auc_of(pts):
        return sum((b[0] - a[0]) / gx * (a[1] + b[1]) / (2 * gy) for a, b in zip(pts, pts[1:]))

    def on_curve(pts, q):
        for a, b in zip(pts, pts[1:]):
            cross = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
            if cross == 0 and min(a[0], b[0]) <= q[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= q[1] <= max(a[1], b[1]):
                return True
        return False

    op = {}
    for k in ("logit", "rf", "xgb"):
        m = team["metrics"][k]
        tp = int(round(m["recall"] * n_pos))
        fp = int(round(tp / m["precision"] - tp))
        check(same(tp / n_pos, m["recall"]) and same(tp / (tp + fp), m["precision"]) and same(2 * tp / (2 * tp + fp + n_pos - tp), m["f1"]),
              f"{k}: 임계값 {thr} 분류표 TP {tp} · FP {fp} · FN {n_pos - tp} · TN {n_neg - fp} (팀 Recall·Precision·F1에서 역산)")
        op[k] = {"tp": tp, "fp": fp, "fn": n_pos - tp, "tn": n_neg - fp}
        pts = team["roc"][k]
        check(same(auc_of(pts), m["auc"]) and on_curve(pts, (fp, tp)),
              f"{k}: 팀 ROC 그림에서 읽은 곡선의 AUC {auc_of(pts):.4f} (팀 {m['auc']:.4f}), 임계값 지점 통과")
    check(all(on_curve(roc_logit, tuple(q)) for q in team["roc"]["logit"]) and same(auc_of(roc_logit), tm["auc"]),
          "로지스틱: 그림에서 읽은 꼭짓점이 직접 계산한 ROC 위에 있음")
    op_logit = {"tp": int(((yh == 1) & (yte == 1)).sum()), "fp": int(((yh == 1) & (yte == 0)).sum()),
                "fn": int(((yh == 0) & (yte == 1)).sum()), "tn": int(((yh == 0) & (yte == 0)).sum())}
    check(op["logit"] == op_logit, "로지스틱 분류표 = 직접 센 값")
    op["logit"] = op_logit

    # RF·XGBoost 회사별 확률 (백테스트 화면의 모형 선택용): 팀 GitHub 노트북에 저장된 테스트 출력.
    # 회사·실제 결과·로지스틱 확률이 다시 계산한 값과 같고, RF·XGB 분류표가 팀 성능표와 같을 때만 싣는다.
    nb_p = {}
    if NB_PROBS.exists():
        nb = pd.read_csv(NB_PROBS, encoding="utf-8-sig", dtype={"종목코드": str})
        nb = nb[nb["분석연도"].isin(sp["test_years"])]
        by_key = {(int(a), str(c)): rec for a, c, rec in zip(nb["분석연도"], nb["종목코드"], nb.to_dict("records"))}
        keys = [(int(a), str(c)) for a, c in zip(te["year"], te["code"])]
        ok = len(nb) == len(te) and all(k in by_key for k in keys)
        check(ok, f"팀 노트북 테스트 표 {len(nb)}개사 = 테스트 {len(te)}개사 (분석연도 · 종목코드)", fatal=False)
        if ok:
            recs = [by_key[k] for k in keys]
            ok_y = all(int(q["y"]) == int(y) for q, y in zip(recs, yte))
            ok_l = all(abs(float(q["p_Logit"]) - p) <= 5e-5 + 1e-9 for q, p in zip(recs, p_te))
            check(ok_y, "팀 노트북 테스트 표의 실제 결과 = 패널", fatal=False)
            check(ok_l, "팀 노트북 로지스틱 확률 = 다시 계산한 값 (소수 넷째 자리)", fatal=False)
            got = {}
            for k, col in (("rf", "p_RandomForest"), ("xgb", "p_XGBoost")):
                pk = np.array([float(q[col]) for q in recs])
                hk = pk >= thr
                o = {"tp": int((hk & (yte == 1)).sum()), "fp": int((hk & (yte == 0)).sum()),
                     "fn": int((~hk & (yte == 1)).sum()), "tn": int((~hk & (yte == 0)).sum())}
                ok_o = o == op[k]
                check(ok_o, f"{k}: 팀 노트북 회사별 확률로 센 분류표 = 팀 성능표 (TP {o['tp']} · FP {o['fp']} · FN {o['fn']} · TN {o['tn']})", fatal=False)
                got[k] = pk if ok_o else None
            if ok_y and ok_l and all(v is not None for v in got.values()):
                nb_p = got
    if not nb_p:
        log("  (백테스트 화면의 RF·XGB 회사별 확률은 싣지 않음)")

    # 팀 보고값과 다르면: --strict면 멈추고, 아니면 이 패널로 다시 계산한 로지스틱 회귀만 싣는다.
    # (Random Forest·XGBoost·SHAP·팀 그림은 팀이 적은 값이라 패널이 바뀌면 그대로 쓸 수 없다)
    verified = not problems
    if problems:
        msg = "팀 보고값과 다른 항목 (team_reported_v2.json 또는 데이터 확인):\n  - " + "\n  - ".join(problems)
        if strict:
            raise SystemExit("\n" + msg + "\n--strict라 멈춥니다.")
        log("\n[주의] " + msg + "\n→ 이 패널로 다시 계산한 로지스틱 회귀만 싣고, 팀이 적은 Random Forest·XGBoost·SHAP 값과 팀 그림은 뺍니다.")

    # ---------------- 변수 설명
    cat_of = {v: k for k, vs in CATEGORIES.items() for v in vs}

    def vmeta(v: str) -> dict:
        if X_SEP in v:
            return {"key": v, "label": LABEL.get(v, v), "kind": "interaction", "category": "상호작용", "unit": "",
                    "desc": "유상증자 더미 × 표준화한 자본잠식률 (유상증자가 없던 해는 0)", "type": "상호작용"}
        if v in EVENTS:
            return {"key": v, "label": LABEL.get(v, v), "kind": "dummy", "category": "더미", "unit": "",
                    "desc": f"{EVENTS[v]['source']} 금액이 있으면 1, 없으면 0", "type": "더미 주효과"}
        return {"key": v, "label": LABEL.get(v, v), "kind": "ratio", "category": cat_of.get(v, "기타"), "unit": UNIT.get(v, "%"),
                "desc": DESC.get(v), "scale": SCALE.get(v, 1.0), "type": "연속형 주효과"}

    variables = [vmeta(v) for v in SELECTED]
    coef = {v: float(res.params[v]) for v in SELECTED}

    # 학습 분포 (관측값 기준) — 모형에 들어간 연속형 3개
    dist, sorted_vals = {}, {}
    for c in base:
        v = tr[c].dropna()
        s_ = np.sort(v.values)
        sorted_vals[c] = s_
        pc = lambda val, s_=s_: r(100 * np.searchsorted(s_, val, side="right") / len(s_), 1)
        mp_, mn_ = tr.loc[tr.y == 1, c].median(), tr.loc[tr.y == 0, c].median()
        dist[c] = {"n": int(len(v)), "med_pos": r(mp_, 6), "med_neg": r(mn_, 6), "pct_pos": pc(mp_), "pct_neg": pc(mn_),
                   "mean": r(mu[c], 6), "sd": r(sd[c], 6)}

    # ---------------- 기업
    core = {}
    for y_ in sp["test_years"]:
        core.update({(y_, *k): v for k, v in load_core(y_).items()})
    matching = load_matching()
    order = np.argsort(-p_te, kind="stable")
    rank = np.empty(len(p_te), dtype=int)
    rank[order] = np.arange(1, len(p_te) + 1)
    companies = []
    for i, (idx, row) in enumerate(te.iterrows()):
        mrec = matching.get((row["pair"], row["code"]), {})
        y_, pred = int(row["y"]), int(p_te[i] >= thr)
        outcome = "tp" if y_ and pred else "fn" if y_ else "fp" if pred else "tn"
        x, imputed, pctl = {}, [], {}
        for c in base:
            val = float(Xte.loc[idx, c])
            x[c] = r(val, 6)
            if pd.isna(row[c]):
                imputed.append(c)
            pctl[c] = r(100 * np.searchsorted(sorted_vals[c], val, side="right") / len(sorted_vals[c]), 1)
        contrib = {v: r(coef[v] * float(Zte.loc[idx, v]), 5) for v in SELECTED}
        top = max(contrib, key=lambda k: contrib[k])
        partner = te[(te["pair"] == row["pair"]) & (te["code"] != row["code"])]
        companies.append({
            "id": f"{int(row['year'])}-{row['code']}", "code": row["code"], "name": row["name"], "group": row["group"], "pair": row["pair"],
            "year": int(row["year"]), "label_year": int(row["year"]) + 1, "y": y_, "p": r(p_te[i], 6), "rank": int(rank[i]), "outcome": outcome,
            "x": x, "imputed": imputed, "pctl": pctl, "z": {v: r(float(Zte.loc[idx, v]), 5) for v in SELECTED}, "contrib": contrib,
            "top": top if contrib[top] > 0 else None,
            "events": {k: int(row[k]) for k in EVENTS},
            "industry": mrec.get("industry"), "sector": mrec.get("sector"), "match_level": mrec.get("match_level"),
            "designated_on": mrec.get("designated_on") if y_ else None, "reason": mrec.get("reason") if y_ else None,
            "url": mrec.get("url") if y_ else None, "status": mrec.get("status"), "listed_on": mrec.get("listed_on"),
            "core": core.get((int(row["year"]), row["code"], row["pair"]), {}),
            "partner": f"{int(partner.iloc[0]['year'])}-{partner.iloc[0]['code']}" if len(partner) else None,
            **({"pm": {k: r(float(v[i]), 4) for k, v in nb_p.items()}} if nb_p and verified else {}),
        })
    companies.sort(key=lambda c: c["rank"])
    no_match = sum(1 for c in companies if not c["industry"])
    no_core = sum(1 for c in companies if not c["core"])
    log(f"\n기업 {len(companies)}곳 (업종 정보 없음 {no_match}곳, 재무 요약 없음 {no_core}곳, 같은 쌍이 표본에 없는 기업 {sum(1 for c in companies if not c['partner'])}곳)")

    # ---------------- 더미 변수 비율, 후보 변수 표
    events = []
    for k, e in EVENTS.items():
        events.append({"key": k, "label": e["label"], "source": e["source"], "selected": k in SELECTED,
                       "train": {"pos": r(tr.loc[tr.y == 1, k].mean()), "neg": r(tr.loc[tr.y == 0, k].mean())},
                       "test": {"pos": r(te.loc[te.y == 1, k].mean()), "neg": r(te.loc[te.y == 0, k].mean())}})
    lit = team["literature"]["used"]
    candidates = []
    for c in cont:
        status = ("dropped_missing" if c in dropped_missing else "dropped_dup" if c in dups else "selected" if c in SELECTED else "candidate")
        candidates.append({"var": c, "label": LABEL.get(c, c), "category": cat_of.get(c, "기타"), "desc": DESC.get(c), "unit": UNIT.get(c, "%"),
                           "missing": r(miss[c]), "status": status, "lit": lit.get(c)})

    figures = {}
    for k, name in FIGURES.items():
        p = SRC_NEW / name
        if verified and p.exists():
            figures[k] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")

    models = ["logit", "rf", "xgb"] if verified else ["logit"]
    perf = {"logit": {**{k: r(v) for k, v in got_m.items()}, "source": "computed"}}
    if verified:
        for k in ("rf", "xgb"):
            perf[k] = {**team["metrics"][k], "source": "team"}
    out = {
        "meta": {
            "title": "CEWS 코스닥 관리종목 조기경보 · 팀 모형", "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "source": team["source"], "panel_file": panel.name,
            "panel_updated": datetime.fromtimestamp(panel.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            "verified": verified, "problems": problems, "split": sp, "threshold": thr,
            "counts": {"train_n": int(len(tr)), "train_pos": int(tr.y.sum()), "test_n": int(len(te)), "test_pos": n_pos, "test_neg": n_neg,
                       "candidates": len(cont), "after_missing": len(keep), "after_dup": len(fin)},
        },
        "team": team,
        "models": models,
        "perf": perf,
        "fit": fit_out,
        "coefs": coef_rows,
        "dedupe": dedupe_out,
        "shap": team["shap"] if verified else None,
        "variables": variables,
        "logit": {"intercept": float(res.params["const"]), "coef": coef, "n": int(res.nobs)},
        "op": {k: op[k] for k in models},
        "roc": {"grid": [n_neg, n_pos], "logit": roc_logit, **({k: team["roc"][k] for k in ("rf", "xgb")} if verified else {})},
        "companies": companies,
        "dist": dist,
        "events": events,
        "corr": {"vars": fin, "category": [cat_of.get(v, "기타") for v in fin], "matrix": [[r(corr.loc[a, b], 4) for b in fin] for a in fin]},
        "candidates": candidates,
        "categories": list(CATEGORIES),
        "by_year": by_year,
        "figures": figures,
    }
    # 패널 버전 기록용: 같은 패널·같은 팀 보고값이면 같은 키 → 기록을 덮어쓰고, 다르면 새 줄로 쌓인다
    key = hashlib.sha1(panel.read_bytes() + TEAM.read_bytes()).hexdigest()[:12]
    snap = {
        "key": key, "panel_file": panel.name, "panel_updated": out["meta"]["panel_updated"], "generated_at": out["meta"]["generated_at"],
        "verified": verified, "problems": problems, "split": sp, "threshold": thr, "counts": out["meta"]["counts"],
        "models": models, "perf": perf, "op": out["op"], "roc": out["roc"], "fit": fit_out, "coefs": coef_rows,
        "shap": out["shap"], "by_year": by_year, "dedupe": dedupe_out,
        "preds": [[int(a), r(b, 6)] for a, b in zip(yte, p_te)],
    }
    res_out = clean(out)  # clean()은 밑줄로 시작하는 키를 지우므로 기록용 스냅숏은 정리한 뒤에 붙인다
    res_out["_snapshot"] = clean(snap)
    return res_out


def update_history(out: dict, out_dir: Path) -> None:
    """빌드 결과를 data/history.json에 쌓고, 대시보드 데이터에 버전 목록으로 넣는다."""
    path = out_dir / "data" / "history.json"
    hist = []
    if path.exists():
        try:
            hist = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            log(f"  (기록 파일을 읽지 못해 새로 시작합니다: {path})")
    snap = out.pop("_snapshot")
    hist = [h for h in hist if h.get("key") != snap["key"]] + [snap]
    hist.sort(key=lambda h: (h["panel_updated"], h["generated_at"]))
    path.write_text(json.dumps(hist, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    out["versions"] = hist
    out["version_key"] = snap["key"]
    log(f"패널 버전 기록: {len(hist)}개 ({path})")


# ---------------------------------------------------------------- bundle
def bundle(src: Path = OUT_DIR, dest: Path | None = None) -> Path:
    dest = dest or src
    html = (src / "index.html").read_text(encoding="utf-8")
    css = (src / "style.css").read_text(encoding="utf-8")
    js = (src / "app.js").read_text(encoding="utf-8")
    for fname, body, tag in (("style.css", css, "</style"), ("app.js", js, "</script")):
        if tag in body.lower():
            raise ValueError(f"{fname}에 {tag}가 있어 인라인하면 태그가 중간에 닫힙니다")
    data = (dest / "data" / "dashboard.json").read_text(encoding="utf-8")
    json.loads(data)
    block = f'<script type="application/json" id="data-dashboard">{data.replace("<", chr(92) + "u003c")}</script>'
    fc = dest / "data" / "forecast.json"  # 2027년 예측 (team/forecast/export_dashboard.py가 만든다)
    if fc.exists():
        fdata = fc.read_text(encoding="utf-8")
        json.loads(fdata)
        block += f'\n<script type="application/json" id="data-forecast">{fdata.replace("<", chr(92) + "u003c")}</script>'

    def inline(h, pattern, rep):
        o, n = re.subn(pattern, lambda _: rep, h)
        if n != 1:
            raise ValueError(f"index.html에서 {pattern!r}를 정확히 한 번 찾지 못했습니다 ({n}회)")
        return o
    html = inline(html, r'<link rel="stylesheet" href="style\.css[^"]*">', f"<style>\n{css}</style>")
    html = inline(html, r'<script src="app\.js[^"]*"></script>', f"{block}\n<script>\n{js}</script>")
    out = dest / BUNDLE_NAME
    out.write_text(html, encoding="utf-8")
    return out


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bundle-only", action="store_true", help="재계산 없이 단일 HTML만 다시 만든다")
    ap.add_argument("--panel", help="패널 파일 경로 (생략하면 source/panel/ · source/notion_1116/에서 가장 최근 파일)")
    ap.add_argument("--strict", action="store_true", help="팀 보고값과 하나라도 다르면 멈춘다")
    ap.add_argument("--out", help="결과를 쓸 폴더 (생략하면 team/dashboard_v2). 시험 빌드를 따로 둘 때 쓴다")
    a = ap.parse_args(argv)
    out_dir = Path(a.out).resolve() if a.out else OUT_DIR
    if not a.bundle_only:
        out = build(find_panel(a.panel), strict=a.strict)
        (out_dir / "data").mkdir(parents=True, exist_ok=True)
        update_history(out, out_dir)
        (out_dir / "data" / "dashboard.json").write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                                                         encoding="utf-8")
        log(f"\n데이터: {out_dir / 'data' / 'dashboard.json'}")
    if (OUT_DIR / "index.html").exists():
        log(f"대시보드: {bundle(OUT_DIR, out_dir)}")
    else:
        log("(dashboard_v2/index.html이 아직 없어 단일 HTML은 만들지 않음)")


if __name__ == "__main__":
    main()
