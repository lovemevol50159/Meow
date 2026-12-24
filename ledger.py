from __future__ import annotations

import csv
import datetime as dt
import math
import os
import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


def next_trading_days(start_date: dt.date, n: int, holidays: set[str]) -> dt.date:
    cur = start_date
    added = 0
    while added < n:
        cur += dt.timedelta(days=1)
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            added += 1
    return cur


def is_trading_day(date_obj: dt.date, holidays: set[str]) -> bool:
    return date_obj.weekday() < 5 and date_obj.isoformat() not in holidays


def calc_fee(amount: float, costs_cfg: Dict[str, Any], is_odd_lot: bool) -> int:
    if amount <= 0:
        return 0
    rate = float(costs_cfg["broker_fee_rate"])
    discount = float(costs_cfg["fee_discount"])
    raw = math.floor(amount * rate * discount)
    min_fee = int(costs_cfg["min_fee_odd_lot"] if is_odd_lot else costs_cfg["min_fee_round_lot"])
    return max(min_fee, raw)


def calc_tax(amount: float, costs_cfg: Dict[str, Any], asset_type: str = "stock", is_day_trade: bool = False) -> int:
    if amount <= 0:
        return 0
    if asset_type == "etf":
        rate = float(costs_cfg["tax_rate_etf"])
    elif is_day_trade:
        rate = float(costs_cfg["tax_rate_day_trade"])
    else:
        rate = float(costs_cfg["tax_rate_stock"])
    return math.floor(amount * rate)


def apply_slippage(price: float, action: str, slippage_bps: float) -> float:
    slip = slippage_bps / 10000.0
    if action.upper() == "BUY":
        return round(price * (1.0 + slip), 2)
    return round(price * (1.0 - slip), 2)


@dataclass
class TradeResult:
    executed: bool
    trade_date: str
    symbol: str
    action: str
    qty: int
    raw_price: float
    fill_price: float
    fee: int
    tax: int
    slippage_cost: float
    net_cash_flow: float
    realized_pnl: float
    message: str


