from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List

from ai_selector import AISelector
from ledger import TradingLedger
from risk_engine import RiskEngine


def _calc_metrics(
    initial_cash: float,
    daily_equities: List[float],
    daily_returns: List[float],
    benchmark_closes: List[float],
    trades: List[Any],
    rolling_window: int,
    target_min: float,
    target_max: float,
) -> Dict[str, Any]:
    if not daily_equities:
        return {}
    initial = float(initial_cash)
    final = float(daily_equities[-1])
    total_ret_pct = (final / initial - 1.0) * 100.0

    curve = [initial] + daily_equities
    peak = initial
    max_dd = 0.0
    for eq in curve:
        peak = max(peak, eq)
        dd = (1.0 - eq / peak) * 100.0 if peak > 0 else 0.0
        max_dd = max(max_dd, dd)

    sharpe = 0.0
    if len(daily_returns) > 2:
        mean_r = sum(daily_returns) / len(daily_returns)
        var_r = sum((r - mean_r) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        std_r = math.sqrt(var_r)
        if std_r > 0:
            sharpe = (mean_r / std_r) * math.sqrt(252)

    sell_trades = [t for t in trades if t["action"] == "SELL"]
    wins = [float(t["realized_pnl"]) for t in sell_trades if float(t["realized_pnl"]) > 0]
    losses = [float(t["realized_pnl"]) for t in sell_trades if float(t["realized_pnl"]) <= 0]
    win_rate = (len(wins) / len(sell_trades) * 100.0) if sell_trades else 0.0
    profit_factor = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else (float("inf") if wins else 0.0)

    bench_ret = None
    if len(benchmark_closes) >= 2 and benchmark_closes[0] > 0:
        bench_ret = (benchmark_closes[-1] / benchmark_closes[0] - 1.0) * 100.0

    step_days = 21 if rolling_window == 30 else rolling_window
    rolling_rets: List[float] = []
    if len(curve) > step_days:
        for i in range(step_days, len(curve)):
            r = (curve[i] / curve[i - step_days] - 1.0) * 100.0
            rolling_rets.append(r)
    hit_target = sum(1 for r in rolling_rets if r >= target_min)
    best_win = max(rolling_rets) if rolling_rets else None
    worst_win = min(rolling_rets) if rolling_rets else None
    avg_win = (sum(rolling_rets) / len(rolling_rets)) if rolling_rets else None

    return {
        "initial": initial,
        "final": final,
        "total_ret_pct": total_ret_pct,
        "bench_ret_pct": bench_ret,
        "max_dd_pct": max_dd,
        "sharpe": sharpe,
        "buy_count": sum(1 for t in trades if t["action"] == "BUY"),
        "sell_count": len(sell_trades),
        "win_rate_pct": win_rate,
        "profit_factor": profit_factor,
        "rolling_window_trading_days": step_days,
        "rolling_count": len(rolling_rets),
        "rolling_hit_target": hit_target,
        "rolling_avg_pct": avg_win,
        "rolling_best_pct": best_win,
        "rolling_worst_pct": worst_win,
        "target_min": target_min,
        "target_max": target_max,
    }


def run_simulation(
    config: Dict[str, Any],
    market_data: Dict[str, Any],
    ledger: TradingLedger,
    warmup_days: int = 25,
    verbose: bool = True,
) -> Dict[str, Any]:
    dates: List[dt.date] = market_data["dates"]
    series: Dict[str, Dict[str, Any]] = market_data["series"]
    holidays = set(config["calendar"].get("twse_holidays", []))
    track_settlement = bool(config["risk_control"].get("track_t_plus_2_settlement", True))

    ai = AISelector(config["ai_strategy"])
    risk = RiskEngine(config["risk_control"], config["taiwan_costs"], holidays)
    bench_cfg = config["target_benchmark"]
    bench_sym = bench_cfg["benchmark_symbol"]

    if len(dates) <= warmup_days:
        raise ValueError(f"歷史資料不足：至少需要超過 {warmup_days} 個交易日。")

    daily_equities: List[float] = []
    daily_returns: List[float] = []
    bench_closes: List[float] = []
    trade_logs: List[str] = []

    top_k = int(config["ai_strategy"]["top_k_candidates"])
    cooldown_days = int(config["risk_control"]["cooldown_days_after_stop"])

    for t in range(warmup_days, len(dates)):
        cur_date = dates[t]
        ledger.settle_matured(cur_date)

        history_slice: Dict[str, Dict[str, Any]] = {}
        market_prices: Dict[str, float] = {}
        for sym, info in series.items():
            c_slice = info["closes"][: t + 1]
            v_slice = info["volumes"][: t + 1]
            if len(c_slice) >= 25 and c_slice[-1] > 0 and all(x > 0 for x in c_slice[-25:]):
                history_slice[sym] = {
                    "name": info["name"],
                    "asset_type": info["asset_type"],
                    "closes": c_slice,
                    "volumes": v_slice,
                }
                market_prices[sym] = c_slice[-1]

        if not market_prices:
            continue

        ranked = ai.rank_universe(history_slice)
        ai_score_map = {s.symbol: s.total_score for s in ranked}
        for s in ranked[:top_k]:
            ledger.log_ai_recommendation(
                cur_date, s.symbol, s.name, s.total_score,
                s.trend_score, s.momentum_score, s.volume_score, s.risk_adj_score,
                s.suggested_action, s.reason,
            )

        ledger.update_position_highs(market_prices)
        exits = risk.evaluate_exits(ledger, cur_date, market_prices, ai_score_map, ai.sell_score_threshold)
        for ex in exits:
            res = ledger.execute_sell(
                cur_date, ex.symbol, ex.qty, market_prices[ex.symbol],
                ai_score_map.get(ex.symbol, 0.0), ex.reason,
                track_settlement=track_settlement,
            )
            if res.executed:
                trade_logs.append(f"[{cur_date}] {res.message}")
                if ex.is_stop_loss and cooldown_days > 0:
                    until = cur_date + dt.timedelta(days=cooldown_days)
                    ledger.set_cooldown(ex.symbol, until, "觸發停損後冷卻")

        halted, halt_reason = risk.check_market_halt(ledger, cur_date, market_prices)
        if not halted:
            for cand in ranked[:top_k]:
                if cand.suggested_action != "BUY":
                    continue
                approval = risk.approve_buy(
                    ledger, cur_date, cand.symbol, cand.asset_type,
                    cand.close, cand.total_score, cand.expected_edge_ratio, market_prices,
                )
                if approval.approved and approval.qty > 0:
                    res = ledger.execute_buy(
                        cur_date, cand.symbol, cand.name, cand.asset_type,
                        approval.qty, cand.close, cand.total_score,
                        f"AI評分 {cand.total_score:.1f} | {cand.reason}",
                        track_settlement=track_settlement,
                    )
                    if res.executed:
                        trade_logs.append(f"[{cur_date}] {res.message}")

        snap = ledger.record_daily_snapshot(cur_date, market_prices)
        daily_equities.append(snap["total_equity"])
        daily_returns.append(snap["daily_return_pct"] / 100.0)
        if bench_sym in market_prices:
            bench_closes.append(market_prices[bench_sym])

    last_prices = {sym: info["closes"][-1] for sym, info in series.items() if info["closes"][-1] > 0}
    audit = ledger.audit_ledger(last_prices)
    trades = list(ledger.conn.execute("SELECT * FROM trades ORDER BY id").fetchall())
    risk_count = int(ledger.conn.execute("SELECT COUNT(*) FROM risk_events").fetchone()[0])
    risk_breakdown = list(
        ledger.conn.execute("SELECT rule, COUNT(*) AS cnt FROM risk_events GROUP BY rule ORDER BY cnt DESC").fetchall()
    )

    metrics = _calc_metrics(
        audit["initial_cash"],
        daily_equities,
        daily_returns,
        bench_closes,
        trades,
        int(bench_cfg["rolling_window_days"]),
        float(bench_cfg["target_return_min_pct"]),
        float(bench_cfg["target_return_max_pct"]),
    )

    exported_files = ledger.export_reports(config["account"]["export_dir"])

    if verbose:
        print("\n" + "=" * 62)
        src_label = "合成測試資料（僅驗證程式與風控邏輯）" if market_data["source"] == "SYNTHETIC_DEMO" else "yfinance 真實台股歷史日線"
        print(f"模擬驗證報告 | 資料來源：{src_label}")
        print(f"回測區間：{dates[warmup_days]} ～ {dates[-1]}（共 {len(daily_equities)} 個交易日）")
        print("=" * 62)
        print(f"初始虛擬資金    ：{audit['initial_cash']:>12,.0f} 元")
        print(f"期末總資產      ：{audit['equity_actual']:>12,.0f} 元")
        print(f"策略總報酬率    ：{metrics['total_ret_pct']:>+11.2f}%")
        if metrics["bench_ret_pct"] is not None:
            print(f"{bench_sym} 買進持有基準：{metrics['bench_ret_pct']:>+11.2f}%")
        print(f"最大回撤 (MDD)  ：{metrics['max_dd_pct']:>11.2f}%")
        print(f"年化夏普值      ：{metrics['sharpe']:>12.2f}")
        print(f"買進 / 賣出筆數 ：{metrics['buy_count']} 筆 / {metrics['sell_count']} 筆")
        print(f"賣出交易勝率    ：{metrics['win_rate_pct']:>11.1f}%")
        pf_str = f"{metrics['profit_factor']:.2f}" if math.isfinite(metrics["profit_factor"]) else "∞ (無虧損單)"
        print(f"獲利因子        ：{pf_str:>12}")
        print("-" * 62)
        print(f"摩擦成本總計    ：手續費 {audit['total_fees']:,.0f} + 證交稅 {audit['total_taxes']:,.0f} + 滑價 {audit['total_slippage']:,.0f} 元")
        print(f"                  = {(audit['total_fees']+audit['total_taxes']+audit['total_slippage']):,.0f} 元")
        if metrics["rolling_count"] > 0:
            print("-" * 62)
            print(
                f"30日曆日(約{metrics['rolling_window_trading_days']}交易日)滾動視窗檢視 "
                f"[對照目標 {metrics['target_min']:.0f}%~{metrics['target_max']:.0f}%]"
            )
            print(f"  樣本視窗數：{metrics['rolling_count']} 段 | 達標(>={metrics['target_min']:.0f}%)：{metrics['rolling_hit_target']} 段")
            print(f"  平均報酬：{metrics['rolling_avg_pct']:+.2f}% | 最佳：{metrics['rolling_best_pct']:+.2f}% | 最差：{metrics['rolling_worst_pct']:+.2f}%")
        print("-" * 62)
        print(f"風控觸發／攔截次數：{risk_count} 次")
        for r in risk_breakdown:
            print(f"  - {r['rule']}: {r['cnt']} 次")
        print("-" * 62)
        status = "PASS（帳務完全守恆）" if audit["passed"] else "FAIL（請檢查帳務差異）"
        print(f"做帳資金守恆稽核：{status}")
        print(f"  現金差異：{audit['cash_diff']:.4f} 元 | 權益差異：{audit['equity_diff']:.4f} 元")
        print(f"  已實現損益：{audit['realized_pnl_total']:+,.0f} 元 | 未實現損益：{audit['unrealized_pnl_total']:+,.0f} 元")
        print(f"報表已匯出至：{', '.join(exported_files)}")
        print("=" * 62)
        if trade_logs:
            print("\n[最近 10 筆模擬成交紀錄]")
            for line in trade_logs[-10:]:
                print("  " + line)

    return {
        "metrics": metrics,
        "audit": audit,
        "risk_count": risk_count,
        "risk_breakdown": {r["rule"]: r["cnt"] for r in risk_breakdown},
        "exported_files": exported_files,
        "trade_count": len(trades),
    }
