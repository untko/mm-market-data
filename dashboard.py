#!/usr/bin/env python3
"""Generate the static SVG dashboard embedded in the repository README."""
from __future__ import annotations

import csv
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

import fuel_history

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
OUTPUT_PATH = ROOT / "dashboard" / "market-trends.svg"

WIDTH = 1200
HEIGHT = 920
MIN_TREND_POINTS = 8
YANGON_TZ = timezone(timedelta(hours=6, minutes=30))
CASH_CURRENCIES = ("USD", "GBP", "EUR", "JPY", "CNY")
TREND_Y = 493

BACKGROUND = "#f3f2ec"
BLUE = "#126e66"
ORANGE = "#b45837"
TEAL = "#70807b"
DIESEL = "#52667b"


@dataclass(frozen=True)
class TrendSeries:
    label: str
    points: list[tuple[datetime, float]]
    color: str
    dash: str | None = None


@dataclass(frozen=True)
class DashboardModel:
    latest: dict
    updated: datetime
    market: dict
    official: dict
    retail_cash: dict
    fuel: dict
    fx_updated: datetime | None
    thb_updated: datetime | None
    cash_updated: datetime | None
    fuel_as_of: date | None
    fx_history: list[tuple[datetime, list[float]]]
    cash_history: dict[str, list[tuple[datetime, float]]]
    fuel_history: list[tuple[datetime, list[float]]]
    fuel_provenance: Counter[str]


def _number(value, decimals: int = 0) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.{decimals}f}"


def _utc_datetime(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=timezone.utc)
    return timestamp


def _read_history(path: Path, fields: list[str]) -> list[tuple[datetime, list[float]]]:
    if not path.exists():
        return []
    points = []
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                timestamp = _utc_datetime(row["ts_utc"])
                values = [float(row[field]) for field in fields]
            except (KeyError, TypeError, ValueError):
                continue
            points.append((timestamp, values))
    return points


def _window(points, end: datetime, days: int = 30):
    start = end - timedelta(days=days)
    return [point for point in points if start <= point[0] <= end]


def _read_cash_buy_history(
    path: Path, end: datetime, days: int = 30
) -> dict[str, list[tuple[datetime, float]]]:
    history = {currency: [] for currency in CASH_CURRENCIES}
    if not path.exists():
        return history
    start = end - timedelta(days=days)
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                timestamp = _utc_datetime(row["ts_utc"])
            except (KeyError, TypeError, ValueError):
                continue
            if not start <= timestamp <= end:
                continue
            for currency in CASH_CURRENCIES:
                try:
                    value = float(row[f"{currency.lower()}_buy_thb_per_unit"])
                except (KeyError, TypeError, ValueError):
                    continue
                history[currency].append((timestamp, value))
    for points in history.values():
        points.sort(key=lambda point: point[0])
    return history


