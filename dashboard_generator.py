from __future__ import annotations

import datetime as dt
import json
import math
import os
from typing import Any, Dict, List, Optional

from ledger import TradingLedger

TW_TZ = dt.timezone(dt.timedelta(hours=8))

CLOUDFLARE_HEADERS = """/data.json
  Cache-Control: no-store, no-cache, must-revalidate, max-age=0
  Pragma: no-cache

/index.html
  Cache-Control: no-cache, must-revalidate, max-age=0
"""

HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#0f172a">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="AI台股模擬">
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%230f172a'/%3E%3Cpath d='M12 44 L26 30 L36 38 L52 18' stroke='%23ef4444' stroke-width='5' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3Ccircle cx='52' cy='18' r='4' fill='%23ef4444'/%3E%3C/svg%3E">
  <link rel="apple-touch-icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 180 180'%3E%3Crect width='180' height='180' rx='36' fill='%230f172a'/%3E%3Cpath d='M32 126 L74 84 L102 106 L146 52' stroke='%23ef4444' stroke-width='14' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3Ccircle cx='146' cy='52' r='11' fill='%23ef4444'/%3E%3C/svg%3E">
  <title>台股 AI 模擬交易帳本</title>
  <style>
    :root {
      --bg: #f1f5f9;
      --surface: #ffffff;
      --surface-2: #f8fafc;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --accent: #2563eb;
      --up: #dc2626;      /* 台股習慣：紅漲／獲利／買進 */
      --up-bg: #fef2f2;
      --down: #16a34a;    /* 台股習慣：綠跌／虧損／賣出 */
      --down-bg: #f0fdf4;
      --warn: #d97706;
      --warn-bg: #fffbeb;
      --shadow: 0 1px 3px rgba(15, 23, 42, .08);
    }
    html[data-theme="dark"] {
      --bg: #0b1120;
      --surface: #131c31;
      --surface-2: #1a2642;
      --border: #253455;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #60a5fa;
      --up: #f87171;
      --up-bg: rgba(239, 68, 68, .15);
      --down: #4ade80;
      --down-bg: rgba(34, 197, 94, .15);
      --warn: #fbbf24;
      --warn-bg: rgba(245, 158, 11, .15);
      --shadow: 0 2px 6px rgba(0, 0, 0, .35);
    }
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif;
      font-size: 14px;
      line-height: 1.45;
      padding-bottom: calc(78px + env(safe-area-inset-bottom));
    }
    .wrap { max-width: 720px; margin: 0 auto; padding: 12px 12px 24px; }
    .topbar {
      display: flex; align-items: center; justify-content: space-between;
      gap: 10px; margin-bottom: 12px;
    }
    .title-group h1 { margin: 0; font-size: 18px; letter-spacing: .2px; }
    .title-group .sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
    .icon-btns { display: flex; gap: 6px; }
    .icon-btn {
      border: 1px solid var(--border); background: var(--surface); color: var(--text);
      border-radius: 10px; height: 36px; min-width: 36px; padding: 0 10px;
      font-size: 13px; cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
      box-shadow: var(--shadow);
    }
    .banner {
      background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--accent);
      border-radius: 12px; padding: 10px 12px; margin-bottom: 12px; font-size: 12px; color: var(--muted);
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px;
    }
    .badge {
      display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
      letter-spacing: .2px; white-space: nowrap;
    }
    .badge-pass { background: var(--down-bg); color: var(--down); }
    .badge-fail { background: var(--up-bg); color: var(--up); }
    .badge-buy { background: var(--up-bg); color: var(--up); }
    .badge-sell { background: var(--down-bg); color: var(--down); }
    .badge-hold { background: var(--surface-2); color: var(--muted); border: 1px solid var(--border); }
    .badge-warn { background: var(--warn-bg); color: var(--warn); }
    .card {
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 14px; margin-bottom: 12px; box-shadow: var(--shadow);
    }
    .card-title {
      font-size: 14px; font-weight: 700; margin: 0 0 10px;
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
    }
    .hero-val { font-size: 28px; font-weight: 800; letter-spacing: -.5px; font-variant-numeric: tabular-nums; }
    .hero-sub-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin-top: 4px; font-variant-numeric: tabular-nums; }
    .up { color: var(--up); }
    .down { color: var(--down); }
    .muted { color: var(--muted); }
    .kpi-grid {
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 12px;
    }
    .kpi {
      background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 9px 10px;
    }
    .kpi .k { font-size: 11px; color: var(--muted); }
    .kpi .v { font-size: 15px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
    .progress-wrap { margin-top: 12px; }
    .progress-label { display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); margin-bottom: 4px; }
    .progress-track { height: 7px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); overflow: hidden; }
    .progress-fill { height: 100%; border-radius: 999px; background: var(--accent); transition: width .3s ease; }
    .seg {
      display: inline-flex; background: var(--surface-2); border: 1px solid var(--border);
      border-radius: 9px; padding: 2px; gap: 2px;
    }
    .seg button {
      border: none; background: transparent; color: var(--muted); font-size: 12px; font-weight: 600;
      padding: 5px 10px; border-radius: 7px; cursor: pointer;
    }
    .seg button.active { background: var(--surface); color: var(--text); box-shadow: var(--shadow); }
    .chart-readout {
      min-height: 20px; font-size: 12px; color: var(--muted); margin-bottom: 6px;
      display: flex; flex-wrap: wrap; gap: 10px; font-variant-numeric: tabular-nums;
    }
    .chart-box { width: 100%; height: 185px; position: relative; touch-action: pan-y; }
    .chart-box svg { width: 100%; height: 100%; display: block; }
    .list-item {
      background: var(--surface-2); border: 1px solid var(--border); border-radius: 11px;
      padding: 11px 12px; margin-bottom: 8px;
    }
    .list-item:last-child { margin-bottom: 0; }
    .row-between { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .stock-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .sym { font-weight: 800; font-size: 15px; font-variant-numeric: tabular-nums; }
    .name { font-weight: 600; font-size: 14px; }
    .amount-big { font-size: 16px; font-weight: 800; font-variant-numeric: tabular-nums; }
    .meta-grid {
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 12px;
      margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--border); font-size: 12px;
      font-variant-numeric: tabular-nums;
    }
    .meta-grid div { display: flex; justify-content: space-between; gap: 6px; }
    .meta-grid .mk { color: var(--muted); }
    .reason { margin-top: 7px; font-size: 12px; color: var(--muted); word-break: break-word; }
    .factor-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 12px; margin-top: 8px; font-size: 11px; }
    .fbar { height: 5px; background: var(--surface); border-radius: 99px; overflow: hidden; margin-top: 2px; border: 1px solid var(--border); }
    .fbar > div { height: 100%; background: var(--accent); border-radius: 99px; }
    .controls { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; align-items: center; }
    .input, .select {
      flex: 1 1 140px; height: 36px; border: 1px solid var(--border); border-radius: 9px;
      background: var(--surface-2); color: var(--text); padding: 0 10px; font-size: 13px;
    }
    .summary-strip {
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px;
    }
    .summary-strip .kpi { padding: 7px 9px; }
    .summary-strip .kpi .v { font-size: 13px; }
    .empty { text-align: center; padding: 26px 12px; color: var(--muted); font-size: 13px; }
    .tab-panel { display: none; }
    .tab-panel.active { display: block; }
    .bottom-nav {
      position: fixed; left: 0; right: 0; bottom: 0; z-index: 50;
      background: var(--surface); border-top: 1px solid var(--border);
      display: flex; justify-content: space-around; align-items: center;
      padding: 6px 4px calc(6px + env(safe-area-inset-bottom));
      box-shadow: 0 -2px 10px rgba(0, 0, 0, .06);
    }
    .nav-btn {
      flex: 1; border: none; background: transparent; color: var(--muted);
      padding: 5px 2px; display: flex; flex-direction: column; align-items: center; gap: 2px;
      font-size: 11px; font-weight: 600; cursor: pointer;
    }
    .nav-btn .ico { font-size: 18px; line-height: 1.1; }
    .nav-btn.active { color: var(--accent); }
    @media (min-width: 640px) {
      .kpi-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      .summary-strip { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div class="title-group">
        <h1>台股 AI 模擬交易帳本</h1>
        <div class="sub" id="subtitle">讀取資料中…</div>
      </div>
      <div class="icon-btns">
        <button class="icon-btn" id="refreshBtn" title="重新整理最新數據">↻ 更新</button>
        <button class="icon-btn" id="themeBtn" title="切換深色／淺色模式">🌙</button>
      </div>
    </div>

    <div class="banner">
      <span id="disclaimerText">僅供模擬驗證與做帳測試（假設本金 100 萬台幣，非真實資金下單或投資建議）</span>
      <span class="badge badge-pass" id="auditBadge">稽核中</span>
    </div>

    <!-- Tab 1: 總覽 -->
    <section class="tab-panel active" id="tab-overview">
      <div class="card" id="heroCard"></div>

      <div class="card">
        <div class="card-title">
          <span>績效曲線</span>
          <div class="seg">
            <button type="button" class="active" data-chart="equity">資產淨值</button>
            <button type="button" data-chart="drawdown">回撤 %</button>
          </div>
        </div>
        <div class="chart-readout" id="chartReadout"></div>
        <div class="chart-box" id="chartBox"></div>
      </div>

      <div class="card">
        <div class="card-title">
          <span id="latestTradesTitle">最新交易日 AI 買賣</span>
          <button class="icon-btn" style="height:28px;font-size:12px;" data-jump="trades">看全部明細 →</button>
        </div>
        <div id="latestTradesBox"></div>
      </div>

      <div class="card">
        <div class="card-title">
          <span>目前持股明細</span>
          <span class="muted" style="font-size:12px;" id="posCountLabel">0 檔</span>
        </div>
        <div id="positionsBox"></div>
      </div>
    </section>

    <!-- Tab 2: 交易明細 -->
    <section class="tab-panel" id="tab-trades">
      <div class="card">
        <div class="card-title">
          <span>買賣成交與詳細金額</span>
          <span class="muted" style="font-size:12px;" id="tradeTotalBadge">0 筆</span>
        </div>
        <div class="controls">
          <div class="seg" id="tradeFilterSeg">
            <button type="button" class="active" data-action="ALL">全部</button>
            <button type="button" data-action="BUY">買進</button>
            <button type="button" data-action="SELL">賣出</button>
          </div>
          <input class="input" id="tradeSearch" type="search" placeholder="搜尋代碼、股名、日期或理由">
        </div>
        <div class="summary-strip" id="tradeSummaryStrip"></div>
        <div id="tradesListBox"></div>
      </div>
    </section>

    <!-- Tab 3: AI 推薦 -->
    <section class="tab-panel" id="tab-ai">
      <div class="card">
        <div class="card-title">
          <span>每日 AI 選股評分排行</span>
        </div>
        <div class="controls">
          <select class="select" id="aiDateSelect"></select>
        </div>
        <div id="aiListBox"></div>
      </div>
    </section>

    <!-- Tab 4: 風控與帳務 -->
    <section class="tab-panel" id="tab-risk">
      <div class="card" id="auditDetailCard"></div>
      <div class="card">
        <div class="card-title">
          <span>T+2 交割款明細</span>
          <span class="muted" style="font-size:12px;" id="settleCountLabel"></span>
        </div>
        <div id="settlementsBox"></div>
      </div>
      <div class="card">
        <div class="card-title">
          <span>風控攔截與出場事件</span>
          <span class="muted" style="font-size:12px;" id="riskCountLabel"></span>
        </div>
        <div id="riskEventsBox"></div>
      </div>
      <div class="card">
        <div class="card-title"><span>雲端／LINE 推播紀錄</span></div>
        <div id="notifyLogsBox"></div>
      </div>
    </section>
  </div>

  <nav class="bottom-nav">
    <button class="nav-btn active" data-tab="overview"><span class="ico">📊</span><span>總覽</span></button>
    <button class="nav-btn" data-tab="trades"><span class="ico">🧾</span><span>交易明細</span></button>
    <button class="nav-btn" data-tab="ai"><span class="ico">🤖</span><span>AI推薦</span></button>
    <button class="nav-btn" data-tab="risk"><span class="ico">🛡️</span><span>風控帳務</span></button>
  </nav>

  <!--__EMBEDDED_DATA__-->
  <script>
    (function () {
      const state = { data: null, chartMode: "equity", tradeAction: "ALL", tradeQuery: "", aiDate: "" };

      const savedTheme = localStorage.getItem("tw_dash_theme");
      if (savedTheme === "dark" || (!savedTheme && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches)) {
        document.documentElement.setAttribute("data-theme", "dark");
      }
      function updateThemeBtn() {
        document.getElementById("themeBtn").textContent =
          document.documentElement.getAttribute("data-theme") === "dark" ? "☀️" : "🌙";
      }
      updateThemeBtn();
      document.getElementById("themeBtn").addEventListener("click", () => {
        const isDark = document.documentElement.getAttribute("data-theme") === "dark";
        document.documentElement.setAttribute("data-theme", isDark ? "light" : "dark");
        localStorage.setItem("tw_dash_theme", isDark ? "light" : "dark");
        updateThemeBtn();
        if (state.data) renderChart();
      });

      function esc(str) {
        return String(str == null ? "" : str)
          .replace(/&/g, "&amp;").replace(/</g, "&lt;")
          .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
      }
      function fmtInt(n) {
        const v = Math.round(Number(n) || 0);
        return v.toLocaleString("zh-TW");
      }
      function fmtSigned(n) {
        const v = Math.round(Number(n) || 0);
        return (v > 0 ? "+" : "") + v.toLocaleString("zh-TW");
      }
      function fmtPct(n, d = 2) {
        const v = Number(n) || 0;
        return (v > 0 ? "+" : "") + v.toFixed(d) + "%";
      }
      function fmtPrice(n) {
        return (Number(n) || 0).toLocaleString("zh-TW", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      }
      function clsPnL(n) {
        const v = Number(n) || 0;
        if (v > 0.0001) return "up";
        if (v < -0.0001) return "down";
        return "muted";
      }

      function switchTab(tab) {
        document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
        document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
        const panel = document.getElementById("tab-" + tab);
        if (panel) panel.classList.add("active");
        const btn = document.querySelector(`.nav-btn[data-tab="${tab}"]`);
        if (btn) btn.classList.add("active");
        window.scrollTo({ top: 0, behavior: "instant" });
        if (tab === "overview" && state.data) renderChart();
      }
      document.querySelectorAll(".nav-btn").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.tab)));
      document.querySelectorAll("[data-jump]").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.jump)));

      document.querySelectorAll("[data-chart]").forEach(btn => {
        btn.addEventListener("click", () => {
          state.chartMode = btn.dataset.chart;
          document.querySelectorAll("[data-chart]").forEach(x => x.classList.toggle("active", x === btn));
          renderChart();
        });
      });

      document.querySelectorAll("#tradeFilterSeg button").forEach(btn => {
        btn.addEventListener("click", () => {
          state.tradeAction = btn.dataset.action;
          document.querySelectorAll("#tradeFilterSeg button").forEach(x => x.classList.toggle("active", x === btn));
          renderTrades();
        });
      });
      document.getElementById("tradeSearch").addEventListener("input", (e) => {
        state.tradeQuery = e.target.value.trim().toLowerCase();
        renderTrades();
      });
      document.getElementById("aiDateSelect").addEventListener("change", (e) => {
        state.aiDate = e.target.value;
        renderAI();
      });

      function renderTradeCard(t) {
        const isBuy = t.action === "BUY";
        const badgeCls = isBuy ? "badge-buy" : "badge-sell";
        const actLabel = isBuy ? "買進" : "賣出";
        const cashAmt = Number(t.net_cash_flow) || 0;
        const cashTitle = isBuy ? "實際支出" : "實際入帳";
        const pnlRow = !isBuy
          ? `<div><span class="mk">已實現損益</span><strong class="${clsPnL(t.realized_pnl)}">${fmtSigned(t.realized_pnl)} 元</strong></div>`
          : `<div><span class="mk">AI 評分</span><strong>${t.ai_score != null ? Number(t.ai_score).toFixed(1) + " 分" : "—"}</strong></div>`;
        return `
          <div class="list-item">
            <div class="row-between">
              <div class="stock-head">
                <span class="badge ${badgeCls}">${actLabel}</span>
                <span class="sym">${esc(t.symbol)}</span>
                <span class="name">${esc(t.name)}</span>
              </div>
              <div style="text-align:right;">
                <div class="amount-big">NT$ ${fmtInt(t.gross_amount)}</div>
                <div style="font-size:11px;" class="muted">成交金額（含滑價價×股數）</div>
              </div>
            </div>
            <div class="meta-grid">
              <div><span class="mk">交易日期</span><span>${esc(t.trade_date)}</span></div>
              <div><span class="mk">T+2 交割</span><span>${esc(t.settle_date)}</span></div>
              <div><span class="mk">股數</span><span>${fmtInt(t.qty)} 股</span></div>
              <div><span class="mk">成交價</span><span>${fmtPrice(t.fill_price)} 元</span></div>
              <div><span class="mk">手續費 / 證交稅</span><span>${fmtInt(t.fee)} / ${fmtInt(t.tax)} 元</span></div>
              <div><span class="mk">滑價成本</span><span>${fmtInt(t.slippage_cost)} 元</span></div>
              <div><span class="mk">${cashTitle}</span><strong class="${isBuy ? '' : clsPnL(cashAmt)}">${fmtSigned(cashAmt)} 元</strong></div>
              ${pnlRow}
            </div>
            ${t.reason ? `<div class="reason">理由：${esc(t.reason)}</div>` : ""}
          </div>
        `;
      }

      function renderHero() {
        const s = state.data.summary;
        const badge = document.getElementById("auditBadge");
        badge.textContent = s.audit_passed ? "帳本稽核 PASS" : "帳本稽核 FAIL";
        badge.className = "badge " + (s.audit_passed ? "badge-pass" : "badge-fail");

        const dateStr = s.latest_date ? `最新結算日 ${s.latest_date}` : "尚未執行首次結算";
        document.getElementById("subtitle").textContent = `${dateStr} ｜ 更新 ${s.updated_at_tw}`;
        document.getElementById("disclaimerText").textContent =
          `${s.mode_label}｜假設本金 ${fmtInt(s.initial_cash)} 元測試（非真實資金與投資建議）`;

        const rollPct = s.rolling_30d_pct;
        const targetBar = rollPct != null ? Math.max(0, Math.min(100, (rollPct / s.target_max_pct) * 100)) : 0;
        const rollText = rollPct != null ? fmtPct(rollPct) : "累積天數未滿 21 交易日";

        document.getElementById("heroCard").innerHTML = `
          <div class="row-between">
            <span class="muted" style="font-size:12px;">總資產估值（台幣模擬資金）</span>
            <span class="badge ${s.mode_label.includes('離線') ? 'badge-warn' : 'badge-hold'}">${esc(s.mode_label)}</span>
          </div>
          <div class="hero-val">NT$ ${fmtInt(s.total_equity)}</div>
          <div class="hero-sub-row">
            <span class="${clsPnL(s.total_pnl_twd)}" style="font-weight:700;">累計 ${fmtSigned(s.total_pnl_twd)} 元（${fmtPct(s.cum_return_pct)}）</span>
            <span class="${clsPnL(s.daily_pnl_twd)}" style="font-size:13px;">今日 ${fmtSigned(s.daily_pnl_twd)}（${fmtPct(s.daily_return_pct)}）</span>
          </div>
          <div class="kpi-grid">
            <div class="kpi"><div class="k">可用現金</div><div class="v">${fmtInt(s.cash)}</div></div>
            <div class="kpi"><div class="k">持股總市值</div><div class="v">${fmtInt(s.market_value)}</div></div>
            <div class="kpi"><div class="k">目前回撤 / 最大</div><div class="v ${s.drawdown_pct < -0.01 ? 'down' : ''}">${s.drawdown_pct.toFixed(2)}% / -${s.max_drawdown_pct.toFixed(2)}%</div></div>
            <div class="kpi"><div class="k">總摩擦成本</div><div class="v">${fmtInt(s.total_friction_cost)}</div></div>
            <div class="kpi"><div class="k">已實現損益</div><div class="v ${clsPnL(s.realized_pnl_total)}">${fmtSigned(s.realized_pnl_total)}</div></div>
            <div class="kpi"><div class="k">未實現損益</div><div class="v ${clsPnL(s.unrealized_pnl_total)}">${fmtSigned(s.unrealized_pnl_total)}</div></div>
            <div class="kpi"><div class="k">買進總金額 (${s.buy_count}筆)</div><div class="v">${fmtInt(s.total_buy_amount)}</div></div>
            <div class="kpi"><div class="k">賣出總金額 (${s.sell_count}筆)</div><div class="v">${fmtInt(s.total_sell_amount)}</div></div>
          </div>
          <div class="progress-wrap">
            <div class="progress-label">
              <span>近 21 交易日（約30日曆日）觀察標尺</span>
              <span><strong>${rollText}</strong>（對照 ${s.target_min_pct}%～${s.target_max_pct}%）</span>
            </div>
            <div class="progress-track"><div class="progress-fill" style="width:${targetBar}%;"></div></div>
          </div>
          ${!s.has_data ? `<div class="reason" style="margin-top:10px;color:var(--warn);">提示：目前為初始 100 萬空帳本。上傳 GitHub 後，請至 Actions 分頁點 <strong>Run workflow</strong> 手動觸發首次盤後結算，完成後這個固定連結就會顯示最新數據。</div>` : ""}
        `;
      }

      function renderChart() {
        const series = state.data.daily_equity || [];
        const box = document.getElementById("chartBox");
        const readout = document.getElementById("chartReadout");
        if (series.length === 0) {
          readout.innerHTML = "";
          box.innerHTML = `<div class="empty">尚未累積每日淨值快照</div>`;
          return;
        }
        const W = 680, H = 185, padL = 56, padR = 14, padT = 14, padB = 26;
        const isEq = state.chartMode === "equity";
        const vals = series.map(p => isEq ? Number(p.total_equity) : Number(p.drawdown_pct));
        const initCash = Number(state.data.summary.initial_cash);
        let minV = Math.min(...vals, isEq ? initCash : 0);
        let maxV = Math.max(...vals, isEq ? initCash : 0);
        if (Math.abs(maxV - minV) < 1e-6) {
          minV -= isEq ? initCash * 0.02 : 2;
          maxV += isEq ? initCash * 0.02 : 1;
        } else {
          const pad = (maxV - minV) * 0.12;
          minV -= pad;
          maxV += isEq ? pad : Math.min(0.2, pad);
        }
        const xAt = i => series.length === 1 ? (padL + W - padR) / 2 : padL + (i / (series.length - 1)) * (W - padL - padR);
        const yAt = v => padT + ((maxV - v) / (maxV - minV)) * (H - padT - padB);

        const pts = vals.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
        const area = `M ${xAt(0).toFixed(1)},${yAt(minV).toFixed(1)} L ${pts.replace(/ /g, " L ")} L ${xAt(series.length - 1).toFixed(1)},${yAt(minV).toFixed(1)} Z`;
        const styles = getComputedStyle(document.documentElement);
        const lastRet = Number(series[series.length - 1].cum_return_pct);
        const strokeColor = isEq
          ? (lastRet >= 0 ? styles.getPropertyValue("--up").trim() : styles.getPropertyValue("--down").trim())
          : styles.getPropertyValue("--down").trim();
        const muted = styles.getPropertyValue("--muted").trim();
        const border = styles.getPropertyValue("--border").trim();

        const baseVal = isEq ? initCash : 0;
        const baseY = yAt(baseVal).toFixed(1);
        const ticks = [maxV, (maxV + minV) / 2, minV];
        const yLabels = ticks.map(v => {
          const lbl = isEq ? (v / 10000).toFixed(1) + "萬" : v.toFixed(1) + "%";
          return `<line x1="${padL}" y1="${yAt(v).toFixed(1)}" x2="${W - padR}" y2="${yAt(v).toFixed(1)}" stroke="${border}" stroke-width="1" stroke-dasharray="2,3"/>`
            + `<text x="${padL - 6}" y="${(yAt(v) + 4).toFixed(1)}" fill="${muted}" font-size="10" text-anchor="end">${lbl}</text>`;
        }).join("");

        const xStart = series[0].date.slice(5);
        const xEnd = series[series.length - 1].date.slice(5);

        box.innerHTML = `
          <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" id="eqSvg">
            ${yLabels}
            <line x1="${padL}" y1="${baseY}" x2="${W - padR}" y2="${baseY}" stroke="${muted}" stroke-width="1.2" stroke-dasharray="4,4"/>
            ${series.length > 1 ? `<path d="${area}" fill="${strokeColor}" fill-opacity="0.12"/>` : ""}
            ${series.length > 1 ? `<polyline points="${pts}" fill="none" stroke="${strokeColor}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
            <circle cx="${xAt(series.length - 1).toFixed(1)}" cy="${yAt(vals[vals.length - 1]).toFixed(1)}" r="4" fill="${strokeColor}"/>
            <text x="${padL}" y="${H - 6}" fill="${muted}" font-size="10">${xStart}</text>
            <text x="${W - padR}" y="${H - 6}" fill="${muted}" font-size="10" text-anchor="end">${xEnd}</text>
            <line id="hoverLine" x1="0" y1="${padT}" x2="0" y2="${H - padB}" stroke="${muted}" stroke-width="1" stroke-dasharray="3,2" visibility="hidden"/>
            <circle id="hoverDot" cx="0" cy="0" r="4.5" fill="${strokeColor}" stroke="#fff" stroke-width="1.5" visibility="hidden"/>
          </svg>
        `;

        function showPoint(idx) {
          const p = series[idx];
          readout.innerHTML = `
            <strong>${esc(p.date)}</strong>
            <span>資產 <strong>${fmtInt(p.total_equity)}</strong></span>
            <span class="${clsPnL(p.cum_return_pct)}">累計 ${fmtPct(p.cum_return_pct)}</span>
            <span class="${p.drawdown_pct < -0.01 ? 'down' : 'muted'}">回撤 ${Number(p.drawdown_pct).toFixed(2)}%</span>
          `;
        }
        showPoint(series.length - 1);

        const svg = document.getElementById("eqSvg");
        const hoverLine = document.getElementById("hoverLine");
        const hoverDot = document.getElementById("hoverDot");
        function onMove(clientX) {
          const rect = svg.getBoundingClientRect();
          const relX = (clientX - rect.left) / rect.width * W;
          let best = 0, bestD = Infinity;
          for (let i = 0; i < series.length; i++) {
            const d = Math.abs(xAt(i) - relX);
            if (d < bestD) { bestD = d; best = i; }
          }
          const cx = xAt(best), cy = yAt(vals[best]);
          hoverLine.setAttribute("x1", cx); hoverLine.setAttribute("x2", cx);
          hoverLine.setAttribute("visibility", "visible");
          hoverDot.setAttribute("cx", cx); hoverDot.setAttribute("cy", cy);
          hoverDot.setAttribute("visibility", "visible");
          showPoint(best);
        }
        svg.addEventListener("mousemove", e => onMove(e.clientX));
        svg.addEventListener("touchstart", e => { if (e.touches[0]) onMove(e.touches[0].clientX); }, { passive: true });
        svg.addEventListener("touchmove", e => { if (e.touches[0]) onMove(e.touches[0].clientX); }, { passive: true });
      }

      function renderLatestTradesAndPositions() {
        const s = state.data.summary;
        const latestDate = s.latest_date;
        const allTrades = state.data.trades || [];
        const latestTrades = latestDate ? allTrades.filter(t => t.trade_date === latestDate) : [];
        document.getElementById("latestTradesTitle").textContent =
          latestDate ? `${latestDate} AI 買賣（${latestTrades.length} 筆）` : "最新交易日 AI 買賣";
        const lbox = document.getElementById("latestTradesBox");
        if (latestTrades.length === 0) {
          const lastFew = allTrades.slice(0, 3);
          if (lastFew.length === 0) {
            lbox.innerHTML = `<div class="empty">目前尚無成交紀錄</div>`;
          } else {
            lbox.innerHTML = `<div class="muted" style="font-size:12px;margin-bottom:8px;">最新結算日無新成交，以下為最近 ${lastFew.length} 筆紀錄：</div>`
              + lastFew.map(renderTradeCard).join("");
          }
        } else {
          lbox.innerHTML = latestTrades.map(renderTradeCard).join("");
        }

        const pos = state.data.positions || [];
        document.getElementById("posCountLabel").textContent = `${pos.length} 檔`;
        const pbox = document.getElementById("positionsBox");
        if (pos.length === 0) {
          pbox.innerHTML = `<div class="empty">目前空手觀望（100% 現金）</div>`;
        } else {
          pbox.innerHTML = pos.map(p => `
            <div class="list-item">
              <div class="row-between">
                <div class="stock-head">
                  <span class="sym">${esc(p.symbol)}</span>
                  <span class="name">${esc(p.name)}</span>
                  <span class="badge badge-hold">${p.weight_pct.toFixed(1)}%</span>
                </div>
                <div style="text-align:right;">
                  <div class="amount-big ${clsPnL(p.unrealized_pnl)}">${fmtSigned(p.unrealized_pnl)} 元</div>
                  <div style="font-size:12px;" class="${clsPnL(p.unrealized_pct)}">${fmtPct(p.unrealized_pct)}</div>
                </div>
              </div>
              <div class="meta-grid">
                <div><span class="mk">持有股數</span><span>${fmtInt(p.qty)} 股</span></div>
                <div><span class="mk">買進總成本</span><span>${fmtInt(p.total_cost)} 元</span></div>
                <div><span class="mk">含費均價</span><span>${fmtPrice(p.avg_cost)} 元</span></div>
                <div><span class="mk">最新市價</span><span>${fmtPrice(p.current_price)} 元</span></div>
                <div><span class="mk">目前市值</span><span>${fmtInt(p.market_value)} 元</span></div>
                <div><span class="mk">波段高點</span><span>${fmtPrice(p.highest_price)} 元</span></div>
              </div>
            </div>
          `).join("");
        }
      }

      function renderTrades() {
        const all = state.data.trades || [];
        const q = state.tradeQuery;
        const filtered = all.filter(t => {
          if (state.tradeAction !== "ALL" && t.action !== state.tradeAction) return false;
          if (!q) return true;
          const hay = `${t.trade_date} ${t.symbol} ${t.name} ${t.action} ${t.reason || ""}`.toLowerCase();
          return hay.includes(q);
        });
        document.getElementById("tradeTotalBadge").textContent = `${filtered.length} / ${all.length} 筆`;
        let buyAmt = 0, sellAmt = 0, feesTax = 0, realized = 0;
        filtered.forEach(t => {
          if (t.action === "BUY") buyAmt += Number(t.gross_amount) || 0;
          else { sellAmt += Number(t.gross_amount) || 0; realized += Number(t.realized_pnl) || 0; }
          feesTax += (Number(t.fee) || 0) + (Number(t.tax) || 0);
        });
        document.getElementById("tradeSummaryStrip").innerHTML = `
          <div class="kpi"><div class="k">買進成交額</div><div class="v">${fmtInt(buyAmt)}</div></div>
          <div class="kpi"><div class="k">賣出成交額</div><div class="v">${fmtInt(sellAmt)}</div></div>
          <div class="kpi"><div class="k">手續費＋證交稅</div><div class="v">${fmtInt(feesTax)}</div></div>
          <div class="kpi"><div class="k">已實現損益合計</div><div class="v ${clsPnL(realized)}">${fmtSigned(realized)}</div></div>
        `;
        const box = document.getElementById("tradesListBox");
        box.innerHTML = filtered.length ? filtered.map(renderTradeCard).join("") : `<div class="empty">找不到符合條件的交易紀錄</div>`;
      }

      function renderAI() {
        const dates = state.data.ai_dates || [];
        const sel = document.getElementById("aiDateSelect");
        if (!dates.length) {
          sel.innerHTML = `<option value="">尚無 AI 評分紀錄</option>`;
          document.getElementById("aiListBox").innerHTML = `<div class="empty">執行盤後結算後會在此顯示每日 AI 評分排行</div>`;
          return;
        }
        if (!state.aiDate || !dates.includes(state.aiDate)) state.aiDate = dates[0];
        sel.innerHTML = dates.map(d => `<option value="${esc(d)}" ${d === state.aiDate ? "selected" : ""}>${esc(d)}</option>`).join("");
        const rows = (state.data.ai_by_date && state.data.ai_by_date[state.aiDate]) || [];
        document.getElementById("aiListBox").innerHTML = rows.map((r, i) => {
          const bCls = r.suggested_action === "BUY" ? "badge-buy" : (r.suggested_action === "SELL" ? "badge-sell" : "badge-hold");
          const actZh = r.suggested_action === "BUY" ? "建議買進" : (r.suggested_action === "SELL" ? "建議賣出" : "觀望");
          return `
            <div class="list-item">
              <div class="row-between">
                <div class="stock-head">
                  <span class="muted" style="font-weight:700;">#${i + 1}</span>
                  <span class="sym">${esc(r.symbol)}</span>
                  <span class="name">${esc(r.name)}</span>
                  <span class="badge ${bCls}">${actZh}</span>
                </div>
                <div class="amount-big">${Number(r.score).toFixed(1)} <span style="font-size:12px;" class="muted">分</span></div>
              </div>
              <div class="factor-grid">
                <div>趨勢 ${Number(r.trend_score).toFixed(0)}<div class="fbar"><div style="width:${Math.min(100, Number(r.trend_score))}%"></div></div></div>
                <div>動能 ${Number(r.momentum_score).toFixed(0)}<div class="fbar"><div style="width:${Math.min(100, Number(r.momentum_score))}%"></div></div></div>
                <div>量能 ${Number(r.volume_score).toFixed(0)}<div class="fbar"><div style="width:${Math.min(100, Number(r.volume_score))}%"></div></div></div>
                <div>風控 ${Number(r.risk_adj_score).toFixed(0)}<div class="fbar"><div style="width:${Math.min(100, Number(r.risk_adj_score))}%"></div></div></div>
              </div>
              <div class="reason">${esc(r.reason)}</div>
            </div>
          `;
        }).join("");
      }

      function renderRiskAndLedger() {
        const s = state.data.summary;
        const a = state.data.audit;
        document.getElementById("auditDetailCard").innerHTML = `
          <div class="card-title">
            <span>做帳資金守恆稽核</span>
            <span class="badge ${a.passed ? 'badge-pass' : 'badge-fail'}">${a.passed ? 'PASS 完全守恆' : 'FAIL 異常'}</span>
          </div>
          <div class="meta-grid" style="margin-top:0;padding-top:0;border-top:none;">
            <div><span class="mk">初始本金</span><span>${fmtInt(a.initial_cash)} 元</span></div>
            <div><span class="mk">帳面現金</span><span>${fmtInt(a.cash_balance)} 元</span></div>
            <div><span class="mk">現金稽核差</span><span>${Number(a.cash_diff).toFixed(4)} 元</span></div>
            <div><span class="mk">權益稽核差</span><span>${Number(a.equity_diff).toFixed(4)} 元</span></div>
            <div><span class="mk">累計手續費</span><span>${fmtInt(a.total_fees)} 元</span></div>
            <div><span class="mk">累計證交稅</span><span>${fmtInt(a.total_taxes)} 元</span></div>
            <div><span class="mk">累計滑價</span><span>${fmtInt(a.total_slippage)} 元</span></div>
            <div><span class="mk">賣出勝率</span><span>${s.sell_count ? s.win_rate_pct.toFixed(1) + '%' : '—'}</span></div>
          </div>
        `;

        const setts = state.data.settlements || [];
        document.getElementById("settleCountLabel").textContent = `待交割應付 ${fmtInt(s.pending_buy_cash)} / 應收 ${fmtInt(s.pending_sell_cash)}`;
        document.getElementById("settlementsBox").innerHTML = setts.length ? setts.slice(0, 30).map(x => `
          <div class="list-item">
            <div class="row-between">
              <div>
                <span class="badge ${x.direction === 'OUT' ? 'badge-buy' : 'badge-sell'}">${x.direction === 'OUT' ? '應付交割' : '應收交割'}</span>
                <strong style="margin-left:6px;">${fmtInt(x.amount)} 元</strong>
              </div>
              <span class="badge ${x.settled ? 'badge-pass' : 'badge-warn'}">${x.settled ? '已交割' : '待交割'}</span>
            </div>
            <div class="reason">交割日：${esc(x.settle_date)}｜關聯單號 #${x.trade_id}</div>
          </div>
        `).join("") : `<div class="empty">尚無交割明細</div>`;

        const risks = state.data.risk_events || [];
        document.getElementById("riskCountLabel").textContent = `${risks.length} 筆`;
        document.getElementById("riskEventsBox").innerHTML = risks.length ? risks.slice(0, 50).map(r => `
          <div class="list-item">
            <div class="row-between">
              <div class="stock-head">
                <span class="badge ${r.severity === 'CRITICAL' || r.severity === 'HIGH' ? 'badge-fail' : 'badge-warn'}">${esc(r.rule)}</span>
                <span class="sym" style="font-size:13px;">${esc(r.symbol)}</span>
              </div>
              <span class="muted" style="font-size:11px;">${esc(r.date)}</span>
            </div>
            <div class="reason">${esc(r.detail)}</div>
          </div>
        `).join("") : `<div class="empty">尚無風控事件紀錄</div>`;

        const logs = state.data.notification_logs || [];
        document.getElementById("notifyLogsBox").innerHTML = logs.length ? logs.slice(0, 20).map(l => `
          <div class="list-item">
            <div class="row-between">
              <div>
                <span class="badge ${l.status === 'SENT' ? 'badge-pass' : (l.status === 'FAILED' ? 'badge-fail' : 'badge-hold')}">${esc(l.status)}</span>
                <span style="margin-left:6px;font-size:12px;">${esc(l.channel.toUpperCase())} / ${esc(l.event_type)}</span>
              </div>
              <span class="muted" style="font-size:11px;">${esc(l.ref_date)}</span>
            </div>
            <div class="reason">${esc(l.error_detail || l.created_at)}</div>
          </div>
        `).join("") : `<div class="empty">尚無推播紀錄</div>`;
      }

      function renderAll() {
        renderHero();
        renderChart();
        renderLatestTradesAndPositions();
        renderTrades();
        renderAI();
        renderRiskAndLedger();
      }

      async function loadData() {
        if (window.__EMBEDDED_DATA__) {
          state.data = window.__EMBEDDED_DATA__;
          renderAll();
          return;
        }
        try {
          const resp = await fetch("./data.json?t=" + Date.now(), { cache: "no-store" });
          if (!resp.ok) throw new Error("HTTP " + resp.status);
          state.data = await resp.json();
          renderAll();
        } catch (err) {
          document.getElementById("subtitle").textContent = "無法載入 data.json";
          document.getElementById("heroCard").innerHTML =
            `<div class="empty">讀取數據失敗（${esc(err.message)}）。若您是直接雙擊本機檔案，請改開 <strong>dashboard_standalone.html</strong>；若已部署至雲端，請稍後按右上角「↻ 更新」。</div>`;
        }
      }

      document.getElementById("refreshBtn").addEventListener("click", () => {
        if (window.__EMBEDDED_DATA__) {
          renderAll();
        } else {
          loadData();
        }
      });

      loadData();
    })();
  </script>
</body>
</html>
"""


def build_dashboard_payload(
    config: Dict[str, Any],
    ledger: TradingLedger,
    market_prices: Optional[Dict[str, float]] = None,
    mode_label: str = "模擬盤後",
) -> Dict[str, Any]:
    acc = ledger.get_account()
    initial_cash = float(acc["initial_cash"])
    cash = float(acc["cash"])
    pending_out, pending_in = ledger.get_pending_settlements()

    raw_positions = ledger.get_all_positions()
    price_map: Dict[str, float] = dict(market_prices or {})
    for p in raw_positions:
        if p["symbol"] not in price_map:
            price_map[p["symbol"]] = float(p["total_cost"]) / int(p["qty"])

    audit = ledger.audit_ledger(price_map)
    total_equity = float(audit["equity_actual"])
    mv = float(audit["market_value"])

    positions_out: List[Dict[str, Any]] = []
    for p in raw_positions:
        qty = int(p["qty"])
        cost = float(p["total_cost"])
        avg_cost = cost / qty if qty > 0 else 0.0
        cur_p = float(price_map.get(p["symbol"], avg_cost))
        pos_mv = cur_p * qty
        unr = pos_mv - cost
        unr_pct = (pos_mv / cost - 1.0) * 100.0 if cost > 0 else 0.0
        weight = (pos_mv / total_equity * 100.0) if total_equity > 0 else 0.0
        positions_out.append({
            "symbol": p["symbol"],
            "name": p["name"],
            "asset_type": p["asset_type"],
            "qty": qty,
            "total_cost": round(cost, 2),
            "avg_cost": round(avg_cost, 2),
            "current_price": round(cur_p, 2),
            "market_value": round(pos_mv, 2),
            "unrealized_pnl": round(unr, 2),
            "unrealized_pct": round(unr_pct, 2),
            "weight_pct": round(weight, 2),
            "highest_price": round(float(p["highest_price"]), 2),
            "opened_date": p["opened_date"],
        })

    trade_rows = list(ledger.conn.execute("SELECT * FROM trades ORDER BY id DESC").fetchall())
    trades_out: List[Dict[str, Any]] = []
    buy_count = 0
    sell_count = 0
    buy_amt = 0.0
    sell_amt = 0.0
    wins: List[float] = []
    losses: List[float] = []
    for r in trade_rows:
        g = float(r["gross_amount"])
        rp = float(r["realized_pnl"])
        if r["action"] == "BUY":
            buy_count += 1
            buy_amt += g
        else:
            sell_count += 1
            sell_amt += g
            if rp > 0:
                wins.append(rp)
            else:
                losses.append(rp)
        trades_out.append({
            "id": int(r["id"]),
            "trade_date": r["trade_date"],
            "settle_date": r["settle_date"],
            "symbol": r["symbol"],
            "name": r["name"],
            "asset_type": r["asset_type"],
            "action": r["action"],
            "qty": int(r["qty"]),
            "raw_price": round(float(r["raw_price"]), 2),
            "fill_price": round(float(r["fill_price"]), 2),
            "gross_amount": round(g, 2),
            "fee": int(r["fee"]),
            "tax": int(r["tax"]),
            "slippage_cost": round(float(r["slippage_cost"]), 2),
            "net_cash_flow": round(float(r["net_cash_flow"]), 2),
            "realized_pnl": round(rp, 2),
            "ai_score": round(float(r["ai_score"]), 2) if r["ai_score"] is not None else None,
            "reason": r["reason"] or "",
        })

    win_rate = (len(wins) / sell_count * 100.0) if sell_count > 0 else 0.0
    eq_rows = list(ledger.conn.execute("SELECT * FROM daily_equity ORDER BY date ASC").fetchall())
    eq_out = [
        {
            "date": r["date"],
            "cash": round(float(r["cash"]), 2),
            "market_value": round(float(r["market_value"]), 2),
            "total_equity": round(float(r["total_equity"]), 2),
            "daily_return_pct": round(float(r["daily_return_pct"]), 4),
            "cum_return_pct": round(float(r["cum_return_pct"]), 4),
            "drawdown_pct": round(float(r["drawdown_pct"]), 4),
        }
        for r in eq_rows
    ]

    max_dd = 0.0
    peak = initial_cash
    for pt in eq_out:
        peak = max(peak, pt["total_equity"])
        if peak > 0:
            max_dd = max(max_dd, (1.0 - pt["total_equity"] / peak) * 100.0)

    latest_date = eq_out[-1]["date"] if eq_out else (trades_out[0]["trade_date"] if trades_out else None)
    if eq_out:
        daily_ret_pct = eq_out[-1]["daily_return_pct"]
        prev_eq = eq_out[-2]["total_equity"] if len(eq_out) >= 2 else initial_cash
        daily_pnl_twd = eq_out[-1]["total_equity"] - prev_eq
        drawdown_pct = eq_out[-1]["drawdown_pct"]
    else:
        daily_ret_pct = 0.0
        daily_pnl_twd = 0.0
        drawdown_pct = 0.0

    rolling_30d_pct = None
    curve = [initial_cash] + [pt["total_equity"] for pt in eq_out]
    if len(curve) > 21 and curve[-22] > 0:
        rolling_30d_pct = round((curve[-1] / curve[-22] - 1.0) * 100.0, 2)

    ai_rows = list(
        ledger.conn.execute("SELECT * FROM ai_recommendations ORDER BY date DESC, score DESC, id ASC LIMIT 600").fetchall()
    )
    ai_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for r in ai_rows:
        d = r["date"]
        ai_by_date.setdefault(d, []).append({
            "symbol": r["symbol"],
            "name": r["name"],
            "score": round(float(r["score"]), 2),
            "trend_score": round(float(r["trend_score"]), 1),
            "momentum_score": round(float(r["momentum_score"]), 1),
            "volume_score": round(float(r["volume_score"]), 1),
            "risk_adj_score": round(float(r["risk_adj_score"]), 1),
            "suggested_action": r["suggested_action"],
            "reason": r["reason"],
        })
    ai_dates = sorted(ai_by_date.keys(), reverse=True)

    risk_rows = list(ledger.conn.execute("SELECT * FROM risk_events ORDER BY id DESC LIMIT 150").fetchall())
    risk_out = [
        {
            "date": r["date"],
            "symbol": r["symbol"],
            "rule": r["rule"],
            "severity": r["severity"],
            "detail": r["detail"],
        }
        for r in risk_rows
    ]

    sett_rows = list(ledger.conn.execute("SELECT * FROM settlements ORDER BY id DESC LIMIT 150").fetchall())
    sett_out = [
        {
            "trade_id": int(r["trade_id"]),
            "settle_date": r["settle_date"],
            "amount": round(float(r["amount"]), 2),
            "direction": r["direction"],
            "settled": bool(r["settled"]),
        }
        for r in sett_rows
    ]

    notify_rows = list(ledger.conn.execute("SELECT * FROM notification_logs ORDER BY id DESC LIMIT 60").fetchall())
    notify_out = [
        {
            "ref_date": r["ref_date"],
            "channel": r["channel"],
            "event_type": r["event_type"],
            "status": r["status"],
            "error_detail": r["error_detail"] or "",
            "created_at": r["created_at"],
        }
        for r in notify_rows
    ]

    total_fees = float(audit["total_fees"])
    total_taxes = float(audit["total_taxes"])
    total_slippage = float(audit["total_slippage"])
    has_data = bool(eq_out or trades_out)

    return {
        "summary": {
            "has_data": has_data,
            "mode_label": mode_label,
            "updated_at_tw": dt.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "latest_date": latest_date,
            "initial_cash": round(initial_cash, 2),
            "cash": round(cash, 2),
            "market_value": round(mv, 2),
            "total_equity": round(total_equity, 2),
            "total_pnl_twd": round(total_equity - initial_cash, 2),
            "cum_return_pct": round((total_equity / initial_cash - 1.0) * 100.0, 2) if initial_cash > 0 else 0.0,
            "daily_pnl_twd": round(daily_pnl_twd, 2),
            "daily_return_pct": round(daily_ret_pct, 2),
            "drawdown_pct": round(drawdown_pct, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "pending_buy_cash": round(pending_out, 2),
            "pending_sell_cash": round(pending_in, 2),
            "total_fees": round(total_fees, 2),
            "total_taxes": round(total_taxes, 2),
            "total_slippage": round(total_slippage, 2),
            "total_friction_cost": round(total_fees + total_taxes + total_slippage, 2),
            "realized_pnl_total": round(float(audit["realized_pnl_total"]), 2),
            "unrealized_pnl_total": round(float(audit["unrealized_pnl_total"]), 2),
            "buy_count": buy_count,
            "sell_count": sell_count,
            "total_buy_amount": round(buy_amt, 2),
            "total_sell_amount": round(sell_amt, 2),
            "win_rate_pct": round(win_rate, 1),
            "rolling_30d_pct": rolling_30d_pct,
            "target_min_pct": float(config["target_benchmark"]["target_return_min_pct"]),
            "target_max_pct": float(config["target_benchmark"]["target_return_max_pct"]),
            "benchmark_symbol": config["target_benchmark"]["benchmark_symbol"],
            "audit_passed": bool(audit["passed"]),
        },
        "audit": {
            "passed": bool(audit["passed"]),
            "initial_cash": round(float(audit["initial_cash"]), 2),
            "cash_balance": round(float(audit["cash_balance"]), 2),
            "cash_diff": round(float(audit["cash_diff"]), 4),
            "equity_diff": round(float(audit["equity_diff"]), 4),
            "total_fees": round(total_fees, 2),
            "total_taxes": round(total_taxes, 2),
            "total_slippage": round(total_slippage, 2),
        },
        "positions": positions_out,
        "trades": trades_out,
        "daily_equity": eq_out,
        "ai_dates": ai_dates,
        "ai_by_date": ai_by_date,
        "risk_events": risk_out,
        "settlements": sett_out,
        "notification_logs": notify_out,
    }


def export_dashboard(
    config: Dict[str, Any],
    ledger: TradingLedger,
    public_dir: str,
    market_prices: Optional[Dict[str, float]] = None,
    mode_label: str = "模擬盤後",
    standalone_path: Optional[str] = None,
) -> List[str]:
    """輸出手機版靜態網頁儀表板（供 Cloudflare Pages / GitHub Pages 託管）與可選離線單檔。"""
    os.makedirs(public_dir, exist_ok=True)
    payload = build_dashboard_payload(config, ledger, market_prices=market_prices, mode_label=mode_label)
    json_str = json.dumps(payload, ensure_ascii=False, indent=2)

    data_path = os.path.join(public_dir, "data.json")
    index_path = os.path.join(public_dir, "index.html")
    nojekyll_path = os.path.join(public_dir, ".nojekyll")
    headers_path = os.path.join(public_dir, "_headers")

    with open(data_path, "w", encoding="utf-8") as f:
        f.write(json_str)
    with open(index_path, "w", encoding="utf-8") as f:
        f.write(HTML_TEMPLATE)
    with open(nojekyll_path, "w", encoding="utf-8") as f:
        f.write("")
    with open(headers_path, "w", encoding="utf-8") as f:
        f.write(CLOUDFLARE_HEADERS)

    written = [data_path, index_path, headers_path]

    if standalone_path:
        os.makedirs(os.path.dirname(standalone_path) or ".", exist_ok=True)
        safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
        inline_script = f"<script>window.__EMBEDDED_DATA__ = {safe_json};</script>"
        with open(standalone_path, "w", encoding="utf-8") as f:
            f.write(HTML_TEMPLATE.replace("<!--__EMBEDDED_DATA__-->", inline_script, 1))
        written.append(standalone_path)

    return written
