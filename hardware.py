from machine import ADC, Pin
from fifo import Fifo
from piotimer import Piotimer
import time
import micropython

micropython.alloc_emergency_exception_buf(200)


# Button handler
class InterruptButton:
    def __init__(self, button_pin: int, fifo: Fifo):
        self.button = Pin(button_pin, Pin.IN, Pin.PULL_UP)
        self.nr = button_pin
        self.fifo = fifo
        self.button.irq(handler=self._handler, trigger=Pin.IRQ_FALLING, hard=True)

    def _handler(self, pin):
        # Queue the event ID (here: the pin number). FIFO.put() never allocates.
        self.fifo.put(self.nr)


# Encoder handler
class Encoder:
    def __init__(self, rot_a, rot_b):
        self.a = Pin(rot_a, Pin.IN)
        self.b = Pin(rot_b, Pin.IN)
        self.fifo = Fifo(30, typecode="i")
        self.a.irq(handler=self.handler, trigger=Pin.IRQ_RISING, hard=True)

    def handler(self, pin):
        if self.b():
            self.fifo.put(-1)  # One direction
        else:
            self.fifo.put(1)  # Other direction


class isr_fifo(Fifo):
    def __init__(self, size, adc_pin_nr):
        super().__init__(size)
        self.av = ADC(adc_pin_nr)  # Set up the ADC hardware

    def handler(self, tid):
        # Read and store the sample directly in the FIFO buffer
        self.put(self.av.read_u16())
