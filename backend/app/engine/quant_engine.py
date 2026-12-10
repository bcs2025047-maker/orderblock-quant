from collections import deque
from dataclasses import dataclass, field
import time

import duckdb
import numpy as np

from app.config.universe import DATA_DIR, safe_symbol_filename
from app.engine.kernels import (
    compute_adx,
    compute_atr_latest,
    compute_choppiness,
    compute_rvol,
    compute_session_vwap,
    warmup_kernels,
)
from app.engine.ring_buffer import OHLCVRingBuffer
from app.engine.structure import (
    FairValueGap,
    LiquidityPool,
    LiquiditySweep,
    MarketXRayRow,
    OrderBlock,
    detect_liquidity_pools_and_sweeps,
    detect_order_blocks_and_fvgs,
    link_mtf_confluence,
    score_market_xray,
)
from app.feeds.base import MarketTick


@dataclass
class SymbolState:
    symbol: str
    buf_5m: OHLCVRingBuffer = field(default_factory=lambda: OHLCVRingBuffer(512, 300))
    buf_1h: OHLCVRingBuffer = field(default_factory=lambda: OHLCVRingBuffer(256, 3600))
    buf_1d: OHLCVRingBuffer = field(default_factory=lambda: OHLCVRingBuffer(256, 86400))

    obs_5m: list[OrderBlock] = field(default_factory=list)
    obs_1h: list[OrderBlock] = field(default_factory=list)
    obs_1d: list[OrderBlock] = field(default_factory=list)
    fvgs_5m: list[FairValueGap] = field(default_factory=list)
    pools: list[LiquidityPool] = field(default_factory=list)
    sweeps: list[LiquiditySweep] = field(default_factory=list)

    bias_5m: str = "NEUTRAL"
    prev_close: float = 0.0
    last_oi: int = 0
    xray: MarketXRayRow | None = None


