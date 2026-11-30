"""Exchange rates: MMK market (P2P) rates + official/interbank reference.

The market USD/MMK estimate uses USDT/MMK peer-to-peer ads as a proxy. The
Central Bank of Myanmar's official rate is collected separately.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from . import common

SUPERRICH_P2P_URL = "https://superrich.tech/api/p2p-rates"
SUPERRICH_THAILAND_RATES_URL = (
    "https://wbranch-service-proxy-prd-dc.blueglacier-197f586e."
    "southeastasia.azurecontainerapps.io/webflux/wosse/master/rates/denom/SDN"
)
SUPERRICH_THAILAND_CURRENCIES = ("USD", "GBP", "EUR", "JPY", "CNY")
BINANCE_P2P_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
BYBIT_P2P_URL = "https://api2.bybit.com/fiat/otc/item/online"
CBM_URL = "https://forex.cbm.gov.mm/api/latest"
FRANKFURTER_URL = "https://api.frankfurter.dev/v1/latest"


def _market_from_superrich() -> dict:
    """Aggregated Binance P2P USDT rates served by superrich.tech (works where
    Binance itself is geo-blocked, e.g. most CI runners)."""
    payload = common.get_json(SUPERRICH_P2P_URL)
    data = payload["data"]
    usd_mmk = float(data["MMK"])
    usd_thb = float(data["THB"])
    return {
        "USD_MMK": usd_mmk,
        "USD_THB": usd_thb,
        "THB_MMK": round(usd_mmk / usd_thb, 4),
        "source": "superrich.tech (aggregated Binance P2P USDT ads)",
    }


def _market_from_binance() -> dict:
    """Direct Binance P2P: median of the 10 best USDT-sell ads in MMK.
    Often geo-blocked from datacenter IPs; kept as a fallback."""
    payload = {"asset": "USDT", "fiat": "MMK", "tradeType": "SELL", "page": 1, "rows": 10}
    resp = requests.post(
        BINANCE_P2P_URL,
        json=payload,
        headers={**common.UA, "Content-Type": "application/json"},
        timeout=common.TIMEOUT,
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != "000000":
        raise RuntimeError(f"binance p2p error: {body.get('message', 'unknown')}")
    ads = body.get("data") or []
    if not ads:
        raise RuntimeError("binance p2p returned no ads (likely geo-blocked)")
    prices = [float(ad["adv"]["price"]) for ad in ads]
    return {
        "USD_MMK": statistics.median(prices),
        "ads_sampled": len(prices),
        "source": "Binance P2P USDT/MMK (median of top sell ads)",
    }


def _bybit_p2p_prices(currency: str, *, side: str) -> list[float]:
    """Return Bybit USDT ad prices for one advertiser side and fiat currency."""
    side_name = {"0": "buy", "1": "sell"}[side]
    payload = {
        "userId": "",
        "tokenId": "USDT",
        "currencyId": currency,
        "payment": [],
        "side": side,
        "size": "20",
        "page": "1",
        "amount": "",
        "authMaker": False,
        "canTrade": False,
    }
    response = requests.post(
        BYBIT_P2P_URL,
        json=payload,
        headers={**common.UA, "Accept": "application/json"},
        timeout=common.TIMEOUT,
    )
    response.raise_for_status()
    body = response.json()
    ret_code = body.get("ret_code", body.get("retCode"))
    if ret_code not in (None, 0, "0"):
        raise RuntimeError(
            f"Bybit P2P {currency} request error: "
            f"{body.get('ret_msg', body.get('retMsg', 'unknown'))}"
        )

    items = (body.get("result") or {}).get("items")
    if not isinstance(items, list) or not items:
        raise RuntimeError(f"Bybit P2P returned no USDT/{currency} {side_name} ads")

    try:
        prices = [float(item["price"]) for item in items]
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Bybit P2P returned invalid USDT/{currency} prices") from exc
    if any(not math.isfinite(price) or price <= 0 for price in prices):
        raise RuntimeError(f"Bybit P2P returned invalid USDT/{currency} prices")
    return prices


def _trim_bybit_outliers(prices: list[float]) -> list[float]:
    median = statistics.median(prices)
    return [price for price in prices if abs(price / median - 1) <= 0.03]


def _market_from_bybit() -> dict:
    """USD/MMK proxy from the midpoint of the filtered Bybit USDT/MMK book."""
    raw_bids = _bybit_p2p_prices("MMK", side="0")
    raw_asks = _bybit_p2p_prices("MMK", side="1")
    bids = _trim_bybit_outliers(raw_bids)
    asks = _trim_bybit_outliers(raw_asks)
    bid = max(bids)
    ask = min(asks)
    return {
        "USD_MMK": statistics.mean((bid, ask)),
        "usdt_mmk_bid": bid,
        "usdt_mmk_ask": ask,
        "ads_sampled": len(raw_bids) + len(raw_asks),
        "bid_ads_sampled": len(raw_bids),
        "ask_ads_sampled": len(raw_asks),
        "bid_ads_used": len(bids),
        "ask_ads_used": len(asks),
        "source": "Bybit P2P USDT/MMK midpoint (filtered best bid/ask)",
    }


def _bybit_thb_cross(mmk_ask: float) -> dict:
    thb_asks = _bybit_p2p_prices("THB", side="1")
    thb_ask = statistics.median(thb_asks)
    return {
        "USD_THB": thb_ask,
        "THB_MMK": round(mmk_ask / thb_ask, 4),
        "thb_ads_sampled": len(thb_asks),
        "thb_source": "Bybit P2P USDT sell-ad medians",
    }


def _retail_cash_superrich_thailand() -> dict:
    """Primary cash-counter quotes published by OH! RiCH (formerly SuperRich Thailand).

    Use the first displayed denomination for each currency at the Sindhorn Tower
    headquarters. Buying and selling are from OH! RiCH's perspective, in THB per
    unit of foreign currency.
    """
    records = common.get_json(SUPERRICH_THAILAND_RATES_URL)
    if not isinstance(records, list) or not records:
        raise RuntimeError("OH! RiCH returned no rate records")

    data = records[0]
    if data.get("status") != "SUCCESS":
        raise RuntimeError(f"OH! RiCH API error: {data.get('message', 'unknown')}")
    if data.get("branchName") != "Sindhorn Tower":
        raise RuntimeError(f"OH! RiCH returned unexpected branch: {data.get('branchName')!r}")

    published_at_raw = data.get("lastPublishDate")
    if not isinstance(published_at_raw, str) or not published_at_raw.strip():
        raise RuntimeError("OH! RiCH response is missing its publish timestamp")
    published_at = datetime.fromisoformat(published_at_raw)
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=ZoneInfo("Asia/Bangkok"))
    published_at_utc = published_at.astimezone(timezone.utc).isoformat()

    rates_by_currency = {
        item.get("ccy"): item
        for item in data.get("result") or []
        if item.get("isShowCurrency") == "Y"
    }
    missing = [currency for currency in SUPERRICH_THAILAND_CURRENCIES if currency not in rates_by_currency]
    if missing:
        raise RuntimeError(f"OH! RiCH missing currencies: {', '.join(missing)}")

    quotes = {}
    for currency in SUPERRICH_THAILAND_CURRENCIES:
        rate_options = [
            denomination
            for denomination in rates_by_currency[currency].get("denomList") or []
            if denomination.get("isShowDenom") == "Y"
        ]
        if not rate_options:
            raise RuntimeError(f"OH! RiCH returned no displayed {currency} rates")
        primary = rate_options[0]
        buying = float(primary["buyingRate"])
        selling = float(primary["sellingRate"])
        if any(not math.isfinite(rate) or rate <= 0 for rate in (buying, selling)):
            raise RuntimeError(f"OH! RiCH returned invalid {currency} rates")
        quotes[currency] = {
            "pair": f"{currency}/THB",
            "denomination": str(primary.get("denom") or "").strip() or None,
            "buy_thb_per_unit": buying,
            "sell_thb_per_unit": selling,
            "midpoint_thb_per_unit": round((buying + selling) / 2, 6),
        }

    return {
        "quote_currency": "THB",
        "quotes": quotes,
        "source_updated_at_raw": published_at_raw,
        "source_updated_at_utc": published_at_utc,
        "source": "SuperRich Thailand retail cash exchange",
    }


def fetch_retail_cash() -> dict:
    """Fetch SuperRich Thailand cash quotes without refreshing other FX sources."""
    try:
        return {"data": _retail_cash_superrich_thailand(), "errors": []}
    except Exception as exc:  # noqa: BLE001 - never crash the workflow
        return {"data": None, "errors": [f"retail_cash_superrich_thailand: {exc}"]}


def _official_cbm() -> dict:
    body = common.get_json(CBM_URL)
    as_of = None
    try:
        as_of = datetime.fromtimestamp(int(body["timestamp"]), tz=timezone.utc).isoformat()
    except Exception:
        pass
    return {
        "USD_MMK": float(str(body["rates"]["USD"]).replace(",", "")),
        "THB_MMK": float(str(body["rates"].get("THB", "0")).replace(",", "")) or None,
        "as_of": as_of,
        "source": "Central Bank of Myanmar (official fixed rate)",
    }


def _interbank() -> dict:
    body = common.get_json(FRANKFURTER_URL, params={"base": "USD", "symbols": "THB,EUR"})
    return {
        "USD_THB": body["rates"]["THB"],
        "USD_EUR": body["rates"]["EUR"],
        "as_of": body["date"],
        "source": "Frankfurter / ECB reference",
    }


def fetch() -> dict:
    errors = []

    market = None
    for fn in (_market_from_bybit, _market_from_superrich, _market_from_binance):
        try:
            market = fn()
            break
        except Exception as exc:  # noqa: BLE001 - never crash the workflow
            errors.append(f"{fn.__name__}: {exc}")

    if market and market.get("usdt_mmk_ask") is not None:
        try:
            market.update(_bybit_thb_cross(market["usdt_mmk_ask"]))
        except Exception as exc:  # noqa: BLE001 - USD/MMK can refresh independently
            errors.append(f"market_thb_bybit: {exc}")
            try:
                thb_fallback = _market_from_superrich()
                market.update(
                    {
                        "USD_THB": thb_fallback["USD_THB"],
                        "THB_MMK": thb_fallback["THB_MMK"],
                        "thb_source": thb_fallback["source"],
                    }
                )
            except Exception as fallback_exc:  # noqa: BLE001
                errors.append(f"market_thb_superrich: {fallback_exc}")

    official = None
    try:
        official = _official_cbm()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"official_cbm: {exc}")

    interbank = None
    try:
        interbank = _interbank()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"interbank: {exc}")

    result = {
        "market": market,
        "official_reference": official,
        "interbank": interbank,
    }
    if market and official and official.get("USD_MMK"):
        result["market_vs_official_spread_pct"] = round(
            (market["USD_MMK"] / official["USD_MMK"] - 1) * 100, 2
        )
    return {"data": result, "errors": errors}
