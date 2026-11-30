from display import Display
from menu import Menu


def main():
    display = Display()
    menu = Menu()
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
    menu.run(
        display,
        lambda x_offset: display.draw_message(welcome_lines, x_offset),
    )


if __name__ == "__main__":
    main()
