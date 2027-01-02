#!/usr/bin/env python3
"""Make two DMX lights follow music together, from the microphone or from files.

A Eurolite LED PARty TCL Spot fills the room with color, while a Eurolite LED
BC-6 Beam Effect adds moving beams. Scenes decide how the two share the music.
The rules behind it are described in algorithms.md.
"""

import argparse
import collections
import contextlib
import errno
import math
import os
import queue
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import analyze
import beam
import beamshow
import flow
import interpret
import light
import music
import react

SPOT_ADDRESS = 1
BEAM_ADDRESS = beam.ADDRESS
SPOT_CHANNELS = 5          # how many channels each light uses
BEAM_CHANNELS = 9

# --- Scenes -----------------------------------------------------------------
SCENE_SECONDS = 40         # with automatic scenes, how long each lasts at least
BLEND_SECONDS = 1.0        # length of the change from one scene to the next
WASH_SMOOTH = 80           # --smooth of the slow color in "layers" and breaks
DUEL_BEATS = 8             # in "duel", bass beats before the other light leads,
DUEL_SECONDS = (2, 8)      # but at least and at most this long
DUEL_REST = 0.4            # brightness of the light that isn't leading
SPOT_GLOW = 0.08           # least brightness of the spot in "split"
# ----------------------------------------------------------------------------

# --- The "pulse" scene ------------------------------------------------------
# On every beat, the spot jumps to the next color at full power, then falls back.
# Neighbors in this list are as different as possible. Red, green, blue, 0-1:
PULSE_COLORS = [(1, 0, 0), (0, 0.8, 1), (1, 0, 0.6), (0, 1, 0), (1, 0.45, 0),
                (0, 0, 1)]
PULSE_LOW = 0.1            # brightness between beats
PULSE_FALL = 0.35          # how long the fall takes, as a share of a beat
PULSE_BEAMS = 0.5          # brightness of the beams, which only support it
PULSE_GAP_SECONDS = 0.34   # shortest time between beats; don't go below this
# ----------------------------------------------------------------------------

# --- Regular beat -----------------------------------------------------------
# The beat is found with the method of interpret.py, which says how sure it is.
BEAT_SURE = 0.5            # the motor starts when it is at least this sure,
BEAT_LOST = 0.25           # and stops when it has been less sure than this
BEAT_LOST_SECONDS = 3      # for this long
DROP_TRUST_SECONDS = 8     # after a drop, the beat is taken for granted this long
FLOOR_RISE_DB = 1          # how fast the background level is raised, per second
# ----------------------------------------------------------------------------

# --- Crashes ----------------------------------------------------------------
# The blue and white beams are kept for cymbal crashes: moments when the highs
# jump far above what they usually reach.
CRASH_SECONDS = 8          # the recent music that sets what is usual
CRASH_USUAL = 90           # percent of that time, the highs are below "usual"
CRASH_DB = 5               # how far above usual a crash must be
CRASH_JUMP_DB = 8          # and how far above a moment earlier
CRASH_GAP_SECONDS = 1      # shortest time between two crashes
CRASH_LEARN_SECONDS = 2    # music to hear first
# A crash rings on, while a hi-hat or a dropped spoon is over at once. So the flash
# starts small, and becomes full only if the sound is still there a moment later.
CRASH_RING = (0.1, 6)      # seconds later, and the most it may have fallen in dB
CRASH_START = 0.3          # brightness of the small flash
CRASH_FADES = (0.25, 0.9)  # seconds to fade: after short and after ringing ones
OTHER_HIGHS = 0.1          # brightness of the blue and white beams otherwise
# ----------------------------------------------------------------------------

# --- Break and drop ---------------------------------------------------------
# When a steady beat loses its bass, the beams stand still and dim. When the bass
# returns, both lights come on fully and the motor starts at its fastest.
GROOVE_BEATS = 0.8         # bass beats per second that count as a steady beat
GROOVE_SECONDS = 8         # how long it must have lasted before a break
BREAK_AFTER_SECONDS = 2.5  # time without a bass beat that starts a break
LONGEST_BREAK = 16         # after this, the show carries on without the bass
BREAK_BEAMS = 0.25         # brightness of the beams in a break
DROP_SECONDS = 2.5         # how long the burst of light takes to fade
# ----------------------------------------------------------------------------

# --- Playing files ----------------------------------------------------------
PLAY_RATE = 48000          # samples per second sent to the speakers
PLAY_AHEAD_SECONDS = 2     # how much sound is kept ready
LIGHT_SECONDS = 0.03       # head start that the lights need to be on time
# ----------------------------------------------------------------------------

# How far the spot's red, green and blue are dimmed to look equally bright.
SPOT_SHARES = [share / max(flow.BALANCE) for share in flow.BALANCE]
CHECK_SECONDS = 4          # length of each step of the address check
DARK_SECONDS = 0.5         # length of the fade to and from a blackout

COMMANDS = """\
Commands
  1-6            choose a scene        0         change scenes automatically
  right/left     next/previous scene   c         swap the colors around
  + / -          brightness            b         blackout on/off
  up/down        set the motor speed   a         automatic motor speed
  m              stop/start the motor  d         break and drop on/off
  t              test the addresses    h         show this list
  q              quit
"""
PLAY_COMMANDS = """\
  p              pause/resume          n         next song
"""

