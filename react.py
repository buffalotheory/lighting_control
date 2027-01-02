#!/usr/bin/env python3
"""Drive a DMX light's color and brightness from the energy and beat of music."""

import argparse
import math
import sys
import threading
import time

import flow
import light
import music

# --- Color movement ---------------------------------------------------------
# Each pair is (calm music, energetic music); the light moves between the two.
DRIFT_SECONDS = (120, 20)   # time for one trip through the palette, without beats
BEAT_KICK = (0.01, 0.05)    # share of the palette that each beat jumps ahead
SMOOTH_SECONDS = (0.7, 0.2) # how gently brightness follows the sound
GLIDE_SECONDS = 0.15        # how softly the color moves when a beat kicks it

# --- Energy: half loudness, half beats --------------------------------------
LOUDNESS_SECONDS = 2        # period over which loudness is averaged
LOUDNESS_RANGE_DB = 12      # this far below the loudest music counts as calm
LOUDEST_FALL_DB = 0.05      # how fast the memory of the loudest fades, per second
BUSY_BEATS = 2              # beats per second that count as fully energetic
BUSY_SECONDS = 4            # period over which beats are counted

# --- Beat detection ---------------------------------------------------------
BASS_HZ = (30, 180)
BEAT_RATIO = 2.6            # how far bass must rise above its recent average
BASS_AVERAGE_SECONDS = 1.5
BEAT_GAP_SECONDS = 0.2      # shortest time between beats
QUIETEST_BEAT_DB = -60
# ----------------------------------------------------------------------------

WINDOW = 2048               # audio samples examined for bass, about 43 ms
METER_WIDTH = 20


def between(pair, amount):
    """Return the value that lies the given amount (0-1) between a pair."""
    return pair[0] + (pair[1] - pair[0]) * amount


def share(elapsed, seconds):
    """Return how much of a gap to close in one step of smoothing."""
    return 1 - math.exp(-elapsed / seconds)


def to_db(power):
    return max(music.SILENCE_DB, 10 * math.log10(power)) if power > 0 \
        else music.SILENCE_DB


class Listener:
    """Measures the volume and bass of incoming sound."""

    def __init__(self):
        import numpy
        self.numpy = numpy
        self.window = numpy.zeros(WINDOW)
        self.shape = numpy.hanning(WINDOW)
        self.lock = threading.Lock()
        self.latest = (0.0, 0.0)
        self.fresh = False
        self.heard_anything = False

    def set_rate(self, rate):
        hz = self.numpy.fft.rfftfreq(WINDOW, 1 / rate)
        self.bass_bins = (hz >= BASS_HZ[0]) & (hz <= BASS_HZ[1])

    def callback(self, samples, frames, time_info, status):
        sound = samples[:, 0]
        self.window = self.numpy.concatenate((self.window, sound))[-WINDOW:]
        spectrum = self.numpy.fft.rfft(self.window * self.shape)
        bass = float((abs(spectrum[self.bass_bins]) ** 2).sum())
        power = float(sound.var())
        with self.lock:
            if self.fresh:  # keep the strongest since the last take
                power = max(power, self.latest[0])
                bass = max(bass, self.latest[1])
            self.latest = (power, bass)
            self.fresh = True
            self.heard_anything = self.heard_anything or power > 0

    def take(self):
        """Return (power, bass) since the last call, or the last known values."""
        with self.lock:
            self.fresh = False
            return self.latest


class BeatFinder:
    """Spots moments when the bass jumps above its recent average."""

    def __init__(self):
        self.average = 0.0
        self.since_beat = BEAT_GAP_SECONDS
        self.ready = True

    def update(self, bass, db, elapsed):
        self.since_beat += elapsed
        beat = (self.ready and db > QUIETEST_BEAT_DB
                and bass > self.average * BEAT_RATIO
                and self.since_beat >= BEAT_GAP_SECONDS)
        if beat:
            self.since_beat = 0.0
            self.ready = False
        elif bass < self.average * (1 + BEAT_RATIO) / 2:
            self.ready = True
        self.average += (bass - self.average) * share(elapsed,
                                                      BASS_AVERAGE_SECONDS)
        return beat