def _load_dashboard_model(data_dir: Path) -> DashboardModel:
    latest = json.loads((data_dir / "latest.json").read_text(encoding="utf-8"))
    updated = _utc_datetime(latest["updated_at_utc"])
    exchange_path = data_dir / "exchange_rates.json"
    if exchange_path.exists():
        try:
            exchange_rates = json.loads(exchange_path.read_text())
        except (json.JSONDecodeError, OSError):
            exchange_rates = {}
    else:
        exchange_rates = {}
    if not isinstance(exchange_rates, dict):
        exchange_rates = {}

    def fx_section_updated(section: str) -> datetime | None:
        section_payloads = [((latest.get("fx") or {}).get(section) or {})]
        section_payloads.append((exchange_rates.get(section) or {}))

        timestamp_fields = (
            ("source_updated_at_utc", "collected_at_utc")
            if section == "retail_cash"
            else ("collected_at_utc",)
        )
        for item in section_payloads:
            for field in timestamp_fields:
                value = item.get(field)
                if value:
                    try:
                        return _utc_datetime(value)
                    except (TypeError, ValueError):
                        continue
        return None

    def thb_market_updated() -> datetime | None:
        market_payloads = [
            ((latest.get("fx") or {}).get("market") or {}),
            (exchange_rates.get("market") or {}),
        ]
        for item in market_payloads:
            if "thb_collected_at_utc" in item:
                value = item.get("thb_collected_at_utc")
                if value:
                    try:
                        return _utc_datetime(value)
                    except (TypeError, ValueError):
                        continue
                return None

            if item.get("THB_MMK") is None:
                continue
            value = item.get("collected_at_utc")
            if value:
                try:
                    return _utc_datetime(value)
                except (TypeError, ValueError):
                    continue
        return None

    def fuel_source_date() -> date | None:
        value = (latest.get("fuel") or {}).get("as_of")
        path = data_dir / "fuel.json"
        if value is None and path.exists():
            try:
                value = json.loads(path.read_text()).get("as_of")
            except (AttributeError, TypeError, json.JSONDecodeError):
                pass
        try:
            return date.fromisoformat(str(value)[:10]) if value else None
        except ValueError:
            return None

    window_start = updated - timedelta(days=30)
    fx_history = _window(
        _read_history(data_dir / "history" / "exchange_rates.csv", ["usd_mmk_market"]),
        updated,
    )
    latest_market = (latest.get("fx") or {}).get("market") or {}
    latest_market_timestamp = latest_market.get("collected_at_utc")
    if latest_market_timestamp and latest_market.get("USD_MMK") is not None:
        try:
            latest_market_point = (
                _utc_datetime(latest_market_timestamp),
                [float(latest_market["USD_MMK"])],
            )
        except (TypeError, ValueError):
            latest_market_point = None
        if latest_market_point:
            timestamp = latest_market_point[0]
            if (
                window_start <= timestamp <= updated
                and not any(timestamp == point[0] for point in fx_history)
            ):
                fx_history.append(latest_market_point)
                fx_history.sort(key=lambda point: point[0])
    cash_history = _read_cash_buy_history(
        data_dir / "history" / "superrich_thailand.csv", updated
    )
    latest_cash = (latest.get("fx") or {}).get("retail_cash") or {}
    latest_cash_timestamp = latest_cash.get("collected_at_utc")
    if latest_cash_timestamp:
        try:
            cash_timestamp = _utc_datetime(latest_cash_timestamp)
        except (TypeError, ValueError):
            cash_timestamp = None
        if cash_timestamp and window_start <= cash_timestamp <= updated:
            for currency in CASH_CURRENCIES:
                quote = (latest_cash.get("quotes") or {}).get(currency) or {}
                buying = quote.get("buy_thb_per_unit")
                try:
                    cash_value = float(buying)
                except (TypeError, ValueError):
                    continue
                if not any(
                    cash_timestamp == point[0] for point in cash_history[currency]
                ):
                    cash_history[currency].append((cash_timestamp, cash_value))
                    cash_history[currency].sort(key=lambda point: point[0])
    fuel_points = [
        point
        for point in fuel_history.read_max_energy_points(
            data_dir / "history" / "fuel.csv", source_timezone=YANGON_TZ
        )
        if window_start <= point.source_timestamp <= updated
    ]
    fx_updated = fx_section_updated("market")
    thb_updated = thb_market_updated()
    cash_updated = fx_section_updated("retail_cash")
    return DashboardModel(
        latest=latest,
        updated=updated,
        market=(latest.get("fx") or {}).get("market") or {},
        official=(latest.get("fx") or {}).get("official_reference") or {},
        retail_cash=(latest.get("fx") or {}).get("retail_cash") or {},
        fuel=latest.get("fuel") or {},
        fx_updated=fx_updated.astimezone(YANGON_TZ) if fx_updated else None,
        thb_updated=thb_updated.astimezone(YANGON_TZ) if thb_updated else None,
        cash_updated=cash_updated.astimezone(YANGON_TZ) if cash_updated else None,
        fuel_as_of=fuel_source_date(),
        fx_history=fx_history,
        cash_history=cash_history,
        fuel_history=[
            (point.source_timestamp, [point.gasoline_95_mmk, point.diesel_mmk])
            for point in fuel_points
        ],
        fuel_provenance=Counter(point.provenance for point in fuel_points),
    )


def _text(x, y, content, css_class="", anchor="start") -> str:
    return (
        f'<text x="{x}" y="{y}" class="{css_class}" '
        f'text-anchor="{anchor}">{escape(str(content))}</text>'
    )


