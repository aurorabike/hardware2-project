from time import sleep
from display import Display
from menu import Menu


def main():
    display = Display()
    menu = Menu()

    display.show_logo() # Display the Angry Bird animation
    display.show_message([ #Show the welcome message
        "Heart Rate",
        "Monitor",
        "Designed by",
        "Angry Bird Team",
        "Press any",
        "button to start",
    ])

    sleep(3)
    display.clear()
    menu.run(display)


if __name__ == "__main__":
    main()
