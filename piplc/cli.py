"""Command line interface: piplc check | run."""
import argparse
import json
import sys
import time

from . import ast as A
from .interp import Instance, Runtime, STArray
from .lexer import STError, parse_time_literal, spell
from .parser import Parser, parse
from .stdlib import Obj
from .types import fmt, format_time


def load(files):
    src = "\n".join(open(f, encoding="utf-8").read() for f in files)
    return parse(src)


def parse_duration(s):
    s = s.strip()
    up = s.upper()
    for p in ("T#", "TIME#"):
        if up.startswith(p):
            s = s[len(p):]
    return parse_time_literal(s)


def parse_value(text):
    p = Parser(text)
    e = p.parse_expr()
    if isinstance(e, A.UnOp) and e.op == "-" and isinstance(e.operand, A.Lit):
        return -e.operand.value
    if not isinstance(e, A.Lit):
        raise STError(f"value must be a literal: {text}")
    return e.value


def flatten(obj, prefix="", out=None, desc_map=None):
    """Flatten an instance into {'a.b[1]': (value, type_name)} for display."""
    out = {} if out is None else out
    for name, v in obj.vars.items():
        key = f"{prefix}{name}"
        desc = obj.types.get(name)
        if isinstance(v, Obj):
            flatten(v, key + ".", out)
        elif isinstance(v, STArray):
            lo = v.dims[0][0]
            if len(v.dims) == 1:
                for i, item in enumerate(v.data):
                    out[f"{key}[{lo + i}]"] = (item, v.elem[1] if v.elem[0] == "E" else None)
            else:
                out[key] = (repr(v), None)
        else:
            out[key] = (v, desc[1] if desc and desc[0] == "E" else None)
    return out


def resolve_path(rt, path):
    """'Main.Timer1.PT' or 'Start' -> (container, key)."""
    parts = path.upper().split(".")
    progs = rt.programs
    if parts[0] in progs and len(parts) > 1:
        obj, parts = progs[parts[0]], parts[1:]
    else:
        obj = next(iter(progs.values()))
        if parts[0] not in obj.vars and parts[0] in rt.globals.vars:
            obj = rt.globals
    for p in parts[:-1]:
        obj = obj.vars[p]
    if parts[-1] not in obj.vars:
        raise STError(f"unknown variable {path}")
    return obj, parts[-1]


def cmd_check(args):
    unit = load(args.files)
    for name, p in unit.pous.items():
        ret = f" : {spell(p.ret_type.name)}" if p.ret_type is not None and hasattr(p.ret_type, "name") else ""
        print(f"{p.kind} {spell(name)}{ret}  ({len(p.body)} statements)")
        for d in p.vars:
            tn = getattr(d.type, "name", type(d.type).__name__)
            at = f" AT {d.address}" if d.address else ""
            print(f"    {d.section:<11} {spell(d.name)}{at} : {spell(tn)}")
    for d in unit.globals:
        at = f" AT {d.address}" if d.address else ""
        print(f"VAR_GLOBAL {d.name}{at} : {getattr(d.type, 'name', '?')}")
    # instantiate programs to surface type errors too
    rt = Runtime(unit)
    for name, p in unit.pous.items():
        if p.kind == "PROGRAM":
            rt.add_program(name)
    if rt.io_map:
        print("I/O map:")
        for addr, (_, nm) in sorted(rt.io_map.items()):
            print(f"    {addr:<10} -> {spell(nm)}")
    print("OK")


class Console:
    """Reads commands from stdin in a background thread while the PLC runs.

    NAME=VALUE    set a variable (mapped inputs: sim level / force on GPIO)
    unforce NAME  release a forced GPIO input
    show          print all variables
    quit          stop
    """

    def __init__(self):
        import queue
        import threading
        self.q = queue.Queue()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for line in sys.stdin:
            self.q.put(line.strip())
        self.q.put("quit")

    def pending(self):
        import queue
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out


def set_var(rt, io, name, value):
    if io is not None and io.set(name, value):
        return
    cont, key = resolve_path(rt, name)
    rt._store_ref(cont, key, value)


