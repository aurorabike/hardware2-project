import framebuf
import time
import binary
from machine import Pin, I2C
from ssd1306 import SSD1306_I2C
from config import (DISPLAY_WIDTH,DISPLAY_HEIGHT, I2C_ID, OLED_SCL_PIN, 
                    OLED_SDA_PIN, I2C_FREQUENCY, PIXEL_ON, PIXEL_OFF, 
                    CHAR_WIDTH, LINE_HEIGHT, MARGIN_X, MENU_START_Y, ROW_SPACING,
                    RESULT_START_Y, RESULT_ROW_SPACING, ICON_FRAME_DELAY_MS,
                    STARTUP_SLIDE_DURATION_MS, HEART_WIDTH, HEART_HEIGHT,
                    MENU_CURSOR_X, MENU_TEXT_X, MENU_TOP_Y, MENU_ROW_SPACING)

class Display:
    def __init__(self):
        self._i2c = I2C(
            I2C_ID,
            scl=Pin(OLED_SCL_PIN),
            sda=Pin(OLED_SDA_PIN),
            freq=I2C_FREQUENCY,
        )
        self._oled = SSD1306_I2C(DISPLAY_WIDTH, DISPLAY_HEIGHT, self._i2c)
        self._logo_frame = framebuf.FrameBuffer(
            binary.angry_bird,
            DISPLAY_WIDTH,
            DISPLAY_HEIGHT,
            framebuf.MONO_HLSB,
        )
        self._heart_frame = framebuf.FrameBuffer(
            binary.heart_8x8,
            HEART_WIDTH,
            HEART_HEIGHT,
            framebuf.MONO_HLSB,
        )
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

    def draw_logo(self, x_offset):
        self._oled.blit(self._logo_frame, x_offset, 0)

    def slide_transition(self, outgoing, incoming, reverse=False):
        start = time.ticks_ms()
        while True:
            elapsed = time.ticks_diff(time.ticks_ms(), start)
            elapsed = min(elapsed, STARTUP_SLIDE_DURATION_MS)
            progress = elapsed * self._width // STARTUP_SLIDE_DURATION_MS
            self._oled.fill(PIXEL_OFF)
            if outgoing is not None:
                outgoing(progress if reverse else -progress)
            incoming(
                progress - self._width if reverse else self._width - progress
            )
            self._oled.show()
            if elapsed >= STARTUP_SLIDE_DURATION_MS:
                break
            time.sleep_ms(ICON_FRAME_DELAY_MS)

    def show_logo(self, menu=None):
        if menu is None:
            self.slide_transition(None, self.draw_logo)
        else:
            self.slide_transition(
                self.draw_logo,
                lambda x_offset: menu.draw(
                    self,
                    x_offset,
                    menu.cursor_frame,
                ),
            )

    def draw_message(self, lines, x_offset=0, align_left=False):
        spacing = self._result_spacing if len(lines) > 4 else self._row_spacing
        total_height = len(lines) * spacing
        if len(lines) > 4:
            start_y = max(0, (self._height - total_height) // 2)
        else:
            start_y = max(
                self._result_start_y,
                (self._height - total_height) // 2,
            )

        for i in range(len(lines)):
            text = str(lines[i])
            y = start_y + i * spacing
            if y + self._line_height <= self._height:
                x = x_offset if align_left else self._center_x(text) + x_offset
                self._oled.text(
                    text,
                    x,
                    y,
                    PIXEL_ON,
                )

    def show_message(self, lines, slide_in=False, align_left=False):
        if slide_in:
            self.slide_transition(
                None,
                lambda x_offset: self.draw_message(
                    lines,
                    x_offset,
                    align_left=align_left,
                ),
            )
            return

        self._oled.fill(PIXEL_OFF)
        self.draw_message(lines, align_left=align_left)
        self._oled.show()

    def draw_no_signal_prompt(self, x_offset=0):
        lines = ("PLEASE PUT", "FINGER ON", "THE SENSOR")
        for index, text in enumerate(lines):
            y = self._start_y + index * self._line_height
            self._oled.text(
                text,
                self._center_x(text) + x_offset,
                y,
                PIXEL_ON,
            )
        line_y = self._height - self._line_height
        self._oled.line(
            x_offset,
            line_y,
            self._width - 1 + x_offset,
            line_y,
            PIXEL_ON,
        )

    def show_no_signal_prompt(self):
        self._oled.fill(PIXEL_OFF)
        self.draw_no_signal_prompt()
        self._oled.show()

    def show_menu(self, items, selected):
        self._oled.fill(PIXEL_OFF)
        for i in range(len(items)):
            y = MENU_TOP_Y + i * MENU_ROW_SPACING
            if y + self._line_height <= self._height:
                if i == selected:
                    self._oled.blit(self._heart_frame, MENU_CURSOR_X, y)
                self._oled.text(str(items[i]), MENU_TEXT_X, y, PIXEL_ON)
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

    def draw_waveform(
        self,
        samples,
        scale_mins,
        scale_maxs,
        bpm=None,
        x_offset=0,
        label=None,
    ):
        if not samples:
            raise ValueError("Waveform page must contain at least one point")

        chart_bottom = self._height - 1
        chart_top = 0
        if label is not None:
            bpm_text = label
        else:
            bpm_text = "BPM: --" if bpm is None else "BPM: " + str(bpm)
        self._oled.text(
            bpm_text,
            self._margin_x + x_offset,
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
            self._oled.pixel(x_offset, points[0], PIXEL_ON)
        else:
            for x in range(1, len(points)):
                self._oled.line(
                    x - 1 + x_offset,
                    points[x - 1],
                    x + x_offset,
                    points[x],
                    PIXEL_ON,
                )

    def show_waveform(self, samples, scale_mins, scale_maxs, bpm=None, label=None):
        self._oled.fill(PIXEL_OFF)
        self.draw_waveform(samples, scale_mins, scale_maxs, bpm, label=label)
        self._oled.show()

    def show_results(
        self,
        mean_hr,
        mean_ppi,
        rmssd,
        sdnn,
        sns=None,
        pns=None,
        timestamp=None,
        status=None,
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
        if status is not None:
            if isinstance(status, (list, tuple)):
                lines.extend(str(line) for line in status)
            else:
                lines.append(str(status))

        has_timestamp = bool(timestamp)
        total_lines = len(lines) + (1 if has_timestamp else 0)
        spacing = self._result_spacing if total_lines > 4 else self._row_spacing
        current_y = self._result_start_y if total_lines > 4 else self._start_y

        if has_timestamp:
            ts_text = str(timestamp)
            self._oled.text(ts_text, self._center_x(ts_text), current_y, PIXEL_ON)
            current_y += spacing

        for line in lines:
            if current_y + self._line_height - 2 <= self._height:
                self._oled.text(line, self._margin_x, current_y, PIXEL_ON)
            current_y += spacing

        self._oled.show()