def _source_freshness(
    source_updated: datetime | None,
    dashboard_updated: datetime,
    cadence: timedelta,
    fresh_note: str,
    fresh_label: str,
) -> tuple[str, str]:
    if source_updated is None:
        return f"{fresh_label} · observation time unavailable", "unknown"

    timestamp = source_updated.astimezone(YANGON_TZ)
    age = dashboard_updated.astimezone(YANGON_TZ) - timestamp
    if age < timedelta(0):
        return f"{fresh_label} · observation time unverified", "unknown"
    if age > cadence:
        return f"Stale · last {timestamp.strftime('%d %b %Y, %H:%M MMT')}", "stale"

    return fresh_note.format(timestamp=timestamp.strftime("%d %b %H:%M MMT")), ""


def _sparkline(
    points: list[tuple[datetime, float]], x: float, y: float, width: float, height: float
) -> str:
    if not points:
        return _text(x, y + height / 2 + 4, "—", "cash-sparkline-empty")
    timestamps = [point[0] for point in points]
    values = [point[1] for point in points]
    min_time, max_time = min(timestamps), max(timestamps)
    min_value, max_value = min(values), max(values)
    value_padding = (max_value - min_value) * 0.18 or max(abs(min_value) * 0.01, 0.001)
    low, high = min_value - value_padding, max_value + value_padding

    def x_for_timestamp(timestamp):
        span = (max_time - min_time).total_seconds() or 1
        return x + (timestamp - min_time).total_seconds() / span * width

    def y_for_value(value):
        return y + (high - value) / (high - low) * height

    coords = " ".join(
        f"{x_for_timestamp(timestamp):.1f},{y_for_value(value):.1f}"
        for timestamp, value in points
    )
    last_timestamp, last_value = points[-1]
    last_x = x_for_timestamp(last_timestamp)
    last_y = y_for_value(last_value)
    return "".join(
        [
            f'<line x1="{x}" y1="{y + height:.1f}" x2="{x + width}" '
            f'y2="{y + height:.1f}" class="sparkline-baseline"/>',
            f'<polyline points="{coords}" fill="none" class="sparkline"/>',
            f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="2.5" class="sparkline-dot"/>',
        ]
    )


def _cash_fx_panel(
    retail_cash: dict,
    collected_at: datetime | None,
    dashboard_updated: datetime,
    cash_history: dict[str, list[tuple[datetime, float]]],
) -> str:
    y = 300
    quotes = retail_cash.get("quotes") or {}
    freshness, freshness_class = _source_freshness(
        collected_at,
        dashboard_updated,
        timedelta(hours=24),
        "Daily · {timestamp}",
        "Daily",
    )
    if not quotes:
        freshness, freshness_class = "Daily · unavailable", "unknown"
    parts = [
        _text(40, y + 28, "SuperRich Thailand cash FX", "section-title"),
        _text(
            40,
            y + 51,
            "THB per foreign currency unit · buy price · 30-day sparkline",
            "panel-subtitle",
        ),
        _text(
            1160,
            y + 28,
            freshness,
            f"freshness {freshness_class}".strip(),
            "end",
        ),
        f'<line x1="40" y1="{y + 66}" x2="1160" y2="{y + 66}" class="rule"/>',
    ]
    cell_width = 224
    for index, currency in enumerate(CASH_CURRENCIES):
        quote = quotes.get(currency) or {}
        x = 40 + index * cell_width
        if index:
            separator_x = x - 16
            parts.append(
                f'<line x1="{separator_x}" y1="{y + 78}" x2="{separator_x}" '
                f'y2="{y + 158}" class="rule"/>'
            )
        pair = str(quote.get("pair") or f"{currency}/THB").replace("/", " / ")
        buying = quote.get("buy_thb_per_unit")
        decimals = 4 if currency == "JPY" else 2
        parts.extend(
            [
                _text(x, y + 92, pair, "cash-pair"),
                _text(
                    x,
                    y + 122,
                    f"Buy {_number(buying, decimals)}",
                    "cash-value",
                ),
                _sparkline(cash_history.get(currency, []), x, y + 132, cell_width - 32, 24),
            ]
        )
    return "".join(parts)


def _rounded_axis_bounds(low: float, high: float) -> tuple[float, float]:
    interval = (high - low) / 4
    magnitude = 10 ** math.floor(math.log10(interval))
    fraction = interval / magnitude
    if fraction < 1.5:
        step = magnitude
    elif fraction < 3.5:
        step = 2 * magnitude
    elif fraction < 7.5:
        step = 5 * magnitude
    else:
        step = 10 * magnitude
    return math.floor(low / step) * step, math.ceil(high / step) * step


