from dataclasses import asdict, dataclass
import math
import time

import duckdb
import numpy as np
from numba import njit

from app.config.universe import DATA_DIR, safe_symbol_filename
from app.engine.kernels import IST_OFFSET_SEC, detect_swings


@dataclass
class BacktestConfig:
    symbols: list[str] | None = None
    equities_only: bool = True
    train_ratio: float = 0.70
    risk_reward: float = 2.0
    sl_atr_buffer: float = 0.75
    require_mtf: bool = False
    require_fvg: bool = True
    require_vwap: bool = True
    require_sweep: bool = False
    breakeven_at_1r: bool = True
    allow_overnight: bool = True
    min_impulse_rvol: float = 1.0
    use_chop_filter: bool = True
    chop_max: float = 61.8
    adx_min: float = 18.0
    slippage_bps: float = 2.5       # Per side (5 bps round-trip for liquid NSE F&O)
    risk_per_trade_pct: float = 1.0
    initial_capital: float = 100000.0
    monte_carlo_runs: int = 1000


@njit
def _compute_indicator_series(
    ts: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    vol: np.ndarray,
    period: int = 14,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Single-pass O(N) ATR, Choppiness Index, Wilder ADX, Session VWAP, and RVOL."""
    n = len(close)
    atr_arr = np.zeros(n, dtype=np.float64)
    chop_arr = np.full(n, 50.0, dtype=np.float64)
    adx_arr = np.full(n, 25.0, dtype=np.float64)
    vwap_arr = np.copy(close)
    rvol_arr = np.ones(n, dtype=np.float64)
    if n < 2:
        return atr_arr, chop_arr, adx_arr, vwap_arr, rvol_arr

    tr = np.zeros(n, dtype=np.float64)
    plus_dm = np.zeros(n, dtype=np.float64)
    minus_dm = np.zeros(n, dtype=np.float64)

    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        m = hl
        if hc > m:
            m = hc
        if lc > m:
            m = lc
        tr[i] = m

        up = high[i] - high[i - 1]
        dn = low[i - 1] - low[i]
        if up > dn and up > 0.0:
            plus_dm[i] = up
        if dn > up and dn > 0.0:
            minus_dm[i] = dn

    log_p = math.log10(float(period))
    tr_s = 0.0
    pdm_s = 0.0
    mdm_s = 0.0
    dx_sum = 0.0
    dx_count = 0
    adx_val = 25.0

    cur_day = (ts[0] + IST_OFFSET_SEC) // 86400
    pv_sum = ((high[0] + low[0] + close[0]) / 3.0) * vol[0]
    v_sum = vol[0]
    vwap_arr[0] = (pv_sum / v_sum) if v_sum > 1e-12 else close[0]

    for i in range(1, n):
        day = (ts[i] + IST_OFFSET_SEC) // 86400
        tp = (high[i] + low[i] + close[i]) / 3.0
        if day != cur_day:
            cur_day = day
            pv_sum = tp * vol[i]
            v_sum = vol[i]
        else:
            pv_sum += tp * vol[i]
            v_sum += vol[i]
        vwap_arr[i] = (pv_sum / v_sum) if v_sum > 1e-12 else close[i]

        if i >= 20:
            v_acc = 0.0
            for k in range(i - 20, i):
                v_acc += vol[k]
            v_avg = v_acc / 20.0
            rvol_arr[i] = (vol[i] / v_avg) if v_avg > 1e-12 else 1.0

        if i >= period:
            sum_tr = 0.0
            max_h = -1e18
            min_l = 1e18
            for k in range(i - period + 1, i + 1):
                sum_tr += tr[k]
                if high[k] > max_h:
                    max_h = high[k]
                if low[k] < min_l:
                    min_l = low[k]
            atr_arr[i] = sum_tr / period
            hl_rng = max_h - min_l
            if hl_rng > 1e-12 and sum_tr > 1e-12:
                val = 100.0 * math.log10(sum_tr / hl_rng) / log_p
                if val < 0.0:
                    val = 0.0
                elif val > 100.0:
                    val = 100.0
                chop_arr[i] = val
            else:
                chop_arr[i] = 100.0

        if i <= period:
            tr_s += tr[i]
            pdm_s += plus_dm[i]
            mdm_s += minus_dm[i]
        else:
            tr_s = tr_s - (tr_s / period) + tr[i]
            pdm_s = pdm_s - (pdm_s / period) + plus_dm[i]
            mdm_s = mdm_s - (mdm_s / period) + minus_dm[i]
            if tr_s > 1e-12:
                pdi = 100.0 * (pdm_s / tr_s)
                mdi = 100.0 * (mdm_s / tr_s)
                di_sum = pdi + mdi
                dx = 100.0 * abs(pdi - mdi) / di_sum if di_sum > 1e-12 else 0.0
            else:
                dx = 0.0

            dx_count += 1
            if dx_count < period:
                dx_sum += dx
            elif dx_count == period:
                dx_sum += dx
                adx_val = dx_sum / period
            else:
                adx_val = ((adx_val * (period - 1)) + dx) / period
            adx_arr[i] = adx_val

    return atr_arr, chop_arr, adx_arr, vwap_arr, rvol_arr


@njit
def _extract_htf_order_blocks(
    ts: np.ndarray,
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    close_offset_sec: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Extract leak-free Higher Timeframe (1h / 1d) Order Blocks.
    ready_ts = BOS candle close timestamp; mit_ts = first close breaching the zone.
    """
    n = len(c)
    if n < 15:
        return (
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=np.int8),
            np.empty(0, dtype=np.float64),
            np.empty(0, dtype=np.float64),
        )

    sh_mask, sl_mask = detect_swings(h, l, 3, 3)

    cap = n
    ready_ts = np.empty(cap, dtype=np.int64)
    mit_ts = np.empty(cap, dtype=np.int64)
    dirs = np.empty(cap, dtype=np.int8)
    z_low = np.empty(cap, dtype=np.float64)
    z_high = np.empty(cap, dtype=np.float64)
    count = 0

    last_sh = -1.0
    last_sh_broken = True
    last_sl = -1.0
    last_sl_broken = True

    for i in range(6, n):
        for k in range(count):
            if mit_ts[k] == 9999999999:
                if dirs[k] == 1 and c[i] < z_low[k]:
                    mit_ts[k] = ts[i] + close_offset_sec
                elif dirs[k] == -1 and c[i] > z_high[k]:
                    mit_ts[k] = ts[i] + close_offset_sec

        piv = i - 3
        if sh_mask[piv] == 1:
            last_sh = h[piv]
            last_sh_broken = False
        if sl_mask[piv] == 1:
            last_sl = l[piv]
            last_sl_broken = False

        if not last_sh_broken and last_sh > 0.0 and c[i] > last_sh:
            last_sh_broken = True
            ob_idx = i - 1
            for j in range(i - 1, max(-1, i - 7), -1):
                if c[j] < o[j]:
                    ob_idx = j
                    break
            ready_ts[count] = ts[i] + close_offset_sec
            mit_ts[count] = 9999999999
            dirs[count] = 1
            z_low[count] = l[ob_idx]
            z_high[count] = h[ob_idx]
            count += 1

        if not last_sl_broken and last_sl > 0.0 and c[i] < last_sl:
            last_sl_broken = True
            ob_idx = i - 1
            for j in range(i - 1, max(-1, i - 7), -1):
                if c[j] > o[j]:
                    ob_idx = j
                    break
            ready_ts[count] = ts[i] + close_offset_sec
            mit_ts[count] = 9999999999
            dirs[count] = -1
            z_low[count] = l[ob_idx]
            z_high[count] = h[ob_idx]
            count += 1

    return (
        ready_ts[:count],
        mit_ts[:count],
        dirs[:count],
        z_low[:count],
        z_high[:count],
    )


