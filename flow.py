#!/usr/bin/env python3
"""Flow a DMX light through the spectrum while its brightness follows the music."""

import argparse
import sys
import time

import light
import music

# --- Color balance ----------------------------------------------------------
# Level of red, green and blue, in percent, at which each looks equally bright.
# These are estimates: LEDs and eyes differ, so adjust them with --balance.
BALANCE = (70, 45, 100)
# ----------------------------------------------------------------------------


def parse_balance(text):
    """Turn '70,45,100' into (70.0, 45.0, 100.0)."""
    parts = text.split(",")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("use RED,GREEN,BLUE, such as 70,45,100")
    return tuple(light.parse_brightness(part) for part in parts)


def spectrum_color(position, balance):
    """Return (red, green, blue) for a position in the cycle, from 0 to 1.

    Neighboring colors are crossfaded so that their shares always add up to 1.
    With balanced colors, that keeps the overall brightness steady.
    """
    step, fade = divmod(position * 3, 1)
    current = int(step) % 3
    shares = [0.0, 0.0, 0.0]
    shares[current] = 1 - fade
    shares[(current + 1) % 3] = fade
    return tuple(255 * share * level / 100
                 for share, level in zip(shares, balance))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Flow a DMX light through the spectrum while its brightness "
                    "follows the sound at the computer's microphone.")
    parser.add_argument("-c", "--cycle", type=light.parse_seconds, default=60,
                        metavar="SECONDS",
                        help="time for one trip through the spectrum "
                             "(default: 60)")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        default=50, metavar="1-100",
                        help="higher reacts to quieter sound (default: 50)")
    parser.add_argument("--min", type=light.parse_brightness, default=20,
                        metavar="PERCENT",
                        help="brightness during silence (default: 20)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("--balance", type=parse_balance, default=BALANCE,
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
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    listener = music.Listener()
    follower = music.Follower(args.sensitivity)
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
        color = spectrum_color((now - started) / args.cycle % 1, args.balance)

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
