from __future__ import annotations

from typing import Any


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if f == f else default
    except (TypeError, ValueError):
        return default


def _classify_buildup(chg_pct: float, rvol: float, above_vwap: bool) -> str:
    """Institutional activity tag derived from price, RVOL, and VWAP control."""
    strong_vol = rvol >= 1.25
    if chg_pct >= 0:
        if strong_vol and above_vwap:
            return "LONG BUILD-UP"
        return "SHORT COVERING"
    if strong_vol and not above_vwap:
        return "SHORT BUILD-UP"
    return "LONG UNWINDING"


def _pick_best_ob(
    obs: list[dict], direction: str, ltp: float
) -> dict | None:
    """Pick the closest active (FRESH/TESTED) 5m Order Block aligned with direction."""
    candidates = [
        ob
        for ob in obs
        if ob.get("status") in ("FRESH", "TESTED")
        and ob.get("direction") == direction
        and _safe_float(ob.get("zone_high")) > 0
    ]
    if not candidates:
        return None

    def dist(ob: dict) -> float:
        mid = (_safe_float(ob["zone_low"]) + _safe_float(ob["zone_high"])) / 2.0
        mtf_bonus = 0.65 if ob.get("confluence_parents") else 1.0
        fresh_bonus = 0.85 if ob.get("status") == "FRESH" else 1.0
        return abs(ltp - mid) * mtf_bonus * fresh_bonus

    return min(candidates, key=dist)


def _compute_levels(
    direction: str,
    ltp: float,
    atr: float,
    ob: dict | None,
    pools: list[dict],
) -> dict:
    """Compute Support/Resistance, OB Zone, SL, T1, T2, and R:R for the spotlight & modal cards."""
    atr_safe = atr if atr > 0 else max(ltp * 0.004, 0.5)
    is_bull = direction == "BULLISH"

    if ob:
        ob_low = round(_safe_float(ob["zone_low"]), 2)
        ob_high = round(_safe_float(ob["zone_high"]), 2)
    else:
        ob_low = round(ltp - 0.5 * atr_safe, 2)
        ob_high = round(ltp + 0.5 * atr_safe, 2)

    if is_bull:
        sl = round(min(ob_low - 0.35 * atr_safe, ltp - 0.8 * atr_safe), 2)
        risk = max(ltp - sl, atr_safe * 0.4)
        pool_targets = sorted(
            _safe_float(p.get("price"))
            for p in pools
            if _safe_float(p.get("price")) > ltp + risk * 0.9
        )
        t1 = round(pool_targets[0] if len(pool_targets) >= 1 else ltp + risk * 1.8, 2)
        t2 = round(pool_targets[1] if len(pool_targets) >= 2 else ltp + risk * 3.0, 2)
        rr = round((t2 - ltp) / risk, 1) if risk > 0 else 2.0
        return {
            "ob_low": ob_low,
            "ob_high": ob_high,
            "ob_status": ob.get("status") if ob else "ESTIMATED",
            "has_mtf": bool(ob and ob.get("confluence_parents")),
            "sl": sl,
            "t1": t1,
            "t2": t2,
            "support_1": ob_low,
            "resistance_1": t1,
            "resistance_2": t2,
            "rr": max(1.0, min(rr, 9.9)),
        }

    sl = round(max(ob_high + 0.35 * atr_safe, ltp + 0.8 * atr_safe), 2)
    risk = max(sl - ltp, atr_safe * 0.4)
    pool_targets = sorted(
        (
            _safe_float(p.get("price"))
            for p in pools
            if 0 < _safe_float(p.get("price")) < ltp - risk * 0.9
        ),
        reverse=True,
    )
    t1 = round(pool_targets[0] if len(pool_targets) >= 1 else ltp - risk * 1.8, 2)
    t2 = round(pool_targets[1] if len(pool_targets) >= 2 else ltp - risk * 3.0, 2)
    rr = round((ltp - t2) / risk, 1) if risk > 0 else 2.0
    return {
        "ob_low": ob_low,
        "ob_high": ob_high,
        "ob_status": ob.get("status") if ob else "ESTIMATED",
        "has_mtf": bool(ob and ob.get("confluence_parents")),
        "sl": sl,
        "t1": t1,
        "t2": t2,
        "resistance_1": ob_high,
        "support_1": t1,
        "support_2": t2,
        "rr": max(1.0, min(rr, 9.9)),
    }


def _compute_conviction(
    xray: dict,
    ob: dict | None,
    above_vwap: bool,
    is_bull: bool,
) -> int:
    """0-100 institutional conviction score."""
    base = min(max(_safe_float(xray.get("score"), 0.0), 0.0), 100.0)
    rvol = _safe_float(xray.get("rvol"), 1.0)
    adx = _safe_float(xray.get("adx"), 15.0)
    chop = _safe_float(xray.get("chop"), 50.0)
    chg_abs = abs(_safe_float(xray.get("change_pct"), 0.0))

    score = base * 0.50
    score += min(rvol, 4.0) * 5.0                  # up to +20
    score += min(max(adx - 15.0, 0.0), 30.0) * 0.35  # up to +10.5
    score += max(0.0, (62.0 - chop)) * 0.25        # up to ~+10
    score += min(chg_abs, 5.0) * 1.5               # up to +7.5

    if (is_bull and above_vwap) or (not is_bull and not above_vwap):
        score += 6.0
    if ob:
        score += 8.0
        if ob.get("status") == "FRESH":
            score += 4.0
        if ob.get("confluence_parents"):
            score += 6.0

    return int(max(1, min(99, round(score))))


