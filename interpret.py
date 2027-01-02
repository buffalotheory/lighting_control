#!/usr/bin/env python3
"""Experimental: color a DMX light by interpreting what kind of sound it hears.

Silence is white. Sound adds brightness and color: the louder, the more of both.
The hue comes from the tone of the sound, on a palette that depends on the scene:
speaking, music or quiet. Nothing changes with time alone, so similar sound gives
similar light.
"""

import argparse
import collections
import math
import sys
import time

import flow
import light
import music
import react

# --- Presets ----------------------------------------------------------------
# Used for any option not given on the command line. Besides the names of options,
# a preset can set tap_boost (dB added to sounds that aren't a voice, such as
# tapping, once nobody has spoken for a second), beat_lean, music_contrast,
# quiet_color (0-1, the most color in the quiet scene), hue_kick (how far each new
# sound moves the hue around the palette, as a share of it) and crowd (True to
# follow a room full of voices as a whole, instead of a single voice).
PRESETS = {
    "quiet-speaking": {
        "scene": "speaking", "vivid": 3, "min": 25, "tap_boost": 15,
        # Orange-red, rose, magenta, violet: far from white, even at the low end.
        "speaking": ["FF3200", "FF0050", "FF00C8", "7800FF"]},
    "quiet-music": {
        "scene": "music", "vivid": 3, "beat_lean": 0.25},
    "psychedelic": {
        "vivid": 5, "min": 15, "tap_boost": 15, "quiet_color": 1,
        "hue_kick": 0.15, "beat": 0.4, "white": "7800FF",
        "speaking": ["FF00C8", "FF3200", "FF8C00", "FF0050", "7800FF"],
        "music": ["FF0050", "FF6E00", "C8FF00", "00FF64", "00C8FF", "5A28FF",
                  "FF00DC"],
        "quiet": ["00FF96", "00C8FF", "7800FF", "FF00C8"]},
    "large-room": {
        "scene": "speaking", "crowd": True, "vivid": 2, "min": 30,
        # Amber, coral, rose, violet: chatter is warm, laughter and clapping cooler.
        "speaking": ["FF8C00", "FF5A28", "FF2878", "C828FF", "6446FF"]},
}

# --- Palettes ---------------------------------------------------------------
# Listed from low, dark tones to high, bright ones. Pure red, green or blue would
# dim everything else, because all colors are matched to the weakest one.
PALETTES = {
    "speaking": ["FF7800", "FF4050", "FF3090", "8C28FF"],  # amber, rose, violet
    "music": ["FF2800", "FF8C00", "B4FF00", "00FF50",      # the full spectrum
              "00DCFF", "2850FF", "A028FF"],
    "quiet": ["00DCA0", "00B4FF", "2850FF"],               # teal to blue
}
WHITE = "warm"               # color of silence
MOST_COLOR = {"speaking": 1, "music": 1, "quiet": 0.5}     # 0 white, 1 full color

# --- Tone: the pitches, in Hz, at the two ends of a palette -----------------
VOICE_HZ = (80, 280)         # pitch of a voice, for speaking
SOUND_HZ = (300, 2000)       # middle of all the sound, for music and quiet
TONE_SECONDS = 0.7           # how gently the hue follows the tone
BEAT_LEAN = 0.1              # how far a beat pushes the hue up in music
BEAT_LEAN_SECONDS = 0.25     # how quickly that push fades

# --- Hue kicks: only for presets with hue_kick ------------------------------
KICK_DB = 5                  # a sound this far above the recent average is new
KICK_AVERAGE_SECONDS = 0.5
KICK_CHANGE = 2.4            # with --intensity above 1, so is a change in tone this
                             # many times the usual, divided by the intensity
# Keep this above 0.33: more than 3 strong color changes a second can trigger
# seizures in people with photosensitive epilepsy.
KICK_GAP_SECONDS = 0.35
KICK_GLIDE_SECONDS = 0.15    # how softly the hue moves to its new place

# --- Amount of color --------------------------------------------------------
COLOR_RISE_SECONDS = 0.4
COLOR_EASE_SECONDS = 4       # easing off while the sound continues, but quieter
PAUSE_SECONDS = 2            # color is held through pauses up to this long
WHITEN_SECONDS = 2           # then fades; about 5 s until it is nearly white

# --- Level: measured once, then held ----------------------------------------
MEASURE_SECONDS = 8          # amount of sound to measure
VOICE_SECONDS = 0.1          # a pitch lasting this long is a voice, not a tap
HEADROOM_DB = 3              # room left above normal peaks for emphasis
STARTING_SENSITIVITY = 50    # used until the level has been measured

LOUDER_SECONDS = 4           # louder than ever for this long: measure again
NEW_SONG_SECONDS = 2         # music after a silence this long: measure again

# --- A room full of people: only for presets with crowd ----------------------
CROWD_SECONDS = 0.6          # averages out single words; laughter lasts longer
CROWD_USUAL_SECONDS = 3      # length of sound that shows how loud the room is
CROWD_DB = (8, 3)            # keep the room this far below full brightness
CROWD_START_DB = 8           # at first, assume the room can get this much louder
CROWD_RISE_SECONDS = 20      # slow, so that applause doesn't dim what follows
CROWD_FALL_DB = 1 / 60       # per second: a calmer room slowly regains its light
CROWD_TONE_SECONDS = 60      # the hue shows how the tone differs from this average
CROWD_PLACE = 0.3            # where in the palette the usual tone is
CROWD_OCTAVES = 1.2          # difference in tone that spans the palette

# --- Intensity: how --intensity enlarges changes ----------------------------
MOST_INTENSITY = 3
USUAL_SECONDS = 5            # changes are relative to the average over this time
INTENSE_ROOM_DB = 3          # lowers the average, leaving room for peaks
SWING_DB = 4                 # smaller swings are enlarged towards this
MOST_GAIN = 6                # but by no more than this

