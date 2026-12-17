# Technical Architecture — OrderBlock Quant

This document details the backend data pipeline, real-time streaming architecture, storage strategy, and production constraints behind **OrderBlock Quant**.

---

## 1. Repository Structure

```text
orderblock-quant/
├── backend/
│   ├── app/
│   │   ├── backtest/         # Walk-forward simulator & Monte Carlo engine
│   │   ├── config/           # NSE F&O 221-symbol universe & DATA_DIR paths
│   │   ├── data/             # FYERS incremental sync, DuckDB Parquet merge, Neon snapshot cache
│   │   ├── engine/           # QuantEngine (OB/FVG/Liquidity), MoneyFlow, Conviction Funnel
│   │   ├── feeds/            # FYERS OAuth, DataSocket WS, 2-Tier Hybrid Feed, DuckDB Replay
│   │   ├── journal/          # SQLAlchemy models, position sizer, trade analytics
│   │   ├── services/         # StreamManager (async queue consumer + WebSocket fanout)
│   │   └── main.py           # FastAPI application, lifespan hooks, REST & WS routes
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/       # TopBar, QuantChart, ScannerPanel, InspectorPanel,
│   │   │                     # OrderBlockFunnelWorkspace, MoneyFlowWorkspace,
│   │   │                     # BacktestLab, JournalWorkspace
│   │   ├── lib/              # API/WS client, ZonePrimitive (custom Lightweight Charts plugin)
│   │   ├── types/            # Strict TypeScript interfaces for market & funnel payloads
│   │   └── App.tsx           # Workspace router & live WebSocket state
│   └── index.html            # SEO metadata & JSON-LD structured data
├── docs/
│   ├── ARCHITECTURE.md
│   └── FEATURES.md
└── render.yaml               # Render deployment blueprint
```

---

## 2. 2-Tier Hybrid Market Data Pipeline

FYERS' Standard Plan limits DataSocket WebSockets to **100 symbols** and Data REST APIs to **50 req/min** and **5,000 req/day**. To stream all **221 NSE F&O symbols** at ₹0 cost:

1. **Tier 1 (Symbols `1–100`):** Streamed in real time over `FyersFeedAdapter` (FYERS DataSocket WebSocket).
2. **Tier 2 (Symbols `101–221`):** Polled via `HybridFyersFeedAdapter` in 3 batches of 50 symbols every **60 seconds** using the FYERS Quotes REST API, normalized into the exact same `MarketTick` format as Tier 1.
3. **Quota Safeguards:**
   * **Market-Hours Gating:** Tier-2 polling pauses automatically outside `09:15–15:30 IST` (Mon–Fri), keeping daily polling at ~1,125 requests/day.
   * **Sync Yielding:** Polling pauses automatically while `SYNC 3D` is running so combined Quotes + History calls never breach the 50 req/min limit.
   * **Graceful `-360` Handling:** If FYERS returns a daily quota error (`-360`), the poller sleeps until the next IST trading day instead of spamming the API.
4. **DuckDB Replay Mode:** Outside market hours (or for strategy review), `ReplayFeedAdapter` streams historical `5m` Parquet candles through the exact same `asyncio.Queue` at `1x`, `10x`, `30x`, `100x`, or `MAX` speed.

---

## 3. Time-Series Storage & Neon Parquet Snapshots

* **Local Analytical Store:** Historical `5m`, `1h`, and `1d` OHLCV data is stored as partitioned Parquet files under `DATA_DIR/{5m,1h,1d}/`. DuckDB performs atomic deduplicated merges (`QUALIFY ROW_NUMBER() OVER (PARTITION BY timestamp ...)`) and locally resamples `5m → 1h` NSE sessions (0 API calls).
* **Solving Ephemeral Disk Wipes on Render Free:** Because Render Free wipes local disk on every redeploy or restart, `parquet_cache.py` compresses all `*.parquet` files into a `.tar.gz` archive and upserts it into a `parquet_snapshots` table in **Neon PostgreSQL**. On server boot (`lifespan`), `restore_parquet_snapshot()` extracts all files back to disk in ~2–3 seconds before warming up `QuantEngine`.

---

## 4. Real-Time WebSocket Fanout

`StreamManager` decouples tick ingestion from UI rendering:
* **`_consume_loop`:** Drains bursts of up to 128 `MarketTick` items per event-loop turn into `QuantEngine.process_tick()`.
* **`_broadcast_loop`:** Pushes `/ws/scanner` (leaderboard + telemetry) and `/ws/chart/{symbol}` (OHLCV + Order Blocks + FVGs + Liquidity) at **4 Hz (250 ms)**.
* **On-Demand Analytical Streams:** `/ws/moneyflow` (2.0s interval) and `/ws/funnel` (2.5s interval) compute sectoral rotation and the 4-stage Conviction Funnel in worker threads (`asyncio.to_thread`) so the main FastAPI event loop stays responsive.

---

## 5. Production Reliability (512 MB RAM Budget)

* **Non-Blocking Background Sync:** `POST /api/data/sync` spawns an `asyncio.Task` and returns immediately, preventing HTTP gateway timeouts.
* **Memory Hygiene:** Explicit `gc.collect()` calls run every 25 symbols during sync and after snapshot compression to stay safely under Render Free's 512 MB RAM ceiling.
* **Lock-Free Healthcheck:** `GET /api/health` returns `{"ok": true}` in `<5 ms` without acquiring engine locks, ensuring external uptime monitors (UptimeRobot / cron-job.org) never time out during heavy syncs.
* **Frontend Chart Resilience:** `QuantChart.tsx` sanitizes, deduplicates, and strictly sorts incoming candles by ascending timestamp before calling `setData()`, preventing TradingView Lightweight Charts `Value is null` render exceptions.