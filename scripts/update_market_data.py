#!/usr/bin/env python3
"""Build the public watchlist snapshot without exposing credentials."""

from __future__ import annotations

import datetime as dt
import json
import os
import math
import pathlib
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "watchlist.json"
USER_AGENT = "InnerG-Watchlist/2.0"

SECTORS = [
    {"id": "ai-compute", "name": "AI + Compute"},
    {"id": "platforms", "name": "Platforms + Fintech"},
    {"id": "crypto", "name": "Crypto"},
    {"id": "energy", "name": "Energy + Commodities"},
    {"id": "materials", "name": "Agriculture + Materials"},
    {"id": "industrials", "name": "Industrials + Cyclicals"},
    {"id": "core-funds", "name": "Core Funds"},
]

ASSETS = [
    ("SKHY", "SK hynix ADR", "ai-compute", "SKHY"),
    ("ARM", "Arm Holdings", "ai-compute", "ARM"),
    ("DRAM", "Themes Generative AI ETF", "ai-compute", "DRAM"),
    ("IREN", "IREN Limited", "ai-compute", "IREN"),
    ("MRVL", "Marvell Technology", "ai-compute", "MRVL"),
    ("CRWV", "CoreWeave", "ai-compute", "CRWV"),
    ("WDC", "Western Digital", "ai-compute", "WDC"),
    ("STM", "STMicroelectronics", "ai-compute", "STM"),
    ("HOOD", "Robinhood Markets", "platforms", "HOOD"),
    ("OPEN", "Opendoor Technologies", "platforms", "OPEN"),
    ("ASST", "Strive", "platforms", "ASST"),
    # Watch slot with a pullback plan, not a buy signal. Still +26% over the 20-day MA; plan entry near 132.51 (the 20-day MA). Research only, not financial advice. Added after the Dec 3 2026 cybersecurity sector pop.
    ("FTNT", "Fortinet", "platforms", "FTNT"),
    # Watch slot with a pullback entry plan, not a chase. Rich valuation (EV/sales about 42); plan entry near 227.76 (the 20-day MA). Research only, not financial advice. Added after the Dec 3 2026 cybersecurity sector pop.
    ("CRWD", "CrowdStrike", "platforms", "CRWD"),
    ("ZEC", "Zcash", "crypto", "ZEC-USD"),
    ("HYPE", "Hyperliquid", "crypto", "HYPE"),
    ("BTC", "Bitcoin", "crypto", "BTC-USD"),
    ("SOL", "Solana", "crypto", "SOL-USD"),
    ("USO", "United States Oil Fund", "energy", "USO"),
    ("GSG", "iShares S&P GSCI Commodity Trust", "energy", "GSG"),
    ("OXY", "Occidental Petroleum", "energy", "OXY"),
    ("MTDR", "Matador Resources", "energy", "MTDR"),
    ("COP", "ConocoPhillips", "energy", "COP"),
    ("HAFN", "Hafnia Limited", "energy", "HAFN"),
    ("CORN", "Teucrium Corn Fund", "materials", "CORN"),
    ("CANE", "Teucrium Sugar Fund", "materials", "CANE"),
    ("EMN", "Eastman Chemical", "materials", "EMN"),
    ("LYB", "LyondellBasell Industries", "materials", "LYB"),
    ("OLN", "Olin Corporation", "materials", "OLN"),
    ("NTR", "Nutrien", "materials", "NTR"),
    ("MOS", "The Mosaic Company", "materials", "MOS"),
    ("ALGT", "Allegiant Travel", "industrials", "ALGT"),
    ("BHE", "Benchmark Electronics", "industrials", "BHE"),
    ("CECO", "CECO Environmental", "industrials", "CECO"),
    ("SCHD", "Schwab U.S. Dividend Equity ETF", "core-funds", "SCHD"),
    ("VOO", "Vanguard S&P 500 ETF", "core-funds", "VOO"),
    ("QQQ", "Invesco QQQ Trust", "core-funds", "QQQ"),
    ("VTV", "Vanguard Value ETF", "core-funds", "VTV"),
    ("VTI", "Vanguard Total Stock Market ETF", "core-funds", "VTI"),
    ("FXAIX", "Fidelity 500 Index Fund", "core-funds", "FXAIX"),
]

ETF_SYMBOLS = {"DRAM", "USO", "GSG", "CORN", "CANE", "SCHD", "VOO", "QQQ", "VTV", "VTI"}
MUTUAL_FUND_SYMBOLS = {"FXAIX"}
SECTOR_NAMES = {sector["id"]: sector["name"] for sector in SECTORS}


