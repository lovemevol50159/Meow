from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import traceback
from typing import Any, Dict

from ai_selector import AISelector
from dashboard_generator import export_dashboard
from ledger import TradingLedger, is_trading_day
from line_notifier import (
    TW_TZ,
    format_daily_summary_message,
    format_error_message,
    format_test_message,
    send_line_push,
)
from market_data import fetch_yfinance_market, generate_synthetic_market
from risk_engine import RiskEngine
from simulator import run_simulation


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config(path: str = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve_path(rel_or_abs: str) -> str:
    return rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(BASE_DIR, rel_or_abs)


def reset_database(db_path: str) -> None:
    if os.path.exists(db_path):
        backup = db_path + f".bak_{dt.datetime.now(TW_TZ).strftime('%Y%m%d_%H%M%S')}"
        shutil.copy2(db_path, backup)
        os.remove(db_path)
        print(f"已備份舊帳本至：{backup}，並重置為初始資金帳戶。")


def dispatch_line_message(
    config: Dict[str, Any],
    ledger: TradingLedger,
    ref_date: dt.date,
    event_type: str,
    text: str,
    dry_run: bool = False,
    force_send: bool = False,
) -> None:
    """統一控管 LINE 推播去重、乾跑預覽、正式發送與紀錄留痕。"""
    line_cfg = config.get("notifications", {}).get("line", {})
    skip_dup = bool(line_cfg.get("skip_if_already_sent", True))
    ref_str = ref_date.isoformat()

    if dry_run:
        print("\n" + "─" * 20 + " LINE 推播訊息預覽（乾跑模式，不扣額度） " + "─" * 20)
        print(text)
        print("─" * 68)
        res = send_line_push(text, line_cfg, BASE_DIR, dry_run=True)
        print(f"[LINE] {res.detail}")
        return

    if skip_dup and not force_send and ledger.has_notification_sent(ref_str, "line", event_type):
        print(f"[LINE 略過] {ref_str}（{event_type}）已成功推播過，避免重複耗費免費額度。如需重發請加 --force-line。")
        return

    res = send_line_push(text, line_cfg, BASE_DIR, dry_run=False)
    print(f"[LINE] {res.detail}")
    ledger.log_notification(
        ref_str,
        "line",
        event_type,
        res.status,
        message_preview=text,
        error_detail="" if res.sent else res.detail,
    )


def run_paper_day(
    config: Dict[str, Any],
    ledger: TradingLedger,
    notify_line: bool | None = None,
    dry_run_line: bool = False,
    force_line: bool = False,
    force_paper: bool = False,
) -> None:
    """每日模擬盤後運作：抓取最新收盤價、AI評分、風控審核、記帳、輸出手機網頁與推播 LINE。"""
    market = fetch_yfinance_market(config["universe"], period="6mo")
    dates = market["dates"]
    series = market["series"]
    cur_date = dates[-1]
    holidays = set(config["calendar"].get("twse_holidays", []))
    track_settlement = bool(config["risk_control"].get("track_t_plus_2_settlement", True))
    line_cfg = config.get("notifications", {}).get("line", {})
    should_notify = (
        notify_line
        if notify_line is not None
        else (bool(line_cfg.get("enabled", False)) and bool(line_cfg.get("send_on_paper", True)))
    )

    if not is_trading_day(cur_date, holidays):
        print(f"[略過] 最新資料日 {cur_date} 非台股交易日。")
        return

    history_slice = {}
    market_prices = {}
    for sym, info in series.items():
        if len(info["closes"]) >= 25 and info["closes"][-1] > 0:
            history_slice[sym] = info
            market_prices[sym] = info["closes"][-1]

    halted = False
    halt_reason = ""

    if ledger.has_daily_equity(cur_date) and not force_paper:
        print(f"[略過交易] {cur_date} 已完成模擬盤後結算與記帳，不再重複下單。（如需重跑請加 --force-paper）")
    else:
        ai = AISelector(config["ai_strategy"])
        risk = RiskEngine(config["risk_control"], config["taiwan_costs"], holidays)
        ranked = ai.rank_universe(history_slice)
        ai_score_map = {s.symbol: s.total_score for s in ranked}

        print(f"\n=== {cur_date} AI 輔助選股評分排行（前 5 名） ===")
        for s in ranked[:5]:
            print(f"  {s.symbol} {s.name:<6s} | 總分 {s.total_score:5.1f} | 建議 {s.suggested_action:<4s} | 收盤 {s.close:.2f} | {s.reason}")
            ledger.log_ai_recommendation(
                cur_date, s.symbol, s.name, s.total_score,
                s.trend_score, s.momentum_score, s.volume_score, s.risk_adj_score,
                s.suggested_action, s.reason,
            )

        ledger.settle_matured(cur_date)
        ledger.update_position_highs(market_prices)

        exits = risk.evaluate_exits(ledger, cur_date, market_prices, ai_score_map, ai.sell_score_threshold)
        for ex in exits:
            res = ledger.execute_sell(
                cur_date, ex.symbol, ex.qty, market_prices[ex.symbol],
                ai_score_map.get(ex.symbol, 0.0), ex.reason,
                track_settlement=track_settlement,
            )
            print(" ", res.message)
            if ex.is_stop_loss:
                cd = int(config["risk_control"]["cooldown_days_after_stop"])
                ledger.set_cooldown(ex.symbol, cur_date + dt.timedelta(days=cd), "停損冷卻")

        halted, halt_reason = risk.check_market_halt(ledger, cur_date, market_prices)
        if halted:
            print(f"  [市場風控停機] {halt_reason}")
        else:
            for cand in ranked[: int(config["ai_strategy"]["top_k_candidates"])]:
                if cand.suggested_action != "BUY":
                    continue
                approval = risk.approve_buy(
                    ledger, cur_date, cand.symbol, cand.asset_type,
                    cand.close, cand.total_score, cand.expected_edge_ratio, market_prices,
                )
                if approval.approved:
                    res = ledger.execute_buy(
                        cur_date, cand.symbol, cand.name, cand.asset_type,
                        approval.qty, cand.close, cand.total_score,
                        f"AI評分 {cand.total_score:.1f} | {cand.reason}",
                        track_settlement=track_settlement,
                    )
                    print(" ", res.message)
                else:
                    print(f"  [風控攔截] {cand.symbol}: {approval.reason}")

        snap = ledger.record_daily_snapshot(cur_date, market_prices)
        audit = ledger.audit_ledger(market_prices)
        exported = ledger.export_reports(resolve_path(config["account"]["export_dir"]))
        print(f"\n今日淨值：{snap['total_equity']:,.0f} 元 | 累計報酬：{snap['cum_return_pct']:+.2f}% | 回撤：{snap['drawdown_pct']:.2f}%")
        print(f"帳務守恆稽核：{'PASS' if audit['passed'] else 'FAIL'} | 報表已更新：{', '.join(exported)}")

    # 無論是否重複觸發交易，皆同步產生最新手機版儀表板（供 Cloudflare Pages / 靜態託管）
    if should_notify or dry_run_line:
        msg = format_daily_summary_message(
            config,
            ledger,
            cur_date,
            market_prices=market_prices,
            mode_label="模擬盤後",
            halted=halted,
            halt_reason=halt_reason,
        )
        dispatch_line_message(
            config,
            ledger,
            cur_date,
            event_type="daily_paper",
            text=msg,
            dry_run=dry_run_line,
            force_send=force_line,
        )

    dash_dir = resolve_path(config["account"].get("dashboard_dir", "public"))
    standalone_path = os.path.join(resolve_path(config["account"]["export_dir"]), "dashboard_standalone.html")
    dash_files = export_dashboard(
        config,
        ledger,
        dash_dir,
        market_prices=market_prices,
        mode_label="雲端模擬盤後",
        standalone_path=standalone_path,
    )
    print(f"[手機版儀表板已更新] {', '.join(dash_files)}")


def show_report(
    config: Dict[str, Any],
    ledger: TradingLedger,
    notify_line: bool = False,
    dry_run_line: bool = False,
    force_line: bool = False,
) -> None:
    acc = ledger.get_account()
    positions = ledger.get_all_positions()
    fallback_prices = {p["symbol"]: float(p["total_cost"]) / int(p["qty"]) for p in positions}
    audit = ledger.audit_ledger(fallback_prices)
    print("\n====== 目前模擬帳戶狀態（無即時報價時以成本估值） ======")
    print(f"初始資金：{acc['initial_cash']:,.0f} 元")
    print(f"可用現金：{acc['cash']:,.0f} 元")
    print(f"持股檔數：{len(positions)} 檔 | 歷史最高權益：{acc['peak_equity']:,.0f} 元")
    print(f"累計費用：手續費 {acc['total_fees']:,.0f} / 證交稅 {acc['total_taxes']:,.0f} / 滑價 {acc['total_slippage']:,.0f} 元")
    print(f"帳務守恆：{'PASS' if audit['passed'] else 'FAIL'}")
    if positions:
        print("\n[目前持股]")
        for p in positions:
            avg = float(p["total_cost"]) / int(p["qty"])
            print(f"  {p['symbol']} {p['name']} | {p['qty']} 股 | 含費均價 {avg:.2f} | 波段高點 {p['highest_price']:.2f}")
    exported = ledger.export_reports(resolve_path(config["account"]["export_dir"]))
    dash_dir = resolve_path(config["account"].get("dashboard_dir", "public"))
    standalone_path = os.path.join(resolve_path(config["account"]["export_dir"]), "dashboard_standalone.html")
    export_dashboard(config, ledger, dash_dir, market_prices=fallback_prices, mode_label="雲端模擬盤後", standalone_path=standalone_path)
    print(f"\n已匯出報表與手機網頁：{', '.join(exported)}")

    if notify_line or dry_run_line:
        latest = ledger.get_latest_daily_equity_row()
        ref_date = dt.date.fromisoformat(latest["date"]) if latest else dt.datetime.now(TW_TZ).date()
        msg = format_daily_summary_message(
            config,
            ledger,
            ref_date,
            market_prices=fallback_prices,
            mode_label="帳本快照",
        )
        dispatch_line_message(
            config,
            ledger,
            ref_date,
            event_type="manual_report",
            text=msg,
            dry_run=dry_run_line,
            force_send=force_line,
        )


def interactive_menu() -> tuple[str, bool]:
    print("\n=== 台股模擬交易系統（100萬假設資金｜雲端固定連結手機儀表板） ===")
    print("1. 離線壓力測試（免網路，產生 preview_demo/dashboard_standalone.html 供手機預覽）")
    print("2. 真實台股歷史回測（需先安裝 yfinance，抓取近6個月日線）")
    print("3. 執行單日模擬盤後運算（更新 public/ 儀表板，有設憑證則同步推播 LINE）")
    print("4. 查看目前帳本狀態與重新匯出 CSV / 手機網頁")
    print("5. 測試發送一則 LINE 推播訊息")
    print("6. 預覽目前帳本的 LINE 推播內容（不發送）")
    print("0. 離開")
    choice = input("請輸入選項編號 (預設 1)：").strip()
    if choice in ("1", ""):
        return "demo", True
    if choice == "2":
        return "backtest", False
    if choice == "3":
        return "paper", False
    if choice == "4":
        return "report", False
    if choice == "5":
        return "line-test", False
    if choice == "6":
        return "line-preview", True
    return "exit", False


def main() -> None:
    parser = argparse.ArgumentParser(description="台股 AI 輔助選股 + 自動做帳 + 嚴格風控 + 雲端固定連結儀表板")
    parser.add_argument(
        "--mode",
        choices=["demo", "backtest", "paper", "report", "build-dashboard", "line-test", "line-preview"],
        help="執行模式",
    )
    parser.add_argument("--period", default="6mo", help="yfinance 回測抓取期間（例如 3mo, 6mo, 1y, 2y）")
    parser.add_argument("--reset", action="store_true", help="執行前先備份並重置模擬帳本為初始金額")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="設定檔路徑")
    parser.add_argument("--notify-line", action="store_true", help="強制於本次執行後發送 LINE 推播")
    parser.add_argument("--dry-run-line", action="store_true", help="只在終端機預覽 LINE 推播訊息，不實際發送")
    parser.add_argument("--force-line", action="store_true", help="略過同日重複推播保護，強制重發")
    parser.add_argument("--force-paper", action="store_true", help="即使最新交易日已結算仍強制重跑（測試用）")
    args = parser.parse_args()

    mode = args.mode
    dry_run_line = args.dry_run_line
    if not mode:
        mode, menu_dry = interactive_menu()
        if mode == "exit":
            return
        if menu_dry:
            dry_run_line = True

    config = load_config(args.config)
    config["account"]["export_dir"] = resolve_path(config["account"]["export_dir"])
    line_cfg = config.get("notifications", {}).get("line", {})
    db_path = resolve_path(config["account"]["db_path"])
    if mode in ("demo", "backtest"):
        db_name = f"tw_{mode}_ledger.db"
        db_path = os.path.join(os.path.dirname(db_path), db_name)
        reset_database(db_path)
    elif args.reset:
        reset_database(db_path)

    holidays = set(config["calendar"].get("twse_holidays", []))
    ledger = TradingLedger(db_path, config["account"]["initial_cash"], config["taiwan_costs"], holidays)
    try:
        if mode == "demo":
            market = generate_synthetic_market(config["universe"], num_days=120, holidays=holidays, seed=42)
            run_simulation(config, market, ledger, warmup_days=25, verbose=True)
            last_prices = {s: info["closes"][-1] for s, info in market["series"].items() if info["closes"][-1] > 0}
            preview_dir = resolve_path("preview_demo")
            standalone_path = os.path.join(preview_dir, "dashboard_standalone.html")
            export_dashboard(config, ledger, preview_dir, market_prices=last_prices, mode_label="離線合成資料預覽", standalone_path=standalone_path)
            print(f"[手機版預覽已產生] 可直接雙擊開啟：{standalone_path}")

            send_demo = args.notify_line or (bool(line_cfg.get("enabled", False)) and bool(line_cfg.get("send_on_demo", False)))
            if send_demo or dry_run_line:
                last_date = market["dates"][-1]
                msg = format_daily_summary_message(
                    config,
                    ledger,
                    last_date,
                    market_prices=last_prices,
                    mode_label="離線模擬預覽",
                )
                dispatch_line_message(
                    config,
                    ledger,
                    last_date,
                    event_type="demo_preview",
                    text=msg,
                    dry_run=dry_run_line,
                    force_send=args.force_line,
                )
        elif mode == "backtest":
            market = fetch_yfinance_market(config["universe"], period=args.period)
            run_simulation(config, market, ledger, warmup_days=25, verbose=True)
            last_prices = {s: info["closes"][-1] for s, info in market["series"].items() if info["closes"][-1] > 0}
            bt_dir = os.path.join(resolve_path(config["account"]["export_dir"]), "backtest_web")
            standalone_path = os.path.join(bt_dir, "dashboard_standalone.html")
            export_dashboard(config, ledger, bt_dir, market_prices=last_prices, mode_label="歷史回測報告", standalone_path=standalone_path)
            print(f"[回測儀表板已產生] {standalone_path}")
        elif mode == "paper":
            notify_override = True if args.notify_line else None
            run_paper_day(
                config,
                ledger,
                notify_line=notify_override,
                dry_run_line=dry_run_line,
                force_line=args.force_line,
                force_paper=args.force_paper,
            )
        elif mode == "build-dashboard":
            dash_dir = resolve_path(config["account"].get("dashboard_dir", "public"))
            standalone_path = os.path.join(resolve_path(config["account"]["export_dir"]), "dashboard_standalone.html")
            files = export_dashboard(config, ledger, dash_dir, mode_label="雲端模擬盤後", standalone_path=standalone_path)
            print(f"[手機版儀表板已重建] {', '.join(files)}")
        elif mode == "report":
            show_report(
                config,
                ledger,
                notify_line=args.notify_line,
                dry_run_line=dry_run_line,
                force_line=args.force_line,
            )
        elif mode == "line-test":
            test_msg = format_test_message(config)
            today_tw = dt.datetime.now(TW_TZ).date()
            dispatch_line_message(
                config,
                ledger,
                today_tw,
                event_type="line_test",
                text=test_msg,
                dry_run=dry_run_line,
                force_send=True,
            )
        elif mode == "line-preview":
            show_report(config, ledger, notify_line=False, dry_run_line=True, force_line=True)
    except Exception as exc:
        err_text = f"{type(exc).__name__}: {exc}"
        print(f"\n[執行錯誤] {err_text}", file=sys.stderr)
        if mode == "paper" and bool(line_cfg.get("enabled", False)) and bool(line_cfg.get("send_on_error", True)) and not dry_run_line:
            today_tw = dt.datetime.now(TW_TZ).date()
            alert_msg = format_error_message(err_text, mode)
            res = send_line_push(alert_msg, line_cfg, BASE_DIR, dry_run=False)
            print(f"[LINE 錯誤通知] {res.detail}", file=sys.stderr)
            ledger.log_notification(
                today_tw.isoformat(),
                "line",
                "error_alert",
                res.status,
                message_preview=alert_msg,
                error_detail="" if res.sent else res.detail,
            )
        traceback.print_exc()
        sys.exit(1)
    finally:
        ledger.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    main()
