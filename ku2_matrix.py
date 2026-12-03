import curses
import os
import random
import subprocess
import time

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ@#$%&*+-"

# Actual Cyrillic pixel font
FONT = {
    "К": [
        "##   ##",
        "##  ## ",
        "## ##  ",
        "####   ",
        "## ##  ",
        "##  ## ",
        "##   ##",
    ],
    "У": [
        "##   ##",
        "##   ##",
        " ## ## ",
        "  ###  ",
        "   ##  ",
        "  ##   ",
        " ##    ",
    ],
    "-": [
        "       ",
        "       ",
        "       ",
        " ####  ",
        "       ",
        "       ",
        "       ",
    ],
    "2": [
        " ##### ",
        "##   ##",
        "     ##",
        "   ### ",
        "  ##   ",
        " ##    ",
        "#######",
    ],
}

SCALE = 3
TRAIL = 20
DENSITY = 0.95


def set_scrollbar(visible: bool):
    """Automatically toggles the terminal scrollbar on/off (Kali QTerminal & GNOME)."""
    # 1. Kali Linux QTerminal (~/.config/qterminal.org/qterminal.ini)
    qterm_ini = os.path.expanduser("~/.config/qterminal.org/qterminal.ini")
    if os.path.exists(qterm_ini):
        try:
            with open(qterm_ini, "r", encoding="utf-8") as f:
                content = f.read()
            old_val = "ScrollbarPosition=0" if visible else "ScrollbarPosition=2"
            new_val = "ScrollbarPosition=2" if visible else "ScrollbarPosition=0"
            if old_val in content:
                with open(qterm_ini, "w", encoding="utf-8") as f:
                    f.write(content.replace(old_val, new_val))
            elif "ScrollbarPosition=" not in content and "[General]" in content:
                with open(qterm_ini, "w", encoding="utf-8") as f:
                    f.write(content.replace("[General]", f"[General]\n{new_val}"))
        except Exception:
            pass

    # 2. GNOME Terminal
    try:
        profile = subprocess.check_output(
            ["gsettings", "get", "org.gnome.Terminal.ProfilesList", "default"],
            text=True,
            stderr=subprocess.DEVNULL
        ).strip().strip("'")
        path = f"org.gnome.Terminal.Legacy.Profile:/org/gnome/terminal/legacy/profiles:/:{profile}/"
        subprocess.run(
            ["gsettings", "set", path, "scrollbar-policy", "always" if visible else "never"],
            stderr=subprocess.DEVNULL
        )
    except Exception:
        pass


def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.timeout(20)

    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN, -1)
    curses.init_pair(2, curses.COLOR_WHITE, -1)

    drops = []
    width = 0

    while True:
        height, w = stdscr.getmaxyx()

        if w != width:
            width = w
            drops = [
                random.randint(-height, 0)
                for _ in range(width)
            ]

        stdscr.erase()

        # Draw heavy rain
        for x in range(width):
            if random.random() < DENSITY:
                drops[x] += random.choice([1, 1, 2])

            if drops[x] > height + TRAIL:
                drops[x] = random.randint(-height, 0)

            for t in range(TRAIL):
                y = drops[x] - t

                if 0 <= y < height:
                    char = random.choice(CHARS)

                    try:
                        color = (
                            curses.color_pair(2) | curses.A_BOLD
                            if t == 0
                            else curses.color_pair(1)
                        )
                        stdscr.addstr(y, x, char, color)
                    except curses.error:
                        pass

        # Calculate logo dimensions
        spacing = 2
        logo_width = (7 * len(FONT) + spacing * (len(FONT) - 1)) * SCALE
        logo_height = 7 * SCALE

        start_x = (width - logo_width) // 2
        start_y = (height - logo_height) // 2

        # Draw recognizable animated letters
        for index, letter in enumerate("КУ-2"):
            pattern = FONT[letter]

            letter_x = start_x + index * (7 + spacing) * SCALE

            for row, line in enumerate(pattern):
                for col, pixel in enumerate(line):
                    if pixel != "#":
                        continue

                    for sy in range(SCALE):
                        for sx in range(SCALE):
                            x = letter_x + col * SCALE + sx
                            y = start_y + row * SCALE + sy

                            if 0 <= x < width and 0 <= y < height:
                                char = random.choice(CHARS)

                                try:
                                    stdscr.addstr(
                                        y, x, char,
                                        curses.color_pair(2) | curses.A_BOLD
                                    )
                                except curses.error:
                                    pass

        stdscr.refresh()

        if stdscr.getch() in (ord("q"), ord("Q"), 27):
            break

        time.sleep(0.025)


if __name__ == "__main__":
    set_scrollbar(False)
    try:
        curses.wrapper(main)
    finally:
        set_scrollbar(True)
