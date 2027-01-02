# DMX light control

Controls a Eurolite LED PARty TCL Spot (No. 42110193) from the command line,
using an Enttec Open DMX USB adapter. `beam.py` and `beamshow.py` control a second
light, a Eurolite LED BC-6 Beam Effect (No. 51918806), and `lightshow.py` controls
both together. All other scripts are for the TCL Spot.

- `light.py` sets a static color, strobe, or the light's own sound control.
- `music.py` makes the brightness follow the sound at the computer's microphone.
- `flow.py` is soothing: colors flow slowly through a palette, while the
  brightness swells gently with the sound.
- `react.py` is lively: colors change faster as the music gets louder and busier,
  and each beat pushes them on.
- `analyze.py` shows the bass, midrange and highs of music in separate colors.
- `interpret.py` (experimental) goes by what it hears: white in silence, brighter
  and more colored when louder, with separate palettes for speaking, music and
  quiet.
- `beam.py` shows presets on the BC-6, or sets its color, rotation and built-in
  effects.
- `beamshow.py` makes the BC-6 follow music: bass, midrange and highs light separate
  beams, and the motor turns faster in busier music.
- `lightshow.py` makes both lights follow music together, in six scenes, from the
  microphone or from music files.

Keep the scripts and the palette files (`aurora.txt`, `cold.txt`, `forest.txt`,
`warm.txt`) in the same folder, since they depend on each other. The same files
work on macOS and Linux.

Quick start, once set up:

```
python light.py red -t 5      # check that the light responds
python flow.py forest         # relax
python react.py               # party
python analyze.py             # see the bass, vocals and cymbals
python interpret.py           # present, or see what it makes of a sound
python beam.py                # BC-6: step through the presets
python beamshow.py            # BC-6: follow the music
python lightshow.py           # both lights: follow the music
```

Here and below, `python` stands for `~/dmxtest/bin/python` on macOS or `python3`
on Linux.

For a guided tour, from a single color to the `interpret.py` presets, see `demo.md`.
For the rules that turn sound into light in `lightshow.py`, see `algorithms.md`.

## Setup

### Hardware

```
computer --USB--> Enttec Open DMX USB --DMX cable--> light (DMX IN)
```

The light has 3-pin DMX connectors. A single light on a very short cable has
worked without a terminator. For longer cables or several lights, the manual
calls for a 120 ohm terminator in the last light's DMX OUT.

### Software

Requires Python 3.9 or later and pyserial. All scripts except `light.py` also
need sounddevice and numpy.

#### macOS

Install the libraries in their own environment:

```
python3 -m venv ~/dmxtest
~/dmxtest/bin/pip install pyserial sounddevice numpy
```

Run the scripts with `~/dmxtest/bin/python`.

#### Linux (Ubuntu)

```
sudo apt install python3-serial python3-numpy python3-sounddevice libportaudio2
sudo usermod -aG dialout $USER
```

Log out and back in for the second command to take effect; it gives you access to
the serial port. Run the scripts with `python3`.

If a script stops with "PortAudio library not found", `libportaudio2` is missing.
This happens when sounddevice was installed with `pip`, which on Linux doesn't
include PortAudio:

```
sudo apt install libportaudio2
```

### The light

On the light, press MENU until the display shows `d` and a number, then use
UP/DOWN to set it to `d001`. This selects DMX mode with start address 1. A dot
flashes in the display while the light is receiving DMX.

Quit any other program using the adapter, such as QLC+.

For the BC-6, press MODE until the display shows `d` and a number, then use
UP/DOWN to set the address. `beam.py`, `beamshow.py` and
`lightshow.py` expect address 6.

If both lights share a cable, their channels must not overlap. The TCL Spot uses
5 channels (1-5 at address 1), so address 6 is the lowest that works for the
BC-6. Only one script can use the adapter at a time. `lightshow.py` controls both
lights; every other script sends 0 to the other light.

### Short options

Every option has a one-letter form, listed in each script's table below. Capitals
matter: `-m` is `--min`, and `-M` is `--mid`. These two do the same:

```
python lightshow.py --no-test --scene pulse --play song.mp3
python lightshow.py -n -c pulse -P song.mp3
```

## light.py

```
python light.py COLOR [options]
python light.py [COLOR] --strobe SPEED [options]
python light.py --sound [options]
python light.py --raw CH=LEVEL,... [options]
```

Examples:

```
python light.py red
python light.py orange -b 40
python light.py '#FF8800' -b 75
python light.py blue -t 10
python light.py off
python light.py --strobe 10
python light.py magenta --strobe 10 -b 50
python light.py --sound
python light.py --raw 1=255,3=128,4=255
```

| Option | Meaning | Default |
|---|---|---|
| `COLOR` | Color name or hex value (quote the `#`, or leave it out) | |
| `-b`, `--brightness` | Brightness, 0-100% | 100 |
| `-s`, `--strobe` | Flash the color at this speed, 1-100 | off; color is white if not given |
| `-l`, `--sound` | Change color to music, using the light's microphone | off |
| `-a`, `--address` | Light's DMX start address | 1 |
| `-p`, `--port` | Serial port | the only `/dev/cu.usbserial-*` (macOS) or `/dev/ttyUSB*` (Linux) found |
| `-t`, `--time` | Stop after this many seconds | run until Ctrl-C |
| `-r`, `--raw` | Set channels directly, levels 0-255 | |

