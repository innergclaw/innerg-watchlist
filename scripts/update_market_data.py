#!/usr/bin/env python3
"""Build the public watchlist snapshot without exposing credentials."""

from __future__ import annotations

import datetime as dt
import json
import os
import math
import pathlib
import random
import sys
import time
import urllib.error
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
    ("DRAM", "Roundhill Memory ETF", "ai-compute", "DRAM"),
    ("IREN", "IREN Limited", "ai-compute", "IREN"),
    ("MRVL", "Marvell Technology", "ai-compute", "MRVL"),
    ("CRWV", "CoreWeave", "ai-compute", "CRWV"),
    ("WDC", "Western Digital", "ai-compute", "WDC"),
    ("STM", "STMicroelectronics", "ai-compute", "STM"),
    ("STX", "Seagate Technology", "ai-compute", "STX"),
    ("ANT", "Anthropic", "ai-compute", "ANT"),
    ("AMD", "Advanced Micro Devices", "ai-compute", "AMD"),
    ("HOOD", "Robinhood Markets", "platforms", "HOOD"),
    ("OPEN", "Opendoor Technologies", "platforms", "OPEN"),
    ("SCHW", "Charles Schwab", "platforms", "SCHW"),
    ("NET", "Cloudflare", "platforms", "NET"),
    ("CIBR", "First Trust NASDAQ Cybersecurity ETF", "platforms", "CIBR"),
    ("APP", "AppLovin", "platforms", "APP"),
    ("MSTR", "Strategy", "platforms", "MSTR"),
    ("PURR", "Hyperliquid Strategies", "platforms", "PURR"),
    ("USO", "United States Oil Fund", "energy", "USO"),
    ("GSG", "iShares S&P GSCI Commodity Trust", "energy", "GSG"),
    ("OXY", "Occidental Petroleum", "energy", "OXY"),
    ("MTDR", "Matador Resources", "energy", "MTDR"),
    ("COP", "ConocoPhillips", "energy", "COP"),
    ("AMLP", "Alerian MLP ETF", "energy", "AMLP"),
    ("NLR", "VanEck Uranium and Nuclear ETF", "energy", "NLR"),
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
    ("PAVE", "Global X U.S. Infrastructure Development ETF", "industrials", "PAVE"),
    ("IYT", "iShares U.S. Transportation ETF", "industrials", "IYT"),
    ("GRID", "First Trust NASDAQ Clean Edge Smart Grid Infrastructure ETF", "industrials", "GRID"),
    ("ASTS", "AST SpaceMobile", "industrials", "ASTS"),
    ("RKLB", "Rocket Lab", "industrials", "RKLB"),
    ("SPCX", "SpaceX (Space Exploration Technologies)", "industrials", "SPCX"),
    ("SGI", "Somnigroup International", "industrials", "SGI"),
    ("IYZ", "iShares U.S. Telecommunications ETF", "industrials", "IYZ"),
    ("PHO", "Invesco Water Resources ETF", "industrials", "PHO"),
    ("XLU", "Utilities Select Sector SPDR Fund", "industrials", "XLU"),
    ("CUE", "Cue Biopharma", "industrials", "CUE"),
    ("KYMR", "Kymera Therapeutics", "industrials", "KYMR"),
    ("SCHD", "Schwab U.S. Dividend Equity ETF", "core-funds", "SCHD"),
    ("VOO", "Vanguard S&P 500 ETF", "core-funds", "VOO"),
    ("QQQ", "Invesco QQQ Trust", "core-funds", "QQQ"),
    ("VTV", "Vanguard Value ETF", "core-funds", "VTV"),
    ("VTI", "Vanguard Total Stock Market ETF", "core-funds", "VTI"),
    ("QQQM", "Invesco NASDAQ 100 ETF", "core-funds", "QQQM"),
    ("MN", "Corgi MANGOS ETF", "core-funds", "MN"),
    ("ZCSH", "The Zcash ETF", "core-funds", "ZCSH"),
]

# The public list mirrors the Robinhood Trading Desk 56. The crypto sector stays
# defined but empty on purpose. ZCSH is a fund that holds Zcash, so it sits in
# core-funds as an ETF; asset_type() only returns "Crypto" for the crypto sector.
ETF_SYMBOLS = {
    "DRAM", "USO", "GSG", "CORN", "CANE", "SCHD", "VOO", "QQQ", "VTV", "VTI",
    "PAVE", "AMLP", "IYT", "IYZ", "CIBR", "GRID", "NLR", "PHO", "XLU", "QQQM", "MN", "ZCSH",
}
MUTUAL_FUND_SYMBOLS: set[str] = set()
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


