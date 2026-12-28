# light.py

Sets a Eurolite LED PARty TCL Spot (No. 42110193) to a static color and
brightness from the command line, using an Enttec Open DMX USB adapter.

## Setup

Requires Python 3.9 or later and pyserial. To install pyserial in its own
environment:

```
python3 -m venv ~/dmxtest
~/dmxtest/bin/pip install pyserial
```

On the light, press MENU until the display shows `d` and a number, then use
UP/DOWN to set it to `d001`. This selects DMX mode with start address 1. A dot
flashes in the display while the light is receiving DMX.

Quit any other program using the adapter, such as QLC+.

## Usage

```
~/dmxtest/bin/python light.py COLOR [options]
~/dmxtest/bin/python light.py --raw CH=LEVEL,... [options]
```

Examples, with `python` standing for `~/dmxtest/bin/python`:

```
python light.py red
python light.py orange -b 40
python light.py '#FF8800' -b 75
python light.py blue -t 10
python light.py off
python light.py --raw 1=255,3=128,4=255
```

| Option | Meaning | Default |
|---|---|---|
| `COLOR` | Color name or hex value (quote the `#`, or leave it out) | |
| `-b`, `--brightness` | Brightness, 0-100% | 100 |
| `-a`, `--address` | Light's DMX start address | 1 |
| `-p`, `--port` | Serial port | the only `/dev/cu.usbserial-*` found |
| `-t`, `--time` | Stop after this many seconds | run until Ctrl-C |
| `--raw` | Set channels directly, levels 0-255 | |

Color names: off, red, green, blue, white, warm, yellow, orange, cyan, magenta,
purple, pink.

The command keeps sending until it is stopped. What the light does after that
depends on the light: it may hold the color, go dark or start a built-in program.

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

When given a `COLOR`, the script sets channel 4 to 255 and channel 5 to 0.
`--raw` sets only the channels listed and leaves the rest at 0, so include
channel 4 or the light stays dark:

```
python light.py --raw 1=255,4=255          # red
python light.py --raw 1=255,2=100,4=64     # dim orange
python light.py --raw 4=255,5=5            # sound control
python light.py --raw 1=255,4=255,5=30     # slow red strobe
```

**Warning:** strobe effects can trigger seizures in people with photosensitive
epilepsy.

To use a different light, edit `COLOR_CHANNELS` and `FIXED_CHANNELS` at the top
of `light.py`.

## Sound control without a computer

Press MENU until the display shows `A4`. The light then changes color to the
rhythm of the music. According to the manual, this needs sufficient bass.

The channel table and menu steps come from the manual (pages 19-22), saved as a
PDF in this folder.
