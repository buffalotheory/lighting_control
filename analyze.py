#!/usr/bin/env python3
"""Show the bass, midrange and highs of music in separate colors of a DMX light."""

import argparse
import collections
import math
import os
import shutil
import sys
import threading
import time

import flow
import light
import music
import react

# --- The three ranges of sound ----------------------------------------------
NAMES = ("bass", "mid", "high")
# The gaps between the ranges are deliberate: they keep them apart.
RANGES_HZ = {"bass": (40, 200),       # bass guitar, kick drum
             "mid": (300, 3000),      # vocals, but also guitar, piano and snare
             "high": (6000, 16000)}   # cymbals, hi-hats
COLORS = ("red", "green", "blue")

# --- Presets -----------------------------------------------------------------
# Used for any option not given on the command line. "min" is for full
# brightness, and is scaled down with --brightness.
DEFAULTS = {"smooth": 20, "separation": 50, "min": 10}
PRESETS = {
    "ambient": {"smooth": 80, "min": 25},
}

# --- Response, one value for each range -------------------------------------
FADE_SECONDS = (0.2, 0.4, 0.12)   # how slowly each color fades after a sound
RISE_SECONDS = (0.02, 0.08, 0.01) # how quickly it appears
GLOW = (0.6, 0.75, 0.45)          # share for steady sound; the rest is for hits
RANGE_DB = 18                     # from the quietest to the loudest sound shown
CONTRAST = 1.5                    # above 1, loud sounds stand out more
HIT_DB = 10                       # a rise this far above the average is a full hit
HIT_AVERAGE_SECONDS = 0.5
MOST_SEPARATION = 6               # how strongly 100 holds back the weaker ranges
SMOOTH = 20                       # the --smooth that uses the times above
SLOWEST = 20                      # at 100, the times above are this much longer
BLEND_SECONDS = 0.25              # sound that sets a slow color; also gets longer

# --- Flash limit ------------------------------------------------------------
# Several large flashes a second can trigger seizures in people with
# photosensitive epilepsy. Don't set FLASH_GAP_SECONDS below 0.34.
FLASH_GAP_SECONDS = 0.35          # shortest time between large flashes of a color
SMALL_SWING = 0.15                # changes up to this size aren't limited

# --- Sensitivity ------------------------------------------------------------
CHANNEL_DB = 0.3                  # effect of one step of --bass, --mid or --high
TYPICAL_DB = (-4, -5, -22)        # each range's usual share of the music's volume
# Automatic: the volume treated as "loud" follows the music in each range.
AUTO_RISE_SECONDS = 0.5           # how quickly it adapts to louder music
AUTO_FALL_DB = 0.75               # and to quieter music, per second
AUTO_LOWEST_DB = -50              # lowest until the background noise is known
AUTO_KNOWN_DB = -75               # lowest once it is known
WEAKEST_DB = (-35, -35, -42)      # a range this far below the whole is left dark

# --- Background noise, such as a fan ----------------------------------------
NOISE_SECONDS = 5                 # length of sound that is judged
STEADY_DB = (1.5, 0.6, 0.5)       # noise varies less than this in each range,
STILL_SPECTRUM = 0.3              # its spectrum changes less than this,
SMOOTH_SPECTRUM = 0.8             # and it has no notes, which are sharp peaks
NOISE_FALL_SECONDS = 0.5          # how quickly it's forgotten when it gets quieter
ABOVE_NOISE_DB = 7                # sound must rise this far above the noise to show
# ----------------------------------------------------------------------------

WINDOW_SECONDS = 2048 / 48000     # length of sound examined at a time
TONE_HZ = (40, 2000)              # where to look for notes, and for changes
NOTES_HZ = 200                    # notes stand out as sharp peaks above this
METER_SECONDS = 1 / 15
WIDEST_BAR = 40


def clip(value):
    return min(1.0, max(0.0, value))


