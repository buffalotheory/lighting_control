#!/usr/bin/env python3
"""Control a Eurolite LED BC-6 Beam Effect through an Enttec Open DMX USB adapter.

With a color or effect, it shows just that. Otherwise it shows presets, and the
arrow keys move between them.
"""

import argparse
import math
import os
import re
import select
import sys
import time

import flow
import light

ADDRESS = 6  # start address set on the light

# --- Light's channel layout: Eurolite LED BC-6 Beam Effect (51918806) --------
# Channel numbers are relative to the light's start address (1 = first channel).
MODE_CHANNEL = 1
DMX_MODE = 255             # 192-255; lower values: off, sound or automatic mode
SOUND_MODE = 96            # 64-127: the light's own sound program

COLOR_CHANNELS = {"red": 2, "green": 3, "blue": 4}  # 3 + yellow, 4 + white

PROGRAM_CHANNEL = 5
SOUND_PROGRAM = 255        # 128-255: changes color with the sound

BLINK_CHANNEL = 6
BLINK_LEVEL = 70           # 64-191: blinks; the manual gives no speeds
SOUND_BLINK = 255          # 192-255: blinks with the sound

FADE_CHANNEL = 7
FADE_LEVELS = (16, 223)    # slowest, fastest
SOUND_FADE = 255           # 224-255: fades with the sound

MOTOR_CHANNEL = 8
MOTOR_ON = 255             # 96-255: turns
MOTOR_SPEED_CHANNEL = 9    # 0-255
# ----------------------------------------------------------------------------

# --- Presets ----------------------------------------------------------------
# One line each: name, motor speed, kind of look, settings.
# Motor speed: 1-100, 0 for still, or None to keep the speed that is in use.
#   steady    color, brightness in percent
#   swell     color, lowest and highest brightness in percent, seconds
#   palette   palette file, seconds for one trip through its colors
#   tides     seconds for red, for green and for blue to swell once
#   steps     colors, seconds for each
#   own fade  speed 1-100 of the fade built into the light
PRESETS = [
    ("ember",      None, "swell", "red", 40, 60, 20),
    ("hearth",     None, "palette", "warm", 60),
    ("woods",      None, "palette", "forest", 60),
    ("ocean",      None, "palette", "cold", 60),
    ("cold3",      None, "palette", "cold", 10),
    ("tides",      None, "tides", 11, 17, 23),
    ("prism10",      None, "own fade", 10),
    ("prism20",      None, "own fade", 20),
    ("moonlight",  None, "steady", "blue", 40),
    ("aurora10",     None, "palette", "aurora", 10),
    ("aurora30",     None, "palette", "aurora", 30),
    ("mirrorball100", None, "steady", "all", 100),
    ("carousel1",   None, "steps", ["red", "green", "blue"], 1),
    ("carousel2",   None, "steps", ["red", "green", "blue"], 2),
    ("carousel4",   None, "steps", ["red", "green", "blue"], 4),
    ("party10",      None, "own fade", 10),
    ("party20",      None, "own fade", 20),
    ("party60",      None, "own fade", 60),
    ("party99",      None, "own fade", 99),
]
# ----------------------------------------------------------------------------

# Speed for the m key when the motor hasn't been used yet.
START_SPEED = 70

SOUND_KINDS = {
    "blink": "the light blinks to the sound",
    "change": "the light changes color to the sound; replaces the "
              "preset's colors",
    "own": "the light's own sound program; replaces the preset's colors "
           "and probably its motor speed",
}

# What the keys send. Terminals use either form for the arrow keys.
KEYS = {
    "\x1b[C": "next", "\x1bOC": "next", " ": "next",
    "\x1b[D": "back", "\x1bOD": "back", "\x7f": "back", "\x08": "back",
    "\x1b[A": "faster", "\x1bOA": "faster",
    "\x1b[B": "slower", "\x1bOB": "slower", "m": "motor", "M": "motor",
    "s": "sound", "S": "sound", "q": "quit", "Q": "quit",
}


def parse_color(text):
    """Turn 'red', 'red+blue', 'all' or 'off' into a list of channel names."""
    name = text.lower()
    if name == "off":
        return []
    if name == "all":
        return list(COLOR_CHANNELS)
    names = name.split("+")
    if all(part in COLOR_CHANNELS for part in names):
        return names
    raise argparse.ArgumentTypeError(
        f"unknown color '{text}'; use red, green, blue, a mix such as "
        "red+blue, all or off")