Color names: off, red, green, blue, white, warm, yellow, orange, cyan, magenta,
purple, pink.

The command keeps sending until it is stopped. What the light does after that
depends on the light: it may hold the color, go dark or start a built-in program.

## beam.py

For the Eurolite LED BC-6 Beam Effect, at address 6.

```
python beam.py                        # presets, starting with the first
python beam.py --preset aurora30
python beam.py --preset party60 --sound
python beam.py -r 0                   # presets without the motor, until you start it
python beam.py red
python beam.py red+blue -b 40
python beam.py all --rotate 20
python beam.py --fade 10 --rotate 5
python beam.py off
```

With a `COLOR`, `--fade` or `--blink` it shows just that. Otherwise it shows the
presets.

| Option | Meaning | Default |
|---|---|---|
| `COLOR` | `red`, `green`, `blue`, a mix such as `red+blue`, `all` or `off` | show the presets |
| `-P`, `--preset` | Name or number of the preset to start with | 1 |
| `-b`, `--brightness` | Brightness, 0-100% | 100 |
| `-r`, `--rotate` | Turn the beams at this speed, 1-100, or 0 for still | 0, or the presets' own speeds |
| `-f`, `--fade` | The light's own color fade at this speed, 1-100 | off |
| `-k`, `--blink` | Blink the color (all colors if none is given) | off |
| `-l`, `--sound` | React to sound with the light's microphone: `blink`, `change` or `own` | off; `blink` if no kind is given |
| `-a`, `--address` | Light's DMX start address | 6 |
| `-p`, `-t` | Port and time, as for `light.py` | |

The light has two red LEDs and one each in green, yellow, blue and white. Yellow
always comes on with green, and white with blue, so the exact colors of
`light.py` and of the palettes aren't possible.

`--fade` chooses its own colors, so it can't be combined with `COLOR` or `-b`.
The light turns off when the script stops.

### BC-6 presets

| Key | Action |
|---|---|
| Right arrow or space | Next preset; after the last comes the first |
| Left arrow or backspace | Previous preset |
| Up or down arrow | Motor speed up or down by 1, from 0 (still) to 100; hold to repeat |
| `m` | Stop or start the motor |
| `s` | Next sound mode: off, `blink`, `change`, `own` |
| `q` or Ctrl-C | Quit |

Each preset describes its settings when it starts.

A preset can set its own motor speed, including 0 for still. If its speed in
`PRESETS` is `None`, the motor keeps the speed in use, including changes made with
the arrows. The motor is still at the start unless the first preset shown sets a
speed.

With `-r`, the presets' own speeds are ignored: the motor starts at the given speed
and only the keys change it. This is handy for comparing presets at the same speed.

A motor stopped with `m` stays stopped in the next presets too, until `m` is pressed
again; meanwhile the arrows change the speed it will start at. If the motor is only
still because its speed is 0, `m` starts it at the last speed used.

| # | Name | Colors |
|---|---|---|
| 1 | `ember` | Red, swelling 40-60% every 20 seconds |
| 2 | `hearth` | `warm.txt`, 60-second cycle |
| 3 | `woods` | `forest.txt`, 60-second cycle |
| 4 | `ocean` | `cold.txt`, 60-second cycle |
| 5 | `cold3` | `cold.txt`, 10-second cycle |
| 6 | `tides` | Red, green and blue each swelling at their own pace |
| 7 | `prism10` | The light's own fade, speed 10 |
| 8 | `prism20` | The light's own fade, speed 20 |
| 9 | `moonlight` | Blue and white at 40% |
| 10 | `aurora10` | `aurora.txt`, 10-second cycle |
| 11 | `aurora30` | `aurora.txt`, 30-second cycle |
| 12 | `mirrorball100` | All colors, steady at 100% |
| 13 | `carousel1` | Red, green and blue, 1 second each, blended |
| 14 | `carousel2` | The same, 2 seconds each |
| 15 | `carousel4` | The same, 4 seconds each |
| 16 | `party60` | The light's own fade, speed 60 |
| 17 | `party99` | The light's own fade, speed 99 |

None of them sets a motor speed at the moment, so start the motor with `m`, the up
arrow or `-r`.

The motor is louder at some speeds than others. In testing, 90 was quiet, 70 fairly
good, and 80 loud at times. Speed 100 is the fastest possible, since it already
sends the highest DMX level, 255. `-r` and `-b` apply to every preset, except
that `-b` has no effect on the `prism` and `party` presets, where the light sets
the brightness.

To change or add presets, edit `PRESETS` at the top of `beam.py`.

### BC-6 sound modes

**Warning:** `--sound` and `--blink` may flash quickly, and the manual doesn't say
how fast. Don't use them near people with photosensitive epilepsy.

`--sound` uses the microphone in the light, not the computer's. It can be added to
a color, to `--fade` or to any preset, but not to `--blink` or `off`:

