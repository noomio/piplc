# Raspberry Pi platform

Test board: **Raspberry Pi 4 Model B** running Raspberry Pi OS Bookworm (64-bit), Python 3.11.
The 40-pin header is the same on Pi 2, 3, 4 and 5, so other models should work but are untested.

| File | What it is |
| --- | --- |
| `board.toml` | Header map: BCM GPIO number, physical pin, special functions. piplc checks I/O configs against it. |
| `install.sh` | Sets up a Pi: gpiozero, `gpio` group, optional systemd service. |
| `piplc.service` | systemd unit template used by `install.sh --service`. |
| `examples/` | `pi_motor.st` and its pin map `pi_motor.toml`. |

## Set up a Pi

    git clone https://github.com/noomio/piplc && cd piplc
    ./platforms/pi/install.sh
    python3 -m piplc board pi                 # print the header pinout

## Wire the example

| Signal | Address | GPIO | Header pin | Wiring |
| --- | --- | --- | --- | --- |
| Start button | `%IX0.0` | GPIO17 | 11 | Normally open button to GND (pin 9). Internal pull-up. |
| Stop button | `%IX0.1` | GPIO27 | 13 | Normally closed button to GND (pin 14). Opens = stop. |
| Motor | `%QX0.0` | GPIO22 | 15 | Relay module input, or LED + 330 Ω resistor to GND. |
| Run lamp | `%QX0.1` | GPIO23 | 16 | LED + 330 Ω resistor to GND (pin 20). |

GPIO is 3.3 V logic. Never connect 5 V or 24 V field signals straight to a pin, and keep each
pin under 16 mA. Use an optocoupler or a level-shifting input module for field inputs, and a
relay or transistor module for loads.

## Run it

    python3 -m piplc iotest --io platforms/pi/examples/pi_motor.toml       # check the wiring first
    python3 -m piplc run platforms/pi/examples/pi_motor.st \
        --io platforms/pi/examples/pi_motor.toml -c 10ms --console

Start at boot:

    ./platforms/pi/install.sh --service platforms/pi/examples/pi_motor.st platforms/pi/examples/pi_motor.toml
    journalctl -u piplc -f

## Your own I/O config

Put `platform = "pi"` at the top of the config. piplc then:
- refuses a GPIO that is not on the header,
- refuses a pull-down on GPIO2 and GPIO3 (they have fixed pull-ups for I2C),
- warns when a pin has a special function (I2C, SPI, UART, HAT EEPROM),
- prints the physical pin next to each GPIO at startup.

Pins with no special function, the safest for I/O: GPIO 5, 6, 16, 17, 20, 21, 22, 23, 24, 25, 26, 27.

## Real-time notes (Phase 1)

The Python prototype runs with normal Linux scheduling and has garbage-collection pauses, so
use scan times of 10 ms or more for now. The Phase 1 Rust core will add a PREEMPT_RT kernel,
a CPU core reserved for the scan loop, and measured worst-case jitter on this Pi 4 Model B.
See [docs/ROADMAP.md](../../docs/ROADMAP.md).

## Adding another board

Create `platforms/<name>/board.toml` with the same layout and a README. `piplc board` lists the
boards it finds. Set `PIPLC_PLATFORMS` to load board files from somewhere else.