KEYS = {
    "\x1b[C": "next", "\x1bOC": "next", " ": "next",
    "\x1b[D": "back", "\x1bOD": "back", "\x7f": "back", "\x08": "back",
    "\x1b[A": "faster", "\x1bOA": "faster",
    "\x1b[B": "slower", "\x1bOB": "slower",
    "a": "automatic", "m": "motor", "0": "auto scenes",
    "+": "brighter", "=": "brighter", "-": "dimmer", "_": "dimmer",
    "c": "colors", "b": "blackout", "d": "drop", "t": "test", "h": "help",
    "?": "help", "q": "quit", "p": "pause", "n": "skip",
}


class MusicEnded(Exception):
    """All files have been played."""


class AdapterError(Exception):
    """A problem with the DMX adapter, explained for the user."""


# --- Scenes ------------------------------------------------------------------
# Each takes the strength, 0-1, of bass, midrange and highs: as they are, and
# changing slowly. "lead" is who leads in a duel, and "pulse" the color of Pulse.
# It returns the strengths to show on the spot and the beams.

def unison(now, slow, lead, pulse):
    return now, now


def opposites(now, slow, lead, pulse):
    # Each color is bright on one light while it is dark on the other, so the two
    # lights never add up to faster flashes.
    return [max(0.0, max(slow) - value) for value in now], now


def layers(now, slow, lead, pulse):
    return slow, now


def split(now, slow, lead, pulse):
    return [max(now[0], SPOT_GLOW), 0.0, 0.0], [0.0, *now[1:]]


def duel(now, slow, lead, pulse):
    spot = DUEL_REST + (1 - DUEL_REST) * lead
    beams = DUEL_REST + (1 - DUEL_REST) * (1 - lead)
    return [value * spot for value in now], [value * beams for value in now]


def pulsing(now, slow, lead, pulse):
    return pulse, [value * PULSE_BEAMS for value in now]


SCENES = [
    ("unison", unison, "both lights show the same colors"),
    ("opposites", opposites, "the spot fills in the colors that the beams leave dark"),
    ("layers", layers, "slow color from the spot, lively beams on top"),
    ("split", split, "the spot has the bass, the beams midrange and crashes"),
    ("duel", duel, "the lights take turns leading"),
    ("pulse", pulsing, "the spot jumps to a new color on every beat"),
]
# Only chosen automatically while there is a regular beat.
NEED_BEAT = [number for number, scene in enumerate(SCENES)
             if scene[0] in ("duel", "pulse")]
PULSE = [scene[0] for scene in SCENES].index("pulse")
KEYS.update({str(number): number - 1 for number in range(1, len(SCENES) + 1)})
# ----------------------------------------------------------------------------


class Beat:
    """Reports each bass beat once."""

    def __init__(self):
        self.ready = True

    def update(self, heard, hit):
        if heard < beamshow.HEARD or hit < beamshow.HIT[1]:
            self.ready = True
        elif hit > beamshow.HIT[0] and self.ready:
            self.ready = False
            return True
        return False


class Listener(analyze.Listener):
    """Also keeps narrow bands of every block of sound, to find the beat."""

    def set_rate(self, rate):
        super().set_rate(rate)
        np = self.numpy
        self.rate = rate
        hz = np.fft.rfftfreq(len(self.window), 1 / rate)
        self.band_starts = np.searchsorted(hz, interpret.BAND_EDGES)
        self.blocks = collections.deque(maxlen=20)

    def callback(self, samples, frames, time_info, status):
        super().callback(samples, frames, time_info, status)
        np = self.numpy
        shaped = (self.window - self.window.mean()) * self.shape
        power = abs(np.fft.rfft(shaped)) ** 2 * self.scale
        totals = np.concatenate(([0], np.cumsum(power)))
        bands = np.maximum(0, np.diff(totals[self.band_starts]))
        with self.lock:
            self.blocks.append((bands, frames / self.rate))

    def take_blocks(self):
        with self.lock:
            blocks = list(self.blocks)
            self.blocks.clear()
            return blocks


class Tempo:
    """Follows the regular beat of the music, if it has one."""

    def __init__(self, numpy):
        self.numpy = numpy
        self.pulse = interpret.Pulse(numpy)
        self.floor = None          # quietest recent level of each band
        self.sure = 0.0            # 0-1
        self.place = 0.0           # 0-1, from one beat to the next
        self.number = 0            # of the latest beat

    def update(self, blocks, elapsed):
        for bands, seconds in blocks:
            if self.floor is None:
                self.floor = bands + 1e-12
            # Small changes in background noise shouldn't count as sounds.
            self.floor = self.numpy.minimum(
                bands + 1e-12, self.floor * 10 ** (FLOOR_RISE_DB * seconds / 10))
            self.pulse.hear(bands, 4 * self.floor, seconds)
        self.sure, self.place, self.number = self.pulse.update(
            LIGHT_SECONDS, elapsed)

    def text(self):
        if self.sure < BEAT_LOST:
            return "no regular beat"
        return (f"beat {60 / self.pulse.period:.0f} BPM, "
                f"{self.sure * 100:.0f}% sure")