# --- Following a regular beat -----------------------------------------------
TEMPO_SECONDS = 8            # length of sound used to find the tempo
PULSE_PERIODS = (0.34, 1.0)   # 176 to 60 beats a minute; faster ones are halved
USUAL_PERIOD = 0.5           # between equally good tempos, prefer near this
REGULAR = (0.12, 0.3)        # regularity that counts as none, and as certain
EARLY_SECONDS = 0.2          # start each pulse early, so its peak is on the beat
PULSE_RISE_SECONDS = 0.12    # time from the start of a pulse to its peak
SURE_BEAT = 0.5              # certainty above which the beat moves the hue

# --- Extra drama for music ---------------------------------------------------
MUSIC_BOOST_DB = 4           # brighter peaks: treat music as this much louder
MUSIC_CONTRAST = 1.6         # deeper dips between beats; 1 is as speaking
MUSIC_COLOR = 0.5            # stronger color: lower is stronger, 1 is as speaking
MUSIC_DARKER = 0.8           # darker lows: share of the minimum brightness removed

# --- Background noise -------------------------------------------------------
# Steady noise, such as a fan, is learned and then subtracted from the sound.
UNKNOWN_DB = -50             # below this is silence, until the noise is learned
QUIETEST_DB = -70            # below this is always silence
FAINT_DB = 25                # so is anything this far below the measured level
ABOVE_NOISE_DB = 8           # sound must rise this far above the noise to count
STEADY_DB = 1.5              # loudness varying less than this may be noise
SMOOTH_SPECTRUM = 0.8        # up to this it's noise; notes have sharper peaks
NOISE_SECONDS = 2            # how long it must be steady
PAUSE_NOISE_SECONDS = 0.5    # the same, during a pause in other sound
STILL_SPECTRUM = 0.3         # up to this it's noise; music's spectrum changes more
STILL_SECONDS = 4            # length of sound used to judge that
LOUDER_NOISE_SECONDS = 5     # and it must last this long before noise is raised
EXCESS_DB = 2.5              # faint sound: bands above their noise by this average
NOISE_FALL_SECONDS = 0.5     # how quickly it's forgotten when it gets quieter
NOISE_MARGIN = 1.3           # subtract a little extra, since noise fluctuates

# --- Choosing the scene -----------------------------------------------------
JUDGE_SECONDS = 6            # length of sound that is judged
JUDGE_LEAST_SECONDS = 2.5    # least that is needed to leave the quiet scene
JUDGE_EVERY_SECONDS = 0.25
QUIET_SECONDS = 20           # silence before a pause becomes the quiet scene
SURE_SECONDS = 1.5           # smoothing of the judgement
SWITCH_AT = (0.35, 0.65)     # below: speaking; above: music; between: no change
RHYTHM = (0.3, 0.5)          # repetition that counts as none, and as a clear beat
GAPS = (0.03, 0.12)          # share of gaps typical of music, and of speech
GAP_DB = 10                  # this far below average is a gap
BEAT_PERIODS = (0.3, 1.0)    # seconds between beats: 200 to 60 a minute
SCENE_FADE_SECONDS = 1.5     # fade between scenes; nearly complete after 5 s
# ----------------------------------------------------------------------------

SCENES = tuple(PALETTES)
# Third-octave bands from 80 Hz to 8 kHz, for measuring tone.
BAND_EDGES = [80 * 2 ** (step / 3) for step in range(21)]
BAND_OCTAVES = [math.log2(low * high) / 2
                for low, high in zip(BAND_EDGES, BAND_EDGES[1:])]
NOTES_HZ = (80, 1500)        # where to look for the sharp peaks of notes
METER_WIDTH = 10


def ramp(value, ends):
    """Return how far a value lies between two ends, limited to 0-1."""
    return min(1, max(0, (value - ends[0]) / (ends[1] - ends[0])))


def pitch_ramp(hz, ends):
    return ramp(math.log2(hz), [math.log2(end) for end in ends])


def gradient_at(position, colors):
    """Return the color at 0-1 along a palette, from its first to its last."""
    step = position * (len(colors) - 1)
    index = min(int(step), max(0, len(colors) - 2))
    return mix(colors[index], colors[min(index + 1, len(colors) - 1)],
               step - index)


def mix(first, second, amount):
    return tuple(a + (b - a) * amount for a, b in zip(first, second))


