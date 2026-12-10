import math
import numpy as np
from numba import njit

IST_OFFSET_SEC = 19800


@njit
def compute_atr_latest(
    high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14
) -> float:
    n = len(close)
    if n < 2:
        return 0.0 if n == 0 else (high[0] - low[0])

    tr_sum = 0.0
    start = max(1, n - period)
    count = 0
    for i in range(start, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr = hl
        if hc > tr:
            tr = hc
        if lc > tr:
            tr = lc
        tr_sum += tr
        count += 1
    return tr_sum / count if count > 0 else 0.0


@njit
def compute_choppiness(
    high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14
) -> float:
    """
    Choppiness Index (0..100).
    Values > 61.8 indicate a range-bound/choppy market; < 38.2 indicate strong trend.
    """
    n = len(close)
    if n < period + 1:
        return 50.0

    start = n - period
    tr_sum = 0.0
    max_h = -1e18
    min_l = 1e18

    for i in range(start, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr = hl
        if hc > tr:
            tr = hc
        if lc > tr:
            tr = lc
        tr_sum += tr
        if high[i] > max_h:
            max_h = high[i]
        if low[i] < min_l:
            min_l = low[i]

    hl_range = max_h - min_l
    if hl_range <= 1e-12 or tr_sum <= 1e-12:
        return 100.0

    chop = 100.0 * math.log10(tr_sum / hl_range) / math.log10(float(period))
    if chop < 0.0:
        return 0.0
    if chop > 100.0:
        return 100.0
    return chop


@njit
def compute_adx(
    high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14
) -> float:
    """Wilder-smoothed ADX. Values < 18 indicate weak/no trend."""
    n = len(close)
    if n < period * 2 + 1:
        return 25.0

    tr = np.zeros(n, dtype=np.float64)
    plus_dm = np.zeros(n, dtype=np.float64)
    minus_dm = np.zeros(n, dtype=np.float64)

    for i in range(1, n):
        up_move = high[i] - high[i - 1]
        down_move = low[i - 1] - low[i]
        if up_move > down_move and up_move > 0.0:
            plus_dm[i] = up_move
        if down_move > up_move and down_move > 0.0:
            minus_dm[i] = down_move

        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        m = hl
        if hc > m:
            m = hc
        if lc > m:
            m = lc
        tr[i] = m

    # Initial Wilder sums
    tr_s = 0.0
    pdm_s = 0.0
    mdm_s = 0.0
    for i in range(1, period + 1):
        tr_s += tr[i]
        pdm_s += plus_dm[i]
        mdm_s += minus_dm[i]

    dx_sum = 0.0
    adx = 25.0
    dx_count = 0

    for i in range(period + 1, n):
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
            adx = dx_sum / period
        else:
            adx = ((adx * (period - 1)) + dx) / period

    return adx


@njit
def compute_session_vwap(
    ts: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    vol: np.ndarray,
) -> float:
    """Compute intraday VWAP reset at IST midnight."""
    n = len(close)
    if n == 0:
        return 0.0

    current_day = (ts[n - 1] + IST_OFFSET_SEC) // 86400
    pv_sum = 0.0
    v_sum = 0.0

    for i in range(n - 1, -1, -1):
        if ((ts[i] + IST_OFFSET_SEC) // 86400) != current_day:
            break
        tp = (high[i] + low[i] + close[i]) / 3.0
        pv_sum += tp * vol[i]
        v_sum += vol[i]

    if v_sum <= 1e-12:
        return close[n - 1]
    return pv_sum / v_sum


@njit
def compute_rvol(vol: np.ndarray, period: int = 20) -> float:
    """Relative volume of the most recent completed/active bar vs rolling average."""
    n = len(vol)
    if n < 3:
        return 1.0

    # Compare the latest closed candle (n - 2) against the prior `period` bars
    target = vol[n - 2]
    start = max(0, n - 2 - period)
    end = n - 2
    if end <= start:
        return 1.0

    v_sum = 0.0
    for i in range(start, end):
        v_sum += vol[i]
    avg = v_sum / (end - start)
    if avg <= 1e-12:
        return 1.0
    return target / avg


@njit
def detect_swings(
    high: np.ndarray, low: np.ndarray, left: int = 3, right: int = 3
) -> tuple[np.ndarray, np.ndarray]:
    """Return int8 masks marking confirmed fractal Swing Highs and Swing Lows."""
    n = len(high)
    sh = np.zeros(n, dtype=np.int8)
    sl = np.zeros(n, dtype=np.int8)
    if n < left + right + 1:
        return sh, sl

    for i in range(left, n - right):
        h_val = high[i]
        l_val = low[i]
        is_high = True
        is_low = True
        for j in range(i - left, i + right + 1):
            if j == i:
                continue
            if high[j] >= h_val:
                is_high = False
            if low[j] <= l_val:
                is_low = False
            if not is_high and not is_low:
                break
        if is_high:
            sh[i] = 1
        if is_low:
            sl[i] = 1
    return sh, sl


def warmup_kernels() -> None:
    """Trigger LLVM compilation once at startup so live latency measurements stay clean."""
    n = 64
    ts = np.arange(1700000000, 1700000000 + n * 300, 300, dtype=np.int64)
    c = np.linspace(100.0, 110.0, n, dtype=np.float64)
    h = c + 1.0
    l = c - 1.0
    v = np.full(n, 1000.0, dtype=np.float64)
    compute_atr_latest(h, l, c, 14)
    compute_choppiness(h, l, c, 14)
    compute_adx(h, l, c, 14)
    compute_session_vwap(ts, h, l, c, v)
    compute_rvol(v, 20)
    detect_swings(h, l, 3, 3)