class Crash:
    """Notices cymbal crashes, and gives the brightness of their flash."""

    def __init__(self, numpy):
        self.numpy = numpy
        self.levels = collections.deque()  # (time, dB) of the highs
        self.clock = 0.0
        self.since = CRASH_GAP_SECONDS
        self.flash = 0.0
        self.peak = self.needed = music.SILENCE_DB
        self.fade = CRASH_FADES[0]
        self.checked = True
        self.ringing = False       # the last flash was for a real crash

    def update(self, db, heard, elapsed):
        """Return the flash, 0-1, for the volume and strength of the highs."""
        self.clock += elapsed
        self.since += elapsed
        self.flash *= math.exp(-elapsed / self.fade)
        before = [level for when, level in self.levels
                  if when > self.clock - 0.15]
        recent = [level for _, level in self.levels]
        if recent:
            usual = float(self.numpy.percentile(recent, CRASH_USUAL))
            self.needed = max(usual + CRASH_DB, min(before or [db])
                              + CRASH_JUMP_DB)
        if heard < beamshow.HEARD:
            known = False
        else:
            known = (len(self.levels) > 1
                     and self.clock - self.levels[0][0] >= CRASH_LEARN_SECONDS)
        # A small flash doesn't hold up a real crash for as long as another crash.
        gap = (CRASH_GAP_SECONDS if self.ringing
               else analyze.FLASH_GAP_SECONDS)
        if known and db >= self.needed and self.since >= gap:
            self.flash = max(self.flash, CRASH_START)
            self.since, self.peak = 0.0, db
            self.fade, self.checked, self.ringing = CRASH_FADES[0], False, False
        elif not self.checked:
            self.peak = max(self.peak, db)
            wait, most_fall = CRASH_RING
            if self.since >= wait:
                self.checked = True
                if db >= self.peak - most_fall:
                    self.flash, self.fade = 1.0, CRASH_FADES[1]
                    self.ringing = True
        self.levels.append((self.clock, db))
        while self.levels[0][0] < self.clock - CRASH_SECONDS:
            self.levels.popleft()
        return self.flash

    def text(self):
        if self.ringing and self.flash > 0.3:
            return "CRASH!"
        return f"a crash needs {self.needed:.0f} dB in the highs"


class Motor(beamshow.Motor):
    """The motor of beamshow.py, but it only runs while there is a beat."""

    def __init__(self, speeds, fixed=None):
        super().__init__(speeds, fixed)
        self.running = False
        self.lost = 0.0            # how long the beat has been unclear
        self.trust = 0.0           # seconds left in which it is taken for granted
        self.audible = True        # the script might hear the motor

    def check(self, elapsed):
        if self.audible:
            super().check(elapsed)

    def follow(self, sure, elapsed):
        """Start or stop the automatic motor, after update()."""
        self.trust = max(0.0, self.trust - elapsed)
        self.lost = 0.0 if sure >= BEAT_LOST or self.trust else (
            self.lost + elapsed)
        if not self.speed or self.lost >= BEAT_LOST_SECONDS:
            self.running = False
        elif not self.running and sure >= BEAT_SURE:
            self.start(self.low)

    def start(self, speed):
        self.running = True
        self.speed = float(speed)
        self.pause = self.since_check = self.doubtful = self.lost = 0.0

    def current(self):
        if self.fixed is None and not self.running:
            return 0
        return super().current()

    def press(self, action):
        if action in ("faster", "slower") and self.fixed is None \
                and not self.running:
            self.fixed = self.last_speed  # not the speed it would have had
        super().press(action)

    def text(self):
        if self.fixed is None and not self.stopped and not self.running:
            return ("motor waiting for a beat" if self.speed
                    else "motor waiting for sound")
        return super().text()


