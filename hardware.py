from machine import ADC, Pin
from lib.fifo import Fifo
import micropython
from config import ENCODER_FIFO_SIZE, EXCEPTION_BUFFER_SIZE

micropython.alloc_emergency_exception_buf(EXCEPTION_BUFFER_SIZE)


def _put_if_not_full(fifo, value):
    next_head = (fifo.head + 1) % fifo.size
    if next_head != fifo.tail:
        fifo.put(value)
    else:
        fifo.dc += 1


# Button handler
class InterruptButton:
    def __init__(self, button_pin: int, fifo: Fifo):
        self._button = Pin(button_pin, Pin.IN, Pin.PULL_UP)
        self._nr = button_pin
        self._fifo = fifo
        self._button.irq(handler=self._handler, trigger=Pin.IRQ_FALLING, hard=True)

    def _handler(self, pin):
        _put_if_not_full(self._fifo, self._nr)


# Encoder handler
class Encoder:
    def __init__(self, rot_a, rot_b):
        self._a = Pin(rot_a, Pin.IN)
        self._b = Pin(rot_b, Pin.IN)
        self._fifo = Fifo(ENCODER_FIFO_SIZE, typecode="i")
        self._a.irq(handler=self._handler, trigger=Pin.IRQ_RISING, hard=True)

    def _handler(self, pin):
        if self._b():
            _put_if_not_full(self._fifo, -1)  # One direction
        else:
            _put_if_not_full(self._fifo, 1)  # Other direction

    def has_data(self):
        # True if there is an unread rotation step
        return self._fifo.has_data()

    def get(self):
        # Return -1 or 1 for the oldest unread step
        return self._fifo.get()


class ISRFifo(Fifo):
    def __init__(self, size, adc_pin_nr):
        super().__init__(size)
        self._av = ADC(adc_pin_nr)  # Set up the ADC hardware

    def handler(self, tid):
        _put_if_not_full(self, self._av.read_u16())