class Listener(react.Listener):
    """Also measures bands of tone, a voice's pitch, and sudden new sound."""

    def __init__(self):
        super().__init__()
        self.blocks = []
        self.sound = (self.numpy.zeros(len(BAND_OCTAVES)), None, 0.0, 0.0)
        self.onset = 0.0
        self.bands = None

    def set_rate(self, rate):
        super().set_rate(rate)
        np = self.numpy
        self.rate = rate
        hz = np.fft.rfftfreq(react.WINDOW, 1 / rate)
        self.band_starts = np.searchsorted(hz, BAND_EDGES)
        self.note_bins = (hz > NOTES_HZ[0]) & (hz < NOTES_HZ[1])
        self.voice_bins = np.fft.rfftfreq(2 * react.WINDOW, 1 / rate) < 900
        self.lags = (int(rate / 400), int(rate / 70))
        own = np.fft.irfft(abs(np.fft.rfft(self.shape, 2 * react.WINDOW)) ** 2)
        self.shape_match = own[:self.lags[1] + 1] / own[0]

    def callback(self, samples, frames, time_info, status):
        super().callback(samples, frames, time_info, status)
        np = self.numpy
        shaped = (self.window - self.window.mean()) * self.shape
        power = abs(np.fft.rfft(shaped)) ** 2
        totals = np.concatenate(([0], np.cumsum(power)))
        bands = np.maximum(0, np.diff(totals[self.band_starts]))
        loudness = np.log(np.sqrt(bands) + 1e-3)
        onset = 0.0
        if self.bands is not None:
            onset = float(np.maximum(0, loudness - self.bands).mean())
        self.bands = loudness

        pitch, voiced = self.find_pitch(shaped)
        with self.lock:
            self.sound = (bands, power[self.note_bins], pitch, voiced)
            self.onset = max(self.onset, onset)
            self.blocks = self.blocks[-20:] + [(bands, frames / self.rate)]

    def find_pitch(self, shaped):
        """Return the pitch in Hz, and 0-1 for how clearly it is a pitch."""
        np = self.numpy
        spectrum = abs(np.fft.rfft(shaped, 2 * react.WINDOW)) ** 2
        match = np.fft.irfft(spectrum * self.voice_bins)[:self.lags[1] + 1]
        if match[0] <= 0:
            return 0.0, 0.0
        match = match / match[0] / self.shape_match
        shortest = self.lags[0]
        peaks = shortest + 1 + np.flatnonzero(
            (match[shortest + 1:-1] > match[shortest:-2])
            & (match[shortest + 1:-1] >= match[shortest + 2:]))
        best = match[peaks].max(initial=0.0)
        if best <= 0:
            return 0.0, 0.0
        # The first strong peak is the pitch; later ones are octaves below it.
        lag = peaks[match[peaks] >= 0.85 * best][0]
        return self.rate / float(lag), min(1.0, float(best))

    def take_blocks(self):
        """Return every (bands, seconds) block of sound since the last call."""
        with self.lock:
            blocks, self.blocks = self.blocks, []
            return blocks

    def take_sound(self):
        """Return (bands, notes, pitch, voiced, onset) since the last call."""
        with self.lock:
            onset, self.onset = self.onset, 0.0
            return (*self.sound, onset)


class Noise:
    """Learns steady background noise, and subtracts it from the sound."""

    def __init__(self, careful=False):
        import numpy
        self.numpy = numpy
        self.careful = careful     # learn only what is surely not a crowd
        self.db = music.SILENCE_DB
        self.learned = False
        self.still = self.wrong = 0.0
        self.recent_bands = numpy.zeros(len(BAND_OCTAVES))
        self.faint_db = music.SILENCE_DB  # set once the level is known
        self.bands = numpy.zeros(len(BAND_OCTAVES))
        self.moments = collections.deque()
        self.clock = self.checked = 0.0

    def update(self, db, bands, notes, elapsed):
        self.clock += elapsed
        if notes is not None:
            self.moments.append((self.clock, db, bands, notes))
        if self.learned:
            self.recent_bands += ((bands - self.recent_bands)
                                  * react.share(elapsed, 0.3))
        while self.moments and self.moments[0][0] < self.clock - JUDGE_SECONDS:
            self.moments.popleft()
        if db < self.db:
            change = (db - self.db) * react.share(elapsed, NOISE_FALL_SECONDS)
            self.db += change
            self.bands = self.bands * 10 ** (change / 10)
        if self.moments and self.clock - self.checked >= JUDGE_EVERY_SECONDS:
            self.watch(self.clock - self.checked)
            self.checked = self.clock
            self.learn()

    def learn(self):
        np = self.numpy
        volumes = np.array([moment[1] for moment in self.moments])
        average = react.to_db(float((10 ** (volumes / 10)).mean()))
        for seconds in (NOISE_SECONDS, PAUSE_NOISE_SECONDS):
            if self.clock - self.moments[0][0] < seconds:
                continue
            lately = [moment for moment in self.moments
                      if moment[0] > self.clock - seconds]
            if len(lately) < 10:
                continue
            _, db, bands, notes = zip(*lately)
            level = float(np.mean(db))
            is_pause = level < average - GAP_DB
            if not (np.convolve(db, np.full(5, 0.2), "valid").std() < STEADY_DB
                    and self.sharpness(np.mean(notes, axis=0)) < SMOOTH_SPECTRUM):
                continue
            louder = self.careful or self.learned and level > self.db + 1.5
            if is_pause and not self.careful or (seconds == NOISE_SECONDS
                            and (not louder
                                 or self.still >= LOUDER_NOISE_SECONDS)):
                self.db = level
                self.bands = np.mean(bands, axis=0)
                self.learned = True
                return

    def watch(self, elapsed):
        """Keep track of how long the spectrum has stayed the same."""
        np = self.numpy
        notes = [moment[3] for moment in self.moments
                 if moment[0] > self.clock - STILL_SECONDS]
        if self.clock - self.moments[0][0] < STILL_SECONDS or len(notes) < 60:
            return
        parts = [np.log(np.mean(part, axis=0) + 1e-12)
                 for part in np.array_split(np.array(notes), 8)]
        change = float(np.sqrt(np.var(parts, axis=0).mean()))
        self.change = change
        self.still = self.still + elapsed if change < STILL_SPECTRUM else 0.0
        # What was learned as noise turns out to be music: start over.
        level = np.mean([moment[1] for moment in self.moments])
        wrong = self.learned and change > 1.2 * STILL_SPECTRUM and level < self.db + 2
        self.wrong = self.wrong + elapsed if wrong else 0.0
        if self.wrong > STILL_SECONDS:
            self.db, self.learned, self.wrong = music.SILENCE_DB, False, 0.0
            self.bands = self.bands * 0

    def excess(self):
        """Return how far the bands are above their noise on average, in dB."""
        if not self.learned:
            return 0.0
        np = self.numpy
        return float(10 * np.log10((self.recent_bands + 1e-9)
                                   / (self.bands + 1e-9)).mean())

    def sharpness(self, spectrum):
        """Return how far a spectrum's peaks stand out from their surroundings."""
        np = self.numpy
        heights = np.log(spectrum + 1e-12)
        around = np.convolve(np.pad(heights, 4, "edge"), np.full(9, 1 / 9), "valid")
        return float((heights - around).std())

    def threshold(self):
        """Return the volume above which something counts as sound."""
        lowest = QUIETEST_DB if self.learned else UNKNOWN_DB
        return max(lowest, self.faint_db, self.db + ABOVE_NOISE_DB)

    def without(self, power):
        """Return power, or an array of powers, with the noise subtracted."""
        return self.numpy.maximum(
            0, power - NOISE_MARGIN * 10 ** (self.db / 10))

    def tone(self, bands):
        """Return the middle of the sound in Hz, ignoring the noise; 0 if none."""
        np = self.numpy
        strengths = np.sqrt(np.maximum(0, bands - NOISE_MARGIN * self.bands))
        total = float(strengths.sum())
        if total <= 0:
            return 0.0
        return 2 ** float((strengths * BAND_OCTAVES).sum() / total)