| Kind | What the light does | With presets |
|---|---|---|
| `blink` | Blinks to the sound | Should keep the colors and motor. May conflict with the light's own fade in the `prism` and `party` presets |
| `change` | Changes color to the sound | Replaces the colors, so all presets look the same unless they set a motor speed |
| `own` | Runs its own sound program, motor included | Replaces the colors and probably the motor speed, so all presets may look the same |

The modes were tested on the light with all colors on, and `change` with the motor
at full speed; the combinations with presets are still to be tried.

The microphone isn't very sensitive, so these modes suit loud music. The
sensitivity appears to be fixed: the manual lists no setting, its drawing shows no
knob, and in testing the lowest and highest levels for sound on channel 1 (64 and
127) and channel 6 (192 and 255) reacted the same. To get a stronger
reaction, turn the microphone side of the light toward a speaker, or move the two
closer together.

### BC-6 channels

Relative to the start address:

| Channel | Function | Levels |
|---|---|---|
| 1 | Mode | 0-63 off, 64-127 sound, 128-191 automatic, 192-255 DMX |
| 2 | Red | 0-255 |
| 3 | Green and yellow | 0-255 |
| 4 | Blue and white | 0-255 |
| 5 | Color programs | 0-3 off, 4-31 color selection, 32-127 color change, 128-255 color change to sound |
| 6 | Blink | 0-63 off, 64-191 automatic, 192-255 to sound |
| 7 | Fade | 0-15 off, 16-223 slow to fast, 224-255 to sound |
| 8 | Motor | 0-95 still, 96-255 turning |
| 9 | Motor speed | 0-255 |

Channel 8 only switches the motor on and off: in testing, levels 96, 175 and 255
all gave the same speed. Channel 9 alone sets the speed.

To try levels directly, use `light.py` with the BC-6's address. Channel 1 must be
192 or higher:

```
python light.py --raw 1=255,2=255,7=100 -a 6
```

The channel table comes from the manual (pages 12 and 22), saved as a PDF in
`manuals/`. Only the German part mentions yellow and white.

## beamshow.py

```
python beamshow.py
python beamshow.py --separation 80
python beamshow.py --motor 30-70
python beamshow.py -r 95
```

This makes the BC-6 follow music at the computer's microphone. It splits the sound
into the same three ranges as `analyze.py`, each with its own beams:

| Range | Beams |
|---|---|
| bass | red |
| mid | green and yellow |
| high | blue and white |

In silence, the last colors stay on as a dim glow and the motor stops.

**Warning:** the beams can flicker quickly between strong colors, which can trigger
seizures in people with photosensitive epilepsy. Each color is limited to about
three large flashes a second, but together they can change more often. A higher
`--smooth` is gentler.

The default settings have been tried with real music on the light and work well.

| Option | Meaning | Default |
|---|---|---|
| `-R`, `--motor` | Slowest and fastest automatic motor speed, 1-100 | 20-95 |
| `-r`, `--rotate` | Keep the motor at this speed, 0-100, where 0 is still; can't be combined with `--motor` | automatic |
| `-a`, `--address` | DMX start address | 6 |
| `-s`, `-B`/`--bass`, `-M`/`--mid`, `-H`/`--high`, `-x`/`--separation`, `-S`/`--smooth`, `-m`/`--min` | As for `analyze.py` | |
| `-b`, `-d`, `-p`, `-t` | As for `music.py` | |

| Key | Action |
|---|---|
| Up or down arrow | Set the motor speed yourself, in steps of 1 |
| `a` | Make the motor speed automatic again |
| `m` | Stop or start the motor |
| `q` or Ctrl-C | Quit |

While running, it shows the same bars as `analyze.py`, with the motor speed below.

### Automatic motor speed

The speed follows how many new sounds, such as drum beats and notes, start each
second. Loudness alone isn't enough: the script adapts to quiet music, so a calm
song would turn the motor just as fast. Music that gets much quieter also slows the
motor, and speeds between 75 and 85 are skipped because the motor can be loud there.

The microphone can hear the motor, which could then keep itself going after the music
ends. So when the sound drops a lot or has almost no new sounds, the motor pauses for
about a second to listen. In very calm music, this can happen about every 30 seconds.
After the music ends, the motor can take about 10 seconds to stop, or longer if it is
as loud as the music at the microphone; moving the microphone away from the light
helps.

To adjust this, change the settings at the top of `beamshow.py`:

- `BUSY`: new sounds per second for the slowest and fastest speeds. Lower the second
  number if the motor is too slow in lively music, and raise it if too fast.
- `NOISY_SPEEDS`: the speeds to skip.
- `BUSY_SECONDS` and `SPEED_CHANGE`: how quickly the motor follows the music.

The tips under Tuning in the `analyze.py` section apply here too, except for the
options that change the frequency ranges.

## lightshow.py

```
python lightshow.py
python lightshow.py --scene layers
python lightshow.py --scene pulse --play song.mp3
python lightshow.py --no-test --motor 30-70
python lightshow.py --play song.mp3
```

