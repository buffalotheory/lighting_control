#!/usr/bin/env python3
"""Make a Eurolite LED BC-6 Beam Effect follow music at the computer's microphone.

Bass, midrange and highs each light their own beams, and the motor turns faster
in busier music and stops in silence.
"""

import argparse
import contextlib
import os
import re
import select
import shutil
import sys
import time

import analyze
import beam
import light
import music
import react

# --- Colors -----------------------------------------------------------------
# Which LEDs show bass, midrange and highs. Green includes the yellow LED, and
# blue the white one.
BEAMS = ("red", "green", "blue")
# ----------------------------------------------------------------------------

# --- Motor ------------------------------------------------------------------
MOTOR_RANGE = (20, 95)     # speeds for the calmest and the busiest music, 1-100
NOISY_SPEEDS = (75, 85)    # speeds between these are skipped; None skips none
SPEED_CHANGE = 10          # fastest change of speed, per second
# The speed follows how many new sounds, such as drum beats and notes, start
# each second, counted separately in bass, midrange and highs.
BUSY = (0.5, 6)            # new sounds per second for the two speeds above
HIT = (0.5, 0.25)          # strength of a new sound, and when the next can count
BUSY_SECONDS = 4           # how slowly the motor follows the music
# Music that gets quieter slows the motor too: fully at the second value.
QUIETER_DB = (16, 30)      # average volume, below the recent loudest
LOUDEST_FALL_DB = 0.25     # how fast the "recent loudest" is forgotten, per second

START_SECONDS = 0.4        # sound must last this long to start the motor,
STOP_SECONDS = 3           # and silence this long to stop it
HEARD = 0.05               # strength below which a range counts as silent
SILENT_DB = 25             # so far below the recent loudest is silence too

# The microphone can hear the motor, which could then keep itself going. When
# the sound gets much quieter, or has no new sounds, the motor pauses to listen.
CHECK_DB = 12              # how much quieter
CHECK_AFTER_SECONDS = 2    # how long the sound must have been like that
PAUSE_SECONDS = 1.2        # length of the pause
MOTOR_DB = 6               # a drop this large in the pause means it was the motor
CHECK_GAP_SECONDS = 30     # shortest time between pauses
# ----------------------------------------------------------------------------

KEYS = {key: action for key, action in beam.KEYS.items()
        if action in ("faster", "slower", "motor", "quit")}
KEYS.update({"a": "automatic", "A": "automatic"})