def parse_rotation(text):
    if not (text.isdecimal() and int(text) <= 100):
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 100")
    return int(text)


def parse_preset(text):
    """Return a preset's position in the list, given its name or number."""
    names = [preset[0] for preset in PRESETS]
    if text.lower() in names:
        return names.index(text.lower())
    if text.isdecimal() and 1 <= int(text) <= len(PRESETS):
        return int(text) - 1
    raise argparse.ArgumentTypeError(
        f"unknown preset '{text}'; use 1-{len(PRESETS)} or one of: "
        f"{', '.join(names)}")


def scale(speed, slowest, fastest):
    """Convert a speed of 1-100 to a level between slowest and fastest."""
    return slowest + round((speed - 1) * (fastest - slowest) / 99)


def motor_levels(speed):
    if not speed:
        return {MOTOR_CHANNEL: 0, MOTOR_SPEED_CHANNEL: 0}
    return {MOTOR_CHANNEL: MOTOR_ON, MOTOR_SPEED_CHANNEL: scale(speed, 0, 255)}


def add_sound(levels, kind):
    """Return the levels with the light's own microphone switched on."""
    if kind == "blink":
        return {**levels, BLINK_CHANNEL: SOUND_BLINK}
    if kind == "change":
        return {**levels, **dict.fromkeys(COLOR_CHANNELS.values(), 255),
                PROGRAM_CHANNEL: SOUND_PROGRAM, BLINK_CHANNEL: SOUND_BLINK,
                FADE_CHANNEL: SOUND_FADE}
    if kind == "own":
        return {**levels, MODE_CHANNEL: SOUND_MODE}
    return levels


# --- Looks -------------------------------------------------------------------
# Each returns a description and a function that gives (red, green, blue), from
# 0 to 1, for the number of seconds since the preset started.

def color_shares(name):
    names = parse_color(name)
    return tuple(1.0 if channel in names else 0.0 for channel in COLOR_CHANNELS)


def wave(seconds, period):
    """Rise and fall smoothly between 0 and 1, starting at 0."""
    return (1 - math.cos(2 * math.pi * seconds / period)) / 2


def steady(color, percent):
    shares = [share * percent / 100 for share in color_shares(color)]
    return f"{color}, steady at {percent}%", lambda seconds: shares


def swell(color, low, high, period):
    shares = color_shares(color)

    def rgb(seconds):
        level = (low + (high - low) * wave(seconds, period)) / 100
        return [share * level for share in shares]
    return f"{color}, swelling {low}-{high}% every {period} seconds", rgb


def palette(name, cycle):
    # Equal shares keep the total light steady from color to color.
    colors = flow.even_out(flow.parse_palette(name), (100, 100, 100))
    return (f"colors from {name}.txt, {cycle}-second cycle",
            lambda seconds: [level / 255 for level in
                             flow.color_at(seconds / cycle % 1, colors)])


def tides(*periods):
    # Blue starts at the top, so that the light is never dark at the start.
    def rgb(seconds):
        red, green, blue = periods
        return (wave(seconds, red), wave(seconds, green),
                wave(seconds + blue / 2, blue))
    return ("red, green and blue swelling every {}, {} and {} seconds"
            .format(*periods), rgb)


def steps(names, seconds_each):
    colors = [color_shares(name) for name in names]
    cycle = seconds_each * len(colors)
    return (f"{', '.join(names)}, {seconds_each} seconds each, blended",
            lambda seconds: flow.color_at(seconds / cycle % 1, colors))


LOOKS = {"steady": steady, "swell": swell, "palette": palette, "tides": tides,
         "steps": steps}
# ----------------------------------------------------------------------------


class Preset:
    def __init__(self, name, motor, kind, *settings):
        if motor is not None and not (isinstance(motor, int)
                                      and 0 <= motor <= 100):
            raise ValueError(f"preset '{name}': motor speed must be None or a "
                             f"whole number from 0 to 100, not {motor!r}")
        self.name = name
        self.motor = motor
        self.fade = None
        if kind == "own fade":
            self.fade, = settings
            self.look = f"the light's own color fade, speed {self.fade}"
        else:
            self.look, self.rgb = LOOKS[kind](*settings)

    def levels(self, seconds, brightness, motor):
        levels = {**dict.fromkeys(range(1, 10), 0), MODE_CHANNEL: DMX_MODE,
                  **motor_levels(motor)}
        if self.fade is not None:
            levels[FADE_CHANNEL] = scale(self.fade, *FADE_LEVELS)
        else:
            for channel, share in zip(COLOR_CHANNELS.values(),
                                      self.rgb(seconds)):
                level = round(255 * share * brightness / 100)
                levels[channel] = min(255, max(0, level))
        return levels