class Pulse:
    """Finds a regular beat, and predicts where in it the present moment is."""

    def __init__(self, numpy):
        self.numpy = numpy
        self.times = collections.deque(maxlen=600)
        self.onsets = collections.deque(maxlen=600)
        self.heights = collections.deque(maxlen=3)
        self.clock = self.checked = 0.0
        self.period = None
        self.beat_time = 0.0       # when a recent beat happened
        self.count = 0             # and its number
        self.certainty = self.regular = 0.0

    def hear(self, bands, noise, seconds):
        """Take in the next block of sound."""
        np = self.numpy
        self.clock += seconds
        heights = 10 * np.log10(bands + noise + 1e-9)
        onset = 0.0
        if self.heights:
            rise = np.maximum(0, heights - np.max(self.heights, axis=0))
            rise[:5] *= 2.5        # bass usually carries the beat
            onset = float(rise.mean())
        self.heights.append(heights)
        self.times.append(self.clock)
        self.onsets.append(min(onset, 12.0))
        self.step = seconds
        if self.clock - self.checked >= 0.5:
            self.checked = self.clock
            self.find()

    def find(self):
        np = self.numpy
        count = int(TEMPO_SECONDS / self.step)
        onsets = np.array(self.onsets)[-count:]
        if len(onsets) < count // 2:
            return
        wide = int(0.4 / self.step) | 1
        onsets = np.maximum(0, onsets - np.convolve(onsets, np.ones(wide) / wide,
                                                    "same"))
        onsets = np.convolve(onsets, [0.25, 0.5, 0.25], "same")
        level = onsets - onsets.mean()
        size = float((level ** 2).sum())
        if size < 1e-6:
            self.regular = 0.0
            return
        spectrum = np.fft.rfft(level, 2 * len(level))
        same = np.fft.irfft(abs(spectrum) ** 2)[:len(level)]
        same = same / size * len(level) / np.arange(len(level), 0, -1)
        lags = np.arange(len(same)) * self.step

        periods = PULSE_PERIODS[0] * 1.004 ** np.arange(
            int(math.log(PULSE_PERIODS[1] / PULSE_PERIODS[0]) / math.log(1.004)))
        score = sum(np.interp(k * periods, lags, same) for k in (1, 2, 3, 4)) / 4
        liked = np.exp(-0.5 * (np.log2(periods / USUAL_PERIOD) / 0.9) ** 2)
        if self.period:            # stay with a tempo unless another is better
            liked = liked * (1 + 0.25 * (abs(periods / self.period - 1) < 0.03))
        best = int((score * liked).argmax())
        self.regular = float(score[best])
        period = float(periods[best])

        # Where in the period do the onsets fall?
        times = np.array(self.times)[-count:]
        angle = 2 * math.pi * times / period
        recent = np.exp((times - self.clock) / 4)
        places = np.arange(32) / 32 * period
        fit = [float((onsets * recent * np.exp(
            6 * (np.cos(angle - 2 * math.pi * place / period) - 1))).sum())
            for place in places]
        place = float(places[int(np.argmax(fit))])
        latest = place + period * math.floor((self.clock - place) / period)
        if self.period and abs(period / self.period - 1) < 0.03 \
                and self.certainty > 0.3:
            error = (latest - self.beat_time + period / 2) % period - period / 2
            latest = latest - 0.6 * error if abs(error) < period / 4 else latest
            period = self.period + 0.3 * (period - self.period)
        if self.period:            # keep counting beats across corrections
            self.count += round((latest - self.beat_time) / self.period)
        self.period, self.beat_time = period, latest

    def update(self, ahead, elapsed):
        """Return (certainty 0-1, position 0-1 since the beat, beat number)."""
        goal = min(1, max(0, (self.regular - REGULAR[0])
                          / (REGULAR[1] - REGULAR[0]))) if self.period else 0
        self.certainty += (goal - self.certainty) * (1 - math.exp(-elapsed / 1.0))
        if not self.period:
            return 0.0, 0.0, 0
        beats = (self.clock + ahead - self.beat_time) / self.period
        return self.certainty, beats % 1, self.count + math.floor(beats)


class Movement:
    """Follows changes in each band, enlarging them when they are small."""

    def __init__(self, noise):
        self.numpy = noise.numpy
        self.noise = noise
        self.usual = None
        self.spread = SWING_DB ** 2

    def update(self, bands, active, elapsed):
        """Return how far the sound is above or below its recent average, in dB."""
        np = self.numpy
        clean = np.maximum(0, bands - NOISE_MARGIN * self.noise.bands)
        heights = 10 * np.log10(clean + 0.5 * self.noise.bands + 1e-9)
        if not active:
            return 0.0
        if self.usual is None:
            self.usual = heights
        # Bands that are mostly noise say little about the sound.
        weights = clean / (clean + self.noise.bands + 1e-9) + 0.02
        change = float(((heights - self.usual) * weights).sum() / weights.sum())
        self.usual = self.usual + (heights - self.usual) * react.share(elapsed, 1.5)
        self.spread += (change ** 2 - self.spread) * react.share(elapsed, 5)
        gain = min(MOST_GAIN, max(1, SWING_DB / max(0.1, math.sqrt(self.spread))))
        return change * gain


