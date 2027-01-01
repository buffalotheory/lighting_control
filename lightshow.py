#!/usr/bin/env python3
"""Make two DMX lights follow music together, at the computer's microphone.

A Eurolite LED PARty TCL Spot fills the room with color, while a Eurolite LED
BC-6 Beam Effect adds moving beams. Scenes decide how the two share the music.
"""

import argparse
import contextlib
import errno
import os
import re
import select
import sys
import time

import analyze
import beam
import beamshow
import flow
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
DUEL_REST = 0.12           # brightness of the light that isn't leading
SPOT_GLOW = 0.08           # least brightness of the spot in "split"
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

CHECK_SECONDS = 4          # length of each step of the address check
DARK_SECONDS = 0.5         # length of the fade to and from a blackout

COMMANDS = """\
Commands
  1-5            choose a scene        0         change scenes automatically
  right/left     next/previous scene   c         swap the colors around
  + / -          brightness            b         blackout on/off
  up/down        set the motor speed   a         automatic motor speed
  m              stop/start the motor  d         break and drop on/off
  t              test the addresses    h         show this list
  q              quit
"""

KEYS = {
    "\x1b[C": "next", "\x1bOC": "next", " ": "next",
    "\x1b[D": "back", "\x1bOD": "back", "\x7f": "back", "\x08": "back",
    "\x1b[A": "faster", "\x1bOA": "faster",
    "\x1b[B": "slower", "\x1bOB": "slower",
    "a": "automatic", "m": "motor", "0": "auto scenes",
    "+": "brighter", "=": "brighter", "-": "dimmer", "_": "dimmer",
    "c": "colors", "b": "blackout", "d": "drop", "t": "test", "h": "help",
    "?": "help", "q": "quit",
}


class AdapterError(Exception):
    """A problem with the DMX adapter, explained for the user."""


# --- Scenes ------------------------------------------------------------------
# Each takes the strength, 0-1, of bass, midrange and highs: as they are, and
# changing slowly. It returns the strengths to show on the spot and the beams.

def unison(now, slow, lead):
    return now, now


def opposites(now, slow, lead):
    # Each color is bright on one light while it is dark on the other, so the two
    # lights never add up to faster flashes.
    return [max(0.0, max(slow) - value) for value in now], now


def layers(now, slow, lead):
    return slow, now


def split(now, slow, lead):
    return [max(now[0], SPOT_GLOW), 0.0, 0.0], [0.0, *now[1:]]


def duel(now, slow, lead):
    spot = DUEL_REST + (1 - DUEL_REST) * lead
    beams = DUEL_REST + (1 - DUEL_REST) * (1 - lead)
    return [value * spot for value in now], [value * beams for value in now]


