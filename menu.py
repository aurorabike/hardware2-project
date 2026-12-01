import binary
import framebuf
import time
from machine import Pin, PWM
from hardware import Encoder
from processing import HRData
from sampling import RawData
from storage import clear_hrv_history, load_hrv_history, save_hrv_record
from kubios_mqtt import (
    _find_json_value,
    helsinki_timestamp,
    request_kubios_analysis,
    save_measurement_to_database,
    sync_device_time,
    unix_timestamp,
)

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
    PIXEL_ON,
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
    HEARTBEAT_LED_PWM_FREQUENCY_HZ,
    HEARTBEAT_LED_ON_MS,
    HEARTBEAT_LED_OFF_DUTY,
    HEARTBEAT_LED_MAX_DUTY,
    HRV_CAPTURE_SECONDS,
    LIVE_DISPLAY_REFRESH_MS,
    LIVE_WAVEFORM_SAMPLES_PER_PIXEL,
    LIVE_WAVEFORM_WARMUP_DIVISOR,
    MIN_LIVE_WAVEFORM_POINTS,
    NO_HEARTBEAT_LED_INDEX,
    NO_COUNTDOWN_DISPLAYED,
    HISTORY_CLEAR_MESSAGE_MS,
    HISTORY_VISIBLE_ITEMS,
    HISTORY_LABEL_MAX_CHARS,
    PATIENT_SELECTION_CONFIRM_MS,
    MAX_DISPLAY_ERROR_CHARS,
    MIN_TIMESTAMP_DETAIL_LENGTH,
    BUTTON_DOWN_INDEX,
    BUTTON_BACK_INDEX,
    BUTTON_UP_INDEX,
    MENU_ITEMS,
    MEASURE_HR_INDEX,
    BASIC_HRV_INDEX,
    KUBIOS_INDEX,
    HISTORY_INDEX,
    PATIENT_NAMES,
)