class Swell(flow.Swell):
    """A swell whose changes are enlarged by an intensity; 1 leaves it as is."""

    def __init__(self, intensity):
        super().__init__(STARTING_SENSITIVITY, react.SMOOTH_SECONDS[0])
        self.strength = intensity
        self.usual = None
        self.movement = 0.0

    def update(self, db, elapsed):
        if db > self.full_db - flow.RANGE_DB:
            if self.usual is None:
                self.usual = db
            self.usual += ((db - self.usual)
                           * react.share(elapsed, USUAL_SECONDS))
        if self.usual is not None:
            db += (self.strength - 1) * (
                max(db - self.usual, self.movement, key=abs) - INTENSE_ROOM_DB)
        return super().update(db, elapsed)


class Level:
    """Measures how loud the sound gets, then holds that level."""

    def __init__(self, sensitivity):
        self.sensitivity = sensitivity or STARTING_SENSITIVITY
        self.fixed = self.held = sensitivity is not None
        self.power = 0.0
        self.louder = 0.0
        self.restart()

    def restart(self):
        """Measure again, using the old level until there is a new one."""
        self.held = self.fixed
        self.heard = []
        self.seconds = self.louder = 0.0

    def check(self, power, elapsed):
        """Measure again if even the average is above the highest peaks so far."""
        self.power += (power - self.power) * react.share(elapsed, 1)
        if self.held and react.to_db(self.power) > self.full_db() - HEADROOM_DB:
            self.louder += elapsed
            if self.louder > LOUDER_SECONDS:
                self.restart()
        else:
            self.louder = 0.0

    def update(self, db, elapsed):
        """Take in some sound; return True when the measurement is complete."""
        self.heard.append(db)
        self.seconds += elapsed
        if self.seconds < 1:
            return False
        peak = sorted(self.heard)[int(len(self.heard) * 0.95)]
        # The inverse of full_db below, as a whole number usable with -s.
        self.sensitivity = min(100, max(1, round(-2 * (peak + HEADROOM_DB + 5))))
        self.held = self.seconds >= MEASURE_SECONDS
        return self.held

    def full_db(self):
        return -5 - self.sensitivity / 2


class CrowdLevel(Level):
    """Follows how loud a room full of people is, over minutes."""

    def update(self, db, elapsed):
        self.heard.append(10 ** (db / 10))
        self.seconds += elapsed
        if self.seconds < 1:
            return False
        usual = react.to_db(sum(self.heard) / len(self.heard))
        self.set_full(usual + CROWD_START_DB)
        self.held = self.seconds >= MEASURE_SECONDS
        return self.held

    def set_full(self, db):
        self.sensitivity = min(100, max(1, -2 * (db + 5)))

    def check(self, power, elapsed):
        self.power += ((power - self.power)
                       * react.share(elapsed, CROWD_USUAL_SECONDS))
        if self.fixed or not self.held or not power:
            return
        usual, full = react.to_db(self.power), self.full_db()
        lowest, highest = (usual + distance for distance in reversed(CROWD_DB))
        if full < lowest:
            self.set_full(full + (lowest - full)
                          * react.share(elapsed, CROWD_RISE_SECONDS))
        elif full > highest:
            self.set_full(max(highest, full - CROWD_FALL_DB * elapsed))


