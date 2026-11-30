import unittest
from unittest.mock import Mock, patch

from scrapers import exchange_rates


class ExchangeRateTests(unittest.TestCase):
    def test_fetch_uses_filtered_bybit_bid_ask_and_same_side_thb_cross(self):
        calls = []
        prices_by_book = {
            ("MMK", "0"): ["5000", "5200", "5300", "9000"],
            ("MMK", "1"): ["5390", "5400", "5700"],
            ("THB", "1"): ["34", "36", "35"],
        }

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            book = kwargs["json"]["currencyId"], kwargs["json"]["side"]
            response = Mock()
            response.json.return_value = {
                "ret_code": 0,
                "result": {
                    "items": [
                        {"price": price}
                        for price in prices_by_book[book]
                    ]
                },
            }
            return response

        with (
            patch("scrapers.exchange_rates.requests.post", side_effect=fake_post),
            patch.object(exchange_rates, "_official_cbm", return_value={"USD_MMK": 2100}),
            patch.object(exchange_rates, "_interbank", return_value={"USD_THB": 33.6}),
            patch.object(exchange_rates, "_market_from_superrich") as legacy,
        ):
            result = exchange_rates.fetch()

        legacy.assert_not_called()
        self.assertEqual(
            [(kw["json"]["currencyId"], kw["json"]["side"]) for _, kw in calls],
            [("MMK", "0"), ("MMK", "1"), ("THB", "1")],
        )
        for url, kwargs in calls:
            self.assertEqual(url, exchange_rates.BYBIT_P2P_URL)
            self.assertEqual(kwargs["json"]["tokenId"], "USDT")
            self.assertEqual(kwargs["json"]["size"], "20")
            self.assertEqual(kwargs["timeout"], exchange_rates.common.TIMEOUT)

        self.assertEqual(result["errors"], [])
        self.assertEqual(
            result["data"]["market"],
            {
                "USD_MMK": 5345.0,
                "usdt_mmk_bid": 5300.0,
                "usdt_mmk_ask": 5390.0,
                "USD_THB": 35.0,
                "THB_MMK": 154.0,
                "ads_sampled": 7,
                "bid_ads_sampled": 4,
                "ask_ads_sampled": 3,
                "bid_ads_used": 2,
                "ask_ads_used": 2,
                "thb_ads_sampled": 3,
                "source": "Bybit P2P USDT/MMK midpoint (filtered best bid/ask)",
                "thb_source": "Bybit P2P USDT sell-ad medians",
            },
        )

    def test_fetch_uses_legacy_thb_cross_when_bybit_thb_book_is_empty(self):
        def fake_post(url, **kwargs):
            currency = kwargs["json"]["currencyId"]
            response = Mock()
            response.json.return_value = {
                "ret_code": 0,
                "result": {
                    "items": [{"price": "5300"}] if currency == "MMK" else []
                },
            }
            return response

        with (
            patch("scrapers.exchange_rates.requests.post", side_effect=fake_post),
            patch.object(
                exchange_rates,
                "_market_from_superrich",
                return_value={
                    "USD_MMK": 4595.0,
                    "USD_THB": 36.3,
                    "THB_MMK": 126.584,
                    "source": "superrich.tech (aggregated Binance P2P USDT ads)",
                },
            ) as superrich,
            patch.object(exchange_rates, "_official_cbm", return_value={"USD_MMK": 2100}),
            patch.object(exchange_rates, "_interbank", return_value={"USD_THB": 33.6}),
        ):
            result = exchange_rates.fetch()

        superrich.assert_called_once_with()
        self.assertEqual(result["data"]["market"]["USD_MMK"], 5300.0)
        self.assertEqual(result["data"]["market"]["THB_MMK"], 126.584)
        self.assertEqual(result["data"]["market"]["USD_THB"], 36.3)
        self.assertEqual(
            result["data"]["market"]["thb_source"],
            "superrich.tech (aggregated Binance P2P USDT ads)",
        )
        self.assertEqual(
            result["errors"], ["market_thb_bybit: Bybit P2P returned no USDT/THB sell ads"]
        )

    def test_fetch_falls_back_when_bybit_has_no_mmk_bids(self):
        legacy_market = {
            "USD_MMK": 5300.0,
            "USD_THB": 35.0,
            "THB_MMK": 151.4286,
            "source": "Legacy P2P aggregator",
        }
        response = Mock()
        response.json.return_value = {"ret_code": 0, "result": {"items": []}}

        with (
            patch.object(exchange_rates.requests, "post", return_value=response),
            patch.object(exchange_rates, "_market_from_superrich", return_value=legacy_market),
            patch.object(exchange_rates, "_market_from_binance") as binance_market,
            patch.object(exchange_rates, "_official_cbm", return_value={"USD_MMK": 2100.0}),
            patch.object(exchange_rates, "_interbank", return_value={"USD_THB": 35.0}),
        ):
            result = exchange_rates.fetch()

        binance_market.assert_not_called()
        self.assertEqual(result["data"]["market"], legacy_market)
        self.assertEqual(
            result["errors"], ["_market_from_bybit: Bybit P2P returned no USDT/MMK buy ads"]
        )

    def test_fetch_retail_cash_uses_ohrich_hq_quotes_and_publish_time(self):
        ohrich_payload = [
            {
                "status": "SUCCESS",
                "lastPublishDate": "2026-11-28 10:42:15.0",
                "branchName": "Sindhorn Tower",
                "result": [
                    {
                        "ccy": currency,
                        "isShowCurrency": "Y",
                        "denomList": [
                            {
                                "denom": denomination,
                                "buyingRate": buying,
                                "sellingRate": selling,
                                "isShowDenom": "Y",
                            }
                        ],
                    }
                    for currency, buying, selling, denomination in (
                        ("USD", "33.86", "33.90", "100"),
                        ("GBP", "44.25", "44.40", "50"),
                        ("EUR", "36.95", "37.10", "500-100"),
                        ("JPY", "0.21150", "0.21300", "10000-5000"),
                        ("CNY", "5.080", "5.120", "100"),
                    )
                ],
            }
        ]

        def fake_get_json(url, **kwargs):
            if url == exchange_rates.SUPERRICH_THAILAND_RATES_URL:
                self.assertEqual(kwargs, {})
                return ohrich_payload
            self.fail(f"unexpected URL: {url}")

        with patch("scrapers.exchange_rates.common.get_json", side_effect=fake_get_json):
            result = exchange_rates.fetch_retail_cash()

        self.assertEqual(result["errors"], [])
        retail = result["data"]
        self.assertEqual(retail["quote_currency"], "THB")
        self.assertEqual(retail["source_updated_at_raw"], "2026-11-28 10:42:15.0")
        self.assertEqual(retail["source_updated_at_utc"], "2026-11-28T03:42:15+00:00")
        self.assertEqual(set(retail["quotes"]), {"USD", "GBP", "EUR", "JPY", "CNY"})
        self.assertEqual(
            retail["quotes"]["USD"],
            {
                "pair": "USD/THB",
                "denomination": "100",
                "buy_thb_per_unit": 33.86,
                "sell_thb_per_unit": 33.9,
                "midpoint_thb_per_unit": 33.88,
            },
        )
        self.assertEqual(retail["quotes"]["JPY"]["pair"], "JPY/THB")

    def test_fetch_retail_cash_rejects_non_hq_branch(self):
        with patch(
            "scrapers.exchange_rates.common.get_json",
            return_value=[{"status": "SUCCESS", "branchName": "Another Branch"}],
        ):
            result = exchange_rates.fetch_retail_cash()

        self.assertIsNone(result["data"])
        self.assertIn("unexpected branch", result["errors"][0])


if __name__ == "__main__":
    unittest.main()