class Player:
    """Plays files, and hands over their sound at the moment it is heard.

    ffmpeg reads the files, a thread keeps some sound ready, and the callback
    sends it to the speakers.
    """

    def __init__(self, files, delay):
        import numpy
        self.numpy = numpy
        self.files = files
        self.delay = delay - LIGHT_SECONDS
        self.ready = queue.Queue(
            int(PLAY_AHEAD_SECONDS * PLAY_RATE / music.BLOCK_SIZE))
        self.heard = collections.deque()  # (time, file number, sound)
        self.messages = collections.deque()
        self.paused = False
        self.waiting = False       # during the address check
        self.skip = -1             # files up to this number aren't played
        self.current = None        # file number being heard
        self.position = 0.0        # seconds into that file
        self.ended = None          # when the last sound is heard
        self.failed = 0
        self.closing = False
        self.latency = 0.0
        self.process = None        # the running ffmpeg
        self.reader = threading.Thread(target=self.read_all, daemon=True)

    def start(self):
        self.reader.start()

    def close(self):
        """Stop reading, without leaving an ffmpeg behind."""
        self.closing = True
        if self.process:
            self.process.kill()
        if self.reader.is_alive():
            self.reader.join(1)

    def read_all(self):
        for number, file in enumerate(self.files):
            if not self.closing:
                try:
                    self.read(number, file)
                except OSError as error:
                    self.fail(file, error)
        self.put(None)

    def fail(self, file, reason):
        self.failed += 1
        self.messages.append(f"Can't play {file}: {reason}")

    def read(self, number, file):
        # "file:" keeps names with a colon or a leading dash from being misread.
        source = file if "://" in file else "file:" + os.path.abspath(file)
        size = 2 * 4 * music.BLOCK_SIZE  # two channels of 4-byte samples
        sent = 0
        with tempfile.TemporaryFile() as errors:
            # Its own session keeps Ctrl-C from reaching ffmpeg.
            self.process = process = subprocess.Popen(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", source,
                 "-map", "0:a:0", "-f", "f32le", "-ac", "2",
                 "-ar", str(PLAY_RATE), "-"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                start_new_session=True)
            try:
                while number > self.skip:
                    data = process.stdout.read(size)
                    if not data:
                        break
                    sound = self.numpy.frombuffer(data.ljust(size, b"\0"),
                                                  dtype="<f4").reshape(-1, 2)
                    if not self.put((number, sound)):
                        break
                    sent += 1
            finally:
                process.kill()
                process.stdout.close()
                process.wait()
            if not sent and number > self.skip and not self.closing:
                errors.seek(0)
                lines = errors.read().decode(errors="replace").split("\n")
                lines = [line.strip() for line in lines if line.strip()]
                self.fail(file, lines[-1] if lines else "it contains no sound")

    def put(self, item):
        """Wait for room and add the item; return whether that worked."""
        while not self.closing:
            try:
                self.ready.put(item, timeout=0.2)
                return True
            except queue.Full:
                pass
        return False

    def callback(self, output, frames, time_info, status):
        output.fill(0)
        now = time.monotonic()
        latency = time_info.outputBufferDacTime - time_info.currentTime
        if not 0 < latency < 2:    # some systems don't say
            latency = self.latency
        due = now + latency + self.delay
        number = None
        if not (self.paused or self.waiting or self.ended):
            try:
                item = self.ready.get_nowait()
                while item and item[0] <= self.skip:
                    item = self.ready.get_nowait()
                if item:
                    number, sound = item
                    output[:] = sound
                else:
                    self.ended = due
            except queue.Empty:    # the file is read too slowly
                pass
        # Copied, because the system uses the output again.
        self.heard.append((due, number, output.mean(axis=1, keepdims=True)))

    def deliver(self, listener):
        """Give the listener the sound that is being heard now."""
        now = time.monotonic()
        while self.heard and self.heard[0][0] <= now:
            _, number, sound = self.heard.popleft()
            listener.callback(sound, len(sound), None, None)
            if number is not None:
                if number != self.current:
                    self.current, self.position = number, 0.0
                self.position += len(sound) / PLAY_RATE
        if self.ended and now > self.ended + 1:
            if self.failed == len(self.files):
                raise ValueError("None of the files could be played.")
            raise MusicEnded

    def press(self, action):
        if action == "pause":
            self.paused = not self.paused
        elif self.current is not None:
            self.skip = max(self.skip, self.current)
            self.paused = False

    def text(self):
        if self.current is None:
            return "starting the music"
        minutes, seconds = divmod(int(self.position), 60)
        name = os.path.basename(self.files[self.current].rstrip("/"))
        count = (f" ({self.current + 1} of {len(self.files)})"
                 if len(self.files) > 1 else "")
        return (f"{'paused' if self.paused else 'playing'} "
                f"{minutes}:{seconds:02} {name}{count}")


class Meter(analyze.Meter):
    """The bars of analyze.py, with lines of text below them."""

    def show(self, analyzer, shown, elapsed, texts):
        due = self.wait <= elapsed
        if due and self.drawn:
            print(f"\033[{len(texts)}A", end="")
        super().show(analyzer, shown, elapsed)
        if due:
            width = shutil.get_terminal_size().columns - 1
            print("".join(f"\n\r{text[:width]}\033[K" for text in texts),
                  end="", flush=True)


class Pulse:
    """Gives the spot a new color on each beat, which then fades."""

    def __init__(self):
        self.index = 0
        self.since = PULSE_GAP_SECONDS
        self.number = 0
        self.level = PULSE_LOW

    def update(self, tempo, hit, sounding, elapsed):
        """Return (red, green, blue), given whether the bass hit just now."""
        self.since += elapsed
        sure = tempo.sure >= BEAT_SURE
        period = tempo.pulse.period if sure else 0.5
        gap = max(PULSE_GAP_SECONDS, 0.6 * period if sure else 0)
        if sure:  # go by the predicted beat, or a hit that is close to it
            expected = tempo.number != self.number and tempo.place < 0.5
            close = not 0.2 < tempo.place < 0.8
            beat = expected or (hit and close)
        else:
            beat = hit
        self.number = tempo.number
        self.level = PULSE_LOW + (self.level - PULSE_LOW) * math.exp(
            -elapsed / (PULSE_FALL * period))
        if beat and sounding and self.since >= gap:
            self.index = (self.index + 1) % len(PULSE_COLORS)
            self.level, self.since = 1.0, 0.0
        return [part * self.level for part in PULSE_COLORS[self.index]]


class Drop:
    """Notices when a steady beat loses its bass, and when the bass returns."""

    def __init__(self):
        self.enabled = True
        self.reset()

    def reset(self):
        self.rate = 0.0            # bass beats per second
        self.groove = 0.0          # how long there has been a steady beat
        self.since_beat = 0.0
        self.breaking = 0.0        # seconds since the break began, or 0
        self.burst = 0.0           # falls from 1 to 0 after the bass returns

    def update(self, beat, silent, elapsed):
        """Return whether the bass has returned just now."""
        self.burst = max(0.0, self.burst - elapsed / DROP_SECONDS)
        if not self.enabled:
            return False
        self.since_beat = 0.0 if beat else self.since_beat + elapsed
        self.rate += beat / beamshow.BUSY_SECONDS
        self.rate -= self.rate * react.share(elapsed, beamshow.BUSY_SECONDS)

        if self.breaking:
            self.breaking += elapsed
            if beat:
                self.reset()
                self.burst = 1.0
                return True
            if silent or self.breaking > LONGEST_BREAK:
                self.reset()
        elif self.groove >= GROOVE_SECONDS:
            if silent:
                self.reset()
            elif self.since_beat >= BREAK_AFTER_SECONDS:
                self.breaking = elapsed
        elif self.rate >= GROOVE_BEATS:
            self.groove += elapsed
        else:
            self.groove = 0.0
        return False


