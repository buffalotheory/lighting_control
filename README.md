# DMX light control

Controls a Eurolite LED PARty TCL Spot (No. 42110193) from the command line,
using an Enttec Open DMX USB adapter.

- `light.py` sets a static color, strobe, or the light's own sound control.
- `music.py` makes the brightness follow the sound at the computer's microphone.

Keep both files in the same folder, since `music.py` uses `light.py`.

## Setup

Requires Python 3.9 or later and pyserial. `music.py` also needs sounddevice and
numpy. To install them in their own environment:

```
python3 -m venv ~/dmxtest
~/dmxtest/bin/pip install pyserial sounddevice numpy
```

On the light, press MENU until the display shows `d` and a number, then use
UP/DOWN to set it to `d001`. This selects DMX mode with start address 1. A dot
flashes in the display while the light is receiving DMX.

Quit any other program using the adapter, such as QLC+.

## light.py

```
~/dmxtest/bin/python light.py COLOR [options]
~/dmxtest/bin/python light.py [COLOR] --strobe SPEED [options]
~/dmxtest/bin/python light.py --sound [options]
~/dmxtest/bin/python light.py --raw CH=LEVEL,... [options]
```

Examples, with `python` standing for `~/dmxtest/bin/python`:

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
| `--strobe` | Flash the color at this speed, 1-100 | off; color is white if not given |
| `--sound` | Change color to music, using the light's microphone | off |
| `-a`, `--address` | Light's DMX start address | 1 |
| `-p`, `--port` | Serial port | the only `/dev/cu.usbserial-*` found |
| `-t`, `--time` | Stop after this many seconds | run until Ctrl-C |
| `--raw` | Set channels directly, levels 0-255 | |

Color names: off, red, green, blue, white, warm, yellow, orange, cyan, magenta,
purple, pink.

The command keeps sending until it is stopped. What the light does after that
depends on the light: it may hold the color, go dark or start a built-in program.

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
| `--min` | Brightness during silence, 0-100% | 0 |
| `-b`, `--brightness` | Brightness at full volume, 0-100% | 100 |
| `-d`, `--device` | Microphone number or name | system input |
| `--list-devices` | List audio devices and exit | |
| `-a`, `-p`, `-t` | Address, port and time, as for `light.py` | |

While running, it shows the measured volume and the resulting brightness. If the
bar stays near full, lower the sensitivity; if it barely moves, raise it.

macOS asks for microphone permission on first use. If the volume stays at
-120 dB, allow your terminal app under System Settings > Privacy & Security >
Microphone, then restart it.

The fade time, volume range and contrast can be changed at the top of
`music.py`.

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
PDF in this folder.