class Listener:
    """Measures the strength of each range of incoming sound."""

    def __init__(self, ranges):
        import numpy
        self.numpy = numpy
        self.ranges = ranges
        self.lock = threading.Lock()
        self.powers = [0.0] * len(ranges)
        self.total = 0.0
        self.tones = None
        self.fresh = False
        self.heard_anything = False

    def set_rate(self, rate):
        np = self.numpy
        for name, (low, high) in zip(NAMES, self.ranges):
            if low >= 0.45 * rate:
                raise ValueError(f"this input only carries sound up to "
                                 f"{rate / 2:.0f} Hz, too low for --{name}-range "
                                 f"{low:g}-{high:g}")
        size = max(music.BLOCK_SIZE,
                   2 ** round(math.log2(rate * WINDOW_SECONDS)))
        self.window = np.zeros(size)
        self.shape = np.hanning(size)
        # Makes the powers of all ranges add up to the sound's mean square.
        self.scale = 2 / (size * float((self.shape ** 2).sum()))
        hz = np.fft.rfftfreq(size, 1 / rate)
        self.bins = []
        for low, high in self.ranges:
            bins = (hz >= low) & (hz <= high)
            if not bins.any():  # a very narrow range: use the nearest bin
                bins[abs(hz - (low + high) / 2).argmin()] = True
            self.bins.append(bins)
        self.tone_bins = (hz >= TONE_HZ[0]) & (hz <= TONE_HZ[1])
        self.tone_hz = hz[self.tone_bins]

    def callback(self, samples, frames, time_info, status):
        np = self.numpy
        sound = samples[:, 0]
        self.window = np.concatenate((self.window, sound))[-len(self.window):]
        shaped = (self.window - self.window.mean()) * self.shape
        spectrum = abs(np.fft.rfft(shaped)) ** 2 * self.scale
        powers = [float(spectrum[bins].sum()) for bins in self.bins]
        total = float(sound.var())
        with self.lock:
            if self.fresh:  # keep the strongest since the last take
                powers = [max(pair) for pair in zip(powers, self.powers)]
                total = max(total, self.total)
            self.powers, self.total = powers, total
            self.tones = spectrum[self.tone_bins]
            self.fresh = True
            self.heard_anything = self.heard_anything or total > 0

    def take(self):
        """Return (powers, total, tones) since the last call.

        Without new sound, the last powers are repeated and tones is None.
        """
        with self.lock:
            tones = self.tones if self.fresh else None
            self.fresh = False
            return self.powers, self.total, tones


class Noise:
    """Learns the steady background noise in each range."""

    def __init__(self, tone_hz, ranges):
        import numpy
        self.numpy = numpy
        self.first_note = int((tone_hz < NOTES_HZ).sum())
        self.tone_bins = [(tone_hz >= low) & (tone_hz <= high)
                          for low, high in ranges]
        self.db = [music.SILENCE_DB] * len(NAMES)
        self.learned = False
        self.moments = collections.deque()
        self.clock = self.checked = 0.0

    def update(self, powers, tones, elapsed):
        self.clock += elapsed
        if tones is not None:
            self.moments.append((self.clock, powers, tones))
        while self.moments and self.moments[0][0] < self.clock - NOISE_SECONDS:
            self.moments.popleft()
        amount = react.share(elapsed, NOISE_FALL_SECONDS)
        self.db = [level + min(0, react.to_db(power) - level) * amount
                   for level, power in zip(self.db, powers)]
        if self.clock - self.checked >= 0.25:
            self.checked = self.clock
            self.learn()

    def learn(self):
        """Take the last few seconds as noise if they were steady throughout."""
        np = self.numpy
        if (len(self.moments) < 40
                or self.moments[-1][0] - self.moments[0][0] < 0.9 * NOISE_SECONDS):
            return
        _, powers, spectra = zip(*self.moments)
        powers = np.array(powers)
        levels = [react.to_db(power) for power in powers.mean(axis=0)]
        changes = [np.std([react.to_db(power) for power in part])
                   for part in zip(*(part.mean(axis=0)
                                     for part in np.array_split(powers, 10)))]
        heights = np.array([np.log(part.mean(axis=0) + 1e-20)
                            for part in np.array_split(np.array(spectra), 8)])
        movement = heights.var(axis=0)

        if (movement.mean() ** 0.5 < STILL_SPECTRUM
                and all(change < steady
                        for change, steady in zip(changes, STEADY_DB))
                and self.sharpness(heights.mean(axis=0)) < SMOOTH_SPECTRUM):
            self.db = levels
            self.learned = True
            return
        # Noise with a changing tone was really music: forget it.
        for i, bins in enumerate(self.tone_bins):
            if (bins.any() and levels[i] < self.db[i] + 2
                    and movement[bins].mean() ** 0.5 > 1.3 * STILL_SPECTRUM):
                self.db[i] = music.SILENCE_DB

    def sharpness(self, heights):
        """Return how far a spectrum's peaks stand out from their surroundings."""
        np = self.numpy
        heights = heights[self.first_note:]
        if len(heights) < 9:
            return 0.0
        around = np.convolve(np.pad(heights, 4, "edge"), np.full(9, 1 / 9), "valid")
        return float((heights - around).std())


