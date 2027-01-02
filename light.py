#!/usr/bin/env python3
"""Set a DMX light's color, strobe or sound mode through an Enttec Open DMX USB adapter."""

import argparse
import glob
import sys
import time

# --- Light's channel layout: Eurolite LED PARty TCL Spot (42110193) ----------
# Channel numbers are relative to the light's start address (1 = first channel).
COLOR_CHANNELS = {"red": 1, "green": 2, "blue": 3}

# Channels held at a constant value unless an option changes them.
# 4 = total brightness, 5 = effects (0 none, 1-10 sound control, 11-255 strobe)
FIXED_CHANNELS = {4: 255, 5: 0}

EFFECT_CHANNEL = 5
SOUND_LEVEL = 5
STROBE_LEVELS = (11, 255)  # slowest, fastest
# ----------------------------------------------------------------------------

# Where the adapter appears: macOS uses the first name, Linux the second.
PORT_PATTERN = ("/dev/cu.usbserial-*" if sys.platform == "darwin"
                else "/dev/ttyUSB*")
DMX_CHANNELS = 512

COLORS = {
    "off": (0, 0, 0),
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "white": (255, 255, 255),
    "warm": (255, 150, 60),
    "yellow": (255, 255, 0),
    "orange": (255, 100, 0),
    "cyan": (0, 255, 255),
    "magenta": (255, 0, 255),
    "purple": (128, 0, 255),
    "pink": (255, 80, 120),
}


def parse_color(text):
    """Return (red, green, blue) for a color name or a hex value."""
    name = text.lower()
    if name in COLORS:
        return COLORS[name]
    digits = name.removeprefix("#")
    if len(digits) == 6 and all(c in "0123456789abcdef" for c in digits):
        return tuple(bytes.fromhex(digits))
    raise argparse.ArgumentTypeError(
        f"unknown color '{text}'; use RRGGBB hex or one of: {', '.join(COLORS)}")


def parse_brightness(text):
    try:
        value = float(text)
    except ValueError:
        value = -1
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be a number from 0 to 100")
    return value


def parse_speed(text):
    if not (text.isdecimal() and 1 <= int(text) <= 100):
        raise argparse.ArgumentTypeError("must be a whole number from 1 to 100")
    return int(text)


def parse_address(text):
    if not (text.isdecimal() and 1 <= int(text) <= DMX_CHANNELS):
        raise argparse.ArgumentTypeError(f"must be from 1 to {DMX_CHANNELS}")
    return int(text)


def parse_seconds(text):
    try:
        value = float(text)
    except ValueError:
        value = 0
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be a number greater than 0")
    return value


def parse_raw(text):
    """Turn '1=255,3=128' into {1: 255, 3: 128}."""
    levels = {}
    for item in text.split(","):
        channel, _, level = (part.strip() for part in item.partition("="))
        if not (channel.isdecimal() and level.isdecimal()
                and 1 <= int(channel) <= DMX_CHANNELS and int(level) <= 255):
            raise argparse.ArgumentTypeError(
                f"bad setting '{item}'; use CHANNEL=LEVEL, with level 0-255")
        levels[int(channel)] = int(level)
    return levels


def color_levels(rgb, brightness):
    """Return {channel: level} for a color scaled to a brightness percentage."""
    levels = dict(FIXED_CHANNELS)
    for name, value in zip(("red", "green", "blue"), rgb):
        levels[COLOR_CHANNELS[name]] = round(value * brightness / 100)
    return levels


def strobe_level(speed):
    """Convert a strobe speed of 1-100 to a level on the effect channel."""
    slowest, fastest = STROBE_LEVELS
    return slowest + round((speed - 1) * (fastest - slowest) / 99)


