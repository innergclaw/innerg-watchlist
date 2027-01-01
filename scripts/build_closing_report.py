#!/usr/bin/env python3
"""Create the public closing report and its shareable graphic."""

from __future__ import annotations

import datetime as dt
import json
import math
import pathlib
import sys
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
WATCHLIST = ROOT / "data" / "watchlist.json"
REPORT = ROOT / "data" / "closing-report.json"
GRAPHIC = ROOT / "assets" / "innerg-closing-bell.png"
CANVAS_FONT_DIR = pathlib.Path("/Users/nasirrm/.codex/skills/canvas-design/canvas-fonts")
DEJAVU_FONT_DIR = pathlib.Path("/usr/share/fonts/truetype/dejavu")


def font_paths() -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    if CANVAS_FONT_DIR.is_dir():
        return (
            CANVAS_FONT_DIR / "Outfit-Regular.ttf",
            CANVAS_FONT_DIR / "Outfit-Bold.ttf",
            CANVAS_FONT_DIR / "RedHatMono-Bold.ttf",
        )
    return (
        DEJAVU_FONT_DIR / "DejaVuSans.ttf",
        DEJAVU_FONT_DIR / "DejaVuSans-Bold.ttf",
        DEJAVU_FONT_DIR / "DejaVuSansMono-Bold.ttf",
    )


def dated_closes(asset: dict, through: dt.date) -> list[tuple[dt.date, float]]:
    closes = []
    for timestamp, value in asset.get("charts", {}).get("month", {}).get("points", []):
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            continue
        date = dt.datetime.fromtimestamp(timestamp, ZoneInfo("America/New_York")).date()
        if date <= through:
            closes.append((date, float(value)))
    return closes


def report_item(asset: dict, price: float, change: float) -> dict:
    return {
        "symbol": asset["symbol"],
        "name": asset["name"],
        "sector": asset["sector"],
        "price": round(price, 4),
        "currency": asset.get("currency") or "USD",
        "changePercent": round(change, 4),
    }


def latest_completed_market_date(assets: list[dict], now: dt.datetime) -> dt.date:
    eastern = now.astimezone(ZoneInfo("America/New_York"))
    through = eastern.date()
    if eastern.weekday() < 5 and eastern.time() < dt.time(16, 0):
        through -= dt.timedelta(days=1)
    while through.weekday() > 4:
        through -= dt.timedelta(days=1)
    dates = [points[-1][0] for asset in assets if asset.get("sector") != "crypto" if (points := dated_closes(asset, through))]
    if not dates:
        raise ValueError("No completed market session is available")
    return max(dates)


def rank_assets(assets: list[dict], market_date: dt.date) -> tuple[list[dict], list[dict]]:
    ranked = []
    for asset in assets:
        if asset.get("sector") == "crypto" or asset.get("status") != "ok":
            continue
        points = dated_closes(asset, market_date)
        if len(points) < 2 or points[-1][0] != market_date or points[-2][1] == 0:
            continue
        change = (points[-1][1] / points[-2][1] - 1) * 100
        ranked.append((asset, points[-1][1], change))
    ranked.sort(key=lambda row: row[2], reverse=True)
    gainers = ranked[:5]
    gainers_symbols = {row[0]["symbol"] for row in gainers}
    losers = [row for row in reversed(ranked) if row[0]["symbol"] not in gainers_symbols][:5]
    if len(gainers) != 5 or len(losers) != 5:
        raise ValueError("At least ten eligible non-crypto assets are required")
    return [report_item(*row) for row in gainers], [report_item(*row) for row in losers]


def fit(draw, text: str, font_path: pathlib.Path, size: int, max_width: int):
    while size > 16:
        font = ImageFont.truetype(str(font_path), size)
        if draw.textbbox((0, 0), text, font=font)[2] <= max_width:
            return font
        size -= 1
    return ImageFont.truetype(str(font_path), size)