Both lights follow music at the computer's microphone, or music files that the script
plays itself: the TCL Spot fills the room
with color, and the BC-6 adds moving beams. The TCL Spot has to be at address 1 and
the BC-6 at address 6, unless you use the address options.

At the start, the script explains how to set the addresses. It then lights the spot
red and the BC-6 blue and white for 4 seconds each, so that you can see whether each
responds. Any key skips this, and `-n` starts without it. If the adapter is missing
or can't be used, it says what to do.

**Warning:** the lights can flicker quickly between strong colors, which can trigger
seizures in people with photosensitive epilepsy. Each color is limited to about three
large flashes a second, but together they can change more often.

| # | Scene | What happens |
|---|---|---|
| 1 | `unison` | Both lights show the same colors |
| 2 | `opposites` | The spot fills in the colors that the beams leave dark |
| 3 | `layers` | Slow color from the spot, lively beams on top |
| 4 | `split` | The spot has the bass, the beams midrange and crashes |
| 5 | `duel` | The lights take turns leading |
| 6 | `pulse` | The spot jumps to a new strong color on every beat; the beams are dimmer |

Scenes change by themselves after about 40 seconds of music. `duel` and
`pulse` are only used while there is a regular beat, unless you choose them yourself.

`pulse` has the strongest changes of all scenes, so take the warning above especially
seriously there. To adjust it, change the `PULSE_...` settings at the top of
`lightshow.py`: for example, `PULSE_LOW` is the brightness between beats, and
`PULSE_BEAMS` the brightness of the beams.

In every scene:

- **Crashes:** the blue and white beams stay nearly dark, and flash on cymbal crashes.
- **Motor:** it runs only while there is a regular beat, which takes about 5 seconds of
  music to find, and turns faster in busier music.
- **Break and drop:** when a steady beat loses its bass, the motor stops and the beams
  dim. When the bass returns, both lights come on fully.

| Key | Action |
|---|---|
| `1`-`6` | Choose a scene, and stay in it |
| Right arrow or space, left arrow or backspace | Next or previous scene, and stay in it |
| `0` | Change scenes automatically again |
| `+`, `-` | Brightness, in steps of 10% |
| `c` | Swap the colors around; on the BC-6 only red and green |
| `b` | Blackout on or off |
| Up or down arrow | Set the motor speed yourself, in steps of 1 |
| `a` | Make the motor automatic again |
| `m` | Stop or start the motor |
| `d` | Break and drop on or off |
| `p` | With `--play`: pause or resume |
| `n` | With `--play`: next song |
| `t` | Test the addresses again |
| `h` | Show the list of commands |
| `q` or Ctrl-C | Quit |

| Option | Meaning | Default |
|---|---|---|
| `-c`, `--scene` | Stay in this scene, by name or number | automatic |
| `-P`, `--play` | Play these files and follow them, instead of the microphone; see below | |
| `-D`, `--delay` | With `--play`: make the lights this many milliseconds later, -1000 to 3000 | 0 |
| `-n`, `--no-test` | Start without testing the addresses | |
| `-T`/`--spot-address`, `-C`/`--beam-address` | DMX start address of the TCL Spot and the BC-6 | 1 and 6 |
| `-m`, `--min` | Brightness during silence, as a share of `-b` | 10 |
| `-R`/`--motor`, `-r`/`--rotate` | As for `beamshow.py` | |
| `-s`, `-B`/`--bass`, `-M`/`--mid`, `-H`/`--high`, `-x`/`--separation`, `-S`/`--smooth` | As for `analyze.py` | |
| `-b`, `-d`, `-p`, `-t` | As for `music.py` | |

Below the same bars as in `analyze.py`, it shows the beat it has found, how loud the
highs must be for a crash, the scene and the motor:

```
beat 120 BPM, 98% sure | a crash needs -38 dB in the highs
1 unison, automatic | 100% | motor speed 62, automatic
```

If there are too few flashes on crashes, lower `CRASH_DB` at the top of `lightshow.py`;
if there are too many, raise it. `algorithms.md` explains all the rules and their
settings, and which have been tested on the real lights.

### Playing music files

```
python lightshow.py --play song.mp3
python lightshow.py --play album/*.mp3
python lightshow.py --play song.mp3 --delay 200
```

With `--play`, the script plays the files through the computer's speakers and follows
exactly that sound. It doesn't use the microphone, so talking, room noise and the motor
have no effect, and the volume of the speakers doesn't matter either. It needs no
driver or special permission.

It reads the files with `ffmpeg`, which handles most audio files. Internet addresses of
audio streams are passed on to `ffmpeg` too, but this hasn't been tested. To install it:

```
brew install ffmpeg         # macOS, with Homebrew
sudo apt install ffmpeg     # Ubuntu
```

- The files play in the order given, after the address test, and the script stops after
  the last one. A file that can't be played is skipped with a message.
- The sound goes to the output chosen in the system's sound settings.
- The lights are timed to the sound. Bluetooth speakers often play later than the
  computer knows: if the lights are early, raise `--delay`, for example to 200. If they
  are late, use a negative value.
- `--play` can't be combined with `-d`, which chooses a microphone.

