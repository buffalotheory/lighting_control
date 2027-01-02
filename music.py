#!/usr/bin/env python3
"""Make a DMX light's brightness follow the sound at the computer's microphone."""

import argparse
import math
import sys
import threading
import time

import light

# --- Response tuning --------------------------------------------------------
RANGE_DB = 24        # difference between the quietest and loudest sound shown
FADE_SECONDS = 0.25  # how slowly the light fades after a sound (rise is instant)
CONTRAST = 2         # above 1, quiet passages look darker and beats stand out
# ----------------------------------------------------------------------------

BLOCK_SIZE = 1024    # audio samples per measurement, about 21 ms at 48 kHz
SILENCE_DB = -120
SILENCE_WARNING_SECONDS = 3
METER_WIDTH = 30

if sys.platform == "darwin":
    SILENCE_ADVICE = ("Check System Settings > Privacy & Security > Microphone "
                      "for your terminal app")
else:
    SILENCE_ADVICE = ("Check that sound is playing, and choose the source on "
                      "the Recording tab of pavucontrol while this is running")


class Listener:
    """Keeps the loudest volume heard since it was last asked."""

    def __init__(self):
        self.lock = threading.Lock()
        self.loudest = 0.0
        self.heard_anything = False

    def callback(self, samples, frames, time_info, status):
        volume = float(samples.std())  # RMS volume, ignoring any DC offset
        with self.lock:
            self.loudest = max(self.loudest, volume)
            self.heard_anything = self.heard_anything or volume > 0

    def take_db(self):
        """Return the loudest volume since the last call, in dB (0 = maximum)."""
        with self.lock:
            volume, self.loudest = self.loudest, 0.0
        return max(SILENCE_DB, 20 * math.log10(volume)) if volume else SILENCE_DB


class Follower:
    """Turns volumes into a 0-1 intensity that rises at once and fades slowly."""

    def __init__(self, sensitivity):
        # Volume that gives full brightness: -5.5 dB at 1, -30 at 50, -55 at 100
        self.full_db = -5 - sensitivity / 2
        self.position = 0.0

    def update(self, db, elapsed):
        target = min(1.0, max(0.0, 1 + (db - self.full_db) / RANGE_DB))
        faded = self.position * math.exp(-elapsed / FADE_SECONDS)
        self.position = max(target, faded)
        return self.position ** CONTRAST


def show_meter(db, brightness):
    bar = "#" * round(brightness / 100 * METER_WIDTH)
    print(f"\r{db:6.0f} dB [{bar:<{METER_WIDTH}}] {brightness:3.0f}% ",
          end="", flush=True)


def parse_device(text):
    return int(text) if text.isdecimal() else text


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Make a DMX light's brightness follow the sound at the "
                    "computer's microphone.",
        epilog=f"Color names: {', '.join(light.COLORS)}")
    parser.add_argument("color", nargs="?", type=light.parse_color,
                        metavar="COLOR",
                        help="color name or hex value such as '#FF8800'")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        default=50, metavar="1-100",
                        help="higher reacts to quieter sound (default: 50)")
    parser.add_argument("-m", "--min", type=light.parse_brightness, default=0,
                        metavar="PERCENT",
                        help="brightness during silence (default: 0)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-d", "--device", type=parse_device,
                        help="microphone number or name (default: system input)")
    parser.add_argument("-l", "--list-devices", action="store_true",
                        help="list audio devices and exit")
    parser.add_argument("-a", "--address", type=light.parse_address, default=1,
                        help="light's DMX start address (default: 1)")
    parser.add_argument("-p", "--port",
                        help=f"serial port (default: the only {light.PORT_PATTERN})")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    args = parser.parse_args(argv)

    if args.color is None and not args.list_devices:
        parser.error("give a COLOR")
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    listener = Listener()
    follower = Follower(args.sensitivity)
    meter = sys.stdout.isatty()
    started = previous = time.monotonic()
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        db = listener.take_db()
        intensity = follower.update(db, now - previous)
        previous = now
        brightness = args.min + (args.brightness - args.min) * intensity

        if (not warned and not listener.heard_anything
                and now - started > SILENCE_WARNING_SECONDS):
            warned = True
            print(f"\nNo sound at all from the audio input. {SILENCE_ADVICE}, "
                  "or choose another input with --device.", file=sys.stderr)
        if meter:
            show_meter(db, brightness)
        return light.build_frame(light.color_levels(args.color, brightness),
                                 args.address)

    light.build_frame(light.color_levels(args.color, 0), args.address)  # check
    port = args.port or light.find_port()
    with sounddevice.InputStream(device=args.device, channels=1,
                                 blocksize=BLOCK_SIZE, dtype="float32",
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
        sys.exit(f"music.py: {error}; see README.md for setup")

    if args.list_devices:
        print(sounddevice.query_devices())
        return
    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"\nmusic.py: {error}")
    print()


if __name__ == "__main__":
    main()
