import unittest
from unittest.mock import Mock, patch

from scrapers import exchange_rates


class ExchangeRateTests(unittest.TestCase):
    def test_market_from_bybit_uses_sell_ads_and_medians_for_both_pairs(self):
        calls = []
        prices_by_currency = {
            "MMK": ["5200", "5400", "5300"],
            "THB": ["34", "36", "35"],
        }

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            currency = kwargs["json"]["currencyId"]
            response = Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = {
                "ret_code": 0,
                "result": {
                    "items": [
                        {"price": price}
                        for price in prices_by_currency[currency]
                    ]
                },
            }
            return response

        with patch("scrapers.exchange_rates.requests.post", side_effect=fake_post):
            market = exchange_rates._market_from_bybit()

        self.assertEqual(len(calls), 2)
        self.assertEqual(
            [kwargs["json"]["currencyId"] for _, kwargs in calls],
            ["MMK", "THB"],
        )
        for url, kwargs in calls:
            self.assertEqual(url, exchange_rates.BYBIT_P2P_URL)
            self.assertEqual(kwargs["json"]["tokenId"], "USDT")
            self.assertEqual(kwargs["json"]["side"], "1")
            self.assertEqual(kwargs["json"]["size"], "10")
            self.assertEqual(kwargs["timeout"], exchange_rates.common.TIMEOUT)

        self.assertEqual(
            market,
            {
                "USD_MMK": 5300.0,
                "USD_THB": 35.0,
                "THB_MMK": 151.4286,
                "ads_sampled": 3,
                "thb_ads_sampled": 3,
                "source": "Bybit P2P USDT sell ads (median of up to 10 ads per pair)",
            },
        )

    def test_market_from_bybit_rejects_a_missing_pair(self):
        requested_currencies = []

        def fake_post(url, **kwargs):
            currency = kwargs["json"]["currencyId"]
            requested_currencies.append(currency)
            response = Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = {
                "ret_code": 0,
                "result": {
                    "items": [{"price": "5300"}] if currency == "MMK" else []
                },
            }
            return response

        with patch(
            "scrapers.exchange_rates.requests.post",
            side_effect=fake_post,
        ), self.assertRaisesRegex(RuntimeError, "no USDT/THB sell ads"):
            exchange_rates._market_from_bybit()

        self.assertEqual(requested_currencies, ["MMK", "THB"])

    def test_fetch_tries_complete_bybit_market_before_partial_binance(self):
        bybit_market = {
            "USD_MMK": 5300.0,
            "USD_THB": 35.0,
            "THB_MMK": 151.4286,
            "source": "Bybit P2P",
        }

        def unavailable_superrich():
            raise RuntimeError("unavailable")

        def fetch_bybit():
            return bybit_market

        with (
            patch(
                "scrapers.exchange_rates._market_from_superrich",
                new=unavailable_superrich,
            ),
            patch(
                "scrapers.exchange_rates._market_from_bybit",
                new=fetch_bybit,
            ),
            patch("scrapers.exchange_rates._market_from_binance") as binance_market,
            patch(
                "scrapers.exchange_rates._official_cbm",
                return_value={"USD_MMK": 2100.0},
            ),
            patch(
                "scrapers.exchange_rates._interbank",
                return_value={"USD_THB": 35.0},
            ),
        ):
            result = exchange_rates.fetch()

        binance_market.assert_not_called()
        self.assertEqual(result["data"]["market"], bybit_market)
        self.assertEqual(result["errors"], ["unavailable_superrich: unavailable"])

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
