from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
import time
from typing import Any

from app.data.sectors import get_sector, is_index_symbol, normalize_symbol

IST = timezone(timedelta(hours=5, minutes=30))


class MoneyFlowAnalyzer:
    """
    Computes live institutional sectoral & stock-level money flow directly from
    the active engine's X-Ray leaderboard and intraday 5m candles.
    Works identically in LIVE FYERS and REPLAY modes with a 1.5s cache TTL
    to keep Render Free CPU/RAM usage flat.
    """

    def __init__(self, cache_ttl_sec: float = 1.5) -> None:
        self._cache_ttl = cache_ttl_sec
        self._last_computed_at: float = 0.0
        self._cached_payload: dict[str, Any] | None = None

        # Per-symbol candle flow cache keyed by symbol -> (updated_ts, flow_cr, turnover_cr)
        self._sym_flow_cache: dict[str, tuple[float, float, float]] = {}

        # Rolling history for rank-delta and 5m flow velocity:
        # entries: (monotonic_ts, sector_flow_map, sector_rank_map, stock_rank_map)
        self._history: deque[
            tuple[float, dict[str, float], dict[str, int], dict[str, int]]
        ] = deque(maxlen=180)
        self._last_hist_ts: float = 0.0

    def _compute_symbol_flow(
        self, engine: Any, symbol: str, row: dict[str, Any]
    ) -> tuple[float, float]:
        updated_ts = float(row.get("updated_ts") or 0.0)
        cached = self._sym_flow_cache.get(symbol)
        if cached is not None and cached[0] == updated_ts and updated_ts > 0:
            return cached[1], cached[2]

        flow_cr = 0.0
        turnover_cr = 0.0

        try:
            snap = engine.get_symbol_snapshot(symbol, max_bars=75)
            candles = snap.get("candles", []) if snap else []
            if candles:
                last_time = int(candles[-1]["time"])
                session_day = datetime.fromtimestamp(last_time, tz=IST).date()

                raw_flow = 0.0
                raw_turnover = 0.0
                for c in candles:
                    if datetime.fromtimestamp(int(c["time"]), tz=IST).date() != session_day:
                        continue
                    h = float(c["high"])
                    l = float(c["low"])
                    cl = float(c["close"])
                    op = float(c["open"])
                    vol = float(c.get("volume") or 0.0)
                    if vol <= 0:
                        continue

                    typical = (h + l + cl) / 3.0
                    bar_turnover = typical * vol
                    raw_turnover += bar_turnover

                    rng = h - l
                    if rng > 1e-9:
                        clv = ((cl - l) - (h - cl)) / rng  # [-1, +1]
                    else:
                        clv = 1.0 if cl > op else (-1.0 if cl < op else 0.0)
                    raw_flow += clv * bar_turnover

                flow_cr = raw_flow / 1e7
                turnover_cr = raw_turnover / 1e7
        except Exception:
            pass

        # Fallback directional flow proxy if candles lack volume
        if turnover_cr <= 0.0:
            chg = float(row.get("change_pct") or 0.0)
            rvol = min(float(row.get("rvol") or 1.0), 4.0)
            flow_cr = chg * rvol * 1.5

        self._sym_flow_cache[symbol] = (updated_ts, flow_cr, turnover_cr)
        return flow_cr, turnover_cr

    def _get_baseline(
        self, now: float, lookback_sec: float = 120.0
    ) -> tuple[dict[str, float], dict[str, int], dict[str, int]]:
        if not self._history:
            return {}, {}, {}
        target = now - lookback_sec
        chosen = self._history[0]
        for entry in self._history:
            if entry[0] <= target:
                chosen = entry
            else:
                break
        return chosen[1], chosen[2], chosen[3]

    def compute(self, engine: Any, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if (
            not force
            and self._cached_payload is not None
            and (now - self._last_computed_at) < self._cache_ttl
        ):
            return self._cached_payload

        lb = engine.get_leaderboard()
        all_rows: dict[str, dict[str, Any]] = {}
        for bucket in ("bullish", "bearish", "choppy"):
            for r in lb.get(bucket, []):
                sym = r.get("symbol")
                if sym and not is_index_symbol(sym):
                    all_rows[sym] = r

        prev_sec_flow, prev_sec_rank, prev_stock_rank = self._get_baseline(now, 120.0)

        stocks: list[dict[str, Any]] = []
        sector_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

        adv = 0
        dec = 0
        flat = 0
        bull_reg = 0
        bear_reg = 0
        chop_reg = 0
        total_net_flow = 0.0
        total_turnover = 0.0
        rvol_sum = 0.0

        for sym, row in all_rows.items():
            sector = get_sector(sym)
            ltp = float(row.get("ltp") or 0.0)
            chg = float(row.get("change_pct") or 0.0)
            rvol = float(row.get("rvol") or 0.0)
            vwap_dist = float(row.get("vwap_dist_atr") or 0.0)
            signed_score = float(row.get("signed_score") or 0.0)
            score = float(row.get("score") or 0.0)
            regime = str(row.get("regime") or "CHOPPY")

            flow_cr, turnover_cr = self._compute_symbol_flow(engine, sym, row)

            # Composite institutional strength combining price impulse, VWAP ATR distance,
            # engine signed score, and capped relative volume
            rvol_mult = max(0.5, min(rvol if rvol > 0 else 1.0, 3.0))
            strength = round(
                (chg * 1.6 + vwap_dist * 1.4 + (signed_score / 25.0)) * (0.65 + 0.35 * rvol_mult),
                2,
            )

            if chg > 0.05:
                adv += 1
            elif chg < -0.05:
                dec += 1
            else:
                flat += 1

            if regime == "BULLISH":
                bull_reg += 1
            elif regime == "BEARISH":
                bear_reg += 1
            else:
                chop_reg += 1

            total_net_flow += flow_cr
            total_turnover += turnover_cr
            rvol_sum += rvol

            item = {
                "symbol": sym,
                "short": normalize_symbol(sym),
                "sector": sector,
                "ltp": round(ltp, 2),
                "change_pct": round(chg, 2),
                "net_flow_cr": round(flow_cr, 2),
                "turnover_cr": round(turnover_cr, 2),
                "strength": strength,
                "score": round(score, 1),
                "signed_score": round(signed_score, 1),
                "rvol": round(rvol, 2),
                "vwap_dist_atr": round(vwap_dist, 2),
                "regime": regime,
                "oi_signal": str(row.get("oi_signal") or ""),
                "mtf_confluence": bool(row.get("mtf_confluence", False)),
                "latest_sweep": row.get("latest_sweep"),
                "active_ob_count": int(row.get("active_ob_count") or 0),
                "rank": 0,
                "rank_delta": 0,
            }
            stocks.append(item)
            sector_buckets[sector].append(item)

        # Rank all stocks by strength descending for rank_delta tracking
        stocks.sort(key=lambda x: (x["strength"], x["net_flow_cr"]), reverse=True)
        cur_stock_rank: dict[str, int] = {}
        for idx, st in enumerate(stocks, start=1):
            st["rank"] = idx
            cur_stock_rank[st["symbol"]] = idx
            old_r = prev_stock_rank.get(st["symbol"])
            st["rank_delta"] = (old_r - idx) if old_r is not None else 0

        # Aggregate per-sector money flow
        sectors: list[dict[str, Any]] = []
        for sec, items in sector_buckets.items():
            n = len(items)
            if n == 0:
                continue
            s_adv = sum(1 for x in items if x["change_pct"] > 0.05)
            s_dec = sum(1 for x in items if x["change_pct"] < -0.05)
            s_net_flow = sum(x["net_flow_cr"] for x in items)
            s_turnover = sum(x["turnover_cr"] for x in items)
            s_avg_strength = sum(x["strength"] for x in items) / n
            s_avg_chg = sum(x["change_pct"] for x in items) / n
            s_avg_rvol = sum(x["rvol"] for x in items) / n
            flow_delta = s_net_flow - prev_sec_flow.get(sec, s_net_flow)

            leader = max(items, key=lambda x: x["strength"])
            laggard = min(items, key=lambda x: x["strength"])

            sectors.append(
                {
                    "sector": sec,
                    "net_flow_cr": round(s_net_flow, 2),
                    "flow_delta_cr": round(flow_delta, 2),
                    "turnover_cr": round(s_turnover, 2),
                    "avg_strength": round(s_avg_strength, 2),
                    "avg_change_pct": round(s_avg_chg, 2),
                    "avg_rvol": round(s_avg_rvol, 2),
                    "advances": s_adv,
                    "declines": s_dec,
                    "total": n,
                    "bull_pct": round((s_adv / n) * 100.0, 1),
                    "top_gainer": leader["short"],
                    "top_loser": laggard["short"],
                    "rank": 0,
                    "rank_delta": 0,
                }
            )

        sectors.sort(key=lambda s: (s["net_flow_cr"], s["avg_strength"]), reverse=True)
        cur_sec_rank: dict[str, int] = {}
        cur_sec_flow: dict[str, float] = {}
        for idx, sec in enumerate(sectors, start=1):
            sec["rank"] = idx
            cur_sec_rank[sec["sector"]] = idx
            cur_sec_flow[sec["sector"]] = sec["net_flow_cr"]
            old_r = prev_sec_rank.get(sec["sector"])
            sec["rank_delta"] = (old_r - idx) if old_r is not None else 0

        # Record rolling history every 5 seconds
        if stocks and (now - self._last_hist_ts) >= 5.0:
            self._history.append((now, cur_sec_flow, cur_sec_rank, cur_stock_rank))
            self._last_hist_ts = now

        total_syms = len(stocks)
        sentiment_score = (
            round(((adv - dec) / total_syms) * 100.0, 1) if total_syms > 0 else 0.0
        )
        if sentiment_score >= 35:
            sentiment_label = "STRONG INFLOW"
        elif sentiment_score >= 12:
            sentiment_label = "ACCUMULATION"
        elif sentiment_score <= -35:
            sentiment_label = "HEAVY OUTFLOW"
        elif sentiment_score <= -12:
            sentiment_label = "DISTRIBUTION"
        else:
            sentiment_label = "NEUTRAL / ROTATION"

        inflows = sorted(
            [s for s in stocks if s["net_flow_cr"] >= 0],
            key=lambda x: (x["net_flow_cr"], x["strength"]),
            reverse=True,
        )
        outflows = sorted(
            [s for s in stocks if s["net_flow_cr"] < 0],
            key=lambda x: (x["net_flow_cr"], x["strength"]),
        )

        payload = {
            "breadth": {
                "total": total_syms,
                "advances": adv,
                "declines": dec,
                "flat": flat,
                "bullish_regime": bull_reg,
                "bearish_regime": bear_reg,
                "choppy_regime": chop_reg,
                "net_flow_cr": round(total_net_flow, 2),
                "total_turnover_cr": round(total_turnover, 2),
                "avg_rvol": round(rvol_sum / total_syms, 2) if total_syms else 0.0,
                "sentiment_score": sentiment_score,
                "sentiment_label": sentiment_label,
            },
            "sectors": sectors,
            "inflows": inflows,
            "outflows": outflows,
            "all_stocks": stocks,
            "updated_ts": time.time(),
        }

        self._cached_payload = payload
        self._last_computed_at = now
        return payload


moneyflow_analyzer = MoneyFlowAnalyzer()