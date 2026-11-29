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

The market collector now tries Bybit before the USD/MMK-only Binance
fallback. It computes THB/MMK from the median of up to ten USDT sell ads
per currency and requires samples for both currencies. Fixtures verify the
calculation. The live Bybit endpoint did not resolve in the local test, so
P2P recovery still depends on runner access and available listings.

The dashboard shows source dates and flags stale values. Each topic
retains its latest errors until its next collection attempt.