To follow another app instead, such as a browser, on Linux: start the script without
`--play`, and choose "Monitor of ..." for it on the Recording tab of `pavucontrol`.

## music.py

```
python music.py red
python music.py purple --sensitivity 70 --min 10
python music.py --list-devices
```

| Option | Meaning | Default |
|---|---|---|
| `COLOR` | Color name or hex value, as for `light.py` | |
| `-s`, `--sensitivity` | 1-100; higher reacts to quieter sound | 50 |
| `-m`, `--min` | Brightness during silence, 0-100% | 0 |
| `-b`, `--brightness` | Brightness at full volume, 0-100% | 100 |
| `-d`, `--device` | Microphone number or name | system input |
| `-l`, `--list-devices` | List audio devices and exit | |
| `-a`, `-p`, `-t` | Address, port and time, as for `light.py` | |

While running, it shows the measured volume and the resulting brightness. If the
bar stays near full, lower the sensitivity; if it barely moves, raise it.

If the volume stays at -120 dB, no sound is arriving:

- **macOS** asks for microphone permission on first use. Allow your terminal app
  under System Settings > Privacy & Security > Microphone, then restart it.
- **Linux:** while the script is running, choose the source on the Recording tab
  of `pavucontrol` (`sudo apt install pavucontrol`).

On Linux, choosing the "Monitor" of your sound output there makes the light react
to music playing on the computer instead of a microphone. This is usually louder,
so start with a lower sensitivity, such as `-s 20`.

The fade time, volume range and contrast can be changed at the top of
`music.py`.

## flow.py

```
python flow.py forest
python flow.py forest --cycle 60
python flow.py --palette cold --smooth 1
python flow.py
```

The color flows slowly through a palette, while the brightness swells and fades
gently with the sound. Without a mood or `--palette`, it flows through the full
spectrum: red, yellow, green, cyan, blue, magenta and back to red.

A mood sets several options at once. Any option you give as well takes priority.

| Mood | Palette | `--cycle` | `--smooth` | `--min` | `-b` |
|---|---|---|---|---|---|
| `forest` | forest | 180 | 0.7 | 40 | 100 |
| `cold` | cold | 240 | 1 | 40 | 100 |
| `warm` | warm | 150 | 0.6 | 35 | 100 |
| `aurora` | aurora | 120 | 0.5 | 25 | 100 |
| `night` | warm | 600 | 2 | 15 | 30 |

To change or add moods, edit `MOODS` at the top of `flow.py`.

| Option | Meaning | Default without a mood |
|---|---|---|
| `-P`, `--palette` | Palette name or file to flow through | full spectrum |
| `-c`, `--cycle` | Seconds for one trip through all the colors | 120 |
| `-S`, `--smooth` | How gently brightness follows the sound, in seconds | 0.5 |
| `-s`, `--sensitivity` | 1-100; higher reacts to quieter sound | adjusts itself |
| `-m`, `--min` | Brightness during silence, 0-100% | 30, scaled down with `-b` |
| `-e`, `--balance` | Percentages at which red, green and blue look equally bright | 70,45,100 |
| `-b`, `-d`, `-a`, `-p`, `-t` | As for `music.py` | |

For `--smooth`, try 0.2 for lively pulses, 1 for very soft ones, or 2 for an
almost steady light that follows the music's overall volume.

The automatic sensitivity takes about a second to adapt to louder music, and
10-20 seconds when the music gets much quieter. The settings behind it are at the
top of `flow.py`.

## react.py

```
python react.py
python react.py forest
python react.py --speed 0.5
```

The script rates the music's energy from 0 to 1, half from its loudness and half
from how often it hears a bass beat. As the energy rises, the colors move faster
and the brightness responds more quickly. Each beat also nudges the color forward.

Loudness is compared with the loudest music of the last several minutes, so any
volume setting works. Music with little bass shows fewer beats.

| Option | Meaning | Default |
|---|---|---|
| `PALETTE` | Palette name or file, or `spectrum` | aurora |
| `-f`, `--speed` | How fast colors change; 2 is twice as fast, 0.5 half | 1 |
| `-s`, `--sensitivity` | 1-100; higher reacts to quieter sound | adjusts itself |
| `-m`, `--min` | Brightness during silence, 0-100% | a quarter of `-b` |
| `-e`, `--balance` | See Color balance below | 70,45,100 |
| `-b`, `-d`, `-a`, `-p`, `-t` | As for `music.py` | |

While running, it shows the volume, the energy, `BEAT` when it hears one, and the
brightness. The settings for color movement, energy and beat detection are at the
top of `react.py`.

## analyze.py

```
python analyze.py
python analyze.py ambient
python analyze.py --smooth 50
python analyze.py --high 70 --mid 40
python analyze.py --mid 0 --high 0
```

The script splits the sound into three ranges and gives each its own color:

| Range | Frequencies | Mostly | Color |
|---|---|---|---|
| bass | 40-200 Hz | bass guitar, kick drum | red |
| mid | 300-3000 Hz | vocals, but also guitar, piano and snare | green |
| high | 6000-16000 Hz | cymbals, hi-hats, and "s" sounds | blue |

