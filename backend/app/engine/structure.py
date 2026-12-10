from dataclasses import asdict, dataclass, field
import numpy as np

from app.engine.kernels import IST_OFFSET_SEC, detect_swings


@dataclass(slots=True)
class OrderBlock:
    id: str
    symbol: str
    timeframe: str          # "5m", "1h", "1d"
    direction: str          # "BULLISH" | "BEARISH"
    status: str             # "FRESH" | "TESTED" | "BREAKER" | "MITIGATED"
    zone_low: float
    zone_high: float
    origin_ts: int
    bos_ts: int
    has_fvg: bool
    impulse_rvol: float
    touch_count: int = 0
    confluence_parents: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class FairValueGap:
    direction: str          # "BULLISH" | "BEARISH"
    low: float
    high: float
    timestamp: int
    mitigated: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class LiquidityPool:
    kind: str               # "PDH" | "PDL" | "ORH" | "ORL" | "EQH" | "EQL"
    side: str               # "BUY_SIDE" (above price) | "SELL_SIDE" (below price)
    price: float
    timestamp: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class LiquiditySweep:
    pool_kind: str
    direction: str          # "BULLISH_TRAP" (swept low & reclaimed) | "BEARISH_TRAP" (swept high & rejected)
    level_price: float
    wick_extreme: float
    close_price: float
    timestamp: int
    rvol: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class MarketXRayRow:
    symbol: str
    ltp: float
    change_pct: float
    regime: str             # "BULLISH" | "BEARISH" | "CHOPPY"
    score: float            # 0..100 (forced to 0.0 when CHOPPY)
    signed_score: float     # -100..+100
    vwap: float
    vwap_dist_atr: float
    chop: float
    adx: float
    atr: float
    rvol: float
    oi: int
    oi_signal: str          # "LONG_BUILDUP" | "SHORT_BUILDUP" | "SHORT_COVERING" | "LONG_UNWINDING" | "SPOT_ONLY"
    structure_bias: str     # "BULLISH" | "BEARISH" | "NEUTRAL"
    active_ob_count: int
    mtf_confluence: bool
    latest_sweep: str | None
    updated_ts: int

    def to_dict(self) -> dict:
        return asdict(self)