class Director:
    """Turns the strengths of the three ranges into colors for both lights."""

    def __init__(self, args):
        self.motor = Motor(args.motor, args.rotate)
        self.beat = Beat()
        self.drop = Drop()
        self.pulse = Pulse()
        self.automatic = args.scene is None
        self.scene = self.old_scene = args.scene or 0
        self.scene_time = 0.0      # seconds in this scene, while there is sound
        self.blend = 1.0           # how far the change from old_scene has come
        self.turn = 0              # how far the colors have been swapped around
        self.brightness = args.brightness
        self.dark = False
        self.lit = 1.0             # falls to 0 in a blackout
        self.calm = 0.0            # rises to 1 in a break
        self.spot_leads = True
        self.lead = 1.0
        self.lead_time = self.lead_beats = 0
        # Scenes and breaks change the colors too, so limit the flashes again.
        self.limits = [analyze.FlashLimit(0.01, 0.05, 1) for _ in range(6)]

    def update(self, now, slow, heard, hits, db, tempo, flash, elapsed):
        """Return (spot, beams): red, green and blue from 0 to 1 for each."""
        self.motor.update(heard, hits, db, elapsed)
        self.motor.follow(tempo.sure, elapsed)
        silent = self.motor.silent > beamshow.STOP_SECONDS
        beat = self.beat.update(heard[0], hits[0])
        if self.drop.update(beat, silent, elapsed):
            self.motor.start(self.motor.high)
            self.motor.trust = DROP_TRUST_SECONDS
        self.change_scene(beat, silent, elapsed)
        self.change_lead(beat, elapsed)

        pulse = self.pulse.update(tempo, beat, self.motor.silent < 0.5, elapsed)
        white = analyze.clip((flash - CRASH_START) / (1 - CRASH_START))
        pulse = [max(value, white) for value in pulse]
        old = SCENES[self.old_scene][1](now, slow, self.lead, pulse)
        new = SCENES[self.scene][1](now, slow, self.lead, pulse)
        spot, beams = ([a + (b - a) * self.blend for a, b in zip(*pair)]
                       for pair in zip(old, new))

        # In a break, the spot shows the slow color and the beams are dim.
        goal = 1.0 if self.drop.breaking else 0.0
        self.calm += (goal - self.calm) * react.share(elapsed, 0.3)
        spot = [a + (b - a) * self.calm for a, b in zip(spot, slow)]
        beams = [a * (1 - (1 - BREAK_BEAMS) * self.calm) for a in beams]
        beams[2] = max(beams[2] * OTHER_HIGHS, flash)

        most = elapsed / DARK_SECONDS
        self.lit += min(most, max(-most, (not self.dark) - self.lit))
        spot = [spot[(part - self.turn) % 3] for part in range(3)]
        # Other scenes dim red and green to match blue; "pulse" uses full power.
        power = ((self.scene == PULSE) * self.blend
                 + (self.old_scene == PULSE) * (1 - self.blend)) * (1 - self.calm)
        spot = [value * (1 + (1 / share - 1) * power)
                for value, share in zip(spot, SPOT_SHARES)]
        if self.turn % 2:          # blue and white stay with the crashes
            beams = [beams[1], beams[0], beams[2]]
        shown = [max(value, self.drop.burst) for value in spot + beams]
        shown = [limit.update(value * self.lit * self.brightness / 100, elapsed)
                 for limit, value in zip(self.limits, shown)]
        return shown[:3], shown[3:]

    def change_scene(self, beat, silent, elapsed):
        self.blend = min(1.0, self.blend + elapsed / BLEND_SECONDS)
        if silent:
            return
        self.scene_time += elapsed
        # Change on a beat, or soon after if there is none.
        if (self.automatic and not self.drop.breaking
                and self.scene_time >= SCENE_SECONDS
                and (beat or self.scene_time >= SCENE_SECONDS + 5)):
            self.show_next()
        elif (self.automatic and self.scene in NEED_BEAT
                and not self.motor.running):
            self.show_next()       # it has lost its beat

    def show_next(self):
        following = (self.scene + 1) % len(SCENES)
        while following in NEED_BEAT and not self.motor.running:
            following = (following + 1) % len(SCENES)
        self.show_scene(following)

    def show_scene(self, number):
        self.old_scene, self.scene = self.scene, number % len(SCENES)
        self.scene_time = self.blend = 0.0

    def change_lead(self, beat, elapsed):
        self.lead_time += elapsed
        self.lead_beats += beat
        shortest, longest = DUEL_SECONDS
        if (self.lead_time >= longest or
                self.lead_beats >= DUEL_BEATS and self.lead_time >= shortest):
            self.spot_leads = not self.spot_leads
            self.lead_time = self.lead_beats = 0
        self.lead += (self.spot_leads - self.lead) * react.share(elapsed, 0.15)

    def motor_speed(self):
        if self.dark or (self.drop.breaking and self.motor.fixed is None):
            return 0
        return self.motor.current()

    def press(self, action):
        if isinstance(action, int):
            self.automatic = False
            self.show_scene(action)
        elif action in ("next", "back"):
            self.automatic = False
            self.show_scene(self.scene + (1 if action == "next" else -1))
        elif action == "auto scenes":
            self.automatic = True
            self.scene_time = 0.0
        elif action in ("brighter", "dimmer"):
            change = 10 if action == "brighter" else -10
            self.brightness = min(100, max(10, self.brightness + change))
        elif action == "colors":
            self.turn = (self.turn + 1) % 3
        elif action == "blackout":
            self.dark = not self.dark
        elif action == "drop":
            self.drop.enabled = not self.drop.enabled
            self.drop.reset()
        else:
            self.motor.press(action)

    def text(self):
        if self.dark:
            return "blackout; b ends it"
        scene = f"{self.scene + 1} {SCENES[self.scene][0]}"
        parts = [scene + (", automatic" if self.automatic else ""),
                 f"{self.brightness:.0f}%"]
        if not self.drop.enabled:
            parts.append("drop off")
        if self.drop.burst:
            parts.append("DROP!")
        parts.append("break: motor still"
                     if self.drop.breaking and self.motor.fixed is None
                     else self.motor.text())
        return " | ".join(parts)


