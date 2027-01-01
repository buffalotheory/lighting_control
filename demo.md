# Demo

A tour for someone who hasn't seen the light before, from a single color to light
that interprets what it hears. The main commands follow each other in order. The
optional ones show a little more, so skip them if time is short.

**Short version:** steps 1, 4, 6, 7, 8a and 9.

## Before you start

- Set up the light and the computer as described in `README.md`.
- Have two songs ready: a calm one, and an intense one with a strong beat. Play them
  through loudspeakers, near the computer's microphone.
- Open a terminal in the folder with the scripts. On macOS, run this once, so that
  `python` works in all the commands below:

  ```
  source ~/dmxtest/bin/activate
  ```

  On Linux, type `python3` instead of `python`.
- Commands with `-t` stop by themselves. Stop the others with Ctrl-C.

**Warning:** strobe light and fast changes between strong colors can trigger seizures
in people with photosensitive epilepsy. Tell your audience before you start, and ask
again before steps 3, 7 and 9. If in doubt, leave those out.

## 1. Test: does it work?

```
python light.py red -t 5
```

The light turns red for 5 seconds. If it doesn't, see The light in `README.md`.

Optional:

```
python light.py green -t 3
python light.py blue -t 3
python music.py --list-devices
```

The last one lists the microphones. If the wrong one is used later, add `-d` and its
number to the command.

## 2. Static colors

```
python light.py orange -t 5
python light.py purple -t 5
python light.py warm -b 40 -t 5
```

Every color is a mix of red, green and blue. `-b` sets the brightness in percent.

Optional: any color as a hex value, or the light's channels set directly.

```
python light.py FF3070 -t 5
python light.py --raw 1=255,2=100,4=64 -t 5
```

## 3. Effects built into the light

**Strobe: see the warning above.**

```
python light.py --strobe 10 -t 5
```

The computer only sets the speed here; the light does the flashing.

Optional: a colored strobe, and the light's own response to music. Play the intense
song for the second one.

```
python light.py magenta --strobe 5 -b 50 -t 5
python light.py --sound -t 20
```

With `--sound`, the light only switches between colors. From here on, the computer
listens instead, and can do much more.

## 4. Brightness follows sound

```
python music.py purple
```

Speak, clap, then play a song: the louder the sound, the brighter the light. In
silence it goes dark.

Optional: a light that never goes fully dark, and one that reacts to softer sound.

```
python music.py cyan --min 20
python music.py orange --sensitivity 70
```

## 5. Soothing: flowing colors

Play the calm song.

```
python flow.py forest --cycle 30
```

The colors drift through a palette, while the brightness swells gently with the
music. `--cycle 30` speeds it up for the demo; normally one trip through this palette
takes 3 minutes.

Optional: other moods, and the full spectrum.

```
python flow.py aurora --cycle 30
python flow.py warm --cycle 30
python flow.py --cycle 20
```

## 6. Lively: reacting to the beat

Play the intense song.

```
python react.py
```

The louder and busier the music, the faster the colors change, and each bass beat
pushes them on. Watch for `BEAT` in the terminal. Then turn the music down, and the
light calms down too.

Optional:

```
python react.py spectrum
python react.py warm --speed 2
```

## 7. Bass, vocals and cymbals in separate colors

**Quick changes between strong colors: see the warning above.**

Start the command, wait 5 seconds so that it can learn the background noise, then
play the intense song.

```
python analyze.py
```

Bass is red, the midrange with the vocals is green, and cymbals are blue. The
terminal shows a bar for each. Ask the audience to listen for the bass and watch the
red, then to do the same with the cymbals and the blue.

Now the same song as a slow, ambient glow:

```
python analyze.py ambient
```

Optional: only the bass, then only the cymbals, and a different set of colors.

```
python analyze.py --mid 0 --high 0
python analyze.py --bass 0 --mid 0
python analyze.py --colors orange,magenta,cyan --smooth 50
```

## 8. Interpreting what it hears

In steps 5 and 6, colors changed with time, and in step 7 each range of sound had
one fixed color. `interpret.py` looks at the sound as a whole: silence is white,
louder sound is brighter and more colorful, and the tone sets the hue.

Stay quiet for the first 3 seconds after starting each command, so that it can learn
the background noise, such as a fan.

### 8a. It tells speech from music

```
python interpret.py
```

1. Say nothing: the light is a soft white.
2. Talk for about 15 seconds, first softly, then with more energy.
3. Stop for 8 seconds: the color melts back to white.
4. Play a song: after some seconds, the terminal changes from `speaking` to `music`,
   and the light gets a wider range of colors.

### 8b. Made for a voice

```
python interpret.py quiet-speaking
```

Speak softly, then loudly. Then stop, wait a second, and tap on the table: it hears
that as well.

### 8c. Made for soft music

Play the calm song at a low volume.

```
python interpret.py quiet-music
```

Optional: add a pulse on the beat. It takes about 5 seconds to find the tempo.

```
python interpret.py quiet-music --beat 0.4
```

### 8d. Made for a room full of people

```
python interpret.py large-room
```

Let the audience do this one: everyone stays quiet for 10 seconds, then murmurs,
chats, laughs and applauds. Murmuring is pale and soft, chatter is brighter and
warmer, and laughter and applause turn it towards rose and violet.

Optional: a stronger response, and different colors.

```
python interpret.py large-room --intensity 2
python interpret.py large-room --speaking aurora
```

## 9. Finale: psychedelic

**Strong, fast color changes: see the warning above.**

Start with the calm song, then play the intense one.

```
python interpret.py psychedelic
```

Silence is a dim violet glow. Each beat, word or tap moves the color on, and the
brightness pulses with the beat. The light predicts the next beat, so that it peaks
on the beat instead of after it.

Now the same songs with everything turned up:

```
python interpret.py psychedelic --intensity 2
```

Pause the music between songs, and talk or tap on the table: it responds to anything
in the room.

Optional: the strongest response, and a deeper pulse.

```
python interpret.py psychedelic --intensity 3
python interpret.py psychedelic --intensity 2 --beat 0.8
```

## Afterwards

```
python light.py off -t 1
```

`README.md` explains all the options, and how to make your own palettes and presets.
