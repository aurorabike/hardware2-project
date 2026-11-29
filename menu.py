import binary
import framebuf
import time
from machine import Pin, PWM
from hardware import Encoder
from display import Display
from lib.filefifo import Filefifo
from processing import HRData
from sampling import RawData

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
    HEARTBEAT_LED_MAX_DUTY,
    WAVEFORM_FILE,
    WAVEFORM_SAMPLES_PER_PIXEL,
    WAVEFORM_PAGE_SAMPLES,
    MENU_ITEMS,
    MEASURE_HR_INDEX,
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
        self._heartbeat_leds = tuple(
            PWM(Pin(pin)) for pin in HEARTBEAT_LED_PINS
        )
        for led in self._heartbeat_leds:
            led.freq(1000)
            led.duty_u16(0)
        self._heartbeat_led_index = -1
        self._heartbeat_led_started = None
        self._rotary_press_pending = False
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

        while (
            self._rot_switch.value() == 0
            or any(button.value() == 0 for button in self._buttons)
        ):
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        history_file = self._open_waveform_recording()
        raw_data = None
        recorded_samples = []
        self._heartbeat_led_index = -1
        self._heartbeat_led_started = None

        try:
            raw_data = RawData()
            hr_data = HRData()
            waveform = []
            sample_total = 0
            samples_in_point = 0
            last_display_update = time.ticks_ms()

            while True:
                while raw_data.has_data():
                    filtered_sample = hr_data.add_sample(raw_data.get())
                    if hr_data.valid_peak_detected:
                        self._flash_next_heartbeat_led(time.ticks_ms())
                    if hr_data.stable_bpm() is not None:
                        recorded_samples.append(str(filtered_sample))
                        if len(recorded_samples) >= SAMPLE_RATE:
                            history_file.write(
                                "\n".join(recorded_samples) + "\n"
                            )
                            recorded_samples = []

                    sample_total += filtered_sample
                    samples_in_point += 1
                    if samples_in_point >= WAVEFORM_SAMPLES_PER_PIXEL:
                        waveform.append(
                            sample_total // WAVEFORM_SAMPLES_PER_PIXEL
                        )
                        if len(waveform) > DISPLAY_WIDTH:
                            waveform.pop(0)
                        sample_total = 0
                        samples_in_point = 0

                if (
                    self._rot_switch.value() == 0
                    or any(button.value() == 0 for button in self._buttons)
                ):
                    return visible_frame

                now = time.ticks_ms()
                self._update_heartbeat_led(now)
                if (
                    len(waveform) > 1
                    and time.ticks_diff(now, last_display_update) >= 40
                ):
                    bpm = hr_data.stable_bpm()
                    if bpm is None:
                        self._turn_off_heartbeat_leds()
                        display.show_no_signal_prompt()
                        visible_frame = display.draw_no_signal_prompt
                    else:
                        sample_min = min(waveform)
                        sample_max = max(waveform)
                        if sample_min == sample_max:
                            self._turn_off_heartbeat_leds()
                        scale_mins = [sample_min] * len(waveform)
                        scale_maxs = [sample_max] * len(waveform)
                        visible_frame = (
                            lambda x_offset,
                            waveform=waveform,
                            scale_mins=scale_mins,
                            scale_maxs=scale_maxs,
                            bpm=bpm: display.draw_waveform(
                                waveform,
                                scale_mins,
                                scale_maxs,
                                bpm,
                                x_offset,
                            )
                        )
                        display.show_waveform(
                            waveform,
                            scale_mins,
                            scale_maxs,
                            bpm,
                        )
                    last_display_update = now

                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        finally:
            try:
                if raw_data is not None:
                    raw_data.stop()
            finally:
                try:
                    if recorded_samples:
                        history_file.write(
                            "\n".join(recorded_samples) + "\n"
                        )
                finally:
                    try:
                        self._turn_off_heartbeat_leds()
                    finally:
                        history_file.close()

    def _open_waveform_recording(self):
        try:
            return open(WAVEFORM_FILE, "w")
        except OSError:
            return open("/" + WAVEFORM_FILE, "w")

    def _flash_next_heartbeat_led(self, now):
        self._heartbeat_led_index = (
            self._heartbeat_led_index + 1
        ) % len(self._heartbeat_leds)
        for led in self._heartbeat_leds:
            led.duty_u16(0)
        self._heartbeat_led_started = now

    def _flash_waveform_peaks(self, peak_events, scroll_offset, now):
        while peak_events and peak_events[0] < scroll_offset:
            peak_events.pop(0)
            self._flash_next_heartbeat_led(now)

    def _update_heartbeat_led(self, now):
        if self._heartbeat_led_started is None:
            return

        elapsed = time.ticks_diff(now, self._heartbeat_led_started)
        if elapsed >= HEARTBEAT_LED_ON_MS:
            self._heartbeat_leds[self._heartbeat_led_index].duty_u16(0)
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
            led.duty_u16(0)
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

    def _show_history_message(self, display, lines, outgoing):
        draw_message = lambda x_offset: display.draw_message(
            lines,
            x_offset,
        )
        if outgoing is None:
            display.show_message(lines)
        else:
            display.slide_transition(outgoing, draw_message)
        return draw_message

    def _show_measure_hr(self, display, outgoing=None):
        outgoing_state = [outgoing]
        waveform_file = None
        try:
            try:
                waveform_file = Filefifo(
                    WAVEFORM_PAGE_SAMPLES,
                    name=WAVEFORM_FILE,
                    repeat=False,
                )
            except OSError:
                waveform_file = Filefifo(
                    WAVEFORM_PAGE_SAMPLES,
                    name="/" + WAVEFORM_FILE,
                    repeat=False,
                )
            state = self._read_waveform_scale(waveform_file)
            if state is None:
                draw_message = self._show_history_message(
                    display,
                    ["WAVEFORM DATA", "EMPTY"],
                    outgoing_state[0],
                )
                outgoing_state[0] = None
                self._wait_for_rotary_press()
                return draw_message

            page_offsets = [waveform_file.tell()]
            page_states = [state]
            page = 0
            samples, scale_mins, scale_maxs, state, sample_count = (
                self._read_waveform_page(waveform_file, state)
            )
            if not samples:
                draw_message = self._show_history_message(
                    display,
                    ["WAVEFORM DATA", "EMPTY"],
                    outgoing_state[0],
                )
                outgoing_state[0] = None
                self._wait_for_rotary_press()
                return draw_message

            return self._browse_waveform(
                display,
                waveform_file,
                page_offsets,
                page_states,
                page,
                state,
                sample_count,
                outgoing_state,
            )
        except (OSError, ValueError):
            draw_message = self._show_history_message(
                display,
                ["WAVEFORM FILE", "ERROR"],
                outgoing_state[0],
            )
            outgoing_state[0] = None
            self._wait_for_rotary_press()
            return draw_message
        finally:
            try:
                if waveform_file is not None:
                    waveform_file.close()
            finally:
                self._turn_off_heartbeat_leds()

    def _waveform_drawer(
        self, display, samples, scale_mins, scale_maxs, bpm
    ):
        return lambda x_offset: display.draw_waveform(
            samples,
            scale_mins,
            scale_maxs,
            bpm,
            x_offset,
        )

    def _next_waveform_sample(self, waveform_file):
        try:
            return waveform_file.get()
        except RuntimeError as error:
            if str(error) == "Out of data":
                return None
            raise

    def _read_waveform_scale(self, waveform_file, hr_data=None):
        scale_min = None
        scale_max = None
        for _ in range(SAMPLE_RATE):
            sample = self._next_waveform_sample(waveform_file)
            if sample is None:
                return None
            if hr_data is not None:
                hr_data.add_sample(sample)
            if scale_min is None or sample < scale_min:
                scale_min = sample
            if scale_max is None or sample > scale_max:
                scale_max = sample
        return (SAMPLE_RATE, scale_min, scale_max, None, None, 0)

    def _read_waveform_page(
        self, waveform_file, state, hr_data=None, peak_events=None
    ):
        (
            sample_index,
            scale_min,
            scale_max,
            block_min,
            block_max,
            block_count,
        ) = state
        samples = []
        scale_mins = []
        scale_maxs = []
        samples_read = 0

        for _ in range(DISPLAY_WIDTH):
            point_scale_min = scale_min
            point_scale_max = scale_max
            sample_total = 0

            for _ in range(WAVEFORM_SAMPLES_PER_PIXEL):
                sample = self._next_waveform_sample(waveform_file)
                if sample is None:
                    return (
                        samples,
                        scale_mins,
                        scale_maxs,
                        (
                            sample_index,
                            scale_min,
                            scale_max,
                            block_min,
                            block_max,
                            block_count,
                        ),
                        samples_read,
                    )

                if hr_data is not None:
                    hr_data.add_sample(sample)
                    if (
                        peak_events is not None
                        and hr_data.valid_peak_detected
                    ):
                        peak_events.append(
                            samples_read // WAVEFORM_SAMPLES_PER_PIXEL
                        )
                sample_total += sample
                samples_read += 1
                if block_min is None or sample < block_min:
                    block_min = sample
                if block_max is None or sample > block_max:
                    block_max = sample
                block_count += 1
                sample_index += 1

                if block_count == SAMPLE_RATE:
                    scale_min = block_min
                    scale_max = block_max
                    block_min = None
                    block_max = None
                    block_count = 0

            samples.append(sample_total // WAVEFORM_SAMPLES_PER_PIXEL)
            scale_mins.append(point_scale_min)
            scale_maxs.append(point_scale_max)

        state = (
            sample_index,
            scale_min,
            scale_max,
            block_min,
            block_max,
            block_count,
        )
        return samples, scale_mins, scale_maxs, state, samples_read

    def _browse_waveform(
        self,
        display,
        waveform_file,
        page_offsets,
        page_states,
        page,
        state,
        sample_count,
        outgoing_state,
    ):
        while self._rot_switch.value() == 0:
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        hr_data = HRData()
        waveform_file.seek(0)
        self._read_waveform_scale(waveform_file, hr_data)
        waveform_file.seek(page_offsets[page])
        current_peak_events = []
        (
            current_samples,
            current_scale_mins,
            current_scale_maxs,
            state,
            sample_count,
        ) = self._read_waveform_page(
            waveform_file,
            page_states[page],
            hr_data,
            current_peak_events,
        )
        current_bpm = hr_data.stable_bpm()
        bpm_label = current_bpm if current_bpm is not None else "--"
        visible_frame = self._waveform_drawer(
            display,
            current_samples,
            current_scale_mins,
            current_scale_maxs,
            bpm_label,
        )
        if outgoing_state[0] is None:
            display.show_waveform(
                current_samples,
                current_scale_mins,
                current_scale_maxs,
                bpm_label,
            )
        else:
            display.slide_transition(
                outgoing_state[0],
                lambda x_offset: display.draw_waveform(
                    current_samples,
                    current_scale_mins,
                    current_scale_maxs,
                    bpm_label,
                    x_offset,
                ),
            )
            outgoing_state[0] = None

        next_samples = []
        next_scale_mins = []
        next_scale_maxs = []
        next_peak_events = []
        scroll_offset = 1
        candidate = False
        pressed = False
        candidate_since = time.ticks_ms()
        next_update = time.ticks_ms()

        while True:
            now = time.ticks_ms()
            self._update_heartbeat_led(now)
            if time.ticks_diff(now, next_update) >= 40:
                self._flash_waveform_peaks(
                    current_peak_events,
                    scroll_offset,
                    now,
                )
                self._flash_waveform_peaks(
                    next_peak_events,
                    scroll_offset,
                    now,
                )
                if scroll_offset >= DISPLAY_WIDTH:
                    if not next_samples:
                        break
                    current_samples = next_samples
                    current_scale_mins = next_scale_mins
                    current_scale_maxs = next_scale_maxs
                    state = next_state
                    sample_count = next_sample_count
                    current_bpm = next_bpm
                    bpm_label = (
                        current_bpm
                        if current_bpm is not None
                        else "--"
                    )
                    next_samples = []
                    next_scale_mins = []
                    next_scale_maxs = []
                    next_peak_events = []
                    current_peak_events = []
                    scroll_offset = 1
                    visible_frame = self._waveform_drawer(
                        display,
                        current_samples,
                        current_scale_mins,
                        current_scale_maxs,
                        bpm_label,
                    )
                    display.show_waveform(
                        current_samples,
                        current_scale_mins,
                        current_scale_maxs,
                        bpm_label,
                    )
                else:
                    if not next_samples and sample_count == WAVEFORM_PAGE_SAMPLES:
                        page_offset = waveform_file.tell()
                        loaded_peak_events = []
                        (
                            loaded_samples,
                            loaded_scale_mins,
                            loaded_scale_maxs,
                            loaded_state,
                            loaded_sample_count,
                        ) = self._read_waveform_page(
                            waveform_file,
                            state,
                            hr_data,
                            loaded_peak_events,
                        )
                        if loaded_samples:
                            next_samples = loaded_samples
                            next_scale_mins = loaded_scale_mins
                            next_scale_maxs = loaded_scale_maxs
                            next_peak_events = loaded_peak_events
                            next_state = loaded_state
                            next_sample_count = loaded_sample_count
                            next_bpm = hr_data.stable_bpm()

                    if next_samples:
                        samples = (
                            current_samples[scroll_offset:]
                            + next_samples[:scroll_offset]
                        )
                        scale_mins = (
                            current_scale_mins[scroll_offset:]
                            + next_scale_mins[:scroll_offset]
                        )
                        scale_maxs = (
                            current_scale_maxs[scroll_offset:]
                            + next_scale_maxs[:scroll_offset]
                        )
                        bpm_label = (
                            current_bpm
                            if current_bpm is not None
                            else "--"
                        )
                        visible_frame = self._waveform_drawer(
                            display,
                            samples,
                            scale_mins,
                            scale_maxs,
                            bpm_label,
                        )
                        display.show_waveform(
                            samples,
                            scale_mins,
                            scale_maxs,
                            bpm_label,
                        )
                    else:
                        bpm_label = (
                            current_bpm
                            if current_bpm is not None
                            else "--"
                        )
                        visible_frame = self._waveform_drawer(
                            display,
                            current_samples,
                            current_scale_mins,
                            current_scale_maxs,
                            bpm_label,
                        )
                        display.show_waveform(
                            current_samples,
                            current_scale_mins,
                            current_scale_maxs,
                            bpm_label,
                        )
                    scroll_offset += 1
                next_update = now

            raw_pressed = self._rot_switch.value() == 0
            now = time.ticks_ms()
            if any(button.value() == 0 for button in self._buttons):
                return visible_frame

            if raw_pressed != candidate:
                candidate = raw_pressed
                candidate_since = now
            elif (
                candidate != pressed
                and time.ticks_diff(now, candidate_since) >= DEBOUNCE_MS
            ):
                pressed = candidate
                if pressed:
                    return visible_frame

            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

        return visible_frame

    def _rotary_press_handler(self, pin):
        if pin.value() == 0:
            self._rotary_press_pending = True

    def wait_for_any_button(self):
        buttons = self._buttons + (self._rot_switch,)
        while True:
            if any(button.value() == 0 for button in buttons):
                pressed_since = time.ticks_ms()
                while (
                    any(button.value() == 0 for button in buttons)
                    and time.ticks_diff(time.ticks_ms(), pressed_since)
                    < DEBOUNCE_MS
                ):
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                if any(button.value() == 0 for button in buttons):
                    while any(button.value() == 0 for button in buttons):
                        time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                    return
            time.sleep_ms(INPUT_POLL_INTERVAL_MS)

    def _wait_for_rotary_press(self):
        self._rotary_press_pending = False
        self._rot_switch.irq(
            handler=self._rotary_press_handler,
            trigger=Pin.IRQ_FALLING,
            hard=True,
        )

        try:
            while True:
                while not self._rotary_press_pending:
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)

                pressed_since = time.ticks_ms()
                while time.ticks_diff(time.ticks_ms(), pressed_since) < DEBOUNCE_MS:
                    if self._rot_switch.value() != 0:
                        break
                    time.sleep_ms(INPUT_POLL_INTERVAL_MS)
                else:
                    return

                self._rotary_press_pending = False
                time.sleep_ms(INPUT_POLL_INTERVAL_MS)
        finally:
            self._rot_switch.irq(handler=None)

    def run(self, display, outgoing=None):
        oled = display._oled
        pressed = self._rot_switch.value() == 0
        cursor_frame = (
            self._inverted_heart_frame
            if pressed
            else self._heart_frame
        )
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
                #When history is selected, show the waveform
                if (
                    pressed
                    and not previous_pressed
                    and self._selected in (MEASURE_HR_INDEX, HISTORY_INDEX)
                ):
                    self._rotation_accumulator = 0
                    outgoing = lambda x_offset: self.draw(
                        display,
                        x_offset,
                        cursor_frame,
                    )
                    if self._selected == MEASURE_HR_INDEX:
                        returning = self._measure_hr(display, outgoing)
                    else:
                        returning = self._show_measure_hr(display, outgoing)
                    pressed = self._rot_switch.value() == 0
                    candidate = pressed
                    cursor_frame = (
                        self._inverted_heart_frame
                        if pressed
                        else self._heart_frame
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