class AddressCheck:
    """Lights one light at a time, so that the user can see who answers."""

    def __init__(self, args):
        self.steps = [
            ("only the TCL Spot should be red         "
             f"(address {args.spot_address})",
             (1, 0, 0), (0, 0, 0)),
            ("only the BC-6 should be blue and white  "
             f"(address {args.beam_address})",
             (0, 0, 0), (0, 0, 1)),
        ]
        self.step = None           # None while there is no check
        self.left = 0.0

    def start(self):
        print("Testing the addresses; any key skips this (--no-test always "
              "does):")
        self.step = -1
        self.left = 0.0

    def update(self, elapsed):
        """Return (spot, beams) for the current step, or None when finished."""
        self.left -= elapsed
        if self.left <= 0:
            self.step += 1
            self.left = CHECK_SECONDS
            if self.step == len(self.steps):
                print("If a light stayed dark or both reacted, set its address as "
                      "above, and check\nits cable and power. Press t to test "
                      "again.")
                self.stop()
                return None
            print(f"  {self.step + 1}. Now {self.steps[self.step][0]}",
                  flush=True)
        return self.steps[self.step][1:]

    def stop(self):
        print(flush=True)
        self.step = None


@contextlib.contextmanager
def keyboard():
    """Give a function that returns the keys just pressed."""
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
        return re.findall(r"\x1b[\[O][0-9;]*[A-Za-z~]|.", typed, re.DOTALL)

    before = termios.tcgetattr(source)
    try:
        tty.setcbreak(source)  # report keys at once, without showing them
        yield pressed
    finally:
        termios.tcsetattr(source, termios.TCSADRAIN, before)


def setup_text(args):
    return f"""\
Setting the addresses, on the lights themselves
  TCL Spot  press MENU until the display shows d and a number, then UP or DOWN
            until it shows d{args.spot_address:03}. A dot flashes when it receives DMX.
  BC-6      press MODE until the display shows d and a number, then UP or DOWN
            until it shows d{args.beam_address:03}.
"""


# --- The adapter -------------------------------------------------------------

def find_adapter(port):
    """Return the adapter's port, or explain what to do if there is none."""
    if port:
        if os.path.exists(port) or sys.platform == "win32":
            return port
        raise AdapterError(
            f"There is no adapter at {port}.\n"
            "Check the name, or leave out --port to find the adapter "
            "automatically.")
    import glob
    ports = sorted(glob.glob(light.PORT_PATTERN))
    if len(ports) == 1:
        return ports[0]
    if ports:
        raise AdapterError("Found more than one USB serial adapter. Choose the "
                           "Enttec with one of these:\n"
                           + "\n".join(f"  --port {name}" for name in ports))
    raise AdapterError(
        "Can't find the Enttec DMX adapter.\n"
        "  1. Is it plugged into this computer? Try another USB port, and "
        "connect it\n     without a hub if you use one.\n"
        "  2. If you have only just plugged it in, wait a few seconds.\n"
        "  3. Then start lightshow.py again.\n"
        f"(It should appear as {light.PORT_PATTERN}. If yours has another name, "
        "use --port.)")


def explain(error, port, sent):
    """Return advice for an error from using the adapter."""
    code = getattr(error, "errno", None)
    if sent:
        return (f"Lost the connection to the DMX adapter at {port}.\n"
                "Check its USB plug, then start lightshow.py again.\n"
                f"(Details: {error})")
    if code in (errno.EACCES, errno.EPERM):
        text = f"Found the DMX adapter at {port}, but you may not use it.\n"
        if sys.platform.startswith("linux"):
            text += ("Run this once, then log out and back in:\n"
                     "  sudo usermod -aG dialout $USER")
        return text
    if code == errno.EBUSY:
        return (f"The DMX adapter at {port} is in use.\n"
                "Quit the other program, such as QLC+ or another light script.")
    return (f"Found the DMX adapter at {port}, but can't open it.\n"
            "Unplug it, plug it in again and check that no other program is "
            f"using it.\n(Details: {error})")