@njit
def _has_htf_confluence(
    bar_ts: int,
    direction: int,
    ob_low: float,
    ob_high: float,
    htf_ready: np.ndarray,
    htf_mit: np.ndarray,
    htf_dir: np.ndarray,
    htf_low: np.ndarray,
    htf_high: np.ndarray,
) -> bool:
    for k in range(len(htf_ready)):
        if htf_ready[k] > bar_ts:
            break
        if htf_dir[k] != direction:
            continue
        if bar_ts >= htf_mit[k]:
            continue
        if ob_low <= htf_high[k] and ob_high >= htf_low[k]:
            return True
    return False


@njit
def _simulate_symbol(
    ts: np.ndarray,
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    htf_ready: np.ndarray,
    htf_mit: np.ndarray,
    htf_dir: np.ndarray,
    htf_low: np.ndarray,
    htf_high: np.ndarray,
    risk_reward: float,
    sl_atr_buffer: float,
    require_mtf: bool,
    require_fvg: bool,
    require_vwap: bool,
    require_sweep: bool,
    breakeven_at_1r: bool,
    allow_overnight: bool,
    min_impulse_rvol: float,
    use_chop_filter: bool,
    chop_max: float,
    adx_min: float,
    slippage_bps: float,
) -> tuple[
    np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray,
    np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray,
]:
    """
    Zero-lookahead 5m Order Block simulator with:
      - PDH/PDL/ORH/ORL Liquidity Sweep Trap tracking
      - Optional +1R Breakeven stop trailing (evaluated post-bar to avoid lookahead)
      - Optional Swing Hold (disables 15:15 IST forced EOD square-off)
    flags bitmask: bit0=MTF, bit1=FVG, bit2=SWEEP
    exit_reason: 1=TARGET, -1=STOP, 0=EOD, 2=BREAKEVEN
    """
    n = len(c)
    max_trades = max(1, n // 2)
    t_entry_ts = np.empty(max_trades, dtype=np.int64)
    t_exit_ts = np.empty(max_trades, dtype=np.int64)
    t_dir = np.empty(max_trades, dtype=np.int8)
    t_entry = np.empty(max_trades, dtype=np.float64)
    t_exit = np.empty(max_trades, dtype=np.float64)
    t_stop = np.empty(max_trades, dtype=np.float64)
    t_target = np.empty(max_trades, dtype=np.float64)
    t_net_r = np.empty(max_trades, dtype=np.float64)
    t_reason = np.empty(max_trades, dtype=np.int8)
    t_flags = np.empty(max_trades, dtype=np.int8)
    tc = 0

    if n < 40:
        return (
            t_entry_ts[:0], t_exit_ts[:0], t_dir[:0], t_entry[:0], t_exit[:0],
            t_stop[:0], t_target[:0], t_net_r[:0], t_reason[:0], t_flags[:0],
        )

    atr_arr, chop_arr, adx_arr, vwap_arr, rvol_arr = _compute_indicator_series(ts, h, l, c, v, 14)
    sh_mask, sl_mask = detect_swings(h, l, 3, 3)

    max_obs = 16
    ob_active = np.zeros(max_obs, dtype=np.int8)
    ob_dir = np.zeros(max_obs, dtype=np.int8)
    ob_low = np.zeros(max_obs, dtype=np.float64)
    ob_high = np.zeros(max_obs, dtype=np.float64)
    ob_fvg = np.zeros(max_obs, dtype=np.int8)
    ob_mtf = np.zeros(max_obs, dtype=np.int8)
    ob_rvol = np.zeros(max_obs, dtype=np.float64)
    ob_slot = 0

    last_sh = -1.0
    last_sh_broken = True
    last_sl = -1.0
    last_sl_broken = True

    # Liquidity level trackers (PDH/PDL + 15m Opening Range ORH/ORL)
    cur_day = (ts[0] + IST_OFFSET_SEC) // 86400
    day_high = h[0]
    day_low = l[0]
    pdh = -1.0
    pdl = -1.0
    orh = -1.0
    orl = -1.0
    last_bull_trap_idx = -9999
    last_bear_trap_idx = -9999

    pos_dir = 0
    pos_entry_ts = 0
    pos_entry = 0.0
    pos_stop = 0.0
    pos_target = 0.0
    pos_risk = 0.0
    pos_flags = 0
    pos_be_active = 0

    slip_frac = slippage_bps / 10000.0

    for i in range(1, n):
        day = (ts[i] + IST_OFFSET_SEC) // 86400
        ist_min = ((ts[i] + IST_OFFSET_SEC) % 86400) // 60

        # Rollover IST day boundaries for PDH/PDL and ORH/ORL
        if day != cur_day:
            pdh = day_high
            pdl = day_low
            day_high = h[i]
            day_low = l[i]
            orh = -1.0
            orl = -1.0
            cur_day = day
        else:
            if h[i] > day_high:
                day_high = h[i]
            if l[i] < day_low:
                day_low = l[i]

        # Build 15-min Opening Range (09:15 - 09:30 IST => minutes 555..569)
        if 555 <= ist_min < 570:
            if orh < 0.0 or h[i] > orh:
                orh = h[i]
            if orl < 0.0 or l[i] < orl:
                orl = l[i]

        # Detect liquidity sweep traps on candle close
        bull_trap = False
        bear_trap = False
        if pdl > 0.0 and l[i] < pdl and c[i] > pdl:
            bull_trap = True
        if ist_min >= 570 and orl > 0.0 and l[i] < orl and c[i] > orl:
            bull_trap = True
        if pdh > 0.0 and h[i] > pdh and c[i] < pdh:
            bear_trap = True
        if ist_min >= 570 and orh > 0.0 and h[i] > orh and c[i] < orh:
            bear_trap = True

        if bull_trap:
            last_bull_trap_idx = i
        if bear_trap:
            last_bear_trap_idx = i

        if i < 6:
            continue

        # 1. Manage existing open position (conservative: SL evaluated before TP)
        if pos_dir != 0:
            exited = False
            exit_px = c[i]
            reason = 0

            if pos_dir == 1:
                if l[i] <= pos_stop:
                    exit_px = pos_stop if o[i] > pos_stop else o[i]
                    reason = 2 if pos_be_active == 1 else -1
                    exited = True
                elif h[i] >= pos_target:
                    exit_px = pos_target if o[i] < pos_target else o[i]
                    reason = 1
                    exited = True
                elif (not allow_overnight) and ist_min >= 915:
                    exit_px = c[i]
                    reason = 0
                    exited = True
                elif breakeven_at_1r and pos_be_active == 0:
                    # Trail stop to cost-adjusted breakeven after +1.0R reached
                    if h[i] >= pos_entry + pos_risk:
                        pos_stop = pos_entry * (1.0 + 2.0 * slip_frac)
                        pos_be_active = 1
            else:
                if h[i] >= pos_stop:
                    exit_px = pos_stop if o[i] < pos_stop else o[i]
                    reason = 2 if pos_be_active == 1 else -1
                    exited = True
                elif l[i] <= pos_target:
                    exit_px = pos_target if o[i] > pos_target else o[i]
                    reason = 1
                    exited = True
                elif (not allow_overnight) and ist_min >= 915:
                    exit_px = c[i]
                    reason = 0
                    exited = True
                elif breakeven_at_1r and pos_be_active == 0:
                    if l[i] <= pos_entry - pos_risk:
                        pos_stop = pos_entry * (1.0 - 2.0 * slip_frac)
                        pos_be_active = 1

            if exited:
                gross = (exit_px - pos_entry) if pos_dir == 1 else (pos_entry - exit_px)
                cost = (pos_entry + exit_px) * slip_frac
                net_r = (gross - cost) / pos_risk

                t_entry_ts[tc] = pos_entry_ts
                t_exit_ts[tc] = ts[i]
                t_dir[tc] = pos_dir
                t_entry[tc] = pos_entry
                t_exit[tc] = exit_px
                t_stop[tc] = pos_stop
                t_target[tc] = pos_target
                t_net_r[tc] = net_r
                t_reason[tc] = reason
                t_flags[tc] = pos_flags
                tc += 1
                pos_dir = 0
                pos_be_active = 0

        # 2. Confirmed rejection entry on candle close (09:30 - 14:45 IST)
        elif i >= 30 and 570 <= ist_min <= 885:
            atr_cur = atr_arr[i]
            chop_ok = True
            if use_chop_filter:
                if chop_arr[i] > chop_max or adx_arr[i] < adx_min:
                    chop_ok = False

            if chop_ok and atr_cur > 1e-9:
                for k in range(max_obs):
                    if ob_active[k] != 1:
                        continue
                    if require_mtf and ob_mtf[k] == 0:
                        continue
                    if require_fvg and ob_fvg[k] == 0:
                        continue
                    if ob_rvol[k] < min_impulse_rvol:
                        continue

                    if ob_dir[k] == 1:
                        has_sweep = 1 if (i - last_bull_trap_idx) <= 12 else 0
                        if require_sweep and has_sweep == 0:
                            continue
                        vwap_ok = (not require_vwap) or (c[i] > vwap_arr[i])
                        if (
                            vwap_ok
                            and l[i] <= ob_high[k]
                            and c[i] > o[i]
                            and c[i] > ob_low[k]
                            and c[i] >= ob_high[k]
                        ):
                            entry_px = c[i]
                            wick_floor = l[i] if l[i] < ob_low[k] else ob_low[k]
                            stop_px = wick_floor - sl_atr_buffer * atr_cur
                            risk = entry_px - stop_px
                            if 0.35 * atr_cur <= risk <= 3.5 * atr_cur:
                                pos_dir = 1
                                pos_entry_ts = ts[i]
                                pos_entry = entry_px
                                pos_stop = stop_px
                                pos_target = entry_px + risk_reward * risk
                                pos_risk = risk
                                pos_be_active = 0
                                pos_flags = (
                                    (1 if ob_mtf[k] == 1 else 0)
                                    + (2 if ob_fvg[k] == 1 else 0)
                                    + (4 if has_sweep == 1 else 0)
                                )
                                ob_active[k] = 2
                                break
                    else:
                        has_sweep = 1 if (i - last_bear_trap_idx) <= 12 else 0
                        if require_sweep and has_sweep == 0:
                            continue
                        vwap_ok = (not require_vwap) or (c[i] < vwap_arr[i])
                        if (
                            vwap_ok
                            and h[i] >= ob_low[k]
                            and c[i] < o[i]
                            and c[i] < ob_high[k]
                            and c[i] <= ob_low[k]
                        ):
                            entry_px = c[i]
                            wick_ceil = h[i] if h[i] > ob_high[k] else ob_high[k]
                            stop_px = wick_ceil + sl_atr_buffer * atr_cur
                            risk = stop_px - entry_px
                            if 0.35 * atr_cur <= risk <= 3.5 * atr_cur:
                                pos_dir = -1
                                pos_entry_ts = ts[i]
                                pos_entry = entry_px
                                pos_stop = stop_px
                                pos_target = entry_px - risk_reward * risk
                                pos_risk = risk
                                pos_be_active = 0
                                pos_flags = (
                                    (1 if ob_mtf[k] == 1 else 0)
                                    + (2 if ob_fvg[k] == 1 else 0)
                                    + (4 if has_sweep == 1 else 0)
                                )
                                ob_active[k] = 2
                                break

        # 3. Mitigate breached 5m OBs on bar i close
        for k in range(max_obs):
            if ob_active[k] == 1:
                if ob_dir[k] == 1 and c[i] < ob_low[k]:
                    ob_active[k] = 0
                elif ob_dir[k] == -1 and c[i] > ob_high[k]:
                    ob_active[k] = 0

        # 4. Confirm fractal pivots at i - 3 and detect new BOS / Order Blocks
        piv = i - 3
        if sh_mask[piv] == 1:
            last_sh = h[piv]
            last_sh_broken = False
        if sl_mask[piv] == 1:
            last_sl = l[piv]
            last_sl_broken = False

        if not last_sh_broken and last_sh > 0.0 and c[i] > last_sh:
            last_sh_broken = True
            ob_idx = i - 1
            for j in range(i - 1, max(-1, i - 7), -1):
                if c[j] < o[j]:
                    ob_idx = j
                    break
            has_fvg = 0
            for j in range(max(2, ob_idx + 1), i + 1):
                if l[j] > h[j - 2]:
                    has_fvg = 1
                    break
            has_mtf = 1 if _has_htf_confluence(
                ts[i], 1, l[ob_idx], h[ob_idx], htf_ready, htf_mit, htf_dir, htf_low, htf_high
            ) else 0

            ob_active[ob_slot] = 1
            ob_dir[ob_slot] = 1
            ob_low[ob_slot] = l[ob_idx]
            ob_high[ob_slot] = h[ob_idx]
            ob_fvg[ob_slot] = has_fvg
            ob_mtf[ob_slot] = has_mtf
            ob_rvol[ob_slot] = rvol_arr[i]
            ob_slot = (ob_slot + 1) % max_obs

        if not last_sl_broken and last_sl > 0.0 and c[i] < last_sl:
            last_sl_broken = True
            ob_idx = i - 1
            for j in range(i - 1, max(-1, i - 7), -1):
                if c[j] > o[j]:
                    ob_idx = j
                    break
            has_fvg = 0
            for j in range(max(2, ob_idx + 1), i + 1):
                if h[j] < l[j - 2]:
                    has_fvg = 1
                    break
            has_mtf = 1 if _has_htf_confluence(
                ts[i], -1, l[ob_idx], h[ob_idx], htf_ready, htf_mit, htf_dir, htf_low, htf_high
            ) else 0

            ob_active[ob_slot] = 1
            ob_dir[ob_slot] = -1
            ob_low[ob_slot] = l[ob_idx]
            ob_high[ob_slot] = h[ob_idx]
            ob_fvg[ob_slot] = has_fvg
            ob_mtf[ob_slot] = has_mtf
            ob_rvol[ob_slot] = rvol_arr[i]
            ob_slot = (ob_slot + 1) % max_obs

    return (
        t_entry_ts[:tc], t_exit_ts[:tc], t_dir[:tc], t_entry[:tc], t_exit[:tc],
        t_stop[:tc], t_target[:tc], t_net_r[:tc], t_reason[:tc], t_flags[:tc],
    )


@njit
def _run_monte_carlo(
    r_values: np.ndarray,
    initial_capital: float,
    risk_pct: float,
    runs: int,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bootstrap-resample trade R-multiples across `runs` simulations."""
    n_trades = len(r_values)
    np.random.seed(seed)

    final_eq = np.empty(runs, dtype=np.float64)
    max_dds = np.empty(runs, dtype=np.float64)

    n_steps = min(60, n_trades) if n_trades > 0 else 1
    step_size = max(1, n_trades // n_steps) if n_trades > 0 else 1
    checkpoints = np.empty((runs, n_steps + 1), dtype=np.float64)

    risk_frac = risk_pct / 100.0

    for run in range(runs):
        eq = initial_capital
        peak = initial_capital
        max_dd = 0.0
        checkpoints[run, 0] = eq
        cp_idx = 1

        for t in range(n_trades):
            pick = np.random.randint(0, n_trades)
            r = r_values[pick]
            eq = eq * (1.0 + r * risk_frac)
            if eq < 1.0:
                eq = 1.0
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100.0
            if dd > max_dd:
                max_dd = dd

            if cp_idx <= n_steps and ((t + 1) % step_size == 0 or t == n_trades - 1):
                checkpoints[run, cp_idx] = eq
                cp_idx += 1

        while cp_idx <= n_steps:
            checkpoints[run, cp_idx] = eq
            cp_idx += 1

        final_eq[run] = eq
        max_dds[run] = max_dd

    return final_eq, max_dds, checkpoints


def _load_parquet_arrays(
    symbol: str, tf_name: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    path = DATA_DIR / tf_name / f"{safe_symbol_filename(symbol)}.parquet"
    if not path.exists():
        empty_i = np.empty(0, dtype=np.int64)
        empty_f = np.empty(0, dtype=np.float64)
        return empty_i, empty_f, empty_f, empty_f, empty_f, empty_f

    rows = duckdb.sql(
        f"""
        SELECT timestamp, open, high, low, close, volume
        FROM read_parquet('{path.as_posix()}')
        ORDER BY timestamp ASC
        """
    ).fetchall()
    if not rows:
        empty_i = np.empty(0, dtype=np.int64)
        empty_f = np.empty(0, dtype=np.float64)
        return empty_i, empty_f, empty_f, empty_f, empty_f, empty_f

    arr = np.asarray(rows, dtype=np.float64)
    return (
        arr[:, 0].astype(np.int64),
        np.ascontiguousarray(arr[:, 1]),
        np.ascontiguousarray(arr[:, 2]),
        np.ascontiguousarray(arr[:, 3]),
        np.ascontiguousarray(arr[:, 4]),
        np.ascontiguousarray(arr[:, 5]),
    )


def _compute_metrics(trades: list[dict], initial_capital: float, risk_pct: float) -> dict:
    if not trades:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "total_return_pct": 0.0,
            "final_capital": round(initial_capital, 2),
            "max_drawdown_pct": 0.0,
            "sharpe_ratio": 0.0,
            "equity_curve": [],
        }

    r_arr = np.array([t["net_r"] for t in trades], dtype=np.float64)
    wins = r_arr[r_arr > 0]
    losses = r_arr[r_arr <= 0]

    win_rate = float(len(wins) / len(r_arr) * 100.0)
    gross_win = float(np.sum(wins)) if len(wins) > 0 else 0.0
    gross_loss = float(abs(np.sum(losses))) if len(losses) > 0 else 0.0
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (99.9 if gross_win > 0 else 0.0)

    eq = initial_capital
    peak = initial_capital
    max_dd = 0.0
    curve: list[dict] = []
    risk_frac = risk_pct / 100.0

    stride = max(1, len(trades) // 200)
    for idx, t in enumerate(trades):
        eq = max(1.0, eq * (1.0 + t["net_r"] * risk_frac))
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0
        if dd > max_dd:
            max_dd = dd
        if idx % stride == 0 or idx == len(trades) - 1:
            curve.append(
                {
                    "trade_idx": idx + 1,
                    "ts": t["exit_ts"],
                    "equity": round(eq, 2),
                    "drawdown_pct": round(dd, 2),
                }
            )

    std_r = float(np.std(r_arr, ddof=1)) if len(r_arr) > 1 else 0.0
    mean_r = float(np.mean(r_arr))
    span_days = max(1.0, (trades[-1]["exit_ts"] - trades[0]["exit_ts"]) / 86400.0)
    trades_per_year = len(trades) * (252.0 / span_days)
    sharpe = (mean_r / std_r) * math.sqrt(max(1.0, trades_per_year)) if std_r > 1e-9 else 0.0

    return {
        "trades": len(trades),
        "win_rate_pct": round(win_rate, 2),
        "profit_factor": round(min(pf, 99.9), 2),
        "expectancy_r": round(mean_r, 3),
        "avg_win_r": round(float(np.mean(wins)), 3) if len(wins) > 0 else 0.0,
        "avg_loss_r": round(float(np.mean(losses)), 3) if len(losses) > 0 else 0.0,
        "total_return_pct": round((eq - initial_capital) / initial_capital * 100.0, 2),
        "final_capital": round(eq, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe_ratio": round(sharpe, 2),
        "equity_curve": curve,
    }


def _discover_parquet_symbols(equities_only: bool = True) -> list[str]:
    glob_path = (DATA_DIR / "5m" / "*.parquet").as_posix()
    rows = duckdb.sql(
        f"SELECT DISTINCT symbol FROM read_parquet('{glob_path}') ORDER BY symbol"
    ).fetchall()
    syms = [r[0] for r in rows if r and r[0]]
    if equities_only:
        syms = [s for s in syms if not s.endswith("-INDEX")]
    return syms


def run_walk_forward_backtest(config: BacktestConfig) -> dict:
    """Execute full multi-symbol walk-forward backtest + Monte Carlo bootstrap."""
    t0 = time.perf_counter()

    symbols = config.symbols if config.symbols else _discover_parquet_symbols(config.equities_only)
    if not symbols:
        raise RuntimeError("No 5m Parquet symbols available. Run downloader.py first.")

    all_trades: list[dict] = []
    total_bars_scanned = 0
    reason_map = {1: "TARGET", -1: "STOP", 0: "EOD", 2: "BREAKEVEN"}

    for sym in symbols:
        ts5, o5, h5, l5, c5, v5 = _load_parquet_arrays(sym, "5m")
        if len(c5) < 40:
            continue
        total_bars_scanned += len(c5)

        ts1h, o1h, h1h, l1h, c1h, _ = _load_parquet_arrays(sym, "1h")
        ts1d, o1d, h1d, l1d, c1d, _ = _load_parquet_arrays(sym, "1d")

        r1h, m1h, d1h, lo1h, hi1h = _extract_htf_order_blocks(ts1h, o1h, h1h, l1h, c1h, 3600)
        r1d, m1d, d1d, lo1d, hi1d = _extract_htf_order_blocks(ts1d, o1d, h1d, l1d, c1d, 57600)

        htf_ready = np.concatenate((r1h, r1d))
        htf_mit = np.concatenate((m1h, m1d))
        htf_dir = np.concatenate((d1h, d1d))
        htf_low = np.concatenate((lo1h, lo1d))
        htf_high = np.concatenate((hi1h, hi1d))
        if len(htf_ready) > 1:
            order = np.argsort(htf_ready)
            htf_ready = htf_ready[order]
            htf_mit = htf_mit[order]
            htf_dir = htf_dir[order]
            htf_low = htf_low[order]
            htf_high = htf_high[order]

        res = _simulate_symbol(
            ts5, o5, h5, l5, c5, v5,
            htf_ready, htf_mit, htf_dir, htf_low, htf_high,
            config.risk_reward,
            config.sl_atr_buffer,
            config.require_mtf,
            config.require_fvg,
            config.require_vwap,
            config.require_sweep,
            config.breakeven_at_1r,
            config.allow_overnight,
            config.min_impulse_rvol,
            config.use_chop_filter,
            config.chop_max,
            config.adx_min,
            config.slippage_bps,
        )

        e_ts, x_ts, dirs, e_px, x_px, s_px, t_px, net_r, reasons, flags = res
        for k in range(len(e_ts)):
            all_trades.append(
                {
                    "symbol": sym,
                    "entry_ts": int(e_ts[k]),
                    "exit_ts": int(x_ts[k]),
                    "direction": "LONG" if int(dirs[k]) == 1 else "SHORT",
                    "entry_price": round(float(e_px[k]), 2),
                    "exit_price": round(float(x_px[k]), 2),
                    "stop_price": round(float(s_px[k]), 2),
                    "target_price": round(float(t_px[k]), 2),
                    "net_r": round(float(net_r[k]), 3),
                    "exit_reason": reason_map.get(int(reasons[k]), "EOD"),
                    "mtf_confluence": bool(int(flags[k]) & 1),
                    "has_fvg": bool(int(flags[k]) & 2),
                    "has_sweep": bool(int(flags[k]) & 4),
                }
            )

    all_trades.sort(key=lambda x: x["exit_ts"])

    if all_trades:
        min_ts = all_trades[0]["exit_ts"]
        max_ts = all_trades[-1]["exit_ts"]
        split_ts = int(min_ts + (max_ts - min_ts) * config.train_ratio)
        in_sample = [t for t in all_trades if t["exit_ts"] < split_ts]
        out_of_sample = [t for t in all_trades if t["exit_ts"] >= split_ts]
    else:
        split_ts = 0
        in_sample = []
        out_of_sample = []

    is_metrics = _compute_metrics(in_sample, config.initial_capital, config.risk_per_trade_pct)
    oos_metrics = _compute_metrics(out_of_sample, config.initial_capital, config.risk_per_trade_pct)
    combined_metrics = _compute_metrics(all_trades, config.initial_capital, config.risk_per_trade_pct)

    mtf_trades = [t for t in all_trades if t["mtf_confluence"]]
    non_mtf_trades = [t for t in all_trades if not t["mtf_confluence"]]
    attribution = {
        "mtf_only": {
            "trades": len(mtf_trades),
            "win_rate_pct": _compute_metrics(mtf_trades, config.initial_capital, config.risk_per_trade_pct)["win_rate_pct"],
            "expectancy_r": _compute_metrics(mtf_trades, config.initial_capital, config.risk_per_trade_pct)["expectancy_r"],
        },
        "non_mtf": {
            "trades": len(non_mtf_trades),
            "win_rate_pct": _compute_metrics(non_mtf_trades, config.initial_capital, config.risk_per_trade_pct)["win_rate_pct"],
            "expectancy_r": _compute_metrics(non_mtf_trades, config.initial_capital, config.risk_per_trade_pct)["expectancy_r"],
        },
    }

    mc_source = out_of_sample if len(out_of_sample) >= 20 else all_trades
    mc_scope = "out_of_sample" if len(out_of_sample) >= 20 else "combined"
    if mc_source:
        r_vals = np.array([t["net_r"] for t in mc_source], dtype=np.float64)
        final_eq, max_dds, checkpoints = _run_monte_carlo(
            r_vals, config.initial_capital, config.risk_per_trade_pct, config.monte_carlo_runs, 42
        )
        ret_pcts = (final_eq - config.initial_capital) / config.initial_capital * 100.0
        fan_chart = []
        for step in range(checkpoints.shape[1]):
            col = checkpoints[:, step]
            fan_chart.append(
                {
                    "step": step,
                    "p05": round(float(np.percentile(col, 5)), 2),
                    "p25": round(float(np.percentile(col, 25)), 2),
                    "p50": round(float(np.percentile(col, 50)), 2),
                    "p75": round(float(np.percentile(col, 75)), 2),
                    "p95": round(float(np.percentile(col, 95)), 2),
                }
            )
        monte_carlo = {
            "scope": mc_scope,
            "runs": config.monte_carlo_runs,
            "sample_trades": len(mc_source),
            "p05_return_pct": round(float(np.percentile(ret_pcts, 5)), 2),
            "p50_return_pct": round(float(np.percentile(ret_pcts, 50)), 2),
            "p95_return_pct": round(float(np.percentile(ret_pcts, 95)), 2),
            "p50_max_dd_pct": round(float(np.percentile(max_dds, 50)), 2),
            "p95_max_dd_pct": round(float(np.percentile(max_dds, 95)), 2),
            "prob_profitable_pct": round(float(np.mean(final_eq > config.initial_capital) * 100.0), 1),
            "risk_of_ruin_25pct": round(float(np.mean(max_dds >= 25.0) * 100.0), 1),
            "fan_chart": fan_chart,
        }
    else:
        monte_carlo = {
            "scope": mc_scope,
            "runs": 0,
            "sample_trades": 0,
            "p05_return_pct": 0.0,
            "p50_return_pct": 0.0,
            "p95_return_pct": 0.0,
            "p50_max_dd_pct": 0.0,
            "p95_max_dd_pct": 0.0,
            "prob_profitable_pct": 0.0,
            "risk_of_ruin_25pct": 0.0,
            "fan_chart": [],
        }

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    return {
        "config": asdict(config),
        "meta": {
            "symbols_tested": len(symbols),
            "bars_scanned": total_bars_scanned,
            "split_ts": split_ts,
            "runtime_ms": elapsed_ms,
        },
        "in_sample": is_metrics,
        "out_of_sample": oos_metrics,
        "combined": combined_metrics,
        "attribution": attribution,
        "monte_carlo": monte_carlo,
        "recent_trades": all_trades[-100:][::-1],
    }