class TradingLedger:
    """SQLite 自動做帳引擎：含現金、T+2 交割款追蹤、移動平均成本、風控與AI紀錄、帳務守恆稽核。"""

    def __init__(self, db_path: str, initial_cash: float, costs_cfg: Dict[str, Any], holidays: Optional[set[str]] = None):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.db_path = db_path
        self.costs_cfg = costs_cfg
        self.holidays = holidays or set()
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema(float(initial_cash))

    def close(self) -> None:
        self.conn.close()

    def _init_schema(self, initial_cash: float) -> None:
        cur = self.conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                initial_cash REAL NOT NULL,
                cash REAL NOT NULL,
                peak_equity REAL NOT NULL,
                total_fees REAL NOT NULL DEFAULT 0,
                total_taxes REAL NOT NULL DEFAULT 0,
                total_slippage REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS positions (
                symbol TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                asset_type TEXT NOT NULL,
                qty INTEGER NOT NULL,
                total_cost REAL NOT NULL,
                highest_price REAL NOT NULL,
                opened_date TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                settle_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                asset_type TEXT NOT NULL,
                action TEXT NOT NULL,
                qty INTEGER NOT NULL,
                raw_price REAL NOT NULL,
                fill_price REAL NOT NULL,
                gross_amount REAL NOT NULL,
                fee INTEGER NOT NULL,
                tax INTEGER NOT NULL,
                slippage_cost REAL NOT NULL,
                net_cash_flow REAL NOT NULL,
                realized_pnl REAL NOT NULL,
                ai_score REAL,
                reason TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_id INTEGER NOT NULL,
                settle_date TEXT NOT NULL,
                amount REAL NOT NULL,
                direction TEXT NOT NULL,
                settled INTEGER NOT NULL DEFAULT 0
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS daily_equity (
                date TEXT PRIMARY KEY,
                cash REAL NOT NULL,
                pending_buy_cash REAL NOT NULL,
                pending_sell_cash REAL NOT NULL,
                market_value REAL NOT NULL,
                total_equity REAL NOT NULL,
                daily_return_pct REAL NOT NULL,
                cum_return_pct REAL NOT NULL,
                drawdown_pct REAL NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ai_recommendations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                score REAL NOT NULL,
                trend_score REAL NOT NULL,
                momentum_score REAL NOT NULL,
                volume_score REAL NOT NULL,
                risk_adj_score REAL NOT NULL,
                suggested_action TEXT NOT NULL,
                reason TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS risk_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                rule TEXT NOT NULL,
                severity TEXT NOT NULL,
                detail TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cooldowns (
                symbol TEXT PRIMARY KEY,
                until_date TEXT NOT NULL,
                reason TEXT NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS notification_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ref_date TEXT NOT NULL,
                channel TEXT NOT NULL,
                event_type TEXT NOT NULL,
                status TEXT NOT NULL,
                message_preview TEXT,
                error_detail TEXT,
                created_at TEXT NOT NULL
            )
        """)

        cur.execute("SELECT COUNT(*) FROM account")
        if cur.fetchone()[0] == 0:
            cur.execute(
                """INSERT INTO account
                   (id, initial_cash, cash, peak_equity, total_fees, total_taxes, total_slippage, updated_at)
                   VALUES (1, ?, ?, ?, 0, 0, 0, ?)""",
                (initial_cash, initial_cash, initial_cash, dt.datetime.now().isoformat(timespec="seconds")),
            )
        self.conn.commit()

    def get_account(self) -> sqlite3.Row:
        return self.conn.execute("SELECT * FROM account WHERE id = 1").fetchone()

    def get_position(self, symbol: str) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM positions WHERE symbol = ?", (symbol,)).fetchone()

    def get_all_positions(self) -> List[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM positions WHERE qty > 0 ORDER BY symbol").fetchall())

    def log_risk_event(self, date_obj: dt.date, symbol: str, rule: str, severity: str, detail: str) -> None:
        self.conn.execute(
            "INSERT INTO risk_events (date, symbol, rule, severity, detail) VALUES (?, ?, ?, ?, ?)",
            (date_obj.isoformat(), symbol, rule, severity, detail),
        )
        self.conn.commit()

    def log_ai_recommendation(
        self,
        date_obj: dt.date,
        symbol: str,
        name: str,
        score: float,
        trend_score: float,
        momentum_score: float,
        volume_score: float,
        risk_adj_score: float,
        suggested_action: str,
        reason: str,
    ) -> None:
        self.conn.execute(
            """INSERT INTO ai_recommendations
               (date, symbol, name, score, trend_score, momentum_score, volume_score, risk_adj_score, suggested_action, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                date_obj.isoformat(),
                symbol,
                name,
                round(score, 2),
                round(trend_score, 2),
                round(momentum_score, 2),
                round(volume_score, 2),
                round(risk_adj_score, 2),
                suggested_action,
                reason,
            ),
        )
        self.conn.commit()

    def set_cooldown(self, symbol: str, until_date: dt.date, reason: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO cooldowns (symbol, until_date, reason) VALUES (?, ?, ?)",
            (symbol, until_date.isoformat(), reason),
        )
        self.conn.commit()

    def is_in_cooldown(self, symbol: str, date_obj: dt.date) -> Tuple[bool, str]:
        row = self.conn.execute("SELECT * FROM cooldowns WHERE symbol = ?", (symbol,)).fetchone()
        if not row:
            return False, ""
        if date_obj.isoformat() <= row["until_date"]:
            return True, f"冷卻期至 {row['until_date']}（{row['reason']}）"
        return False, ""

    def settle_matured(self, current_date: dt.date) -> None:
        self.conn.execute(
            "UPDATE settlements SET settled = 1 WHERE settle_date <= ? AND settled = 0",
            (current_date.isoformat(),),
        )
        self.conn.commit()

    def get_pending_settlements(self) -> Tuple[float, float]:
        buy_row = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM settlements WHERE direction = 'OUT' AND settled = 0"
        ).fetchone()
        sell_row = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM settlements WHERE direction = 'IN' AND settled = 0"
        ).fetchone()
        return float(buy_row[0]), float(sell_row[0])

    def update_position_highs(self, market_prices: Dict[str, float]) -> None:
        for pos in self.get_all_positions():
            sym = pos["symbol"]
            if sym in market_prices:
                price = float(market_prices[sym])
                if price > float(pos["highest_price"]):
                    self.conn.execute(
                        "UPDATE positions SET highest_price = ? WHERE symbol = ?",
                        (price, sym),
                    )
        self.conn.commit()

    def count_new_buys_on_date(self, date_obj: dt.date) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM trades WHERE trade_date = ? AND action = 'BUY'",
            (date_obj.isoformat(),),
        ).fetchone()
        return int(row[0])

    def get_daily_realized_pnl(self, date_obj: dt.date) -> float:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(realized_pnl), 0) FROM trades WHERE trade_date = ?",
            (date_obj.isoformat(),),
        ).fetchone()
        return float(row[0])

    def get_last_equity(self) -> Optional[float]:
        row = self.conn.execute(
            "SELECT total_equity FROM daily_equity ORDER BY date DESC LIMIT 1"
        ).fetchone()
        return float(row[0]) if row else None

    def estimate_market_value(self, market_prices: Dict[str, float]) -> float:
        mv = 0.0
        for pos in self.get_all_positions():
            fallback = float(pos["total_cost"]) / int(pos["qty"])
            mv += float(market_prices.get(pos["symbol"], fallback)) * int(pos["qty"])
        return mv

    def estimate_equity(self, market_prices: Dict[str, float]) -> float:
        cash = float(self.get_account()["cash"])
        return cash + self.estimate_market_value(market_prices)

    def execute_buy(
        self,
        date_obj: dt.date,
        symbol: str,
        name: str,
        asset_type: str,
        qty: int,
        raw_price: float,
        ai_score: float,
        reason: str,
        track_settlement: bool = True,
    ) -> TradeResult:
        slippage_bps = float(self.costs_cfg.get("slippage_bps", 10))
        fill_price = apply_slippage(raw_price, "BUY", slippage_bps)
        gross = fill_price * qty
        is_odd = (qty % 1000) != 0
        fee = calc_fee(gross, self.costs_cfg, is_odd_lot=is_odd)
        slippage_cost = (fill_price - raw_price) * qty
        total_outflow = gross + fee

        acc = self.get_account()
        cash = float(acc["cash"])
        if total_outflow > cash + 1e-6:
            return TradeResult(
                False, date_obj.isoformat(), symbol, "BUY", qty, raw_price, fill_price, fee, 0,
                slippage_cost, 0.0, 0.0, f"現金不足：需 {total_outflow:,.0f} 元，可用 {cash:,.0f} 元"
            )

        settle_date = next_trading_days(date_obj, 2, self.holidays).isoformat()
        pos = self.get_position(symbol)
        if pos:
            new_qty = int(pos["qty"]) + qty
            new_cost = float(pos["total_cost"]) + total_outflow
            new_high = max(float(pos["highest_price"]), fill_price)
            self.conn.execute(
                "UPDATE positions SET qty = ?, total_cost = ?, highest_price = ? WHERE symbol = ?",
                (new_qty, new_cost, new_high, symbol),
            )
        else:
            self.conn.execute(
                """INSERT INTO positions (symbol, name, asset_type, qty, total_cost, highest_price, opened_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (symbol, name, asset_type, qty, total_outflow, fill_price, date_obj.isoformat()),
            )

        new_cash = cash - total_outflow
        self.conn.execute(
            """UPDATE account
               SET cash = ?, total_fees = total_fees + ?, total_slippage = total_slippage + ?, updated_at = ?
               WHERE id = 1""",
            (new_cash, fee, slippage_cost, dt.datetime.now().isoformat(timespec="seconds")),
        )
        cur = self.conn.execute(
            """INSERT INTO trades
               (trade_date, settle_date, symbol, name, asset_type, action, qty, raw_price, fill_price,
                gross_amount, fee, tax, slippage_cost, net_cash_flow, realized_pnl, ai_score, reason)
               VALUES (?, ?, ?, ?, ?, 'BUY', ?, ?, ?, ?, ?, 0, ?, ?, 0, ?, ?)""",
            (
                date_obj.isoformat(), settle_date, symbol, name, asset_type, qty, raw_price, fill_price,
                gross, fee, slippage_cost, -total_outflow, ai_score, reason
            ),
        )
        if track_settlement:
            trade_id = cur.lastrowid
            self.conn.execute(
                "INSERT INTO settlements (trade_id, settle_date, amount, direction, settled) VALUES (?, ?, ?, 'OUT', 0)",
                (trade_id, settle_date, total_outflow),
            )
        self.conn.commit()

        return TradeResult(
            True, date_obj.isoformat(), symbol, "BUY", qty, raw_price, fill_price, fee, 0,
            slippage_cost, -total_outflow, 0.0,
            f"買進成交 {symbol}({name}) {qty}股 @ {fill_price:.2f} (含滑價) | 手續費 {fee} | 支出 {total_outflow:,.0f} 元 | T+2交割 {settle_date}"
        )

    def execute_sell(
        self,
        date_obj: dt.date,
        symbol: str,
        qty: int,
        raw_price: float,
        ai_score: float,
        reason: str,
        is_day_trade: bool = False,
        track_settlement: bool = True,
    ) -> TradeResult:
        pos = self.get_position(symbol)
        if not pos or int(pos["qty"]) < qty or qty <= 0:
            return TradeResult(
                False, date_obj.isoformat(), symbol, "SELL", qty, raw_price, raw_price, 0, 0,
                0.0, 0.0, 0.0, f"庫存不足：{symbol} 無法賣出 {qty} 股"
            )

        slippage_bps = float(self.costs_cfg.get("slippage_bps", 10))
        fill_price = apply_slippage(raw_price, "SELL", slippage_bps)
        gross = fill_price * qty
        is_odd = (qty % 1000) != 0
        fee = calc_fee(gross, self.costs_cfg, is_odd_lot=is_odd)
        tax = calc_tax(gross, self.costs_cfg, asset_type=pos["asset_type"], is_day_trade=is_day_trade)
        slippage_cost = (raw_price - fill_price) * qty
        net_inflow = gross - fee - tax

        avg_cost = float(pos["total_cost"]) / int(pos["qty"])
        sold_cost_basis = avg_cost * qty
        realized_pnl = net_inflow - sold_cost_basis

        rem_qty = int(pos["qty"]) - qty
        rem_cost = float(pos["total_cost"]) - sold_cost_basis
        if rem_qty == 0:
            self.conn.execute("DELETE FROM positions WHERE symbol = ?", (symbol,))
        else:
            self.conn.execute(
                "UPDATE positions SET qty = ?, total_cost = ? WHERE symbol = ?",
                (rem_qty, rem_cost, symbol),
            )

        acc = self.get_account()
        new_cash = float(acc["cash"]) + net_inflow
        self.conn.execute(
            """UPDATE account
               SET cash = ?, total_fees = total_fees + ?, total_taxes = total_taxes + ?,
                   total_slippage = total_slippage + ?, updated_at = ?
               WHERE id = 1""",
            (new_cash, fee, tax, slippage_cost, dt.datetime.now().isoformat(timespec="seconds")),
        )
        settle_date = next_trading_days(date_obj, 2, self.holidays).isoformat()
        cur = self.conn.execute(
            """INSERT INTO trades
               (trade_date, settle_date, symbol, name, asset_type, action, qty, raw_price, fill_price,
                gross_amount, fee, tax, slippage_cost, net_cash_flow, realized_pnl, ai_score, reason)
               VALUES (?, ?, ?, ?, ?, 'SELL', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                date_obj.isoformat(), settle_date, symbol, pos["name"], pos["asset_type"], qty, raw_price, fill_price,
                gross, fee, tax, slippage_cost, net_inflow, realized_pnl, ai_score, reason
            ),
        )
        if track_settlement:
            trade_id = cur.lastrowid
            self.conn.execute(
                "INSERT INTO settlements (trade_id, settle_date, amount, direction, settled) VALUES (?, ?, ?, 'IN', 0)",
                (trade_id, settle_date, net_inflow),
            )
        self.conn.commit()

        return TradeResult(
            True, date_obj.isoformat(), symbol, "SELL", qty, raw_price, fill_price, fee, tax,
            slippage_cost, net_inflow, realized_pnl,
            f"賣出成交 {symbol}({pos['name']}) {qty}股 @ {fill_price:.2f} | 費 {fee} 稅 {tax} | 已實現 {realized_pnl:+,.0f} 元 | T+2交割 {settle_date}"
        )

    def record_daily_snapshot(self, date_obj: dt.date, market_prices: Dict[str, float]) -> Dict[str, float]:
        self.settle_matured(date_obj)
        self.update_position_highs(market_prices)

        acc = self.get_account()
        initial = float(acc["initial_cash"])
        cash = float(acc["cash"])
        pending_out, pending_in = self.get_pending_settlements()
        mv = self.estimate_market_value(market_prices)
        total_equity = cash + mv

        prev_equity = self.get_last_equity()
        if prev_equity is None or prev_equity <= 0:
            daily_ret = (total_equity / initial - 1.0) * 100.0
        else:
            daily_ret = (total_equity / prev_equity - 1.0) * 100.0

        peak = max(float(acc["peak_equity"]), total_equity)
        drawdown_pct = ((total_equity / peak) - 1.0) * 100.0 if peak > 0 else 0.0
        cum_ret_pct = ((total_equity / initial) - 1.0) * 100.0

        self.conn.execute(
            "UPDATE account SET peak_equity = ?, updated_at = ? WHERE id = 1",
            (peak, dt.datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.execute(
            """INSERT OR REPLACE INTO daily_equity
               (date, cash, pending_buy_cash, pending_sell_cash, market_value, total_equity,
                daily_return_pct, cum_return_pct, drawdown_pct)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                date_obj.isoformat(), round(cash, 2), round(pending_out, 2), round(pending_in, 2),
                round(mv, 2), round(total_equity, 2), round(daily_ret, 4), round(cum_ret_pct, 4), round(drawdown_pct, 4),
            ),
        )
        self.conn.commit()
        return {
            "cash": cash,
            "market_value": mv,
            "total_equity": total_equity,
            "daily_return_pct": daily_ret,
            "cum_return_pct": cum_ret_pct,
            "drawdown_pct": drawdown_pct,
            "peak_equity": peak,
        }

    def audit_ledger(self, market_prices: Dict[str, float]) -> Dict[str, Any]:
        """資金守恆稽核：檢查帳本每一塊錢是否完全對得上。"""
        acc = self.get_account()
        initial = float(acc["initial_cash"])
        cash = float(acc["cash"])

        sum_cash_flow = float(
            self.conn.execute("SELECT COALESCE(SUM(net_cash_flow), 0) FROM trades").fetchone()[0]
        )
        sum_realized = float(
            self.conn.execute("SELECT COALESCE(SUM(realized_pnl), 0) FROM trades").fetchone()[0]
        )
        open_cost = sum(float(p["total_cost"]) for p in self.get_all_positions())
        mv = self.estimate_market_value(market_prices)
        unrealized = mv - open_cost

        expected_cash = initial + sum_cash_flow
        cash_diff = abs(cash - expected_cash)

        equity_actual = cash + mv
        equity_from_pnl = initial + sum_realized + unrealized
        equity_diff = abs(equity_actual - equity_from_pnl)

        passed = (cash_diff < 0.05) and (equity_diff < 0.05)
        return {
            "passed": passed,
            "initial_cash": initial,
            "cash_balance": cash,
            "expected_cash": expected_cash,
            "cash_diff": cash_diff,
            "open_position_cost": open_cost,
            "market_value": mv,
            "realized_pnl_total": sum_realized,
            "unrealized_pnl_total": unrealized,
            "equity_actual": equity_actual,
            "equity_from_pnl": equity_from_pnl,
            "equity_diff": equity_diff,
            "total_fees": float(acc["total_fees"]),
            "total_taxes": float(acc["total_taxes"]),
            "total_slippage": float(acc["total_slippage"]),
        }


    def has_daily_equity(self, date_obj: dt.date) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM daily_equity WHERE date = ? LIMIT 1",
            (date_obj.isoformat(),),
        ).fetchone()
        return row is not None

    def get_daily_equity_row(self, date_obj: dt.date) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM daily_equity WHERE date = ?",
            (date_obj.isoformat(),),
        ).fetchone()

    def get_latest_daily_equity_row(self) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM daily_equity ORDER BY date DESC LIMIT 1"
        ).fetchone()

    def get_prev_equity_before(self, date_obj: dt.date) -> Optional[float]:
        row = self.conn.execute(
            "SELECT total_equity FROM daily_equity WHERE date < ? ORDER BY date DESC LIMIT 1",
            (date_obj.isoformat(),),
        ).fetchone()
        return float(row[0]) if row else None

    def get_trades_on_date(self, date_obj: dt.date) -> List[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM trades WHERE trade_date = ? ORDER BY id ASC",
                (date_obj.isoformat(),),
            ).fetchall()
        )

    def get_ai_recommendations_on_date(self, date_obj: dt.date, limit: int = 5) -> List[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM ai_recommendations WHERE date = ? ORDER BY score DESC, id ASC LIMIT ?",
                (date_obj.isoformat(), limit),
            ).fetchall()
        )

    def get_risk_events_on_date(self, date_obj: dt.date) -> List[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM risk_events WHERE date = ? ORDER BY id ASC",
                (date_obj.isoformat(),),
            ).fetchall()
        )

    def has_notification_sent(self, ref_date: str, channel: str, event_type: str) -> bool:
        row = self.conn.execute(
            """SELECT 1 FROM notification_logs
               WHERE ref_date = ? AND channel = ? AND event_type = ? AND status = 'SENT'
               LIMIT 1""",
            (ref_date, channel, event_type),
        ).fetchone()
        return row is not None

    def log_notification(
        self,
        ref_date: str,
        channel: str,
        event_type: str,
        status: str,
        message_preview: str = "",
        error_detail: str = "",
    ) -> None:
        tw_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
        self.conn.execute(
            """INSERT INTO notification_logs
               (ref_date, channel, event_type, status, message_preview, error_detail, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (ref_date, channel, event_type, status, message_preview[:300], error_detail[:500], tw_now),
        )
        self.conn.commit()

    def export_reports(self, export_dir: str) -> List[str]:
        """匯出 UTF-8-BOM CSV 報表，Excel 開啟中文不亂碼。"""
        os.makedirs(export_dir, exist_ok=True)
        tables = ["trades", "daily_equity", "ai_recommendations", "risk_events", "positions", "settlements", "notification_logs"]
        exported = []
        for tbl in tables:
            rows = self.conn.execute(f"SELECT * FROM {tbl}").fetchall()
            out_path = os.path.join(export_dir, f"{tbl}.csv")
            with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                if rows:
                    writer.writerow(rows[0].keys())
                    for r in rows:
                        writer.writerow(list(r))
                else:
                    cols = [c[1] for c in self.conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                    writer.writerow(cols)
            exported.append(out_path)
        return exported
