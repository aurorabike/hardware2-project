import binary
import framebuf
import time
from machine import Pin, PWM
from hardware import Encoder
from display import Display
from processing import HRData
from sampling import RawData
from storage import clear_hrv_history, load_hrv_history, save_hrv_record
from kubios_mqtt import request_kubios_analysis

from config import (
    DEBOUNCE_MS,
    SAMPLE_RATE,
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
    SW0_PIN,
    SW1_PIN,
    SW2_PIN,
    HEARTBEAT_LED_PINS,
    HEARTBEAT_LED_ON_MS,
    HEARTBEAT_LED_OFF_DUTY,
    HEARTBEAT_LED_MAX_DUTY,
    HRV_CAPTURE_SECONDS,
    LIVE_WAVEFORM_SAMPLES_PER_PIXEL,
    MENU_ITEMS,
    MEASURE_HR_INDEX,
    BASIC_HRV_INDEX,
    KUBIOS_INDEX,
    HISTORY_INDEX,
)


class Menu:
    def __init__(self):
        self._encoder = Encoder(ROT_A_PIN, ROT_B_PIN)
        self._rot_switch = Pin(ROT_SWITCH_PIN, Pin.IN, Pin.PULL_UP)
        self._buttons = (
            Pin(SW0_PIN, Pin.IN, Pin.PULL_UP),
            Pin(SW1_PIN, Pin.IN, Pin.PULL_UP),
            Pin(SW2_PIN, Pin.IN, Pin.PULL_UP),
        )
        self._heartbeat_leds = tuple(PWM(Pin(pin)) for pin in HEARTBEAT_LED_PINS)
        for led in self._heartbeat_leds:
            led.freq(1000)
            led.duty_u16(HEARTBEAT_LED_OFF_DUTY)
        self._heartbeat_led_index = -1
        self._heartbeat_led_started = None
        self._selected = MEASURE_HR_INDEX
        self._rotation_accumulator = 0
        self._menu_font_height = len(binary.MENU_FONT["A"])
        self._menu_row_content_height = max(
            self._menu_font_height,
            HEART_HEIGHT,
        )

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

    def _measure_hr(self, display, outgoing=None):
        visible_frame = display.draw_no_signal_prompt
        if outgoing is None:
            display.show_no_signal_prompt()
        else:
            display.slide_transition(
                outgoing,
                visible_frame,
            )

        while self._rot_switch.value() == 0 or any(
            button.value() == 0 for button in self._buttons
        ):
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        raw_data = None
        self._heartbeat_led_index = -1
        self._heartbeat_led_started = None

        try:
            raw_data = RawData()
            hr_data = HRData()
            waveform = []
            sample_total = 0
            samples_in_point = 0
            last_display_update = time.ticks_ms()
            signal_was_present = False

            while True:
                while raw_data.has_data():
                    filtered_sample = hr_data.add_sample(raw_data.get())
                    if hr_data.valid_peak_detected:
                        self._flash_next_heartbeat_led(time.ticks_ms())

                    sample_total += filtered_sample
                    samples_in_point += 1
                    if samples_in_point >= LIVE_WAVEFORM_SAMPLES_PER_PIXEL:
                        waveform.append(sample_total // LIVE_WAVEFORM_SAMPLES_PER_PIXEL)
                        if len(waveform) > DISPLAY_WIDTH:
                            waveform.pop(0)
                        sample_total = 0
                        samples_in_point = 0

                if self._rot_switch.value() == 0 or any(
                    button.value() == 0 for button in self._buttons
                ):
                    return visible_frame

                now = time.ticks_ms()
                self._update_heartbeat_led(now)
                if (
                    len(waveform) > 1
                    and time.ticks_diff(now, last_display_update) >= 40
                ):
                    bpm = hr_data.bpm()
                    signal_present = hr_data.has_recent_peak()
                    if signal_present and not signal_was_present:
                        waveform = waveform[-(DISPLAY_WIDTH // 4) :]
                    signal_was_present = signal_present
                    if not signal_present:
                        self._turn_off_heartbeat_leds()
                    sample_min = min(waveform)
                    sample_max = max(waveform)
                    if sample_min == sample_max:
                        self._turn_off_heartbeat_leds()
                    scale_mins = [sample_min] * len(waveform)
                    scale_maxs = [sample_max] * len(waveform)
                    label = None if signal_present else "PLACE FINGER"
                    visible_frame = lambda x_offset, waveform=waveform, scale_mins=scale_mins, scale_maxs=scale_maxs, bpm=bpm, label=label: display.draw_waveform(
                        waveform,
                        scale_mins,
                        scale_maxs,
                        bpm,
                        x_offset,
                        label,
                    )
                    display.show_waveform(
                        waveform,
                        scale_mins,
                        scale_maxs,
                        bpm,
                        label=label,
                    )
                    last_display_update = now

                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        finally:
            try:
                if raw_data is not None:
                    raw_data.stop()
            finally:
                self._turn_off_heartbeat_leds()

    # Select the next LED, turn all LEDs off, and start its fade timer.
    def _flash_next_heartbeat_led(self, now):
        self._heartbeat_led_index = (self._heartbeat_led_index + 1) % len(
            self._heartbeat_leds
        )
        for led in self._heartbeat_leds:
            led.duty_u16(HEARTBEAT_LED_OFF_DUTY)
        self._heartbeat_led_started = now

    # Update the currently flashing LED's brightness based on how long it has been on.
    def _update_heartbeat_led(self, now):
        if self._heartbeat_led_started is None:
            return

        elapsed = time.ticks_diff(now, self._heartbeat_led_started)
        if elapsed >= HEARTBEAT_LED_ON_MS:
            self._heartbeat_leds[self._heartbeat_led_index].duty_u16(
                HEARTBEAT_LED_OFF_DUTY
            )
            self._heartbeat_led_started = None
            return

        fade_duration = HEARTBEAT_LED_ON_MS // 2
        if elapsed <= fade_duration:
            duty = HEARTBEAT_LED_MAX_DUTY * elapsed // fade_duration
        else:
            duty = (
                HEARTBEAT_LED_MAX_DUTY
                * (HEARTBEAT_LED_ON_MS - elapsed)
                // fade_duration
            )
        self._heartbeat_leds[self._heartbeat_led_index].duty_u16(duty)

    def _turn_off_heartbeat_leds(self):
        for led in self._heartbeat_leds:
            led.duty_u16(HEARTBEAT_LED_OFF_DUTY)
        self._heartbeat_led_started = None

    def _draw_text(self, oled, text, x, y):
        for character in text:
            glyph = binary.MENU_FONT.get(character)
            if glyph is None:
                x += len(binary.MENU_FONT["A"][0]) + MENU_SPACE_ADVANCE
                continue

            # row_index is the row number; row is a string of pixels for that row.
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
                    self._menu_row_content_height,
                    PIXEL_OFF,
                )

            text_x = MENU_TEXT_X + x_offset
            self._draw_text(oled, item, text_x, y)

        if cursor_frame is not None:
            cursor_x = MENU_CURSOR_X + x_offset
            cursor_y = MENU_TOP_Y + self._selected * MENU_ROW_SPACING
            if (
                cursor_x < DISPLAY_WIDTH
                and cursor_x + HEART_WIDTH > 0
                and cursor_y < DISPLAY_HEIGHT
                and cursor_y + HEART_HEIGHT > 0
            ):
                oled.blit(cursor_frame, cursor_x, cursor_y)

    def _capture_hrv_record(self, display, outgoing=None):
        capture_samples = SAMPLE_RATE * HRV_CAPTURE_SECONDS
        visible_frame = display.draw_no_signal_prompt
        if outgoing is None:
            display.show_no_signal_prompt()
        else:
            display.slide_transition(outgoing, visible_frame)
        raw_data = None
        hr_data = HRData()
        sample_count = 0
        last_countdown = -1
        capturing = False
        self._heartbeat_led_index = -1
        self._heartbeat_led_started = None
        try:
            raw_data = RawData()
            while sample_count < capture_samples:
                if self._buttons[0].value() == 0:
                    return None
                while raw_data.has_data() and sample_count < capture_samples:
                    if self._buttons[0].value() == 0:
                        return None
                    hr_data.add_sample(raw_data.get())
                    if hr_data.valid_peak_detected:
                        self._flash_next_heartbeat_led(time.ticks_ms())
                    if hr_data.bpm() is None:
                        if capturing:
                            hr_data = HRData()
                            sample_count = 0
                            last_countdown = -1
                            capturing = False
                            display.show_no_signal_prompt()
                        continue

                    if not capturing:
                        capturing = True
                        last_countdown = -1
                        display.show_message(
                            ["MEASURING HRV", str(HRV_CAPTURE_SECONDS) + " SECONDS"]
                        )
                    sample_count += 1

                self._update_heartbeat_led(time.ticks_ms())
                if not capturing:
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                    continue

                remaining = max(
                    0,
                    HRV_CAPTURE_SECONDS - sample_count // SAMPLE_RATE,
                )
                if remaining != last_countdown:
                    display.show_message(["MEASURING HRV", str(remaining) + " SECONDS"])
                    last_countdown = remaining
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        finally:
            try:
                if raw_data is not None:
                    raw_data.stop()
            finally:
                self._turn_off_heartbeat_leds()

        results = hr_data.hrv_results()
        timestamp = self._local_timestamp()
        record = results or {
            "MEAN_HR": None,
            "MEAN_PPI": None,
            "RMSSD": None,
            "SDNN": None,
        }
        record["timestamp"] = timestamp
        record["status"] = "OK" if results is not None else "INSUFFICIENT_BEATS"
        record["PPIS"] = hr_data.ppi_intervals()
        return record

    def _basic_hrv(self, display, outgoing=None):
        record = self._capture_hrv_record(display, outgoing)
        if record is None:
            lines = ["HRV CANCELLED"]
            display.show_message(lines)
            return lambda x_offset: display.draw_message(lines, x_offset)

        try:
            save_hrv_record(record)
        except (OSError, ValueError, TypeError):
            lines = ["HISTORY SAVE", "ERROR"]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        if record["status"] != "OK":
            lines = ["NO VALID BEATS", "HISTORY SAVED"]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        timestamp = record["timestamp"]
        display_timestamp = (
            timestamp[5:10] + " " + timestamp[11:19] if timestamp else None
        )
        display.show_results(
            record["MEAN_HR"],
            record["MEAN_PPI"],
            record["RMSSD"],
            record["SDNN"],
            timestamp=display_timestamp,
            status="HISTORY SAVED",
        )
        visible_frame = lambda x_offset: display.draw_message(
            [
                "HRV RESULTS",
                "HR " + str(record["MEAN_HR"]) + " PPI " + str(record["MEAN_PPI"]),
                "RMSSD " + str(record["RMSSD"]),
                "SDNN " + str(record["SDNN"]),
                "HISTORY SAVED",
            ],
            x_offset,
        )
        self._wait_for_return_input(wait_for_release=True)
        return visible_frame

    def _kubios(self, display, outgoing=None):
        record = self._capture_hrv_record(display, outgoing)
        if record is None:
            lines = ["KUBIOS CANCELLED"]
            display.show_message(lines)
            return lambda x_offset: display.draw_message(lines, x_offset)

        if record["status"] != "OK":
            try:
                save_hrv_record(record)
            except (OSError, ValueError, TypeError):
                lines = ["HISTORY SAVE", "ERROR"]
            else:
                lines = ["NO VALID BEATS", "HISTORY SAVED"]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        display.show_message(["SENDING TO KUBIOS"])
        try:
            response = request_kubios_analysis(record)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            record["status"] = "KUBIOS_ERROR"
            record["KUBIOS_ERROR"] = str(error)
            try:
                save_hrv_record(record)
            except (OSError, ValueError, TypeError):
                lines = ["KUBIOS / SAVE", "ERROR"]
            else:
                lines = ["KUBIOS ERROR", str(error)[:16]]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        record["status"] = "KUBIOS_OK"
        record["KUBIOS_RESULT"] = response
        try:
            save_hrv_record(record)
        except (OSError, ValueError, TypeError):
            lines = ["HISTORY SAVE", "ERROR"]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        lines = self._history_detail_lines(record)
        display.show_message(lines, align_left=True)
        self._wait_for_return_input(wait_for_release=True)
        return lambda x_offset: display.draw_message(
            lines,
            x_offset,
            align_left=True,
        )

    def _local_timestamp(self):
        current_time = time.localtime()
        if current_time[0] < 2024:
            return None
        return "%04d-%02d-%02dT%02d:%02d:%02d" % (
            current_time[0],
            current_time[1],
            current_time[2],
            current_time[3],
            current_time[4],
            current_time[5],
        )

    def _clear_history(self, display):
        try:
            clear_hrv_history()
            lines = ["HISTORY CLEARED"]
        except OSError:
            lines = ["CLEAR FAILED", "CHECK STORAGE"]
        display.show_message(lines)
        time.sleep_ms(1000)
        return lambda x_offset: display.draw_message(lines, x_offset)

    def _find_json_value(self, value, aliases, depth=0):
        if depth > 8:
            return None

        if isinstance(value, dict):
            for key, child in value.items():
                normalized = (
                    str(key)
                    .lower()
                    .replace("_", "")
                    .replace("-", "")
                    .replace(" ", "")
                )
                if normalized in aliases:
                    return child
            for child in value.values():
                found = self._find_json_value(child, aliases, depth + 1)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = self._find_json_value(child, aliases, depth + 1)
                if found is not None:
                    return found
        return None

    def _history_detail_lines(self, record):
        timestamp = record["timestamp"]
        if timestamp and len(timestamp) >= 16 and timestamp[4] == "-":
            timestamp_line = (
                timestamp[8:10]
                + "."
                + timestamp[5:7]
                + "."
                + timestamp[:4]
                + " "
                + timestamp[11:16]
            )
        elif timestamp:
            timestamp_line = timestamp[:16]
        else:
            timestamp_line = "TIME UNSYNCED"

        result = record.get("KUBIOS_RESULT")
        if result is None:
            mean_hr = record["MEAN_HR"]
            mean_ppi = record["MEAN_PPI"]
            rmssd = record["RMSSD"]
            sdnn = record["SDNN"]
            sns = record.get("SNS", "N/A")
            pns = record.get("PNS", "N/A")
        else:
            mean_hr = self._find_json_value(
                result,
                (
                    "meanhr",
                    "meanheartrate",
                    "meanhrbpm",
                    "heartrate",
                    "hr",
                ),
            )
            mean_ppi = self._find_json_value(
                result,
                (
                    "meanppi",
                    "meanppims",
                    "meanpulseinterval",
                    "meanrr",
                    "meanrrms",
                ),
            )
            rmssd = self._find_json_value(result, ("rmssd",))
            sdnn = self._find_json_value(result, ("sdnn",))
            sns = self._find_json_value(result, ("sns", "snsindex"))
            pns = self._find_json_value(result, ("pns", "pnsindex"))
            if mean_hr is None:
                mean_hr = record["MEAN_HR"]
            if mean_ppi is None:
                mean_ppi = record["MEAN_PPI"]
            if rmssd is None:
                rmssd = record["RMSSD"]
            if sdnn is None:
                sdnn = record["SDNN"]

        def display_value(value, missing="--"):
            return missing if value is None else str(value)

        return [
            timestamp_line,
            "MEAN HR: " + display_value(mean_hr),
            "MEAN PPI: " + display_value(mean_ppi),
            "RMSSD: " + display_value(rmssd),
            "SDNN: " + display_value(sdnn),
            "SNS: " + display_value(sns, "N/A"),
            "PNS: " + display_value(pns, "N/A"),
        ]

    def _show_hrv_history(self, display, outgoing=None):
        try:
            records = load_hrv_history()
        except (OSError, ValueError):
            lines = ["HRV HISTORY", "FILE ERROR"]
            display.show_message(lines, slide_in=outgoing is not None)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        total_items = len(records) + 1
        selected = 0

        def draw_list():
            if not records:
                lines = ["NO MEASUREMENTS", ">CLEAR HISTORY"]
            else:
                visible_items = 5
                first_item = max(
                    0,
                    min(
                        selected - visible_items + 1,
                        total_items - visible_items,
                    ),
                )
                lines = []
                last_item = min(first_item + visible_items, total_items)
                for item_index in range(first_item, last_item):
                    if item_index == len(records):
                        label = "CLEAR HISTORY"
                    else:
                        label = "MEASUREMENT " + str(item_index + 1)
                        if len(label) > 15:
                            label = "MEASURE " + str(item_index + 1)
                    marker = ">" if item_index == selected else " "
                    lines.append(marker + label)

            display.show_message(lines, align_left=True)
            return lambda x_offset: display.draw_message(
                lines,
                x_offset,
                align_left=True,
            )

        def draw_measurement(record):
            lines = self._history_detail_lines(record)
            display.show_message(lines, align_left=True)
            return lambda x_offset: display.draw_message(
                lines,
                x_offset,
                align_left=True,
            )

        while self._rot_switch.value() == 0:
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        visible_frame = draw_list()
        if outgoing is not None:
            display.slide_transition(outgoing, visible_frame)

        pressed = False
        candidate = False
        candidate_since = time.ticks_ms()
        while True:
            if self._buttons[0].value() == 0:
                if self._wait_for_return_input():
                    return visible_frame

            while self._encoder.has_data():
                direction = self._encoder.get()
                next_index = max(0, min(total_items - 1, selected + direction))
                if next_index != selected:
                    selected = next_index
                    visible_frame = draw_list()

            raw_pressed = self._rot_switch.value() == 0
            now = time.ticks_ms()
            if raw_pressed != candidate:
                candidate = raw_pressed
                candidate_since = now
            elif (
                candidate != pressed
                and time.ticks_diff(now, candidate_since) >= DEBOUNCE_MS
            ):
                pressed = candidate
                if candidate:
                    if selected == len(records):
                        return self._clear_history(display)
                    detail_frame = draw_measurement(records[selected])
                    if self._wait_for_return_input(wait_for_release=True):
                        return detail_frame
                    visible_frame = draw_list()
                    pressed = False
                    candidate = False
                    candidate_since = time.ticks_ms()
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def wait_for_any_button(self):
        buttons = self._buttons + (self._rot_switch,)
        while True:
            if any(button.value() == 0 for button in buttons):
                pressed_since = time.ticks_ms()
                while (
                    any(button.value() == 0 for button in buttons)
                    and time.ticks_diff(time.ticks_ms(), pressed_since) < DEBOUNCE_MS
                ):
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                if any(button.value() == 0 for button in buttons):
                    while any(button.value() == 0 for button in buttons):
                        time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                    return
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _wait_for_return_input(self, wait_for_release=False):
        if wait_for_release:
            while (
                self._rot_switch.value() == 0
                or self._buttons[0].value() == 0
            ):
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        while True:
            if self._buttons[0].value() == 0:
                button = self._buttons[0]
                is_back = True
            elif self._rot_switch.value() == 0:
                button = self._rot_switch
                is_back = False
            else:
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                continue

            pressed_since = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), pressed_since) < DEBOUNCE_MS:
                if button.value() != 0:
                    break
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
            if button.value() == 0:
                while button.value() == 0:
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                return is_back

    def _consume_button_press(self, button):
        if button.value() != 0:
            return False
        time.sleep_ms(DEBOUNCE_MS)
        if button.value() != 0:
            return False
        while button.value() == 0:
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        return True

    def run(self, display, outgoing=None):
        oled = display._oled
        pressed = self._rot_switch.value() == 0
        cursor_frame = self._inverted_heart_frame if pressed else self._heart_frame
        display.slide_transition(
            outgoing,
            lambda x_offset: self.draw(display, x_offset, cursor_frame),
        )

        candidate = pressed
        candidate_since = time.ticks_ms()

        while True:
            previous_selection = self._selected
            while self._encoder.has_data():
                self._rotation_accumulator += self._encoder.get()
                if self._rotation_accumulator >= ENCODER_STEPS_PER_MENU_ITEM:
                    self._selected = (self._selected + 1) % len(MENU_ITEMS)
                    self._rotation_accumulator = 0
                elif self._rotation_accumulator <= -ENCODER_STEPS_PER_MENU_ITEM:
                    self._selected = (self._selected - 1) % len(MENU_ITEMS)
                    self._rotation_accumulator = 0

            raw_pressed = self._rot_switch.value() == 0
            now = time.ticks_ms()
            previous_pressed = pressed

            if raw_pressed != candidate:
                candidate = raw_pressed
                candidate_since = now
            elif (
                candidate != pressed
                and time.ticks_diff(now, candidate_since) >= DEBOUNCE_MS
            ):
                pressed = candidate

            if self._consume_button_press(self._buttons[2]):  # SW2: up.
                self._selected = (self._selected - 1) % len(MENU_ITEMS)
                self._rotation_accumulator = 0
            elif self._consume_button_press(self._buttons[0]):  # SW0: down.
                self._selected = (self._selected + 1) % len(MENU_ITEMS)
                self._rotation_accumulator = 0
            button_select = self._consume_button_press(self._buttons[1])

            if (
                self._selected != previous_selection
                or pressed != previous_pressed
                or button_select
            ):
                if self._selected != previous_selection:
                    old_y = MENU_TOP_Y + previous_selection * MENU_ROW_SPACING
                    oled.fill_rect(
                        MENU_CURSOR_X,
                        old_y,
                        HEART_WIDTH,
                        HEART_HEIGHT,
                        PIXEL_OFF,
                    )

                new_y = MENU_TOP_Y + self._selected * MENU_ROW_SPACING
                oled.fill_rect(
                    MENU_CURSOR_X,
                    new_y,
                    HEART_WIDTH,
                    HEART_HEIGHT,
                    PIXEL_OFF,
                )
                cursor_frame = (
                    self._inverted_heart_frame
                    if pressed or button_select
                    else self._heart_frame
                )
                oled.blit(
                    cursor_frame,
                    MENU_CURSOR_X,
                    new_y,
                )
                oled.show()
                # Dispatch the selected activity when either select control is pressed.
                if (
                    (pressed and not previous_pressed or button_select)
                    and self._selected
                    in (
                        MEASURE_HR_INDEX,
                        BASIC_HRV_INDEX,
                        KUBIOS_INDEX,
                        HISTORY_INDEX,
                    )
                ):
                    self._rotation_accumulator = 0
                    outgoing = lambda x_offset: self.draw(
                        display,
                        x_offset,
                        cursor_frame,
                    )
                    if self._selected == MEASURE_HR_INDEX:
                        returning = self._measure_hr(display, outgoing)
                    elif self._selected == BASIC_HRV_INDEX:
                        returning = self._basic_hrv(display, outgoing)
                    elif self._selected == KUBIOS_INDEX:
                        returning = self._kubios(display, outgoing)
                    else:
                        returning = self._show_hrv_history(display, outgoing)
                    pressed = self._rot_switch.value() == 0
                    candidate = pressed
                    cursor_frame = (
                        self._inverted_heart_frame if pressed else self._heart_frame
                    )
                    candidate_since = time.ticks_ms()
                    display.slide_transition(
                        returning,
                        lambda x_offset: self.draw(
                            display,
                            x_offset,
                            cursor_frame,
                        ),
                        reverse=True,
                    )

            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