def detect_order_blocks_and_fvgs(
    symbol: str,
    timeframe: str,
    ts: np.ndarray,
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    max_lookback: int = 160,
    max_active: int = 8,
) -> tuple[list[OrderBlock], list[FairValueGap], str]:
    """
    Detect structural BOS/CHoCH, originate Order Blocks + FVGs,
    and advance every zone through FRESH -> TESTED -> BREAKER -> MITIGATED.
    """
    n_total = len(c)
    if n_total < 15:
        return [], [], "NEUTRAL"

    start = max(0, n_total - max_lookback)
    ts_w = ts[start:]
    o_w = o[start:]
    h_w = h[start:]
    l_w = l[start:]
    c_w = c[start:]
    v_w = v[start:]
    n = len(c_w)

    sh_mask, sl_mask = detect_swings(h_w, l_w, 3, 3)

    # Detect 3-candle Fair Value Gaps
    fvgs: list[FairValueGap] = []
    for i in range(2, n):
        if l_w[i] > h_w[i - 2]:
            fvgs.append(FairValueGap("BULLISH", float(h_w[i - 2]), float(l_w[i]), int(ts_w[i - 1])))
        elif h_w[i] < l_w[i - 2]:
            fvgs.append(FairValueGap("BEARISH", float(h_w[i]), float(l_w[i - 2]), int(ts_w[i - 1])))

    # Mark mitigated FVGs
    for fvg in fvgs:
        # Find bars after FVG timestamp
        idx_arr = np.searchsorted(ts_w, fvg.timestamp) + 2
        for m in range(int(idx_arr), n):
            if fvg.direction == "BULLISH" and l_w[m] <= fvg.low:
                fvg.mitigated = True
                break
            if fvg.direction == "BEARISH" and h_w[m] >= fvg.high:
                fvg.mitigated = True
                break

    active_fvgs = [f for f in fvgs if not f.mitigated][-10:]

    # Structural BOS scan & Order Block origination
    last_sh_price = -1.0
    last_sh_broken = True
    last_sl_price = -1.0
    last_sl_broken = True
    bias = "NEUTRAL"
    obs: list[OrderBlock] = []

    avg_vol = float(np.mean(v_w)) if np.mean(v_w) > 1e-12 else 1.0

    for i in range(6, n):
        # Swing at i - 3 just became confirmed at bar i
        pivot_idx = i - 3
        if sh_mask[pivot_idx] == 1:
            last_sh_price = float(h_w[pivot_idx])
            last_sh_broken = False
        if sl_mask[pivot_idx] == 1:
            last_sl_price = float(l_w[pivot_idx])
            last_sl_broken = False

        # Bullish BOS: close decisively above confirmed Swing High
        if not last_sh_broken and last_sh_price > 0 and c_w[i] > last_sh_price:
            last_sh_broken = True
            bias = "BULLISH"

            # Walk back up to 6 bars to locate the last opposing (bearish) candle
            ob_idx = -1
            for k in range(i - 1, max(-1, i - 7), -1):
                if c_w[k] < o_w[k]:
                    ob_idx = k
                    break
            if ob_idx == -1:
                ob_idx = i - 1

            has_fvg = any(
                (j >= 2 and l_w[j] > h_w[j - 2]) for j in range(max(2, ob_idx + 1), min(n, i + 2))
            )
            rvol_imp = float(v_w[i] / avg_vol) if avg_vol > 1e-12 else 1.0
            ob_id = f"{timeframe}:BULL:{int(ts_w[ob_idx])}"
            obs.append(
                OrderBlock(
                    id=ob_id,
                    symbol=symbol,
                    timeframe=timeframe,
                    direction="BULLISH",
                    status="FRESH",
                    zone_low=round(float(l_w[ob_idx]), 2),
                    zone_high=round(float(h_w[ob_idx]), 2),
                    origin_ts=int(ts_w[ob_idx]),
                    bos_ts=int(ts_w[i]),
                    has_fvg=has_fvg,
                    impulse_rvol=round(rvol_imp, 2),
                )
            )

        # Bearish BOS: close decisively below confirmed Swing Low
        if not last_sl_broken and last_sl_price > 0 and c_w[i] < last_sl_price:
            last_sl_broken = True
            bias = "BEARISH"

            ob_idx = -1
            for k in range(i - 1, max(-1, i - 7), -1):
                if c_w[k] > o_w[k]:
                    ob_idx = k
                    break
            if ob_idx == -1:
                ob_idx = i - 1

            has_fvg = any(
                (j >= 2 and h_w[j] < l_w[j - 2]) for j in range(max(2, ob_idx + 1), min(n, i + 2))
            )
            rvol_imp = float(v_w[i] / avg_vol) if avg_vol > 1e-12 else 1.0
            ob_id = f"{timeframe}:BEAR:{int(ts_w[ob_idx])}"
            obs.append(
                OrderBlock(
                    id=ob_id,
                    symbol=symbol,
                    timeframe=timeframe,
                    direction="BEARISH",
                    status="FRESH",
                    zone_low=round(float(l_w[ob_idx]), 2),
                    zone_high=round(float(h_w[ob_idx]), 2),
                    origin_ts=int(ts_w[ob_idx]),
                    bos_ts=int(ts_w[i]),
                    has_fvg=has_fvg,
                    impulse_rvol=round(rvol_imp, 2),
                )
            )

    # Advance OB lifecycle: FRESH -> TESTED -> BREAKER -> MITIGATED
    for ob in obs:
        start_m = int(np.searchsorted(ts_w, ob.bos_ts)) + 1
        for m in range(start_m, n):
            if ob.status in ("FRESH", "TESTED"):
                if ob.direction == "BULLISH":
                    if c_w[m] < ob.zone_low:
                        ob.status = "BREAKER"
                    elif l_w[m] <= ob.zone_high:
                        ob.status = "TESTED"
                        ob.touch_count += 1
                else:
                    if c_w[m] > ob.zone_high:
                        ob.status = "BREAKER"
                    elif h_w[m] >= ob.zone_low:
                        ob.status = "TESTED"
                        ob.touch_count += 1
            elif ob.status == "BREAKER":
                # Polarity flipped: a Bullish OB turned Breaker now acts as resistance
                if ob.direction == "BULLISH" and c_w[m] > ob.zone_high:
                    ob.status = "MITIGATED"
                    break
                if ob.direction == "BEARISH" and c_w[m] < ob.zone_low:
                    ob.status = "MITIGATED"
                    break

    active_obs = [ob for ob in obs if ob.status != "MITIGATED"][-max_active:]
    return active_obs, active_fvgs, bias


