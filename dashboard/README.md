# CEWS · 코스닥 관리종목 조기경보 팀 모형 대시보드

팀 최종 모형(로지스틱 회귀 · Random Forest · XGBoost, 변수 5개)의 결과를 보여 주는 대시보드와, 그 대시보드를 다시 만드는 코드입니다.

| 화면 | 내용 |
|---|---|
| 2027년 관리종목 예측 (처음 화면) | 최근 4개 분기(2025년 4분기~2026년 3분기) 재무로 코스닥 1,525곳의 앞으로 12개월 관리종목 신규 지정 확률. 기업 이름 검색, 모형별 상위 45곳 경보, 세 모형 모두 경보 |
| 백테스트 | FY2024 재무로 2025년 지정을 예측한 테스트 결과(85곳). 모형 3개 중 선택 |
| 모형 성능 | ROC, 임계값별 지표, 모형 비교, 오즈비, SHAP, 계수표 |
| 변수·방법 | 전처리, 변수 선택, 상관, 모형 설정 |

## 바로 보기

- `dashboard/team/dashboard_v2/CEWS_팀모형_대시보드_v2.html`을 내려받아 브라우저로 엽니다. 자료가 파일 안에 모두 들어 있습니다.

## 다시 만들기

아래 명령은 모두 이 `dashboard/` 폴더에서 실행합니다 (`cd dashboard`).

Python 3.10~3.12가 필요합니다(Windows · Python 3.10.4에서 확인). `requirements.txt`의 numpy 1.26이 3.13 이상에서는 설치되지 않습니다. 2027년 예측을 다시 돌릴 때만 DART API 키가 필요하고, 키는 각자 OpenDART(opendart.fss.or.kr)에서 무료로 받습니다.

```bash
pip install -r requirements.txt

# 1) 대시보드 자료 + 단일 HTML (팀 값과 자동 대조, 다르면 '대조 전'으로 표시)
python team/build_dashboard_v2.py

# 2) 2027년 예측 (DART 키 필요: .env.example을 .env로 복사하고 키를 넣는다)
python team/forecast/forecast_ttm.py         # DART 재무 수집 → 팀 모형 적용 → team/forecast/output/
python team/forecast/export_dashboard.py     # 예측 결과를 대시보드에 넣고 단일 HTML 다시 묶기

# 확인용
python team/forecast/check_team_rules.py     # 전처리 재구현이 팀 FY2024 결과와 같은지 (102개사)
python team/forecast/check_ttm.py            # 최근 4개 분기 계산 점검 (forecast_ttm.py를 먼저 실행)
```

- `forecast_ttm.py`를 처음 돌리면 DART API를 약 4,800번 호출합니다(OpenDART 하루 한도 안). 받은 응답은 `data/cache/`에 저장돼 다음부터는 건너뜁니다.
- 대상 회사 목록은 `data/raw/kind/`에 저장된 KIND 목록(2026-11-18 기준)을 씁니다. 오늘 기준으로 다시 받으려면 `--refresh-kind`를 붙입니다.
- 화면 파일(`index.html`, `app.js`, `style.css`)만 고쳤으면 `python team/build_dashboard_v2.py --bundle-only`로 단일 HTML만 다시 묶습니다.

## 폴더

```
team/
  build_dashboard_v2.py      팀 절차 재현 → dashboard_v2/data/dashboard.json + 단일 HTML
  team_reported_v2.json      팀 노션 Step2에 적힌 값 (성능표·계수표·SHAP 등, 빌드 때 대조)
  dashboard_v2/              대시보드 (index.html · app.js · style.css · data/ · 단일 HTML)
  forecast/                  2027년 예측 코드와 결과 (방법은 forecast/README.md)
  source/notion_1116/        팀 통합 모델 파일(model_dataset_v3), 팀 그림
  source/notion/             팀 연도별 모델 파일(2024), 매칭 표, 관리종목 지정내역, FY2024 원자료
  source/github/             팀 GitHub 노트북에 저장된 2024 테스트 회사별 확률 (RF·XGBoost)
cews/                        DART · KIND 자료 받기 도구 (forecast_ttm.py가 사용)
data/raw/kind/               KIND 상장·상장폐지·관리종목 목록 스냅숏
```

## 자료 출처

- 팀 노션 Step2 · Statistics & Modeling (2026-11-16 export)과 팀 데이터 파일
- 팀 GitHub 노트북 `notebooks/distress_pipeline_v5.ipynb` (2026-11-15): Random Forest · XGBoost 설정과 테스트 회사별 확률
- OpenDART 단일회사 전체 재무제표, 한국거래소 KIND

## 주의

- `.env`(DART 키)는 올리지 않습니다. `.gitignore`에 들어 있습니다.
- 1:1 매칭 표본으로 학습한 모형이라 코스닥 전체에 예측확률 0.5 기준을 그대로 쓰면 경보가 330곳을 넘습니다. 그래서 2027년 예측은 모형별 상위 45곳(예측 기업 수 × 2021~2025년 연평균 신규 지정 비율 2.94%)을 경보로 둡니다. 2027년 예측은 아직 결과가 없어 성능을 잴 수 없습니다.
- RF·XGBoost는 라이브러리 버전에 따라 회사별 확률이 조금 달라질 수 있습니다(`requirements.txt`의 버전으로 고정).
- 연구용이며 투자 판단의 근거가 아닙니다.
