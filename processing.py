from machine import ADC, Pin
from fifo import Fifo
from piotimer import Piotimer
import time
import micropython
from config import *


# window size for SMA, for example tune between 3 and 8
class SMAFilter:
    def __init__(self, window_size=5):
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


class HRData:
    def __init__(self):
        pass
