# How the lights decide

This describes the rules that turn sound into light: what each one listens to, what
it does, which settings change it, and why it was chosen. To use the scripts, see
`README.md`.

It covers `lightshow.py`, and the parts of the other scripts that it builds on. The
settings named here are at the top of the script given; the values in the script are
the ones that count, if they ever differ from this document.

**Tested** says how far a rule has been checked:
- *lights*: tried with real music on the real lights
- *simulated*: checked only with generated sound and no lights

## Overview

```
microphone, or files played with --play
  ├─ bass, midrange, highs ─┬─ colors ────── scene ─────┬─ flash limit ── lights
  │                         ├─ crash ─── blue and white ┘
  │                         ├─ bass beat ─ break and drop, duel
  │                         └─ new sounds per second ─ motor speed
  └─ regular beat (BPM) ────── motor on or off, pulse, duel allowed
```

The sound is measured about every 21 ms, and the lights are updated about 30 times a
second.

## Source of the sound

- **Microphone:** hears the room: music, but also talking, noise and the motor.
- **Files (`--play`):** the script plays the files itself and analyzes the same
  samples, mixed from left and right. Each piece of sound is analyzed at the moment it
  is heard, going by the delay the system reports for the speakers, minus 30 ms because
  the lights need a moment to react.
- **Why files:** the script then hears only the music. Recording the sound of other
  apps on a Mac would need an extra audio driver, installed with administrator rights.
- **Limits:** the system may not know the full delay of Bluetooth speakers; `--delay`
  corrects that. Equal sound that is exactly opposite on left and right cancels out.
- **Settings:** `LIGHT_SECONDS` and `PLAY_AHEAD_SECONDS` in `lightshow.py`
- **Tested:** microphone on the lights; files simulated, where the lights were usually
  within about 20 ms of the sound

## Frequency ranges

| Name | Range | Mostly | Used for |
|---|---|---|---|
| bass | 40-200 Hz | kick drum, bass guitar | red; bass beats, break and drop |
| mid | 300-3000 Hz | vocals, guitar, piano, snare | green |
| high | 6000-16000 Hz | cymbals, hi-hats, "s" sounds | blue on the spot; crashes on the BC-6 |
| beat bands | 80-8000 Hz, in 20 steps | everything | the regular beat |

The gaps between bass, mid and high are deliberate: they keep the ranges apart. The
colors are those before `c` swaps them.

- **Settings:** `RANGES_HZ` in `analyze.py`, `BAND_EDGES` in `interpret.py`
- **Tested:** lights

## Adapting to loudness

- **Rule:** each range has its own "loud" level. It rises within about half a second
  when the music gets louder, and falls 0.75 dB a second when it gets quieter. What is
  shown is the 18 dB below that level.
- **Background noise:** sound that stays steady for 5 seconds, without notes, is
  taken for noise such as a fan, and is ignored from then on.
- **Why:** the same script has to work quietly in a room and loudly at a party. So no
  rule here depends on a fixed volume, except for a lower limit in near silence.
- **Consequence:** loudness can't tell a calm song from a wild one, which is why the
  motor uses other signs.
- **Settings:** `AUTO_...`, `RANGE_DB` and the noise settings in `analyze.py`; `-s`
  turns adapting off
- **Tested:** lights

## Regular beat

- **Listens to:** sudden rises in the 20 beat bands, with the lowest ones, where the
  kick drum is, counting 2.5 times as much.
- **Rule:** compares the last 8 seconds of rises with themselves, shifted by each
  possible beat length. The shift that matches best is the tempo, and how well it
  matches is how sure the script is, from 0 to 100%.
- **Range:** 60 to 176 BPM.
- **Limits:** it needs about 5 seconds of music. A tempo can be mistaken for its half
  or double: in simulation, 70 BPM was shown as 141. After a change of tempo it takes
  4 to 8 seconds to follow.
- **Shown as:** `beat 120 BPM, 85% sure` or `no regular beat`
- **Settings:** `TEMPO_SECONDS`, `PULSE_PERIODS` and `REGULAR` in `interpret.py`
- **Tested:** simulated, at 100, 110, 120, 128 and 174 BPM

## Motor

- **On:** when the script is at least 50% sure of a regular beat.
- **Off:** when it has been less than 25% sure for 3 seconds, or after 3 seconds of
  silence. Two different limits keep the motor from switching on and off when the beat
  is unclear.
- **Speed:** follows how many new sounds start each second, counted separately in
  bass, mid and high, from 0.5 (slowest) to 6 (fastest). Music that gets much quieter
  also slows it. Speeds 75-85 are skipped, because the motor can be loud there.
- **Listening pause:** the microphone can hear the motor, which could then keep itself
  going. If the sound drops a lot, or has almost no new sounds, the motor pauses for
  about a second. If the sound drops with it, it was the motor, and it stays off.
  With `--play` there are no such pauses, since the script can't hear the motor.
- **Why:** a regular beat is what separates music from talking and clatter. In
  simulation, room noise, talking and clattering dishes never started the motor.
- **Limits:** music without a clear beat leaves the motor still. Use the arrow keys or
  `-r` to run it anyway.
- **Settings:** `BEAT_SURE`, `BEAT_LOST` and `BEAT_LOST_SECONDS` in `lightshow.py`;
  `MOTOR_RANGE`, `BUSY`, `NOISY_SPEEDS` and the pause settings in `beamshow.py`
- **Tested:** lights; the movement seemed to match the beat very well, although its
  speed isn't timed to the beat. Ignoring talking and clatter: simulated