class Levels:
    """Finds the volume at which each range counts as loud."""

    def __init__(self, sensitivity, boosts):
        self.automatic = sensitivity is None
        base = AUTO_LOWEST_DB if self.automatic else -5 - sensitivity / 2
        self.whole = base
        self.full = [base + typical for typical in TYPICAL_DB]
        self.boosts = boosts

    def adapt(self, dbs, whole_db, noise, elapsed):
        if not self.automatic:
            return
        base = AUTO_KNOWN_DB if noise.learned else AUTO_LOWEST_DB
        self.whole = max(base, self.follow(self.whole, whole_db, elapsed))
        for i, db in enumerate(dbs):
            self.full[i] = max(base + TYPICAL_DB[i], self.whole + WEAKEST_DB[i],
                               noise.db[i] + ABOVE_NOISE_DB + RANGE_DB / 2,
                               self.follow(self.full[i], db, elapsed))

    @staticmethod
    def follow(level, db, elapsed):
        if db > level:
            return level + (db - level) * react.share(elapsed, AUTO_RISE_SECONDS)
        return level - AUTO_FALL_DB * elapsed

    def limits(self, i, noise):
        """Return the volumes shown as nothing and as full."""
        full = self.full[i] - self.boosts[i]
        nothing = max(full - RANGE_DB, noise.db[i] + ABOVE_NOISE_DB)
        return nothing, max(full, nothing + 3)


class FlashLimit:
    """Lets a color rise at once, but not flash more often than is allowed."""

    def __init__(self, rise, fade, slowness):
        self.rise = rise * slowness
        self.fade = fade * slowness
        # A slow rise would miss short sounds, so they are held for a while.
        self.hold = self.fade * max(0, 1 - 1 / slowness)
        self.held = self.value = self.low = self.peak = 0.0
        self.since_flash = FLASH_GAP_SECONDS

    def update(self, target, elapsed):
        self.since_flash += elapsed
        if self.hold:
            self.held = max(target, self.held * math.exp(-elapsed / self.hold))
            target = self.held
        if target >= self.value:
            self.value += (target - self.value) * react.share(elapsed, self.rise)
        else:
            lowest = target
            if self.since_flash < FLASH_GAP_SECONDS:
                lowest = max(target, self.peak - SMALL_SWING)
            faded = self.value * math.exp(-elapsed / self.fade)
            self.value = min(self.value, max(lowest, faded))
        self.low = min(self.low, self.value)
        if self.value > self.low + SMALL_SWING:  # a large rise
            self.low = self.peak = self.value
            self.since_flash = 0.0
        elif self.since_flash < FLASH_GAP_SECONDS:
            self.peak = max(self.peak, self.value)
        return self.value


class Analyzer:
    """Turns the strength of each range into a 0-1 amount of its color."""

    def __init__(self, sensitivity, channels, separation, smooth, noise):
        self.on = [channel > 0 for channel in channels]
        boosts = [(channel - 50) * CHANNEL_DB for channel in channels]
        self.levels = Levels(sensitivity, boosts)
        self.noise = noise
        self.power = separation / 100 * MOST_SEPARATION
        self.average = [None] * len(NAMES)
        slowness = SLOWEST ** ((smooth - SMOOTH) / (100 - SMOOTH))
        self.limits = [FlashLimit(*times, slowness)
                       for times in zip(RISE_SECONDS, FADE_SECONDS)]
        self.blend_seconds = BLEND_SECONDS * slowness
        self.blend = max(0, 1 - 1 / slowness)  # 0 at the default --smooth
        self.usual = [0.0] * len(NAMES)
        self.blend_limits = [FlashLimit(*times, 1)
                             for times in zip(RISE_SECONDS, FADE_SECONDS)]
        self.dbs = [music.SILENCE_DB] * len(NAMES)
        self.heard = [0.0] * len(NAMES)
        self.hits = [0.0] * len(NAMES)

    def update(self, powers, total, tones, elapsed):
        self.noise.update(powers, tones, elapsed)
        self.dbs = [react.to_db(power) for power in powers]
        self.levels.adapt(self.dbs, react.to_db(total), self.noise, elapsed)
        for i, db in enumerate(self.dbs):
            self.heard[i] = self.listen(i, db, elapsed) if self.on[i] else 0.0

        strongest = max(self.heard)
        targets = [value * (value / strongest) ** self.power if strongest else 0.0
                   for value in self.heard]
        shown = [limit.update(target, elapsed)
                 for limit, target in zip(self.limits, targets)]
        return self.keep_color(shown, targets, elapsed) if self.blend else shown

    def keep_color(self, shown, targets, elapsed):
        """Stop slowly fading colors from piling up into white.

        The brightness stays, but the color follows the average of each range.
        """
        amount = react.share(elapsed, self.blend_seconds)
        self.usual = [usual + (target - usual) * amount
                      for usual, target in zip(self.usual, targets)]
        most = max(self.usual) or 1.0
        brightness = max(shown)
        blended = [value + (brightness * (usual / most) ** (1 + self.power / 3)
                            - value) * self.blend
                   for value, usual in zip(shown, self.usual)]
        # Blending can add flashes of its own, so limit them again.
        return [limit.update(value, elapsed)
                for limit, value in zip(self.blend_limits, blended)]

    def listen(self, i, db, elapsed):
        """Return 0-1 for one range: part steady sound, part sudden hits."""
        nothing, full = self.levels.limits(i, self.noise)
        db = max(db, nothing)
        if self.average[i] is None:
            self.average[i] = db
        usual = max(self.average[i], nothing)
        self.hits[i] = clip((db - usual) / HIT_DB)
        self.average[i] = usual + (db - usual) * react.share(elapsed,
                                                             HIT_AVERAGE_SECONDS)
        steady = clip((db - nothing) / (full - nothing)) ** CONTRAST
        return steady * (GLOW[i] + (1 - GLOW[i]) * self.hits[i])