def _trend_panel(
    x,
    width,
    title,
    subtitle,
    series: list[TrendSeries],
    reference: tuple[str, float, str] | None = None,
) -> str:
    y = TREND_Y
    parts = [
        _text(x + 18, y + 30, title, "chart-title"),
        _text(x + 18, y + 53, subtitle, "panel-subtitle"),
    ]
    point_count = max((len(item.points) for item in series), default=0)
    if 0 < point_count < MIN_TREND_POINTS:
        parts.append(
            _text(
                x + width - 18,
                y + 30,
                f"{point_count} of {MIN_TREND_POINTS} minimum observations",
                "freshness",
                "end",
            )
        )
    if point_count == 0:
        parts.extend(
            [
                _text(x + width / 2, y + 190, "No trend observations", "empty-title", "middle"),
                _text(
                    x + width / 2,
                    y + 216,
                    "No observations in the last 30 days",
                    "empty-note",
                    "middle",
                ),
            ]
        )
        return "".join(parts)

    all_points = [point for item in series for point in item.points]
    timestamps = [point[0] for point in all_points]
    values = [point[1] for point in all_points]
    if reference is not None:
        values.append(reference[1])
    min_time, max_time = min(timestamps), max(timestamps)
    min_value, max_value = min(values), max(values)
    if min_value == max_value:
        padding = abs(min_value) * 0.01 or 1
    else:
        padding = (max_value - min_value) * 0.12
    low, high = min_value - padding, max_value + padding
    low, high = _rounded_axis_bounds(low, high)

    plot_x = x + 52
    plot_y = y + 92
    plot_width = width - 72
    plot_height = 220

    def x_for_timestamp(timestamp):
        span = (max_time - min_time).total_seconds() or 1
        return plot_x + (timestamp - min_time).total_seconds() / span * plot_width

    def y_for_value(value):
        return plot_y + (high - value) / (high - low) * plot_height

    for ratio in (0, 0.5, 1):
        line_y = plot_y + ratio * plot_height
        tick_value = high - ratio * (high - low)
        parts.append(
            f'<line x1="{plot_x}" y1="{line_y:.1f}" x2="{plot_x + plot_width}" '
            f'y2="{line_y:.1f}" class="rule"/>'
        )
        parts.append(_text(plot_x - 10, line_y + 4, _number(tick_value), "axis", "end"))
    parts.append(_text(plot_x, plot_y + plot_height + 24, min_time.strftime("%d %b"), "axis"))
    parts.append(
        _text(
            plot_x + plot_width,
            plot_y + plot_height + 24,
            max_time.strftime("%d %b"),
            "axis",
            "end",
        )
    )

    if reference is not None:
        reference_y = y_for_value(reference[1])
        parts.append(
            f'<line x1="{plot_x}" y1="{reference_y:.1f}" x2="{plot_x + plot_width}" '
            f'y2="{reference_y:.1f}" stroke="{reference[2]}" stroke-width="1.5" '
            'stroke-dasharray="4 4"/>'
        )

    for series_index, item in enumerate(series):
        coords = " ".join(
            f"{x_for_timestamp(ts):.1f},{y_for_value(value):.1f}"
            for ts, value in item.points
        )
        dash_attr = f' stroke-dasharray="{item.dash}"' if item.dash else ""
        parts.append(
            f'<polyline points="{coords}" fill="none" stroke="{item.color}" stroke-width="2.5" '
            f'stroke-linecap="round" stroke-linejoin="round"{dash_attr}/>'
        )
        last_ts, last_value = item.points[-1]
        parts.append(
            f'<circle cx="{x_for_timestamp(last_ts):.1f}" '
            f'cy="{y_for_value(last_value):.1f}" r="4" fill="{item.color}"/>'
        )
        legend_x = x + 18 + series_index * 142
        legend_y = y + 77
        parts.append(
            f'<line x1="{legend_x}" y1="{legend_y}" x2="{legend_x + 24}" y2="{legend_y}" '
            f'stroke="{item.color}" stroke-width="2.5"{dash_attr}/>'
        )
        parts.append(_text(legend_x + 32, legend_y + 5, item.label, "legend"))
    if reference is not None:
        legend_x = x + 18 + len(series) * 142
        legend_y = y + 77
        parts.append(
            f'<line x1="{legend_x}" y1="{legend_y}" x2="{legend_x + 24}" y2="{legend_y}" '
            f'stroke="{reference[2]}" stroke-width="1.5" stroke-dasharray="4 4"/>'
        )
        parts.append(_text(legend_x + 32, legend_y + 5, reference[0], "legend"))
    return "".join(parts)