class SceneFinder:
    """Judges whether recent sound is speaking, music or mostly quiet."""

    def __init__(self, noise):
        self.numpy = noise.numpy
        self.noise = noise
        self.moments = collections.deque()
        self.clock = self.judged = self.lively = 0.0
        self.scene = "quiet"
        self.music = None      # 0 surely speaking, 1 surely music
        self.rhythm = self.gaps = 0.0

    def update(self, db, voiced, onset, elapsed, faint):
        self.clock += elapsed
        self.moments.append((self.clock, db, voiced > 0.6, onset, faint))
        while self.moments[0][0] < self.clock - JUDGE_SECONDS:
            self.moments.popleft()
        if self.clock - self.judged >= JUDGE_EVERY_SECONDS:
            self.judge(self.clock - self.judged)
            self.judged = self.clock
        return self.scene

    def judge(self, elapsed):
        np = self.numpy
        times, db, voiced, onset, faint = np.array(self.moments, float).T
        active = (db > self.noise.threshold()) | (faint > 0)
        if active.mean() < 0.12:
            # The light is white in any pause. Changing scene only after a long
            # one means that carrying on starts with the right palette.
            if self.clock - self.lively > QUIET_SECONDS:
                self.scene, self.music = "quiet", None
            return
        self.lively = self.clock
        first = int(active.argmax())  # ignore the silence before the sound
        times, db, active, voiced, onset = (
            values[first:] for values in (times, db, active, voiced, onset))
        if times[-1] - times[0] < JUDGE_LEAST_SECONDS:
            return

        power = self.noise.without(10 ** (db / 10))
        average = react.to_db(float(power.mean()))
        db = 10 * np.log10(np.maximum(power, 1e-12))
        self.gaps = float((db < average - GAP_DB).mean())
        self.rhythm = self.find_rhythm(times, onset)
        likely = 1 - ((1 - ramp(self.rhythm, RHYTHM)) * ramp(self.gaps, GAPS))
        if self.music is None:
            self.music = likely
        self.music += (likely - self.music) * react.share(elapsed, SURE_SECONDS)

        if self.scene == "quiet":
            # Taps and rustling are neither lasting nor voiced enough to count.
            sounding = active.mean()
            is_voice = voiced[active > 0].mean() > 0.3
            if sounding > 0.8 or (sounding > 0.4 and is_voice):
                self.scene = "music" if self.music > 0.5 else "speaking"
        elif self.music < SWITCH_AT[0]:
            self.scene = "speaking"
        elif self.music > SWITCH_AT[1]:
            self.scene = "music"

    def find_rhythm(self, times, onset):
        """Return 0-1 for how regularly new sounds repeat at a beat's pace."""
        np = self.numpy
        step = 0.03
        even = np.interp(np.arange(times[0], times[-1], step), times, onset)
        even = np.convolve(even, [0.25, 0.5, 0.25], "same")
        even = even - even.mean()
        size = float((even ** 2).mean())
        if size < 1e-9:
            return 0.0
        lags = range(round(BEAT_PERIODS[0] / step),
                     min(round(BEAT_PERIODS[1] / step) + 1, len(even) // 2))
        return max(0.0, max((float((even[lag:] * even[:-lag]).mean()) / size
                             for lag in lags), default=0.0))


class Interpreter:
    """Turns sound into scenes, a hue, an amount of color and a brightness."""

    def __init__(self, sensitivity, scene=None, vivid=1, tap_boost=0,
                 beat_lean=BEAT_LEAN, music_contrast=MUSIC_CONTRAST,
                 quiet_color=MOST_COLOR["quiet"], hue_kick=0, intensity=1,
                 beat=0, crowd=False):
        self.vivid = vivid
        self.crowd = crowd
        self.crowd_power = 0.0
        self.usual_tone = None     # in octaves
        self.toned_seconds = 0.0
        self.knew_noise = False
        self.tap_boost = tap_boost
        self.intensity = intensity
        self.beat_depth = min(0.85, beat * math.sqrt(intensity))
        self.beat_lean = beat_lean * intensity
        self.music_contrast = music_contrast
        self.most_color = {**MOST_COLOR, "quiet": quiet_color}
        self.hue_kick = hue_kick * math.sqrt(intensity)
        self.turn = self.turn_goal = 0.0  # trips around the palette
        self.recent_power = self.recent_onset = 0.0
        self.since_kick = KICK_GAP_SECONDS
        self.voice_run = 0.0
        self.voiceless = math.inf  # seconds since a voice was heard
        self.locked = scene
        self.scene = scene or "quiet"
        self.weights = {name: float(name == self.scene) for name in SCENES}
        self.noise = Noise(crowd)
        self.finder = SceneFinder(self.noise)
        self.level = (CrowdLevel if crowd else Level)(sensitivity)
        self.just_measured = False
        # Brightness is react.py's, so it swells and fades in the same way.
        self.reactor = react.Reactor(STARTING_SENSITIVITY, 1)
        self.reactor.swell = Swell(intensity)
        self.movement = Movement(self.noise)
        self.pulse = Pulse(self.noise.numpy)
        self.on_beat = False
        self.beat_number = 0
        self.steady_beat = 0.0
        self.tones = {name: 0.5 for name in SCENES}
        self.toned = dict.fromkeys(SCENES, False)
        self.lean = self.lean_goal = 0.0
        self.color = 0.0
        self.silent = PAUSE_SECONDS

    def update(self, power, bass, sound, elapsed, blocks=()):
        bands, notes, pitch, voiced, onset = sound
        db = react.to_db(power)
        self.noise.update(db, bands, notes, elapsed)
        faint = (self.noise.excess() > EXCESS_DB
                 and db > max(QUIETEST_DB, self.noise.faint_db))
        found = self.finder.update(db, voiced, onset, elapsed, faint)
        self.scene = self.locked or found
        active = faint or db > self.noise.threshold()
        has_pitch = (active and voiced > 0.6
                     and VOICE_HZ[0] / 1.2 < pitch < VOICE_HZ[1] * 1.4)
        self.voice_run = self.voice_run + elapsed if has_pitch else 0.0
        self.voiceless = (0.0 if self.voice_run >= VOICE_SECONDS
                          else self.voiceless + elapsed)
        has_voice = self.voiceless < 1
        tapping = (self.tap_boost and self.scene != "music"
                   and not has_voice
                   and self.noise.learned)  # or it would boost a fan too

        # From here on, only what is heard over the noise matters. The boost for
        # tapping would amplify the noise's own ups and downs, so it's stricter.
        audible = active if tapping else faint or db > self.noise.db + 3
        power = float(self.noise.without(power)) if audible else 0.0
        db = react.to_db(power)
        tone = self.noise.tone(bands)

        for name in SCENES:
            self.weights[name] += ((float(name == self.scene)
                                    - self.weights[name])
                                   * react.share(elapsed, SCENE_FADE_SECONDS))

        if self.crowd:
            if self.noise.learned and not self.knew_noise:
                self.level.restart()  # what was measured included the noise
            self.knew_noise = self.noise.learned
            self.level.check(power, elapsed)
        elif self.scene == "music":
            if self.level.held and self.silent > NEW_SONG_SECONDS:
                self.level.restart()
            self.level.check(power, elapsed)
        # Tapping doesn't count towards the level of someone's voice.
        self.just_measured = (active and self.scene != "quiet"
                              and (has_voice or self.crowd or self.scene == "music")
                              and not self.level.held
                              and self.level.update(db, elapsed))
        full_db = self.level.full_db()
        if tapping:
            full_db -= self.tap_boost
        self.noise.faint_db = (full_db - FAINT_DB if self.level.held
                               else music.SILENCE_DB)
        full_db -= MUSIC_BOOST_DB * self.weights["music"]
        self.reactor.swell.full_db = full_db
        self.reactor.energy_meter.loudest = full_db - 6  # as in react.Energy
        self.reactor.swell.movement = self.movement.update(bands, active, elapsed)
        if self.crowd:
            self.crowd_power += ((power - self.crowd_power)
                                 * react.share(elapsed, CROWD_SECONDS))
            power = self.crowd_power
        _, intensity = self.reactor.update(power, bass, elapsed)

        if active:
            if self.crowd:
                if tone:
                    self.follow_tone(self.scene, self.crowd_place(tone, elapsed),
                                     elapsed)
            elif has_pitch and not tapping:
                self.follow_tone("speaking", pitch_ramp(pitch, VOICE_HZ), elapsed)
            if tone and not self.crowd:
                self.follow_tone("music", pitch_ramp(tone, SOUND_HZ), elapsed)
                self.follow_tone("quiet", pitch_ramp(tone, SOUND_HZ), elapsed)
                if tapping:
                    self.follow_tone("speaking", pitch_ramp(tone, SOUND_HZ),
                                     elapsed)
        self.follow_beat(elapsed)
        depth, shape = self.follow_pulse(blocks, active, elapsed)
        self.follow_kicks(active, power, onset, elapsed)
        # Tapping is over before the light has swelled, so let its color rise too.
        rising = tapping and intensity > self.color
        self.follow_color(active or rising, intensity, elapsed)
        # Darker between beats, and brighter on them.
        intensity *= 1 - depth * (1 - shape)
        intensity += depth * shape * (1 - intensity) / 2
        return intensity ** (1 + (self.music_contrast - 1) * self.weights["music"])

    def crowd_place(self, tone, elapsed):
        """Return the place in the palette for a tone, compared with the usual."""
        octaves = math.log2(tone)
        if self.usual_tone is None:
            self.usual_tone = octaves
        # Settle quickly at first, then keep to the average of the last minute.
        self.toned_seconds += elapsed
        seconds = min(CROWD_TONE_SECONDS, max(1, self.toned_seconds))
        self.usual_tone += ((octaves - self.usual_tone)
                            * react.share(elapsed, seconds))
        return min(1, max(0, CROWD_PLACE + (octaves - self.usual_tone)
                          / CROWD_OCTAVES))

    def follow_tone(self, scene, position, elapsed):
        if self.toned[scene]:
            position = self.tones[scene] + ((position - self.tones[scene])
                                            * react.share(elapsed, TONE_SECONDS))
        self.tones[scene] = position
        self.toned[scene] = True

    def follow_beat(self, elapsed):
        self.lean_goal *= math.exp(-elapsed / BEAT_LEAN_SECONDS)
        if self.reactor.beat:
            self.lean_goal = 1.0
        self.lean += ((self.lean_goal - self.lean)
                      * react.share(elapsed, react.GLIDE_SECONDS))

    def follow_pulse(self, blocks, active, elapsed):
        """Return how deep the beat's pulse is, and how far along it is, 0-1."""
        for bands, seconds in blocks:
            self.pulse.hear(bands, self.noise.bands, seconds)
        certainty, place, number = self.pulse.update(EARLY_SECONDS, elapsed)
        self.steady_beat = certainty * self.weights["music"] * active
        self.on_beat = number > self.beat_number and self.steady_beat > SURE_BEAT
        self.beat_number = max(number, self.beat_number)
        if not self.beat_depth or not self.pulse.period:
            return 0.0, 0.0
        rise = min(0.5, PULSE_RISE_SECONDS / self.pulse.period)
        if place < rise:
            shape = 0.5 - 0.5 * math.cos(math.pi * place / rise)
        else:
            shape = 0.5 + 0.5 * math.cos(math.pi * (place - rise) / (1 - rise))
        return self.beat_depth * self.steady_beat, shape

    def follow_kicks(self, active, power, onset, elapsed):
        """Move the hue on whenever a new sound stands out."""
        self.since_kick += elapsed
        stands_out = power > self.recent_power * 10 ** (KICK_DB / self.intensity / 10)
        if self.intensity > 1:  # find beats that are buried in dense music
            stands_out |= onset > self.recent_onset * (
                1 + KICK_CHANGE / self.intensity)
        self.recent_onset += ((onset - self.recent_onset)
                              * react.share(elapsed, react.BASS_AVERAGE_SECONDS))
        # A steady beat takes over from single sounds.
        new = (self.on_beat if self.steady_beat > SURE_BEAT
               else stands_out or self.reactor.beat)
        if active and self.since_kick >= KICK_GAP_SECONDS and new:
            self.turn_goal += self.hue_kick
            self.since_kick = 0.0
        self.recent_power += ((power - self.recent_power)
                              * react.share(elapsed, KICK_AVERAGE_SECONDS))
        self.turn += ((self.turn_goal - self.turn)
                      * react.share(elapsed, KICK_GLIDE_SECONDS))

    def follow_color(self, active, intensity, elapsed):
        self.silent = 0.0 if active else self.silent + elapsed
        # Small sounds in a quiet room get their color just for being there.
        goal = 1.0 if self.scene == "quiet" else intensity
        if self.scene == "music":
            goal **= MUSIC_COLOR
        if active and goal > self.color:
            seconds = COLOR_RISE_SECONDS
        elif active:
            seconds = COLOR_EASE_SECONDS
        elif self.silent > PAUSE_SECONDS:
            goal, seconds = 0.0, WHITEN_SECONDS
        else:
            return  # a pause: hold the color
        self.color += (goal - self.color) * react.share(elapsed, seconds)

    def darkening(self):
        """Return what to multiply the minimum brightness by, from 0 to 1.

        The lows get darker only while music plays, so silence keeps its light.
        """
        return 1 - MUSIC_DARKER * self.weights["music"] * self.shown_color("music")

    def shown_color(self, scene):
        """Return the amount of color, 0-1, that a scene shows."""
        return (1 - (1 - self.color) ** self.vivid) * self.most_color[scene]

    def rgb(self, palettes, white):
        """Blend the scenes' colors, each mixed with white."""
        blend = (0.0, 0.0, 0.0)
        for name, weight in self.weights.items():
            position = self.tones[name]
            if name == "music":
                position = min(1, position + self.lean * self.beat_lean)
            if self.hue_kick:  # around the palette, as a loop
                color = flow.color_at((position + self.turn) % 1, palettes[name])
            else:
                color = gradient_at(position, palettes[name])
            color = mix(white, color, self.shown_color(name))
            blend = tuple(a + b * weight for a, b in zip(blend, color))
        return blend


def show_meter(interpreter, db, brightness):
    place = round(interpreter.tones[interpreter.scene] * (METER_WIDTH - 1))
    tone = "-" * place + "O" + "-" * (METER_WIDTH - 1 - place)
    print(f"\r{db:4.0f} dB (noise {max(-99, interpreter.noise.db):3.0f})  "
          f"{interpreter.scene:<8}  tone [{tone}]  "
          f"color {interpreter.shown_color(interpreter.scene):4.0%}  "
          f"bright {brightness:3.0f}% ", end="", flush=True)


def parse_intensity(text):
    value = light.parse_seconds(text)
    if value > MOST_INTENSITY:
        raise argparse.ArgumentTypeError(f"must be at most {MOST_INTENSITY}")
    return value


def parse_share(text):
    try:
        value = float(text)
    except ValueError:
        value = -1
    if not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("must be a number from 0 to 1")
    return value


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Color a DMX light by interpreting sound: white in silence, "
                    "brighter and more colored when louder, with a palette each "
                    "for speaking, music and quiet.")
    parser.add_argument("preset", nargs="?", choices=PRESETS, metavar="PRESET",
                        type=lambda name: ("psychedelic" if name == "psychadelic"
                                           else name),
                        help="preset for the options below, which can still be "
                             f"changed: {', '.join(PRESETS)}")
    parser.add_argument("-v", "--vivid", type=light.parse_seconds,
                        metavar="FACTOR",
                        help="how readily the light takes on color; 3 is much "
                             "more than 1 (default: 1)")
    parser.add_argument("-i", "--intensity", type=parse_intensity, default=1,
                        metavar="FACTOR",
                        help="how strongly the light follows changes and beats, "
                             f"up to {MOST_INTENSITY}; 2 suits intense music, 0.5 "
                             "is calmer (default: 1)")
    parser.add_argument("-B", "--beat", type=parse_share, metavar="0-1",
                        help="how strongly brightness pulses to a steady beat "
                             "(default: 0, or 0.4 with psychedelic)")
    parser.add_argument("-c", "--scene", choices=("auto", *SCENES),
                        help="stay in one scene (default: auto, which chooses)")
    for name in SCENES:
        parser.add_argument(f"-{name[0].upper()}", f"--{name}",
                            type=react.parse_colors, metavar="PALETTE",
                            help=f"palette for {name}, from low to high tones: a "
                                 "name such as aurora, a file, or spectrum "
                                 "(default: built in)")
    parser.add_argument("-w", "--white", type=light.parse_color,
                        metavar="COLOR",
                        help=f"color during silence (default: {WHITE})")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: measures "
                             f"the first {MEASURE_SECONDS} seconds of speaking "
                             "or of each song; large-room keeps adjusting)")
    parser.add_argument("-m", "--min", type=light.parse_brightness,
                        metavar="PERCENT",
                        help="lowest brightness (default: 35%% of --brightness "
                             "in silence, and darker between beats in music)")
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
    preset = {"scene": "auto", "vivid": 1, "tap_boost": 0,
              "beat_lean": BEAT_LEAN, "music_contrast": MUSIC_CONTRAST,
              "quiet_color": MOST_COLOR["quiet"], "hue_kick": 0, "beat": 0,
              "crowd": False,
              "white": WHITE,
              **PALETTES, **PRESETS.get(args.preset, {})}
    if "min" in preset:  # keep the preset's room for swells
        preset["min"] *= args.brightness / 100
    for option, value in preset.items():
        if getattr(args, option, None) is None:
            if option in PALETTES:
                value = [light.parse_color(color) for color in value]
            elif option == "white":
                value = light.parse_color(value)
            setattr(args, option, value)
    if not any(args.white):
        parser.error("--white can't be black")
    args.steady_min = args.min is not None
    if args.min is None:
        args.min = args.brightness * 0.35
    if args.min > args.brightness:
        parser.error("--min can't be higher than --brightness")
    return args


