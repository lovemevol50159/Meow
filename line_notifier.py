from __future__ import annotations

import datetime as dt
import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ledger import TradingLedger

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
LINE_MAX_TEXT_LEN = 4800  # LINE Messaging API 單則文字上限為 5000 字，預留安全餘裕
LINE_MAX_MESSAGES = 5
TW_TZ = dt.timezone(dt.timedelta(hours=8))


@dataclass
class LineSendResult:
    sent: bool
    status: str  # "SENT" | "DRY_RUN" | "SKIPPED" | "FAILED"
    detail: str
    http_status: Optional[int] = None


def resolve_line_credentials(line_cfg: Dict[str, Any], base_dir: str) -> Tuple[str, str, str]:
    """
    依序讀取 LINE 憑證（優先環境變數，其次讀取本地 gitignored 設定檔 line_config.json）。
    絕不將 Token 或 User ID 寫死在主程式或 config.json。
    """
    token_env = str(line_cfg.get("channel_access_token_env", "LINE_CHANNEL_ACCESS_TOKEN"))
    user_env = str(line_cfg.get("user_id_env", "LINE_USER_ID"))
    token = os.environ.get(token_env, "").strip()
    user_id = os.environ.get(user_env, "").strip()
    source = "ENV" if (token and user_id) else ""

    secret_file = str(line_cfg.get("local_secret_file", "line_config.json"))
    secret_path = secret_file if os.path.isabs(secret_file) else os.path.join(base_dir, secret_file)

    if (not token or not user_id) and os.path.isfile(secret_path):
        try:
            with open(secret_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not token:
                token = str(data.get("channel_access_token", "")).strip()
            if not user_id:
                user_id = str(data.get("user_id", "")).strip()
            if token and user_id and not source:
                source = os.path.basename(secret_path)
            elif token and user_id:
                source = f"ENV+{os.path.basename(secret_path)}"
        except Exception:
            pass

    # 避免未替換的範例佔位字串被誤判為有效金鑰
    if token.startswith("在此貼上") or token.startswith("YOUR_"):
        token = ""
    if user_id.startswith("在此貼上") or user_id.startswith("YOUR_"):
        user_id = ""

    return token, user_id, source


def _split_line_text(text: str, max_len: int = LINE_MAX_TEXT_LEN, max_chunks: int = LINE_MAX_MESSAGES) -> List[str]:
    text = text.strip()
    if len(text) <= max_len:
        return [text]
    chunks: List[str] = []
    remaining = text
    while remaining and len(chunks) < max_chunks:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            remaining = ""
            break
        split_at = remaining.rfind("\n", 0, max_len)
        if split_at < max_len // 2:
            split_at = max_len
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip("\n")
    if remaining and chunks:
        suffix = "\n...(內容過長已截斷，詳情請查看 reports/*.csv)"
        chunks[-1] = chunks[-1][: max_len - len(suffix)] + suffix
    return chunks


def _explain_http_error(code: int, body: str) -> str:
    msg = body
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict) and parsed.get("message"):
            msg = str(parsed["message"])
    except Exception:
        pass
    hints = {
        400: "請確認 user_id 格式是否正確（U 開頭共 33 碼）及訊息內容。",
        401: "Channel access token 無效或已過期，請到 LINE Developers 重新發行。",
        403: "權限不足，請確認已開啟 Messaging API 並加入該官方帳號好友。",
        429: "已達 LINE 推播速率限制或本月免費則數上限。",
    }
    hint = hints.get(code, "")
    return f"HTTP {code}: {msg}" + (f"｜{hint}" if hint else "")


