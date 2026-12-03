import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import dashboard


class DashboardTests(unittest.TestCase):
    def test_trend_axis_bounds_round_to_readable_increments(self):
        self.assertEqual(dashboard._rounded_axis_bounds(1705, 5788), (1000, 6000))
        self.assertEqual(dashboard._rounded_axis_bounds(3571, 4749), (3400, 4800))

    def test_generates_readme_dashboard_from_committed_snapshots(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            history_dir = data_dir / "history"
            history_dir.mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-07-17T14:09:03+00:00",
                        "fx": {
                            "market": {
                                "USD_MMK": 4250,
                                "THB_MMK": 116.4384,
                                "collected_at_utc": "2026-07-17T14:09:03+00:00",
                            },
                            "official_reference": {"USD_MMK": 2100},
                            "market_vs_official_spread_pct": 102.38,
                            "retail_cash": {
                                "collected_at_utc": "2026-07-17T14:09:03+00:00",
                                "quotes": {
                                    currency: {
                                        "pair": f"{currency}/THB",
                                        "denomination": denomination,
                                        "buy_thb_per_unit": buying,
                                        "sell_thb_per_unit": selling,
                                    }
                                    for currency, denomination, buying, selling in (
                                        ("USD", "100", 33.5, 33.58),
                                        ("GBP", "50", 45.0, 45.15),
                                        ("EUR", "500-100", 38.3, 38.45),
                                        ("JPY", "10000-5000", 0.206, 0.2075),
                                        ("CNY", "100", 4.93, 4.95),
                                    )
                                },
                            },
                        },
                        "fuel": {
                            "gasoline_95_mmk_per_litre_market": 3330,
                            "diesel_mmk_per_litre_market": 3220,
                            "as_of": "2026-07-17",
                        },
                        "errors": [],
                    }
                )
            )
            (data_dir / "exchange_rates.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-07-18T01:30:00+00:00",
                        "market": {"collected_at_utc": "2026-07-17T14:09:03+00:00"},
                        "retail_cash": {
                            "collected_at_utc": "2026-07-17T14:09:03+00:00"
                        },
                    }
                )
            )
            for filename, fieldnames, row in (
                (
                    "exchange_rates.csv",
                    ["ts_utc", "usd_mmk_market"],
                    ["2026-07-17T04:09:03+00:00", "4250"],
                ),
                (
                    "fuel.csv",
                    [
                        "ts_utc",
                        "as_of",
                        "gasoline_95_mmk_per_litre_market",
                        "diesel_mmk_per_litre_market",
                        "source",
                        "provenance",
                    ],
                    [
                        "2026-07-17T04:49:16+00:00",
                        "2026-07-17",
                        "3330",
                        "3220",
                        "Max Energy Myanmar daily station prices (median across stations)",
                        "scheduled",
                    ],
                ),
            ):
                with (history_dir / filename).open("w", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(fieldnames)
                    writer.writerow(row)

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn("<svg", svg)
        self.assertIn("Myanmar market dashboard", svg)
        self.assertIn("Snapshot generated 17 Jul 2026, 20:39 MMT", svg)
        self.assertIn("USD / MMK proxy", svg)
        self.assertIn("4,250", svg)
        self.assertIn("P2P · 17 Jul 20:39 MMT · 6 h", svg)
        self.assertIn("SuperRich Thailand cash FX", svg)
        for pair in ("USD / THB", "GBP / THB", "EUR / THB", "JPY / THB", "CNY / THB"):
            self.assertIn(pair, svg)
        self.assertIn("Buy 33.50", svg)
        self.assertIn('class="sparkline"', svg)
        self.assertNotIn("Sell 33.58", svg)
        self.assertIn("Daily · 17 Jul 20:39 MMT", svg)
        self.assertNotIn("Gold / tical", svg)
        self.assertIn("95 octane / L", svg)
        self.assertIn("3,330", svg)
        self.assertIn("Max median · 17 Jul · daily", svg)
        self.assertIn("Market USD / MMK trend", svg)
        self.assertIn("P2P market", svg)
        self.assertIn("CBM official", svg)
        self.assertIn("2 of 8 minimum observations", svg)
        self.assertIn("<polyline", svg)
        self.assertIn("1 scheduled", svg)

    def test_fuel_trend_excludes_iso_dated_rows_from_other_sources(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            history_dir = data_dir / "history"
            history_dir.mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-07-17T14:09:03+00:00",
                        "fx": {"market": {}},
                        "fuel": {},
                        "errors": [],
                    }
                )
            )
            with (history_dir / "fuel.csv").open("w", newline="") as fh:
                writer = csv.DictWriter(
                    fh,
                    fieldnames=[
                        "ts_utc",
                        "as_of",
                        "gasoline_95_mmk_per_litre_market",
                        "diesel_mmk_per_litre_market",
                        "source",
                        "provenance",
                    ],
                )
                writer.writeheader()
                for day in range(9, 17):
                    writer.writerow(
                        {
                            "ts_utc": f"2026-07-{day:02d}T00:00:00+00:00",
                            "as_of": f"2026-07-{day:02d}",
                            "gasoline_95_mmk_per_litre_market": 9000 + day,
                            "diesel_mmk_per_litre_market": 8000 + day,
                            "source": "Unrelated ISO-dated source",
                            "provenance": "backfill",
                        }
                    )
                writer.writerow(
                    {
                        "ts_utc": "2026-07-17T00:00:00+00:00",
                        "as_of": "2026-07-17",
                        "gasoline_95_mmk_per_litre_market": 3330,
                        "diesel_mmk_per_litre_market": 3220,
                        "source": "Max Energy Myanmar daily station prices (median across stations)",
                        "provenance": "scheduled",
                    }
                )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn("No trend observations", svg)
        self.assertIn("No observations in the last 30 days", svg)
        self.assertIn("Daily · unavailable", svg)
        self.assertNotIn("9,016", svg)

    def test_stale_rates_show_last_observation_and_fuel_uses_source_date(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "fx": {
                            "market": {
                                "USD_MMK": 4595,
                                "THB_MMK": 126.58,
                                "collected_at_utc": "2026-10-05T14:59:04+00:00",
                            },
                            "retail_cash": {
                                "collected_at_utc": "2026-08-27T11:50:35+00:00",
                                "quotes": {
                                    "USD": {"buy_thb_per_unit": 32.8}
                                },
                            },
                        },
                        "fuel": {"gasoline_95_mmk_per_litre_market": 3685},
                        "errors": [],
                    }
                )
            )
            (data_dir / "fuel.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "as_of": "2026-11-29",
                    }
                )
            )
            (data_dir / "exchange_rates.json").write_text(
                json.dumps(
                    {
                        "retail_cash": {
                            "source_updated_at_utc": "2026-11-28T04:12:00+00:00"
                        }
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn('class="metric-note stale"', svg)
        self.assertEqual(svg.count("Stale · last 05 Oct 2026, 21:29 MMT"), 2)
        self.assertIn('class="freshness stale"', svg)
        self.assertIn("Stale · last 27 Aug 2026, 18:20 MMT", svg)
        self.assertIn("Max median · 29 Nov · daily", svg)
        self.assertNotIn("Max median · 30 Nov · daily", svg)

    def test_market_rate_cards_use_independent_source_timestamps(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "fx": {
                            "market": {
                                "USD_MMK": 5361,
                                "THB_MMK": 160.1,
                                "USD_THB": 33.5,
                                "source": "Bybit P2P USDT/MMK midpoint",
                                "collected_at_utc": "2026-11-29T23:00:00+00:00",
                                "thb_collected_at_utc": "2026-11-28T00:00:00+00:00",
                                "thb_source": "P2P cross rate",
                            }
                        },
                        "fuel": {},
                        "errors": [],
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn(
            "Bybit P2P · 30 Nov 05:30 MMT · 6 h",
            svg,
        )
        self.assertIn("Stale · last 28 Nov 2026, 06:30 MMT", svg)
        self.assertNotIn(
            "Bybit P2P · 28 Nov 06:30 MMT · 6 h",
            svg,
        )

    def test_explicit_missing_thb_timestamp_stays_unknown(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "fx": {
                            "market": {
                                "USD_MMK": 5361,
                                "THB_MMK": 160.1,
                                "source": "Bybit P2P USDT/MMK midpoint",
                                "collected_at_utc": "2026-11-29T23:00:00+00:00",
                                "thb_collected_at_utc": None,
                            }
                        },
                        "fuel": {},
                        "errors": [],
                    }
                )
            )
            (data_dir / "exchange_rates.json").write_text(
                json.dumps(
                    {
                        "market": {
                            "THB_MMK": 150.0,
                            "collected_at_utc": "2026-11-29T23:00:00+00:00",
                        }
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn(
            "Bybit P2P · 30 Nov 05:30 MMT · 6 h",
            svg,
        )
        self.assertIn(
            "THB/MMK cross · observation time unavailable",
            svg,
        )
        self.assertNotIn("THB/MMK cross · 30 Nov 05:30 MMT", svg)

    def test_missing_rate_timestamps_are_reported_as_unknown(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00",
                        "fx": {
                            "market": {
                                "USD_MMK": 4595,
                                "collected_at_utc": "2026-11-30T00:01:00",
                            },
                            "retail_cash": {"quotes": {"USD": {}}},
                        },
                        "fuel": {},
                        "errors": [],
                    }
                )
            )
            (data_dir / "exchange_rates.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00",
                        "market": {},
                        "retail_cash": {},
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertEqual(svg.count("P2P · observation time unverified"), 1)
        self.assertEqual(
            svg.count("THB/MMK cross · observation time unavailable"),
            1,
        )
        self.assertEqual(svg.count("Daily · observation time unavailable"), 1)
        self.assertIn("Max median · source date unavailable", svg)

    def test_cash_freshness_prefers_source_publication_timestamp(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "fx": {
                            "market": {},
                            "retail_cash": {
                                "collected_at_utc": "2026-08-27T11:50:35+00:00",
                                "source_updated_at_utc": "2026-11-28T04:12:00+00:00",
                                "quotes": {"USD": {"buy_thb_per_unit": 32.8}},
                            },
                        },
                        "fuel": {},
                        "errors": [],
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn("Stale · last 28 Nov 2026, 10:42 MMT", svg)
        self.assertNotIn("Stale · last 27 Aug 2026", svg)

    def test_fuel_staleness_uses_source_date_instead_of_snapshot_time(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "history").mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "fx": {},
                        "fuel": {"gasoline_95_mmk_per_litre_market": 3685},
                        "errors": [],
                    }
                )
            )
            (data_dir / "fuel.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-11-30T00:00:00+00:00",
                        "as_of": "2026-11-28",
                    }
                )
            )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertEqual(svg.count('class="metric-note stale"'), 1)
        self.assertEqual(svg.count("Stale · last 28 Nov · daily"), 1)

    def test_fx_trend_includes_official_reference_after_history_is_established(self):
        with TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            history_dir = data_dir / "history"
            history_dir.mkdir(parents=True)
            (data_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "updated_at_utc": "2026-07-17T14:09:03+00:00",
                        "fx": {
                            "market": {"USD_MMK": 4250},
                            "official_reference": {"USD_MMK": 2100},
                        },
                        "fuel": {},
                        "errors": [],
                    }
                )
            )
            with (history_dir / "exchange_rates.csv").open("w", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=["ts_utc", "usd_mmk_market"])
                writer.writeheader()
                for day in range(10, 18):
                    writer.writerow(
                        {
                            "ts_utc": f"2026-07-{day:02d}T00:00:00+00:00",
                            "usd_mmk_market": 4200 + day,
                        }
                    )

            output = Path(tmp) / "dashboard.svg"
            dashboard.generate_dashboard(data_dir=data_dir, output_path=output)
            svg = output.read_text()

        self.assertIn("Last 30 days · P2P market with CBM reference", svg)
        self.assertIn("CBM official", svg)
        self.assertIn('stroke-dasharray="4 4"', svg)
        self.assertNotIn("Same-scale comparison", svg)


if __name__ == "__main__":
    unittest.main()