def choose_levels(args):
    """Return {channel: level} for the parsed command-line options."""
    if args.raw is not None:
        return args.raw
    if args.sound:
        return {**FIXED_CHANNELS, EFFECT_CHANNEL: SOUND_LEVEL}
    color = COLORS["white"] if args.color is None else args.color
    brightness = 100 if args.brightness is None else args.brightness
    levels = color_levels(color, brightness)
    if args.strobe is not None:
        levels[EFFECT_CHANNEL] = strobe_level(args.strobe)
    return levels


def build_frame(levels, address):
    """Return a full DMX frame: start code 0 followed by 512 channel levels."""
    frame = bytearray(DMX_CHANNELS + 1)
    for channel, level in levels.items():
        slot = address + channel - 1
        if slot > DMX_CHANNELS:
            raise ValueError(f"channel {channel} at address {address} "
                             f"is past DMX channel {DMX_CHANNELS}")
        frame[slot] = level
    return bytes(frame)


def find_port():
    ports = sorted(glob.glob(PORT_PATTERN))
    if len(ports) == 1:
        return ports[0]
    if not ports:
        raise ValueError(f"no adapter found at {PORT_PATTERN}; use --port")
    raise ValueError(f"several adapters found, choose one with --port: "
                     f"{', '.join(ports)}")


def send(port, next_frame, seconds):
    """Send frames for a number of seconds, or until Ctrl-C.

    next_frame is called before each send, about 30 times a second, and returns
    the frame to send.
    """
    import serial  # imported here so --help works without pyserial

    with serial.Serial(port, 250000, bytesize=8, parity="N", stopbits=2) as s:
        s.rts = False                # enable the RS-485 transmitter
        end = None if seconds is None else time.monotonic() + seconds
        while end is None or time.monotonic() < end:
            frame = next_frame()
            s.break_condition = True
            time.sleep(0.001)
            s.break_condition = False
            time.sleep(0.0001)
            s.write(frame)
            time.sleep(0.03)         # a full frame takes about 23 ms to send


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Set a DMX light's color, strobe or sound mode.",
        epilog=f"Color names: {', '.join(COLORS)}")
    parser.add_argument("color", nargs="?", type=parse_color, metavar="COLOR",
                        help="color name or hex value such as '#FF8800'")
    parser.add_argument("-b", "--brightness", type=parse_brightness,
                        metavar="PERCENT", help="0-100 (default: 100)")
    parser.add_argument("-s", "--strobe", type=parse_speed, metavar="SPEED",
                        help="flash COLOR (default: white) at speed 1-100")
    parser.add_argument("-l", "--sound", action="store_true",
                        help="let the light change color to music, using its "
                             "built-in microphone")
    parser.add_argument("-a", "--address", type=parse_address, default=1,
                        help="light's DMX start address (default: 1)")
    parser.add_argument("-p", "--port",
                        help=f"serial port (default: the only {PORT_PATTERN})"
                        .replace("%", "%%"))
    parser.add_argument("-t", "--time", type=parse_seconds, metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    parser.add_argument("-r", "--raw", type=parse_raw, metavar="CH=LEVEL,...",
                        help="set channels directly, for example 1=255,4=255")
    args = parser.parse_args(argv)

    uses_color = not (args.color is None and args.strobe is None)
    if [uses_color, args.sound, args.raw is not None].count(True) != 1:
        parser.error("give one of: COLOR and/or --strobe, --sound, --raw")
    if args.brightness is not None and not uses_color:
        parser.error("--brightness only works with a COLOR or --strobe")
    return args


def main():
    args = parse_args()
    levels = choose_levels(args)

    try:
        frame = build_frame(levels, args.address)
        port = args.port or find_port()
        shown = ", ".join(f"{c}={v}" for c, v in sorted(levels.items()))
        print(f"Sending {shown} at address {args.address} on {port}"
              + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
        send(port, lambda: frame, args.time)
    except KeyboardInterrupt:
        print()
    except ImportError:
        sys.exit("light.py: pyserial is not installed for this Python; "
                 "see README.md")
    except (OSError, ValueError) as error:  # includes serial.SerialException
        sys.exit(f"light.py: {error}")


if __name__ == "__main__":
    main()