It hears ranges, not instruments, so instruments that share a range share a color.
A held note glows, and a new hit stands out above it.

**Warning:** at low `--smooth` settings, the light flickers quickly between strong
colors, which can trigger seizures in people with photosensitive epilepsy. Each
color is limited to about three large flashes a second, but together they can change
more often.

| Option | Meaning | Default |
|---|---|---|
| `PRESET` | `ambient`: a slow, calm glow, the same as `--smooth 80 --min 25` | none |
| `-S`, `--smooth` | How gently the light changes, 0-100; see below | 20 |
| `-s`, `--sensitivity` | 1-100; higher reacts to quieter sound | adjusts itself, separately for each range |
| `-B`/`--bass`, `-M`/`--mid`, `-H`/`--high` | Sensitivity of one range, 0-100; 0 turns it off | 50 |
| `-x`, `--separation` | How much the strongest range holds back the others, 0-100; higher gives purer colors, 0 a plain mix | 50 |
| `-c`, `--colors` | Colors for bass, mid and high | red,green,blue |
| `-i`/`--bass-range`, `-j`/`--mid-range`, `-k`/`--high-range` | Frequencies of a range in Hz | as above |
| `-m`, `--min` | Brightness during silence, 0-100% | a tenth of `-b` |
| `-e`, `--balance` | See Color balance below | 70,45,100 |
| `-b`, `-d`, `-a`, `-p`, `-t` | As for `music.py` | |

### Smoothness

| `--smooth` | Effect |
|---|---|
| 0 | Most responsive: every hit is separate |
| 20 | Lively, the default |
| 40-60 | Softer: hits blend, and the color follows the last second or so |
| 80 | Calm: brightness swells, and colors change over a second or more; used by `ambient` |
| 100 | Ambient: a slow glow that takes several seconds to change or fade |

At higher settings, the color shows which ranges have been strongest lately, rather
than single hits.

Options given with a preset take priority, so `python analyze.py ambient --smooth 100`
is slower still. To change or add presets, edit `PRESETS` at the top of `analyze.py`.

### Display

While running, it shows a bar for each range:

```
bass     40-200 Hz  -31 dB [##############             ] HIT light  72%
mid    300-3000 Hz  -38 dB [#####################      ]     light  85%
high 6000-16000 Hz  -52 dB [###                        ]     light  20%
```

The bar is how strongly the range is heard, `HIT` marks a sudden sound, and `light`
is how much of its color is sent. The display needs no desktop: it works on a text
console, over SSH and in tmux. It needs about 60 columns to show everything.

### Tuning

- Start the script about 5 seconds before the music, so that it can learn steady
  background noise, such as a fan. The light may glow until then.
- To check what a range hears, turn the other two off with 0.
- Each range adapts to its own volume, which evens out a microphone that is weak in
  the bass or highs. If a range stays empty anyway, move it to where the microphone
  still hears something, such as `--bass-range 80-300` or `--high-range 4000-8000`.
- After a big drop in volume, it takes 10-20 seconds to adapt.

The fade times, flash limit and all other settings are at the top of `analyze.py`.

## interpret.py

This script is experimental, and its settings may still change.

```
python interpret.py
python interpret.py quiet-speaking
python interpret.py quiet-music --vivid 1.5
python interpret.py psychedelic
python interpret.py psychedelic --intensity 2
python interpret.py large-room
python interpret.py --music aurora --speaking forest
```

`flow.py` and `react.py` move through their colors with time. Here everything comes from
the sound, so similar sound gives similar light:

- **Loudness** sets the brightness and the amount of color. Silence is white at a
  low brightness; loud sound is bright and fully colored.
- **Tone** sets the hue: low, dark sound is at the start of the palette, and high,
  bright sound at its end. For speaking, it is the pitch of the voice, so
  different voices can get different colors. In music, beats also push the hue.
- **Music** gets a more dramatic response than speaking: brighter peaks, darker
  dips between beats and stronger color.
- **Pauses** of up to 2 seconds keep their color. After that, the light drifts to
  white over about 5 seconds.

### Presets

A preset sets several options at once. Any option you give as well takes priority.
They give stronger color than usual. These three are for a quiet room, where a fan
may be running; for a room full of people, see Large room below.

| | `quiet-speaking` | `quiet-music` | `psychedelic` |
|---|---|---|---|
| For | Speaking and tapping | Soft music | Music, voice and small sounds |
| `--scene` | speaking | music | auto |
| `--vivid` | 3 | 3 | 5 |
| `--beat` | 0 | 0 | 0.4 |
| `--min` | 25 | as without a preset | 15 |
| `--white` | warm | warm | violet (`7800FF`) |
| Palette | orange-red, rose, magenta, violet | built in | neon, different for each scene |
| Also | Responds to tapping | Beats push the hue further | Responds to tapping; each new sound changes the hue |

The `--min` of a preset is scaled down with `-b`.

Tapping is much softer than a voice. In `quiet-speaking` and `psychedelic`, once
nobody has spoken for a second, other sounds therefore count as 15 dB louder,
except in the music scene.