SCENES = [
    ("unison", unison, "both lights show the same colors"),
    ("opposites", opposites, "the spot fills in the colors that the beams leave dark"),
    ("layers", layers, "slow color from the spot, lively beams on top"),
    ("split", split, "the spot has the bass, the beams midrange and highs"),
    ("duel", duel, "the lights take turns leading"),
]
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
        self.motor = beamshow.Motor(args.motor, args.rotate)
        self.beat = Beat()
        self.drop = Drop()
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

    def update(self, now, slow, heard, hits, db, elapsed):
        """Return (spot, beams): red, green and blue from 0 to 1 for each."""
        self.motor.update(heard, hits, db, elapsed)
        silent = self.motor.silent > beamshow.STOP_SECONDS
        beat = self.beat.update(heard[0], hits[0])
        if self.drop.update(beat, silent, elapsed):
            self.motor.speed = float(self.motor.high)
            self.motor.pause = 0.0
        self.change_scene(beat, silent, elapsed)
        self.change_lead(beat, elapsed)

        old = SCENES[self.old_scene][1](now, slow, self.lead)
        new = SCENES[self.scene][1](now, slow, self.lead)
        spot, beams = ([a + (b - a) * self.blend for a, b in zip(*pair)]
                       for pair in zip(old, new))

        # In a break, the spot shows the slow color and the beams are dim.
        goal = 1.0 if self.drop.breaking else 0.0
        self.calm += (goal - self.calm) * react.share(elapsed, 0.3)
        spot = [a + (b - a) * self.calm for a, b in zip(spot, slow)]
        beams = [a * (1 - (1 - BREAK_BEAMS) * self.calm) for a in beams]

        most = elapsed / DARK_SECONDS
        self.lit += min(most, max(-most, (not self.dark) - self.lit))
        shown = []
        for values in (spot, beams):
            values = [max(value, self.drop.burst) for value in values]
            shown += [values[(part - self.turn) % 3] for part in range(3)]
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
            self.show_scene(self.scene + 1)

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
            (f"only the TCL Spot should be red   (address {args.spot_address})",
             (1, 0, 0), (0, 0, 0)),
            (f"only the BC-6 should be blue      (address {args.beam_address})",
             (0, 0, 0), (0, 0, 1)),
        ]
        self.step = None           # None while there is no check
        self.left = 0.0

    def start(self):
        print("Testing the addresses; any key skips this:")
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
    balance = [share / max(flow.BALANCE) for share in flow.BALANCE]
    spot_levels = light.color_levels(
        [255 * value * share for value, share in zip(spot, balance)], 100)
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
        + "\n\n" + COMMANDS)
    parser.add_argument("--scene", type=parse_scene, metavar="NAME",
                        help="stay in this scene, by name or number (default: "
                             "change automatically)")
    parser.add_argument("--no-test", action="store_true",
                        help="start without testing the addresses")
    parser.add_argument("-s", "--sensitivity", type=light.parse_speed,
                        metavar="1-100",
                        help="higher reacts to quieter sound (default: adjusts "
                             "itself to the music)")
    for name in analyze.NAMES:
        parser.add_argument(f"--{name}", type=analyze.parse_channel, default=50,
                            metavar="0-100",
                            help=f"sensitivity of the {name} range; 50 is "
                                 "normal, 0 is off (default: 50)")
    parser.add_argument("--separation", type=light.parse_brightness,
                        default=analyze.DEFAULTS["separation"], metavar="0-100",
                        help="how much the strongest range dims the others "
                             "(default: %(default)s)")
    parser.add_argument("--smooth", type=light.parse_brightness,
                        default=analyze.DEFAULTS["smooth"], metavar="0-100",
                        help="how gently the colors change; 0 is the most "
                             "responsive (default: %(default)s)")
    motor = parser.add_mutually_exclusive_group()
    motor.add_argument("--motor", type=beamshow.parse_speeds,
                       default=beamshow.MOTOR_RANGE, metavar="SLOWEST-FASTEST",
                       help="range of the automatic motor speed (default: "
                            f"{'-'.join(map(str, beamshow.MOTOR_RANGE))})")
    motor.add_argument("-r", "--rotate", type=beam.parse_rotation,
                       metavar="SPEED",
                       help="keep the motor at speed 1-100, or 0 for still")
    parser.add_argument("--min", type=light.parse_brightness, default=10,
                        metavar="PERCENT",
                        help="brightness during silence, as a share of "
                             "--brightness (default: 10)")
    parser.add_argument("-b", "--brightness", type=light.parse_brightness,
                        default=100, metavar="PERCENT",
                        help="brightness at full volume (default: 100)")
    parser.add_argument("-d", "--device", type=music.parse_device,
                        help="microphone number or name (default: system input)")
    for name, address in (("spot", SPOT_ADDRESS), ("beam", BEAM_ADDRESS)):
        parser.add_argument(f"--{name}-address", type=light.parse_address,
                            default=address, metavar="ADDRESS",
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
    return args


def run(args, sounddevice):
    print(setup_text(args))
    port = find_adapter(args.port)
    ranges = [analyze.RANGES_HZ[name] for name in analyze.NAMES]
    used = [channel > 0 for channel in args.channels]
    listener = analyze.Listener(ranges)
    pure = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]  # keeps the ranges apart
    mixers = [analyze.Mixer(pure, used, args.min, 100) for _ in range(2)]
    director = Director(args)
    check = AddressCheck(args)
    meter = (beamshow.Meter(ranges, pure, used) if beamshow.Meter.usable()
             else None)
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
            tell("\n" + COMMANDS)
        elif action == "test":
            tell("\n" + setup_text(args))
            check.start()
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
        powers, total, tones = listener.take()
        shown, slow = (analyzer.update(powers, total, tones, elapsed)
                       for analyzer in analyzers)
        for key in pressed():
            press(key)
        if (not warned and not listener.heard_anything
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
            analyzers[0].heard, analyzers[0].hits, react.to_db(total), elapsed)
        if meter:
            meter.show(analyzers[0], shown, elapsed, director.text())
        return light.build_frame(
            build_levels(args, *lights, director.motor_speed()), 1)

    try:
        stream = sounddevice.InputStream(
            device=args.device, channels=1, blocksize=music.BLOCK_SIZE,
            dtype="float32", callback=listener.callback)
    except (ValueError, sounddevice.PortAudioError) as error:
        raise ValueError(f"Can't use the microphone: {error}\n"
                         "To see the choices for --device, run: "
                         "music.py --list-devices") from error
    listener.set_rate(stream.samplerate)
    analyzers = [analyze.Analyzer(args.sensitivity, args.channels,
                                  args.separation, smooth,
                                  analyze.Noise(listener.tone_hz, ranges))
                 for smooth in (args.smooth, max(args.smooth, WASH_SMOOTH))]
    try:
        with stream, keyboard() as pressed:
            print(COMMANDS)
            print(f"DMX adapter found at {port}\n", flush=True)
            if sys.stdin.isatty() and not args.no_test:
                check.start()
            started = previous = time.monotonic()
            send(port, next_frame, args.time)
    finally:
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
    except (AdapterError, OSError, ValueError,
            sounddevice.PortAudioError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
