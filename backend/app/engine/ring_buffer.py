import numpy as np

IST_OFFSET_SEC = 19800  # UTC+5:30


def align_bucket(ts: int, tf_seconds: int) -> int:
    """Align a UTC epoch timestamp to NSE IST candle boundaries."""
    if tf_seconds == 300:  # 5m (09:15 IST = 03:45 UTC, exact multiple of 300)
        return (ts // 300) * 300
    if tf_seconds == 3600:  # 1h NSE candles open at :15 past the hour (2700s UTC offset)
        return ((ts - 2700) // 3600) * 3600 + 2700
    if tf_seconds == 86400:  # 1d aligned to IST midnight
        return ((ts + IST_OFFSET_SEC) // 86400) * 86400 - IST_OFFSET_SEC
    return (ts // tf_seconds) * tf_seconds


class OHLCVRingBuffer:
    """
    Amortized O(1) ring buffer backed by 2x-allocated contiguous NumPy float64/int64 arrays.
    Provides zero-copy chronological views directly to Numba JIT kernels.
    """

    def __init__(self, capacity: int = 512, tf_seconds: int = 300):
        self.capacity = capacity
        self.tf_seconds = tf_seconds
        self._alloc = capacity * 2
        self._end = 0

        self._ts = np.empty(self._alloc, dtype=np.int64)
        self._open = np.empty(self._alloc, dtype=np.float64)
        self._high = np.empty(self._alloc, dtype=np.float64)
        self._low = np.empty(self._alloc, dtype=np.float64)
        self._close = np.empty(self._alloc, dtype=np.float64)
        self._vol = np.empty(self._alloc, dtype=np.float64)

        self._last_cum_vol: int | None = None
        self._last_ist_day: int | None = None

    @property
    def size(self) -> int:
        return min(self._end, self.capacity)

    def _compact_if_needed(self) -> None:
        if self._end >= self._alloc:
            start = self._alloc - self.capacity
            self._ts[: self.capacity] = self._ts[start : self._alloc]
            self._open[: self.capacity] = self._open[start : self._alloc]
            self._high[: self.capacity] = self._high[start : self._alloc]
            self._low[: self.capacity] = self._low[start : self._alloc]
            self._close[: self.capacity] = self._close[start : self._alloc]
            self._vol[: self.capacity] = self._vol[start : self._alloc]
            self._end = self.capacity

    def append_bar(
        self, ts: int, o: float, h: float, l: float, c: float, v: float
    ) -> None:
        self._compact_if_needed()
        idx = self._end
        self._ts[idx] = ts
        self._open[idx] = o
        self._high[idx] = h
        self._low[idx] = l
        self._close[idx] = c
        self._vol[idx] = v
        self._end += 1

    def load_historical(self, rows: list[tuple]) -> None:
        """Warm up from historical (timestamp, open, high, low, close, volume) tuples."""
        if not rows:
            return
        trimmed = rows[-self.capacity :]
        for ts, o, h, l, c, v in trimmed:
            self.append_bar(int(ts), float(o), float(h), float(l), float(c), float(v))
        self._last_cum_vol = None
        self._last_ist_day = None

    def update_tick(self, ts: int, price: float, cum_vol: int) -> bool:
        """
        Ingest a live/replayed tick and update or roll the active candle.
        Returns True when a prior candle just closed and a new bucket opened.
        """
        ist_day = (ts + IST_OFFSET_SEC) // 86400
        if self._last_ist_day is None or ist_day != self._last_ist_day:
            delta_vol = float(max(0, cum_vol))
            self._last_ist_day = ist_day
            self._last_cum_vol = cum_vol
        else:
            prev = self._last_cum_vol if self._last_cum_vol is not None else 0
            delta_vol = float(cum_vol - prev) if cum_vol >= prev else 0.0
            self._last_cum_vol = cum_vol

        bucket = align_bucket(ts, self.tf_seconds)

        if self._end == 0:
            self.append_bar(bucket, price, price, price, price, delta_vol)
            return False

        last_idx = self._end - 1
        last_bucket = int(self._ts[last_idx])

        if bucket == last_bucket:
            if price > self._high[last_idx]:
                self._high[last_idx] = price
            if price < self._low[last_idx]:
                self._low[last_idx] = price
            self._close[last_idx] = price
            self._vol[last_idx] += delta_vol
            return False

        if bucket > last_bucket:
            self.append_bar(bucket, price, price, price, price, delta_vol)
            return True

        # Out-of-order stale tick: ignore
        return False

    def views(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return contiguous zero-copy slices (ts, open, high, low, close, vol)."""
        start = max(0, self._end - self.capacity)
        end = self._end
        return (
            self._ts[start:end],
            self._open[start:end],
            self._high[start:end],
            self._low[start:end],
            self._close[start:end],
            self._vol[start:end],
        )