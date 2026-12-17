<div align="center">

# OrderBlock Quant

**Real-Time Institutional Order Flow, Market Structure & Quantitative Trading Terminal for NSE F&O**

[![Live Demo](https://img.shields.io/badge/Live_Terminal-orderblock--quant.vercel.app-10b981?style=for-the-badge&logo=vercel)](https://orderblock-quant.vercel.app)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React_18-TypeScript-3178C6?style=for-the-badge&logo=react&logoColor=white)](https://react.dev/)
[![DuckDB](https://img.shields.io/badge/DuckDB-Parquet-FFF000?style=for-the-badge&logo=duckdb&logoColor=black)](https://duckdb.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](./LICENSE)

*Built by [Krishna Goyal](https://github.com/bcs2025047-maker)*

</div>

---

## Overview

**OrderBlock Quant** is a full-stack, real-time quantitative trading terminal engineered to track **221 NSE F&O symbols** simultaneously. It combines institutional market-structure detection (Order Blocks, Fair Value Gaps, Liquidity Sweeps, Multi-Timeframe Confluence) with a **4-Stage Conviction Funnel**, **Sectoral Money Flow** analytics, a **Walk-Forward Backtest Lab**, and a **Persistent Trade Journal**—all engineered to run at **₹0/month infrastructure cost** on free-tier cloud resources.

---

## Core Workspaces

| Workspace | Purpose | Key Capabilities |
| :--- | :--- | :--- |
| **1. Live Terminal** | Real-time charting & microstructure telemetry | 221-symbol X-Ray scanner (`BULL / BEAR / CHOP`), TradingView Lightweight Charts with custom Canvas `ZonePrimitive` overlays (5m OBs, HTF Zones, FVGs, Liquidity Pools, VWAP), and live ATR/ADX/CHOP/RVOL inspector. |
| **2. Top Picks (Conviction Funnel)** | Institutional narrowing funnel (`221 → 40 → 6`) | Stage 1 Universe Pulse & breadth distribution gate, Stage 2 `8 → 5 → 4 → 3` Bullish/Bearish conviction pyramids, Stage 3 Top 3 Spotlight Picks, and Stage 4 Click-to-Inspect Trade Card Modal with SL/T1/T2 and R:R. |
| **3. Money Flow** | Sectoral rotation & institutional breadth | Real-time sectoral heatmaps, advance/decline breadth pulse strips, and institutional stock-flow rankings across NSE F&O sectors. |
| **4. Backtest Lab** | Strategy validation & risk simulation | Walk-forward out-of-sample backtesting across Parquet history with configurable R:R, ATR stop buffers, MTF/FVG/VWAP/Chop/ADX filters, slippage modeling, and Monte Carlo drawdown simulation. |
| **5. Trade Journal** | Execution discipline & R-multiple analytics | Fixed-fractional NSE position sizer, persistent PostgreSQL trade logging, realized R-multiple equity curve, and confluence tag attribution (`OB`, `MTF`, `FVG`, `VWAP`, `TRAP`, `BREAKER`). |

> For a complete breakdown of every workspace, indicator, and workflow, see **[docs/FEATURES.md](./docs/FEATURES.md)**.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Feeds["2-Tier Hybrid Market Data"]
        WS["FYERS DataSocket WS\n(Tier 1: 100 Symbols)"]
        REST["FYERS Quotes Poller\n(Tier 2: 121 Symbols · 60s)"]
        REP["DuckDB Parquet Replay\n(1x – 100x / MAX Speed)"]
    end

    subgraph Backend["FastAPI + QuantEngine (Render Free · 512 MB RAM)"]
        SM["StreamManager\nAsync Queue + 4Hz Fanout"]
        QE["QuantEngine\nOB · FVG · VWAP · ADX · CHOP"]
        FA["OrderBlockFunnel & MoneyFlow\nAnalyzers"]
        BT["Walk-Forward Simulator\n+ Monte Carlo"]
    end

    subgraph Storage["Zero-Cost Persistence"]
        PQ["Local DuckDB Parquet\n(5m · 1h · 1d)"]
        NEON["Neon PostgreSQL\n(Journal + Auth + Parquet Snapshots)"]
    end

    subgraph Frontend["React + Vite + TypeScript (Vercel)"]
        UI["5 Workspaces + Lightweight Charts\nCustom Canvas ZonePrimitive"]
    end

    WS & REST & REP --> SM --> QE --> FA
    PQ <--> QE
    PQ <--> BT
    PQ <-->|gzip tar snapshot| NEON
    SM & FA & BT <-->|REST + WebSockets| UI
```

> For deep technical details on memory optimization, quota guards, and data pipelines, see **[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md)**.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, AsyncIO WebSockets |
| **Quant & Data Engine** | DuckDB, Parquet, NumPy, FYERS API v3 (`fyers-apiv3`) |
| **Database & Persistence** | Neon PostgreSQL, SQLAlchemy ORM, gzip Parquet Snapshot Cache |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, TradingView Lightweight Charts |
| **Infrastructure & DevOps** | Vercel (Frontend CDN), Render (Backend Web Service), UptimeRobot / Cron Keep-Alive |

---

## Key Engineering Highlights

* **₹0 2-Tier Hybrid Market Feed:** Maximizes FYERS Standard Plan limits by streaming the top 100 F&O symbols over real-time WebSockets while batch-polling the remaining 121 symbols every 60s during NSE market hours (`09:15–15:30 IST`), automatically yielding during historical syncs and halting gracefully on daily quota limits (`-360`).
* **Local 1h Resampling:** Derives NSE 1-hour candles locally in DuckDB from 5-minute Parquet files, cutting FYERS Historical API usage by 33%.
* **Ephemeral-Disk Persistence via Neon Snapshots:** Compresses local `5m/1h/1d` Parquet files into a `.tar.gz` snapshot stored in Neon PostgreSQL so container restarts on Render restore all 221 symbols in ~2–3 seconds.
* **512 MB RAM Stability:** Backgrounded non-blocking syncs, explicit `gc.collect()` boundaries, lock-free `/api/health` checks, and sanitized/deduplicated OHLCV streams to eliminate Lightweight Charts null-render crashes.

---

## Local Development Setup

### Prerequisites
* Python 3.11+
* Node.js 18+
* A FYERS API v3 App (`Client ID`, `Secret Key`, `Redirect URI`) and a PostgreSQL URL (e.g., Neon Free).

### 1. Clone the Repository
```bash
git clone https://github.com/bcs2025047-maker/orderblock-quant.git
cd orderblock-quant
```

### 2. Backend Setup
```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

Create a `backend/.env` file:
```env
DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require
FYERS_CLIENT_ID=YOUR_CLIENT_ID
FYERS_SECRET_KEY=YOUR_SECRET_KEY
FYERS_REDIRECT_URI=http://127.0.0.1:8000/api/auth/callback
FRONTEND_URL=http://localhost:5173
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
DEFAULT_FEED_MODE=replay
```

Start the FastAPI server:
```bash
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup
```bash
cd frontend
npm install
```

Create a `frontend/.env.local` file:
```env
VITE_API_BASE=http://127.0.0.1:8000
```

Start the Vite dev server:
```bash
npm run dev
```

Open `http://localhost:5173` in your browser.

---

## Disclaimer

This software is built for **educational, research, and quantitative analysis purposes only**. It does not constitute financial advice or automated order execution. Trading in NSE Futures & Options carries significant financial risk.

---

## License

Distributed under the **MIT License**. See [LICENSE](./LICENSE) for details.