class Mixer:
    """Mixes the ranges' colors, and holds a dim color during silence."""

    def __init__(self, colors, on, lowest, highest):
        self.colors = colors
        self.lowest = lowest / 100
        self.highest = highest / 100
        self.resting = [1.0 if used else 0.0 for used in on]

    def mix(self, shown):
        """Return (red, green, blue), 0-255, for the amount of each color."""
        strongest = max(shown)
        if strongest > 0.05:
            self.resting = [amount / strongest for amount in shown]
        amounts = [amount * self.highest for amount in shown]
        if strongest * self.highest < self.lowest:
            amounts = [amount * self.lowest for amount in self.resting]
        rgb = [sum(amount * color[part]
                   for amount, color in zip(amounts, self.colors))
               for part in range(3)]
        most = 255 * max(self.highest, self.lowest)
        scale = min(1, most / max(rgb)) if max(rgb) > 0 else 1
        return tuple(level * scale for level in rgb)


class Meter:
    """Draws a bar for each range, using only basic terminal codes.

    These work without a desktop: on a text console, over SSH and in tmux.
    """

    def __init__(self, ranges, colors, on):
        self.on = on
        self.labels = [f"{name:<4} {f'{low:g}-{high:g} Hz':>13}"
                       for name, (low, high) in zip(NAMES, ranges)]
        # The terminal's eight colors are numbered 1 red + 2 green + 4 blue.
        self.codes = [sum(bit for bit, level in zip((1, 2, 4), color)
                          if level > max(color) / 2) for color in colors]
        self.drawn = False
        self.wait = 0.0

    @staticmethod
    def usable():
        return sys.stdout.isatty() and os.environ.get("TERM", "dumb") != "dumb"

    def show(self, analyzer, shown, elapsed):
        self.wait -= elapsed
        if self.wait > 0:
            return
        self.wait = METER_SECONDS
        width = shutil.get_terminal_size().columns - 1  # never wrap a line
        bar_width = max(5, min(WIDEST_BAR, width - 46))
        lines = []
        for i, label in enumerate(self.labels):
            start = f"{label} {analyzer.dbs[i]:4.0f} dB ["
            filled = round(analyzer.heard[i] * bar_width)
            bar = "#" * filled + " " * (bar_width - filled)
            hit = "HIT" if analyzer.hits[i] > 0.5 and filled else "   "
            end = (f"] {hit} light {shown[i] * 100:3.0f}%" if self.on[i]
                   else "] off")
            start, bar = start[:width], bar[:max(0, width - len(start))]
            end = end[:max(0, width - len(start) - len(bar))]
            lines.append(f"\r{start}\033[1;3{self.codes[i]}m{bar}\033[0m{end}"
                         "\033[K")
        up = f"\033[{len(lines) - 1}A" if self.drawn else "\033[?25l"
        print(up + "\n".join(lines), end="", flush=True)
        self.drawn = True

    def close(self):
        """Leave the last bars in place, and show the cursor again."""
        if self.drawn:
            print("\033[?25h", flush=True)
            self.drawn = False


def parse_range(text):
    """Turn '40-200' into (40.0, 200.0)."""
    try:
        low, high = (float(part) for part in text.split("-"))
    except ValueError:
        low = high = 0
    if not 0 < low < high < float("inf"):
        raise argparse.ArgumentTypeError("use LOW-HIGH in Hz, such as 40-200")
    return low, high