def send(port, next_frame, seconds):
    """Send frames as light.send does, but explain problems with the adapter."""
    sent = False
    failures = [OSError]  # includes serial.SerialException
    with contextlib.suppress(ImportError):
        import termios
        failures.append(termios.error)

    def frame():
        nonlocal sent
        result = next_frame()
        sent = True
        return result

    try:
        light.send(port, frame, seconds)
    except tuple(failures) as error:
        raise AdapterError(explain(error, port, sent)) from error
# ----------------------------------------------------------------------------


def build_levels(args, spot, beams, speed):
    """Return {DMX channel: level} for both lights."""
    spot_levels = light.color_levels(
        [255 * min(1, value * share) for value, share in zip(spot, SPOT_SHARES)],
        100)
    beam_levels = beamshow.light_levels([255 * value for value in beams], speed)
    return {**{args.spot_address - 1 + channel: level
               for channel, level in spot_levels.items()},
            **{args.beam_address - 1 + channel: level
               for channel, level in beam_levels.items()}}


def parse_scene(text):
    names = [scene[0] for scene in SCENES]
    if text.lower() in names:
        return names.index(text.lower())
    if text.isdecimal() and 1 <= int(text) <= len(SCENES):
        return int(text) - 1
    raise argparse.ArgumentTypeError(
        f"unknown scene '{text}'; use 1-{len(SCENES)} or one of: "
        f"{', '.join(names)}")


def parse_delay(text):
    try:
        value = float(text)
    except ValueError:
        value = math.inf
    if not -1000 <= value <= 3000:
        raise argparse.ArgumentTypeError(
            "must be a number of milliseconds from -1000 to 3000")
    return value


def check_files(parser, args):
    if args.play is None:
        if args.delay is not None:
            parser.error("--delay only works with --play")
        return
    if args.device is not None:
        parser.error("--device chooses a microphone, so it can't be combined "
                     "with --play")
    for file in args.play:
        if "://" not in file and not os.path.isfile(file):
            parser.error(f"there is no file '{file}'")


def check_addresses(parser, args):
    spot, beams = args.spot_address, args.beam_address
    for name, first, count in (("TCL Spot", spot, SPOT_CHANNELS),
                               ("BC-6", beams, BEAM_CHANNELS)):
        if first + count - 1 > light.DMX_CHANNELS:
            parser.error(f"the {name} needs {count} channels, so its address "
                         f"can be at most {light.DMX_CHANNELS - count + 1}")
    if spot < beams + BEAM_CHANNELS and beams < spot + SPOT_CHANNELS:
        parser.error(
            f"the lights' channels overlap: the TCL Spot uses {spot}-"
            f"{spot + SPOT_CHANNELS - 1} and the BC-6 {beams}-"
            f"{beams + BEAM_CHANNELS - 1}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Make a TCL Spot and a BC-6 Beam Effect follow music "
                    "together.",
        epilog="Scenes\n" + "\n".join(
            f"  {number} {name:10} {text}"
            for number, (name, _, text) in enumerate(SCENES, 1))
        + "\n\n" + COMMANDS + "With --play\n" + PLAY_COMMANDS)
    parser.add_argument("-c", "--scene", type=parse_scene, metavar="NAME",
                        help="stay in this scene, by name or number (default: "
                             "change automatically)")
    parser.add_argument("-P", "--play", nargs="+", metavar="FILE",
                        help="play these music files and follow them, instead "
                             "of the microphone; needs ffmpeg")
    parser.add_argument("-D", "--delay", type=parse_delay, metavar="MS",
                        help="with --play, make the lights this many "
                             "milliseconds later, such as 200 for Bluetooth "
                             "speakers (default: 0)")
    parser.add_argument("-n", "--no-test", action="store_true",
                        help="start without testing the addresses")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music)")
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
    motor.add_argument("-R", "--motor", type=beamshow.parse_speeds,
                       default=beamshow.MOTOR_RANGE, metavar="SLOWEST-FASTEST",
                       help="range of the automatic motor speed (default: "
                            f"{'-'.join(map(str, beamshow.MOTOR_RANGE))})")
    motor.add_argument("-r", "--rotate", type=beam.parse_rotation,
                       metavar="SPEED",
                       help="keep the motor at speed 1-100, or 0 for still")
    parser.add_argument("-m", "--min", type=light.parse_brightness, default=10,
                        metavar="PERCENT",
                        help="brightness during silence, as a share of "
                             "--brightness (default: 10)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-d", "--device", type=music.parse_device,
                        help="microphone number or name (default: system input)")
    for letter, name, address in (("T", "spot", SPOT_ADDRESS),
                                  ("C", "beam", BEAM_ADDRESS)):
        parser.add_argument(f"-{letter}", f"--{name}-address",
                            type=light.parse_address, default=address,
                            metavar="ADDRESS",
                            help="DMX start address of the "
                                 + ("TCL Spot" if name == "spot" else "BC-6")
                                 + " (default: %(default)s)")
    parser.add_argument("-p", "--port",
                        help="serial port (default: the only adapter found)")
    parser.add_argument("-t", "--time", type=light.parse_seconds,
                        metavar="SECONDS",
                        help="stop after this long (default: run until q)")
    args = parser.parse_args(argv)
    args.channels = [getattr(args, name) for name in analyze.NAMES]
    if not any(args.channels):
        parser.error("at least one of --bass, --mid and --high must be above 0")
    check_addresses(parser, args)
    check_files(parser, args)
    return args