# Yahoo rate limits (HTTP 429), gateway errors, and dropped connections are
# transient. Retry those with exponential backoff and jitter, and honor a
# Retry-After that is a small number of seconds. Permanent client errors such
# as 404 are not retried. Every failure is logged with status and reason so a
# provider outage is visible in the GitHub Actions log.
RETRY_STATUSES = {408, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 5
BASE_DELAY_SECONDS = 2.0
MAX_DELAY_SECONDS = 30.0
# Set after a quote request exhausts its transient retries. Later quote requests
# are tried once and logged, without another backoff cycle, so a provider-wide
# outage does not sleep through every symbol. A later success clears it.
provider_backoff_exhausted = False


def describe_fetch_error(exc: BaseException) -> str:
    """Status and reason for a quote-fetch failure, safe to print and store."""
    if isinstance(exc, urllib.error.HTTPError):
        reason = str(getattr(exc, "reason", "") or getattr(exc, "msg", "") or "").strip()
        return f"HTTP {exc.code} {reason}".strip()
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            return f"timeout: {reason}"
        return f"network error: {reason}"
    if isinstance(exc, TimeoutError):
        return f"timeout: {exc}"
    if isinstance(exc, json.JSONDecodeError):
        return f"bad payload: {exc.msg}"
    text = str(exc).strip()
    if isinstance(exc, ValueError) and text.lower().startswith("bad payload"):
        return text
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def log_fetch_failure(exc: BaseException, url: str, retry: str | None = None) -> None:
    message = f"Quote fetch failed: {describe_fetch_error(exc)} url={url}"
    if retry:
        message = f"{message}; {retry}"
    print(message, file=sys.stderr)


def retry_after_value(exc: urllib.error.HTTPError) -> str | None:
    headers = getattr(exc, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get("Retry-After")
    except Exception:
        return None
    return None if value is None else str(value)


def retry_delay(attempt: int, retry_after: str | None = None) -> float:
    """Wait before retry number attempt (0-based): 2, 4, 8, 16s plus up to 50% jitter.

    A Retry-After between 0 and 30 seconds replaces that base and adds up to 1s of jitter.
    Larger, negative, or non-numeric values fall back to the exponential delay.
    """
    if retry_after:
        try:
            seconds = float(retry_after.strip())
        except (TypeError, ValueError, AttributeError):
            seconds = None
        if seconds is not None and 0 < seconds <= MAX_DELAY_SECONDS:
            return seconds + random.uniform(0, 1)
    delay = min(MAX_DELAY_SECONDS, BASE_DELAY_SECONDS * (2 ** attempt))
    return delay + random.uniform(0, delay / 2)


def request_json(url: str, body: dict | None = None, *, outage_sensitive: bool = True) -> dict | list:
    """GET or POST JSON. Transient failures retry unless the provider is already down.

    outage_sensitive requests (the daily quote) trip provider_backoff_exhausted
    when their retries run out, and clear it on success. Intraday passes False so
    a missing intraday series cannot skip retries for the next symbol's quote.
    """
    global provider_backoff_exhausted
    data = json.dumps(body).encode() if body else None
    headers = {"User-Agent": USER_AGENT}
    if body:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    attempts = 1 if outage_sensitive and provider_backoff_exhausted else MAX_ATTEMPTS
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            retryable = exc.code in RETRY_STATUSES
            last = attempt >= attempts - 1
            if retryable and last and outage_sensitive:
                provider_backoff_exhausted = True
            if not retryable or last:
                note = None
                if attempts == 1 and retryable:
                    note = "provider backoff already exhausted; not retrying"
                log_fetch_failure(exc, url, retry=note)
                raise
            delay = retry_delay(attempt, retry_after_value(exc))
            log_fetch_failure(
                exc, url, retry=f"retry {attempt + 1}/{MAX_ATTEMPTS - 1} in {delay:.1f}s"
            )
            time.sleep(delay)
            continue
        except (urllib.error.URLError, TimeoutError) as exc:
            last = attempt >= attempts - 1
            if last and outage_sensitive:
                provider_backoff_exhausted = True
            if last:
                note = "provider backoff already exhausted; not retrying" if attempts == 1 else None
                log_fetch_failure(exc, url, retry=note)
                raise
            delay = retry_delay(attempt)
            log_fetch_failure(
                exc, url, retry=f"retry {attempt + 1}/{MAX_ATTEMPTS - 1} in {delay:.1f}s"
            )
            time.sleep(delay)
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            log_fetch_failure(exc, url)
            raise
        if outage_sensitive:
            provider_backoff_exhausted = False
        return payload
    raise RuntimeError(f"Quote fetch ended without a response url={url}")


def chart_result(payload):
    """Return the first Yahoo chart result, or raise ValueError for a bad payload."""
    if not isinstance(payload, dict):
        raise ValueError("bad payload: response was not a JSON object")
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise ValueError("bad payload: missing chart object")
    result = chart.get("result")
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        error = chart.get("error") if isinstance(chart.get("error"), dict) else {}
        detail = error.get("description") or error.get("code") or "missing chart result"
        raise ValueError(f"bad payload: {detail}")
    return result[0]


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
    result = chart_result(request_json(url))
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
        recent = chart_result(request_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=5d&interval=5m&includePrePost=false",
            outage_sensitive=False,
        ))
        intraday = [(ts, clean(close)) for ts, close in zip(recent.get("timestamp", []), recent["indicators"]["quote"][0].get("close", []))]
    except Exception as exc:
        print(f"{symbol}: intraday unavailable: {describe_fetch_error(exc)}", file=sys.stderr)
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


# A provider-wide failure must not replace the published snapshot. On Dec 10,
# Dec 15, and Dec 18, 2026 every symbol came back unavailable, the script still
# exited 0, and the closing report then crashed because the new file had no
# sessions. Half the list unavailable is treated as that same outage: normal
# runs have had zero unavailable symbols, and publishing a mostly empty board
# would blank the public charts. Below the threshold, a failed symbol keeps its
# last good record and is marked stale.
OUTAGE_UNAVAILABLE_SHARE = 0.5


class SnapshotOutage(RuntimeError):
    pass


def load_previous(path: pathlib.Path) -> dict:
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return previous if isinstance(previous, dict) else {}


def guard_outage(assets: list[dict], previous: dict) -> list[dict]:
    """Return assets to publish, carrying forward last good records for failures.

    Raises SnapshotOutage when half or more of the assets are unavailable, so
    the caller can keep the previous snapshot and closing report.
    """
    if not assets:
        raise SnapshotOutage("No assets were fetched")
    failed = [item for item in assets if item.get("status") != "ok"]
    share = len(failed) / len(assets)
    if share >= OUTAGE_UNAVAILABLE_SHARE:
        reasons = sorted({item.get("error", "") for item in failed if item.get("error")})
        detail = "; ".join(reasons)[:500] or "unknown"
        raise SnapshotOutage(
            f"{len(failed)}/{len(assets)} assets unavailable after retries ({share:.0%}). Reasons: {detail}"
        )
    previous_ok = {
        item.get("symbol"): item
        for item in previous.get("assets", [])
        if isinstance(item, dict) and item.get("status") == "ok" and item.get("symbol")
    }
    merged = []
    for item in assets:
        if item.get("status") != "ok" and item.get("symbol") in previous_ok:
            carried = json.loads(json.dumps(previous_ok[item["symbol"]]))
            carried["stale"] = True
            carried["staleReason"] = item.get("error") or "unavailable"
            print(f"{item['symbol']}: unavailable this run; kept previous good record")
            merged.append(carried)
        else:
            merged.append(item)
    return merged


def publish_json(path: pathlib.Path, payload: dict) -> None:
    """Replace path atomically so a failed write cannot truncate the last good file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main():
    global provider_backoff_exhausted
    provider_backoff_exhausted = False
    assets = []
    for symbol, name, sector, provider_symbol in ASSETS:
        try:
            item = yahoo_asset(symbol, name, sector, provider_symbol)
        except Exception as exc:
            reason = describe_fetch_error(exc)
            print(f"{symbol}: quote fetch failed: {reason}", file=sys.stderr)
            item = unavailable(symbol, name, sector, reason)
        assets.append(item)
        if item["status"] == "ok":
            print(f"{symbol}: ok")
        else:
            print(f"{symbol}: unavailable: {item['error']}")
        time.sleep(0.08)

    previous = load_previous(OUTPUT)
    try:
        assets = guard_outage(assets, previous)
    except SnapshotOutage as exc:
        message = (
            f"Snapshot outage: {exc}. "
            "Keeping last good data/watchlist.json and data/closing-report.json."
        )
        print(message, file=sys.stderr)
        print(f"::error::{message}")
        raise SystemExit(1)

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
        "sources": ["Yahoo Finance chart data"],
        "sectors": SECTORS,
        "assets": assets,
        "leaders": leaders,
        "leadersByView": leaders_by_view,
    }
    publish_json(OUTPUT, payload)


if __name__ == "__main__":
    main()