In `psychedelic`, each beat, word or tap moves the hue on around the palette, and
the tone shifts it further. Silence is a dim violet glow, which the color melts
back to after a pause. The same sounds from the start give the same colors.

**Warning:** fast changes between strong colors can trigger seizures in people with
photosensitive epilepsy. `psychedelic` glides between colors, and is limited to
fewer than 3 hue jumps and 3 beat pulses a second. In `interpret.py`, keep
`KICK_GAP_SECONDS` at 0.35 or higher, and the first of the `PULSE_PERIODS` at 0.34
or higher. Warn guests and viewers before using it at a party or in a video.

To change or add presets, edit `PRESETS` at the top of `interpret.py`:

- `tap_boost` sets how strongly small sounds count, in dB.
- `hue_kick` sets how far each new sound moves the hue in `psychedelic`, as a share
  of the palette. The preset uses 0.15; try 0.08 for dreamy or 0.3 for wild.

### Large room

`large-room` is for a room with many people talking. It follows the room as a whole
instead of a single voice:

- **Liveliness** sets the brightness and the amount of color. A murmur is soft and
  pale, lively chatter bright and colorful, and an empty room white.
- **Tone** sets the hue, compared with the room's average over the last minute.
  Chatter is amber to coral; brighter sound, such as laughter and applause, moves
  the light to rose and violet.
- **Level:** it follows the room over minutes, so the light neither stays at full
  brightness when a party gets louder, nor stays dim when it calms down. `-s` fixes
  it instead.
- **Background noise:** a crowd can sound as steady as a fan, so the script takes
  about 10 seconds without voices to learn a fan or ventilation. If you can, start
  it before people arrive. Starting in a full room works too, but then the
  ventilation counts as part of the crowd.

```
python interpret.py large-room --intensity 2
python interpret.py large-room --speaking aurora
```

A big crowd sounds very even; `--intensity 2` makes more of its small changes. The
preset stays in the speaking scene, so change its palette with `--speaking`. Music
counts as part of the room; when music is the main thing, use `psychedelic`.

Place the microphone away from loudspeakers and from any single group, or the light
follows them instead of the room. The settings start with `CROWD_` at the top of
`interpret.py`.

### Scenes

| Scene | Recognized by | Built-in palette, from low to high tones |
|---|---|---|
| `speaking` | Many short gaps, no steady beat | amber, rose, violet |
| `music` | A steady beat, or few gaps | red, orange, lime, green, cyan, blue, violet |
| `quiet` | Silence, or occasional small sounds | teal, light blue, blue (at most half colored) |

It starts in `quiet`, and takes about 3 seconds to recognize speech or music.
Changing between those two takes longer, and the palettes fade from one to the
other. It returns to `quiet` after about 20 seconds of silence. To record a video
without unexpected changes, stay in one scene with `--scene speaking`.

### Level

The script measures how loud the first 8 seconds of speech or music are, and then
holds that level, so that the response stays the same.

- **Speaking:** the level is held until you restart the script or play music.
- **Music:** it is measured again after 2 seconds of silence, such as between
  songs, or when the music stays well above the old level for about 4 seconds.

Each time, it prints the result as a sensitivity, such as `-s 42`. Give that number
to skip the measuring and get the same response next time. Leave `-s` out when
playing different songs, because it fixes the level for all of them.

Music can be very soft, as long as it is clearly louder than the room. If the
response is too weak, raise the printed number by 5-10. If the brightness stays
near 100%, lower it, or try a higher `--intensity`.

### Intensity

`--intensity` makes the changes within a song bigger, instead of making everything
brighter. Above 1, it also enlarges changes automatically when they are small, so
dense music with a steady volume still moves the light, and it finds new sounds
that are buried in the mix.

| Value | Suits |
|---|---|
| 0.5 | A calmer light |
| 1 | Most music (default) |
| 2 | Intense, dense music |
| 3 | The strongest response (maximum) |

It works with every preset, and the limits on hue jumps and beat pulses still
apply. `psychedelic --intensity 2` is a good all-round choice: it responds to
music, beats, voices and small sounds in the room.

### Beat

In music, the script listens for a regular beat. It finds the tempo in about 5
seconds, keeps following it, and predicts the next beat, so that the light peaks on
the beat instead of after it.

`--beat` sets how strongly the brightness pulses with it, from 0 (off) to 1. The
default is 0, or 0.4 with `psychedelic`, where the beat also moves the hue. A higher
`--intensity` deepens the pulse too.

```
python interpret.py psychedelic --beat 0.6
python interpret.py quiet-music --beat 0.4
```

Beats faster than 176 a minute are followed at half speed. Without a regular beat,
the light responds to single sounds instead. If it seems early or late, change
`EARLY_SECONDS` at the top of `interpret.py`: a higher value makes it earlier.

### Background noise

Steady noise, such as a fan, is learned and subtracted, so it affects neither the
brightness nor the color. This takes 2 seconds of steady noise, or a pause of half
a second while someone is speaking. Start with 2-3 seconds of silence; until the
noise is learned, a fan may tint the light. Other steady, noise-like sound, such
as rain or the sea, is treated the same way.

