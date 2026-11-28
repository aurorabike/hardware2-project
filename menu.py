import binary
import framebuf
import time
from machine import Pin
from hardware import Encoder
from display import Display

from config import (
    DEBOUNCE_MS,
    ROT_A_PIN,
    ROT_B_PIN,
    ROT_SWITCH_PIN,
    DISPLAY_WIDTH,
    DISPLAY_HEIGHT,
    HEART_WIDTH,
    HEART_HEIGHT,
    PIXEL_OFF,
    MENU_CURSOR_X,
    MENU_TEXT_X,
    MENU_TOP_Y,
    MENU_ROW_SPACING,
    MENU_SPACE_ADVANCE,
    ENCODER_STEPS_PER_MENU_ITEM,
    INPUT_POLL_INTERVAL_MS,
)

MENU_FONT_HEIGHT = len(binary.MENU_FONT["A"])
MENU_ROW_CONTENT_HEIGHT = max(MENU_FONT_HEIGHT, HEART_HEIGHT)

MENU_ITEMS = (
    "MEASURE HR",
    "BASIC HRV ANALYSIS",
    "KUBIOS",
    "HISTORY",
)

def _draw_text(oled, text, x, y):
    for character in text:
        glyph = binary.MENU_FONT.get(character)
        if glyph is None:
            x += MENU_SPACE_ADVANCE
            continue

        for row_index, row in enumerate(glyph):
            for column_index, pixel in enumerate(row):
                pixel_x = x + column_index
                pixel_y = y + row_index
                if (
                    pixel == "1"
                    and 0 <= pixel_x < DISPLAY_WIDTH
                    and 0 <= pixel_y < DISPLAY_HEIGHT
                ):
                    oled.pixel(pixel_x, pixel_y, 1)

        x += len(glyph[0]) + MENU_SPACE_ADVANCE


class Menu:
    def __init__(self):
        self._encoder = Encoder(ROT_A_PIN, ROT_B_PIN)
        self._rot_switch = Pin(ROT_SWITCH_PIN, Pin.IN, Pin.PULL_UP)
        self._selected = 0
        self._rotation_accumulator = 0

        self._heart_frame = framebuf.FrameBuffer(
            binary.heart_8x8,
            HEART_WIDTH,
            HEART_HEIGHT,
            framebuf.MONO_HLSB,
        )
        self._inverted_heart_frame = framebuf.FrameBuffer(
            binary.heart_8x8_inverted,
            HEART_WIDTH,
            HEART_HEIGHT,
            framebuf.MONO_HLSB,
        )

    @property
    def cursor_frame(self):
        return self._heart_frame

    def draw(self, display, x_offset, cursor_frame=None):
        oled = display._oled
        for index, item in enumerate(MENU_ITEMS):
            y = MENU_TOP_Y + index * MENU_ROW_SPACING
            cursor_x = MENU_CURSOR_X + x_offset
            clear_x = max(cursor_x, 0)
            clear_right = min(
                cursor_x + DISPLAY_WIDTH,
                DISPLAY_WIDTH,
            )
            if clear_right > clear_x:
                oled.fill_rect(
                    clear_x,
                    y,
                    clear_right - clear_x,
                    MENU_ROW_CONTENT_HEIGHT,
                    PIXEL_OFF,
                )

            text_x = MENU_TEXT_X + x_offset
            _draw_text(oled, item, text_x, y)

        if cursor_frame is not None:
            cursor_x = MENU_CURSOR_X + x_offset
            if (
                cursor_x < DISPLAY_WIDTH
                and cursor_x + HEART_WIDTH > 0
            ):
                oled.blit(cursor_frame, cursor_x, MENU_TOP_Y)

    def run(self, display):
        oled = display._oled
        pressed = self._rot_switch.value() == 0
        self.draw(display, 0)
        cursor_frame = (
            self._inverted_heart_frame
            if pressed
            else self._heart_frame
        )
        selected_y = MENU_TOP_Y + self._selected * MENU_ROW_SPACING
        oled.blit(cursor_frame, MENU_CURSOR_X, selected_y)
        oled.show()

        candidate = pressed
        candidate_since = time.ticks_ms()

        while True:
            previous_selection = self._selected
            while self._encoder.has_data():
                self._rotation_accumulator += self._encoder.get()
                if (
                    self._rotation_accumulator
                    >= ENCODER_STEPS_PER_MENU_ITEM
                ):
                    self._selected = (
                        self._selected + 1
                    ) % len(MENU_ITEMS)
                    self._rotation_accumulator = 0
                elif (
                    self._rotation_accumulator
                    <= -ENCODER_STEPS_PER_MENU_ITEM
                ):
                    self._selected = (
                        self._selected - 1
                    ) % len(MENU_ITEMS)
                    self._rotation_accumulator = 0

            raw_pressed = self._rot_switch.value() == 0
            now = time.ticks_ms()
            previous_pressed = pressed

            if raw_pressed != candidate:
                candidate = raw_pressed
                candidate_since = now
            elif (
                candidate != pressed
                and time.ticks_diff(now, candidate_since)
                >= DEBOUNCE_MS
            ):
                pressed = candidate

            if (
                self._selected != previous_selection
                or pressed != previous_pressed
            ):
                if self._selected != previous_selection:
                    old_y = (
                        MENU_TOP_Y
                        + previous_selection * MENU_ROW_SPACING
                    )
                    oled.fill_rect(
                        MENU_CURSOR_X,
                        old_y,
                        HEART_WIDTH,
                        HEART_HEIGHT,
                        PIXEL_OFF,
                    )

                new_y = (
                    MENU_TOP_Y
                    + self._selected * MENU_ROW_SPACING
                )
                oled.fill_rect(
                    MENU_CURSOR_X,
                    new_y,
                    HEART_WIDTH,
                    HEART_HEIGHT,
                    PIXEL_OFF,
                )
                cursor_frame = (
                    self._inverted_heart_frame
                    if pressed
                    else self._heart_frame
                )
                oled.blit(
                    cursor_frame,
                    MENU_CURSOR_X,
                    new_y,
                )
                oled.show()

            time.sleep_ms(INPUT_POLL_INTERVAL_MS)