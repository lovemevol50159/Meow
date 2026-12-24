from __future__ import annotations

import json
import math
import os
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class StockScore:
    symbol: str
    name: str
    asset_type: str
    close: float
    total_score: float
    trend_score: float
    momentum_score: float
    volume_score: float
    risk_adj_score: float
    expected_edge_ratio: float
    suggested_action: str
    reason: str


def _sma(values: List[float], window: int) -> Optional[float]:
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def _rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains = 0.0
    losses = 0.0
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains += diff
        else:
            losses -= diff
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - (100.0 / (1.0 + rs))


def _volatility(closes: List[float], window: int = 20) -> float:
    if len(closes) <= window:
        return 0.02
    rets = []
    for i in range(-window, 0):
        if closes[i - 1] > 0:
            rets.append((closes[i] / closes[i - 1]) - 1.0)
    if len(rets) < 2:
        return 0.02
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _optional_llm_adjust(score_item: StockScore, llm_cfg: Dict[str, Any]) -> StockScore:
    """選用外掛 LLM API 風險複核；若未啟用、無金鑰或逾時，自動安全退回量化引擎。"""
    if not llm_cfg.get("enabled", False):
        return score_item
    api_key = os.environ.get(llm_cfg.get("api_key_env", "AI_TRADER_API_KEY"), "").strip()
    if not api_key:
        return score_item

    prompt = (
        f"你是台股量化風控助理。請根據以下當日技術因子評估風險調整值(-10到+10整數)與一句繁體中文理由，"
        f"僅輸出JSON：{{\"adjust\": 0, \"note\": \"...\"}}。\n"
        f"標的：{score_item.symbol} {score_item.name}，收盤：{score_item.close:.2f}，"
        f"量化總分：{score_item.total_score:.1f}，趨勢：{score_item.trend_score:.1f}，"
        f"動能：{score_item.momentum_score:.1f}，量能：{score_item.volume_score:.1f}，風控波動：{score_item.risk_adj_score:.1f}"
    )
    payload = {
        "model": llm_cfg.get("model", "gpt-4o-mini"),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
    }
    url = llm_cfg.get("api_base", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=int(llm_cfg.get("timeout_sec", 15))) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"].strip()
            parsed = json.loads(content)
            adj = _clamp(float(parsed.get("adjust", 0)), -10.0, 10.0)
            note = str(parsed.get("note", "")).strip()
            score_item.total_score = _clamp(score_item.total_score + adj)
            if note:
                score_item.reason += f" | LLM複核({adj:+.0f}): {note}"
    except Exception:
        pass
    return score_item


class AISelector:
    """AI 輔助選股引擎：多因子趨勢/動能/量能/波動調整評分（免金鑰離線可用）＋選用 LLM 外掛濾網。"""

    def __init__(self, ai_cfg: Dict[str, Any]):
        self.cfg = ai_cfg
        self.weights = ai_cfg["weights"]
        self.min_buy_score = float(ai_cfg["min_buy_score"])
        self.sell_score_threshold = float(ai_cfg["sell_score_threshold"])
        self.llm_cfg = ai_cfg.get("llm_filter", {})

    def score_stock(
        self,
        symbol: str,
        name: str,
        asset_type: str,
        closes: List[float],
        volumes: List[float],
    ) -> Optional[StockScore]:
        if len(closes) < 25 or len(volumes) < 20:
            return None

        cur = closes[-1]
        ma5 = _sma(closes, 5) or cur
        ma20 = _sma(closes, 20) or cur
        ma60 = _sma(closes, 60) if len(closes) >= 60 else ma20
        prev_ma20 = _sma(closes[:-1], 20) or ma20

        trend = 50.0
        reasons: List[str] = []
        if cur > ma5 > ma20:
            trend += 25.0
            reasons.append("短均多頭排列")
        elif cur > ma20:
            trend += 10.0
            reasons.append("站上月線")
        else:
            trend -= 20.0
            reasons.append("跌破月線")

        if ma20 > prev_ma20:
            trend += 12.0
        if ma20 > ma60:
            trend += 13.0
        else:
            trend -= 10.0
        trend = _clamp(trend)

        rsi = _rsi(closes, 14)
        ret_5d = (cur / closes[-6] - 1.0) if closes[-6] > 0 else 0.0
        ret_10d = (cur / closes[-11] - 1.0) if closes[-11] > 0 else 0.0
        momentum = 50.0
        if 48 <= rsi <= 68:
            momentum += 25.0
            reasons.append(f"RSI({rsi:.0f})健康動能")
        elif rsi > 76:
            momentum -= 15.0
            reasons.append(f"RSI({rsi:.0f})過熱警戒")
        elif rsi < 32:
            momentum -= 20.0
            reasons.append(f"RSI({rsi:.0f})偏弱")

        momentum += _clamp(ret_10d * 250.0, -25.0, 25.0)
        if ret_5d > 0.12:
            momentum -= 10.0
        momentum = _clamp(momentum)

        avg_vol20 = sum(volumes[-21:-1]) / 20.0 if len(volumes) >= 21 else sum(volumes[-20:]) / 20.0
        vol_ratio = (volumes[-1] / avg_vol20) if avg_vol20 > 0 else 1.0
        day_ret = (cur / closes[-2] - 1.0) if closes[-2] > 0 else 0.0
        volume_s = 50.0
        if vol_ratio >= 1.25 and day_ret > 0:
            volume_s += min(40.0, (vol_ratio - 1.0) * 35.0)
            reasons.append(f"量增價漲({vol_ratio:.1f}x)")
        elif vol_ratio >= 1.5 and day_ret < -0.015:
            volume_s -= 30.0
            reasons.append(f"帶量下跌({vol_ratio:.1f}x)")
        elif vol_ratio < 0.7:
            volume_s -= 10.0
        volume_s = _clamp(volume_s)

        vol = _volatility(closes, 20)
        if 0.008 <= vol <= 0.025:
            risk_adj = 85.0
        elif vol < 0.008:
            risk_adj = 65.0
        elif vol <= 0.04:
            risk_adj = 55.0
        else:
            risk_adj = 30.0
            reasons.append(f"波動偏高({vol*100:.1f}%)")

        total = (
            trend * float(self.weights["trend"])
            + momentum * float(self.weights["momentum"])
            + volume_s * float(self.weights["volume"])
            + risk_adj * float(self.weights["risk_adjusted"])
        )
        total = _clamp(total)

        expected_edge = max(0.0, ((total - 50.0) / 50.0) * min(0.045, max(0.012, vol * 1.8)))

        if total >= self.min_buy_score:
            action = "BUY"
        elif total < self.sell_score_threshold:
            action = "SELL"
        else:
            action = "HOLD"

        item = StockScore(
            symbol=symbol,
            name=name,
            asset_type=asset_type,
            close=cur,
            total_score=total,
            trend_score=trend,
            momentum_score=momentum,
            volume_score=volume_s,
            risk_adj_score=risk_adj,
            expected_edge_ratio=expected_edge,
            suggested_action=action,
            reason="、".join(reasons) if reasons else "技術指標中性",
        )
        return _optional_llm_adjust(item, self.llm_cfg)

    def rank_universe(self, history_map: Dict[str, Dict[str, Any]]) -> List[StockScore]:
        scores: List[StockScore] = []
        for sym, info in history_map.items():
            s = self.score_stock(sym, info["name"], info["asset_type"], info["closes"], info["volumes"])
            if s is not None:
                scores.append(s)
        scores.sort(key=lambda x: x.total_score, reverse=True)
        return scores
