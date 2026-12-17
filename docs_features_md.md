# Feature Guide — OrderBlock Quant

OrderBlock Quant is organized into **5 integrated workspaces** accessible from the top navigation bar.

---

## 1. Live Terminal (`LIVE TERMINAL`)

Designed for real-time discretionary execution and microstructure confirmation.

* **Market X-Ray Scanner (Left Panel):**
  * Tracks all 221 NSE F&O symbols in real time, categorized into **BULL**, **BEAR**, and **CHOP** regimes.
  * Displays live LTP, `% Change`, composite X-Ray Score, and structure badges (`OB`, `MTF`, `TRAP`).
  * Instant symbol search/filtering.
* **Interactive Quant Chart (Center Panel):**
  * Powered by **TradingView Lightweight Charts** with a custom Canvas `ZonePrimitive` plugin.
  * Independent toolbar toggles for **5m OBs**, **HTF Zones**, **FVGs**, **Liquidity Pools**, and **VWAP**.
  * Automatically distinguishes **FRESH**, **TESTED**, and **BREAKER** Order Blocks.
* **Microstructure Telemetry & Inspector (Right Panel):**
  * Displays live **VWAP Distance (in ATR)**, **CHOP (14)**, **ADX (14)**, **RVOL (20)**, **ATR (14)**, and **5m Bias**.
  * Lists all active 5m Order Blocks and Liquidity Pools with a one-click **LOG SETUP** button that pre-fills the Trade Journal.

---

## 2. Top Picks — Institutional Conviction Funnel (`TOP PICKS`)

A **4-stage narrowing funnel** (`221 → 40 → Top 6`) built to eliminate market noise and surface only high-conviction Order Block setups.

* **Stage 1 — Universe Pulse & Breadth Gate:**
  * Overlays normalized intraday price curves for active F&O stocks alongside a vertical `BULLISH / BEARISH` distribution bar and Bezier funnel connectors.
* **Stage 2 — 4-Tier Conviction Pyramid (`8 → 5 → 4 → 3`):**
  * Ranks the Top 20 Bullish and Top 20 Bearish stocks left-to-right across 4 ascending conviction tiers.
  * Each card displays symbol, `% Change`, mini intraday curve with shaded OB zone, `CONV (0–100)` score, and institutional buildup tag (`LONG BUILD-UP`, `SHORT COVERING`, `SHORT BUILD-UP`, `LONG UNWINDING`).
* **Stage 3 — Final Spotlight Column (`PICK-BULLISH #1–#3` & `PICK-BEARISH #1–#3`):**
  * Highlights the top 3 setups on each side with exact **OB Zone**, **Support / Resistance**, **Stop Loss**, and **Risk:Reward (`1:X`)**.
* **Stage 4 — Click-to-Inspect Trade Card Modal:**
  * Clicking any stock opens a live trade card with `RANK` (`p99.x`), `CONV`, `VWAP Alignment`, `RVOL / ADX / CHOP`, an inline structure chart (`OB`, `VWAP`, `SL`, `T1`, `T2`), and a one-click **OPEN 5M ORDERBLOCK CHART** button.

---

## 3. Money Flow (`MONEY FLOW`)

Tracks institutional capital rotation across NSE sectors in real time:
* **Sectoral Heatmaps** showing relative strength and net directional flow.
* **Market Breadth Pulse Strips** tracking advancing vs. declining F&O constituents.
* **Institutional Stock Flow** tables with one-click jump to the Live Terminal chart.

---

## 4. Backtest Lab (`BACKTEST LAB`)

Walk-forward quantitative strategy simulator running directly on local DuckDB Parquet history:
* Configurable **Train/Test split**, **Risk:Reward**, **ATR SL Buffer**, **Slippage (bps)**, and **Risk per Trade (%)**.
* Toggleable confluence filters: **MTF Alignment**, **FVG Imbalance**, **VWAP Filter**, **Liquidity Sweep**, **Breakeven at 1R**, **Min Impulse RVOL**, **Choppiness Max**, and **ADX Min**.
* **Monte Carlo Simulation** (up to 5,000 runs) for drawdown and equity-curve stress testing.

---

## 5. Trade Journal (`JOURNAL`)

PostgreSQL-backed execution journal and risk manager:
* **Fixed-Fractional Position Sizer:** Computes exact share/lot quantity, rupee risk, and leverage from capital, risk `%`, entry, stop, and target.
* **Persistent Trade Log:** Tracks open and closed trades with fees, setup tags (`OB`, `MTF`, `FVG`, `VWAP`, `TRAP`, `BREAKER`), and execution notes.
* **Performance Analytics:** Net P&L (INR), Cumulative R, Win Rate, Profit Factor, Expectancy (R), Max Drawdown (R), Realized R-Multiple Equity Curve, and Confluence Tag Attribution.