class Show:
    """Shows one preset at a time and moves between them with the keys."""

    def __init__(self, args):
        self.presets = [Preset(*preset) for preset in PRESETS]
        self.index = args.preset or 0
        self.brightness = 100 if args.brightness is None else args.brightness
        self.rotate = args.rotate
        self.sound = args.sound
        self.address = args.address
        self.started = None
        self.speed = args.rotate or 0  # kept until a preset or key sets it
        self.stopped = False       # by the m key; lasts across presets
        self.last_speed = START_SPEED  # for m when the speed is 0
        self.line_open = False     # a motor line is waiting to be updated

    def motor_text(self):
        if self.stopped:
            return ("motor stopped; m starts it at speed "
                    f"{self.speed or self.last_speed}")
        return f"motor speed {self.speed}" if self.speed else "motor still"

    def show_motor(self):
        """Show the motor speed, replacing the line that showed it before."""
        print(f"\r       {self.motor_text():45}", end="", flush=True)
        self.line_open = True

    def end_line(self):
        if self.line_open:
            print()
            self.line_open = False

    def describe(self):
        self.end_line()
        preset = self.presets[self.index]
        text = (f"{self.index + 1:2}/{len(self.presets)}  {preset.name}: "
                f"{preset.look}; {self.motor_text()}")
        if self.brightness != 100 and preset.fade is None:
            text += f"; brightness {self.brightness:g}%"
        print(text)
        if self.sound:
            print(f"       sound {self.sound}: {SOUND_KINDS[self.sound]}")
        sys.stdout.flush()

    def move(self, steps):
        self.index = (self.index + steps) % len(self.presets)
        self.started = time.monotonic()
        self.last_speed = self.speed or self.last_speed
        motor = self.presets[self.index].motor
        if motor is not None and self.rotate is None:
            self.speed = motor
            self.last_speed = self.speed or self.last_speed
        self.describe()

    def change_speed(self, change):
        self.speed = min(100, max(0, self.speed + change))
        if change > 0:
            self.last_speed = self.speed

    def switch_motor(self):
        """Stop the motor if it is turning, otherwise start it."""
        if self.speed and not self.stopped:
            self.stopped = True
        else:
            self.stopped = False
            self.speed = self.speed or self.last_speed

    def next_sound(self):
        kinds = [None, *SOUND_KINDS]
        self.sound = kinds[(kinds.index(self.sound) + 1) % len(kinds)]
        if self.sound is None:
            self.end_line()
            print("       sound off")
        self.describe()

    def press(self, typed):
        """React to what was typed since the last frame."""
        motor_changed = False
        for key in re.findall(r"\x1b[\[O][0-9;]*[A-Za-z~]|.", typed, re.DOTALL):
            action = KEYS.get(key)
            if action == "next":
                self.move(1)
                motor_changed = False
            elif action == "back":
                self.move(-1)
                motor_changed = False
            elif action == "faster":
                self.change_speed(1)
                motor_changed = True
            elif action == "slower":
                self.change_speed(-1)
                motor_changed = True
            elif action == "motor":
                self.switch_motor()
                motor_changed = True
            elif action == "sound":
                self.next_sound()
            elif action == "quit":
                raise KeyboardInterrupt
        if motor_changed:
            self.show_motor()

    def frame(self):
        if self.started is None:
            self.move(0)
        levels = self.presets[self.index].levels(
            time.monotonic() - self.started, self.brightness,
            0 if self.stopped else self.speed)
        return light.build_frame(add_sound(levels, self.sound), self.address)


def run_show(port, args):
    show = Show(args)
    print(f"Showing presets at address {args.address} on {port}")
    if not sys.stdin.isatty():
        light.send(port, show.frame, args.time)
        return

    import termios  # not available on Windows
    import tty
    print("Right arrow or space: next   Left arrow or backspace: previous\n"
          "Up/down arrow: motor speed   m: stop or start the motor\n"
          "s: change the sound mode     q: quit\n")
    keyboard = sys.stdin.fileno()

    def next_frame():
        if select.select([keyboard], [], [], 0)[0]:
            show.press(os.read(keyboard, 100).decode(errors="ignore"))
        return show.frame()

    before = termios.tcgetattr(keyboard)
    try:
        tty.setcbreak(keyboard)  # report keys at once, without showing them
        light.send(port, next_frame, args.time)
    finally:
        termios.tcsetattr(keyboard, termios.TCSADRAIN, before)


