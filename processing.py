import math
from config import (
    SAMPLE_RATE,
    MS_PER_SECOND,
    SMA_WINDOW,
    MIN_SIGNAL_AMPLITUDE,
    THRESHOLD_PERCENT,
    THRESHOLD_PERIOD_SAMPLES,
    MIN_PPI_MS,
    MAX_PPI_MS,
    MAX_PPI_COUNT,
    MIN_PPI_FOR_HRV,
    SECONDS_PER_MINUTE,
    PERCENT_DIVISOR,
    FAST_EDGE_RESET_COUNT,
)


# window size for SMA, for example tune between 3 and 8
class SMAFilter:
    def __init__(self, window_size):
        self._window_size = window_size
        self._buffer = []

    def update(self, sample):
        # Add the newest sample
        self._buffer.append(sample)

        # Remove oldest sample if window is full
        if len(self._buffer) > self._window_size:
            self._buffer.pop(0)

        # Calculate average using integer division
        return sum(self._buffer) // len(
            self._buffer
        )  # will return the integer smoothed value

# Raw data to filtered samples, dynamic threshold, edge detection, bpm, ppi, sdnn, rmssd
class HRData:
    def __init__(self):
        self._filter = SMAFilter(SMA_WINDOW)
        self._ms_per_sample = MS_PER_SECOND // SAMPLE_RATE
        self._index = 0  # number of samples processed
        self._threshold = None  # None until the first period is done
        self._signal_present = False
        self._period_min = None  # min/max of the period being collected
        self._period_max = None
        self._period_count = 0
        self._was_above = False
        self._last_edge = None  # sample index of the previous beat
        self._ppis = []  # recent PPIs in ms
        self._fast_edges = 0
        self._valid_peak_detected = False

    def add_sample(self, raw_sample):
        # Process one raw sample and return its smoothed value.
        self._valid_peak_detected = False
        smooth = self._filter.update(raw_sample)
        self._index += 1
        if self._threshold is not None:
            self._detect_edge(smooth)
        self._update_threshold(smooth)
        return smooth

    @property
    def valid_peak_detected(self):
        return self._valid_peak_detected

    def _update_threshold(self, value):
        # Collect min/max; the previous period sets the next threshold.
        if self._period_min is None or value < self._period_min:
            self._period_min = value
        if self._period_max is None or value > self._period_max:
            self._period_max = value
        self._period_count += 1
        if self._period_count >= THRESHOLD_PERIOD_SAMPLES:
            span = self._period_max - self._period_min
            self._signal_present = span >= MIN_SIGNAL_AMPLITUDE
            if self._signal_present:
                self._threshold = (
                    self._period_min
                    + span * THRESHOLD_PERCENT // PERCENT_DIVISOR
                )
            else:
                self._threshold = None
                self._was_above = False
                self._last_edge = None
                self._ppis = []
                self._fast_edges = 0
            self._period_min = None
            self._period_max = None
            self._period_count = 0

    def _detect_edge(self, value):
        # Register a beat when the signal crosses the threshold upwards.
        is_above = value > self._threshold
        if is_above and not self._was_above:
            self._valid_peak_detected = self._register_beat()
        self._was_above = is_above

    def _register_beat(self):
        # Store the PPI since the last beat, ignoring too-close edges.
        if self._last_edge is not None:
            ppi = (self._index - self._last_edge) * self._ms_per_sample
            if ppi < MIN_PPI_MS:
                # Re-anchor short intervals so high-frequency noise cannot
                # repeatedly register as a maximum-rate heartbeat.
                self._last_edge = self._index
                self._fast_edges += 1
                if self._fast_edges >= FAST_EDGE_RESET_COUNT:
                    # Discard earlier valid intervals after persistent noise.
                    self._ppis = []
                return False
            if ppi > MAX_PPI_MS:
                self._ppis = []
                self._fast_edges = 0
                self._last_edge = self._index  # missed beat, start over
                return False
            # A valid interval breaks the sequence of fast edges.
            self._fast_edges = 0
            self._ppis.append(ppi)
            if len(self._ppis) > MAX_PPI_COUNT:
                self._ppis.pop(0)
            self._last_edge = self._index
            return True
        self._last_edge = self._index
        return False

    def hrv_results(self):
        values = {
            "MEAN_HR": self.bpm(),
            "MEAN_PPI": self.mean_ppi(),
            "RMSSD": self.rmssd(),
            "SDNN": self.sdnn(),
        }
        if None in values.values():
            return None
        return values

    def latest_ppi(self):
        # Most recent PPI in ms, or None.
        return self._ppis[-1] if self._ppis else None

    def ppi_intervals(self):
        return self._ppis[:]

    def mean_ppi(self):
        # Mean PPI in ms, or None.
        if not self._ppis:
            return None
        return sum(self._ppis) // len(self._ppis)

    def has_recent_peak(self):
        return (
            self._signal_present
            and self._last_edge is not None
            and (self._index - self._last_edge) * self._ms_per_sample <= MAX_PPI_MS
        )

    def bpm(self):
        # Heart rate from recent beats, or None when the signal has gone stale.
        if not self.has_recent_peak():
            return None
        mean = self.mean_ppi()
        if mean is None:
            return None
        return SECONDS_PER_MINUTE * MS_PER_SECOND // mean

    def stable_bpm(self):
        bpm = self.bpm()
        if bpm is None or len(self._ppis) < 4:
            return None

        recent_ppis = self._ppis[-4:]
        mean_ppi = sum(recent_ppis) // len(recent_ppis)
        if max(recent_ppis) - min(recent_ppis) > mean_ppi // 5:
            return None
        return SECONDS_PER_MINUTE * MS_PER_SECOND // mean_ppi

    def sdnn(self):
        # Standard deviation of the PPIs in ms, or None.
        count = len(self._ppis)
        if count < MIN_PPI_FOR_HRV:
            return None
        mean = sum(self._ppis) // count
        squares = sum((p - mean) ** 2 for p in self._ppis)
        return int(math.sqrt(squares // (count - 1)))

    def rmssd(self):
        # Root mean square of successive PPI differences in ms, or None.
        if len(self._ppis) < MIN_PPI_FOR_HRV:
            return None
        diffs = [b - a for a, b in zip(self._ppis, self._ppis[1:])]
        return int(math.sqrt(sum(d * d for d in diffs) // len(diffs)))
