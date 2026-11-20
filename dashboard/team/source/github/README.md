# 팀 GitHub에서 옮긴 자료

| 파일 | 출처 |
|---|---|
| `test2024_probs_v5.csv` | `greenteapjm/kosdaq-early-warning-system` 저장소 `notebooks/distress_pipeline_v5.ipynb` (2026-11-15)의 '7-1. 회사별 기업부실 확률' 셀에 저장된 출력표 중 test(FY2024) 85개사. 노트북을 실행하지 않고 저장된 출력만 옮겼다. 확률은 노트북 표시대로 소수 넷째 자리 |

`build_dashboard_v2.py`가 이 파일로 백테스트 화면의 Random Forest·XGBoost 회사별 예측확률을 채운다.
빌드할 때 85개사·실제 결과·로지스틱 확률이 다시 계산한 값과 같은지, RF·XGB 분류표가 팀 성능표(Recall·Precision)와 같은지 확인한다.
