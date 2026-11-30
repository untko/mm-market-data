import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import update
from scrapers import common


class SelectiveUpdateTests(unittest.TestCase):
    def _seed_snapshots(self, data_dir: Path, exchange_rates: dict) -> None:
        (data_dir / "exchange_rates.json").write_text(json.dumps(exchange_rates))
        (data_dir / "gold.json").write_text(
            json.dumps({"updated_at_utc": "old", "usd_per_oz": 3900})
        )
        (data_dir / "fuel.json").write_text(
            json.dumps(
                {
                    "updated_at_utc": "old",
                    "gasoline_95_mmk_per_litre_market": 3300,
                    "diesel_mmk_per_litre_market": 3200,
                }
            )
        )

    def test_fx_refresh_preserves_cash_fuel_and_legacy_gold_snapshots(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            self._seed_snapshots(
                data_dir,
                {
                    "updated_at_utc": "old",
                    "market": {"USD_MMK": 4200, "collected_at_utc": "market-old"},
                    "retail_cash": {
                        "collected_at_utc": "cash-old",
                        "quotes": {"GBP": {"sell_thb_per_unit": 44.0}},
                    },
                },
            )
            fx_result = {
                "data": {
                    "market": {"USD_MMK": 4250, "USD_THB": 36.5, "THB_MMK": 116.4384},
                    "official_reference": {"USD_MMK": 2100},
                    "interbank": {"USD_THB": 33.6},
                    "market_vs_official_spread_pct": 102.38,
                },
                "errors": [],
            }

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch("update.exchange_rates.fetch", return_value=fx_result),
                patch("update.exchange_rates.fetch_retail_cash") as cash_fx_fetch,
                patch("update.gold.fetch") as gold_fetch,
                patch("update.fuel.fetch") as fuel_fetch,
            ):
                result = update.run({"fx"})

            latest = json.loads((data_dir / "latest.json").read_text())

        self.assertEqual(result, 0)
        self.assertEqual(latest["fx"]["market"]["USD_MMK"], 4250)
        self.assertNotEqual(latest["fx"]["market"]["collected_at_utc"], "market-old")
        self.assertEqual(latest["fx"]["retail_cash"]["quotes"]["GBP"]["sell_thb_per_unit"], 44.0)
        self.assertEqual(latest["fx"]["retail_cash"]["collected_at_utc"], "cash-old")
        self.assertEqual(latest["fuel"]["gasoline_95_mmk_per_litre_market"], 3300)
        self.assertEqual(latest["gold"]["usd_per_oz"], 3900)
        cash_fx_fetch.assert_not_called()
        gold_fetch.assert_not_called()
        fuel_fetch.assert_not_called()

    def test_fx_refresh_keeps_unchanged_observations_for_trend(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            self._seed_snapshots(
                data_dir,
                {
                    "updated_at_utc": "old",
                    "market": {"USD_MMK": 4250},
                },
            )
            fx_result = {
                "data": {
                    "market": {"USD_MMK": 4250, "USD_THB": 36.5, "THB_MMK": 116.4384},
                    "official_reference": {"USD_MMK": 2100},
                },
                "errors": [],
            }

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch(
                    "update.common.utcnow",
                    side_effect=[
                        "2026-07-20T01:30:00+00:00",
                        "2026-07-20T07:30:00+00:00",
                    ],
                ),
                patch("update.exchange_rates.fetch", return_value=fx_result),
            ):
                update.run({"fx"})
                update.run({"fx"})

            with (data_dir / "history" / "exchange_rates.csv").open(newline="") as fh:
                rows = list(csv.DictReader(fh))

        self.assertEqual(len(rows), 2)
        self.assertEqual(
            [row["ts_utc"] for row in rows],
            ["2026-07-20T01:30:00+00:00", "2026-07-20T07:30:00+00:00"],
        )
        self.assertEqual([row["usd_mmk_market"] for row in rows], ["4250", "4250"])

    def test_usd_only_refresh_preserves_thb_date_and_excludes_thb_from_new_history(self):
        old_date = "2026-10-05T14:59:04+00:00"
        usd_date = "2026-11-30T00:00:00+00:00"
        both_date = "2026-11-30T06:00:00+00:00"
        old_source = "Legacy P2P aggregator"
        new_source = "Bybit P2P USDT/MMK midpoint"

        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            self._seed_snapshots(
                data_dir,
                {
                    "market": {
                        "USD_MMK": 4595,
                        "USD_THB": 36.3,
                        "THB_MMK": 126.584,
                        "collected_at_utc": old_date,
                        "source": old_source,
                    }
                },
            )
            usd_only = {"USD_MMK": 5300, "source": new_source}
            both = {
                **usd_only,
                "USD_THB": 35,
                "THB_MMK": 154.2857,
                "thb_source": "Bybit sell-ad medians",
            }

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch.object(common, "utcnow", side_effect=[usd_date, both_date]),
                patch.object(
                    update.exchange_rates,
                    "fetch",
                    side_effect=[
                        {"data": {"market": usd_only}, "errors": ["THB unavailable"]},
                        {"data": {"market": both}, "errors": []},
                    ],
                ),
            ):
                update.run({"fx"})
                partial = json.loads((data_dir / "latest.json").read_text())
                update.run({"fx"})
                complete = json.loads((data_dir / "latest.json").read_text())

            with (data_dir / "history" / "exchange_rates.csv").open(newline="") as fh:
                usd_only_row, both_row = csv.DictReader(fh)

        market = partial["fx"]["market"]
        self.assertEqual(market["USD_MMK"], 5300)
        self.assertEqual(market["collected_at_utc"], usd_date)
        self.assertEqual(market["source"], new_source)
        self.assertEqual(market["THB_MMK"], 126.584)
        self.assertEqual(market["thb_collected_at_utc"], old_date)
        self.assertEqual(market["thb_source"], old_source)
        self.assertEqual(usd_only_row["usd_mmk_market"], "5300")
        self.assertEqual(usd_only_row["thb_mmk_market"], "")
        self.assertEqual(usd_only_row["usd_thb_market"], "")
        self.assertEqual(complete["fx"]["market"]["thb_collected_at_utc"], both_date)
        self.assertEqual(complete["fx"]["market"]["THB_MMK"], 154.2857)
        self.assertEqual(both_row["thb_mmk_market"], "154.2857")
        self.assertEqual(complete["errors"], [])

    def test_cash_fx_refresh_is_independent_and_deduplicates_unchanged_history(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            self._seed_snapshots(
                data_dir,
                {
                    "updated_at_utc": "2026-07-19T04:00:00+00:00",
                    "market": {
                        "USD_MMK": 4200,
                        "collected_at_utc": "2026-07-19T04:00:00+00:00",
                    },
                },
            )
            retail_cash = {
                "quote_currency": "THB",
                "quotes": {
                    currency: {
                        "pair": f"{currency}/THB",
                        "denomination": denomination,
                        "buy_thb_per_unit": buying,
                        "sell_thb_per_unit": selling,
                        "midpoint_thb_per_unit": midpoint,
                    }
                    for currency, denomination, buying, selling, midpoint in (
                        ("USD", "100", 33.5, 33.58, 33.54),
                        ("GBP", "50", 45.0, 45.15, 45.075),
                        ("EUR", "500-100", 38.3, 38.45, 38.375),
                        ("JPY", "10000 - 5000", 0.206, 0.2075, 0.20675),
                        ("CNY", "100", 4.93, 4.95, 4.94),
                    )
                },
                "source_updated_at_raw": "2026-07-19T08:53:17.866Z",
                "source": "SuperRich Thailand retail cash exchange",
            }

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch("update.common.utcnow", return_value="2026-07-20T01:30:00+00:00"),
                patch("update.exchange_rates.fetch") as fx_fetch,
                patch(
                    "update.exchange_rates.fetch_retail_cash",
                    return_value={"data": retail_cash, "errors": []},
                ),
                patch("update.gold.fetch") as gold_fetch,
                patch("update.fuel.fetch") as fuel_fetch,
            ):
                result = update.run({"cash-fx"})
                second_result = update.run({"cash-fx"})

            latest = json.loads((data_dir / "latest.json").read_text())
            retail_history = (data_dir / "history" / "superrich_thailand.csv").read_text()
            successful_exchange_rates = json.loads(
                (data_dir / "exchange_rates.json").read_text()
            )

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch("update.common.utcnow", return_value="2026-07-21T01:30:00+00:00"),
                patch("update.exchange_rates.fetch") as failed_fx_fetch,
                patch(
                    "update.exchange_rates.fetch_retail_cash",
                    return_value={"data": None, "errors": ["SuperRich unavailable"]},
                ),
                patch("update.gold.fetch"),
                patch("update.fuel.fetch"),
            ):
                failure_result = update.run({"cash-fx"})

            failed_exchange_rates = json.loads(
                (data_dir / "exchange_rates.json").read_text()
            )

        self.assertEqual(result, 0)
        self.assertEqual(second_result, 0)
        self.assertEqual(failure_result, 0)
        self.assertEqual(latest["fx"]["market"]["USD_MMK"], 4200)
        self.assertEqual(
            latest["fx"]["market"]["collected_at_utc"],
            "2026-07-19T04:00:00+00:00",
        )
        self.assertEqual(latest["fx"]["retail_cash"]["quotes"]["GBP"]["sell_thb_per_unit"], 45.15)
        self.assertEqual(
            successful_exchange_rates["retail_cash"]["collected_at_utc"],
            "2026-07-20T01:30:00+00:00",
        )
        self.assertEqual(
            failed_exchange_rates["updated_at_utc"],
            successful_exchange_rates["updated_at_utc"],
        )
        self.assertEqual(
            failed_exchange_rates["market"]["collected_at_utc"],
            "2026-07-19T04:00:00+00:00",
        )
        self.assertEqual(
            failed_exchange_rates["retail_cash"],
            successful_exchange_rates["retail_cash"],
        )
        self.assertEqual(failed_exchange_rates["errors"], ["SuperRich unavailable"])
        self.assertIn("usd_buy_thb_per_unit", retail_history)
        self.assertIn("33.5", retail_history)
        self.assertEqual(len(retail_history.splitlines()), 2)
        fx_fetch.assert_not_called()
        failed_fx_fetch.assert_not_called()
        gold_fetch.assert_not_called()
        fuel_fetch.assert_not_called()

    def test_selective_refreshes_keep_failures_from_other_topics_until_they_recover(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            market_error = "_market_from_superrich: unavailable"
            cash_error = "retail_cash_superrich_thailand: unavailable"
            fuel_error = "fuel_max_energy: unavailable"
            self._seed_snapshots(data_dir, {"errors": [market_error]})
            (data_dir / "latest.json").write_text(json.dumps({"errors": [market_error]}))

            with (
                patch.object(common, "DATA_DIR", str(data_dir)),
                patch(
                    "update.exchange_rates.fetch",
                    return_value={"data": {}, "errors": [market_error]},
                ),
                patch(
                    "update.exchange_rates.fetch_retail_cash",
                    return_value={"data": None, "errors": [cash_error]},
                ) as cash_fetch,
                patch(
                    "update.fuel.fetch",
                    return_value={"data": None, "errors": [fuel_error]},
                ),
            ):
                update.run({"cash-fx", "fuel"})
                daily = json.loads((data_dir / "latest.json").read_text())
                update.run({"fx"})
                fx_run = json.loads((data_dir / "latest.json").read_text())

                cash_fetch.return_value = {"data": {"quotes": {}}, "errors": []}
                update.run({"cash-fx"})
                recovered = json.loads((data_dir / "latest.json").read_text())
                exchange_rates = json.loads((data_dir / "exchange_rates.json").read_text())

        self.assertCountEqual(daily["errors"], [market_error, cash_error, fuel_error])
        self.assertCountEqual(fx_run["errors"], [market_error, cash_error, fuel_error])
        self.assertCountEqual(recovered["errors"], [market_error, fuel_error])
        self.assertEqual(exchange_rates["errors"], [market_error])


if __name__ == "__main__":
    unittest.main()