def asset_type(symbol: str, sector: str) -> str:
    if sector == "crypto":
        return "Crypto"
    if symbol in MUTUAL_FUND_SYMBOLS:
        return "Mutual Fund"
    if symbol in ETF_SYMBOLS:
        return "ETF"
    return "Stock"


def identity(symbol: str, sector: str) -> dict:
    return {"assetType": asset_type(symbol, sector), "category": SECTOR_NAMES[sector]}


def request_json(url: str, body: dict | None = None) -> dict | list:
    data = json.dumps(body).encode() if body else None
    headers = {"User-Agent": USER_AGENT}
    if body:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)


def clean(value):
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def change(current, previous):
    if current is None or previous in (None, 0):
        return None
    return round((current / previous - 1) * 100, 4)


def prior_close(points, target_timestamp):
    candidates = [close for timestamp, close in points if timestamp <= target_timestamp and close is not None]
    return candidates[-1] if candidates else None


def chart_points(points):
    return [[int(ts), round(value, 6)] for ts, value in sorted(dict(points).items())
            if value is not None and math.isfinite(value)]


def history_charts(points, intraday, crypto=False, timezone="America/New_York", now=None):
    now = int(time.time()) if now is None else now
    daily = chart_points(points)
    intraday = chart_points(intraday)
    if intraday:
        if crypto:
            intraday = [point for point in intraday if point[0] >= now - 86400]
        else:
            zone = ZoneInfo(timezone)
            latest = dt.datetime.fromtimestamp(intraday[-1][0], zone).date()
            intraday = [point for point in intraday if dt.datetime.fromtimestamp(point[0], zone).date() == latest]
    if len(intraday) < 2:
        intraday = []
    return {
        "day": {"points": intraday, "label": "Latest 24 hours" if crypto else "Latest trading session", "interval": "5-minute samples"},
        "week": {"points": [point for point in daily if point[0] >= now - 7 * 86400], "label": "Past 7 calendar days", "interval": "Daily samples"},
        "month": {"points": [point for point in daily if point[0] >= now - 30 * 86400], "label": "Past 30 calendar days", "interval": "Daily samples"},
    }


def fill_closed_session(timestamps, closes, price, timezone="America/New_York", now=None):
    """After the 4 PM close, fill a null close on today's daily bar with the latest price."""
    closes = list(closes)
    if not timestamps or price is None or closes[len(timestamps) - 1:len(timestamps)] != [None]:
        return closes
    zone = ZoneInfo(timezone)
    current = dt.datetime.fromtimestamp(time.time() if now is None else now, zone)
    if current.weekday() > 4 or current.time() < dt.time(16, 0):
        return closes
    if dt.datetime.fromtimestamp(timestamps[-1], zone).date() == current.date():
        closes[len(timestamps) - 1] = price
    return closes