def detect_liquidity_pools_and_sweeps(
    ts_5m: np.ndarray,
    h_5m: np.ndarray,
    l_5m: np.ndarray,
    c_5m: np.ndarray,
    v_5m: np.ndarray,
    ts_1d: np.ndarray,
    h_1d: np.ndarray,
    l_1d: np.ndarray,
    atr: float,
) -> tuple[list[LiquidityPool], list[LiquiditySweep]]:
    """Identify PDH/PDL, 15m Opening Range (ORH/ORL), Equal Highs/Lows, and recent sweeps."""
    pools: list[LiquidityPool] = []
    sweeps: list[LiquiditySweep] = []

    if len(c_5m) < 5:
        return pools, sweeps

    current_day = (int(ts_5m[-1]) + IST_OFFSET_SEC) // 86400

    # 1. Previous Day High / Low (PDH / PDL) from 1D buffer
    if len(ts_1d) >= 1:
        pd_idx = -1
        if ((int(ts_1d[-1]) + IST_OFFSET_SEC) // 86400) == current_day:
            pd_idx = -2 if len(ts_1d) >= 2 else -1
        if len(ts_1d) >= abs(pd_idx):
            pools.append(LiquidityPool("PDH", "BUY_SIDE", round(float(h_1d[pd_idx]), 2), int(ts_1d[pd_idx])))
            pools.append(LiquidityPool("PDL", "SELL_SIDE", round(float(l_1d[pd_idx]), 2), int(ts_1d[pd_idx])))

    # 2. 15-minute Opening Range High / Low (first three 5m candles of today's session)
    today_indices = [
        i for i in range(max(0, len(ts_5m) - 80), len(ts_5m))
        if ((int(ts_5m[i]) + IST_OFFSET_SEC) // 86400) == current_day
    ]
    if len(today_indices) >= 3:
        or_slice = today_indices[:3]
        orh = float(np.max(h_5m[or_slice]))
        orl = float(np.min(l_5m[or_slice]))
        pools.append(LiquidityPool("ORH", "BUY_SIDE", round(orh, 2), int(ts_5m[or_slice[-1]])))
        pools.append(LiquidityPool("ORL", "SELL_SIDE", round(orl, 2), int(ts_5m[or_slice[-1]])))

    # 3. Equal Highs / Equal Lows (EQH / EQL) within 0.15 * ATR
    lookback = min(len(c_5m), 80)
    h_w = h_5m[-lookback:]
    l_w = l_5m[-lookback:]
    ts_w = ts_5m[-lookback:]
    sh_mask, sl_mask = detect_swings(h_w, l_w, 3, 3)
    tol = max(atr * 0.15, float(c_5m[-1]) * 0.0008)

    sh_idx = np.where(sh_mask == 1)[0]
    if len(sh_idx) >= 2:
        for a in range(len(sh_idx) - 1, max(0, len(sh_idx) - 6), -1):
            for b in range(a - 1, -1, -1):
                if abs(h_w[sh_idx[a]] - h_w[sh_idx[b]]) <= tol:
                    eq_price = round(float(max(h_w[sh_idx[a]], h_w[sh_idx[b]])), 2)
                    pools.append(LiquidityPool("EQH", "BUY_SIDE", eq_price, int(ts_w[sh_idx[a]])))
                    break
            else:
                continue
            break

    sl_idx = np.where(sl_mask == 1)[0]
    if len(sl_idx) >= 2:
        for a in range(len(sl_idx) - 1, max(0, len(sl_idx) - 6), -1):
            for b in range(a - 1, -1, -1):
                if abs(l_w[sl_idx[a]] - l_w[sl_idx[b]]) <= tol:
                    eq_price = round(float(min(l_w[sl_idx[a]], l_w[sl_idx[b]])), 2)
                    pools.append(LiquidityPool("EQL", "SELL_SIDE", eq_price, int(ts_w[sl_idx[a]])))
                    break
            else:
                continue
            break

    # 4. Liquidity Trap / Sweep Detection on the last 3 completed 5m bars
    avg_vol = float(np.mean(v_5m[-25:-1])) if len(v_5m) > 5 else 1.0
    check_bars = range(max(0, len(c_5m) - 4), len(c_5m) - 1)

    for i in check_bars:
        bar_rvol = round(float(v_5m[i] / avg_vol), 2) if avg_vol > 1e-12 else 1.0
        for pool in pools:
            if int(ts_5m[i]) <= pool.timestamp:
                continue
            # Bearish Trap: wicked above BUY_SIDE pool and closed back below
            if pool.side == "BUY_SIDE" and h_5m[i] > pool.price and c_5m[i] < pool.price:
                sweeps.append(
                    LiquiditySweep(
                        pool_kind=pool.kind,
                        direction="BEARISH_TRAP",
                        level_price=pool.price,
                        wick_extreme=round(float(h_5m[i]), 2),
                        close_price=round(float(c_5m[i]), 2),
                        timestamp=int(ts_5m[i]),
                        rvol=bar_rvol,
                    )
                )
            # Bullish Trap: wicked below SELL_SIDE pool and closed back above
            elif pool.side == "SELL_SIDE" and l_5m[i] < pool.price and c_5m[i] > pool.price:
                sweeps.append(
                    LiquiditySweep(
                        pool_kind=pool.kind,
                        direction="BULLISH_TRAP",
                        level_price=pool.price,
                        wick_extreme=round(float(l_5m[i]), 2),
                        close_price=round(float(c_5m[i]), 2),
                        timestamp=int(ts_5m[i]),
                        rvol=bar_rvol,
                    )
                )

    return pools, sweeps[-5:]


def link_mtf_confluence(
    obs_5m: list[OrderBlock],
    obs_1h: list[OrderBlock],
    obs_1d: list[OrderBlock],
) -> bool:
    """
    Build directed MTF Confluence links: tag any 5m OB whose price range overlaps
    an unmitigated same-direction 1h or 1d Order Block.
    Returns True if at least one active 5m OB has HTF confluence.
    """
    htf_active = [
        ob for ob in (obs_1h + obs_1d) if ob.status in ("FRESH", "TESTED")
    ]
    any_confluence = False

    for ob5 in obs_5m:
        if ob5.status not in ("FRESH", "TESTED"):
            continue
        parents: list[str] = []
        for htf in htf_active:
            if htf.direction != ob5.direction:
                continue
            # Interval overlap check
            if ob5.zone_low <= htf.zone_high and ob5.zone_high >= htf.zone_low:
                parents.append(htf.id)
        ob5.confluence_parents = parents
        if parents:
            any_confluence = True

    return any_confluence


def score_market_xray(
    symbol: str,
    ltp: float,
    prev_close: float,
    vwap: float,
    chop: float,
    adx: float,
    atr: float,
    rvol: float,
    oi: int,
    oi_delta: int,
    bias_5m: str,
    obs_5m: list[OrderBlock],
    sweeps: list[LiquiditySweep],
    updated_ts: int,
) -> MarketXRayRow:
    """
    Compute the Market X-Ray Bullish / Bearish / Choppy classification & composite score (0..100).
    Enforces strict Choppiness zero-filter: CHOP > 61.8 or ADX < 18 -> score forced to 0.0.
    """
    change_pct = ((ltp - prev_close) / prev_close * 100.0) if prev_close > 1e-12 else 0.0
    vwap_dist_atr = (ltp - vwap) / atr if atr > 1e-12 else 0.0

    # OI Buildup classification (activates automatically when Futures OI ticks are linked)
    if oi <= 0:
        oi_signal = "SPOT_ONLY"
        oi_pts = 0.0
    else:
        if change_pct >= 0 and oi_delta > 0:
            oi_signal, oi_pts = "LONG_BUILDUP", 10.0
        elif change_pct < 0 and oi_delta > 0:
            oi_signal, oi_pts = "SHORT_BUILDUP", -10.0
        elif change_pct >= 0 and oi_delta < 0:
            oi_signal, oi_pts = "SHORT_COVERING", 5.0
        else:
            oi_signal, oi_pts = "LONG_UNWINDING", -5.0

    active_unmitigated = [ob for ob in obs_5m if ob.status in ("FRESH", "TESTED")]
    has_mtf = any(bool(ob.confluence_parents) for ob in active_unmitigated)
    latest_sweep_str = (
        f"{sweeps[-1].direction}:{sweeps[-1].pool_kind}" if sweeps else None
    )

    # Hard Choppiness Gate (matches OrderBlock's zero-score choppy filter)
    if chop > 61.8 or adx < 18.0:
        return MarketXRayRow(
            symbol=symbol,
            ltp=round(ltp, 2),
            change_pct=round(change_pct, 2),
            regime="CHOPPY",
            score=0.0,
            signed_score=0.0,
            vwap=round(vwap, 2),
            vwap_dist_atr=round(vwap_dist_atr, 2),
            chop=round(chop, 1),
            adx=round(adx, 1),
            atr=round(atr, 2),
            rvol=round(rvol, 2),
            oi=oi,
            oi_signal=oi_signal,
            structure_bias=bias_5m,
            active_ob_count=len(active_unmitigated),
            mtf_confluence=has_mtf,
            latest_sweep=latest_sweep_str,
            updated_ts=updated_ts,
        )

    # 1. VWAP displacement component (up to +-30 pts)
    clamped_vwap = max(-2.5, min(2.5, vwap_dist_atr))
    vwap_pts = (clamped_vwap / 2.5) * 30.0

    # 2. Structural BOS bias (up to +-20 pts)
    bias_pts = 20.0 if bias_5m == "BULLISH" else (-20.0 if bias_5m == "BEARISH" else 0.0)

    # 3. Proximity to active Order Block + MTF Confluence bonus (up to +-25 pts)
    ob_pts = 0.0
    prox_band = max(atr * 1.25, ltp * 0.003)
    for ob in reversed(active_unmitigated):
        if (ob.zone_low - prox_band) <= ltp <= (ob.zone_high + prox_band):
            base = 15.0 + (10.0 if ob.confluence_parents else 0.0)
            ob_pts = base if ob.direction == "BULLISH" else -base
            break

    # 4. Liquidity Trap / Sweep signal (up to +-15 pts)
    sweep_pts = 0.0
    if sweeps:
        sweep_pts = 15.0 if sweeps[-1].direction == "BULLISH_TRAP" else -15.0

    # 5. Relative Volume momentum aligned with VWAP direction (up to +-10 pts)
    rvol_mag = min(10.0, max(0.0, (rvol - 0.8) * 5.0))
    rvol_pts = rvol_mag if vwap_dist_atr >= 0 else -rvol_mag

    signed = max(-100.0, min(100.0, vwap_pts + bias_pts + ob_pts + sweep_pts + rvol_pts + oi_pts))
    regime = "BULLISH" if signed >= 0 else "BEARISH"

    return MarketXRayRow(
        symbol=symbol,
        ltp=round(ltp, 2),
        change_pct=round(change_pct, 2),
        regime=regime,
        score=round(abs(signed), 1),
        signed_score=round(signed, 1),
        vwap=round(vwap, 2),
        vwap_dist_atr=round(vwap_dist_atr, 2),
        chop=round(chop, 1),
        adx=round(adx, 1),
        atr=round(atr, 2),
        rvol=round(rvol, 2),
        oi=oi,
        oi_signal=oi_signal,
        structure_bias=bias_5m,
        active_ob_count=len(active_unmitigated),
        mtf_confluence=has_mtf,
        latest_sweep=latest_sweep_str,
        updated_ts=updated_ts,
    )