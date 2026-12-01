import time

from display import Display
from kubios_mqtt import sync_device_time
from menu import Menu


def main():
    display = Display()
    display.show_message(["SYNCING TIME"])
    time_synced = False
    try:
        sync_device_time()
        time_synced = True
        display.show_message(["TIME SYNCED"])
    except (ImportError, OSError, RuntimeError, ValueError):
        display.show_message(["TIME UNSYNCED", "CHECK WI-FI/NTP"])
        time.sleep_ms(1500)

    menu = Menu(time_synced=time_synced)
    welcome_lines = [
        "Heart Rate",
        "Monitor",
        "Designed by",
        "Team Angry Birds",
        "PUSH ANY BUTTON",
        "TO START",
    ]

    display.show_logo()
    display.slide_transition(
        display.draw_logo,
        lambda x_offset: display.draw_message(welcome_lines, x_offset),
    )

    menu.wait_for_any_button()
    menu.select_patient(display)
    menu.run(
        display,
        lambda x_offset: display.draw_message(welcome_lines, x_offset),
    )


if __name__ == "__main__":
    main()