def open_sound(args, sounddevice, listener, player):
    """Return a stream from the microphone, or to the speakers with a player."""
    try:
        if player:
            stream = sounddevice.OutputStream(
                samplerate=PLAY_RATE, channels=2, blocksize=music.BLOCK_SIZE,
                dtype="float32", callback=player.callback)
            player.latency = stream.latency
            return stream
        return sounddevice.InputStream(
            device=args.device, channels=1, blocksize=music.BLOCK_SIZE,
            dtype="float32", callback=listener.callback)
    except (ValueError, sounddevice.PortAudioError) as error:
        if player:
            raise ValueError(f"Can't use the speakers: {error}") from error
        raise ValueError(f"Can't use the microphone: {error}\n"
                         "To see the choices for --device, run: "
                         "music.py --list-devices") from error


def run(args, sounddevice):
    import numpy
    if args.play and not shutil.which("ffmpeg"):
        raise ValueError("--play needs ffmpeg, which isn't installed or can't "
                         "be found. To install it:\n  "
                         + ("brew install ffmpeg" if sys.platform == "darwin"
                            else "sudo apt install ffmpeg"))
    print(setup_text(args))
    port = find_adapter(args.port)
    ranges = [analyze.RANGES_HZ[name] for name in analyze.NAMES]
    used = [channel > 0 for channel in args.channels]
    listener = Listener(ranges)
    tempo = Tempo(numpy)
    crash = Crash(numpy)
    pure = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]  # keeps the ranges apart
    mixers = [analyze.Mixer(pure, used, args.min, 100) for _ in range(2)]
    director = Director(args)
    check = AddressCheck(args)
    player = Player(args.play, (args.delay or 0) / 1000) if args.play else None
    director.motor.audible = not player
    commands = COMMANDS + (PLAY_COMMANDS if player else "")
    meter = Meter(ranges, pure, used) if Meter.usable() else None
    warned = False

    def tell(text):
        """Print below the bars, which then continue further down."""
        if meter:
            meter.close()
        print(text, flush=True)

    def press(key):
        action = KEYS.get(key.lower() if len(key) == 1 else key)
        if action == "quit":
            raise KeyboardInterrupt
        if check.step is not None:
            check.stop()           # any key skips the rest of the check
        elif action == "help":
            tell("\n" + commands)
        elif action == "test":
            tell("\n" + setup_text(args))
            check.start()
        elif action in ("pause", "skip"):
            if player:
                player.press(action)
        elif action is not None:
            director.press(action)
            if meter:  # show each range in the color it has now
                meter.codes = [1 << (i + director.turn) % 3 for i in range(3)]
            else:
                print(director.text(), flush=True)

    def next_frame():
        nonlocal previous, warned
        now = time.monotonic()
        elapsed, previous = now - previous, now
        if player:
            player.waiting = check.step is not None
            player.deliver(listener)
            while player.messages:
                tell(player.messages.popleft())
        powers, total, tones = listener.take()
        shown, slow = (analyzer.update(powers, total, tones, elapsed)
                       for analyzer in analyzers)
        tempo.update(listener.take_blocks(), elapsed)
        flash = crash.update(analyzers[0].dbs[2], analyzers[0].heard[2], elapsed)
        for key in pressed():
            press(key)
        if (not player and not warned and not listener.heard_anything
                and now - started > music.SILENCE_WARNING_SECONDS):
            warned = True
            tell(f"No sound at all from the microphone. {music.SILENCE_ADVICE}, "
                 "or choose another input with --device.")

        if check.step is not None:
            lights = check.update(elapsed)
            if lights:
                return light.build_frame(build_levels(args, *lights, 0), 1)
        lights = director.update(
            *([value / 255 for value in mixer.mix(amounts)]
              for mixer, amounts in zip(mixers, (shown, slow))),
            analyzers[0].heard, analyzers[0].hits, react.to_db(total),
            tempo, flash, elapsed)
        if meter:
            texts = [f"{tempo.text()} | {crash.text()}", director.text()]
            if player:
                texts.append(player.text())
            meter.show(analyzers[0], shown, elapsed, texts)
        return light.build_frame(
            build_levels(args, *lights, director.motor_speed()), 1)

    stream = open_sound(args, sounddevice, listener, player)
    listener.set_rate(stream.samplerate)
    analyzers = [analyze.Analyzer(args.sensitivity, args.channels,
                                  args.separation, smooth,
                                  analyze.Noise(listener.tone_hz, ranges))
                 for smooth in (args.smooth, max(args.smooth, WASH_SMOOTH))]
    try:
        with stream, keyboard() as pressed:
            print(commands)
            print(f"DMX adapter found at {port}\n", flush=True)
            if sys.stdin.isatty() and not args.no_test:
                check.start()
            if player:
                player.waiting = check.step is not None
                player.start()
            started = previous = time.monotonic()
            send(port, next_frame, args.time)
    finally:
        if player:
            player.close()
        if meter:
            meter.close()


def main():
    args = parse_args()
    try:
        import numpy  # noqa: F401
        import serial  # noqa: F401
        import sounddevice
    except (ImportError, OSError) as error:  # OSError: no PortAudio library
        sys.exit(f"lightshow.py: {error}; see README.md for setup")

    try:
        run(args, sounddevice)
    except KeyboardInterrupt:
        pass
    except MusicEnded:
        print("The music has ended.")
    except (AdapterError, OSError, ValueError,
            sounddevice.PortAudioError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