A fan switched on later takes 10 seconds or more to be learned, because the script
first makes sure that it isn't music: the sound of a fan stays the same, while
music keeps changing. Music only a little louder than the fan is still heard, but
the closer the microphone is to the music, the better.

If the light hardly responds to music, compare the volume and the noise on the
meter. If they stay almost equal, move the microphone closer to the music or
further from the fan.

### Options

| Option | Meaning | Default without a preset |
|---|---|---|
| `PRESET` | `quiet-speaking`, `quiet-music`, `psychedelic` or `large-room` | none |
| `-c`, `--scene` | `auto`, `speaking`, `music` or `quiet` | auto |
| `-S`/`--speaking`, `-M`/`--music`, `-Q`/`--quiet` | Palette for that scene: a name or file, or `spectrum` | built in |
| `-v`, `--vivid` | How readily the light takes on color; 3 is much more than 1 | 1 |
| `-i`, `--intensity` | How strongly the light follows changes and beats, up to 3 | 1 |
| `-B`, `--beat` | How strongly brightness pulses to a steady beat, 0-1 | 0 |
| `-w`, `--white` | Color during silence, as for `light.py` | warm |
| `-s`, `--sensitivity` | 1-100; higher reacts to quieter sound | measured, see Level above |
| `-m`, `--min` | Lowest brightness, 0-100% | 35% of `-b`; darker between beats in music |
| `-e`, `--balance` | See Color balance below | 70,45,100 |
| `-b`, `-d`, `-a`, `-p`, `-t` | As for `music.py` | |

While running, it shows the volume and the learned noise, the scene, the tone as a
position in the palette, the amount of color, and the brightness. The built-in
palettes and all other settings are at the top of `interpret.py`; those starting
with `MUSIC_` control the drama.

A higher `--vivid` colors soft sound more strongly, but also makes the light take
longer to turn white in a pause. Silence is white at any setting, or the color
given with `--white`.

## Palettes

| Name | Colors |
|---|---|
| `warm` | red, orange, amber, gold, warm white, coral, rose |
| `cold` | aqua, cyan, blues, indigo, violet, ice white |
| `forest` | greens, with sunlight, bark and mist |
| `aurora` | green, teal and ice blue, through indigo and violet to magenta |

To make your own, create a text file with one color per line, as a hex value or a
color name from `light.py`:

```
# Sunset
FF5000   # orange
#FF1428
pink
```

Saved as `sunset.txt` beside the scripts, it can be used by name:

```
python flow.py --palette sunset
python react.py sunset
python interpret.py --speaking sunset
```

- A comment needs a space after the `#`, so that `#FF1428` is read as a color.
- Only the hue matters, because the scripts even out the brightness. Black can't
  be used.
- Each color gets an equal share of the palette. List a color twice in a row to
  hold it longer.
- For `interpret.py`, list the colors from low to high tones. The other scripts
  go around the list in a loop, so there only the sequence matters.
- In `interpret.py`, a pure red, green or blue makes the whole light dimmer,
  because all colors, including white, are matched to the weakest one.
  `--music spectrum` does this too; the built-in music palette avoids it.

## Color balance

`--balance` keeps some colors from looking brighter than others. To adjust it, use
`flow.py` with `--min 100`, which turns off the response to sound, and lower the
number for any color that stands out:

```
python flow.py --min 100 --cycle 15 --balance 70,35,100
```

To keep your values for all the scripts, set them as `BALANCE` at the top of
`flow.py`.

## Channels

| Channel | Level | Function |
|---|---|---|
| 1 | 0-255 | Red |
| 2 | 0-255 | Green |
| 3 | 0-255 | Blue |
| 4 | 0-255 | Total brightness |
| 5 | 0 | No effect |
| 5 | 1-10 | Sound control, using the light's built-in microphone |
| 5 | 11-255 | Strobe, slow to fast |

Channel numbers are relative to the light's start address, so channel 1 is
always the light's first channel.

The script sets channel 4 to 255, and channel 5 to 0 unless `--strobe` or
`--sound` is used. Strobe speeds 1-100 become levels 11-255 on channel 5.
`--raw` sets only the channels listed and leaves the rest at 0, so include
channel 4 or the light stays dark:

```
python light.py --raw 1=255,4=255          # red
python light.py --raw 1=255,2=100,4=64     # dim orange
```

To use a different light, edit the channel layout at the top of `light.py`.

## Strobe

**Warning:** strobe effects can trigger seizures in people with photosensitive
epilepsy.

The strobe runs at a fixed speed and does not respond to sound.

## The light's own sound control

`--sound` hands control to the light, which changes color to the rhythm of the
music. According to the manual, this needs sufficient bass. The light picks the
colors itself, so `--sound` can't be combined with a `COLOR`.

It only switches color; it does not change intensity. In testing, channel 4
levels of 60 and 255 and channel 5 levels of 1, 5 and 10 all looked the same. Use
`music.py` for brightness that follows the sound.

To use it without a computer, press MENU on the light until the display shows
`A4`. To return to DMX mode, press MENU until it shows `d001`.

The channel table and menu steps come from the manual (pages 19-22), saved as a
PDF in `manuals/`.