class QuantEngine:
    """
    Event-driven incremental quant engine tracking multi-timeframe Order Blocks,
    Liquidity Sweeps, MTF Confluence, Market X-Ray rankings, and p99 tick latency.
    """

    def __init__(self, symbols: list[str], latency_window: int = 5000):
        warmup_kernels()
        self.symbols = symbols
        self.states: dict[str, SymbolState] = {s: SymbolState(symbol=s) for s in symbols}
        self._latencies_us: deque[float] = deque(maxlen=latency_window)
        self.ticks_processed: int = 0
        self._start_wall: float = time.perf_counter()

    def warmup_from_parquet(self, before_ts: int | None = None) -> int:
        """
        Bulk-load historical 5m, 1h, and 1d Parquet candles in 3 vectorized DuckDB queries.
        Pass `before_ts` to prevent lookahead bias when replaying a historical date.
        """
        loaded_total = 0
        where_clause = f"WHERE timestamp < {int(before_ts)}" if before_ts is not None else ""

        for tf_name, attr_name in (("5m", "buf_5m"), ("1h", "buf_1h"), ("1d", "buf_1d")):
            tf_dir = DATA_DIR / tf_name
            if not tf_dir.exists() or not any(tf_dir.glob("*.parquet")):
                continue
            glob_path = (tf_dir / "*.parquet").as_posix()
            rows = duckdb.sql(
                f"""
                SELECT symbol, timestamp, open, high, low, close, volume
                FROM read_parquet('{glob_path}')
                {where_clause}
                ORDER BY symbol ASC, timestamp ASC
                """
            ).fetchall()

            grouped: dict[str, list[tuple]] = {}
            for sym, ts, o, h, l, c, v in rows:
                if sym in self.states:
                    grouped.setdefault(sym, []).append((ts, o, h, l, c, v))

            for sym, sym_rows in grouped.items():
                getattr(self.states[sym], attr_name).load_historical(sym_rows)
                loaded_total += len(sym_rows)

        for st in self.states.values():
            _, _, _, _, c_1d, _ = st.buf_1d.views()
            if len(c_1d) > 0:
                st.prev_close = float(c_1d[-1])

            self._recompute_htf(st)
            self._recompute_5m_structure(st)
            if st.buf_5m.size > 0:
                ts_5m, _, _, _, c_5m, _ = st.buf_5m.views()
                self._score_symbol(st, float(c_5m[-1]), 0, 0, int(ts_5m[-1]))

        return loaded_total

    def _recompute_htf(self, st: SymbolState) -> None:
        if st.buf_1h.size >= 15:
            ts, o, h, l, c, v = st.buf_1h.views()
            st.obs_1h, _, _ = detect_order_blocks_and_fvgs(st.symbol, "1h", ts, o, h, l, c, v)
        if st.buf_1d.size >= 15:
            ts, o, h, l, c, v = st.buf_1d.views()
            st.obs_1d, _, _ = detect_order_blocks_and_fvgs(st.symbol, "1d", ts, o, h, l, c, v)

    def _recompute_5m_structure(self, st: SymbolState) -> None:
        if st.buf_5m.size < 15:
            return
        ts, o, h, l, c, v = st.buf_5m.views()
        st.obs_5m, st.fvgs_5m, st.bias_5m = detect_order_blocks_and_fvgs(
            st.symbol, "5m", ts, o, h, l, c, v
        )
        link_mtf_confluence(st.obs_5m, st.obs_1h, st.obs_1d)

        atr = compute_atr_latest(h, l, c, 14)
        ts_1d, _, h_1d, l_1d, _, _ = st.buf_1d.views()
        st.pools, st.sweeps = detect_liquidity_pools_and_sweeps(
            ts, h, l, c, v, ts_1d, h_1d, l_1d, atr
        )

    def _score_symbol(
        self, st: SymbolState, ltp: float, oi: int, oi_delta: int, ts_now: int
    ) -> MarketXRayRow | None:
        if st.buf_5m.size < 5:
            return None
        ts, _, h, l, c, v = st.buf_5m.views()
        atr = compute_atr_latest(h, l, c, 14)
        chop = compute_choppiness(h, l, c, 14)
        adx = compute_adx(h, l, c, 14)
        vwap = compute_session_vwap(ts, h, l, c, v)
        rvol = compute_rvol(v, 20)

        prev_close = st.prev_close if st.prev_close > 0 else float(c[0])
        st.xray = score_market_xray(
            symbol=st.symbol,
            ltp=ltp,
            prev_close=prev_close,
            vwap=vwap,
            chop=chop,
            adx=adx,
            atr=atr,
            rvol=rvol,
            oi=oi,
            oi_delta=oi_delta,
            bias_5m=st.bias_5m,
            obs_5m=st.obs_5m,
            sweeps=st.sweeps,
            updated_ts=ts_now,
        )
        return st.xray

    def process_tick(self, tick: MarketTick) -> MarketXRayRow | None:
        """Hot path: ingest one tick, update MTF buffers, re-score, and record latency."""
        t0 = time.perf_counter_ns()

        st = self.states.get(tick.symbol)
        if st is None:
            st = SymbolState(symbol=tick.symbol)
            self.states[tick.symbol] = st

        if tick.prev_close > 0 and st.prev_close <= 0:
            st.prev_close = tick.prev_close

        oi_delta = tick.oi - st.last_oi if (tick.oi > 0 and st.last_oi > 0) else 0
        if tick.oi > 0:
            st.last_oi = tick.oi

        closed_5m = st.buf_5m.update_tick(tick.timestamp, tick.ltp, tick.volume)
        closed_1h = st.buf_1h.update_tick(tick.timestamp, tick.ltp, tick.volume)
        closed_1d = st.buf_1d.update_tick(tick.timestamp, tick.ltp, tick.volume)

        # Heavy structure detection only runs when a candle closes (fast O(1) path otherwise)
        if closed_1h or closed_1d:
            self._recompute_htf(st)
        if closed_5m:
            self._recompute_5m_structure(st)

        row = self._score_symbol(st, tick.ltp, tick.oi, oi_delta, tick.timestamp)

        elapsed_us = (time.perf_counter_ns() - t0) / 1000.0
        self._latencies_us.append(elapsed_us)
        self.ticks_processed += 1
        return row

    def get_telemetry(self) -> dict:
        if not self._latencies_us:
            return {"ticks": 0, "p50_us": 0.0, "p95_us": 0.0, "p99_us": 0.0, "ticks_per_sec": 0.0}
        arr = np.fromiter(self._latencies_us, dtype=np.float64)
        elapsed_sec = max(time.perf_counter() - self._start_wall, 1e-6)
        return {
            "ticks": self.ticks_processed,
            "p50_us": round(float(np.percentile(arr, 50)), 1),
            "p95_us": round(float(np.percentile(arr, 95)), 1),
            "p99_us": round(float(np.percentile(arr, 99)), 1),
            "ticks_per_sec": round(self.ticks_processed / elapsed_sec, 1),
        }

    def get_leaderboard(self) -> dict:
        rows = [st.xray for st in self.states.values() if st.xray is not None]
        bullish = sorted([r.to_dict() for r in rows if r.regime == "BULLISH"], key=lambda x: x["score"], reverse=True)
        bearish = sorted([r.to_dict() for r in rows if r.regime == "BEARISH"], key=lambda x: x["score"], reverse=True)
        choppy = sorted([r.to_dict() for r in rows if r.regime == "CHOPPY"], key=lambda x: x["chop"], reverse=True)
        return {
            "bullish": bullish,
            "bearish": bearish,
            "choppy": choppy,
            "telemetry": self.get_telemetry(),
        }

    def get_symbol_snapshot(self, symbol: str, max_bars: int = 180) -> dict | None:
        st = self.states.get(symbol)
        if st is None:
            return None
        ts, o, h, l, c, v = st.buf_5m.views()
        n = len(ts)
        start = max(0, n - max_bars)
        candles = [
            {
                "time": int(ts[i]),
                "open": round(float(o[i]), 2),
                "high": round(float(h[i]), 2),
                "low": round(float(l[i]), 2),
                "close": round(float(c[i]), 2),
                "volume": int(v[i]),
            }
            for i in range(start, n)
        ]
        return {
            "symbol": symbol,
            "xray": st.xray.to_dict() if st.xray else None,
            "candles": candles,
            "order_blocks_5m": [ob.to_dict() for ob in st.obs_5m],
            "order_blocks_htf": [ob.to_dict() for ob in (st.obs_1h + st.obs_1d)],
            "fvgs_5m": [f.to_dict() for f in st.fvgs_5m],
            "liquidity_pools": [p.to_dict() for p in st.pools],
            "liquidity_sweeps": [s.to_dict() for s in st.sweeps],
        }