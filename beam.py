#!/usr/bin/env python3
"""Control a Eurolite LED BC-6 Beam Effect through an Enttec Open DMX USB adapter."""

import argparse
import sys

import light

ADDRESS = 2  # start address set on the light

# --- Light's channel layout: Eurolite LED BC-6 Beam Effect (51918806) --------
# Channel numbers are relative to the light's start address (1 = first channel).
MODE_CHANNEL = 1
DMX_MODE = 255             # 192-255; lower values: off, sound or automatic mode

COLOR_CHANNELS = {"red": 2, "green": 3, "blue": 4}  # 3 + yellow, 4 + white

PROGRAM_CHANNEL = 5
SOUND_PROGRAM = 250        # 240-255: changes color with the sound

BLINK_CHANNEL = 6
BLINK_LEVEL = 70           # 64-191: blinks; the manual gives no speeds

FADE_CHANNEL = 7
FADE_LEVELS = (16, 223)    # slowest, fastest; higher reacts to sound

MOTOR_CHANNEL = 8
MOTOR_ON = 255             # 96-255: turns
MOTOR_SPEED_CHANNEL = 9    # 0-255
# ----------------------------------------------------------------------------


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


def scale(speed, slowest, fastest):
    """Convert a speed of 1-100 to a level between slowest and fastest."""
    return slowest + round((speed - 1) * (fastest - slowest) / 99)


def choose_levels(args):
    """Return {channel: level} for the parsed command-line options."""
    levels = dict.fromkeys(range(1, 10), 0)
    if args.color == []:
        return levels
    levels[MODE_CHANNEL] = DMX_MODE

    if args.fade is not None:
        levels[FADE_CHANNEL] = scale(args.fade, *FADE_LEVELS)
    elif args.sound:
        levels[PROGRAM_CHANNEL] = SOUND_PROGRAM
    else:
        names = list(COLOR_CHANNELS) if args.color is None else args.color
        brightness = 100 if args.brightness is None else args.brightness
        for name in names:
            levels[COLOR_CHANNELS[name]] = round(255 * brightness / 100)
        if args.blink:
            levels[BLINK_CHANNEL] = BLINK_LEVEL

    if args.rotate:
        levels[MOTOR_CHANNEL] = MOTOR_ON
        levels[MOTOR_SPEED_CHANNEL] = scale(args.rotate, 0, 255)
    return levels


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Control a Eurolite LED BC-6 Beam Effect.",
        epilog="Colors: red, green (with yellow), blue (with white), a mix "
               "such as red+blue, all, off. To set channels directly, use "
               f"light.py --raw with -a {ADDRESS}.")
    parser.add_argument("color", nargs="?", type=parse_color, metavar="COLOR",
                        help="color of the beams (default: all)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        metavar="PERCENT", help="0-100 (default: 100)")
    parser.add_argument("-r", "--rotate", type=parse_rotation, default=0,
                        metavar="SPEED",
                        help="turn the beams at speed 1-100 "
                             "(default: 0, still)")
    effects = parser.add_mutually_exclusive_group()
    effects.add_argument("--fade", type=light.parse_speed, metavar="SPEED",
                         help="the light's own color fade, at speed 1-100")
    effects.add_argument("--blink", action="store_true",
                         help="blink COLOR; may flash quickly")
    effects.add_argument("--sound", action="store_true",
                         help="let the light change color to music, using its "
                              "built-in microphone")
    parser.add_argument("-a", "--address", type=light.parse_address,
                        default=ADDRESS,
                        help="light's DMX start address (default: %(default)s)")
    parser.add_argument("-p", "--port",
                        help="serial port (default: the only adapter found)")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    args = parser.parse_args(argv)

    own_colors = args.fade is not None or args.sound
    if own_colors and not (args.color is None and args.brightness is None):
        parser.error("--fade and --sound choose their own colors, so they "
                     "can't be combined with COLOR or --brightness")
    if args.color == [] and (args.rotate or args.blink
                             or args.brightness is not None):
        parser.error("off can't be combined with other effects")
    if (args.color is None and args.brightness is None
            and not (own_colors or args.blink or args.rotate)):
        parser.error("give a COLOR, --rotate, --fade, --blink or --sound")
    return args


def main():
    args = parse_args()
    levels = choose_levels(args)

    try:
        frame = light.build_frame(levels, args.address)
        port = args.port or light.find_port()
        shown = ", ".join(f"{c}={v}" for c, v in levels.items())
        print(f"Sending {shown} at address {args.address} on {port}"
              + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
        light.send(port, lambda: frame, args.time)
    except KeyboardInterrupt:
        print()
    except ImportError:
        sys.exit("beam.py: pyserial is not installed for this Python; "
                 "see README.md")
    except (OSError, ValueError) as error:  # includes serial.SerialException
        sys.exit(f"beam.py: {error}")


if __name__ == "__main__":
    main()
