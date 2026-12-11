# piplc: a small IEC 61131-3 Structured Text runtime

Parses Structured Text (PROGRAM, FUNCTION_BLOCK, FUNCTION, TYPE/STRUCT, VAR_GLOBAL)
and runs it in a PLC-style scan cycle. Pure Python 3.9+, no dependencies, so it runs
on a Linux PC or a Raspberry Pi as-is.

## Quick start
    python3 -m piplc check examples/*.st              # parse, list POUs and the %I/%Q I/O map
    python3 -m piplc board pi                         # Raspberry Pi header pinout
    python3 -m piplc run examples/timers.st --sim -d 5s -s 0.5s:Start=TRUE -w Start,Motor,Fan
    python3 -m piplc run examples/traffic_light.st -c 50ms          # real-time, Ctrl+C to stop
    python3 -m unittest discover tests                # 24 tests

## run options
    -c/--cycle 100ms      scan cycle time
    -n/--cycles N         stop after N scans      -d/--duration 5s   stop after a time
    --sim                 simulated clock (each scan = exactly one cycle; deterministic tests)
    -s WHEN:VAR=VALUE     force a variable; WHEN is a scan number (10) or a time (1.5s);
                          VAR can be an element: -s "0:aGenRaw[1].iP=1000"
    -w a,b,Tmr.ET         variables to print (default: all of the program); globals and
                          array elements too: -w Psum,aGen[2].rP_kW
    --every               print every scan instead of only changes
    --json                JSON lines output (for piping into other tools)

## Raspberry Pi GPIO
Board support lives in `platforms/`; the Raspberry Pi (tested on a Pi 4 Model B) is in
[platforms/pi](platforms/pi/README.md) with its pin map, setup script, systemd service and wiring guide.
Project direction is in [docs/ROADMAP.md](docs/ROADMAP.md).

Declare I/O in the program with located variables, then map them to pins in a config file:

    StartBtn AT %IX0.0 : BOOL;      Motor AT %QX0.0 : BOOL;

```toml
platform = "pi"                     # check pins against platforms/pi/board.toml
backend = "gpio"                    # "sim" = no hardware, for a PC
[inputs]
"%IX0.0" = { pin = 17, pull = "up", invert = true, debounce_ms = 20 }
[outputs]
"%QX0.0" = { pin = 22, safe = false }
```
- `pin` is the BCM GPIO number (GPIO17 = physical pin 11). Inputs `%IXn.b`, outputs `%QXn.b`, BOOL only.
- `pull` = up / down / none. `invert = true` makes a pin at LOW read as TRUE (button to GND).
- `debounce_ms` filters contact bounce. `safe` is the level every output gets on stop, Ctrl+C or a runtime error.
- Each scan: read inputs -> run programs -> write outputs (only changed pins are written).

On the Pi (Raspberry Pi OS already ships gpiozero; otherwise `sudo apt install python3-gpiozero`,
works on Pi 3, 4 and 5; your user must be in the `gpio` group, which is the default):

    python3 -m piplc iotest --io platforms/pi/examples/pi_motor.toml          # wiring check: shows inputs, pulses each output
    python3 -m piplc run platforms/pi/examples/pi_motor.st --io platforms/pi/examples/pi_motor.toml -c 10ms --console

On a PC, the same files with simulated pins:

    python3 -m piplc run platforms/pi/examples/pi_motor.st --io platforms/pi/examples/pi_motor.toml --backend sim -c 10ms --console
    > StopOk=1          (sets an input; on real GPIO this forces it, `unforce StopOk` releases)
    > StartBtn=1
    > show              (all variables)
    > quit

## Supported language
- Types: BOOL, SINT..LINT, USINT..ULINT, BYTE/WORD/DWORD/LWORD (with wrap-around),
  REAL/LREAL, TIME (T#1m30s500ms), STRING, ARRAY[a..b, c..d] OF T (of structures and FBs
  too, bounds from constants), STRUCT (`END_STRUCT` with or without `;`), type aliases
- Variable-length `ARRAY[*] OF T` in VAR_IN_OUT (the caller's array, changed in place),
  with `LOWER_BOUND(a, 1)` / `UPPER_BOUND(a, 1)`
- Statements: :=, IF/ELSIF/ELSE, CASE (lists, ranges), FOR/BY, WHILE, REPEAT, EXIT,
  CONTINUE, RETURN, FB calls with `IN :=` inputs and `Q =>` outputs
- VAR, VAR_INPUT, VAR_OUTPUT, VAR_IN_OUT, VAR_TEMP, VAR CONSTANT, VAR_GLOBAL/EXTERNAL,
  `AT %IX0.0` located variables, initialisers incl. `TON := (PT := T#1s)` and `[1, 2, 3(0)]`
- Bit access `w.3`, based literals `16#FF`, `2#1010`, typed literals `INT#5`
- Standard FBs: TON, TOF, TP, CTU, CTD, CTUD, R_TRIG, F_TRIG, SR, RS
- Standard functions: math, MIN/MAX/LIMIT/SEL/MUX, SHL/SHR, string functions,
  all `X_TO_Y` and `TO_Y` conversions
- Runtime errors with line numbers: division by zero, array bounds, unknown variables,
  writes to CONSTANT, loop watchdog

## Not yet
POINTER/REF_TO, enums `(A, B, C)`, OOP extensions (METHOD, INTERFACE), CONFIGURATION/TASK,
SFC/LD/FBD, analog/PWM I/O, Modbus, retain persistence.

## Layout
    piplc/lexer.py   tokenizer          piplc/parser.py  recursive-descent parser -> AST
    piplc/interp.py  runtime + scan     piplc/stdlib.py  standard FBs and functions
    piplc/cli.py     command line       piplc/io.py      I/O config, GPIO and sim backends
    piplc/platform.py  board definitions from platforms/<name>/board.toml
    examples/        counter, timers, traffic light, tank,
                     genpv_fleet (structures, arrays of them, ARRAY[*], WORD bits)
    platforms/pi/    Raspberry Pi board map, install.sh, piplc.service, pi_motor example
    docs/ROADMAP.md  where the project is going