def match_colors(args):
    """Return ({scene: colors}, white), all looking equally bright."""
    chosen = {name: getattr(args, name) for name in SCENES}
    white, *rest = flow.even_out([args.white, *sum(chosen.values(), [])],
                                 args.balance)
    palettes = {}
    for name, colors in chosen.items():
        palettes[name], rest = rest[:len(colors)], rest[len(colors):]
    return palettes, white


def make_interpreter(args):
    return Interpreter(args.sensitivity,
                       None if args.scene == "auto" else args.scene,
                       args.vivid, args.tap_boost, args.beat_lean,
                       args.music_contrast, args.quiet_color, args.hue_kick,
                       args.intensity, args.beat, args.crowd)


def run(args, sounddevice):
    palettes, white = match_colors(args)
    listener = Listener()
    interpreter = make_interpreter(args)
    meter = sys.stdout.isatty()
    started = previous = time.monotonic()
    warned = False

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        power, bass = listener.take()
        intensity = interpreter.update(power, bass, listener.take_sound(),
                                       now - previous, listener.take_blocks())
        previous = now
        lowest = args.min
        if not args.steady_min:
            lowest *= interpreter.darkening()
        brightness = lowest + (args.brightness - lowest) * intensity

        if (not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            print(f"\nNo sound at all from the audio input. "
                  f"{music.SILENCE_ADVICE}, or choose another input with "
                  "--device.", file=sys.stderr)
        if interpreter.just_measured:
            sensitivity = round(interpreter.level.sensitivity)
            print("\nLevel measured"
                  + (f"; it follows the room from here, or -s {sensitivity} fixes it"
                     if args.crowd else
                     f" and held; -s {sensitivity} gives the same next time"),
                  flush=True)
        if meter:
            show_meter(interpreter, react.to_db(power), brightness)
        return light.build_frame(
            light.color_levels(interpreter.rgb(palettes, white), brightness),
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
        sys.exit(f"interpret.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sounddevice.PortAudioError) as error:
        sys.exit(f"\ninterpret.py: {error}")
    print()


if __name__ == "__main__":
    main()