class Energy:
    """Rates the music from 0 (calm) to 1 (energetic)."""

    def __init__(self, sensitivity):
        self.automatic = sensitivity is None
        # Averages run lower than the peaks that sensitivity refers to.
        self.loudest = (flow.AUTO_LOWEST_DB if self.automatic
                        else -11 - sensitivity / 2)
        self.power = 0.0
        self.beat_rate = 0.0

    def update(self, power, beat, elapsed):
        self.power += (power - self.power) * share(elapsed, LOUDNESS_SECONDS)
        loudness = to_db(self.power)
        if self.automatic:
            self.loudest = max(loudness, flow.AUTO_LOWEST_DB,
                               self.loudest - LOUDEST_FALL_DB * elapsed)
        self.beat_rate *= math.exp(-elapsed / BUSY_SECONDS)
        if beat:
            self.beat_rate += 1 / BUSY_SECONDS

        loud = 1 + (loudness - self.loudest) / LOUDNESS_RANGE_DB
        busy = self.beat_rate / BUSY_BEATS
        return (min(1, max(0, loud)) + min(1, busy)) / 2


class Reactor:
    """Turns sound into a palette position and a 0-1 brightness."""

    def __init__(self, sensitivity, speed):
        self.speed = speed
        self.beats = BeatFinder()
        self.energy_meter = Energy(sensitivity)
        self.swell = flow.Swell(sensitivity, SMOOTH_SECONDS[0])
        self.goal = self.position = 0.0
        self.energy = 0.0
        self.beat = False

    def update(self, power, bass, elapsed):
        db = to_db(power)
        self.beat = self.beats.update(bass, db, elapsed)
        self.energy = self.energy_meter.update(power, self.beat, elapsed)

        # Moving between rates, not durations, makes the speed change evenly.
        rate = between([1 / seconds for seconds in DRIFT_SECONDS], self.energy)
        self.goal += rate * self.speed * elapsed
        if self.beat:
            self.goal += between(BEAT_KICK, self.energy) * self.speed
        self.position += (self.goal - self.position) * share(elapsed,
                                                             GLIDE_SECONDS)

        self.swell.smooth = between(SMOOTH_SECONDS, self.energy)
        return self.position % 1, self.swell.update(db, elapsed)


def show_meter(reactor, db, brightness):
    bar = "#" * round(reactor.energy * METER_WIDTH)
    print(f"\r{db:5.0f} dB  energy [{bar:<{METER_WIDTH}}]  "
          f"{'BEAT' if reactor.beats.since_beat < 0.12 else '    '}  "
          f"brightness {brightness:3.0f}% ", end="", flush=True)


def parse_colors(text):
    return flow.SPECTRUM if text == "spectrum" else flow.parse_palette(text)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Drive a DMX light from music: colors change faster as the "
                    "music gets louder and busier, and each beat pushes them on.")
    parser.add_argument("palette", nargs="?", type=parse_colors,
                        default="aurora", metavar="PALETTE",
                        help="palette name (such as aurora, forest, cold or "
                             "warm), palette file, or spectrum (default: aurora)")
    parser.add_argument("-f", "--speed", type=light.parse_seconds, default=1,
                        metavar="FACTOR",
                        help="how fast colors change; 2 is twice as fast, 0.5 "
                             "half as fast (default: 1)")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music)")
    parser.add_argument("-m", "--min", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="brightness during silence (default: a quarter "
                             "of --brightness)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-e", "--balance", type=flow.parse_balance,
                        default=flow.BALANCE, metavar="R,G,B",
                        help="as for flow.py (default: "
                             f"{','.join(map(str, flow.BALANCE))})")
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
    if args.min is None:
        args.min = args.brightness / 4
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    colors = flow.even_out(args.palette, args.balance)
    listener = Listener()
    reactor = Reactor(args.sensitivity, args.speed)
    meter = sys.stdout.isatty()
    started = previous = time.monotonic()
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        power, bass = listener.take()
        position, intensity = reactor.update(power, bass, now - previous)
        previous = now
        brightness = args.min + (args.brightness - args.min) * intensity

        if (not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            print(f"\nNo sound at all from the audio input. "
                  f"{music.SILENCE_ADVICE}, or choose another input with "
                  "--device.", file=sys.stderr)
        if meter:
            show_meter(reactor, to_db(power), brightness)
        color = flow.color_at(position, colors)
        return light.build_frame(light.color_levels(color, brightness),
                                 args.address)

    light.build_frame(light.color_levels((0, 0, 0), 0), args.address)  # check
    port = args.port or light.find_port()
    stream = sounddevice.InputStream(device=args.device, channels=1,
                                     blocksize=music.BLOCK_SIZE,
                                     dtype="float32", callback=listener.callback)
    listener.set_rate(stream.samplerate)
    with stream:
        print(f"Listening; sending to address {args.address} on {port}"
              + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
        light.send(port, next_frame, args.time)


def main():
    args = parse_args()
    try:
        import numpy  # noqa: F401
        import serial  # noqa: F401
        import sounddevice
    except ImportError as error:
        sys.exit(f"react.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"\nreact.py: {error}")
    print()


if __name__ == "__main__":
    main()