## Crashes: the blue and white beams

- **Listens to:** the highs, 6000-16000 Hz.
- **Rule:** a small flash, at 30%, when the highs are both
  - 5 dB above their usual peaks, which is the level they stay below for 90% of the
    last 8 seconds, and
  - 8 dB above their lowest level in the last 0.15 seconds.

  If the sound is still ringing 0.1 seconds later, having fallen by no more than 6 dB,
  it is a crash: the flash becomes full and fades over about a second. Otherwise it
  disappears quickly.
- **Otherwise:** the blue and white beams show the highs at only 10%. They light up
  fully in a drop too.
- **Limits:** full flashes are at least a second apart. Clattering dishes can still
  cause one now and then.
- **Why:** these LEDs look best when kept for the most intense moments. Hi-hats are
  in the same range as crashes, and mainly differ by being over quickly.
- **Shown as:** `a crash needs -38 dB in the highs`, and `CRASH!` during one. Compare
  the first with the level on the `high` bar.
- **Settings:** the `CRASH_...` settings and `OTHER_HIGHS` in `lightshow.py`. Lower
  `CRASH_DB` for more flashes.
- **Tested:** simulated

## Scenes

| Scene | Spot | Beams |
|---|---|---|
| unison | all ranges | bass and mid |
| opposites | each color is bright while the music leaves it dark | bass and mid |
| layers | all ranges, changing slowly | bass and mid |
| split | bass only | mid only |
| duel | all ranges | bass and mid |
| pulse | a new color on every beat | bass and mid, at half brightness |

Crashes are added to the beams in every scene.

- **Duel:** the light that isn't leading drops to 40%. They swap after 8 bass beats,
  but after at least 2 and at most 8 seconds.
- **Automatic change:** after 40 seconds, on the next bass beat. Silence doesn't
  count. Duel and pulse are skipped unless there is a regular beat, and left when the
  beat is lost.
- **Why:** duel was too dark at 12%, and didn't suit music without a clear beat.
- **Settings:** `SCENE_SECONDS` and the `DUEL_...` settings in `lightshow.py`
- **Tested:** lights; the brighter duel and when it is used simulated

## Pulse: the spot on the beat

- **Listens to:** the regular beat, and bass beats.
- **Rule:** on each beat, the spot jumps to the next color in a list at full
  brightness, and then falls back to 10%. Neighbors in the list are as different as
  possible: red, cyan, magenta, green, orange, blue.
- **Which beats:** while the script is at least 50% sure of the beat, it uses the
  beats it predicts, or a bass beat close to one. Otherwise it uses every bass beat.
- **Full power:** the other scenes dim the spot's red to 70% and its green to 45%, so
  that all colors look equally bright. This scene doesn't.
- **Crashes:** the spot flashes white together with the beams.
- **Why:** in the other scenes the spot seemed ambient, and the BC-6 dominated.
- **Limits:** pulses are at least 0.34 seconds apart. Very slow songs can get two
  pulses per beat, and very fast ones a pulse on every second beat; in simulation,
  this happened at 70 and 174 BPM. Because of the flash limit, the color stays bright
  for about 0.35 seconds before it falls, so the dips are short in fast music.
- **Settings:** the `PULSE_...` settings in `lightshow.py`. Don't lower
  `PULSE_GAP_SECONDS`.
- **Tested:** simulated; the jumps came within about 50 ms of the beat at 100 to 128
  BPM

## Break and drop

- **Listens to:** bass beats, which are sudden rises of about 5 dB or more in the bass.
- **Break:** after at least 8 seconds with a steady 0.8 bass beats a second, no bass
  beat for 2.5 seconds. The motor stops, the beams dim to 25% and the spot shows slow
  colors.
- **Drop:** the next bass beat. Every color on both lights comes on fully and fades
  over 2.5 seconds, and the motor starts at its fastest automatic speed.
- **Gives up:** after 16 seconds, or in silence.
- **Settings:** the `GROOVE_...`, `BREAK_...` and `DROP_...` settings and
  `LONGEST_BREAK` in `lightshow.py`; `d` turns it off
- **Tested:** simulated

## Flash limit

- **Rule:** after a large flash, a color can't make another for 0.35 seconds. This is
  applied to each color of each light, as the last step.
- **Why:** several large flashes a second can trigger seizures in people with
  photosensitive epilepsy. A widely used limit is three a second, as in the web
  accessibility guidelines (WCAG 2.3.1). Don't set the time below 0.34 seconds.
- **Limits:** different colors can still alternate faster than that. Warn people
  before using the lights around them.
- **Setting:** `FLASH_GAP_SECONDS` in `analyze.py`
- **Tested:** simulated: no color made more than three large flashes in a second, even
  with both lights added together

## Ideas for later

- **Sound of other apps on a Mac:** recent macOS versions can record it without a
  driver, after you allow it once, but this would need a small helper program.
- **Looking ahead:** with `--play`, the script could know about a drop or crash before
  it is heard.
- **Motor in time with the beat:** one swing every 4 beats, such as 25 swings a minute
  at 100 BPM. First the swings at speeds 30, 60 and 95 have to be counted. The manual
  gives 10 to 50 a minute for the whole range.
- **Scenes in time with the beat:** change after a number of beats, such as 64, rather
  than 40 seconds.

## References

- Manuals of both lights, in `manuals/`: channels, and the motor's range of speed
- `README.md`: channel tables and how to use the scripts
- WCAG 2.3.1, Three Flashes or Below Threshold (W3C)
