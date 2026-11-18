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
)


class Display:
    """OLED screen drawing functions and UI layouts."""

    def __init__(self):
        # Initialize I2C and SSD1306 OLED display using config constants
        self._i2c = I2C(
            I2C_ID,
            scl=Pin(OLED_SCL_PIN),
            sda=Pin(OLED_SDA_PIN),
            freq=I2C_FREQUENCY,
        )
        self._oled = SSD1306_I2C(DISPLAY_WIDTH, DISPLAY_HEIGHT, self._i2c)
        self._width = DISPLAY_WIDTH
        self._height = DISPLAY_HEIGHT
        self._char_width = 8
        self._line_height = 10

    def clear(self):
        """Clear the entire screen."""
        self._oled.fill(PIXEL_OFF)

    def show(self):
        """Update the physical OLED display with buffered graphics."""
        self._oled.show()

    def _draw_centered_text(self, text: str, y: int):
        """Helper method to horizontally center a line of text."""
        text_width = len(text) * self._char_width
        x = max(0, (self._width - text_width) // 2)
        self._oled.text(text, x, y, PIXEL_ON)

    def show_message(self, line1: str, line2: str = "", line3: str = ""):
        """Display up to three centered lines of text (e.g., status or prompts)."""
        self.clear()
        self._draw_centered_text(line1, 14)
        if line2:
            self._draw_centered_text(line2, 28)
        if line3:
            self._draw_centered_text(line3, 42)
        self.show()

    def show_menu(self, title: str, items: list, selected_index: int):
        """Display a scrollable menu with a selection marker."""
        self.clear()
        self._oled.text(title, 0, 0, PIXEL_ON)
        self._oled.hline(0, 10, self._width, PIXEL_ON)

        start_y = 15
        for i, item in enumerate(items):
            y = start_y + i * self._line_height
            if y + self._line_height <= self._height:
                prefix = "> " if i == selected_index else "  "
                self._oled.text(prefix + str(item), 0, y, PIXEL_ON)
        self.show()

    def show_measurement(self, bpm, elapsed_sec: int = 0, progress_pct: int = 0):
        """Display real-time BPM and measurement progress (Level 1 & 2 UI)."""
        self.clear()
        self._oled.text("MEASURING...", 0, 0, PIXEL_ON)

        bpm_text = f"{bpm} BPM" if bpm is not None else "-- BPM"
        self._draw_centered_text(bpm_text, 22)

        # Draw progress bar at the bottom
        bar_y = 44
        bar_height = 8
        self._oled.rect(0, bar_y, self._width, bar_height, PIXEL_ON)
        fill_width = (self._width - 4) * min(100, max(0, progress_pct)) // 100
        if fill_width > 0:
            self._oled.fill_rect(2, bar_y + 2, fill_width, bar_height - 4, PIXEL_ON)

        self._oled.text("Press SW to stop", 0, 55, PIXEL_ON)
        self.show()

    def show_results(self, mean_hr, mean_ppi, rmssd, sdnn):
        """Display calculated HRV metrics on the OLED screen."""
        self.clear()
        self._oled.text("HRV RESULTS", 0, 0, PIXEL_ON)
        self._oled.hline(0, 10, self._width, PIXEL_ON)

        hr_str = f"Mean HR : {mean_hr if mean_hr is not None else '--'} bpm"
        ppi_str = f"Mean PPI: {mean_ppi if mean_ppi is not None else '--'} ms"
        rmssd_str = f"RMSSD   : {rmssd if rmssd is not None else '--'} ms"
        sdnn_str = f"SDNN    : {sdnn if sdnn is not None else '--'} ms"

        self._oled.text(hr_str, 0, 15, PIXEL_ON)
        self._oled.text(ppi_str, 0, 27, PIXEL_ON)
        self._oled.text(rmssd_str, 0, 39, PIXEL_ON)
        self._oled.text(sdnn_str, 0, 51, PIXEL_ON)
        self.show()
