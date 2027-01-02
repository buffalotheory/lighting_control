#!/usr/bin/env python3
"""Flow a DMX light through colors while its brightness follows the music."""

import argparse
import math
import os
import re
import sys
import time

import light
import music

# --- Color balance ----------------------------------------------------------
# Level of red, green and blue, in percent, at which each looks equally bright.
# These are estimates: LEDs and eyes differ, so adjust them with --balance.
BALANCE = (70, 45, 100)

# --- Response to sound ------------------------------------------------------
RANGE_DB = 18         # difference between the quietest and loudest sound shown
CONTRAST = 2          # above 1, beats stand out more from quieter sound
# Automatic sensitivity: the volume treated as "loud" follows the music.
AUTO_RISE_SECONDS = 0.5   # how quickly it adapts to louder music
AUTO_FALL_DB = 1          # how quickly it adapts to quieter music, per second
AUTO_LOWEST_DB = -50      # stops it from amplifying the noise of a quiet room
# ----------------------------------------------------------------------------

# --- Moods ------------------------------------------------------------------
# Used for any option not given on the command line.
DEFAULTS = {"palette": None, "cycle": 120, "smooth": 0.5, "min": 30,
            "brightness": 100}
MOODS = {
    "forest": {"palette": "forest", "cycle": 180, "smooth": 0.7, "min": 40},
    "cold": {"palette": "cold", "cycle": 240, "smooth": 1, "min": 40},
    "warm": {"palette": "warm", "cycle": 150, "smooth": 0.6, "min": 35},
    "aurora": {"palette": "aurora", "cycle": 120, "smooth": 0.5, "min": 25},
    "night": {"palette": "warm", "cycle": 600, "smooth": 2, "min": 15,
              "brightness": 30},
}
# ----------------------------------------------------------------------------

SPECTRUM = [light.COLORS["red"], light.COLORS["green"], light.COLORS["blue"]]


def parse_balance(text):
    """Turn '70,45,100' into (70.0, 45.0, 100.0)."""
    parts = text.split(",")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("use RED,GREEN,BLUE, such as 70,45,100")
    balance = tuple(light.parse_brightness(part) for part in parts)
    if 0 in balance:
        raise argparse.ArgumentTypeError("each value must be above 0")
    return balance


def parse_palette(path):
    """Read a list of colors, one per line, from a file.

    The palettes beside this script can be given by name, such as 'forest'.
    """
    folder = os.path.dirname(os.path.abspath(__file__))
    built_in = os.path.join(folder, path + ".txt")
    if os.path.exists(built_in):
        path = built_in
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.read().splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise argparse.ArgumentTypeError(f"can't read '{path}': {error}")

    colors = []
    for number, line in enumerate(lines, 1):
        # A comment is '#' followed by a space, so '#FF8800' is still a color.
        text = re.sub(r"(^|\s)#(\s.*)?$", "", line).strip()
        if not text:
            continue
        try:
            color = light.parse_color(text)
        except argparse.ArgumentTypeError as error:
            raise argparse.ArgumentTypeError(f"{path} line {number}: {error}")
        if not any(color):
            raise argparse.ArgumentTypeError(
                f"{path} line {number}: black can't be used in a palette")
        colors.append(color)
    if not colors:
        raise argparse.ArgumentTypeError(f"{path} has no colors in it")
    return colors


def even_out(colors, balance):
    """Scale colors to look equally bright, and as bright as the light allows."""
    evened = []
    for color in colors:
        apparent = sum(level / share for level, share in zip(color, balance))
        evened.append([level / apparent for level in color])
    scale = 255 / max(max(color) for color in evened)
    return [tuple(level * scale for level in color) for color in evened]


def color_at(position, colors):
    """Return (red, green, blue) for a position in the cycle, from 0 to 1.

    Neighboring colors are crossfaded with shares that always add up to 1, which
    keeps the brightness steady between colors that look equally bright.
    """
    step, fade = divmod(position * len(colors), 1)
    current = colors[int(step) % len(colors)]
    following = colors[(int(step) + 1) % len(colors)]
    return tuple(a * (1 - fade) + b * fade for a, b in zip(current, following))


