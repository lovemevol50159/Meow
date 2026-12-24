from __future__ import annotations

import datetime as dt
import math
import random
from typing import Any, Dict, List


def generate_trading_dates(start_date: dt.date, num_days: int, holidays: set[str]) -> List[dt.date]:
    dates: List[dt.date] = []
    cur = start_date
    while len(dates) < num_days:
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            dates.append(cur)
        cur += dt.timedelta(days=1)
    return dates


def generate_synthetic_market(
    universe: List[Dict[str, Any]],
    num_days: int = 120,
    start_date: dt.date = dt.date(2026, 6, 1),
    holidays: set[str] | None = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    離線合成市場產生器（純測試程式流程與風控邏輯使用，非真實台股報酬）。
    內建三種階段行情：震盪暖機 → 輪動上漲 → 回檔壓力測試。
    """
    rng = random.Random(seed)
    dates = generate_trading_dates(start_date, num_days, holidays or set())

    base_prices = {
        "2330": 980.0, "2317": 195.0, "2454": 1280.0, "2308": 390.0, "2382": 290.0,
        "3231": 115.0, "2881": 88.0, "2882": 66.0, "2603": 210.0, "0050": 185.0,
    }
    base_vols = {
        "2330": 28_000_000, "2317": 55_000_000, "2454": 8_000_000, "2308": 7_500_000,
        "2382": 19_000_000, "3231": 32_000_000, "2881": 24_000_000, "2882": 21_000_000,
        "2603": 16_000_000, "0050": 12_000_000,
    }

    series: Dict[str, Dict[str, Any]] = {}
    for idx, item in enumerate(universe):
        sym = item["symbol"]
        price = base_prices.get(sym, 100.0 + idx * 20.0)
        vol0 = base_vols.get(sym, 10_000_000)
        closes: List[float] = []
        volumes: List[float] = []
        drift_bias = rng.uniform(-0.0004, 0.0012)
        vol_scale = 0.011 if item["asset_type"] == "etf" else rng.uniform(0.015, 0.029)
        prev_ret = 0.0

        for d in range(num_days):
            if d < 35:
                regime_drift = 0.0003
            elif d < 80:
                phase = math.sin((d + idx * 7) / 9.0) * 0.0032
                regime_drift = 0.0014 + phase
            elif d < 100:
                regime_drift = -0.0038
            else:
                regime_drift = 0.0018

            raw_ret = regime_drift + drift_bias + 0.16 * prev_ret + rng.gauss(0, vol_scale)
            raw_ret = max(-0.098, min(0.098, raw_ret))
            price = round(max(10.0, price * (1.0 + raw_ret)), 2)
            prev_ret = raw_ret

            vol_mult = rng.lognormvariate(0.0, 0.35) * (1.0 + abs(raw_ret) * 18.0)
            volumes.append(round(vol0 * vol_mult))
            closes.append(price)

        series[sym] = {
            "name": item["name"],
            "asset_type": item["asset_type"],
            "closes": closes,
            "volumes": volumes,
        }

    return {"dates": dates, "series": series, "source": "SYNTHETIC_DEMO"}


def fetch_yfinance_market(universe: List[Dict[str, Any]], period: str = "6mo") -> Dict[str, Any]:
    """
    透過 yfinance 抓取真實台股歷史日線（需另外 pip install yfinance）。
    注意：台灣上市股票代碼加上 .TW，上櫃股票則需改為 .TWO。
    """
    try:
        import yfinance as yf  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "尚未安裝 yfinance。請先執行: pip install -r requirements.txt\n"
            "或使用 --mode demo 離線測試模式（免安裝任何套件）。"
        ) from exc

    raw_data: Dict[str, Dict[dt.date, tuple[float, float]]] = {}
    all_dates: set[dt.date] = set()

    for item in universe:
        sym = item["symbol"]
        ticker = sym if "." in sym else f"{sym}.TW"
        df = yf.download(ticker, period=period, interval="1d", auto_adjust=False, progress=False)
        if df is None or df.empty:
            continue
        if hasattr(df.columns, "levels"):
            df.columns = [c[0] for c in df.columns]
        per_day: Dict[dt.date, tuple[float, float]] = {}
        for ts, row in df.iterrows():
            d = ts.date()
            close_val = float(row["Close"])
            vol_val = float(row["Volume"])
            if math.isnan(close_val) or close_val <= 0:
                continue
            per_day[d] = (round(close_val, 2), max(0.0, vol_val))
            all_dates.add(d)
        raw_data[sym] = per_day

    dates = sorted(all_dates)
    if not dates:
        raise RuntimeError("無法取得任何台股行情資料，請檢查網路連線或代碼設定。")

    series: Dict[str, Dict[str, Any]] = {}
    for item in universe:
        sym = item["symbol"]
        if sym not in raw_data:
            continue
        closes: List[float] = []
        volumes: List[float] = []
        last_close = None
        for d in dates:
            if d in raw_data[sym]:
                last_close, vol = raw_data[sym][d]
                closes.append(last_close)
                volumes.append(vol)
            elif last_close is not None:
                closes.append(last_close)
                volumes.append(0.0)
            else:
                closes.append(0.0)
                volumes.append(0.0)
        if any(c > 0 for c in closes):
            series[sym] = {
                "name": item["name"],
                "asset_type": item["asset_type"],
                "closes": closes,
                "volumes": volumes,
            }

    return {"dates": dates, "series": series, "source": "YFINANCE_LIVE"}
