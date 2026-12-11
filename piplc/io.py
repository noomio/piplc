"""Process image I/O: map located variables (%IX / %QX) to Raspberry Pi GPIO pins.

Config file (TOML on Python 3.11+, or JSON):

    backend = "gpio"            # "gpio" on the Pi, "sim" anywhere (no hardware)

    [inputs]
    "%IX0.0" = { pin = 17, pull = "up", invert = true, debounce_ms = 20 }

    [outputs]
    "%QX0.0" = { pin = 27 }                 # safe = false, invert = false by default

Pins are BCM GPIO numbers (GPIO17 = physical pin 11). `invert = true` means the
PLC sees TRUE when the pin is LOW (button wired to ground with a pull-up).
On stop or error every output is driven to its `safe` value.
"""
import json
import re

from .lexer import STError, spell

ADDR_RE = re.compile(r"^%([IQ])X(\d+)\.([0-7])$")


class IOPoint:
    def __init__(self, addr, cfg, direction):
        self.addr = addr
        self.direction = direction            # "in" / "out"
        if "pin" not in cfg:
            raise STError(f"I/O config: {addr} has no pin")
        self.pin = cfg["pin"]
        self.invert = bool(cfg.get("invert", False))
        self.pull = cfg.get("pull")           # "up", "down" or None
        if self.pull not in (None, "up", "down", "none"):
            raise STError(f"I/O config: {addr} pull must be up, down or none")
        if self.pull == "none":
            self.pull = None
        self.debounce_ms = float(cfg.get("debounce_ms", 0))
        self.safe = bool(cfg.get("safe", False))
        self.name = cfg.get("name")           # filled in from the program
        self.phys = None                      # physical header pin, from the platform
        self.warning = None
        unknown = set(cfg) - {"pin", "invert", "pull", "debounce_ms", "safe", "name"}
        if unknown:
            raise STError(f"I/O config: {addr} has unknown keys {sorted(unknown)}")


def load_config(path):
    with open(path, "rb") as f:
        raw = f.read()
    if path.endswith(".json"):
        cfg = json.loads(raw)
    else:
        try:
            import tomllib
        except ImportError:                    # Python < 3.11
            raise STError("TOML config needs Python 3.11+; use a .json config instead")
        cfg = tomllib.loads(raw.decode("utf-8"))
    points = []
    for section, direction, letter in (("inputs", "in", "I"), ("outputs", "out", "Q")):
        for addr, pcfg in (cfg.get(section) or {}).items():
            a = addr.strip().upper()
            m = ADDR_RE.match(a)
            if not m:
                raise STError(f"I/O config: {addr} is not a bit address like %{letter}X0.0")
            if m.group(1) != letter:
                raise STError(f"I/O config: {addr} must be in [{section}]")
            points.append(IOPoint(a, pcfg, direction))
    pins = {}
    for p in points:
        if p.pin in pins:
            raise STError(f"I/O config: pin {p.pin} used by both {pins[p.pin]} and {p.addr}")
        pins[p.pin] = p.addr
    unknown = set(cfg) - {"backend", "inputs", "outputs", "platform"}
    if unknown:
        raise STError(f"I/O config: unknown keys {sorted(unknown)}")
    backend = cfg.get("backend")
    if cfg.get("platform"):
        from .platform import load_board
        board = load_board(cfg["platform"])
        for p in points:
            p.phys, p.warning = board.check(p.pin)
            if p.warning and "pull-down impossible" in p.warning and p.pull == "down":
                raise STError(f"I/O config: {p.addr} asks for pull-down on GPIO{p.pin}, "
                              "which has a fixed pull-up on this board")
        backend = backend or board.backend
    return backend or "gpio", points


# ------------------------------------------------------------------ backends --
class SimBackend:
    """No hardware: inputs are whatever was last set, outputs are remembered."""
    name = "sim"

    def __init__(self, points):
        # start every input at PLC FALSE (pin level HIGH for inverted inputs)
        self.levels = {p.addr: p.invert for p in points}

    def read(self, point):
        return self.levels[point.addr]

    def set_input(self, addr, value):
        self.levels[addr] = bool(value)

    def write(self, point, value):
        self.levels[point.addr] = bool(value)

    def close(self):
        pass


class GpioBackend:
    """Raspberry Pi GPIO through gpiozero (Pi OS default, works on Pi 3/4/5)."""
    name = "gpio"

    def __init__(self, points):
        try:
            from gpiozero import DigitalInputDevice, DigitalOutputDevice
        except ImportError:
            raise STError("gpiozero is not installed: sudo apt install python3-gpiozero")
        self.devices = {}
        try:
            for p in points:
                if p.direction == "in":
                    pull_up = {"up": True, "down": False, None: None}[p.pull]
                    dev = DigitalInputDevice(p.pin, pull_up=pull_up,
                                             active_state=True if pull_up is None else None)
                else:
                    dev = DigitalOutputDevice(p.pin, active_high=True,
                                              initial_value=p.safe != p.invert)
                self.devices[p.addr] = dev
        except Exception as ex:                # GPIO busy, bad pin, no permission ...
            self.close()
            raise STError(f"GPIO setup failed: {ex}")

    def read(self, point):
        return bool(self.devices[point.addr].pin.state)      # raw electrical level

    def write(self, point, level):
        dev = self.devices[point.addr]
        dev.on() if level else dev.off()

    def close(self):
        for dev in self.devices.values():
            try:
                dev.close()
            except Exception:
                pass
        self.devices = {}