class OrderBlockFunnelAnalyzer:
    """Builds the 221 -> 40 (20 Bull / 20 Bear) -> Top 3 Institutional Funnel payload."""

    TIER_SIZES = (8, 5, 4, 3)  # 8 + 5 + 4 + 3 = 20 per side

    def compute(self, engine: Any) -> dict:
        try:
            from app.data.sectors import get_sector
        except Exception:
            get_sector = lambda _s: "F&O"

        bullish_all: list[dict] = []
        bearish_all: list[dict] = []
        sparklines: list[dict] = []

        for sym in list(getattr(engine, "symbols", [])):
            snap = engine.get_symbol_snapshot(sym, max_bars=36)
            if not snap or not snap.get("xray"):
                continue

            xray = snap["xray"]
            ltp = _safe_float(xray.get("ltp"))
            if ltp <= 0:
                continue

            chg_pct = _safe_float(xray.get("change_pct"))
            vwap = _safe_float(xray.get("vwap"))
            atr = _safe_float(xray.get("atr"))
            rvol = _safe_float(xray.get("rvol"), 1.0)
            adx = _safe_float(xray.get("adx"), 0.0)
            chop = _safe_float(xray.get("chop"), 50.0)
            above_vwap = vwap <= 0 or ltp >= vwap

            regime = str(xray.get("regime") or "")
            is_bull = regime == "BULLISH" or (regime != "BEARISH" and chg_pct >= 0)
            direction = "BULLISH" if is_bull else "BEARISH"

            candles = snap.get("candles") or []
            closes = [_safe_float(c.get("close")) for c in candles if _safe_float(c.get("close")) > 0]
            if closes:
                base_p = closes[0]
                norm_curve = [round(((p - base_p) / base_p) * 100.0, 2) for p in closes[-28:]]
                last_vol = int(_safe_float(candles[-1].get("volume"), 0))
            else:
                norm_curve = [round(chg_pct, 2)]
                last_vol = 0

            ob = _pick_best_ob(snap.get("order_blocks_5m") or [], direction, ltp)
            conv = _compute_conviction(xray, ob, above_vwap, is_bull)
            levels = _compute_levels(
                direction, ltp, atr, ob, snap.get("liquidity_pools") or []
            )

            chg_abs = round(ltp - (ltp / (1.0 + chg_pct / 100.0)), 2) if chg_pct != -100 else 0.0

            item = {
                "symbol": sym,
                "short": sym.replace("NSE:", "").replace("-EQ", "").replace("-INDEX", ""),
                "sector": get_sector(sym),
                "direction": direction,
                "ltp": round(ltp, 2),
                "change_pct": round(chg_pct, 2),
                "change_abs": chg_abs,
                "conv": conv,
                "rvol": round(rvol, 2),
                "adx": round(adx, 1),
                "chop": round(chop, 1),
                "vwap": round(vwap, 2),
                "above_vwap": above_vwap,
                "last_vol": last_vol,
                "buildup": _classify_buildup(chg_pct, rvol, above_vwap),
                "curve": norm_curve,
                "closes": [round(p, 2) for p in closes[-36:]],
                **levels,
            }

            sparklines.append(
                {
                    "symbol": sym,
                    "short": item["short"],
                    "direction": direction,
                    "conv": conv,
                    "change_pct": item["change_pct"],
                    "curve": norm_curve[-18:],
                }
            )

            if is_bull:
                bullish_all.append(item)
            else:
                bearish_all.append(item)

        total_active = len(bullish_all) + len(bearish_all)

        bullish_all.sort(key=lambda x: (x["conv"], x["change_pct"]), reverse=True)
        bearish_all.sort(key=lambda x: (x["conv"], -x["change_pct"]), reverse=True)

        def assign_ranks(items: list[dict], side_label: str) -> list[dict]:
            n = len(items)
            for idx, it in enumerate(items, start=1):
                it["rank"] = idx
                it["side_total"] = n
                it["percentile"] = round(
                    max(0.1, 100.0 * (1.0 - (idx - 1) / max(total_active, 1))), 1
                )
                it["rule"] = f"PICK-{side_label} #{idx}" if idx <= 3 else f"TIER-{side_label}"
            return items

        assign_ranks(bullish_all, "BULLISH")
        assign_ranks(bearish_all, "BEARISH")

        top20_bull = bullish_all[:20]
        top20_bear = bearish_all[:20]

        # Split into 4 pyramid columns left->right: [tier1(8), tier2(5), tier3(4), tier4(3)]
        # Lowest of top-20 on the left, Top 3 (#1..#3) on the right
        def to_pyramid(top20: list[dict]) -> list[list[dict]]:
            col4 = top20[0:3]    # Top 3 (#1-#3)
            col3 = top20[3:7]    # Next 4 (#4-#7)
            col2 = top20[7:12]   # Next 5 (#8-#12)
            col1 = top20[12:20]  # Remaining 8 (#13-#20)
            return [col1, col2, col3, col4]

        return {
            "breadth": {
                "total": total_active,
                "bullish": len(bullish_all),
                "bearish": len(bearish_all),
                "filtered": len(top20_bull) + len(top20_bear),
            },
            "sparklines": sparklines,
            "bullish_pyramid": to_pyramid(top20_bull),
            "bearish_pyramid": to_pyramid(top20_bear),
            "top_bullish": top20_bull[:3],
            "top_bearish": top20_bear[:3],
        }


funnel_analyzer = OrderBlockFunnelAnalyzer()