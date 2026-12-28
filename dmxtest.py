python3 -m venv ~/dmxtest
  ~/dmxtest/bin/pip install pyserial
  cat > ~/dmxtest/dmx.py <<'EOF'
  import serial, time
  s = serial.Serial('/dev/cu.usbserial-BH000AKH', 250000,
                    bytesize=8, parity='N', stopbits=2)
  s.rts = False                    # enable the RS-485 transmitter
  frame = bytes([0] + [255] * 512) # start code + all channels full
  print("Sending, Ctrl-C to stop")
  while True:
      s.break_condition = True
      time.sleep(0.001)
      s.break_condition = False
      time.sleep(0.0001)
      s.write(frame)
      time.sleep(0.03)
  EOF
  ~/dmxtest/bin/python ~/dmxtest/dmx.py