BACKENDS = {"sim": SimBackend, "gpio": GpioBackend}


# ------------------------------------------------------------------- manager --
class IOManager:
    """Copies inputs into the program before each scan and outputs out after it."""

    def __init__(self, rt, points, backend="gpio"):
        if backend not in BACKENDS:
            raise STError(f"unknown I/O backend {backend!r} (use gpio or sim)")
        self.rt = rt
        self.points = points
        self.warnings = []
        for p in points:
            if p.addr not in rt.io_map:
                raise STError(f"I/O config: no variable is declared AT {p.addr}")
            cont, key = rt.io_map[p.addr]
            desc = cont.types.get(key)
            if desc != ("E", "BOOL"):
                raise STError(f"{p.addr} ({key}) must be BOOL to map to a GPIO pin")
            p.name = key
        self.warnings += [p.warning for p in points if p.warning]
        mapped = {p.addr for p in points}
        for addr, (_, key) in sorted(rt.io_map.items()):
            if addr not in mapped and addr[1] in "IQ":
                self.warnings.append(f"{addr} ({spell(key)}) is not mapped to a pin; it stays in memory only")
        self.inputs = [p for p in points if p.direction == "in"]
        self.outputs = [p for p in points if p.direction == "out"]
        self.forces = {}
        self._deb = {}                         # addr -> (candidate level, since_ms)
        self._last_out = {}
        self.backend = BACKENDS[backend](points)

    def by_name(self, name):
        """Find a mapped point from 'Button' or '%IX0.0'."""
        n = name.strip().upper()
        for p in self.points:
            if n == p.addr or n == p.name:
                return p
        return None

    def set(self, name, value):
        """Set an input from the CLI/console. Returns False if it's not a mapped input."""
        p = self.by_name(name)
        if p is None or p.direction != "in":
            return False
        if isinstance(self.backend, SimBackend):
            self.backend.set_input(p.addr, bool(value) != p.invert)
        else:
            self.forces[p.addr] = bool(value)  # on real hardware a set is a force
        return True

    def unforce(self, name):
        p = self.by_name(name)
        return p is not None and self.forces.pop(p.addr, None) is not None

    def read_inputs(self, now):
        for p in self.inputs:
            if p.addr in self.forces:
                value = self.forces[p.addr]
            else:
                level = self.backend.read(p)
                value = level != p.invert
                if p.debounce_ms:
                    cont, key = self.rt.io_map[p.addr]
                    current = cont.vars[key]
                    if value == current:
                        self._deb.pop(p.addr, None)
                    else:
                        cand, since = self._deb.get(p.addr, (value, now))
                        if cand != value:
                            cand, since = value, now
                        self._deb[p.addr] = (cand, since)
                        if now - since < p.debounce_ms:
                            continue
                        self._deb.pop(p.addr, None)
            cont, key = self.rt.io_map[p.addr]
            cont.vars[key] = value

    def write_outputs(self):
        for p in self.outputs:
            cont, key = self.rt.io_map[p.addr]
            v = bool(cont.vars[key])
            if self._last_out.get(p.addr) != v:
                self.backend.write(p, v != p.invert)
                self._last_out[p.addr] = v

    def safe_state(self):
        for p in self.outputs:
            try:
                self.backend.write(p, p.safe != p.invert)
            except Exception:
                pass

    def close(self):
        self.safe_state()
        self.backend.close()

    def describe(self):
        lines = [f"I/O backend: {self.backend.name}"]
        for p in self.points:
            extra = []
            if p.pull:
                extra.append(f"pull-{p.pull}")
            if p.invert:
                extra.append("inverted")
            if p.debounce_ms:
                extra.append(f"debounce {p.debounce_ms:g}ms")
            if p.direction == "out":
                extra.append(f"safe={'TRUE' if p.safe else 'FALSE'}")
            arrow = "<-" if p.direction == "in" else "->"
            where = f"GPIO{p.pin}" + (f" (pin {p.phys})" if p.phys else "")
            lines.append(f"    {p.addr:<8} {spell(p.name):<12} {arrow} {where:<17}"
                         + (f"  ({', '.join(extra)})" if extra else ""))
        lines += [f"    warning: {w}" for w in self.warnings]
        return "\n".join(lines)
