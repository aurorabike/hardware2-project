from machine import Pin, I2C
from ssd1306 import SSD1306_I2C
from config import (
    DISPLAY_WIDTH,
    DISPLAY_HEIGHT,
    I2C_ID,
    OLED_SCL_PIN,
    OLED_SDA_PIN,
    I2C_FREQUENCY,
    PIXEL_ON,
    PIXEL_OFF,
    CHAR_WIDTH,
    LINE_HEIGHT,
)


class Display:
    def __init__(self):
        self._i2c = I2C(
            I2C_ID,
            scl=Pin(OLED_SCL_PIN),
            sda=Pin(OLED_SDA_PIN),
            freq=I2C_FREQUENCY,
        )
        self._oled = SSD1306_I2C(DISPLAY_WIDTH, DISPLAY_HEIGHT, self._i2c)
        self._width = DISPLAY_WIDTH
        self._height = DISPLAY_HEIGHT
        self._char_width = CHAR_WIDTH
        self._line_height = LINE_HEIGHT

    def clear(self):
        self._oled.fill(PIXEL_OFF)

    def show(self):
        self._oled.show()

    def _draw_centered_text(self, text: str, y: int):
        text_width = len(text) * self._char_width
        x = max(0, (self._width - text_width) // 2)
        self._oled.text(text, x, y, PIXEL_ON)


change
