import framebuf
import time
import binary
from machine import Pin, I2C
from ssd1306 import SSD1306_I2C
from config import (DISPLAY_WIDTH,DISPLAY_HEIGHT, I2C_ID, OLED_SCL_PIN, 
                    OLED_SDA_PIN, I2C_FREQUENCY, PIXEL_ON, PIXEL_OFF, 
                    CHAR_WIDTH, LINE_HEIGHT, MARGIN_X, MENU_START_Y, ROW_SPACING,
                    RESULT_START_Y, RESULT_ROW_SPACING, ICON_DURATION_MS,ICON_FRAME_DELAY_MS)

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
        self._margin_x = MARGIN_X
        self._start_y = MENU_START_Y
        self._row_spacing = ROW_SPACING
        self._result_start_y = RESULT_START_Y
        self._result_spacing = RESULT_ROW_SPACING

    def _center_x(self, text):
        x = (self._width - len(text) * self._char_width) // 2
        return max(0, x)    

    def clear(self):
        self._oled.fill(PIXEL_OFF)
        self._oled.show()

    def show_logo(self, menu=None):
        logo_frame = framebuf.FrameBuffer(
            binary.angry_bird,
            DISPLAY_WIDTH,
            DISPLAY_HEIGHT,
            framebuf.MONO_HLSB,
        )
        start = time.ticks_ms()
        while True:
            elapsed = time.ticks_diff(time.ticks_ms(), start)
            elapsed = min(elapsed, ICON_DURATION_MS)
            progress = elapsed * DISPLAY_WIDTH // ICON_DURATION_MS
            self._oled.fill(PIXEL_OFF)
            # Slide a standalone logo in from the right, or transition to the menu.
            logo_x = DISPLAY_WIDTH - progress if menu is None else -progress
            self._oled.blit(logo_frame, logo_x, 0)
            if menu is not None:
                if elapsed < ICON_DURATION_MS:
                    menu.draw(
                        self,
                        DISPLAY_WIDTH - progress,
                        menu.cursor_frame,
                    )
                else:
                    menu.draw(self, 0, menu.cursor_frame)
            self._oled.show()
            if elapsed >= ICON_DURATION_MS:
                break
            time.sleep_ms(ICON_FRAME_DELAY_MS)

    def show_message(self, lines):
        self._oled.fill(PIXEL_OFF)
        spacing = self._result_spacing if len(lines) > 4 else self._row_spacing
        total_height = len(lines) * spacing
        start_y = max(self._result_start_y, (self._height - total_height) // 2)

        for i in range(len(lines)):
            text = str(lines[i])
            y = start_y + i * spacing
            if y + self._line_height <= self._height:
                self._oled.text(text, self._center_x(text), y, PIXEL_ON)
        self._oled.show()

    def show_no_signal_prompt(self):
        self._oled.fill(PIXEL_OFF)
        lines = ("PLEASE PUT", "FINGER ON", "THE SENSOR")
        for index, text in enumerate(lines):
            y = self._start_y + index * self._line_height
            self._oled.text(text, self._center_x(text), y, PIXEL_ON)
        line_y = self._height - self._line_height
        self._oled.line(0, line_y, self._width - 1, line_y, PIXEL_ON)
        self._oled.show()

    def show_menu(self, items, selected):
        self._oled.fill(PIXEL_OFF)
        spacing = self._result_spacing if len(items) > 4 else self._row_spacing
        for i in range(len(items)):
            y = self._start_y + i * spacing
            if y + self._line_height <= self._height:
                arrow = "ε>" if i == selected else "  "
                self._oled.text(arrow + str(items[i]), self._margin_x, y, PIXEL_ON)
        self._oled.show()

    def show_measurement(self, bpm, wave_points=None):
        self._oled.fill(PIXEL_OFF)
        if wave_points and len(wave_points) > 1:
            bpm_text = f"BPM: {bpm}" if bpm is not None else "BPM: --"
            self._oled.text(bpm_text, self._margin_x, self._start_y, PIXEL_ON)
            for x in range(1, len(wave_points)):
                self._oled.line(
                    x - 1, wave_points[x - 1], x, wave_points[x], PIXEL_ON
                )
        else:
            bpm_text = f"{bpm} BPM" if bpm is not None else "-- BPM"
            line1 = "PRESS THE BUTTON"
            line2 = "TO STOP"

            self._oled.text(
                bpm_text,
                self._center_x(bpm_text),
                self._start_y + self._row_spacing,
                PIXEL_ON,
            )
            self._oled.text(
                line1,
                self._center_x(line1),
                self._start_y + self._row_spacing * 2,
                PIXEL_ON,
            )
            self._oled.text(
                line2,
                self._center_x(line2),
                self._start_y + self._row_spacing * 3,
                PIXEL_ON,
            )

        self._oled.show()

    def show_waveform(self, samples, scale_mins, scale_maxs, bpm=None):
        if not samples:
            raise ValueError("Waveform page must contain at least one point")

        self._oled.fill(PIXEL_OFF)
        chart_bottom = self._height - 1
        chart_top = 0
        if bpm is not None:
            self._oled.text(
                "BPM: " + str(bpm),
                self._margin_x,
                self._start_y,
                PIXEL_ON,
            )
            chart_top = self._start_y + self._line_height + 2
        chart_height = chart_bottom - chart_top
        points = []

        for sample, sample_min, sample_max in zip(
            samples, scale_mins, scale_maxs
        ):
            sample_range = sample_max - sample_min
            if sample_range:
                y = chart_bottom - (
                    (sample - sample_min) * chart_height // sample_range
                )
                y = max(chart_top, min(chart_bottom, y))
            else:
                y = chart_top + chart_height // 2
            points.append(y)

        if len(points) == 1:
            self._oled.pixel(0, points[0], PIXEL_ON)
        else:
            for x in range(1, len(points)):
                self._oled.line(
                    x - 1, points[x - 1], x, points[x], PIXEL_ON
                )

        self._oled.show()

    def show_results(
        self, mean_hr, mean_ppi, rmssd, sdnn, sns=None, pns=None, timestamp=None
    ):
        self._oled.fill(PIXEL_OFF)
        lines = [
            f"MEAN HR : {mean_hr if mean_hr is not None else '--'}",
            f"MEAN PPI: {mean_ppi if mean_ppi is not None else '--'}",
            f"RMSSD   : {rmssd if rmssd is not None else '--'}",
            f"SDNN    : {sdnn if sdnn is not None else '--'}",
        ]

        if sns is not None:
            lines.append(f"SNS     : {sns}")
        if pns is not None:
            lines.append(f"PNS     : {pns}")

        has_timestamp = bool(timestamp)
        total_lines = len(lines) + (1 if has_timestamp else 0)
        spacing = self._result_spacing if total_lines > 4 else self._row_spacing
        current_y = self._result_start_y if total_lines > 4 else self._start_y

        if has_timestamp:
            ts_text = str(timestamp)
            self._oled.text(ts_text, self._center_x(ts_text), current_y, PIXEL_ON)
            current_y += spacing

        for line in lines:
            if current_y + self._line_height <= self._height:
                self._oled.text(line, self._margin_x, current_y, PIXEL_ON)
            current_y += spacing

        self._oled.show()