def send_line_push(
    text: str,
    line_cfg: Dict[str, Any],
    base_dir: str,
    dry_run: bool = False,
) -> LineSendResult:
    """透過 LINE Messaging API push endpoint 發送推播文字訊息（僅使用 Python 內建標準庫）。"""
    chunks = _split_line_text(text)

    if dry_run:
        return LineSendResult(
            sent=False,
            status="DRY_RUN",
            detail=f"模擬預覽完成（共 {len(chunks)} 則訊息，總字數 {len(text)} 字，未實際發送、不扣額度）",
        )

    token, user_id, _ = resolve_line_credentials(line_cfg, base_dir)
    if not token or not user_id:
        missing = []
        if not token:
            missing.append("LINE_CHANNEL_ACCESS_TOKEN")
        if not user_id:
            missing.append("LINE_USER_ID")
        return LineSendResult(
            sent=False,
            status="SKIPPED",
            detail=(
                f"尚未設定 {' / '.join(missing)}。"
                "請複製 line_config.example.json 為 line_config.json 填入憑證，或設定系統環境變數／GitHub Secrets。"
            ),
        )

    payload = {
        "to": user_id,
        "messages": [{"type": "text", "text": c} for c in chunks],
    }
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    retry_key = str(uuid.uuid4())
    timeout_sec = int(line_cfg.get("timeout_sec", 15))

    req = urllib.request.Request(
        LINE_PUSH_URL,
        data=body_bytes,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Line-Retry-Key": retry_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            http_status = int(resp.status)
            if 200 <= http_status < 300:
                return LineSendResult(
                    sent=True,
                    status="SENT",
                    detail=f"LINE 推播成功（{len(chunks)} 則訊息，HTTP {http_status}）",
                    http_status=http_status,
                )
            resp_body = resp.read().decode("utf-8", errors="replace")
            return LineSendResult(
                sent=False,
                status="FAILED",
                detail=_explain_http_error(http_status, resp_body),
                http_status=http_status,
            )
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        return LineSendResult(
            sent=False,
            status="FAILED",
            detail=_explain_http_error(int(exc.code), err_body),
            http_status=int(exc.code),
        )
    except Exception as exc:
        return LineSendResult(
            sent=False,
            status="FAILED",
            detail=f"連線失敗：{exc}",
        )


def format_daily_summary_message(
    config: Dict[str, Any],
    ledger: TradingLedger,
    ref_date: dt.date,
    market_prices: Optional[Dict[str, float]] = None,
    mode_label: str = "模擬盤後",
    halted: bool = False,
    halt_reason: str = "",
) -> str:
    """組合適合手機單則閱讀的繁體中文收盤推播摘要（每個交易日 1 則，省額度且重點清楚）。"""
    line_cfg = config.get("notifications", {}).get("line", {})
    top_n_ai = int(line_cfg.get("top_n_ai_in_message", 5))
    max_trades = int(line_cfg.get("max_trades_in_message", 8))
    max_risks = int(line_cfg.get("max_risk_events_in_message", 5))

    market_prices = market_prices or {}
    acc = ledger.get_account()
    initial_cash = float(acc["initial_cash"])
    cash = float(acc["cash"])
    pending_out, pending_in = ledger.get_pending_settlements()
    positions = ledger.get_all_positions()

    price_map = dict(market_prices)
    for p in positions:
        if p["symbol"] not in price_map:
            price_map[p["symbol"]] = float(p["total_cost"]) / int(p["qty"])

    snap_row = ledger.get_daily_equity_row(ref_date)
    audit = ledger.audit_ledger(price_map)

    if snap_row is not None:
        total_equity = float(snap_row["total_equity"])
        cum_ret_pct = float(snap_row["cum_return_pct"])
        drawdown_pct = float(snap_row["drawdown_pct"])
        daily_ret_pct = float(snap_row["daily_return_pct"])
        prev_eq = ledger.get_prev_equity_before(ref_date)
        base_eq = prev_eq if (prev_eq is not None and prev_eq > 0) else initial_cash
        daily_pnl_twd = total_equity - base_eq
    else:
        total_equity = float(audit["equity_actual"])
        cum_ret_pct = (total_equity / initial_cash - 1.0) * 100.0 if initial_cash > 0 else 0.0
        peak = max(float(acc["peak_equity"]), total_equity)
        drawdown_pct = ((total_equity / peak) - 1.0) * 100.0 if peak > 0 else 0.0
        daily_ret_pct = cum_ret_pct
        daily_pnl_twd = total_equity - initial_cash

    target_min = float(config["target_benchmark"]["target_return_min_pct"])
    target_max = float(config["target_benchmark"]["target_return_max_pct"])

    trades = ledger.get_trades_on_date(ref_date)
    ai_rows = ledger.get_ai_recommendations_on_date(ref_date, limit=top_n_ai)
    risk_rows = ledger.get_risk_events_on_date(ref_date)

    lines: List[str] = []
    badge = "🛑 風控停機" if halted else "📊"
    lines.append(f"{badge} 【台股{mode_label}】{ref_date.isoformat()}")
    if halted and halt_reason:
        lines.append(f"⚠️ 停機原因：{halt_reason}")

    lines.append("")
    lines.append("【資產總覽】（假設本金 100 萬測試）" if int(initial_cash) == 1_000_000 else f"【資產總覽】（初始 {initial_cash:,.0f} 元）")
    lines.append(f"• 總資產：{total_equity:,.0f} 元")
    lines.append(f"• 今日損益：{daily_pnl_twd:+,.0f} 元（{daily_ret_pct:+.2f}%）")
    lines.append(f"• 累計報酬：{cum_ret_pct:+.2f}%｜回撤：{drawdown_pct:.2f}%")
    lines.append(f"• 30日觀察標尺：{target_min:.0f}%～{target_max:.0f}%")
    lines.append(f"• 可用現金：{cash:,.0f} 元｜持股：{len(positions)} 檔")
    if pending_out > 0 or pending_in > 0:
        lines.append(f"• T+2 待交割：應付 {pending_out:,.0f} / 應收 {pending_in:,.0f} 元")

    lines.append("")
    lines.append(f"【今日成交】（{len(trades)} 筆）")
    if not trades:
        lines.append("• 今日無新成交")
    else:
        for tr in trades[:max_trades]:
            act = "買進" if tr["action"] == "BUY" else "賣出"
            fee_tax = f"費{tr['fee']}" + (f"/稅{tr['tax']}" if tr["tax"] else "")
            if tr["action"] == "SELL":
                lines.append(
                    f"• {act} {tr['symbol']} {tr['name']} {tr['qty']}股 @{tr['fill_price']:.2f} "
                    f"({fee_tax}｜損益 {tr['realized_pnl']:+,.0f})"
                )
            else:
                lines.append(
                    f"• {act} {tr['symbol']} {tr['name']} {tr['qty']}股 @{tr['fill_price']:.2f} ({fee_tax})"
                )
        if len(trades) > max_trades:
            lines.append(f"• ...另有 {len(trades) - max_trades} 筆，詳見 trades.csv")

    lines.append("")
    lines.append(f"【AI 選股排行】（前 {len(ai_rows)} 名）" if ai_rows else "【AI 選股排行】")
    if not ai_rows:
        lines.append("• 今日無評分紀錄")
    else:
        for i, row in enumerate(ai_rows, start=1):
            reason = str(row["reason"])
            if len(reason) > 26:
                reason = reason[:25] + "…"
            lines.append(
                f"{i}. {row['symbol']} {row['name']} {row['score']:.1f}分 [{row['suggested_action']}]｜{reason}"
            )

    if risk_rows:
        lines.append("")
        rule_counts: Dict[str, int] = {}
        for rr in risk_rows:
            rule_counts[rr["rule"]] = rule_counts.get(rr["rule"], 0) + 1
        summary_str = "、".join(f"{k}:{v}" for k, v in sorted(rule_counts.items(), key=lambda x: -x[1]))
        lines.append(f"【風控紀錄】（{len(risk_rows)} 件：{summary_str}）")
        for rr in risk_rows[:max_risks]:
            lines.append(f"• [{rr['rule']}] {rr['symbol']}：{rr['detail']}")
        if len(risk_rows) > max_risks:
            lines.append(f"• ...另有 {len(risk_rows) - max_risks} 件，詳見 risk_events.csv")

    lines.append("")
    lines.append(f"【目前持股】（{len(positions)} 檔）")
    if not positions:
        lines.append("• 空手觀望")
    else:
        for p in positions:
            qty = int(p["qty"])
            avg_cost = float(p["total_cost"]) / qty
            cur_p = float(price_map.get(p["symbol"], avg_cost))
            unr = (cur_p - avg_cost) * qty
            unr_pct = (cur_p / avg_cost - 1.0) * 100.0 if avg_cost > 0 else 0.0
            lines.append(
                f"• {p['symbol']} {p['name']} {qty}股｜均 {avg_cost:.2f} / 現 {cur_p:.2f} ({unr:+,.0f} / {unr_pct:+.2f}%)"
            )

    lines.append("")
    audit_txt = "PASS" if audit["passed"] else "FAIL ⚠️"
    lines.append(
        f"【帳本稽核】{audit_txt}｜累計費 {audit['total_fees']:,.0f} / 稅 {audit['total_taxes']:,.0f} / 滑價 {audit['total_slippage']:,.0f}"
    )
    url_env = str(line_cfg.get("dashboard_url_env", "DASHBOARD_URL"))
    dash_url = os.environ.get(url_env, "").strip() or str(line_cfg.get("dashboard_url", "")).strip()
    if dash_url.startswith("https://") or dash_url.startswith("http://"):
        lines.append(f"📱 點開看完整交易明細與金額：{dash_url}")

    if mode_label == "離線模擬預覽":
        lines.append("※ 以上為合成測試資料預覽，非真實台股行情與投資建議。")
    else:
        lines.append("※ 僅供模擬測試與做帳驗證，非真實下單與投資建議。")
    return "\n".join(lines)


def format_test_message(config: Dict[str, Any]) -> str:
    now_tw = dt.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    initial_cash = float(config["account"]["initial_cash"])
    return (
        f"✅ 【台股模擬系統 LINE 連線測試成功】\n"
        f"時間：{now_tw} (台灣時間)\n"
        f"測試本金設定：{initial_cash:,.0f} 元（模擬資金）\n"
        f"之後每個交易日收盤執行 --mode paper 後，會自動彙整 1 則盤後摘要推播至此。"
    )


def format_error_message(error_text: str, mode: str) -> str:
    now_tw = dt.datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M:%S")
    short_err = error_text.strip()
    if len(short_err) > 500:
        short_err = short_err[:495] + "..."
    return (
        f"⚠️ 【台股模擬系統執行異常】\n"
        f"時間：{now_tw} (台灣時間)\n"
        f"模式：{mode}\n"
        f"錯誤訊息：{short_err}\n"
        f"請檢查電腦網路、yfinance 套件狀態或 GitHub Actions 執行紀錄。"
    )