def choose_levels(args):
    """Return {channel: level} for a color or effect from the command line."""
    levels = dict.fromkeys(range(1, 10), 0)
    if args.color == []:
        return levels
    levels[MODE_CHANNEL] = DMX_MODE

    if args.fade is not None:
        levels[FADE_CHANNEL] = scale(args.fade, *FADE_LEVELS)
    else:
        names = list(COLOR_CHANNELS) if args.color is None else args.color
        brightness = 100 if args.brightness is None else args.brightness
        for name in names:
            levels[COLOR_CHANNELS[name]] = round(255 * brightness / 100)
        if args.blink:
            levels[BLINK_CHANNEL] = BLINK_LEVEL

    levels.update(motor_levels(args.rotate))
    return add_sound(levels, args.sound)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Control a Eurolite LED BC-6 Beam Effect. Without COLOR, "
                    "--fade or --blink, it shows presets; use the arrow keys "
                    "to move between them.",
        epilog="Colors: red, green (with yellow), blue (with white), a mix "
               "such as red+blue, all, off. Presets: "
               f"{', '.join(preset[0] for preset in PRESETS)}. "
               "To set channels directly, use light.py --raw with "
               f"-a {ADDRESS}. Warning: --blink and --sound may flash quickly.")
    parser.add_argument("color", nargs="?", type=parse_color, metavar="COLOR",
                        help="show this color instead of the presets")
    parser.add_argument("--preset", type=parse_preset, metavar="NAME",
                        help="name or number of the preset to start with "
                             "(default: 1)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="0-100 (default: 100); dims presets as well")
    parser.add_argument("-r", "--rotate", type=parse_rotation, metavar="SPEED",
                        help="turn the beams at speed 1-100, or 0 for still "
                             "(default: 0); with presets, this is the starting "
                             "speed and the presets' own speeds are ignored")
    effects = parser.add_mutually_exclusive_group()
    effects.add_argument("--fade", type=light.parse_speed, metavar="SPEED",
                         help="the light's own color fade, at speed 1-100")
    effects.add_argument("--blink", action="store_true",
                         help="blink COLOR (default: all)")
    parser.add_argument("--sound", nargs="?", choices=SOUND_KINDS,
                        const="blink", metavar="KIND",
                        help="react to sound with the light's built-in "
                             "microphone: blink (default), change or own")
    parser.add_argument("-a", "--address", type=light.parse_address,
                        default=ADDRESS,
                        help="light's DMX start address (default: %(default)s)")
    parser.add_argument("-p", "--port",
                        help="serial port (default: the only adapter found)")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    args = parser.parse_args(argv)

    args.show = args.color is None and args.fade is None and not args.blink
    if not args.show and args.preset is not None:
        parser.error("--preset can't be combined with COLOR, --fade or --blink")
    if args.fade is not None and not (args.color is None
                                      and args.brightness is None):
        parser.error("--fade chooses its own colors, so it can't be combined "
                     "with COLOR or --brightness")
    if args.blink and args.sound:
        parser.error("--blink and --sound can't be combined")
    if args.color == [] and (args.rotate or args.blink or args.sound
                             or args.brightness is not None):
        parser.error("off can't be combined with other effects")
    return args


def main():
    args = parse_args()
    try:
        light.build_frame({9: 0}, args.address)  # check that all channels fit
        port = args.port or light.find_port()
        if args.show:
            run_show(port, args)
            return
        levels = choose_levels(args)
        frame = light.build_frame(levels, args.address)
        shown = ", ".join(f"{c}={v}" for c, v in levels.items())
        print(f"Sending {shown} at address {args.address} on {port}"
              + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
        light.send(port, lambda: frame, args.time)
    except KeyboardInterrupt:
        print()
    except ImportError:
        sys.exit("beam.py: pyserial is not installed for this Python; "
                 "see README.md")
    except argparse.ArgumentTypeError as error:  # unreadable palette
        sys.exit(f"beam.py: {error}")
    except (OSError, ValueError) as error:  # includes serial.SerialException
        sys.exit(f"beam.py: {error}")


if __name__ == "__main__":
    main()