class Motor:
    """Chooses the motor speed from the music, unless the keys have set one."""

    def __init__(self, speeds, fixed=None):
        self.low, self.high = speeds
        self.fixed = fixed         # speed set by the user; None is automatic
        self.stopped = False       # by the m key
        self.speed = 0.0           # automatic speed, 0 while there is silence
        self.last_speed = fixed or self.low
        self.busy = 0.0            # new sounds per second
        self.ready = [True] * len(analyze.NAMES)
        self.loudest = music.SILENCE_DB
        self.level = self.usual = music.SILENCE_DB  # recent, and average volume
        self.sounding = self.silent = self.doubtful = 0.0  # seconds
        self.pause = 0.0           # seconds left of a pause to listen
        self.level_before = 0.0    # volume before that pause
        self.since_check = CHECK_GAP_SECONDS

    def update(self, heard, hits, db, elapsed):
        """Follow the strength and hits of each range, 0-1, and the volume."""
        self.measure(heard, hits, db, elapsed)
        if self.pause:
            self.pause = max(0.0, self.pause - elapsed)
            if not self.pause and self.level < self.level_before - MOTOR_DB:
                self.stop()
        elif self.silent >= STOP_SECONDS:
            self.stop()
        elif self.speed:
            self.approach(self.goal(), SPEED_CHANGE * elapsed)
            self.check(elapsed)
        elif self.sounding >= START_SECONDS:
            self.speed = float(self.low)
            self.usual = self.level
            self.since_check = self.doubtful = 0.0

    def measure(self, heard, hits, db, elapsed):
        self.loudest = max(db, self.loudest - LOUDEST_FALL_DB * elapsed)
        self.level += (db - self.level) * react.share(elapsed, 0.3)
        self.usual += (db - self.usual) * react.share(elapsed, BUSY_SECONDS)
        if max(heard) < HEARD or db < self.loudest - SILENT_DB:
            self.silent += elapsed
            if self.silent > START_SECONDS:  # not just a gap between notes
                self.sounding = 0.0
        else:
            self.silent = 0.0
            self.sounding += elapsed

        started = 0
        for i, hit in enumerate(hits):
            if heard[i] < HEARD or hit < HIT[1]:
                self.ready[i] = True
            elif hit > HIT[0] and self.ready[i]:
                self.ready[i] = False
                started += 1
        self.busy += started / BUSY_SECONDS
        self.busy -= self.busy * react.share(elapsed, BUSY_SECONDS)

    def goal(self):
        calm, busiest = BUSY
        busy = analyze.clip((self.busy - calm) / (busiest - calm))
        near, far = QUIETER_DB
        loud = analyze.clip((far - (self.loudest - self.usual)) / (far - near))
        return self.low + (self.high - self.low) * busy * loud

    def check(self, elapsed):
        """Pause the motor if the sound might only be the motor itself."""
        self.since_check += elapsed
        if self.level < self.loudest - CHECK_DB or self.busy < BUSY[0]:
            self.doubtful += elapsed
        else:
            self.doubtful = 0.0
        if (self.doubtful >= CHECK_AFTER_SECONDS
                and self.since_check >= CHECK_GAP_SECONDS):
            self.pause = PAUSE_SECONDS
            self.level_before = self.level
            self.since_check = self.doubtful = 0.0

    def stop(self):
        self.speed = self.sounding = self.busy = 0.0

    def approach(self, goal, most):
        """Move the speed towards the goal, jumping over the noisy speeds."""
        # An edge outside the chosen range of speeds can't be used.
        edges = [edge for edge in NOISY_SPEEDS or ()
                 if self.low <= edge <= self.high]
        bottom, top = NOISY_SPEEDS or (0, 0)
        if edges and bottom < goal < top:  # stay on this side of them
            goal = min(edges, key=lambda edge: abs(edge - self.speed))
        rising = goal > self.speed
        self.speed += min(most, max(-most, goal - self.speed))
        if edges and bottom < self.speed < top:
            self.speed = float(max(edges) if rising else min(edges))

    def current(self):
        """Return the speed to send to the light, 0-100."""
        if self.stopped:
            return 0
        if self.fixed is not None:
            return self.fixed
        return 0 if self.pause else round(self.speed)

    def press(self, action):
        if action == "automatic":
            self.fixed = None
            self.stopped = False
        elif action in ("faster", "slower"):
            if self.fixed is None:  # carry on from the automatic speed
                self.fixed = round(self.speed) or self.last_speed
            change = 1 if action == "faster" else -1
            self.fixed = min(100, max(0, self.fixed + change))
            self.last_speed = self.fixed or self.last_speed
        elif action == "motor":
            if self.fixed == 0:
                self.fixed = self.last_speed
                self.stopped = False
            else:
                self.stopped = not self.stopped

    def text(self):
        if self.stopped:
            return "motor stopped; m starts it"
        if self.fixed is not None:
            return (f"motor speed {self.fixed}, set by you; "
                    "a makes it automatic")
        if self.pause:
            return "motor pausing to listen"
        if self.speed:
            return f"motor speed {self.speed:.0f}, automatic"
        return "motor waiting for sound"


class Meter(analyze.Meter):
    """The bars of analyze.py, with the motor on a line below them."""

    def show(self, analyzer, shown, elapsed, text):
        due = self.wait <= elapsed
        if due and self.drawn:
            print("\033[1A", end="")
        super().show(analyzer, shown, elapsed)
        if due:
            width = shutil.get_terminal_size().columns - 1
            print(f"\n\r{text[:width]}\033[K", end="", flush=True)


@contextlib.contextmanager
def keyboard():
    """Give a function that returns the actions of the keys just pressed."""
    if not sys.stdin.isatty():
        yield lambda: []
        return
    import termios  # not available on Windows
    import tty
    source = sys.stdin.fileno()

    def pressed():
        if not select.select([source], [], [], 0)[0]:
            return []
        typed = os.read(source, 100).decode(errors="ignore")
        keys = re.findall(r"\x1b[\[O][0-9;]*[A-Za-z~]|.", typed, re.DOTALL)
        return [KEYS[key] for key in keys if key in KEYS]

    before = termios.tcgetattr(source)
    try:
        tty.setcbreak(source)  # report keys at once, without showing them
        yield pressed
    finally:
        termios.tcsetattr(source, termios.TCSADRAIN, before)


def light_levels(amounts, speed):
    """Return {channel: level} for three amounts of 0-255 and a motor speed."""
    levels = {**dict.fromkeys(range(1, 10), 0),
              beam.MODE_CHANNEL: beam.DMX_MODE, **beam.motor_levels(speed)}
    for name, amount in zip(BEAMS, amounts):
        levels[beam.COLOR_CHANNELS[name]] = min(255, max(0, round(amount)))
    return levels


