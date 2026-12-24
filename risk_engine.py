from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from ledger import TradingLedger, apply_slippage, calc_fee, is_trading_day


@dataclass
class ExitDecision:
    symbol: str
    qty: int
    reason: str
    rule: str
    is_stop_loss: bool


@dataclass
class BuyApproval:
    approved: bool
    qty: int
    reason: str


class RiskEngine:
    """嚴格風控引擎：交易日、單日熔斷、總回撤停機、部位上限、現金水位、停損/移動停利、成本濾網。"""

    def __init__(self, risk_cfg: Dict[str, Any], costs_cfg: Dict[str, Any], holidays: set[str]):
        self.cfg = risk_cfg
        self.costs = costs_cfg
        self.holidays = holidays

    def check_market_halt(self, ledger: TradingLedger, date_obj: dt.date, market_prices: Dict[str, float]) -> Tuple[bool, str]:
        if not is_trading_day(date_obj, self.holidays):
            return True, f"{date_obj.isoformat()} 非台股交易日"

        acc = ledger.get_account()
        equity = ledger.estimate_equity(market_prices)
        peak = max(float(acc["peak_equity"]), equity)

        # 1. 最大總回撤熔斷
        max_dd_pct = float(self.cfg["max_drawdown_halt_pct"])
        if peak > 0:
            cur_dd = 1.0 - (equity / peak)
            if cur_dd >= max_dd_pct:
                msg = f"總回撤 {cur_dd*100:.2f}% >= 停機門檻 {max_dd_pct*100:.1f}%，凍結新開倉"
                ledger.log_risk_event(date_obj, "PORTFOLIO", "MAX_DRAWDOWN_HALT", "CRITICAL", msg)
                return True, msg

        # 2. 單日虧損熔斷
        daily_max_loss = float(self.cfg["daily_max_loss_pct"])
        prev_eq = ledger.get_last_equity()
        if prev_eq and prev_eq > 0:
            daily_drop = 1.0 - (equity / prev_eq)
            if daily_drop >= daily_max_loss:
                msg = f"單日總資產回落 {daily_drop*100:.2f}% >= 熔斷上限 {daily_max_loss*100:.1f}%，今日停止買進"
                ledger.log_risk_event(date_obj, "PORTFOLIO", "DAILY_LOSS_HALT", "HIGH", msg)
                return True, msg

        today_realized = ledger.get_daily_realized_pnl(date_obj)
        if equity > 0 and today_realized <= -(equity * daily_max_loss):
            msg = f"單日已實現虧損 {today_realized:,.0f} 元觸及 {daily_max_loss*100:.1f}% 上限"
            ledger.log_risk_event(date_obj, "PORTFOLIO", "DAILY_REALIZED_STOP", "HIGH", msg)
            return True, msg

        return False, ""

    def evaluate_exits(
        self,
        ledger: TradingLedger,
        date_obj: dt.date,
        market_prices: Dict[str, float],
        ai_scores: Dict[str, float],
        sell_score_threshold: float,
    ) -> List[ExitDecision]:
        decisions: List[ExitDecision] = []
        stop_loss_pct = float(self.cfg["stop_loss_pct"])
        trailing_stop_pct = float(self.cfg["trailing_stop_pct"])
        take_profit_pct = float(self.cfg["take_profit_pct"])

        for pos in ledger.get_all_positions():
            sym = pos["symbol"]
            if sym not in market_prices:
                continue
            price = float(market_prices[sym])
            qty = int(pos["qty"])
            avg_cost = float(pos["total_cost"]) / qty
            high_price = max(float(pos["highest_price"]), price)

            ret_from_cost = (price / avg_cost) - 1.0
            drop_from_high = 1.0 - (price / high_price) if high_price > 0 else 0.0

            if ret_from_cost <= -stop_loss_pct:
                detail = f"觸發硬停損：報酬率 {ret_from_cost*100:.2f}% <= -{stop_loss_pct*100:.1f}%"
                ledger.log_risk_event(date_obj, sym, "STOP_LOSS", "HIGH", detail)
                decisions.append(ExitDecision(sym, qty, detail, "STOP_LOSS", True))
            elif ret_from_cost >= take_profit_pct:
                detail = f"觸發目標停利：報酬率 {ret_from_cost*100:+.2f}% >= +{take_profit_pct*100:.1f}%"
                ledger.log_risk_event(date_obj, sym, "TAKE_PROFIT", "INFO", detail)
                decisions.append(ExitDecision(sym, qty, detail, "TAKE_PROFIT", False))
            elif ret_from_cost > 0.02 and drop_from_high >= trailing_stop_pct:
                detail = f"觸發移動停利：自高點 {high_price:.2f} 回落 {drop_from_high*100:.2f}% >= {trailing_stop_pct*100:.1f}%"
                ledger.log_risk_event(date_obj, sym, "TRAILING_STOP", "INFO", detail)
                decisions.append(ExitDecision(sym, qty, detail, "TRAILING_STOP", False))
            elif sym in ai_scores and ai_scores[sym] < sell_score_threshold:
                detail = f"AI評分轉弱出場：評分 {ai_scores[sym]:.1f} < {sell_score_threshold:.1f}"
                decisions.append(ExitDecision(sym, qty, detail, "AI_WEAK_EXIT", False))

        return decisions

    def approve_buy(
        self,
        ledger: TradingLedger,
        date_obj: dt.date,
        symbol: str,
        asset_type: str,
        raw_price: float,
        ai_score: float,
        expected_edge_ratio: float,
        market_prices: Dict[str, float],
    ) -> BuyApproval:
        if raw_price <= 0:
            return BuyApproval(False, 0, "無效報價")

        cooling, cool_reason = ledger.is_in_cooldown(symbol, date_obj)
        if cooling:
            ledger.log_risk_event(date_obj, symbol, "COOLDOWN", "MEDIUM", cool_reason)
            return BuyApproval(False, 0, cool_reason)

        if ledger.get_position(symbol) is not None:
            return BuyApproval(False, 0, "已持有該檔部位，不重複加碼")

        max_pos = int(self.cfg["max_positions"])
        if len(ledger.get_all_positions()) >= max_pos:
            msg = f"已達最大持股檔數 {max_pos} 檔"
            ledger.log_risk_event(date_obj, symbol, "MAX_POSITIONS", "LOW", msg)
            return BuyApproval(False, 0, msg)

        max_buys = int(self.cfg["max_new_buys_per_day"])
        if ledger.count_new_buys_on_date(date_obj) >= max_buys:
            msg = f"已達單日最大新買進筆數 {max_buys} 筆"
            ledger.log_risk_event(date_obj, symbol, "MAX_DAILY_BUYS", "LOW", msg)
            return BuyApproval(False, 0, msg)

        slip_ratio = float(self.costs.get("slippage_bps", 10)) / 10000.0
        est_fee_ratio = float(self.costs["broker_fee_rate"]) * float(self.costs["fee_discount"]) * 2.0
        est_tax_ratio = float(self.costs["tax_rate_etf"] if asset_type == "etf" else self.costs["tax_rate_stock"])
        est_round_trip_cost = est_fee_ratio + est_tax_ratio + slip_ratio * 2.0
        required_edge = est_round_trip_cost + float(self.cfg["min_expected_edge_buffer"])
        if expected_edge_ratio < required_edge:
            msg = f"預期報酬空間 {expected_edge_ratio*100:.2f}% 不足以覆蓋成本+緩衝 {required_edge*100:.2f}%"
            ledger.log_risk_event(date_obj, symbol, "COST_FILTER", "MEDIUM", msg)
            return BuyApproval(False, 0, msg)

        acc = ledger.get_account()
        cash = float(acc["cash"])
        equity = ledger.estimate_equity(market_prices)
        reserve = equity * float(self.cfg["min_cash_reserve_ratio"])
        available_cash = max(0.0, cash - reserve)

        max_by_ratio = equity * float(self.cfg["max_position_ratio"])
        max_by_ticket = float(self.cfg["max_single_order_twd"])
        score_scale = max(0.6, min(1.0, (ai_score - 50.0) / 50.0 + 0.5))
        budget = min(available_cash, max_by_ratio, max_by_ticket) * score_scale

        fill_est = apply_slippage(raw_price, "BUY", float(self.costs.get("slippage_bps", 10)))
        if budget < fill_est:
            msg = f"扣除現金緩衝後可用預算 {budget:,.0f} 元不足買進 1 股 ({fill_est:.2f} 元)"
            ledger.log_risk_event(date_obj, symbol, "CASH_RESERVE", "LOW", msg)
            return BuyApproval(False, 0, msg)

        est_unit_cost = fill_est * (1.0 + float(self.costs["broker_fee_rate"]) * float(self.costs["fee_discount"]))
        qty_raw = int(budget // est_unit_cost)
        if qty_raw >= 1000:
            qty = (qty_raw // 1000) * 1000
        elif qty_raw >= 100:
            qty = (qty_raw // 100) * 100
        else:
            qty = qty_raw

        while qty > 0:
            fee = calc_fee(fill_est * qty, self.costs, is_odd_lot=(qty % 1000 != 0))
            if fill_est * qty + fee <= available_cash + 1e-6:
                break
            step = 100 if qty >= 200 else 1
            qty -= step

        if qty <= 0:
            return BuyApproval(False, 0, "含手續費後可用預算不足買進")

        return BuyApproval(True, qty, f"風控通過（建議 {qty} 股，約 {fill_est*qty:,.0f} 元）")
