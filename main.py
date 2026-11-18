# Pico W pins: I2C1 SCL=GP15, SDA=GP14. Button on SW0-GP9 (active-low).
# This show the difference between filling the Framebuffer, and Showing its content (2 different indivisual steps)

import time
from machine import Pin, I2C
from ssd1306 import SSD1306_I2C

button = Pin(9, Pin.IN, Pin.PULL_UP)
i2c = I2C(1, scl=Pin(15), sda=Pin(14), freq=400000)
oled_width = 128
oled_height = 64
oled = SSD1306_I2C(oled_width, oled_height, i2c)

# Clear, print, and show immediately
oled.fill(0)
oled.text('Hello World', 0, 0, 1)
oled.show()

# Prepare next frame (not shown yet)
oled.fill(0)
oled.text('Button pressed', 0, 10, 1)

# Wait for button press (falling edge; small debounce)
while button() == 1:
    time.sleep(0.05)
# Push prepared buffer
oled.show()