def parse_channel(text):
    if not (text.isdecimal() and int(text) <= 100):
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 100")
    return int(text)


def parse_colors(text):
    """Turn 'red,green,blue' into three colors."""
    colors = [light.parse_color(part.strip()) for part in text.split(",")]
    if len(colors) != 3:
        raise argparse.ArgumentTypeError(
            "use BASS,MID,HIGH, such as red,green,blue")
    if not all(any(color) for color in colors):
        raise argparse.ArgumentTypeError(
            "black can't be used; turn a range off with 0, such as --mid 0")
    return colors


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Show the bass, midrange and highs of music in separate "
                    "colors of a DMX light.",
        epilog=f"Color names: {', '.join(light.COLORS)}")
    parser.add_argument("preset", nargs="?", choices=PRESETS, metavar="PRESET",
                        help="sets several of the options below, which can still "
                             f"be changed: {', '.join(PRESETS)}")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music, separately for each range)")
    for name in NAMES:
        parser.add_argument(f"-{name[0].upper()}", f"--{name}",
                            type=parse_channel, default=50, metavar="0-100",
                            help=f"sensitivity of the {name} range; 50 is "
                                 "normal, 0 is off (default: 50)")
    parser.add_argument("-x", "--separation", type=light.parse_brightness,
                        metavar="0-100",
                        help="how much the strongest range holds back the "
                             "others; higher gives purer colors, 0 a plain mix "
                             f"(default: {DEFAULTS['separation']})")
    parser.add_argument("-S", "--smooth", type=light.parse_brightness,
                        metavar="0-100",
                        help="how gently the colors change: 0 is the most "
                             "responsive, 100 a slow ambient glow (default: "
                             f"{DEFAULTS['smooth']})")
    parser.add_argument("-c", "--colors", type=parse_colors,
                        default=",".join(COLORS), metavar="BASS,MID,HIGH",
                        help="color names or hex values (default: "
                             f"{','.join(COLORS)})")
    for letter, name in zip("ijk", NAMES):
        low, high = RANGES_HZ[name]
        parser.add_argument(f"-{letter}", f"--{name}-range", type=parse_range,
                            default=(low, high), metavar="LOW-HIGH",
                            help=f"{name} range in Hz (default: {low}-{high})")
    parser.add_argument("-m", "--min", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="brightness during silence (default: a tenth of "
                             "--brightness)")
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
    args.channels = [getattr(args, name) for name in NAMES]
    args.ranges = [getattr(args, f"{name}_range") for name in NAMES]
    if not any(args.channels):
        parser.error("at least one of --bass, --mid and --high must be above 0")
    preset = {**DEFAULTS, **PRESETS.get(args.preset, {})}
    preset["min"] *= args.brightness / 100
    for option, value in preset.items():
        if getattr(args, option) is None:
            setattr(args, option, value)
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def run(args, sounddevice):
    listener = Listener(args.ranges)
    used = [channel > 0 for channel in args.channels]
    mixer = Mixer(flow.even_out(args.colors, args.balance), used,
                  args.min, args.brightness)
    meter = (Meter(args.ranges, args.colors, used) if Meter.usable()
             else None)
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        elapsed, previous = now - previous, now
        shown = analyzer.update(*listener.take(), elapsed)

        if (not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            if meter:
                meter.close()
            print(f"No sound at all from the audio input. "
                  f"{music.SILENCE_ADVICE}, or choose another input with "
                  "--device.", file=sys.stderr, flush=True)
        if meter:
            meter.show(analyzer, shown, elapsed)
        return light.build_frame(light.color_levels(mixer.mix(shown), 100),
                                 args.address)

    light.build_frame(light.color_levels((0, 0, 0), 0), args.address)  # check
    port = args.port or light.find_port()
    stream = sounddevice.InputStream(device=args.device, channels=1,
                                     blocksize=music.BLOCK_SIZE,
                                     dtype="float32", callback=listener.callback)
    listener.set_rate(stream.samplerate)
    analyzer = Analyzer(args.sensitivity, args.channels, args.separation,
                        args.smooth, Noise(listener.tone_hz, args.ranges))
    started = previous = time.monotonic()
    try:
        with stream:
            print(f"Listening; sending to address {args.address} on {port}"
                  + ("" if args.time else " (Ctrl-C to stop)"), flush=True)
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
        sys.exit(f"analyze.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"analyze.py: {error}")


if __name__ == "__main__":
    main()