class Menu:
    def __init__(self, time_synced=False):
        self._encoder = Encoder(ROT_A_PIN, ROT_B_PIN)
        self._rot_switch = Pin(ROT_SWITCH_PIN, Pin.IN, Pin.PULL_UP)
        self._buttons = (
            Pin(SW0_PIN, Pin.IN, Pin.PULL_UP),
            Pin(SW1_PIN, Pin.IN, Pin.PULL_UP),
            Pin(SW2_PIN, Pin.IN, Pin.PULL_UP),
        )
        self._heartbeat_leds = tuple(PWM(Pin(pin)) for pin in HEARTBEAT_LED_PINS)
        for led in self._heartbeat_leds:
            led.freq(HEARTBEAT_LED_PWM_FREQUENCY_HZ)
            led.duty_u16(HEARTBEAT_LED_OFF_DUTY)
        self._heartbeat_led_index = NO_HEARTBEAT_LED_INDEX
        self._heartbeat_led_started = None
        self._selected = MEASURE_HR_INDEX
        self._patient_name = PATIENT_NAMES[0]
        self._time_synced = time_synced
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
            display.slide_transition(outgoing, visible_frame)
        while (
            self._rot_switch.value() == 0
            or self._buttons[BUTTON_BACK_INDEX].value() == 0
        ):
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        raw_data = None
        self._heartbeat_led_index = NO_HEARTBEAT_LED_INDEX
        self._heartbeat_led_started = None

        try:
            raw_data = RawData()
            return self._run_live_hr_measurement(
                display,
                raw_data,
                visible_frame,
            )
        finally:
            try:
                if raw_data is not None:
                    raw_data.stop()
            finally:
                self._turn_off_heartbeat_leds()

    def _run_live_hr_measurement(self, display, raw_data, visible_frame):
        hr_data = HRData()
        waveform = []
        sample_total = 0
        samples_in_point = 0
        last_display_update = time.ticks_ms()
        signal_was_present = False
        while True:
            sample_total, samples_in_point = self._collect_live_samples(
                raw_data,
                hr_data,
                waveform,
                sample_total,
                samples_in_point,
            )
            if self._network_cancel_requested():
                return visible_frame

            (
                waveform,
                last_display_update,
                signal_was_present,
                visible_frame,
            ) = self._refresh_live_waveform(
                display,
                hr_data,
                waveform,
                last_display_update,
                signal_was_present,
                visible_frame,
            )
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _collect_live_samples(
        self,
        raw_data,
        hr_data,
        waveform,
        sample_total,
        samples_in_point,
    ):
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
        return sample_total, samples_in_point

    def _refresh_live_waveform(
        self,
        display,
        hr_data,
        waveform,
        last_display_update,
        signal_was_present,
        visible_frame,
    ):
        now = time.ticks_ms()
        self._update_heartbeat_led(now)
        if (
            len(waveform) < MIN_LIVE_WAVEFORM_POINTS
            or time.ticks_diff(now, last_display_update) < LIVE_DISPLAY_REFRESH_MS
        ):
            return waveform, last_display_update, signal_was_present, visible_frame

        bpm = hr_data.bpm()
        signal_present = hr_data.has_recent_peak()
        if signal_present and not signal_was_present:
            waveform = waveform[
                -(DISPLAY_WIDTH // LIVE_WAVEFORM_WARMUP_DIVISOR) :
            ]
        if not signal_present:
            self._turn_off_heartbeat_leds()

        sample_min = min(waveform)
        sample_max = max(waveform)
        if sample_min == sample_max:
            self._turn_off_heartbeat_leds()
        scale_mins = [sample_min] * len(waveform)
        scale_maxs = [sample_max] * len(waveform)
        label = None if signal_present else "PLACE FINGER"
        visible_frame = lambda x_offset: display.draw_waveform(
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
        return waveform, now, signal_present, visible_frame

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
                        oled.pixel(pixel_x, pixel_y, PIXEL_ON)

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
        while (
            self._rot_switch.value() == 0
            or self._buttons[BUTTON_BACK_INDEX].value() == 0
        ):
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        raw_data = None
        hr_data = HRData()
        self._heartbeat_led_index = NO_HEARTBEAT_LED_INDEX
        self._heartbeat_led_started = None
        try:
            raw_data = RawData()
            hr_data = self._collect_hrv_samples(
                display,
                raw_data,
                hr_data,
                capture_samples,
            )
            if hr_data is None:
                return None
        finally:
            try:
                if raw_data is not None:
                    raw_data.stop()
            finally:
                self._turn_off_heartbeat_leds()

        return self._build_hrv_record(hr_data)

    def _collect_hrv_samples(self, display, raw_data, hr_data, capture_samples):
        sample_count = 0
        last_countdown = NO_COUNTDOWN_DISPLAYED
        capturing = False
        while sample_count < capture_samples:
            if self._network_cancel_requested():
                return None

            while raw_data.has_data() and sample_count < capture_samples:
                if self._network_cancel_requested():
                    return None
                hr_data.add_sample(raw_data.get())
                if hr_data.valid_peak_detected:
                    self._flash_next_heartbeat_led(time.ticks_ms())
                if hr_data.bpm() is None:
                    if capturing:
                        hr_data = HRData()
                        sample_count = 0
                        last_countdown = NO_COUNTDOWN_DISPLAYED
                        capturing = False
                        display.show_no_signal_prompt()
                    continue

                if not capturing:
                    capturing = True
                    last_countdown = NO_COUNTDOWN_DISPLAYED
                    display.show_message(
                        ["MEASURING HRV", str(HRV_CAPTURE_SECONDS) + " SECONDS"]
                    )
                sample_count += 1

            self._update_heartbeat_led(time.ticks_ms())
            if capturing:
                remaining = max(
                    0,
                    HRV_CAPTURE_SECONDS - sample_count // SAMPLE_RATE,
                )
                if remaining != last_countdown:
                    display.show_message(
                        ["MEASURING HRV", str(remaining) + " SECONDS"]
                    )
                    last_countdown = remaining
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        return hr_data

    def _build_hrv_record(self, hr_data):
        results = hr_data.hrv_results()
        timestamp = self._local_timestamp()
        timestamp_epoch = unix_timestamp()
        record = results or {
            "MEAN_HR": None,
            "MEAN_PPI": None,
            "RMSSD": None,
            "SDNN": None,
        }
        record["timestamp"] = timestamp
        record["timestamp_epoch"] = timestamp_epoch
        record["status"] = "OK" if results is not None else "INSUFFICIENT_BEATS"
        record["PPIS"] = hr_data.ppi_intervals()
        record["PATIENT_NAME"] = self._patient_name
        return record

    def _basic_hrv(self, display, outgoing=None):
        if not self._ensure_time_synced(display):
            return lambda x_offset: display.draw_message(
                ["NTP SYNC REQUIRED"],
                x_offset,
            )

        record = self._capture_hrv_record(display, outgoing)
        if record is None:
            lines = ["HRV CANCELLED"]
            display.show_message(lines)
            return lambda x_offset: display.draw_message(lines, x_offset)

        if record["status"] != "OK":
            return self._show_invalid_hrv_record(display, record)

        try:
            cancelled = self._upload_basic_hrv(record)
            save_hrv_record(record)
        except (OSError, ValueError, TypeError):
            lines = ["HISTORY SAVE", "ERROR"]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        return self._show_basic_hrv_results(display, record, cancelled)

    def _show_invalid_hrv_record(self, display, record):
        try:
            save_hrv_record(record)
        except (OSError, ValueError, TypeError):
            lines = ["HISTORY SAVE", "ERROR"]
        else:
            lines = ["NO VALID BEATS", "HISTORY SAVED"]
        display.show_message(lines)
        self._wait_for_return_input(wait_for_release=True)
        return lambda x_offset: display.draw_message(lines, x_offset)

    def _upload_basic_hrv(self, record):
        try:
            save_measurement_to_database(
                record,
                {},
                self._patient_name,
                should_cancel=self._network_cancel_requested,
            )
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            cancelled = (
                "cancelled" in str(error).lower()
                or self._network_cancel_requested()
            )
            record["DATABASE_STATUS"] = "CANCELLED" if cancelled else "ERROR"
            record["DATABASE_ERROR"] = str(error)
            return cancelled

        record["DATABASE_STATUS"] = "SAVED"
        return False

    def _show_basic_hrv_results(self, display, record, cancelled):
        timestamp = record["timestamp"]
        display_timestamp = (
            timestamp[5:10] + " " + timestamp[11:19] if timestamp else None
        )
        result_status = (
            "MQTT CANCELLED"
            if cancelled
            else (
                "MQTT ERROR"
                if record["DATABASE_STATUS"] == "ERROR"
                else "MQTT SAVED"
            )
        )
        display.show_results(
            record["MEAN_HR"],
            record["MEAN_PPI"],
            record["RMSSD"],
            record["SDNN"],
            timestamp=display_timestamp,
            status=result_status,
        )
        visible_frame = lambda x_offset: display.draw_message(
            [
                "HRV RESULTS",
                "HR " + str(record["MEAN_HR"]) + " PPI " + str(record["MEAN_PPI"]),
                "RMSSD " + str(record["RMSSD"]),
                "SDNN " + str(record["SDNN"]),
                result_status,
            ],
            x_offset,
        )
        if not cancelled:
            self._wait_for_return_input(wait_for_release=True)
        return visible_frame

    def _kubios(self, display, outgoing=None):
        if not self._ensure_time_synced(display):
            return lambda x_offset: display.draw_message(
                ["NTP SYNC REQUIRED"],
                x_offset,
            )

        record = self._capture_hrv_record(display, outgoing)
        if record is None:
            lines = ["KUBIOS CANCELLED"]
            display.show_message(lines)
            return lambda x_offset: display.draw_message(lines, x_offset)

        if record["status"] != "OK":
            return self._show_invalid_hrv_record(display, record)

        display.show_message(["SENDING TO", "KUBIOS"])
        try:
            response = request_kubios_analysis(
                record,
                should_cancel=self._network_cancel_requested,
            )
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            cancelled = (
                "cancelled" in str(error).lower()
                or self._network_cancel_requested()
            )
            return self._show_upload_error(
                display,
                record,
                "KUBIOS",
                error,
                cancelled,
            )

        return self._save_kubios_analysis(display, record, response)

    def _save_kubios_analysis(self, display, record, response):
        record["KUBIOS_RESULT"] = response
        try:
            save_measurement_to_database(
                record,
                response,
                self._patient_name,
                should_cancel=self._network_cancel_requested,
            )
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            cancelled = (
                "cancelled" in str(error).lower()
                or self._network_cancel_requested()
            )
            return self._show_upload_error(
                display,
                record,
                "DATABASE",
                error,
                cancelled,
            )

        record["status"] = "KUBIOS_OK"
        record["DATABASE_STATUS"] = "SAVED"
        return self._show_kubios_success(display, record)

    def _show_kubios_success(self, display, record):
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

    def _show_upload_error(self, display, record, operation, error, cancelled):
        record["status"] = (
            operation + "_CANCELLED" if cancelled else operation + "_ERROR"
        )
        record[operation + "_ERROR"] = str(error)
        try:
            save_hrv_record(record)
        except (OSError, ValueError, TypeError):
            lines = [operation + " / SAVE", "ERROR"]
        else:
            if cancelled:
                lines = [operation + " CANCELLED", "LOCAL SAVED"]
            else:
                lines = [
                    operation + " ERROR",
                    str(error)[:MAX_DISPLAY_ERROR_CHARS],
                    "LOCAL SAVED",
                ]

        display.show_message(lines)
        if not cancelled:
            self._wait_for_return_input(wait_for_release=True)
        return lambda x_offset: display.draw_message(lines, x_offset)

    def _local_timestamp(self):
        return helsinki_timestamp()

    def _ensure_time_synced(self, display):
        if self._time_synced:
            return True

        try:
            sync_device_time()
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            lines = [
                "NTP SYNC FAILED",
                str(error)[:MAX_DISPLAY_ERROR_CHARS],
            ]
            display.show_message(lines)
            self._wait_for_return_input(wait_for_release=True)
            return False

        self._time_synced = True
        return True

    def _network_cancel_requested(self):
        return (
            self._buttons[BUTTON_BACK_INDEX].value() == 0
            or self._rot_switch.value() == 0
        )

    def _clear_history(self, display):
        try:
            clear_hrv_history(self._patient_name)
            lines = ["HISTORY CLEARED"]
        except OSError:
            lines = ["CLEAR FAILED", "CHECK STORAGE"]
        display.show_message(lines)
        time.sleep_ms(HISTORY_CLEAR_MESSAGE_MS)
        return lambda x_offset: display.draw_message(lines, x_offset)

    def _history_detail_lines(self, record):
        mean_hr, mean_ppi, rmssd, sdnn, sns, pns = self._history_metric_values(
            record
        )
        return [
            self._history_timestamp_text(record["timestamp"]),
            "MEAN HR: " + self._format_history_value(mean_hr),
            "MEAN PPI: " + self._format_history_value(mean_ppi),
            "RMSSD: " + self._format_history_value(rmssd),
            "SDNN: " + self._format_history_value(sdnn),
            "SNS: " + self._format_history_value(sns, "N/A"),
            "PNS: " + self._format_history_value(pns, "N/A"),
        ]

    def _history_timestamp_text(self, timestamp):
        if not timestamp:
            return "TIME UNSYNCED"
        if (
            len(timestamp) >= MIN_TIMESTAMP_DETAIL_LENGTH
            and timestamp[4] == "-"
        ):
            return (
                timestamp[8:10]
                + "."
                + timestamp[5:7]
                + "."
                + timestamp[:4]
                + " "
                + timestamp[11:MIN_TIMESTAMP_DETAIL_LENGTH]
            )
        return timestamp[:MIN_TIMESTAMP_DETAIL_LENGTH]

    def _history_metric_values(self, record):
        result = record.get("KUBIOS_RESULT")
        if result is None:
            return (
                record["MEAN_HR"],
                record["MEAN_PPI"],
                record["RMSSD"],
                record["SDNN"],
                record.get("SNS"),
                record.get("PNS"),
            )

        mean_hr = _find_json_value(
            result,
            ("meanhr", "meanheartrate", "meanhrbpm", "heartrate", "hr"),
        )
        mean_ppi = _find_json_value(
            result,
            ("meanppi", "meanppims", "meanpulseinterval", "meanrr", "meanrrms"),
        )
        rmssd = _find_json_value(result, ("rmssd",))
        sdnn = _find_json_value(result, ("sdnn",))
        sns = _find_json_value(result, ("sns", "snsindex"))
        pns = _find_json_value(result, ("pns", "pnsindex"))
        return (
            record["MEAN_HR"] if mean_hr is None else mean_hr,
            record["MEAN_PPI"] if mean_ppi is None else mean_ppi,
            record["RMSSD"] if rmssd is None else rmssd,
            record["SDNN"] if sdnn is None else sdnn,
            sns,
            pns,
        )

    def _format_history_value(self, value, missing="--"):
        return missing if value is None else str(value)

    def _draw_history_list_frame(self, display, records, selected, x_offset=0):
        total_items = len(records) + HISTORY_ACTION_COUNT
        if not records:
            labels = ["CLEAR HISTORY"]
            first_item = 0
            row_offset = HISTORY_HEADER_ROWS
        else:
            first_item = self._history_first_visible_item(selected, total_items)
            last_item = min(
                first_item + HISTORY_VISIBLE_ITEMS,
                total_items,
            )
            labels = [
                self._history_item_label(index, len(records))
                for index in range(first_item, last_item)
            ]
            row_offset = 0

        oled = display._oled
        oled.fill(PIXEL_OFF)
        if not records:
            self._draw_text(
                oled,
                "NO MEASUREMENTS",
                MENU_TEXT_X + x_offset,
                MENU_TOP_Y,
            )
        for row, label in enumerate(labels):
            y = MENU_TOP_Y + (row + row_offset) * MENU_ROW_SPACING
            self._draw_text(oled, label, MENU_TEXT_X + x_offset, y)

        selected_row = selected - first_item + row_offset
        cursor_y = MENU_TOP_Y + selected_row * MENU_ROW_SPACING
        oled.blit(self._heart_frame, MENU_CURSOR_X + x_offset, cursor_y)

    def _history_first_visible_item(self, selected, total_items):
        last_start = max(total_items - HISTORY_VISIBLE_ITEMS, 0)
        return max(
            0,
            min(
                selected - HISTORY_VISIBLE_ITEMS + 1,
                last_start,
            ),
        )

    def _history_item_label(self, item_index, record_count):
        if item_index == record_count:
            return "CLEAR HISTORY"
        label = "MEASUREMENT " + str(item_index + 1)
        if len(label) > HISTORY_LABEL_MAX_CHARS:
            return "MEASURE " + str(item_index + 1)
        return label

    def _show_hrv_history(self, display, outgoing=None):
        try:
            records = load_hrv_history(self._patient_name)
        except (OSError, ValueError):
            lines = ["HRV HISTORY", "FILE ERROR"]
            display.show_message(lines, slide_in=outgoing is not None)
            self._wait_for_return_input(wait_for_release=True)
            return lambda x_offset: display.draw_message(lines, x_offset)

        return self._browse_hrv_records(display, records, outgoing)

    def _browse_hrv_records(self, display, records, outgoing=None):
        total_items = len(records) + HISTORY_ACTION_COUNT
        selected = 0
        visible_frame = lambda x_offset: self._draw_history_list_frame(
            display,
            records,
            selected,
            x_offset,
        )
        self._begin_history_browse(display, outgoing, visible_frame)

        pressed = False
        candidate = False
        candidate_since = time.ticks_ms()
        while True:
            if self._history_back_requested():
                return visible_frame

            selected = self._advance_history_selection(
                display,
                selected,
                total_items,
                visible_frame,
            )

            (
                pressed,
                candidate,
                candidate_since,
                previous_pressed,
            ) = self._update_rotary_select_state(
                pressed,
                candidate,
                candidate_since,
            )
            if pressed and not previous_pressed:
                if selected == len(records):
                    return self._clear_history(display)
                detail_frame = self._show_history_measurement(
                    display,
                    records[selected],
                )
                if self._wait_for_return_input(wait_for_release=True):
                    return detail_frame
                visible_frame(0)
                display._oled.show()
                pressed = False
                candidate = False
                candidate_since = time.ticks_ms()
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _history_back_requested(self):
        return (
            self._buttons[BUTTON_BACK_INDEX].value() == 0
            and self._wait_for_return_input()
        )

    def _begin_history_browse(self, display, outgoing, visible_frame):
        visible_frame(0)
        display._oled.show()
        if outgoing is not None:
            display.slide_transition(outgoing, visible_frame)
        while self._rot_switch.value() == 0:
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _advance_history_selection(
        self,
        display,
        selected,
        total_items,
        visible_frame,
    ):
        previous_selection = selected
        while self._encoder.has_data():
            direction = self._encoder.get()
            selected = max(0, min(total_items - 1, selected + direction))
        if selected != previous_selection:
            visible_frame(0)
            display._oled.show()
        return selected

    def _show_history_measurement(self, display, record):
        lines = self._history_detail_lines(record)
        display.show_message(lines, align_left=True)
        return lambda x_offset: display.draw_message(
            lines,
            x_offset,
            align_left=True,
        )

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

    def select_patient(self, display, allow_back=False):
        if not PATIENT_NAMES:
            raise RuntimeError("Configure at least one patient in config.py")

        selected = 0
        self._rotation_accumulator = 0

        self._draw_patient_selection(display, selected)
        while True:
            selected, changed = self._consume_encoder_rotation(
                selected,
                len(PATIENT_NAMES),
            )

            if self._consume_button_press(self._buttons[BUTTON_UP_INDEX]):
                selected = (selected - 1) % len(PATIENT_NAMES)
                changed = True
            elif self._consume_button_press(self._buttons[BUTTON_DOWN_INDEX]):
                selected = (selected + 1) % len(PATIENT_NAMES)
                changed = True

            if self._consume_button_press(self._buttons[BUTTON_BACK_INDEX]):
                if allow_back:
                    return None
            elif self._consume_button_press(self._rot_switch):
                self._patient_name = PATIENT_NAMES[selected]
                display.show_message(["USER SELECTED", self._patient_name])
                time.sleep_ms(PATIENT_SELECTION_CONFIRM_MS)
                return self._patient_name

            if changed:
                self._draw_patient_selection(display, selected)
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _draw_patient_selection(self, display, selected):
        oled = display._oled
        oled.fill(PIXEL_OFF)
        for index, patient_name in enumerate(PATIENT_NAMES):
            y = MENU_TOP_Y + index * MENU_ROW_SPACING
            self._draw_text(oled, patient_name.upper(), MENU_TEXT_X, y)
        oled.blit(
            self._heart_frame,
            MENU_CURSOR_X,
            MENU_TOP_Y + selected * MENU_ROW_SPACING,
        )
        oled.show()

    def _wait_for_return_input(self, wait_for_release=False):
        if wait_for_release:
            while (
                self._rot_switch.value() == 0
                or self._buttons[BUTTON_BACK_INDEX].value() == 0
            ):
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        while True:
            if self._buttons[BUTTON_BACK_INDEX].value() == 0:
                button = self._buttons[BUTTON_BACK_INDEX]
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

    def _advance_main_selection(self):
        previous_selection = self._selected
        self._selected, _ = self._consume_encoder_rotation(
            self._selected,
            len(MENU_ITEMS),
        )
        return previous_selection

    def _consume_encoder_rotation(self, selected, item_count):
        changed = False
        while self._encoder.has_data():
            self._rotation_accumulator += self._encoder.get()
            if self._rotation_accumulator >= ENCODER_STEPS_PER_MENU_ITEM:
                selected = (selected + 1) % item_count
                self._rotation_accumulator = 0
                changed = True
            elif self._rotation_accumulator <= -ENCODER_STEPS_PER_MENU_ITEM:
                selected = (selected - 1) % item_count
                self._rotation_accumulator = 0
                changed = True
        return selected, changed

    def _advance_main_button_selection(self):
        if self._consume_button_press(self._buttons[BUTTON_UP_INDEX]):
            self._selected = (self._selected - 1) % len(MENU_ITEMS)
            self._rotation_accumulator = 0
        elif self._consume_button_press(self._buttons[BUTTON_DOWN_INDEX]):
            self._selected = (self._selected + 1) % len(MENU_ITEMS)
            self._rotation_accumulator = 0

    def _draw_main_cursor(self, display, pressed, previous_selection):
        oled = display._oled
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
            self._inverted_heart_frame if pressed else self._heart_frame
        )
        oled.blit(cursor_frame, MENU_CURSOR_X, new_y)
        oled.show()
        return cursor_frame

    def _return_to_main_menu(self, display):
        self.select_patient(display, allow_back=True)
        oled = display._oled
        oled.fill(PIXEL_OFF)
        self.draw(display, 0, self._heart_frame)
        oled.show()

    def _activate_menu_item(self, display, cursor_frame):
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

        while self._buttons[BUTTON_BACK_INDEX].value() == 0:
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        pressed = self._rot_switch.value() == 0
        cursor_frame = (
            self._inverted_heart_frame if pressed else self._heart_frame
        )
        display.slide_transition(
            returning,
            lambda x_offset: self.draw(display, x_offset, cursor_frame),
            reverse=True,
        )
        return pressed, cursor_frame, time.ticks_ms()

    def _update_rotary_select_state(self, pressed, candidate, candidate_since):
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
        return pressed, candidate, candidate_since, previous_pressed

    def _should_activate_menu_item(self, pressed, previous_pressed):
        return (
            pressed
            and not previous_pressed
            and self._selected
            in (
                MEASURE_HR_INDEX,
                BASIC_HRV_INDEX,
                KUBIOS_INDEX,
                HISTORY_INDEX,
            )
        )

    def run(self, display, outgoing=None):
        pressed = self._rot_switch.value() == 0
        cursor_frame = self._inverted_heart_frame if pressed else self._heart_frame
        display.slide_transition(
            outgoing,
            lambda x_offset: self.draw(display, x_offset, cursor_frame),
        )

        candidate = pressed
        candidate_since = time.ticks_ms()

        while True:
            previous_selection = self._advance_main_selection()

            (
                pressed,
                candidate,
                candidate_since,
                previous_pressed,
            ) = self._update_rotary_select_state(
                pressed,
                candidate,
                candidate_since,
            )

            self._advance_main_button_selection()
            if self._consume_button_press(self._buttons[BUTTON_BACK_INDEX]):
                self._return_to_main_menu(display)
                pressed = False
                candidate = False
                candidate_since = time.ticks_ms()
                continue

            if (
                self._selected != previous_selection
                or pressed != previous_pressed
            ):
                cursor_frame = self._draw_main_cursor(
                    display,
                    pressed,
                    previous_selection,
                )
                if self._should_activate_menu_item(pressed, previous_pressed):
                    self._rotation_accumulator = 0
                    pressed, cursor_frame, candidate_since = (
                        self._activate_menu_item(display, cursor_frame)
                    )
                    candidate = pressed

            time.sleep_ms(INPUT_POLL_INTERVAL_MS)