def parse_speeds(text):
    """Turn '20-95' into (20, 95)."""
    low, _, high = text.partition("-")
    if not (low.isdecimal() and high.isdecimal()
            and 1 <= int(low) <= int(high) <= 100):
        raise argparse.ArgumentTypeError(
            "use SLOWEST-FASTEST, from 1 to 100, such as 20-95")
    return int(low), int(high)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Make a Eurolite LED BC-6 Beam Effect follow music: bass "
                    "lights the red beams, midrange green and yellow, highs "
                    "blue and white. The motor follows the music as well.",
        epilog="Keys: up/down arrow set the motor speed, a makes it automatic "
               "again, m stops or starts the motor, q quits.")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music, separately for each range)")
    for name in analyze.NAMES:
        parser.add_argument(f"-{name[0].upper()}", f"--{name}",
                            type=analyze.parse_channel, default=50,
                            metavar="0-100",
                            help=f"sensitivity of the {name} range; 50 is "
                                 "normal, 0 is off (default: 50)")
    parser.add_argument("-x", "--separation", type=light.parse_brightness,
                        default=analyze.DEFAULTS["separation"], metavar="0-100",
                        help="how much the strongest range dims the others "
                             "(default: %(default)s)")
    parser.add_argument("-S", "--smooth", type=light.parse_brightness,
                        default=analyze.DEFAULTS["smooth"], metavar="0-100",
                        help="how gently the colors change; 0 is the most "
                             "responsive (default: %(default)s)")
    motor = parser.add_mutually_exclusive_group()
    motor.add_argument("-R", "--motor", type=parse_speeds, default=MOTOR_RANGE,
                       metavar="SLOWEST-FASTEST",
                       help="range of the automatic motor speed (default: "
                            f"{MOTOR_RANGE[0]}-{MOTOR_RANGE[1]})")
    motor.add_argument("-r", "--rotate", type=beam.parse_rotation,
                       metavar="SPEED",
                       help="keep the motor at speed 1-100, or 0 for still")
    parser.add_argument("-m", "--min", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="brightness during silence (default: a tenth of "
                             "--brightness)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-d", "--device", type=music.parse_device,
                        help="microphone number or name (default: system input)")
    parser.add_argument("-a", "--address", type=light.parse_address,
                        default=beam.ADDRESS,
                        help="light's DMX start address (default: %(default)s)")
    parser.add_argument("-p", "--port",
                        help="serial port (default: the only adapter found)")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until Ctrl-C)")
    args = parser.parse_args(argv)
    args.channels = [getattr(args, name) for name in analyze.NAMES]
    if not any(args.channels):
        parser.error("at least one of --bass, --mid and --high must be above 0")
    if args.min is None:
        args.min = args.brightness / 10
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    ranges = [analyze.RANGES_HZ[name] for name in analyze.NAMES]
    used = [channel > 0 for channel in args.channels]
    listener = analyze.Listener(ranges)
    # One pure color for each range, so the mixer keeps the ranges apart.
    mixer = analyze.Mixer([(255, 0, 0), (0, 255, 0), (0, 0, 255)], used,
                          args.min, args.brightness)
    motor = Motor(args.motor, args.rotate)
    meter = (Meter(ranges, [light.COLORS[name] for name in BEAMS], used)
             if Meter.usable() else None)
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        elapsed, previous = now - previous, now
        powers, total, tones = listener.take()
        shown = analyzer.update(powers, total, tones, elapsed)
        motor.update(analyzer.heard, analyzer.hits, react.to_db(total), elapsed)
        for action in pressed():
            if action == "quit":
                raise KeyboardInterrupt
            motor.press(action)
            if not meter:
                print(motor.text(), flush=True)

        if (not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            if meter:
                meter.close()
            print(f"No sound at all from the audio input. "
                  f"{music.SILENCE_ADVICE}, or choose another input with "
                  "--device.", file=sys.stderr, flush=True)
        if meter:
            meter.show(analyzer, shown, elapsed, motor.text())
        return light.build_frame(light_levels(mixer.mix(shown), motor.current()),
                                 args.address)

    light.build_frame({9: 0}, args.address)  # check that all channels fit
    port = args.port or light.find_port()
    stream = sounddevice.InputStream(device=args.device, channels=1,
                                     blocksize=music.BLOCK_SIZE,
                                     dtype="float32", callback=listener.callback)
    listener.set_rate(stream.samplerate)
    analyzer = analyze.Analyzer(args.sensitivity, args.channels, args.separation,
                                args.smooth,
                                analyze.Noise(listener.tone_hz, ranges))
    try:
        with stream, keyboard() as pressed:
            print(f"Listening; sending to address {args.address} on {port}")
            if sys.stdin.isatty():
                print("Up/down arrow: set the motor speed   a: automatic speed\n"
                      "m: stop or start the motor           q: quit")
            sys.stdout.flush()
            started = previous = time.monotonic()
            light.send(port, next_frame, args.time)
    finally:
        if meter:
            meter.close()


def main():
    args = parse_args()
    try:
        import numpy  # noqa: F401
        import serial  # noqa: F401
        import sounddevice
    except ImportError as error:
        sys.exit(f"beamshow.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"beamshow.py: {error}")


if __name__ == "__main__":
    main()
