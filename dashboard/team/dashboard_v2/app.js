/* CEWS 팀 모형 대시보드 v2 — data/dashboard.json(또는 인라인 JSON)만 읽어 그린다.
   모형 성능 화면은 왼쪽 입력(모형 · 임계값 · 패널 버전)을 바꾸면 지표 띠와 그래프를 다시 그린다. */
(() => {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const NS = "http://www.w3.org/2000/svg";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const S = (tag, attrs = {}, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    return e;
  };
  const svgRoot = (w, h, label) => S("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, role: "img", "aria-label": label });

  let D, byId, VAR;
  const state = { tab: "risk", sel: null, filter: "all", q: "", sector: "all", model: "logit", thr: 0.5, ver: null, rmodel: "logit" };

  const OUT = {
    tp: { label: "적중", long: "경보를 냈고 실제로 지정됐습니다", short: "경보 · 실제 지정" },
    fn: { label: "놓침", long: "경보를 내지 않았지만 실제로 지정됐습니다", short: "정상 · 실제 지정" },
    fp: { label: "오경보", long: "경보를 냈지만 지정되지 않았습니다", short: "경보 · 지정 없음" },
    tn: { label: "정상 판정", long: "경보를 내지 않았고 지정되지 않았습니다", short: "정상 · 지정 없음" },
  };
  const ICON_PATH = {
    tp: '<path d="M3 8.6l3.1 3.1L13 4.8"/>',
    fn: '<path d="M4 4l8 8M12 4l-8 8"/>',
    fp: '<path d="M8 2.4 14.4 13.4H1.6z"/><path d="M8 6.6v3.2M8 11.5v.3"/>',
    tn: '<path d="M4 8h8"/>',
  };
  const icon = (k) => `<svg class="ico ${k}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATH[k]}</svg>`;
  const chip = (k) => `<span class="chip ${k}">${icon(k)}${OUT[k].label}</span>`;
  const UI = {
    building: '<path d="M4 21V5a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v16"/><path d="M15 9h4a1 1 0 0 1 1 1v11"/><path d="M3 21h18M8 8h3M8 12h3M8 16h3"/>',
    bell: '<path d="M10 5a2 2 0 1 1 4 0 7 7 0 0 1 4 6v3a4 4 0 0 0 2 3H4a4 4 0 0 0 2-3v-3a7 7 0 0 1 4-6"/><path d="M9 17v1a3 3 0 0 0 6 0v-1"/>',
    alert: '<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>',
    chart: '<path d="M4 19h16M4 15l4-6 4 2 4-5 4 4"/>',
    file: '<path d="M14 3v4a1 1 0 0 0 1 1h4"/><path d="M17 21H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h7l5 5v11a2 2 0 0 1-2 2z"/>',
    ext: '<path d="M12 6H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6M11 13l9-9M15 4h5v5"/>',
    link: '<path d="M9 15l6-6"/><path d="M11 6l.5-.5a4 4 0 0 1 5.7 5.7l-.5.5M13 18l-.5.5a4 4 0 0 1-5.7-5.7l.5-.5"/>',
  };
  const ui = (k, cls = "") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${UI[k]}</svg>`;
  const ALL_MODELS = ["logit", "rf", "xgb"];
  const mLabel = (k) => D.team.models[k].label;
  const METRICS = [["auc", "ROC-AUC"], ["pr_auc", "PR-AUC"], ["recall", "Recall"], ["precision", "Precision"], ["f1", "F1-score"]];

  // ---------- 숫자 표기
  const f = (v, n = 4) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(n));
  const f3 = (v) => f(v, 3);
  const sgn = (v, n = 2) => (v == null ? "–" : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(n));
  const pct = (p) => { const x = p * 100; return x > 99.9 ? ">99.9%" : x < 0.1 ? "<0.1%" : x.toFixed(1) + "%"; };
  const pct1 = (v) => (v == null ? "–" : (v * 100).toFixed(1) + "%");
  const eok = (v) => (v == null ? "–" : (v / 1e8).toLocaleString("ko-KR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).replace("-", "−"));
  const sci = (v) => { const e = Math.floor(Math.log10(v)); return `${(v / 10 ** e).toFixed(2)} × 10<sup>${String(e).replace("-", "−")}</sup>`; };
  const fmtVar = (m, raw) => {
    if (raw == null) return "–";
    const v = raw * (m.scale || 1), a = Math.abs(v);
    const s = (a >= 100 ? v.toLocaleString("ko-KR", { maximumFractionDigits: 0 }) : a >= 10 ? v.toFixed(1) : v.toFixed(2)).replace("-", "−");
    return s + (m.unit === "%" ? "%" : m.unit ? " " + m.unit : "");
  };
  const vLabel = (k) => (VAR[k] ? VAR[k].label : k === "const" ? "상수항" : k);
  const fy = (sp) => `FY${sp.train_years[0]}–${sp.train_years[sp.train_years.length - 1]}`;

  // ---------- 툴팁
  const tip = $("#tip");
  const showTip = (html, x, y) => {
    tip.innerHTML = html; tip.hidden = false;
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(window.innerWidth - r.width - 8, x + 14)) + "px";
    tip.style.top = Math.max(8, y - r.height - 12 < 8 ? y + 18 : y - r.height - 12) + "px";
  };
  const hideTip = () => { tip.hidden = true; };

  // ---------- 밝게 / 어둡게
  const THEME_KEY = "cews-theme";
  const SUN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>';
  const MOON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></svg>';
  const darkMQ = window.matchMedia("(prefers-color-scheme: dark)");
  const curTheme = () => document.documentElement.dataset.theme || (darkMQ.matches ? "dark" : "light");
  function paintThemeBtns() {
    const dark = curTheme() === "dark", label = dark ? "밝은 화면으로 바꾸기" : "어두운 화면으로 바꾸기";
    for (const b of $$(".theme-btn")) { b.innerHTML = dark ? SUN : MOON; b.setAttribute("aria-label", label); b.title = label; }
  }
  function initTheme() {
    let t = null;
    try { t = localStorage.getItem(THEME_KEY); } catch (e) { t = null; }
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
    paintThemeBtns();
    darkMQ.addEventListener("change", paintThemeBtns);
    for (const b of $$(".theme-btn")) b.addEventListener("click", () => {
      const t2 = curTheme() === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = t2;
      try { localStorage.setItem(THEME_KEY, t2); } catch (e) { /* 저장하지 못해도 화면은 바뀐다 */ }
      paintThemeBtns();
    });
  }

  // ---------- 좁은 화면: 오른쪽 위 메뉴로 왼쪽 메뉴 열기
  const narrowMQ = window.matchMedia("(max-width: 1080px)");
  function setNav(open) {
    document.body.classList.toggle("nav-open", open);
    const b = $("#burger");
    b.setAttribute("aria-expanded", open); b.setAttribute("aria-label", open ? "메뉴 닫기" : "메뉴 열기");
  }
  function initNav() {
    $("#burger").addEventListener("click", () => setNav(!document.body.classList.contains("nav-open")));
    $("#scrim").addEventListener("click", () => setNav(false));
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("nav-open")) { setNav(false); $("#burger").focus(); } });
    narrowMQ.addEventListener("change", () => setNav(false));
  }

  // ============================================================ 틀
  const PAGES = { risk: "백테스트", forecast: "2027년 관리종목 예측", perf: "모형 성능", method: "변수·방법" };
  function pageSub(name) {
    const m = D.meta, ty = m.split.test_years[0];
    if (name === "risk") return `FY${ty} 재무로 ${ty + 1}년 관리종목 지정을 예측한 결과 · ${mLabel(state.rmodel)} · 최신 패널 기준`;
    if (name === "forecast") return F ? `최근 4개 분기(${F.meta.period}) 재무로 앞으로 12개월 안 관리종목 신규 지정을 예측 · 팀 모형 3개 · 모형별 상위 ${F.top_n.n}곳 경보` : "예측 자료가 없습니다";
    if (name === "perf") return "왼쪽에서 모형 · 임계값 · 패널 버전을 바꾸면 지표와 그래프가 다시 그려집니다";
    return "팀 노션 Step2: Statistics & Modeling의 분석 절차";
  }
  const sourceDate = () => { const d = /(\d{4})-(\d{2})-(\d{2})/.exec(D.meta.source); return d ? `${d[1]}-${d[2]}-${d[3]}` : ""; };

  function renderShell() {
    const m = D.meta, c = m.counts, sp = m.split;
    $("#stBuilt").textContent = m.generated_at;
    renderRiskModelInfo();
    $("#resList").innerHTML = `
      <li class="plain">${ui("file")}팀 노션 Step2 (${sourceDate()})</li>
      <li class="plain" title="${esc(m.panel_file)}">${ui("file")}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(m.panel_file)}</span></li>
      <li><a href="https://kind.krx.co.kr" target="_blank" rel="noopener" style="display:flex;align-items:center;gap:10px;width:100%">${ui("link")}한국거래소 KIND${ui("ext", "ext")}</a></li>`;
    const foot = `연구용이며 투자 판단의 근거가 아닙니다.`;
    $("#foot").textContent = foot;
    $("#foot2").textContent = `자료: ${m.source}, 패널 ${m.panel_file}, 한국거래소 KIND. 마지막 빌드 ${m.generated_at}. ${foot}`;
  }

  function renderBanner() {
    const v = state.tab === "perf" ? curV() : D.meta;
    const box = $("#banner");
    if (v.verified) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `<b>팀 결과와 대조 전</b> · 패널 ${esc(v.panel_file)}(${esc(v.panel_updated)} 수정)로 다시 계산한 로지스틱 회귀만 보여 줍니다. 팀 성능표와 다른 항목이 ${v.problems.length}건 있어 Random Forest·XGBoost·SHAP처럼 팀이 적은 값은 뺐습니다. 팀 결과를 받으면 <code>team_reported_v2.json</code>을 고치고 다시 빌드하세요.
      <details><summary>다른 항목 보기</summary><ul>${v.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></details>`;
  }

  // ============================================================ 백테스트 (기업별 위험)
  // 모형 선택: 로지스틱은 다시 계산한 확률, RF·XGBoost는 팀 GitHub 노트북에 저장된 테스트 회사별 확률(c.pm).
  // 고른 모형의 값을 c.p · c.rank · c.outcome에 옮겨 담아 아래 그리기 함수들이 그대로 쓴다.
  let RISK_MODELS = ["logit"];
  function initRiskModels() {
    const thr = D.meta.threshold;
    RISK_MODELS = ["logit", ...["rf", "xgb"].filter((k) => D.models.includes(k) && D.companies.every((c) => c.pm && c.pm[k] != null))];
    for (const c of D.companies) {
      c.M = {};
      for (const k of RISK_MODELS) {
        const p = k === "logit" ? c.p : c.pm[k], hit = p >= thr;
        c.M[k] = { p, outcome: c.y ? (hit ? "tp" : "fn") : (hit ? "fp" : "tn") };
      }
    }
    for (const k of RISK_MODELS) for (const c of D.companies) c.M[k].rank = 1 + D.companies.filter((o) => o.M[k].p > c.M[k].p).length;
  }
  function applyRiskModel(k) {
    state.rmodel = RISK_MODELS.includes(k) ? k : "logit";
    for (const c of D.companies) Object.assign(c, { p: c.M[state.rmodel].p, rank: c.M[state.rmodel].rank, outcome: c.M[state.rmodel].outcome });
  }
  function renderRiskModelInfo() {
    const m = D.meta, c = m.counts, sp = m.split, k = state.rmodel;
    $("#rModelRadios").innerHTML = ALL_MODELS.map((x) => {
      const on = RISK_MODELS.includes(x);
      return `<label class="radio${on ? "" : " off"}"><input type="radio" name="rmodel" value="${x}" ${k === x ? "checked" : ""} ${on ? "" : "disabled"}>${esc(mLabel(x))}<i class="mdot ${x}"></i></label>`;
    }).join("");
    $("#modelInfo").innerHTML = `
      <dt>모형</dt><dd>${esc(mLabel(k))}</dd>
      <dt>변수</dt><dd>${D.variables.length}개</dd>
      <dt>학습</dt><dd>${fy(sp)}</dd>
      <dt>학습 표본</dt><dd>${c.train_n}건</dd>
      <dt>테스트</dt><dd>FY${sp.test_years[0]} · ${c.test_n}건</dd>
      <dt>임계값</dt><dd><span class="badge">${m.threshold}</span></dd>
      <dt>ROC-AUC</dt><dd><span class="badge green">${f3(D.perf[k].auc)}</span></dd>`;
    $("#wfMeta").textContent = k === "logit" ? "로그오즈" : "로지스틱 회귀 기준 · 로그오즈";
  }

  const matches =(c) => (state.filter === "all" || c.outcome === state.filter) &&
    (state.sector === "all" || (c.sector || "기타") === state.sector) &&
    (!state.q || c.name.toLowerCase().includes(state.q) || c.code.includes(state.q));

  function renderRiskControls() {
    const n = (o) => D.companies.filter((c) => o === "all" || c.outcome === o).length;
    $("#outSeg").innerHTML = ["all", "tp", "fn", "fp", "tn"].map((o) =>
      `<button type="button" data-o="${o}" aria-pressed="${state.filter === o}">${o === "all" ? "전체" : OUT[o].label}<b>${n(o)}</b></button>`).join("");
    const secs = {};
    for (const c of D.companies) { const s = c.sector || "기타"; secs[s] = (secs[s] || 0) + 1; }
    const names = Object.keys(secs).sort((a, b) => secs[b] - secs[a] || a.localeCompare(b, "ko"));
    $("#secSel").innerHTML = `<option value="all">전체 업종 (${D.companies.length})</option>` + names.map((s) => `<option value="${esc(s)}" ${state.sector === s ? "selected" : ""}>${esc(s)} (${secs[s]})</option>`).join("");
  }

  function renderRiskKpis() {
    const m = D.meta, c = m.counts, o = D.op[state.rmodel], P = D.perf[state.rmodel];
    const card = (lab, ic, val, unit, delta, dcls, sub) => `<div class="kpi"><div class="kpi-h"><span>${lab}</span>${ui(ic)}</div>
      <div class="kpi-v"><b>${val}${unit ? `<small>${unit}</small>` : ""}</b>${delta ? `<span class="delta ${dcls}">${delta}</span>` : ""}</div><p class="kpi-s">${sub}</p></div>`;
    $("#kpis").innerHTML = [
      card("테스트 기업", "building", c.test_n, "곳", "", "", `관리종목 ${c.test_pos} · 일반종목 ${c.test_neg}`),
      card("경보", "bell", o.tp + o.fp, "곳", `적중 ${o.tp}`, "good", `예측확률 ${m.threshold * 100}% 이상 · 오경보 ${o.fp}`),
      card("놓친 지정 기업", "alert", o.fn, "곳", `Recall ${f3(P.recall)}`, "", `실제 지정 ${c.test_pos}곳 중`),
      card("ROC-AUC", "chart", f3(P.auc), "", `PR-AUC ${f3(P.pr_auc)}`, "", `${esc(mLabel(state.rmodel))} · 테스트 ${c.test_n}건`),
    ].join("");
    $("#stripLegend").innerHTML = ["tp", "fn", "fp", "tn"].map((k) => `<span><i class="swatch ${k}"></i>${OUT[k].label}</span>`).join("");
  }

  function renderStrip() {
    const box = $("#strip");
    if (!box.clientWidth) return;
    const W = Math.max(300, Math.floor(box.clientWidth));
    const narrow = W < 560, rad = narrow ? 4 : 5.5, gap = 2 * rad + 1.5;
    const mL = 4, mR = 10, x = (p) => mL + p * (W - mL - mR), thrX = x(D.meta.threshold);
    const rows = [
      { y: 1, label: `실제 관리종목 지정 ${D.meta.counts.test_pos}곳`, left: "fn", right: "tp" },
      { y: 0, label: `지정 없음 ${D.meta.counts.test_neg}곳`, left: "tn", right: "fp" },
    ];
    for (const row of rows) {
      const cs = D.companies.filter((c) => c.y === row.y).sort((a, b) => a.p - b.p), last = {};
      let maxLane = 0;
      row.dots = cs.map((c) => {
        const px = x(c.p);
        for (let i = 0; ; i++) {
          const lane = i === 0 ? 0 : (i % 2 ? 1 : -1) * Math.ceil(i / 2);
          if (last[lane] == null || px - last[lane] >= gap) { last[lane] = px; maxLane = Math.max(maxLane, Math.abs(lane)); return { c, px, lane }; }
        }
      });
      row.half = (maxLane + 0.5) * (2 * rad + 1) + 4;
    }
    const axisH = 46, headH = 40;
    let y0 = 26;
    for (const row of rows) { row.top = y0; row.cy = y0 + headH + row.half; y0 = row.cy + row.half + 12; }
    const H = y0 + axisH - 12, axisY = H - axisH + 8;
    const svg = svgRoot(W, H, "테스트 기업 예측확률 분포. 위 줄은 실제 관리종목 지정 기업, 아래 줄은 지정되지 않은 기업. 점선은 임계값 50%, 오른쪽 음영이 경보 구간.");
    svg.append(S("rect", { class: "zone", x: thrX, y: 20, width: W - mR - thrX, height: axisY - 20, rx: 4 }));
    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      if (t !== 0.5) svg.append(S("line", { class: "grid", x1: x(t), x2: x(t), y1: 20, y2: axisY }));
      svg.append(S("text", { x: x(t), y: axisY + 16, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", "font-size": 12, class: "t-muted" }, t * 100 + "%"));
    }
    svg.append(S("line", { class: "axis", x1: mL, x2: W - mR, y1: axisY, y2: axisY }));
    svg.append(S("text", { x: (mL + W - mR) / 2, y: axisY + 36, "text-anchor": "middle", "font-size": 12, class: "t-muted" }, "관리종목 지정 예측확률"));
    svg.append(S("line", { class: "thr-line", x1: thrX, x2: thrX, y1: 4, y2: axisY }));
    svg.append(S("text", { x: W - mR, y: 12, "text-anchor": "end", "font-size": 12, class: "zone-label" }, "경보 구간"));
    svg.append(S("text", { x: thrX - 8, y: 12, "text-anchor": "end", "font-size": 12, class: "t-muted" }, `임계값 ${D.meta.threshold * 100}%`));
    const count = (o) => D.companies.filter((c) => c.outcome === o).length;
    for (const row of rows) {
      svg.append(S("text", { x: mL + 4, y: row.top + 18, class: "row-label" }, row.label));
      const ly = row.top + headH - 6;
      const lt = S("text", { x: thrX - 8, y: ly, "text-anchor": "end" });
      lt.append(S("tspan", { class: "zone-label" }, OUT[row.left].label), S("tspan", { class: "zone-count", dx: 5 }, count(row.left)));
      const rt = S("text", { x: thrX + 8, y: ly });
      rt.append(S("tspan", { class: "zone-label" }, OUT[row.right].label), S("tspan", { class: "zone-count", dx: 5 }, count(row.right)));
      svg.append(lt, rt);
      for (const d of row.dots) {
        const cy = row.cy + d.lane * (2 * rad + 1);
        svg.append(S("circle", { class: `dot ${d.c.outcome}${matches(d.c) ? "" : " dim"}`, cx: d.px, cy, r: rad, "data-id": d.c.id }));
        if (state.sel === d.c.id) svg.append(S("circle", { class: "dot-sel", cx: d.px, cy, r: rad + 4 }));
      }
    }
    svg.addEventListener("mousemove", (e) => {
      const id = e.target.getAttribute && e.target.getAttribute("data-id");
      if (!id) return hideTip();
      const c = byId[id];
      showTip(`<b>${esc(c.name)}</b><br>예측확률 ${pct(c.p)} (${c.rank}위)<br>${c.y ? "실제 관리종목 지정" : "지정 없음"}, ${OUT[c.outcome].label}`, e.clientX, e.clientY);
    });
    svg.addEventListener("mouseleave", hideTip);
    svg.addEventListener("click", (e) => { const id = e.target.getAttribute && e.target.getAttribute("data-id"); if (id) select(id, true); });
    box.replaceChildren(svg);
  }

  function renderList() {
    const rows = D.companies.filter(matches).sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name, "ko"));
    $("#list tbody").innerHTML = rows.map((c) => `
      <tr data-id="${c.id}" tabindex="0" aria-selected="${state.sel === c.id}">
        <td class="num rk">${c.rank}</td>
        <td><span class="co-name">${esc(c.name)}</span>${c.y ? `<span class="tag" title="${c.label_year}년 관리종목 지정">관</span>` : ""}<span class="co-ind">${esc(c.industry || "")}</span></td>
        <td class="pcell"><span class="pv">${pct(c.p)}</span><span class="bar" aria-hidden="true"><i style="width:${(c.p * 100).toFixed(1)}%"></i></span></td>
        <td>${chip(c.outcome)}</td>
      </tr>`).join("") || `<tr><td colspan="4" class="empty">조건에 맞는 기업이 없습니다. 위의 판정·업종·검색을 바꿔 보세요.</td></tr>`;
    $("#listFoot").textContent = `${D.companies.length}곳 중 ${rows.length}곳 표시 · 판정은 임계값 ${D.meta.threshold * 100}% 기준 · '관'은 실제 관리종목 지정`;
  }

  function renderSelected() {
    const c = byId[state.sel];
    if (!c) return;
    const n = D.companies.length;
    $("#selBar").innerHTML = `
      <div class="sel-l">
        <p class="sel-k">선택한 기업</p>
        <div class="sel-name"><h2>${esc(c.name)}</h2>${chip(c.outcome)}${c.y ? `<span class="chip fn">${c.label_year} 관리종목 지정</span>` : `<span class="chip line">지정 없음</span>`}</div>
        <p class="sel-sub">${c.code} · ${esc(c.industry || "업종 정보 없음")} · FY${c.year} 재무 → ${c.label_year}년 지정 예측</p>
      </div>
      <div class="sel-r">
        <div><span>예측확률</span><b>${pct(c.p)}</b><small>${n}곳 중 ${c.rank}위</small></div>
        <div><span>판정</span><b>${c.p >= D.meta.threshold ? "경보" : "정상"}</b><small>임계값 ${D.meta.threshold * 100}%</small></div>
      </div>`;

    const p = c.partner && byId[c.partner];
    const rows = [
      ["기업명", `${esc(c.name)}${c.y ? '<span class="tag">관</span>' : ""}`],
      ["종목코드", c.code],
      ["업종", esc(c.industry || "–")],
      ["업종 대분류", esc(c.sector || "–")],
      ["실제 결과", c.y ? `${esc(c.designated_on || "")} 관리종목 지정` : `${c.label_year}년 지정 내역 없음`],
      ...(c.y ? [["지정 사유", esc(c.reason || "–")], ["공시", c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">KIND 공시 보기</a>` : "–"]] : []),
      ["현재 상태", esc(c.status || "–")],
      ["같은 쌍 기업", p ? `<button type="button" class="pair-link" data-id="${p.id}">${esc(p.name)}</button> ${pct(p.p)} · ${OUT[p.outcome].label}` : `<span class="muted">중복 기업 제거로 표본에서 빠짐</span>`],
    ];
    $("#info").innerHTML = `<table class="kv-tbl"><tbody>${rows.map(([a, b]) => `<tr><th scope="row">${a}</th><td>${b}</td></tr>`).join("")}</tbody></table>`;

    const ratios = D.variables.filter((v) => v.kind === "ratio");
    $("#valsMeta").textContent = `FY${c.year}`;
    $("#vals").innerHTML = [
      ...ratios.map((v) => `<div class="mini"><span>${esc(v.label)}</span><b>${fmtVar(v, c.x[v.key])}</b><small>학습 백분위 ${c.pctl[v.key]}</small></div>`),
      ...D.events.map((e) => `<div class="mini"><span>${esc(e.label)}</span><b>${c.events[e.key] ? "있음" : "없음"}</b><small>${e.selected ? "모형 변수" : "후보, 선택 안 됨"}</small></div>`),
      `<div class="mini"><span>상호작용</span><b>${c.events["유상증자"] ? sgn(c.z["자본잠식률×유상증자"]) : "0"}</b><small>유상증자 × 자본잠식률(표준화)</small></div>`,
    ].join("");

    const tracks = ratios.map((v) => {
      const d = D.dist[v.key];
      return `<div class="vrow"><div title="${esc(v.desc)}">${esc(v.label)}</div><div class="v">${fmtVar(v, c.x[v.key])}</div>
        <div class="track" role="img" aria-label="학습 데이터 백분위 ${c.pctl[v.key]}">
          <i class="md pos" style="left:${d.pct_pos}%" title="관리종목 중앙값 ${fmtVar(v, d.med_pos)}"></i>
          <i class="md neg" style="left:${d.pct_neg}%" title="일반종목 중앙값 ${fmtVar(v, d.med_neg)}"></i>
          <i class="me" style="left:${c.pctl[v.key]}%" title="이 기업: 백분위 ${c.pctl[v.key]}"></i></div></div>`;
    }).join("");
    $("#tracks").innerHTML = `${tracks}
      <div class="vrow"><div></div><div></div><div class="track-axis"><span>0</span><span>학습 데이터 백분위</span><span>100</span></div></div>
      <div class="key"><span><i style="background:var(--blue);border-radius:50%"></i>이 기업</span><span><i style="background:var(--red);width:2px"></i>관리종목 중앙값</span><span><i style="background:var(--dimmed);width:2px"></i>일반종목 중앙값</span></div>
      ${c.imputed.length ? `<p class="hint">결측이라 보간한 값: ${c.imputed.map(vLabel).join(", ")}</p>` : ""}`;

    const FIN = [["revenue", "매출액"], ["op", "영업이익"], ["ni", "당기순이익"], ["ci", "총포괄이익"], ["cfo", "영업현금흐름"], ["assets", "자산총계"], ["liabilities", "부채총계"], ["equity", "자본총계"], ["capital", "자본금"]];
    const cell = (v) => `<td class="num${v != null && v < 0 ? " neg" : ""}">${eok(v)}</td>`;
    $("#fin").innerHTML = `<table class="fin"><thead><tr><th scope="col">계정</th><th scope="col">FY${c.year - 1}</th><th scope="col">FY${c.year}</th></tr></thead><tbody>${FIN.map(([k, lab]) => { const r = c.core[k] || {}; return `<tr><td>${lab}</td>${cell(r.prev)}${cell(r.cur)}</tr>`; }).join("")}</tbody></table>`;
    renderWaterfall();
  }

  // 확률을 움직인 변수: 상수항에서 시작해 변수별 기여(계수 × 입력값)를 더해 최종 로그오즈에 닿는 폭포 그림
  function renderWaterfall() {
    const c = byId[state.sel], box = $("#wf");
    if (!c || !box.clientWidth) return;
    const sum = drawWaterfall(box, c.name, c.contrib), L = D.logit;
    const pl = c.M ? c.M.logit.p : c.p;
    $("#wfFoot").innerHTML = `기여 = 계수 × 입력값(연속형은 표준화 값). 상수 ${sgn(L.intercept)} + 기여 합 ${sgn(sum)} = ${sgn(L.intercept + sum)}, 로지스틱 회귀 확률 ${pct(pl)}. 0보다 크면 확률 50% 이상(경보)입니다.`;
  }

  // 폭포 그림을 box에 그리고 기여 합을 돌려준다 (백테스트 · 2027년 예측이 함께 쓴다)
  function drawWaterfall(box, name, contrib) {
    const W = Math.floor(box.clientWidth), L = D.logit;
    const terms = D.variables.map((v) => ({ label: v.label, val: contrib[v.key] })).sort((a, b) => Math.abs(b.val) - Math.abs(a.val));
    let cum = L.intercept;
    const rows = [{ label: "상수항", from: 0, to: L.intercept, kind: "base" }];
    for (const t of terms) { rows.push({ label: t.label, from: cum, to: cum + t.val, val: t.val, kind: t.val >= 0 ? "up" : "down" }); cum += t.val; }
    rows.push({ label: "합계", from: 0, to: cum, kind: "total" });
    const vals = rows.flatMap((r) => [r.from, r.to]).concat(0);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = Math.max(0.4, (hi - lo) * 0.08); lo -= pad; hi += pad;
    const mL = W < 360 ? 96 : 118, mR = 46, rowH = 27, top = 22, H = top + rows.length * rowH + 28;
    const x = (v) => mL + (v - lo) / (hi - lo) * (W - mL - mR);
    const svg = svgRoot(W, H, `${name}의 로그오즈 구성`);
    const span = hi - lo, step = span > 12 ? 4 : span > 6 ? 2 : 1;
    for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) {
      svg.append(S("line", { class: "grid", x1: x(t), x2: x(t), y1: top - 4, y2: H - 24 }));
      svg.append(S("text", { x: x(t), y: H - 8, "text-anchor": "middle", "font-size": 11, class: "t-muted" }, (t > 0 ? "+" : t < 0 ? "−" : "") + Math.abs(t)));
    }
    svg.append(S("line", { x1: x(0), x2: x(0), y1: top - 8, y2: H - 24, stroke: "var(--text-2)", "stroke-width": 1, "stroke-dasharray": "4 3" }));
    svg.append(S("text", { x: x(0), y: top - 12, "text-anchor": "middle", "font-size": 11, class: "t-muted" }, "0 = 확률 50%"));
    const fill = { base: "var(--neutral-bar)", total: "var(--neutral-bar)", up: "var(--up)", down: "var(--down)" };
    rows.forEach((r, i) => {
      const cy = top + i * rowH + rowH / 2, a = Math.min(x(r.from), x(r.to)), w = Math.max(2, Math.abs(x(r.to) - x(r.from)));
      svg.append(S("text", { x: mL - 8, y: cy + 4, "text-anchor": "end", "font-size": 11.5, class: r.kind === "total" ? "t-ink" : null, "font-weight": r.kind === "total" ? 700 : null }, r.label));
      svg.append(S("rect", { x: a, y: cy - 8, width: w, height: 16, rx: 2, fill: fill[r.kind] }));
      if (i < rows.length - 1 && r.kind !== "total") svg.append(S("line", { x1: x(r.to), x2: x(r.to), y1: cy + 8, y2: cy + rowH - 8, stroke: "var(--border-2)", "stroke-width": 1 }));
      const v = r.kind === "up" || r.kind === "down" ? r.val : r.to;
      svg.append(S("text", { x: W - 2, y: cy + 4, "text-anchor": "end", "font-size": 11.5, class: "t-ink", "font-weight": r.kind === "total" ? 700 : 500 }, Math.abs(v) < 0.005 ? "0.00" : sgn(v)));
    });
    box.replaceChildren(svg);
    return terms.reduce((s, t) => s + t.val, 0);
  }

  function select(id, fromChart) {
    state.sel = id;
    renderStrip(); renderSelected();
    for (const tr of $$("#list tbody tr[data-id]")) tr.setAttribute("aria-selected", tr.dataset.id === id);
    if (fromChart) {
      const tr = $(`#list tbody tr[data-id="${id}"]`), sc = $("#listScroll");
      if (tr) sc.scrollTo({ top: tr.offsetTop - sc.clientHeight / 2 + tr.clientHeight / 2 });
    }
    if (window.matchMedia("(max-width: 1150px)").matches && fromChart !== "none") {
      $("#selBar").scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }

  // ============================================================ 2027년 관리종목 예측
  // data/forecast.json(team/forecast/export_dashboard.py)만 읽는다. 경보 = 모형별 예측확률 순위 상위 N곳.
  let F = null, fById = {};
  const fc = { model: "logit", filter: "all", sel: null, q: "" };
  const FM = ["logit", "rf", "xgb"];
  const FM_SHORT = { logit: "로지스틱", rf: "RF", xgb: "XGB" };
  const nf = (n) => Number(n).toLocaleString("ko-KR");
  const pct2 = (v) => (v * 100).toFixed(2) + "%";
  const norm = (s) => String(s || "").toLowerCase().replace(/\(주\)|㈜/g, "").replace(/\s+/g, "");
  const alarmChip = (txt = "경보") => `<span class="chip fn">${icon("fp")}${txt}</span>`;
  const fTopCount = (m) => F.companies.filter((c) => c.top[m]).length;
  const tieNote = () => {
    const extra = FM.filter((m) => fTopCount(m) !== F.top_n.n);
    return extra.length ? ` 경계에서 확률이 같은 기업은 함께 넣어 ${extra.map((m) => `${mLabel(m)}는 ${fTopCount(m)}곳`).join(", ")}입니다.` : "";
  };

  function renderFStatic() {
    const m = F.meta, t = F.top_n, a = t.alarms, yrs = t.rate_by_year;
    const span = `${yrs[0]["연도"]}–${yrs[yrs.length - 1]["연도"]}`;
    $("#fcInfo").innerHTML = `
      <dt>기준 재무</dt><dd>최근 4개 분기</dd>
      <dt>기준 시점</dt><dd>${esc(m.asof)}</dd>
      <dt>예측 기간</dt><dd>앞으로 12개월</dd>
      <dt>예측 기업</dt><dd>${nf(m.predicted)}곳</dd>
      <dt>모형</dt><dd>팀 모형 3개</dd>
      <dt>경보</dt><dd><span class="badge">모형별 상위 ${t.n}곳</span></dd>
      <dt>지정 비율</dt><dd>${pct2(t.rate)} <span class="muted">(${span})</span></dd>`;
    const card = (lab, ic, val, unit, delta, sub) => `<div class="kpi"><div class="kpi-h"><span>${lab}</span>${ui(ic)}</div>
      <div class="kpi-v"><b>${val}${unit ? `<small>${unit}</small>` : ""}</b>${delta ? `<span class="delta">${delta}</span>` : ""}</div><p class="kpi-s">${sub}</p></div>`;
    $("#fKpis").innerHTML = [
      card("예측 기업", "building", nf(m.predicted), "곳", "", `코스닥 12월 결산 · 보고서가 없는 ${m.skipped}곳 제외`),
      card("경보", "bell", t.n, "곳", `지정 비율 ${pct2(t.rate)}`, `모형별 상위 ${t.n}곳 = ${nf(m.predicted)}곳 × ${pct2(t.rate)}`),
      card("세 모형 모두 경보", "alert", a.all_three, "곳", "", `한 모형 이상 경보 ${a.any}곳`),
      card("기준 재무", "file", esc(m.period_to), "", "", `${esc(m.period)} · 별도재무제표`),
    ].join("");
    $("#fqHelp").textContent = `예측한 ${nf(m.predicted)}곳에서 찾습니다. 세 모형의 예측확률과 순위가 바로 나옵니다.`;
    const a5 = m.alarms_05, c = D.meta.counts, news = yrs.map((y) => y["신규 지정 회사"]);
    $("#fLimits").innerHTML = `<li><b>1:1 매칭으로 만든 모형</b><span>팀 모형은 관리종목 지정 기업과 일반 기업을 1:1로 짝지은 표본으로 학습했습니다(학습 ${c.train_n}건 중 지정 ${c.train_pos}건, ${Math.round(c.train_pos / c.train_n * 100)}%).
      그래서 코스닥 전체 ${nf(m.predicted)}곳에 팀 기준(예측확률 ${D.meta.threshold} 이상)을 그대로 적용하면 경보가 ${mLabel("logit")} ${a5.logit}곳, ${mLabel("rf")} ${a5.rf}곳, ${mLabel("xgb")} ${a5.xgb}곳(세 모형 모두 ${a5.all_three}곳)으로,
      ${span}년 해마다 새로 지정된 ${Math.min(...news)}–${Math.max(...news)}곳보다 훨씬 많습니다.
      이 화면은 확률 대신 순위로 끊어 모형별 상위 ${t.n}곳(예측 기업 수 × 연평균 신규 지정 비율 ${pct2(t.rate)})을 경보로 둡니다.</span></li>`;
  }

  // ---------- 큰 검색창
  function fSearch(raw) {
    const q = norm(raw);
    if (!q) return null;
    const score = (c) => { const n = norm(c.name); return n === q || c.code === q ? 0 : n.startsWith(q) || c.code.startsWith(q) ? 1 : n.includes(q) || c.code.includes(q) ? 2 : -1; };
    const all = F.companies.map((c) => [score(c), c]).filter(([s]) => s >= 0).sort((a, b) => a[0] - b[0] || a[1].rank.logit - b[1].rank.logit);
    const skipped = F.skipped.filter((c) => norm(c.name).includes(q) || c.code.includes(q));
    return { hits: all.slice(0, 6).map((x) => x[1]), total: all.length, skipped: skipped.slice(0, 3) };
  }
  function renderFSearch() {
    const box = $("#fsResults"), R = fSearch(fc.q);
    if (!R) { box.innerHTML = ""; return; }
    if (!R.hits.length && !R.skipped.length) {
      box.innerHTML = `<p class="fs-empty">‘${esc(fc.q)}’와 맞는 기업이 없습니다. 예측 대상은 코스닥 12월 결산 기업이며 SPAC과 지금 관리종목인 기업은 빠져 있습니다.</p>`;
      return;
    }
    const n = nf(F.companies.length);
    box.innerHTML = R.hits.map((c) => `
      <button type="button" class="fs-hit" data-code="${c.code}" aria-current="${fc.sel === c.code}">
        <span class="fs-co"><b>${esc(c.name)}</b><small>${c.code} · ${esc(c.industry || "업종 정보 없음")}</small></span>
        ${FM.map((m) => `<span class="fs-p${c.top[m] ? " on" : ""}"><small>${esc(mLabel(m))}</small><b>${pct(c.p[m])}</b><em>${n}곳 중 ${nf(c.rank[m])}위${c.top[m] ? " · 경보" : ""}</em></span>`).join("")}
      </button>`).join("")
      + R.skipped.map((c) => `<div class="fs-hit off"><span class="fs-co"><b>${esc(c.name)}</b><small>${c.code}</small></span><span class="fs-why">예측하지 못함 · ${esc(c.reason)}</span></div>`).join("")
      + (R.total > R.hits.length ? `<p class="fs-more">맞는 기업 ${nf(R.total)}곳 중 ${R.hits.length}곳만 보여 줍니다. 이름을 더 입력하세요.</p>` : "");
  }

  // ---------- 분포 (모형별, 2% 구간)
  function renderFHist() {
    const box = $("#fHist");
    if (!F || !box.clientWidth) return;
    const m = fc.model, W = Math.max(300, Math.floor(box.clientWidth)), H = 260;
    const mL = 44, mR = 12, top = 26, axisY = H - 44, nb = 50;
    const bins = Array.from({ length: nb }, (_, i) => ({ i, top: 0, rest: 0 }));
    for (const c of F.companies) bins[Math.min(nb - 1, Math.floor(c.p[m] * nb))][c.top[m] ? "top" : "rest"]++;
    const maxC = Math.max(...bins.map((b) => b.top + b.rest), 1);
    const raw = maxC / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((k) => k * mag).find((s) => s >= raw);
    const yMax = Math.ceil(maxC / step) * step;
    const x = (p) => mL + p * (W - mL - mR), y = (v) => axisY - (v / yMax) * (axisY - top);
    const cut = F.top_n.cutoff_prob[m], cutX = x(cut);
    const svg = svgRoot(W, H, `${mLabel(m)} 예측확률 분포. 오른쪽 음영이 상위 ${F.top_n.n}곳 경보 구간.`);
    svg.append(S("rect", { class: "zone", x: cutX, y: top - 6, width: Math.max(0, W - mR - cutX), height: axisY - top + 6, rx: 4 }));
    for (let v = 0; v <= yMax; v += step) {
      svg.append(S("line", { class: "grid", x1: mL, x2: W - mR, y1: y(v), y2: y(v) }));
      svg.append(S("text", { x: mL - 6, y: y(v) + 4, "text-anchor": "end", "font-size": 11, class: "t-muted" }, nf(v)));
    }
    const g = S("g");
    for (const b of bins) {
      const n = b.top + b.rest;
      if (!n) continue;
      const x0 = x(b.i / nb) + 0.5, w = Math.max(1, x((b.i + 1) / nb) - x(b.i / nb) - 1);
      if (b.rest) g.append(S("rect", { x: x0, y: y(b.rest), width: w, height: axisY - y(b.rest), fill: "var(--neutral-bar)", "data-b": b.i }));
      if (b.top) g.append(S("rect", { x: x0, y: y(n), width: w, height: y(b.rest) - y(n), fill: "var(--red)", "data-b": b.i }));
    }
    svg.append(g);
    svg.append(S("line", { class: "axis", x1: mL, x2: W - mR, y1: axisY, y2: axisY }));
    for (const t of [0, 0.25, 0.5, 0.75, 1]) svg.append(S("text", { x: x(t), y: axisY + 16, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", "font-size": 12, class: "t-muted" }, t * 100 + "%"));
    svg.append(S("text", { x: (mL + W - mR) / 2, y: axisY + 36, "text-anchor": "middle", "font-size": 12, class: "t-muted" }, `관리종목 지정 예측확률 · ${mLabel(m)}`));
    svg.append(S("line", { class: "thr-line", x1: cutX, x2: cutX, y1: top - 14, y2: axisY }));
    const rightRoom = W - mR - cutX > 150;
    svg.append(S("text", { x: rightRoom ? cutX + 6 : cutX - 6, y: top - 14, "text-anchor": rightRoom ? "start" : "end", "font-size": 12, class: "zone-label" }, `상위 ${F.top_n.n}곳 경계 ${pct(cut)}`));
    const c = fById[fc.sel];
    if (c) {
      const sx = x(c.p[m]);
      svg.append(S("line", { x1: sx, x2: sx, y1: top + 8, y2: axisY, stroke: "var(--blue)", "stroke-width": 2 }));
      svg.append(S("circle", { cx: sx, cy: top + 8, r: 4, fill: "var(--blue)" }));
      const lr = sx > W * 0.6;
      svg.append(S("text", { x: lr ? sx - 8 : sx + 8, y: top + 12, "text-anchor": lr ? "end" : "start", "font-size": 12, "font-weight": 600, class: "t-ink" }, `${c.name} ${pct(c.p[m])}`));
    }
    g.addEventListener("mousemove", (e) => {
      const i = e.target.getAttribute && e.target.getAttribute("data-b");
      if (i == null) return hideTip();
      const b = bins[i];
      showTip(`<b>${i * 2}–${i * 2 + 2}%</b><br>${nf(b.top + b.rest)}곳${b.top ? ` (경보 ${b.top}곳)` : ""}`, e.clientX, e.clientY);
    });
    g.addEventListener("mouseleave", hideTip);
    box.replaceChildren(svg);
    $("#fHistMeta").textContent = mLabel(m);
    $("#fHistLegend").innerHTML = `<span><i class="sq" style="background:var(--red)"></i>상위 ${F.top_n.n}곳 경보 <b>${fTopCount(m)}</b></span>
      <span><i class="sq" style="background:var(--neutral-bar)"></i>그 밖 <b>${nf(F.companies.length - fTopCount(m))}</b></span>
      <span><i class="ln" style="border-color:var(--blue)"></i>선택한 기업</span>`;
  }

  // ---------- 기업 목록
  const fMatch = (c) => fc.filter === "all" || c.top[fc.model];
  // 모형 선택: 왼쪽 메뉴 라디오와 그래프 위 버튼이 같은 값을 쓴다
  function renderFControls() {
    $("#fModelRadios").innerHTML = FM.map((m) => `<label class="radio"><input type="radio" name="fmodel" value="${m}" ${fc.model === m ? "checked" : ""}>${esc(mLabel(m))}<i class="mdot ${m}"></i></label>`).join("");
    $("#fModelSeg").innerHTML = FM.map((m) => `<button type="button" data-m="${m}" aria-pressed="${fc.model === m}">${esc(mLabel(m))}</button>`).join("");
    const cnt = { all: F.companies.length, top: fTopCount(fc.model) };
    $("#fFiltSeg").innerHTML = [["all", "전체"], ["top", "경보"]].map(([k, l]) =>
      `<button type="button" data-f="${k}" aria-pressed="${fc.filter === k}">${l}<b>${nf(cnt[k])}</b></button>`).join("");
    $("#fListMeta").textContent = `${mLabel(fc.model)} · 예측확률 높은 순`;
  }

  // 세 모형 모두 경보: 모형 선택과 상관없이 따로 보여 준다
  function renderFConsensus() {
    const rows = F.companies.filter((c) => FM.every((m) => c.top[m])).sort((a, b) => a.rank.logit - b.rank.logit);
    const n = nf(F.companies.length);
    $("#fConsTitle").textContent = `세 모형 모두 경보 · ${rows.length}곳`;
    for (const m of FM) $("#fConsH-" + m).textContent = mLabel(m);
    $("#fCons tbody").innerHTML = rows.map((c, i) => `
      <tr data-code="${c.code}" tabindex="0" aria-selected="${fc.sel === c.code}">
        <td class="num rk">${i + 1}</td>
        <td><span class="co-name">${esc(c.name)}</span><span class="co-ind">${c.code} · ${esc(c.industry || "")}</span></td>
        ${FM.map((m) => `<td class="num"><span class="pv">${pct(c.p[m])}</span><span class="co-ind">${nf(c.rank[m])}위</span></td>`).join("")}
      </tr>`).join("") || `<tr><td colspan="5" class="empty">세 모형이 모두 경보로 본 기업이 없습니다.</td></tr>`;
    $("#fConsFoot").textContent = `세 모형 각각의 상위 ${F.top_n.n}곳에 모두 든 기업입니다. 순위는 ${n}곳 중 순위.`;
  }
  function renderFList() {
    const m = fc.model, rows = F.companies.filter(fMatch).sort((a, b) => a.rank[m] - b.rank[m] || a.name.localeCompare(b.name, "ko"));
    $("#fList tbody").innerHTML = rows.map((c) => `
      <tr data-code="${c.code}" tabindex="0" aria-selected="${fc.sel === c.code}">
        <td class="num rk">${nf(c.rank[m])}</td>
        <td><span class="co-name">${esc(c.name)}</span>${FM.every((k) => c.top[k]) ? '<span class="tag" title="세 모형 모두 경보">세 모형</span>' : ""}<span class="co-ind">${esc(c.industry || "")}</span></td>
        <td class="pcell"><span class="pv">${pct(c.p[m])}</span><span class="bar nomark" aria-hidden="true"><i style="width:${(c.p[m] * 100).toFixed(1)}%"></i></span></td>
        <td>${c.top[m] ? alarmChip() : ""}</td>
      </tr>`).join("") || `<tr><td colspan="4" class="empty">조건에 맞는 기업이 없습니다.</td></tr>`;
    $("#fListFoot").textContent = `${nf(F.companies.length)}곳 중 ${nf(rows.length)}곳 표시 · ${mLabel(m)} 순위 · 경보는 모형별 상위 ${F.top_n.n}곳 · '세 모형'은 세 모형 모두 경보`;
  }

  // ---------- 선택한 기업
  function renderFSelected() {
    const c = fById[fc.sel];
    if (!c) return;
    const n = F.companies.length, on = FM.filter((m) => c.top[m]);
    $("#fSelBar").innerHTML = `
      <div class="sel-l">
        <p class="sel-k">선택한 기업</p>
        <div class="sel-name"><h2>${esc(c.name)}</h2>${on.length ? alarmChip(on.length === 3 ? "세 모형 모두 경보" : `경보 · ${on.map((m) => FM_SHORT[m]).join(" · ")}`) : '<span class="chip line">경보 아님</span>'}</div>
        <p class="sel-sub">${c.code} · ${esc(c.industry || "업종 정보 없음")} · ${esc(F.meta.period)} 재무 → 앞으로 12개월 지정 예측</p>
      </div>
      <div class="sel-r">${FM.map((m) => `<div><span>${esc(mLabel(m))}</span><b>${pct(c.p[m])}</b><small><strong>${nf(c.rank[m])}위</strong> / ${nf(n)}곳</small></div>`).join("")}</div>`;

    const rows = [
      ["기업명", esc(c.name)],
      ["종목코드", c.code],
      ["업종", esc(c.industry || "–")],
      ["예측확률", FM.map((m) => `${esc(FM_SHORT[m])} ${pct(c.p[m])}`).join(" · ")],
      [`순위 <small class="muted">(${nf(n)}곳 중)</small>`, FM.map((m) => `${esc(FM_SHORT[m])} <b>${nf(c.rank[m])}위</b>`).join(" · ")],
      ["기준 재무", `${esc(F.meta.period)} (별도재무제표)`],
      ...(c.currency !== "KRW" ? [["통화", esc(c.currency)]] : []),
      ["경보", FM.map((m) => `${esc(FM_SHORT[m])} ${c.top[m] ? "<b>경보</b>" : "아님"}`).join(" · ")],
      ["보간한 변수", c.imputed.length ? c.imputed.map(vLabel).join(", ") : '<span class="muted">없음</span>'],
    ];
    $("#fInfo").innerHTML = `<table class="kv-tbl"><tbody>${rows.map(([a, b]) => `<tr><th scope="row">${a}</th><td>${b}</td></tr>`).join("")}</tbody></table>`;

    const ratios = D.variables.filter((v) => v.kind === "ratio"), ci = D.logit.coef["자본잠식률×유상증자"];
    $("#fVals").innerHTML = [
      ...ratios.map((v) => `<div class="mini"><span>${esc(v.label)}</span><b>${fmtVar(v, c.x[v.key])}</b><small>${c.imputed.includes(v.key) ? "결측 · 모형에는 보간한 값" : "최근 4개 분기"}</small></div>`),
      `<div class="mini"><span>유상증자 여부</span><b>${c.x["유상증자"] ? "있음" : "없음"}</b><small>${esc(F.meta.period)}</small></div>`,
      `<div class="mini"><span>상호작용</span><b>${c.x["유상증자"] ? sgn(c.contrib["자본잠식률×유상증자"] / ci) : "0"}</b><small>유상증자 × 자본잠식률(표준화)</small></div>`,
    ].join("");

    $("#fCmpMeta").textContent = `${nf(n)}곳 중 순위`;
    $("#fCmp").innerHTML = `<table class="fin"><thead><tr><th scope="col">모형</th><th scope="col">예측확률</th><th scope="col">순위</th><th scope="col">상위 ${F.top_n.n}곳 경계</th><th scope="col">경보</th></tr></thead><tbody>${FM.map((m) => `
      <tr><td>${esc(mLabel(m))}</td><td class="num"><b>${pct(c.p[m])}</b></td><td class="num">${nf(c.rank[m])}위</td><td class="num">${pct(F.top_n.cutoff_prob[m])}</td><td class="num">${c.top[m] ? alarmChip() : '<span class="muted">–</span>'}</td></tr>`).join("")}</tbody></table>`;
    $("#fCmpFoot").textContent = `경보는 모형마다 따로 매긴 예측확률 순위로 정합니다.${tieNote()}`;

    const FIN = [["revenue", "매출액"], ["op", "영업이익"], ["ni", "당기순이익"], ["ci", "총포괄이익"], ["cfo", "영업현금흐름"], ["assets", "자산총계"], ["liabilities", "부채총계"], ["equity", "자본총계"], ["capital", "자본금"]];
    const FLOW = new Set(["revenue", "op", "ni", "ci", "cfo"]);
    $("#fFinMeta").textContent = c.currency === "KRW" ? "억원, 별도재무제표" : `억 ${c.currency}, 별도재무제표`;
    $("#fFin").innerHTML = `<table class="fin"><thead><tr><th scope="col">계정</th><th scope="col">기준</th><th scope="col">금액</th></tr></thead><tbody>${FIN.map(([k, lab]) => {
      const v = c.fin[k];
      return `<tr><td>${lab}</td><td class="num muted">${FLOW.has(k) ? "최근 4개 분기" : esc(F.meta.asof)}</td><td class="num${v != null && v < 0 ? " neg" : ""}">${eok(v)}</td></tr>`;
    }).join("")}</tbody></table>`;
    renderFWaterfall();
  }

  function renderFWaterfall() {
    const c = fById[fc.sel], box = $("#fWf");
    if (!c || !box.clientWidth) return;
    const sum = drawWaterfall(box, c.name, c.contrib), L = D.logit;
    $("#fWfFoot").innerHTML = `기여 = 계수 × 입력값(연속형은 표준화 값). 상수 ${sgn(L.intercept)} + 기여 합 ${sgn(sum)} = ${sgn(L.intercept + sum)}, 확률 ${pct(c.p.logit)}. 경보는 확률 순위로 정합니다(상위 ${F.top_n.n}곳).`;
  }

  function fSelect(code, opt = {}) {
    if (!fById[code]) return;
    fc.sel = code;
    renderFSelected(); renderFHist();
    for (const tr of $$("#fList tbody tr[data-code], #fCons tbody tr[data-code]")) tr.setAttribute("aria-selected", tr.dataset.code === code);
    for (const b of $$("#fsResults .fs-hit[data-code]")) b.setAttribute("aria-current", b.dataset.code === code);
    if (opt.scrollList) {
      const tr = $(`#fList tbody tr[data-code="${code}"]`), sc = $("#fListScroll");
      if (tr) sc.scrollTo({ top: tr.offsetTop - sc.clientHeight / 2 + tr.clientHeight / 2 });
    }
    if (opt.reveal) $("#fSelBar").scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  const refreshF = () => { renderFControls(); renderFList(); renderFHist(); };
  function renderForecastAll() {
    if (!F) {
      $("#tab-forecast").innerHTML = '<div class="empty-chart">예측 자료(data/forecast.json)가 없습니다. python team/forecast/export_dashboard.py를 실행하세요.</div>';
      return;
    }
    renderFStatic(); renderFControls(); renderFConsensus(); renderFList(); renderFSelected();
  }

  // ============================================================ 모형 성능 (입력 패널 → 지표 띠 · 그래프)
  const curV = () => D.versions.find((v) => v.key === state.ver) || D.versions[D.versions.length - 1];
  const thrOf = (V) => (state.model === "logit" ? state.thr : V.threshold);
  function confAt(V, t) {
    const o = { tp: 0, fp: 0, fn: 0, tn: 0 };
    for (const [y, p] of V.preds) o[y ? (p >= t ? "tp" : "fn") : (p >= t ? "fp" : "tn")]++;
    return o;
  }
  const rates = (o) => ({ recall: o.tp / (o.tp + o.fn), precision: o.tp + o.fp ? o.tp / (o.tp + o.fp) : null, f1: 2 * o.tp / (2 * o.tp + o.fp + o.fn) });
  // 선택한 모형·임계값의 지표. 임계값이 팀 기준(0.5)이면 팀 표와 같은 값, 아니면 기업별 예측확률로 다시 센다(로지스틱만).
  function metricsNow(V) {
    const m = state.model, P = V.perf[m];
    if (m !== "logit" || Math.abs(state.thr - V.threshold) < 1e-9) return { ...P, op: V.op[m], thr: V.threshold };
    const o = confAt(V, state.thr);
    return { auc: P.auc, pr_auc: P.pr_auc, ...rates(o), op: o, thr: state.thr };
  }
  const rankOf = (V, k) => {
    const vals = V.models.map((m) => V.perf[m][k]).sort((a, b) => b - a);
    return vals.indexOf(V.perf[state.model][k]) + 1;
  };

  function renderPerfControls() {
    const V = curV();
    if (!V.models.includes(state.model)) state.model = "logit";
    $("#modelRadios").innerHTML = ALL_MODELS.map((m) => {
      const on = V.models.includes(m);
      return `<label class="radio${on ? "" : " off"}"><input type="radio" name="model" value="${m}" ${state.model === m ? "checked" : ""} ${on ? "" : "disabled"}>${mLabel(m)}<i class="mdot ${m}"></i></label>`;
    }).join("");
    const isL = state.model === "logit";
    $("#thrIn").value = (isL ? state.thr : V.threshold).toFixed(2);
    $("#thrIn").disabled = !isL; $("#thrMinus").disabled = !isL || state.thr <= 0.05 + 1e-9; $("#thrPlus").disabled = !isL || state.thr >= 0.95 - 1e-9;
    $("#thrNote").textContent = isL ? `기업별 예측확률로 다시 셉니다. 팀 성능표는 ${V.threshold.toFixed(2)} 기준입니다.` : `${mLabel(state.model)}는 팀 성능표의 ${V.threshold.toFixed(2)} 결과만 있습니다.`;
    $("#verSel").innerHTML = D.versions.map((v) => `<option value="${v.key}" ${v.key === V.key ? "selected" : ""}>${esc(v.panel_file)} · ${v.panel_updated.slice(0, 10)}</option>`).join("");
    const c = V.counts;
    $("#verInfo").innerHTML = `
      <dt>학습</dt><dd>${fy(V.split)} · ${c.train_n}건</dd>
      <dt>테스트</dt><dd>FY${V.split.test_years[0]} · ${c.test_n}건</dd>
      <dt>빌드</dt><dd>${esc(V.generated_at)}</dd>
      <dt>팀 대조</dt><dd>${V.verified ? '<span class="badge green">완료</span>' : '<span class="badge yellow">대조 전</span>'}</dd>`;
    $("#verList").innerHTML = [...D.versions].reverse().map((v) => `<li><button type="button" data-ver="${v.key}" aria-current="${v.key === V.key}">
      <span class="rn" title="${esc(v.panel_file)}">${esc(v.panel_file)}</span>
      <span class="rd">${esc(v.generated_at)} ${v.verified ? '<span class="badge green">대조 완료</span>' : '<span class="badge yellow">대조 전</span>'}<b>AUC ${f3(v.perf.logit.auc)}</b></span></button></li>`).join("");
  }

  function renderPerfStrip() {
    const V = curV(), M = metricsNow(V), o = M.op, c = V.counts, multi = V.models.length > 1;
    const rk = (k) => (multi && Math.abs(M.thr - V.threshold) < 1e-9 ? `${V.models.length}개 모형 중 ${rankOf(V, k)}위` : null);
    const cells = [
      ["ROC-AUC", f(M.auc), rk("auc") || mLabel(state.model)],
      ["PR-AUC", f(M.pr_auc), rk("pr_auc") || "예측확률 기준"],
      ["Recall", f(M.recall), `지정 ${c.test_pos}곳 중 ${o.tp}곳 포착`],
      ["Precision", f(M.precision), `경보 ${o.tp + o.fp}곳 중 ${o.tp}곳 적중`],
      ["F1-score", f(M.f1), rk("f1") || `임계값 ${M.thr.toFixed(2)}`],
    ];
    $("#perfStrip").innerHTML = `<div class="ks-main">${cells.map(([l, v, s]) => `<div class="ks-cell"><p class="ks-l">${l}</p><p class="ks-v">${v}</p><p class="ks-s">${esc(s)}</p></div>`).join("")}</div>
      <div class="ks-group"><p class="ks-g-h">분류 결과 · ${esc(mLabel(state.model))} · 임계값 ${M.thr.toFixed(2)}</p>
        <div class="ks-g-cells">${["tp", "fn", "fp", "tn"].map((k) => `<div><span>${icon(k)}${OUT[k].label}</span><b>${o[k]}</b><small>${OUT[k].short}</small></div>`).join("")}</div></div>`;
  }

  function renderRoc() {
    const box = $("#roc"), cw = Math.floor(box.clientWidth), V = curV();
    if (!cw) return;
    const W = Math.min(cw, 560), mL = 46, mR = 12, mT = 10, mB = 44, P = Math.min(W - mL - mR, 380), H = mT + P + mB;
    const [gx, gy] = V.roc.grid;
    const x = (v) => mL + v / gx * P, y = (v) => mT + P - v / gy * P;
    const svg = svgRoot(mL + P + mR, H, "ROC 곡선");
    svg.setAttribute("style", `max-width:${mL + P + mR}px`);
    for (const t of [0, 0.2, 0.4, 0.6, 0.8, 1]) {
      svg.append(S("line", { class: "grid", x1: mL + t * P, x2: mL + t * P, y1: mT, y2: mT + P }), S("line", { class: "grid", x1: mL, x2: mL + P, y1: mT + P - t * P, y2: mT + P - t * P }));
      svg.append(S("text", { x: mL + t * P, y: mT + P + 16, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, t.toFixed(1)));
      svg.append(S("text", { x: mL - 8, y: mT + P - t * P + 4, "text-anchor": "end", "font-size": 11.5, class: "t-muted" }, t.toFixed(1)));
    }
    svg.append(S("line", { x1: x(0), y1: y(0), x2: x(gx), y2: y(gy), stroke: "var(--border-2)", "stroke-width": 1.5 }));
    svg.append(S("text", { x: mL + P / 2, y: H - 6, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, "False Positive Rate"));
    svg.append(S("text", { x: 12, y: mT + P / 2, "text-anchor": "middle", "font-size": 11.5, class: "t-muted", transform: `rotate(-90 12 ${mT + P / 2})` }, "True Positive Rate (Recall)"));
    const order = [...V.models.filter((m) => m !== state.model), state.model];
    for (const m of order) {
      const on = m === state.model;
      svg.append(S("polyline", { points: V.roc[m].map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" "), fill: "none", stroke: `var(--m-${m})`, "stroke-width": on ? 2.75 : 1.5, opacity: on ? 1 : 0.4, "stroke-linejoin": "round" }));
    }
    for (const m of order) {
      const o = m === "logit" ? confAt(V, state.model === "logit" ? state.thr : V.threshold) : V.op[m];
      svg.append(S("circle", { cx: x(o.fp), cy: y(o.tp), r: m === state.model ? 6 : 4, fill: `var(--m-${m})`, stroke: "var(--surface)", "stroke-width": 2, opacity: m === state.model ? 1 : 0.5 }));
    }
    const cross = S("line", { y1: mT, y2: mT + P, stroke: "var(--text)", "stroke-width": 1, visibility: "hidden" });
    svg.append(cross);
    const tprAt = (pts, fx) => { let b = 0; for (let i = 1; i < pts.length; i++) { const a = pts[i - 1], c = pts[i]; if (fx < a[0] || fx > c[0]) continue; b = Math.max(b, a[0] === c[0] ? Math.max(a[1], c[1]) : a[1] + (c[1] - a[1]) * (fx - a[0]) / (c[0] - a[0])); } return b; };
    svg.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * ((mL + P + mR) / r.width);
      if (px < mL || px > mL + P) { cross.setAttribute("visibility", "hidden"); return hideTip(); }
      const fx = Math.round((px - mL) / P * gx);
      cross.setAttribute("x1", x(fx)); cross.setAttribute("x2", x(fx)); cross.setAttribute("visibility", "visible");
      showTip(`FPR ${(fx / gx).toFixed(3)} (일반종목 ${gx}곳 중 ${fx}곳)<br>` + V.models.map((m) => `<b>${mLabel(m)}</b> TPR ${(tprAt(V.roc[m], fx) / gy).toFixed(3)}`).join("<br>"), e.clientX, e.clientY);
    });
    svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
    box.replaceChildren(svg);
    $("#rocMeta").textContent = `FY${V.split.test_years[0]} 테스트 ${V.counts.test_n}건`;
    $("#rocLegend").innerHTML = V.models.map((m) => `<span style="opacity:${m === state.model ? 1 : 0.6}"><i class="ln" style="border-color:var(--m-${m})"></i>${mLabel(m)} <b>${f(V.perf[m].auc)}</b></span>`).join("") +
      `<span><i class="ln" style="border-color:var(--border-2);border-top-width:1.5px"></i>무작위 0.5</span>`;
    $("#rocSub").textContent = `둥근 점은 현재 임계값의 위치입니다. 로지스틱 회귀는 기업별 예측확률로 그렸고${V.models.length > 1 ? ", Random Forest·XGBoost는 팀 그림에서 읽어 옮겼습니다 (읽은 곡선의 AUC가 팀 표와 같습니다)" : ""}.`;
  }

  // 실제 결과별 예측확률 분포 (로지스틱 회귀, 0.05 간격 누적 막대)
  function renderHist() {
    const box = $("#hist"), W = Math.floor(box.clientWidth), V = curV();
    if (!W) return;
    const nb = 20, bins = Array.from({ length: nb }, () => [0, 0]);
    for (const [y, p] of V.preds) bins[Math.min(nb - 1, Math.floor(p * nb))][y]++;
    const maxC = Math.max(...bins.map((b) => b[0] + b[1]));
    const yMax = Math.max(2, Math.ceil(maxC / 2) * 2);
    const mL = 30, mR = 8, mT = 22, mB = 40, H = 260, P = H - mT - mB;
    const x = (v) => mL + v * (W - mL - mR), y = (v) => mT + P - v / yMax * P, bw = (W - mL - mR) / nb;
    const svg = svgRoot(W, H, "실제 결과별 예측확률 분포");
    for (let t = 0; t <= yMax; t += yMax > 10 ? 4 : 2) {
      svg.append(S("line", { class: "grid", x1: mL, x2: W - mR, y1: y(t), y2: y(t) }));
      svg.append(S("text", { x: mL - 6, y: y(t) + 4, "text-anchor": "end", "font-size": 11, class: "t-muted" }, t));
    }
    bins.forEach((b, i) => {
      const x0 = x(i / nb) + 1, w = bw - 2;
      if (b[0]) svg.append(S("rect", { x: x0, y: y(b[0]), width: w, height: y(0) - y(b[0]), fill: "var(--neutral-bar)" }));
      if (b[1]) svg.append(S("rect", { x: x0, y: y(b[0] + b[1]), width: w, height: y(b[0]) - y(b[0] + b[1]) - (b[0] ? 1 : 0), fill: "var(--red)" }));
      const hit = S("rect", { x: x(i / nb), y: mT, width: bw, height: P, fill: "transparent" });
      hit.addEventListener("mousemove", (e) => showTip(`예측확률 ${(i * 5)}–${(i + 1) * 5}%<br>관리종목 ${b[1]}곳 · 일반종목 ${b[0]}곳`, e.clientX, e.clientY));
      hit.addEventListener("mouseleave", hideTip);
      svg.append(hit);
    });
    svg.append(S("line", { class: "axis", x1: mL, x2: W - mR, y1: y(0), y2: y(0) }));
    for (const t of [0, 0.25, 0.5, 0.75, 1]) svg.append(S("text", { x: x(t), y: H - 22, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", "font-size": 11, class: "t-muted" }, t * 100 + "%"));
    svg.append(S("text", { x: (mL + W - mR) / 2, y: H - 4, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, "예측확률"));
    const t = state.model === "logit" ? state.thr : V.threshold;
    svg.append(S("line", { class: "thr-line", x1: x(t), x2: x(t), y1: mT - 10, y2: y(0) }));
    svg.append(S("text", { x: x(t) + (t > 0.8 ? -4 : 4), y: mT - 10, "text-anchor": t > 0.8 ? "end" : "start", "font-size": 11.5, class: "t-ink", "font-weight": 600 }, `임계값 ${t.toFixed(2)}`));
    box.replaceChildren(svg);
    $("#histLegend").innerHTML = `<span><i class="sq" style="background:var(--red)"></i>실제 관리종목 지정</span><span><i class="sq" style="background:var(--neutral-bar)"></i>지정 없음</span>`;
    const o = confAt(V, t);
    $("#histFoot").textContent = `테스트 ${V.counts.test_n}곳. 점선 오른쪽이 경보입니다 (지정 ${o.tp}곳, 지정 없음 ${o.fp}곳).${state.model !== "logit" ? ` ${mLabel(state.model)}는 팀 자료에 기업별 예측확률이 없어 로지스틱 회귀로 그렸습니다.` : ""}`;
  }

  // 임계값에 따른 Recall · Precision · F1 (로지스틱 회귀 기업별 예측확률로 계산)
  function renderThrCurve() {
    const box = $("#thrCurve"), W = Math.floor(box.clientWidth), V = curV();
    if (!W) return;
    const ts = []; for (let t = 0.02; t <= 0.981; t += 0.01) ts.push(Math.round(t * 100) / 100);
    const pts = ts.map((t) => ({ t, ...rates(confAt(V, t)) }));
    const mL = 40, mR = 76, mT = 14, mB = 40, H = 260, P = H - mT - mB;
    const x = (v) => mL + v * (W - mL - mR), y = (v) => mT + P - v * P;
    const svg = svgRoot(W, H, "임계값에 따른 Recall, Precision, F1-score");
    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      svg.append(S("line", { class: "grid", x1: mL, x2: W - mR, y1: y(t), y2: y(t) }));
      svg.append(S("text", { x: mL - 6, y: y(t) + 4, "text-anchor": "end", "font-size": 11, class: "t-muted" }, t.toFixed(2)));
      svg.append(S("text", { x: x(t), y: H - 22, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", "font-size": 11, class: "t-muted" }, t.toFixed(2)));
    }
    svg.append(S("text", { x: (mL + W - mR) / 2, y: H - 4, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, "임계값"));
    const SER = [["recall", "Recall", "var(--text)", null], ["precision", "Precision", "var(--dimmed)", null], ["f1", "F1-score", "var(--blue)", "6 4"]];
    for (const [k, lab, col, dash] of SER) {
      const d = pts.filter((p) => p[k] != null).map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p[k]).toFixed(1)}`).join("");
      svg.append(S("path", { d, fill: "none", stroke: col, "stroke-width": 2, "stroke-dasharray": dash, "stroke-linejoin": "round" }));
      const last = [...pts].reverse().find((p) => p[k] != null);
      if (last) svg.append(S("text", { x: x(last.t) + 6, y: y(last[k]) + 4, "font-size": 11.5, "font-weight": 600, fill: col }, lab));
    }
    const t = state.model === "logit" ? state.thr : V.threshold, cur = rates(confAt(V, t));
    svg.append(S("line", { class: "thr-line", x1: x(t), x2: x(t), y1: mT, y2: y(0) }));
    for (const [k, , col] of SER) if (cur[k] != null) svg.append(S("circle", { cx: x(t), cy: y(cur[k]), r: 4.5, fill: col, stroke: "var(--surface)", "stroke-width": 2 }));
    const hit = S("rect", { x: mL, y: mT, width: W - mL - mR, height: P, fill: "transparent" });
    hit.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * (W / r.width);
      const tt = Math.min(0.98, Math.max(0.02, Math.round(((px - mL) / (W - mL - mR)) * 100) / 100)), m = rates(confAt(V, tt));
      showTip(`임계값 ${tt.toFixed(2)}<br>Recall ${f3(m.recall)} · Precision ${f3(m.precision)} · F1 ${f3(m.f1)}`, e.clientX, e.clientY);
    });
    hit.addEventListener("mouseleave", hideTip);
    svg.append(hit);
    box.replaceChildren(svg);
    $("#thrFoot").textContent = `점선은 왼쪽에서 고른 임계값 ${t.toFixed(2)}입니다. 임계값을 낮추면 경보가 늘어 Recall은 오르고 Precision은 내려갑니다. 팀 성능표는 ${V.threshold.toFixed(2)} 기준입니다.`;
  }

  function renderCompare() {
    const V = curV(), T = D.team;
    $("#cmpMeta").textContent = `같은 테스트 ${V.counts.test_n}건 · 임계값 ${V.threshold.toFixed(2)}`;
    const best = {};
    for (const [k] of METRICS) best[k] = Math.max(...V.models.map((m) => V.perf[m][k]));
    $("#perfTable").innerHTML = `<thead><tr><th scope="col">모형</th>${METRICS.map(([, l]) => `<th scope="col" class="num">${l}</th>`).join("")}</tr></thead><tbody>` +
      V.models.map((m) => `<tr class="${m === state.model ? "sel" : ""}"><td><span class="mname"><i class="mdot ${m}"></i>${mLabel(m)}</span></td>${METRICS.map(([k]) => `<td class="num${V.models.length > 1 && V.perf[m][k] === best[k] ? " best" : ""}">${f(V.perf[m][k])}</td>`).join("")}</tr>`).join("") + "</tbody>";
    if (V.models.length > 1) {
      const win = {};
      for (const [k, l] of METRICS) { const w = V.models.filter((m) => V.perf[m][k] === best[k]); if (w.length === 1) (win[w[0]] = win[w[0]] || []).push(l); }
      const parts = V.models.filter((m) => win[m]).map((m) => `${mLabel(m)}가 ${win[m].join("·")}에서`);
      const caution = T.notes.items[2];
      $("#perfNote").textContent = `초록 굵은 값이 지표별 최고값입니다. ${parts.join(", ")} 가장 높습니다. ${caution[1]} (${caution[2]})`;
    } else {
      $("#perfNote").textContent = "이 패널 버전은 팀 결과와 대조 전이라 로지스틱 회귀만 다시 계산해 싣습니다.";
    }
    $("#metricDefs").innerHTML = T.metric_meaning.map(([a, b]) => `<dt>${esc(a)}</dt><dd>${esc(b)}</dd>`).join("");
  }

  function renderForest() {
    const box = $("#orChart"), W = Math.floor(box.clientWidth), V = curV();
    if (!W) return;
    const rows = V.coefs.filter((r) => r.var !== "const");
    const mL = W < 520 ? 118 : 160, mR = 48, rowH = 36, top = 6, H = top + rows.length * rowH + 34;
    const lo = Math.floor(Math.log10(Math.min(...rows.map((r) => r.or_low)))), hi = Math.ceil(Math.log10(Math.max(...rows.map((r) => r.or_high))));
    const x = (v) => mL + (Math.log10(v) - lo) / (hi - lo) * (W - mL - mR);
    const svg = svgRoot(W, H, "로지스틱 회귀 오즈비와 95% 신뢰구간");
    for (let e = lo; e <= hi; e++) {
      svg.append(S("line", { class: "grid", x1: x(10 ** e), x2: x(10 ** e), y1: top, y2: H - 30 }));
      svg.append(S("text", { x: x(10 ** e), y: H - 14, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, e < 0 ? (10 ** e).toString() : (10 ** e).toLocaleString("ko-KR")));
    }
    svg.append(S("line", { x1: x(1), x2: x(1), y1: top, y2: H - 30, stroke: "var(--text)", "stroke-width": 1.5 }));
    svg.append(S("text", { x: mL + (W - mL - mR) / 2, y: H, "text-anchor": "middle", "font-size": 11.5, class: "t-muted" }, "오즈비 (로그 눈금)"));
    rows.forEach((r, i) => {
      // 1보다 작고 구간 왼쪽에 자리가 있으면 왼쪽에, 아니면 오른쪽에 값을 적어 기준선·변수 이름과 겹치지 않게 한다
      const cy = top + i * rowH + rowH / 2, sig = r.p < 0.05, left = r.or < 1 && x(r.or_low) - 8 - 34 > mL;
      svg.append(S("text", { x: mL - 12, y: cy + 4, "text-anchor": "end", "font-size": 12, class: "t-ink" }, vLabel(r.var)));
      svg.append(S("line", { x1: x(r.or_low), x2: x(r.or_high), y1: cy, y2: cy, stroke: "var(--m-logit)", "stroke-width": 2, "stroke-linecap": "round" }));
      svg.append(S("circle", { cx: x(r.or), cy, r: sig ? 5.5 : 4.5, fill: sig ? "var(--m-logit)" : "var(--surface)", stroke: sig ? "var(--surface)" : "var(--m-logit)", "stroke-width": 2 }));
      svg.append(S("text", { x: left ? x(r.or_low) - 8 : x(r.or_high) + 8, y: cy + 4, "font-size": 11.5, "text-anchor": left ? "end" : "start" }, r.or >= 10 ? r.or.toFixed(1) : r.or.toFixed(2)));
      const hit = S("rect", { x: 0, y: cy - rowH / 2, width: W, height: rowH, fill: "transparent" });
      hit.addEventListener("mousemove", (e) => showTip(`<b>${esc(vLabel(r.var))}</b><br>오즈비 ${f(r.or)} [${f(r.or_low)}, ${f(r.or_high)}]<br>계수 ${sgn(r.coef, 4)}, p ${f(r.p)}`, e.clientX, e.clientY));
      hit.addEventListener("mouseleave", hideTip);
      svg.append(hit);
    });
    box.replaceChildren(svg);
    const fit = V.fit;
    $("#coefMeta").textContent = `Pseudo R² ${f(fit.pseudo_r2)} · AIC ${fit.aic} · BIC ${fit.bic}`;
    $("#orLegend").innerHTML = `<span><svg width="12" height="12"><circle cx="6" cy="6" r="5" fill="var(--m-logit)"/></svg>p &lt; 0.05</span><span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="var(--surface)" stroke="var(--m-logit)" stroke-width="2"/></svg>p ≥ 0.05</span><span><i class="ln" style="border-color:var(--m-logit)"></i>95% 신뢰구간</span><span><i class="ln" style="border-color:var(--text);width:0;height:12px;border-top:0;border-left:1.5px solid var(--text)"></i>1 = 차이 없음</span>`;
    $("#coefSub").innerHTML = `학습 데이터 ${fit.n}건, 최종 선정 변수 ${rows.length}개. 연속형 변수는 표준화(StandardScaler)해 넣었습니다. LLR p-value ${sci(fit.llr_p)}.`;
  }

  // 팀 발표 자료의 오즈비 해석 (팀 계수표 기준이라 팀 값과 대조된 패널에서만 보인다)
  function renderOrInt() {
    const box = $("#orInt"), I = D.team.or_interpretation, V = curV();
    if (!box || !I) return;
    box.hidden = !V.verified;
    if (box.hidden || box.dataset.done) return;
    const by = Object.fromEntries(D.team.coefs.rows.map((r) => [r.var, r]));
    // 수식은 브라우저 내장 MathML로 그린다 (외부 파일 없이 분수·첨자 표시)
    const M = (inner) => `<math displaystyle="true">${inner}</math>`;
    const mo = (v) => `<mo>${v}</mo>`, mn = (v) => `<mn>${v}</mn>`, num = (v) => Math.abs(v).toFixed(4);
    const frac = (a, b) => `<mfrac><mrow>${a}</mrow><mrow>${b}</mrow></mfrac>`;
    const pOdds = frac("<mi>p</mi>", `${mn(1)}${mo("−")}<mi>p</mi>`);
    const X = (k) => I.symbols[k].match(/X\d/g).map((s) => `<msub><mi>X</mi>${mn(s[1])}</msub>`).join("");
    const keys = Object.keys(I.symbols), c0 = by.const.coef;
    const cst = `<mrow>${c0 < 0 ? mo("−") : ""}${mn(num(c0))}</mrow>`;  // mrow로 감싸 음수 부호를 앞붙이 부호로
    const lin = (k) => `${mo(by[k].coef < 0 ? "−" : "+")}${mn(num(by[k].coef))}${X(k)}`;
    const ex = (k) => `<msup><mi>e</mi><mrow>${by[k].coef < 0 ? mo("−") : ""}${mn(num(by[k].coef))}${X(k)}</mrow></msup>`;
    const ghost = `<mphantom>${mo("=")}</mphantom>`;
    const rows2 = (lhs, a, b) => M(`<mtable><mtr><mtd class="l">${lhs}</mtd><mtd class="r">${mo("=")}${a}</mtd></mtr><mtr><mtd></mtd><mtd class="r">${ghost}${b}</mtd></mtr></mtable>`);
    const logEq = rows2(`<mi>log</mi><mrow>${mo("(")}${pOdds}${mo(")")}</mrow>`, cst + keys.slice(0, 2).map(lin).join(""), keys.slice(2).map(lin).join(""));
    const expEq = rows2(pOdds, [`<msup><mi>e</mi><mrow>${cst}</mrow></msup>`, ...keys.slice(0, 2).map(ex)].join(mo("×")), mo("×") + keys.slice(2).map(ex).join(mo("×")));
    const legend = keys.filter((k) => !/X\dX/.test(I.symbols[k])).map((k) => `${M(X(k))} ${esc(vLabel(k))}`).join(" · ");
    const fill = (s) => esc(s).replace("{p}", M("<mi>p</mi>"))
      .replace("{ex}", M(`<mi>Odds</mi>${mo("=")}${frac(mn("0.2"), mn("0.8"))}${mo("=")}${mn("0.25")}`))
      .replace("{eb}", M(`<msup><mi>e</mi><mi>β</mi></msup>`));
    box.innerHTML = `<div class="or-body" id="orIntBody"><h3>오즈비 해석</h3><p class="or-lead">${esc(I.lead)}</p>
      <table class="tbl or-tbl"><thead><tr><th scope="col">변수</th><th scope="col" class="num">오즈비</th><th scope="col">해석</th></tr></thead><tbody>` +
      I.rows.map((t) => `<tr${t.muted ? ' class="mute"' : ""}><td>${esc(vLabel(t.var))}</td><td class="num">${f(by[t.var].or)}</td><td>${esc(t.text)}${t.inv ? `<span class="inv"> · ${esc(t.inv)}</span>` : ""}</td></tr>`).join("") +
      `</tbody></table>
      <div class="or-math"><h3>오즈와 모형식</h3>
        <p>${fill(I.odds.def)}</p><div class="eq">${M(`<mi>Odds</mi>${mo("=")}${pOdds}`)}</div><p>${fill(I.odds.example)}</p>
        <p>로지스틱 회귀 모형식</p><div class="eq">${logEq}</div><p class="or-legend">${legend}</p>
        <p>${fill(I.odds.exp_note)}</p><div class="eq exp">${expEq}</div>
      </div></div><button type="button" class="or-more" aria-controls="orIntBody" aria-expanded="false" hidden>더보기</button>`;
    box.querySelector(".or-more").addEventListener("click", () => { orIntOpen = !orIntOpen; layoutOrInt(); });
    $("#shapOrig").addEventListener("toggle", layoutOrInt);
    if (document.fonts) document.fonts.ready.then(layoutOrInt);
    box.dataset.done = "1";
  }

  // 옆 SHAP 카드 높이까지 남는 칸에 들어가는 줄까지만 보이고, 나머지는 '더보기'로 연다.
  // 두 카드가 위아래로 쌓이는 좁은 화면에서는 표까지만 보인다.
  let orIntOpen = false;
  function layoutOrInt() {
    const box = $("#orInt");
    if (!box || box.hidden || !box.offsetParent || !box.dataset.done) return;
    const body = $("#orIntBody"), btn = box.querySelector(".or-more");
    body.style.maxHeight = ""; btn.hidden = false;
    btn.textContent = orIntOpen ? "접기" : "더보기"; btn.setAttribute("aria-expanded", String(orIntOpen));
    if (orIntOpen) return;
    const card = box.closest(".card"), shap = $("#shapWrap").closest(".card");
    const padB = (el) => parseFloat(getComputedStyle(el).paddingBottom) || 0;
    const top = body.getBoundingClientRect().top, full = body.scrollHeight;
    const marks = $$("h3, .or-lead, tbody tr, .or-math > *", body).map((el) => el.getBoundingClientRect().bottom - top);
    let limit;  // 버튼은 제목 줄 오른쪽에 떠 있어 높이를 차지하지 않는다
    if (Math.abs(card.getBoundingClientRect().top - shap.getBoundingClientRect().top) < 2) {
      const last = [...shap.children].filter((el) => el.getBoundingClientRect().height > 0).pop();
      const shapEnd = last.getBoundingClientRect().bottom + padB(shap);
      if (top + full + padB(card) <= shapEnd + 1) { btn.hidden = true; return; }
      limit = shapEnd - padB(card) - top;
    } else {
      limit = body.querySelector("table").getBoundingClientRect().bottom - top;
    }
    const cut = Math.max(marks[3] ?? 0, ...marks.filter((m) => m <= limit + 0.5));
    if (cut >= full - 1) { btn.hidden = true; return; }
    body.style.maxHeight = `${Math.floor(cut)}px`;
  }

  function renderCoefTable() {
    const V = curV(), T = D.team;
    $("#coefTblMeta").textContent = `학습 ${V.fit.n}건`;
    $("#coefTable").innerHTML = `<thead><tr><th scope="col">변수</th><th scope="col" class="num">계수</th><th scope="col" class="num">표준오차</th><th scope="col" class="num">z</th><th scope="col" class="num">p-value</th><th scope="col" class="num">오즈비</th><th scope="col" class="num">오즈비 95% 구간</th><th scope="col" class="num">유의성</th><th scope="col" class="num">VIF</th></tr></thead><tbody>` +
      V.coefs.map((r) => `<tr><td>${esc(vLabel(r.var))}${VAR[r.var] ? `<small>${esc(VAR[r.var].type)}</small>` : ""}</td><td class="num">${sgn(r.coef, 4)}</td><td class="num">${f(r.se)}</td><td class="num">${sgn(r.z, 4)}</td><td class="num">${f(r.p)}</td><td class="num">${f(r.or)}</td><td class="num">[${f(r.or_low)}, ${f(r.or_high)}]</td><td class="num">${r.sig || "–"}</td><td class="num">${r.vif == null ? "–" : f(r.vif)}</td></tr>`).join("") + "</tbody>";
    $("#coefNote").textContent = `${T.coefs.sig_legend}.${V.verified ? " " + T.coefs.vif_note : ""}`;
  }

  function renderShap() {
    const V = curV(), wrap = $("#shapWrap");
    if (!V.shap) {
      wrap.innerHTML = `<div class="empty-chart">이 패널 버전에는 팀 SHAP 값이 없습니다.<br>팀 결과를 받아 반영하면 나타납니다.</div>`;
      $("#shapMeta").textContent = ""; $("#shapSub").textContent = ""; $("#shapOrig").innerHTML = ""; return;
    }
    $("#shapMeta").textContent = D.team.shap.title;
    $("#shapSub").textContent = "막대가 길수록 그 변수가 예측값을 평균적으로 더 크게 움직였다는 뜻입니다. 노션에 숫자표가 없어 팀 그림의 막대 길이를 읽어 옮긴 값입니다.";
    if (D.figures.shap_rf && !$("#shapOrig").innerHTML) $("#shapOrig").innerHTML = `<summary>팀 원본 그림 보기</summary><div class="imgs"><img src="${D.figures.shap_rf}" alt="팀 노션의 RandomForest 평균 SHAP 그림" loading="lazy"><img src="${D.figures.shap_xgb}" alt="팀 노션의 XGBoost 평균 SHAP 그림" loading="lazy"></div>`;
    const order = state.model === "xgb" ? ["xgb", "rf"] : ["rf", "xgb"];
    wrap.innerHTML = order.map((m) => `<h3><span class="mname" style="opacity:${state.model === m || state.model === "logit" ? 1 : 0.6}"><i class="mdot ${m}"></i>${mLabel(m)}</span></h3><div class="chart" id="shap-${m}"></div>`).join("");
    for (const m of order) {
      const box = $("#shap-" + m), W = Math.floor(box.clientWidth);
      if (!W) continue;
      const rows = V.shap[m], max = Math.max(...rows.map((r) => r.value));
      const step = max > 0.3 ? 0.1 : 0.05, hi = Math.ceil(max / step - 1e-9) * step;
      const mL = 136, mR = 44, rowH = 24, top = 2, H = top + rows.length * rowH + 22;
      const x = (v) => mL + v / hi * (W - mL - mR);
      const svg = svgRoot(W, H, `${mLabel(m)} 평균 SHAP 절댓값`);
      for (let t = 0; t <= hi + 1e-9; t += step) {
        svg.append(S("line", { class: "grid", x1: x(t), x2: x(t), y1: top, y2: H - 18 }));
        svg.append(S("text", { x: x(t), y: H - 4, "text-anchor": "middle", "font-size": 11, class: "t-muted" }, t.toFixed(step < 0.1 ? 2 : 1)));
      }
      rows.forEach((r, i) => {
        const cy = top + i * rowH + rowH / 2, w = Math.max(0, x(r.value) - x(0));
        svg.append(S("text", { x: mL - 8, y: cy + 4, "text-anchor": "end", "font-size": 11.5, class: "t-ink" }, vLabel(r.var)));
        if (w > 0) svg.append(S("rect", { x: x(0), y: cy - 6, width: w, height: 12, rx: 2, fill: `var(--m-${m})` }));
        svg.append(S("text", { x: x(r.value) + 6, y: cy + 4, "font-size": 11 }, r.value === 0 ? "0" : r.value.toFixed(3)));
      });
      box.replaceChildren(svg);
    }
  }

  function renderPerfAll() {
    renderPerfControls(); renderPerfStrip(); renderCompare(); renderCoefTable(); renderOrInt(); renderBanner();
    renderRoc(); renderHist(); renderThrCurve(); renderForest(); renderShap(); layoutOrInt();
    const V = curV();
    $("#rocOrig").innerHTML = V.verified && D.figures.roc && V.key === D.version_key ? `<summary>팀 원본 그림 보기</summary><img src="${D.figures.roc}" alt="팀 노션의 ROC curve (test 2024) 그림" loading="lazy">` : "";
  }

  // ============================================================ 변수·방법
  function renderMethod() {
    const T = D.team, c = D.meta.counts, sp = D.meta.split, ty = sp.test_years[0], tr0 = sp.train_years[0], tr1 = sp.train_years[sp.train_years.length - 1];
    const kv = (rows) => `<dl class="kvlist">${rows.map(([a, b]) => `<dt>${esc(a)}</dt><dd>${esc(b)}</dd>`).join("")}</dl>`;
    const P = (title, meta, body, foot) => `<header class="card-h"><h2>${title}</h2>${meta ? `<span class="card-m">${meta}</span>` : ""}</header><div>${body}</div>${foot ? `<p class="card-f">${foot}</p>` : ""}`;
    const FLOW = [
      ["데이터 구성", `${tr0}~${tr1}년 Train, ${ty}년 Test`],
      ["결측치 처리", "결측률 50% 초과 변수 제외, 동일한 기업 제거, BayesianRidge 기반 IterativeImputer 12회, Train에서 학습한 보간기를 Test에 적용"],
      ["재무비율 분석", "Pearson 상관관계 분석, 완전 중복 변수 제거"],
      ["변수 선택", "로지스틱 회귀 기반 p-value Stepwise, 총 5개 변수 선정"],
      ["예측모형 구축", "Logistic Regression, Random Forest, XGBoost, SHAP"],
      ["모형 최적화", "RandomizedSearchCV 60회, StratifiedGroupKFold 5-Fold, 종목코드 기준 그룹 분할"],
      ["최종 성능 평가", `${ty}년 테스트 데이터로 ROC-AUC, PR-AUC, Recall, Precision, F1-score 비교`],
      ["모형 해석", "로지스틱 회귀계수와 유의성, 오즈비와 신뢰구간, VIF 다중공선성 검토, 트리 모형 변수 중요도"],
    ];
    $("#mFlow").innerHTML = P("분석 설계와 절차", "팀 노션 Step2", `
      <div class="facts3">
        <div><span>예측 대상</span><b>t+1년 코스닥 관리종목 신규 지정</b><small>t년 사업보고서 별도재무제표로 예측합니다. 관리종목 1, 일반종목 0.</small></div>
        <div><span>표본</span><b>1:1 매칭</b><small>관리종목 1개와, 섹터 비중을 맞춰 무작위 추출한 일반종목 1개를 한 쌍으로 묶었습니다.</small></div>
        <div><span>데이터 분할</span><b>연도 기준</b><small>학습 ${tr0}~${tr1}년 ${c.train_n}건, 테스트 ${ty}년 ${c.test_n}건. 과거 재무정보로 미래를 예측하는 구조입니다.</small></div>
      </div>
      <ol class="flow">${FLOW.map(([a, b], i) => `<li><span class="n">${i + 1}</span><b>${a}</b><span class="t">${b}</span></li>`).join("")}</ol>`);

    const dm = D.candidates.filter((r) => r.status === "dropped_missing"), dd = D.dedupe;
    $("#mPrep").innerHTML = P("전처리", "학습 데이터 기준으로 계산하고 테스트에는 그대로 적용", `
      <div class="cols3">
        <div>
          <h3>결측 변수 제외</h3>
          <p class="stat"><b>${dm.length}</b>개 제외</p>
          <p class="mp">결측률 ${T.missing.max_missing_rate * 100}% 초과: ${dm.map((r) => `${esc(r.var)} (${pct1(r.missing)})`).join(", ")}</p>
          <h3>중복 기업 제거</h3>
          <p class="stat"><b>${dd.rows_before}</b><span class="arw">→</span><b>${dd.unique_companies}</b>행</p>
          <p class="mp">${esc(dd.rule)}. ${dd.rows_removed}행 제거 (중복 회사 ${dd.dup_companies}개).</p>
        </div>
        <div><h3>MICE 기반 결측치 보간</h3>${kv(T.mice.settings)}</div>
        <div><h3>반복 횟수 결정</h3><ol class="olist">${T.mice.iteration.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
          <p class="mp" style="margin-top:10px">${esc(T.mice.iteration_result)}. ${esc(T.mice.leakage)}.</p></div>
      </div>`);

    const st = T.stepwise, PL = st.pool;
    $("#mSelect").innerHTML = P("변수 선택", "p-value 기준 Forward-Backward Stepwise", `
      <div class="cols3">
        <div>
          <h3>후보 ${PL.total}개</h3>
          <div class="pool"><div><b>${PL.continuous}</b>연속형</div><span class="op">+</span><div><b>${PL.dummy}</b>더미</div><span class="op">+</span><div><b>${PL.interaction}</b>상호작용</div></div>
          <p class="mp" style="margin-top:8px">더미: 전환사채 발행여부, 유상증자 발행여부. 상호작용: 더미 ${PL.dummy}개 × 연속형 전체.</p>
          <h3>단계선택 과정</h3>
          <table class="tbl grid-tbl"><thead><tr><th scope="col">단계</th><th scope="col">동작</th><th scope="col">변수</th><th scope="col" class="num">p-value</th></tr></thead><tbody>
            ${st.trace.map((r) => `<tr><td>${r.step}</td><td>${esc(r.action)}</td><td>${esc(vLabel(r.var))}</td><td class="num">${f(r.p)}</td></tr>`).join("")}</tbody></table>
        </div>
        <div>
          <h3>최종 선택 변수 ${st.final.length}개</h3>
          <table class="tbl grid-tbl"><thead><tr><th scope="col">변수</th><th scope="col">유형</th></tr></thead><tbody>
            ${D.variables.map((v) => `<tr><td><b>${esc(v.label)}</b><small>${esc(v.desc || "")}</small></td><td>${esc(v.type)}</td></tr>`).join("")}</tbody></table>
        </div>
        <div>
          <h3>더미 변수가 1인 기업 비율</h3>
          <div class="scroll"><table class="tbl grid-tbl"><thead><tr><th scope="col">항목</th><th scope="col">구분</th><th scope="col" class="num">관리종목</th><th scope="col" class="num">일반종목</th></tr></thead><tbody>
            ${D.events.map((e) => `<tr><td rowspan="2">${esc(e.label)}</td><td>학습</td><td class="num">${pct1(e.train.pos)}</td><td class="num">${pct1(e.train.neg)}</td></tr><tr><td>테스트</td><td class="num">${pct1(e.test.pos)}</td><td class="num">${pct1(e.test.neg)}</td></tr>`).join("")}</tbody></table></div>
          <p class="mp" style="margin-top:8px">중복 기업을 제거한 뒤의 학습 ${c.train_n}건, 테스트 ${c.test_n}건 기준입니다.</p>
        </div>
      </div>`, `${esc(st.method)}.`);

    const cr = T.correlation;
    $("#mCorr").innerHTML = P("상관관계", `Pearson · 학습 데이터 · 연속형 ${D.corr.vars.length}개`, `
      <div class="hm-scroll"><div id="heat" class="chart"></div></div>
      <div class="hm-legend"><span>−1</span><i></i><span>+1</span><span class="muted">칸에 마우스를 올리면 값이 나옵니다</span></div>
      <details class="more" id="heatTbl"><summary>표로 보기</summary><div class="scroll" style="margin-top:8px"></div></details>`,
      `${esc(cr.method)}. 상관계수 절댓값이 ${cr.dup_threshold}를 넘는 변수는 하나만 남겼습니다: ${cr.dropped_duplicates.map(esc).join(", ")} 제외, 연속형 ${cr.n_remaining}개.`);
    $("#heatTbl").addEventListener("toggle", (e) => {
      const d = e.currentTarget.querySelector(".scroll");
      if (!e.currentTarget.open || d.firstChild) return;
      const v = D.corr.vars, M = D.corr.matrix;
      d.innerHTML = `<table class="matrix"><thead><tr><th></th>${v.map((n) => `<th scope="col">${esc(n)}</th>`).join("")}</tr></thead><tbody>${v.map((n, i) => `<tr><th scope="row">${esc(n)}</th>${v.map((_, j) => `<td>${j <= i ? M[i][j].toFixed(2).replace("-", "−") : ""}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    });

    const M = T.models;
    $("#mModels").innerHTML = P("예측모형과 탐색 설정", "공통 입력변수 5개", `
      <div class="setgrid">
        ${ALL_MODELS.map((m) => `<div><h3><i class="mdot ${m}"></i>${M[m].label}</h3>${kv(M[m].settings)}${M[m].search_params ? `<p class="mp" style="margin-top:10px">탐색한 하이퍼파라미터</p><div class="codes">${M[m].search_params.map((p) => `<code>${p}</code>`).join("")}</div>` : ""}</div>`).join("")}
        <div><h3>교차검증</h3>${kv(M.cv)}</div>
      </div>`, "Random Forest와 XGBoost는 ROC-AUC가 가장 높은 조합을 최적 하이퍼파라미터로 골랐습니다.");

    const STATUS = { selected: ["선택", "selected"], candidate: ["후보 (미선택)", ""], dropped_missing: ["결측률 50% 초과 제외", "dropped"], dropped_dup: ["중복 제외", "dropped"] };
    const L = T.literature;
    $("#mCands").innerHTML = P(`후보 변수 ${D.candidates.length}개`, "모델 파일의 재무비율", `
      <div class="scroll"><table class="tbl grid-tbl"><thead><tr><th scope="col">범주</th><th scope="col">변수</th><th scope="col" class="num">학습 결측률</th><th scope="col">처리</th>${L.short.map((s, i) => `<th scope="col" class="lit" title="${esc(L.papers[i])}">${esc(s)}</th>`).join("")}</tr></thead><tbody>
      ${D.candidates.map((r) => `<tr><td>${esc(r.category)}</td><td>${esc(r.var)}<small>${esc(r.desc || "")}</small></td><td class="num">${pct1(r.missing)}</td><td><span class="status-pill ${STATUS[r.status][1]}">${STATUS[r.status][0]}</span></td>${[0, 1, 2].map((i) => `<td class="lit${r.lit && r.lit[i] ? " on" : ""}">${r.lit ? (r.lit[i] ? "O" : "–") : "–"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`,
      `결측률은 학습 데이터 ${c.train_n}건 기준입니다. 오른쪽 세 열은 그 변수를 쓴 선행연구입니다 (팀 딥다이브 정리: ${L.papers.map(esc).join(", ")}).`);

    $("#mNotes").innerHTML = P("유의사항과 숫자의 출처", "", `
      <div class="notes2">
        <div><h3>팀 문서에 적힌 유의사항</h3><ul class="notes">${T.notes.items.map(([a, b, s]) => `<li><b>${esc(a)}</b><span>${esc(b)}<small>${esc(s)}</small></span></li>`).join("")}</ul></div>
        <div><h3>이 화면의 숫자가 나온 곳</h3><ul class="notes">
          <li><b>로지스틱 회귀</b><span>계수·적합도·테스트 성능·기업별 예측확률은 팀 데이터(${esc(D.meta.panel_file)})에 팀 절차를 다시 실행해 얻었습니다. 팀 결과와 대조된 버전은 계수표와 성능표가 팀 노션의 값과 소수 넷째 자리까지 같습니다.</span></li>
          <li><b>Random Forest · XGBoost</b><span>성능 지표는 팀 성능표의 값입니다. SHAP 막대와 ROC 곡선은 노션에 숫자표가 없어 팀 그림에서 읽어 옮겼습니다. 두 모형의 기업별 예측확률은 팀 자료에 없어 싣지 않았습니다.</span></li>
          <li><b>그 밖의 표</b><span>상관계수, 결측률, 백분위, 더미 변수 비율, 재무 요약은 팀 데이터 파일의 값을 그대로 집계한 것입니다.</span></li>
          <li><b>패널 갱신</b><span>새 패널을 <code>team/source/panel/</code>에 넣고 <code>python team/build_dashboard_v2.py</code>를 실행하면 그래프가 새 데이터로 다시 그려지고, '모형 성능'의 빌드 기록에 버전이 쌓입니다. 팀 결과와 다르면 로지스틱 회귀만 싣고 '대조 전'으로 표시합니다.</span></li>
        </ul></div>
      </div>`);

    $("#toc").innerHTML = [["mFlow", "분석 설계와 절차"], ["mPrep", "전처리"], ["mSelect", "변수 선택"], ["mCorr", "상관관계"], ["mModels", "예측모형과 탐색 설정"], ["mCands", "후보 변수"], ["mNotes", "유의사항과 출처"]]
      .map(([id, t]) => `<li><a href="#${id}" data-jump="${id}">${t}</a></li>`).join("");
  }

  function renderHeat() {
    const box = $("#heat");
    if (!box || !box.clientWidth) return;
    const W = Math.max(600, Math.floor(box.clientWidth));
    const v = D.corr.vars, cat = D.corr.category, M = D.corr.matrix, n = v.length;
    const mL = 128, mB = 116, gapCat = 5, nGaps = new Set(cat).size - 1;
    const cell = Math.min(24, Math.floor((W - mL - 4 - nGaps * gapCat) / n));
    const pos = []; let acc = 0;
    for (let i = 0; i < n; i++) { if (i && cat[i] !== cat[i - 1]) acc += gapCat; pos.push(acc); acc += cell; }
    const H = acc + mB, svg = svgRoot(W, H, `연속형 변수 ${n}개의 Pearson 상관계수 히트맵 (학습 데이터)`);
    const g = S("g");
    for (let i = 0; i < n; i++) {
      svg.append(S("text", { x: mL - 8, y: pos[i] + cell / 2 + 4, "text-anchor": "end", "font-size": 11 }, v[i]));
      const tx = mL + pos[i] + cell / 2, ty = acc + 10;
      svg.append(S("text", { x: tx, y: ty, "text-anchor": "end", "font-size": 11, transform: `rotate(-55 ${tx} ${ty})` }, v[i]));
      for (let j = 0; j <= i; j++) {
        const r = M[i][j], a = Math.round(Math.abs(r) * 100);
        g.append(S("rect", { x: mL + pos[j], y: pos[i], width: cell - 2, height: cell - 2, rx: 2, "data-i": i, "data-j": j,
          style: `fill:color-mix(in oklab, var(${r >= 0 ? "--hm-pos" : "--hm-neg"}) ${a}%, var(--hm-mid))` }));
      }
    }
    svg.append(g);
    g.addEventListener("mousemove", (e) => {
      const i = e.target.getAttribute("data-i"), j = e.target.getAttribute("data-j");
      if (i == null) return hideTip();
      showTip(`<b>${esc(v[i])}</b> × <b>${esc(v[j])}</b><br>상관계수 ${M[i][j].toFixed(2).replace("-", "−")}`, e.clientX, e.clientY);
    });
    g.addEventListener("mouseleave", hideTip);
    box.replaceChildren(svg);
  }

  // ============================================================ 화면 전환 · 이벤트
  const TABS = ["forecast", "risk", "perf", "method"];
  const homeTab = () => (F ? "forecast" : "risk");  // 처음 뜨는 화면: 2027년 예측 (예측 자료가 없으면 백테스트)
  function showTab(name, focus) {
    if (!TABS.includes(name)) name = homeTab();
    state.tab = name;
    for (const t of TABS) {
      const on = t === name, b = $("#t-" + t);
      $("#tab-" + t).hidden = !on;
      b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    }
    for (const ctx of $$(".side-ctx")) ctx.hidden = ctx.dataset.for !== name;
    $("#pageTitle").textContent = PAGES[name];
    $("#pageSub").textContent = pageSub(name);
    document.title = `${PAGES[name]} | CEWS 팀 모형`;
    renderBanner();
    redraw();
    if (location.hash.slice(1) !== name) history.replaceState(null, "", name === homeTab() ? location.pathname + location.search : "#" + name);
  }
  function redraw() {
    if (state.tab === "risk") { renderStrip(); renderWaterfall(); }
    if (state.tab === "forecast" && F) { renderFHist(); renderFWaterfall(); }
    if (state.tab === "perf") { renderRoc(); renderHist(); renderThrCurve(); renderForest(); renderShap(); layoutOrInt(); }
    if (state.tab === "method") renderHeat();
  }
  const refreshRisk = () => { renderRiskControls(); renderList(); renderStrip(); };
  const setThr = (t) => { state.thr = Math.min(0.95, Math.max(0.05, Math.round(t * 20) / 20)); renderPerfAll(); };

  function bind() {
    const nav = $(".nav");
    nav.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-tab]");
      if (!b) return;
      showTab(b.dataset.tab);
      if (narrowMQ.matches) { setNav(false); window.scrollTo({ top: 0 }); }
    });
    nav.addEventListener("keydown", (e) => {
      const i = TABS.indexOf(document.activeElement.dataset.tab);
      if (i < 0) return;
      const fwd = e.key === "ArrowDown" || e.key === "ArrowRight", back = e.key === "ArrowUp" || e.key === "ArrowLeft";
      const n = TABS.length, j = fwd ? (i + 1) % n : back ? (i + n - 1) % n : e.key === "Home" ? 0 : e.key === "End" ? n - 1 : -1;
      if (j >= 0) { e.preventDefault(); showTab(TABS[j], true); }
    });
    window.addEventListener("hashchange", () => { const h = location.hash.slice(1); if (TABS.includes(h)) showTab(h); });

    // 기업별 위험
    $("#outSeg").addEventListener("click", (e) => { const b = e.target.closest("button[data-o]"); if (b) { state.filter = b.dataset.o; refreshRisk(); } });
    $("#secSel").addEventListener("change", (e) => { state.sector = e.target.value; refreshRisk(); });
    $("#q").addEventListener("input", (e) => { state.q = e.target.value.trim().toLowerCase(); renderList(); renderStrip(); });
    const tb = $("#list tbody");
    tb.addEventListener("click", (e) => { const tr = e.target.closest("tr[data-id]"); if (tr) select(tr.dataset.id); });
    tb.addEventListener("keydown", (e) => {
      const tr = e.target.closest("tr[data-id]"); if (!tr) return;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(tr.dataset.id, "none"); }
      const nx = e.key === "ArrowDown" ? tr.nextElementSibling : e.key === "ArrowUp" ? tr.previousElementSibling : null;
      if (nx) { e.preventDefault(); nx.focus(); }
    });
    $("#info").addEventListener("click", (e) => { const b = e.target.closest(".pair-link"); if (b) select(b.dataset.id, true); });
    $("#rModelRadios").addEventListener("change", (e) => {
      if (e.target.name !== "rmodel") return;
      applyRiskModel(e.target.value);
      renderRiskModelInfo(); renderRiskControls(); renderRiskKpis(); renderList(); renderStrip(); renderSelected();
      $("#pageSub").textContent = pageSub("risk");
    });

    // 2027년 관리종목 예측
    if (F) {
      const fq = $("#fq");
      fq.addEventListener("input", () => { fc.q = fq.value.trim(); renderFSearch(); });
      fq.addEventListener("keydown", (e) => {
        if (e.key !== "Enter") return;
        const b = $("#fsResults .fs-hit[data-code]");
        if (b) { e.preventDefault(); fSelect(b.dataset.code, { scrollList: true, reveal: true }); }
      });
      $("#fsResults").addEventListener("click", (e) => { const b = e.target.closest(".fs-hit[data-code]"); if (b) fSelect(b.dataset.code, { scrollList: true, reveal: true }); });
      $("#fModelSeg").addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (b) { fc.model = b.dataset.m; refreshF(); } });
      $("#fModelRadios").addEventListener("change", (e) => { if (e.target.name === "fmodel") { fc.model = e.target.value; refreshF(); } });
      const ctb = $("#fCons tbody");
      ctb.addEventListener("click", (e) => { const tr = e.target.closest("tr[data-code]"); if (tr) fSelect(tr.dataset.code, { scrollList: true, reveal: true }); });
      ctb.addEventListener("keydown", (e) => {
        const tr = e.target.closest("tr[data-code]"); if (!tr) return;
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fSelect(tr.dataset.code, { scrollList: true, reveal: true }); }
        const nx = e.key === "ArrowDown" ? tr.nextElementSibling : e.key === "ArrowUp" ? tr.previousElementSibling : null;
        if (nx) { e.preventDefault(); nx.focus(); }
      });
      $("#fFiltSeg").addEventListener("click", (e) => { const b = e.target.closest("button[data-f]"); if (b) { fc.filter = b.dataset.f; refreshF(); } });
      const ftb = $("#fList tbody");
      ftb.addEventListener("click", (e) => { const tr = e.target.closest("tr[data-code]"); if (tr) fSelect(tr.dataset.code); });
      ftb.addEventListener("keydown", (e) => {
        const tr = e.target.closest("tr[data-code]"); if (!tr) return;
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fSelect(tr.dataset.code); }
        const nx = e.key === "ArrowDown" ? tr.nextElementSibling : e.key === "ArrowUp" ? tr.previousElementSibling : null;
        if (nx) { e.preventDefault(); nx.focus(); }
      });
    }

    // 모형 성능 입력 패널
    $("#modelRadios").addEventListener("change", (e) => { if (e.target.name === "model") { state.model = e.target.value; renderPerfAll(); } });
    $("#thrMinus").addEventListener("click", () => setThr(state.thr - 0.05));
    $("#thrPlus").addEventListener("click", () => setThr(state.thr + 0.05));
    $("#thrIn").addEventListener("change", (e) => { const v = parseFloat(e.target.value); if (Number.isFinite(v)) setThr(v); else renderPerfAll(); });
    $("#thrIn").addEventListener("keydown", (e) => { if (e.key === "ArrowUp") { e.preventDefault(); setThr(state.thr + 0.05); } if (e.key === "ArrowDown") { e.preventDefault(); setThr(state.thr - 0.05); } });
    $("#verSel").addEventListener("change", (e) => { state.ver = e.target.value; renderPerfAll(); });
    $("#verList").addEventListener("click", (e) => { const b = e.target.closest("button[data-ver]"); if (b) { state.ver = b.dataset.ver; renderPerfAll(); if (narrowMQ.matches) setNav(false); } });
    $("#perfReset").addEventListener("click", () => { state.model = "logit"; state.ver = D.version_key; state.thr = curV().threshold; renderPerfAll(); });

    // 변수·방법 바로가기
    $("#toc").addEventListener("click", (e) => {
      const a = e.target.closest("a[data-jump]"); if (!a) return;
      e.preventDefault();
      if (narrowMQ.matches) setNav(false);
      document.getElementById(a.dataset.jump).scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    });

    let t; window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(redraw, 120); });
    window.addEventListener("scroll", hideTip, { passive: true });
  }

  async function load() {
    const inl = document.getElementById("data-dashboard");
    if (inl) return JSON.parse(inl.textContent);
    const r = await fetch("data/dashboard.json", { cache: "no-store" });
    if (!r.ok) throw new Error("data/dashboard.json을 불러오지 못했습니다 (" + r.status + ")");
    return r.json();
  }

  // 2027년 예측 자료: 없으면 null (그 탭만 안내문을 띄운다)
  async function loadForecast() {
    const inl = document.getElementById("data-forecast");
    if (inl) return JSON.parse(inl.textContent);
    try {
      const r = await fetch("data/forecast.json", { cache: "no-store" });
      return r.ok ? await r.json() : null;
    } catch (e) { return null; }
  }

  initTheme();
  initNav();
  Promise.all([load(), loadForecast()]).then(([d, fd]) => {
    D = d;
    F = fd;
    if (F) {
      fById = Object.fromEntries(F.companies.map((c) => [c.code, c]));
      fc.sel = [...F.companies].sort((a, b) => a.rank.logit - b.rank.logit)[0].code;
    }
    byId = Object.fromEntries(D.companies.map((c) => [c.id, c]));
    initRiskModels(); applyRiskModel("logit");
    VAR = Object.fromEntries(D.variables.map((v) => [v.key, v]));
    if (!D.versions || !D.versions.length) D.versions = [];
    state.ver = D.version_key;
    state.thr = D.meta.threshold;
    state.sel = D.companies[0].id;
    renderShell(); renderRiskControls(); renderRiskKpis(); renderList(); renderSelected(); renderMethod(); renderPerfAll(); renderForecastAll();
    bind();
    showTab(location.hash.slice(1) || homeTab());
  }).catch((err) => {
    $("#pageSub").textContent = `데이터를 불러오지 못했습니다: ${err.message}. python team/build_dashboard_v2.py를 먼저 실행하세요.`;
    console.error(err);
  });
})();