def cmd_run(args):
    unit = load(args.files)
    rt = Runtime(unit)
    progs = args.program or [n for n, p in unit.pous.items() if p.kind == "PROGRAM"]
    if not progs:
        raise STError("no PROGRAM found")
    for p in progs:
        rt.add_program(p.upper())

    io = None
    if args.io:
        from .io import IOManager, load_config
        backend, points = load_config(args.io)
        io = IOManager(rt, points, args.backend or backend)
        print(io.describe(), file=sys.stderr)

    cycle_ms = parse_duration(args.cycle)
    if args.duration:
        n_cycles = int(parse_duration(args.duration) // cycle_ms)
    else:
        n_cycles = args.cycles

    # input schedule: "10:Start=TRUE" (cycle) or "1.5s:Start=TRUE" (time)
    schedule = []
    for spec in args.set or []:
        when, _, assign = spec.partition(":")
        var, _, val = assign.partition("=")
        when = when.strip()
        at_cycle = int(when) if when.isdigit() else None
        at_ms = None if at_cycle is not None else parse_duration(when)
        schedule.append([at_cycle, at_ms, var.strip(), parse_value(val), False])

    watch = [w.strip().upper() for w in args.watch.split(",")] if args.watch else None
    console = Console() if args.console else None
    if console:
        print("console: NAME=VALUE | unforce NAME | show | quit", file=sys.stderr)

    def snapshot(only_watch=True):
        snap = {}
        for pname, inst in rt.programs.items():
            for k, v in flatten(inst).items():
                key = k if len(rt.programs) == 1 else f"{pname}.{k}"
                snap[key] = v
        if watch and only_watch:
            missing = [w for w in watch if w not in snap]
            if missing:
                raise STError(f"unknown watch variable(s): {', '.join(missing)}")
            snap = {w: snap[w] for w in watch}
        return snap

    prev = {}
    start = time.monotonic()
    overruns = 0
    cycle = 0
    stop = False
    try:
        while not stop and (n_cycles is None or cycle < n_cycles):
            if args.sim:
                rt.now = cycle * cycle_ms
            else:
                rt.now = int((time.monotonic() - start) * 1000)
            applied = []
            for item in schedule:
                at_cycle, at_ms, var, val, done = item
                if done:
                    continue
                if (at_cycle is not None and cycle >= at_cycle) or \
                   (at_ms is not None and rt.now >= at_ms):
                    set_var(rt, io, var, val)
                    item[4] = True
                    applied.append(f"{var}:={fmt(val)}")
            for cmd in console.pending() if console else []:
                try:
                    low = cmd.lower()
                    if low in ("quit", "exit", "q"):
                        stop = True
                    elif low in ("show", "?"):
                        for k, (v, t) in snapshot(False).items():
                            print(f"    {spell(k)} = {fmt(v, t)}")
                    elif low.startswith("unforce "):
                        name = cmd.split(None, 1)[1]
                        ok = io is not None and io.unforce(name)
                        print(f"    {name} {'released' if ok else 'was not forced'}")
                    elif "=" in cmd:
                        var, _, val = cmd.partition("=")
                        val = parse_value(val.strip())
                        set_var(rt, io, var.strip(), val)
                        applied.append(f"{var.strip()}:={fmt(val)}")
                    elif cmd:
                        print("    ? NAME=VALUE | unforce NAME | show | quit")
                except (STError, KeyError) as ex:
                    print(f"    error: {ex}")
            if stop:
                break
            if io:
                io.read_inputs(rt.now)
            t0 = time.monotonic()
            rt.scan()
            scan_us = (time.monotonic() - t0) * 1e6
            if io:
                io.write_outputs()
            snap = snapshot()
            changed = {k: v for k, v in snap.items() if prev.get(k) != v}
            if args.quiet:
                pass
            elif args.json:
                if args.every or changed or applied:
                    print(json.dumps({"cycle": cycle, "t_ms": rt.now,
                                      "set": applied, "vars": {spell(k): v[0] for k, v in
                                      (snap if args.every else changed).items()}}), flush=True)
            elif args.every or changed or applied:
                shown = snap if args.every else changed
                vals = "  ".join(f"{spell(k)}={fmt(v, t)}" for k, (v, t) in shown.items())
                inp = ("  << " + ", ".join(applied)) if applied else ""
                print(f"[{cycle:>5} {format_time(rt.now):>12}] {vals}{inp}", flush=True)
            prev = snap
            cycle += 1
            if not args.sim:
                elapsed = (time.monotonic() - start) * 1000
                target = cycle * cycle_ms
                if elapsed > target + cycle_ms:
                    overruns += 1
                time.sleep(max(0.0, (target - elapsed) / 1000))
            if args.verbose:
                print(f"        scan took {scan_us:.0f} us", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        if io:
            io.close()        # every output to its safe value, even after an error
    print(f"-- {cycle} cycles, cycle time {format_time(cycle_ms)}, "
          f"{'simulated' if args.sim else 'real-time'} clock"
          + (f", {overruns} overruns" if overruns else "")
          + (", outputs set to safe state" if io else ""), file=sys.stderr)


def cmd_iotest(args):
    """Wiring check without a program: show input changes, pulse outputs one by one."""
    from .io import BACKENDS, load_config
    backend_name, points = load_config(args.io)
    backend = BACKENDS[args.backend or backend_name](points)
    ins = [p for p in points if p.direction == "in"]
    outs = [p for p in points if p.direction == "out"]
    label = {p.addr: f"{p.addr} (GPIO{p.pin})" for p in points}
    print(f"I/O test on {backend.name}: {len(ins)} inputs, {len(outs)} outputs. Ctrl+C to stop.")
    last = {}
    try:
        t_end = time.monotonic() + parse_duration(args.duration) / 1000
        k = 0
        while time.monotonic() < t_end:
            if outs and not args.no_outputs:
                p = outs[k % len(outs)]
                print(f"  output {label[p.addr]} ON")
                backend.write(p, not p.invert)
            for _ in range(10):
                for p in ins:
                    v = backend.read(p) != p.invert
                    if last.get(p.addr) != v:
                        print(f"  input  {label[p.addr]} = {'TRUE' if v else 'FALSE'}")
                        last[p.addr] = v
                time.sleep(0.05)
            if outs and not args.no_outputs:
                backend.write(p, p.safe != p.invert)
                k += 1
    except KeyboardInterrupt:
        pass
    finally:
        for p in outs:
            backend.write(p, p.safe != p.invert)
        backend.close()
    print("done, outputs back to safe state")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="piplc",
                                 description="IEC 61131-3 Structured Text runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="parse and type-check, show POUs and I/O map")
    c.add_argument("files", nargs="+")
    c.set_defaults(fn=cmd_check)

    r = sub.add_parser("run", help="run program(s) in a scan cycle")
    r.add_argument("files", nargs="+")
    r.add_argument("-p", "--program", action="append", help="PROGRAM to run (repeatable)")
    r.add_argument("-c", "--cycle", default="100ms", help="scan cycle time (default 100ms)")
    r.add_argument("-n", "--cycles", type=int, help="stop after N scans")
    r.add_argument("-d", "--duration", help="stop after this time, e.g. 5s")
    r.add_argument("--sim", action="store_true",
                   help="simulated clock: each scan advances exactly one cycle time")
    r.add_argument("-s", "--set", action="append", metavar="WHEN:VAR=VALUE",
                   help="force an input, WHEN is a cycle number or a time like 1.5s")
    r.add_argument("-w", "--watch", help="comma separated variables to print")
    r.add_argument("--every", action="store_true", help="print every scan, not only changes")
    r.add_argument("--json", action="store_true", help="JSON lines output")
    r.add_argument("-q", "--quiet", action="store_true", help="no per-scan output")
    r.add_argument("--io", metavar="CONFIG", help="I/O config (.toml/.json) mapping %%IX/%%QX to GPIO")
    r.add_argument("--backend", choices=["gpio", "sim"], help="override the config's I/O backend")
    r.add_argument("--console", action="store_true",
                   help="read NAME=VALUE / show / quit commands from stdin while running")
    r.add_argument("-v", "--verbose", action="store_true")
    r.set_defaults(fn=cmd_run)

    t = sub.add_parser("iotest", help="wiring check: show inputs, pulse each output")
    t.add_argument("--io", required=True, metavar="CONFIG")
    t.add_argument("--backend", choices=["gpio", "sim"])
    t.add_argument("-d", "--duration", default="10s")
    t.add_argument("--no-outputs", action="store_true", help="only watch inputs")
    t.set_defaults(fn=cmd_iotest)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except STError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except (OSError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
