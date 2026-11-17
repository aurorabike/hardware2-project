import micropython

micropython.alloc_emergency_exception_buf(200)

from piotimer import Piotimer
from hardware import isr_fifo
from config import SAMPLE_RATE, ADC_0_PIN, FIFO_SECONDS


class RawData:
    # Collects ADC samples into a FIFO at a fixed rate using a PIO timer.

    def __init__(self):
        # FIFO holds FIFO_SECONDS worth of samples, so a slow main loop doesn't overflow it
        self._samples = isr_fifo(FIFO_SECONDS * SAMPLE_RATE, ADC_0_PIN)
        self._timer = Piotimer(
            mode=Piotimer.PERIODIC,
            freq=SAMPLE_RATE,
            callback=self._samples.handler,
        )

    def has_data(self):
        # True if there is at least one unread sample.
        return self._samples.has_data()

    def get(self):
        # Return oldest unread sample
        return self._samples.get()

    def stop(self):
        # Stop sampling
        self._timer.deinit()