def generate_dashboard(data_dir: Path = DATA_DIR, output_path: Path = OUTPUT_PATH) -> Path:
    model = _load_dashboard_model(data_dir)
    latest = model.latest
    updated = model.updated
    market = model.market
    official = model.official
    retail_cash = model.retail_cash
    fuel = model.fuel
    fx_updated = model.fx_updated
    cash_updated = model.cash_updated
    fuel_as_of = model.fuel_as_of
    fx_history = model.fx_history
    fuel_history_points = model.fuel_history
    fuel_provenance = model.fuel_provenance

    updated_yangon = updated.astimezone(YANGON_TZ)
    error_count = len(latest.get("errors") or [])
    status = (
        "No source errors"
        if not error_count
        else f"{error_count} source error{'s' if error_count != 1 else ''}"
    )
    market_note, market_status = _source_freshness(
        fx_updated,
        updated,
        timedelta(hours=6),
        (
            "Bybit P2P · {timestamp} · 6 h"
            if "bybit" in str(market.get("source") or "").lower()
            else "P2P · {timestamp} · 6 h"
        ),
        (
            "P2P proxy"
            if "bybit" in str(market.get("source") or "").lower()
            else "P2P"
        ),
    )
    thb_note, thb_status = _source_freshness(
        model.thb_updated,
        updated,
        timedelta(hours=6),
        (
            f"{market.get('thb_source') or 'THB/MMK cross'} · "
            "{timestamp} · 6 h"
        ),
        str(market.get("thb_source") or "THB/MMK cross"),
    )
    fuel_note = (
        f"Max median · {fuel_as_of.strftime('%d %b')} · daily"
        if fuel_as_of
        else "Max median · source date unavailable"
    )
    fuel_status = "" if fuel_as_of else "unknown"
    if fuel_as_of:
        fuel_age = updated_yangon.date() - fuel_as_of
        if fuel_age < timedelta(0):
            fuel_note, fuel_status = "Max median · source date unverified", "unknown"
        elif fuel_age > timedelta(days=1):
            fuel_note = f"Stale · last {fuel_as_of.strftime('%d %b')} · daily"
            fuel_status = "stale"
    market_source = str(market.get("source") or "P2P market")
    status_class = "status error" if error_count else "status"
    svg = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img">',
        "<title>Myanmar market dashboard</title>",
        "<desc>Latest Myanmar P2P, official reference, SuperRich Thailand cash exchange, and fuel values with thirty-day trends.</desc>",
        """<style>
            text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", ui-sans-serif, system-ui, sans-serif; fill: #202c2a; font-variant-numeric: tabular-nums; }
            .title { font-size: 25px; font-weight: 700; }
            .freshness { font-size: 13px; fill: #596561; }
            .status { font-size: 13px; fill: #126e66; font-weight: 650; }
            .status.error, .stale { fill: #9b512f; font-weight: 700; }
            .metric-label { font-size: 14px; fill: #596561; font-weight: 650; letter-spacing: 0.04em; }
            .primary-value { font-size: 58px; font-weight: 750; }
            .metric-value { font-size: 25px; font-weight: 700; }
            .metric-note { font-size: 12px; fill: #596561; }
            .metric-note.stale { fill: #9b512f; font-weight: 700; }
            .cash-pair { font-size: 14px; fill: #596561; font-weight: 650; }
            .cash-value { font-size: 20px; font-weight: 700; }
            .sparkline { stroke: #126e66; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
            .sparkline-dot { fill: #126e66; }
            .sparkline-baseline { stroke: #d5d9d2; stroke-width: 1; }
            .cash-sparkline-empty { font-size: 13px; fill: #596561; }
            .section-title { font-size: 20px; font-weight: 700; }
            .chart-title { font-size: 20px; font-weight: 700; }
            .panel-subtitle { font-size: 13px; fill: #596561; }
            .empty-title { font-size: 17px; font-weight: 650; fill: #596561; }
            .empty-note { font-size: 14px; fill: #596561; }
            .axis { font-size: 12px; fill: #596561; font-family: ui-monospace, SFMono-Regular, monospace; }
            .legend { font-size: 13px; fill: #384642; }
            .rule { stroke: #d5d9d2; stroke-width: 1; }
            .footer { font-size: 12px; fill: #596561; }
        </style>""",
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="8" fill="{BACKGROUND}"/>',
        _text(40, 47, "Myanmar market dashboard", "title"),
        _text(40, 69, status, status_class),
        _text(
            WIDTH - 40,
            47,
            f"Snapshot generated {updated_yangon.strftime('%d %b %Y, %H:%M')} MMT",
            "freshness",
            "end",
        ),
        _text(WIDTH - 40, 69, "30-day view · source-specific cadence", "freshness", "end"),
        '<line x1="40" y1="86" x2="1160" y2="86" class="rule"/>',
        _text(40, 120, "USD / MMK proxy", "metric-label"),
        _text(40, 185, _number(market.get("USD_MMK")), "primary-value"),
        _text(40, 219, market_source, "metric-note"),
        _text(40, 244, market_note, f"metric-note {market_status}".strip()),
        '<line x1="620" y1="104" x2="620" y2="263" class="rule"/>',
        _text(652, 125, "THB / MMK", "metric-label"),
        _text(652, 165, _number(market.get("THB_MMK"), 2), "metric-value"),
        _text(652, 211, thb_note, f"metric-note {thb_status}".strip()),
        _text(850, 125, "95 octane / L", "metric-label"),
        _text(850, 165, _number(fuel.get("gasoline_95_mmk_per_litre_market")), "metric-value"),
        _text(1008, 125, "Diesel / L", "metric-label"),
        _text(1008, 165, _number(fuel.get("diesel_mmk_per_litre_market")), "metric-value"),
        _text(850, 235, fuel_note, f"metric-note {fuel_status}".strip()),
        '<line x1="40" y1="280" x2="1160" y2="280" class="rule"/>',
    ]

    svg.append(
        _cash_fx_panel(retail_cash, cash_updated, updated, model.cash_history)
    )
    svg.extend(
        [
            '<line x1="40" y1="474" x2="1160" y2="474" class="rule"/>',
            '<line x1="600" y1="493" x2="600" y2="841" class="rule"/>',
        ]
    )

    official_mmk = official.get("USD_MMK")
    fx_subtitle = "Last 30 days · P2P market with CBM reference · MMK per USD"
    svg.append(
        _trend_panel(
            32,
            560,
            "Market USD / MMK trend",
            fx_subtitle,
            [
                TrendSeries(
                    "P2P market",
                    [(ts, values[0]) for ts, values in fx_history],
                    BLUE,
                )
            ],
            reference=("CBM official", float(official_mmk), TEAL)
            if official_mmk is not None
            else None,
        )
    )
    svg.append(
        _trend_panel(
            608,
            560,
            "Fuel / litre",
            (
                f"Last 30 days · {fuel_provenance['backfill']} backfill + "
                f"{fuel_provenance['scheduled']} scheduled · station median MMK"
            ),
            [
                TrendSeries(
                    "95 octane",
                    [(ts, values[0]) for ts, values in fuel_history_points],
                    ORANGE,
                ),
                TrendSeries(
                    "Diesel",
                    [(ts, values[1]) for ts, values in fuel_history_points],
                    DIESEL,
                    "6 4",
                ),
            ],
        )
    )
    svg.extend(
        [
            _text(
                32,
                895,
                "Sources: P2P market rates · SuperRich Thailand · Max Energy Myanmar",
                "footer",
            ),
            _text(
                WIDTH - 32,
                895,
                "Generated from committed JSON and CSV history",
                "footer",
                "end",
            ),
            '<line x1="40" y1="870" x2="1160" y2="870" class="rule"/>',
            "</svg>",
        ]
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary.write_text("".join(svg) + "\n", encoding="utf-8")
    temporary.replace(output_path)
    return output_path


if __name__ == "__main__":
    generated = generate_dashboard()
    print(f"wrote {generated}")
