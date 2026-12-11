# PLC runtime roadmap

Last updated 2026-12-11. Editable copy: [PLC runtime roadmap](https://claude.ai/artifact/G9aX7cJdKNg7CWVNMZwGBn).

## Goal and positioning

We are building an IEC 61131-3 runtime for Linux PCs and Raspberry Pi that engineers can trust on a real machine and that software teams can test like normal code. The aim is not to match every OpenPLC feature. It is to be clearly better at four things: deterministic timing, online change, live debugging, and automated testing of PLC logic.

**Who it is for:** machine builders and integrators who want a low-cost Linux controller, and teams who keep control code in Git and want CI.

| Area | OpenPLC v3 (typical setup, to verify) | Our target |
| --- | --- | --- |
| Program change | Upload, MATIEC converts ST to C, gcc rebuilds, runtime restarts | Online change: swap logic between scans, timers and state kept |
| Debugging | Basic monitoring from the editor | Live watch and force, breakpoints, trends, change log |
| Testing PLC logic | Manual, on the target | Unit tests with a simulated clock, run in CI |
| Project files | Editor project, upload through web UI | Plain-text ST and TOML in Git |
| Timing | Standard Linux scheduling by default | PREEMPT_RT, fixed memory, jitter measured and reported |
| Connectivity | Modbus, DNP3, EtherNet/IP | Modbus TCP/RTU and MQTT first, OPC UA next, EtherCAT later |

The OpenPLC column is from general knowledge, not a fresh review. Check it against the current [OpenPLC runtime](https://github.com/Autonomy-Logic/openplc-runtime) before using it externally.

## Where we are today

The piplc v0.2 prototype proves the language and the workflow, but it is a Python interpreter and cannot promise scan timing. Everything it does becomes the reference behaviour and test suite for the production core.

| Built | Not yet |
| --- | --- |
| ST parser: PROGRAM, FUNCTION_BLOCK, FUNCTION, STRUCT, ARRAY, TIME | Enums, POINTER/REF_TO, METHOD and INTERFACE |
| Standard FBs: TON, TOF, TP, CTU, CTD, CTUD, R_TRIG, F_TRIG, SR, RS | Retain memory across power loss |
| Scan cycle with real-time or simulated clock | Hard real-time guarantee, jitter measurement |
| Raspberry Pi GPIO with debounce, invert, safe outputs | Analog, PWM, Modbus, OPC UA, MQTT |
| CLI: check, run, iotest, live console with force | Online change, breakpoints, IDE integration |
| Automated tests with mock GPIO; board support in `platforms/pi/` | Not yet run on a real Pi |

Measured scan time is 15 to 60 µs per scan on a cloud x86 machine for the example programs. A Pi will be several times slower, and Python garbage collection adds unpredictable pauses.

## Target architecture

The production runtime is a Rust bytecode VM that runs the same compiled program in the simulator and on the Pi. That shared VM is what makes tests trustworthy and online change possible.

```
 Project in Git            Compiler (Rust)            Simulator and tests
 ST programs + TOML  --->  parse, type-check   --->   same VM, simulated clock
 reviewed, versioned       emit bytecode              unit tests run in CI
                                 |
                                 | bytecode, swapped in online
                                 v
 +------------------ Runtime on the Pi (Rust, PREEMPT_RT Linux) -----------------+
 |  Scan scheduler     | [Bytecode VM]        | I/O layer         | Retain store    |
 |  real-time thread   |  runs each scan      | GPIO, Modbus      | values kept     |
 |  watchdog, no GC    |  swaps logic online  | EtherCAT later    | over power loss |
 +--------------------------------------------------------------------------------+
        ^                          ^                          ^
        | debug protocol           |                          |
 VS Code extension          OPC UA and MQTT              Web HMI
 edit, watch, force,        SCADA and cloud,             operator screens,
 breakpoints, trends        read and write tags          login required
```

The Python prototype stays as the reference: every Rust feature must pass the same example programs and test cases first.

## Phases

Four phases take the prototype to a runtime that can run a real machine, in about 6 to 8 months for one experienced developer. Each phase ends at a gate, and the next phase starts only when its gate is met.

| Phase | Effort (rough) | Delivers | Gate to move on |
| --- | --- | --- | --- |
| 1. Real-time core | about 6 to 8 weeks | Rust compiler + VM, all v0.2 ST features, PREEMPT_RT scan loop, GPIO on the Pi | v0.2 examples pass, jitter target met on the Pi 4 Model B |
| 2. Field-ready | about 6 weeks | Retain memory, Modbus TCP and RTU, watchdog and safe stop, signed uploads | One real machine runs 30 days without fault |
| 3. Tooling | about 8 to 10 weeks | Online change, debug server, VS Code extension, CI test runner | Online change keeps timers and state |
| 4. Connectivity | about 6 to 8 weeks | OPC UA server, MQTT publishing, web HMI, EtherCAT study | First outside user in production |

The effort figures are rough estimates, not a quote. Phase 1 carries the most uncertainty, because real-time behaviour on the Pi has to be measured before anything is built on top of it. The jitter target for Gate 1 is still to be agreed.

## Risks and open decisions

The biggest risk is safety expectations, not code. This runtime is not a safety PLC, so emergency stops and guards must stay hardwired whatever the software does.

| Item | Type | Recommendation |
| --- | --- | --- |
| Execution model: our own bytecode VM in Rust, or native code through an LLVM compiler such as RuSTy | Decision | Bytecode VM first. It makes online change and breakpoints simple, and is fast enough for millisecond scans. Add native compilation later if needed. |
| Core language: Rust or C | Decision | Rust, for memory safety without a garbage collector, and good Pi cross-compiling. |
| License and business model: open source, commercial, or open core | Decision | Needs your call before the repo goes public. |
| Raspberry Pi is not industrial hardware: SD card wear, no isolated I/O, power loss | Risk | Store retain data with a UPS or FRAM, and target industrial Pi-based controllers for real machines. |
| Real-time jitter on Linux | Risk | Measure on PREEMPT_RT early in Phase 1, before building more on top. |
| IEC 61131-3 scope is large | Risk | Ship ST first. Add other languages only if users ask. |
| Safety certification (IEC 61508, SIL) | Out of scope | State clearly in docs that this is not a safety controller. |

## Next steps

The next step is a two-week Phase 1 spike that answers the timing question on real hardware.

- [ ] Run piplc v0.2 on the test Pi (Raspberry Pi 4 Model B) with `piplc iotest` and the pi_motor example from `platforms/pi/`
- [ ] Confirm the execution model: Rust bytecode VM
- [ ] Choose the license and business model
- [x] Code lives in the piplc GitHub repo
- [ ] Phase 1 spike: Rust VM runs the counter and timer examples on the Pi 4 Model B with PREEMPT_RT, and reports worst-case jitter at a 1 ms scan