def truncate(draw, text: str, font, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    shortened = text
    while shortened and draw.textlength(shortened + "…", font=font) > max_width:
        shortened = shortened[:-1]
    return shortened.rstrip() + "…"


def render_graphic(report: dict) -> None:
    from PIL import Image, ImageDraw, ImageFont

    width, height = 1600, 900
    image = Image.new("RGB", (width, height), "#151513")
    draw = ImageDraw.Draw(image)
    regular, bold, mono = font_paths()
    title = ImageFont.truetype(str(bold), 66)
    eyebrow = ImageFont.truetype(str(mono), 22)
    section = ImageFont.truetype(str(bold), 30)
    ticker = ImageFont.truetype(str(mono), 27)
    value = ImageFont.truetype(str(mono), 24)
    small = ImageFont.truetype(str(regular), 20)

    draw.rectangle((0, 0, 24, height), fill="#caff37")
    draw.text((76, 55), "INNERG MARKET PULSE", font=eyebrow, fill="#caff37")
    draw.text((76, 98), "Closing Bell Snapshot", font=title, fill="#f5f5ef")
    market_date = dt.date.fromisoformat(report["marketDate"]).strftime("%B %d, %Y").replace(" 0", " ")
    draw.text((78, 184), f"U.S. MARKET CLOSE  /  {market_date.upper()}", font=eyebrow, fill="#a8a89f")

    columns = [(76, "TOP 5 PERFORMERS", report["gainers"], "#caff37"), (824, "BOTTOM 5 PERFORMERS", report["losers"], "#ff8d82")]
    for x, heading, items, accent in columns:
        draw.rounded_rectangle((x, 255, x + 700, 760), radius=22, fill="#20201d", outline="#3c3c36", width=2)
        draw.text((x + 34, 286), heading, font=section, fill=accent)
        for index, item in enumerate(items):
            y = 355 + index * 77
            if index:
                draw.line((x + 34, y - 14, x + 666, y - 14), fill="#3c3c36", width=1)
            draw.text((x + 34, y), str(index + 1).zfill(2), font=small, fill="#74746c")
            draw.text((x + 82, y - 5), item["symbol"], font=ticker, fill="#f5f5ef")
            name_font = fit(draw, item["name"], regular, 18, 190)
            display_name = truncate(draw, item["name"], name_font, 190)
            draw.text((x + 190, y + 1), display_name, font=name_font, fill="#aaa9a1")
            price = f"${item['price']:,.2f}"
            draw.text((x + 478, y), price, font=value, fill="#deded6", anchor="ra")
            change = f"{item['changePercent']:+.2f}%"
            draw.text((x + 650, y), change, font=value, fill=accent, anchor="ra")

    draw.text((76, 804), "EACH GROUP CAN INCLUDE BOTH GAINERS AND LOSERS", font=small, fill="#aaa9a1")
    draw.text((76, 840), "RANKED BY REGULAR-SESSION DAILY % CHANGE  •  CRYPTO EXCLUDED", font=small, fill="#aaa9a1")
    draw.text((1524, 818), "RESEARCH ONLY", font=eyebrow, fill="#caff37", anchor="ra")
    GRAPHIC.parent.mkdir(parents=True, exist_ok=True)
    temporary = GRAPHIC.with_name(f".{GRAPHIC.name}.tmp.png")
    try:
        image.save(temporary, format="PNG", optimize=True)
        temporary.replace(GRAPHIC)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> None:
    snapshot = json.loads(WATCHLIST.read_text(encoding="utf-8"))
    generated = dt.datetime.now(dt.timezone.utc)
    try:
        market_date = latest_completed_market_date(snapshot["assets"], generated)
        gainers, losers = rank_assets(snapshot["assets"], market_date)
    except ValueError as exc:
        # An all-unavailable snapshot has no completed session. Leave the published
        # report and graphic alone instead of raising (run 50425444362 crashed here
        # after Yahoo returned nothing for every symbol).
        print(
            f"Closing report unchanged: {exc}. "
            "Keeping the last good data/closing-report.json and graphic.",
            file=sys.stderr,
        )
        return
    payload = {
        "marketDate": market_date.isoformat(),
        "generatedAt": generated.isoformat().replace("+00:00", "Z"),
        "universe": "Public INNERG watchlist, excluding crypto",
        "method": "Regular-session daily percentage change",
        "gainers": gainers,
        "losers": losers,
        "sources": snapshot.get("sources", []),
        "disclaimer": "Research and education only. Prices can be delayed.",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temporary = REPORT.with_name(f".{REPORT.name}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temporary.replace(REPORT)
    finally:
        if temporary.exists():
            temporary.unlink()
    render_graphic(payload)
    print(f"Built {display_path(REPORT)} and {display_path(GRAPHIC)}")


def display_path(path: pathlib.Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    main()