def yahoo_asset(symbol, name, sector, provider_symbol):
    encoded = urllib.parse.quote(provider_symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=1y&interval=1d&includePrePost=true&events=div%2Csplits"
    payload = request_json(url)
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    quote = result["indicators"]["quote"][0]
    timestamps = result.get("timestamp", [])
    closes = quote.get("close", [])
    if sector != "crypto":
        closes = fill_closed_session(timestamps, closes, clean(meta.get("regularMarketPrice")), meta.get("exchangeTimezoneName") or "America/New_York")
    points = [(ts, clean(close)) for ts, close in zip(timestamps, closes) if close is not None]
    if not points:
        raise ValueError("No historical prices returned")

    current = clean(meta.get("regularMarketPrice")) or points[-1][1]
    now = int(time.time())
    highs = [clean(value) for value in quote.get("high", []) if value is not None]
    lows = [clean(value) for value in quote.get("low", []) if value is not None]
    day_high = clean(meta.get("regularMarketDayHigh")) or (highs[-1] if highs else current)
    day_low = clean(meta.get("regularMarketDayLow")) or (lows[-1] if lows else current)
    intraday = []
    try:
        recent = request_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=5d&interval=5m&includePrePost=false")["chart"]["result"][0]
        intraday = [(ts, clean(close)) for ts, close in zip(recent.get("timestamp", []), recent["indicators"]["quote"][0].get("close", []))]
    except Exception as exc:
        print(f"{symbol}: intraday unavailable ({type(exc).__name__})")
    return {
        "symbol": symbol, "name": name, "sector": sector, "price": current,
        **identity(symbol, sector),
        "currency": meta.get("currency") or "USD", "dayHigh": day_high, "dayLow": day_low,
        "yearHigh": clean(meta.get("fiftyTwoWeekHigh")) or max(highs + [current]),
        "yearLow": clean(meta.get("fiftyTwoWeekLow")) or min(lows + [current]),
        "weekSeries": [round(point[1], 6) for point in points[-7:]],
        "charts": history_charts(points, intraday, sector == "crypto", meta.get("exchangeTimezoneName") or "America/New_York"),
        "returns": {
            "day": clean(meta.get("regularMarketChangePercent")) or change(current, points[-2][1] if len(points) > 1 else None),
            "week": change(current, prior_close(points, now - 7 * 86400)),
            "month": change(current, prior_close(points, now - 30 * 86400)),
        },
        "historySessions": len(points), "status": "ok",
    }


def hyperliquid_asset(symbol, name, sector, provider_symbol):
    now_ms = int(time.time() * 1000)
    candles = request_json("https://api.hyperliquid.xyz/info", {
        "type": "candleSnapshot",
        "req": {"coin": provider_symbol, "interval": "1d", "startTime": now_ms - 370 * 86400000, "endTime": now_ms},
    })
    points = [(int(item["t"]) // 1000, clean(item["c"])) for item in candles]
    current = points[-1][1]
    highs = [clean(item["h"]) for item in candles]
    lows = [clean(item["l"]) for item in candles]
    intraday = []
    try:
        recent = request_json("https://api.hyperliquid.xyz/info", {"type": "candleSnapshot", "req": {"coin": provider_symbol, "interval": "5m", "startTime": now_ms - 86400000, "endTime": now_ms}})
        intraday = [(int(item["t"]) // 1000, clean(item["c"])) for item in recent]
    except Exception as exc:
        print(f"{symbol}: intraday unavailable ({type(exc).__name__})")
    return {
        "symbol": symbol, "name": name, "sector": sector, "price": current, "currency": "USD",
        **identity(symbol, sector),
        "dayHigh": highs[-1], "dayLow": lows[-1], "yearHigh": max(highs), "yearLow": min(lows),
        "weekSeries": [round(point[1], 6) for point in points[-7:]],
        "charts": history_charts(points, intraday, True),
        "returns": {
            "day": change(current, points[-2][1] if len(points) > 1 else None),
            "week": change(current, prior_close(points, now_ms // 1000 - 7 * 86400)),
            "month": change(current, prior_close(points, now_ms // 1000 - 30 * 86400)),
        },
        "historySessions": len(points), "status": "ok",
    }


def unavailable(symbol, name, sector, message):
    return {
        "symbol": symbol, "name": name, "sector": sector, "price": None, "currency": "USD",
        **identity(symbol, sector),
        "dayHigh": None, "dayLow": None, "yearHigh": None, "yearLow": None,
        "weekSeries": [],
        "charts": history_charts([], []),
        "returns": {"day": None, "week": None, "month": None}, "historySessions": 0,
        "status": "unavailable", "error": message[:120],
    }


def main():
    assets = []
    for symbol, name, sector, provider_symbol in ASSETS:
        try:
            if symbol == "HYPE":
                item = hyperliquid_asset(symbol, name, sector, provider_symbol)
            else:
                item = yahoo_asset(symbol, name, sector, provider_symbol)
        except Exception as exc:
            item = unavailable(symbol, name, sector, str(exc))
        assets.append(item)
        print(f"{symbol}: {item['status']}")
        time.sleep(0.08)

    now = dt.datetime.now(dt.timezone.utc)
    def ranked(items):
        return sorted(
            (item for item in items if item["returns"]["week"] is not None),
            key=lambda item: (-item["returns"]["week"], item["symbol"]),
        )

    # Public snapshot promises only the #1 weekly mover per view. Movers 2-3 are
    # served to verified members by the member-watchlist edge function.
    views = {
        "all": assets,
        "stocks": [a for a in assets if a.get("assetType") != "Crypto"],
        "crypto": [a for a in assets if a.get("assetType") == "Crypto"],
    }
    leaders_by_view = {view: ranked(items)[:1] for view, items in views.items()}
    leaders = leaders_by_view["all"]

    # Optional stricter mode (product decision): hide weekly detail for every
    # asset except the public #1 movers, so ranks 2-3 cannot be derived from the
    # free table. Default keeps today's free weekly charts/returns.
    if os.environ.get("PUBLIC_WEEKLY_DETAIL", "1") == "0":
        public_ids = {item["symbol"] for items in leaders_by_view.values() for item in items}
        for item in assets:
            if item["symbol"] in public_ids:
                continue
            item["returns"]["week"] = None
            item["weekSeries"] = []
            if isinstance(item.get("charts"), dict):
                item["charts"].pop("week", None)

    payload = {
        "generatedAt": now.isoformat().replace("+00:00", "Z"),
        "marketLabel": "Latest scheduled snapshot",
        "sources": ["Yahoo Finance chart data", "Hyperliquid public API"],
        "sectors": SECTORS,
        "assets": assets,
        "leaders": leaders,
        "leadersByView": leaders_by_view,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