class Swell:
    """Turns volumes into a 0-1 intensity that swells and fades gently."""

    def __init__(self, sensitivity, smooth):
        self.automatic = sensitivity is None
        self.full_db = AUTO_LOWEST_DB if self.automatic else -5 - sensitivity / 2
        self.smooth = smooth
        self.pulse = self.halfway = self.intensity = 0.0

    def adapt(self, db, elapsed):
        if db > self.full_db:
            self.full_db += ((db - self.full_db)
                             * (1 - math.exp(-elapsed / AUTO_RISE_SECONDS)))
        else:
            self.full_db = max(AUTO_LOWEST_DB,
                               self.full_db - AUTO_FALL_DB * elapsed)

    def update(self, db, elapsed):
        if self.automatic:
            self.adapt(db, elapsed)
        target = min(1.0, max(0.0, 1 + (db - self.full_db) / RANGE_DB)) ** CONTRAST
        self.pulse = max(target, self.pulse * math.exp(-elapsed / self.smooth))
        # Two rounds of smoothing remove both sudden jumps and sharp corners.
        amount = 1 - math.exp(-elapsed / (self.smooth / 4))
        self.halfway += (self.pulse - self.halfway) * amount
        self.intensity += (self.halfway - self.intensity) * amount
        return self.intensity


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Flow a DMX light through colors while its brightness "
                    "follows the sound at the computer's microphone.")
    parser.add_argument("mood", nargs="?", choices=MOODS, metavar="MOOD",
                        help="preset for the options below, which can still be "
                             f"changed: {', '.join(MOODS)}")
    parser.add_argument("-P", "--palette", type=parse_palette, metavar="FILE",
                        help="file of colors to flow through, one per line "
                             "(default: the full spectrum)")
    parser.add_argument("-c", "--cycle", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="time for one trip through all the colors "
                             "(default: 120)")
    parser.add_argument("-S", "--smooth", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="how gently brightness follows the sound; higher "
                             "is calmer, lower is livelier (default: 0.5)")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music)")
    parser.add_argument("-m", "--min", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="brightness during silence (default: 30)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-e", "--balance", type=parse_balance, default=BALANCE,
                        metavar="R,G,B",
                        help="percentages at which red, green and blue look "
                             "equally bright (default: "
                             f"{','.join(map(str, BALANCE))})")
    parser.add_argument("-d", "--device", type=music.parse_device,
                        help="microphone number or name (default: system input)")
    parser.add_argument("-a", "--address", type=light.parse_address, default=1,
                        help="light's DMX start address (default: 1)")
    parser.add_argument("-p", "--port",
                        help=f"serial port (default: the only {light.PORT_PATTERN})")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    args = parser.parse_args(argv)

    preset = {**DEFAULTS, **MOODS.get(args.mood, {})}
    if args.brightness is not None:  # keep the preset's room for swells
        preset["min"] *= args.brightness / preset["brightness"]
    for option, value in preset.items():
        if getattr(args, option) is None:
            if option == "palette":
                try:
                    value = parse_palette(value) if value else SPECTRUM
                except argparse.ArgumentTypeError as error:
                    parser.error(str(error))
            setattr(args, option, value)
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    colors = even_out(args.palette, args.balance)
    listener = music.Listener()
    swell = Swell(args.sensitivity, args.smooth)
    meter = sys.stdout.isatty()
    started = previous = time.monotonic()
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        db = listener.take_db()
        intensity = swell.update(db, now - previous)
        previous = now
        brightness = args.min + (args.brightness - args.min) * intensity
        color = color_at((now - started) / args.cycle % 1, colors)

        if (not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            print("\nNo sound at all from the microphone; "
                  "see music.py in README.md.", file=sys.stderr)
        if meter:
            music.show_meter(db, brightness)
        return light.build_frame(light.color_levels(color, brightness),
                                 args.address)

    light.build_frame(light.color_levels((0, 0, 0), 0), args.address)  # check
    port = args.port or light.find_port()
    with sounddevice.InputStream(device=args.device, channels=1,
                                 blocksize=music.BLOCK_SIZE, dtype="float32",
                                 callback=listener.callback):
        print(f"Listening; sending to address {args.address} on {port}"
              + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
        light.send(port, next_frame, args.time)


def main():
    args = parse_args()
    try:
        import numpy  # noqa: F401  (needed by sounddevice's InputStream)
        import serial  # noqa: F401
        import sounddevice
    except ImportError as error:
        sys.exit(f"flow.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"\nflow.py: {error}")
    print()


if __name__ == "__main__":
    main()
