---
title: Market data source recovery and freshness
date: 2026-11-30
status: implemented
---

# Market data source recovery and freshness

The dashboard generated on 30 November showed P2P rates collected on
5 October and SuperRich cash quotes collected on 27 August. The daily cash
collector received a 404, and the next market FX refresh overwrote its error
in the shared snapshot.

The cash collector now uses the public feed behind the OH! RiCH Sindhorn
Tower rate table. It stores the source's Bangkok publication time as both
raw text and normalized UTC. A live check retrieved all five currencies,
published on 28 November at 10:42 Bangkok time.

The initial market change tried Bybit before the USD/MMK-only Binance
fallback. The first local check could not resolve Bybit's public endpoint.
A later GitHub Actions run reached it, found USDT/MMK ads, and returned no
USDT/THB sell ads.

The dashboard shows source dates and flags stale values. Each topic
retains its latest errors until its next collection attempt.

## Follow-up on the USD/MMK proxy

The [YGN Meet methodology](https://rate.ygnmeet.com/methodology/) documents
separate two-sided Bybit calculations for its USDT/MMK rate, while its USD/MMK
index comes from ETCurrency. This dashboard uses the same two-sided book
approach to publish an explicitly labeled USD/MMK proxy.
For each side it removes ads more than 3% from the side median, then takes the
highest remaining buy price and lowest remaining sell price. Their average is
the midpoint. This is a fresh calculation from the live Bybit book, not YGN's
separate hourly ETCurrency index.

The collector requests up to 20 ads from each MMK side. It can refresh USD/MMK
without a THB book. It prefers a Bybit THB sell book for the THB/MMK cross and
uses the legacy aggregate when that book is empty. The THB/MMK cross keeps a
separate observation time; if both sources fail, the dashboard retains and
dates the last known value separately.
