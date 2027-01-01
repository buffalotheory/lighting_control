  Two tests are still open for when you're done with the presets:
  - Microphone sensitivity, blink: compare 6=192 with 6=255:
  python light.py --raw 1=255,2=255,3=255,4=255,6=192 -a 6
  python light.py --raw 1=255,2=255,3=255,4=255,6=255 -a 6
  - Microphone sensitivity, the light's own sound mode: compare 1=64 with 1=127:
  python light.py --raw 1=64 -a 6
  python light.py --raw 1=127 -a 6
