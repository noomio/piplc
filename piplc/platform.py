"""Board definitions from platforms/<name>/board.toml.

Search order for the platforms folder: $PIPLC_PLATFORMS, then the
`platforms/` folder next to the piplc package (a git checkout).
"""
import os
from pathlib import Path

from .lexer import STError


def platforms_dir():
    env = os.environ.get("PIPLC_PLATFORMS")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "platforms"


def list_platforms():
    d = platforms_dir()
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if (p / "board.toml").is_file())


class Board:
    def __init__(self, ident, cfg):
        self.id = ident
        self.name = cfg.get("name", ident)
        self.tested = cfg.get("tested", [])
        self.logic_volts = cfg.get("logic_volts")
        self.max_pin_ma = cfg.get("max_pin_ma")
        self.backend = cfg.get("backend", "gpio")
        self.gpio = {}
        for k, v in (cfg.get("gpio") or {}).items():
            self.gpio[int(k)] = {"pin": v.get("pin"), "warn": bool(v.get("warn", False)),
                                 "note": v.get("note", "")}

    def check(self, gpio):
        """Return (physical pin, warning or None). Raise if the GPIO is not on the header."""
        if not isinstance(gpio, int) or gpio not in self.gpio:
            usable = ", ".join(str(g) for g in sorted(self.gpio))
            raise STError(f"GPIO{gpio} is not on the {self.name} header (usable: {usable})")
        info = self.gpio[gpio]
        warning = f"GPIO{gpio} (pin {info['pin']}): {info['note']}" if info["warn"] else None
        return info["pin"], warning

    def pinout(self):
        """Header table, physical pin order, two columns like the real connector."""
        by_pin = {v["pin"]: (g, v) for g, v in self.gpio.items()}
        fixed = {1: "3V3", 2: "5V", 4: "5V", 6: "GND", 9: "GND", 14: "GND", 17: "3V3",
                 20: "GND", 25: "GND", 30: "GND", 34: "GND", 39: "GND"}

        def label(p):
            if p in by_pin:
                g, v = by_pin[p]
                return f"GPIO{g}" + ("*" if v["warn"] else "")
            return fixed.get(p, "")

        lines = [f"{self.name} header (* = special function, see board.toml)"]
        for odd in range(1, 41, 2):
            lines.append(f"  {label(odd):>8} {odd:>2} | {odd + 1:<2} {label(odd + 1)}")
        return "\n".join(lines)


def load_board(name):
    path = platforms_dir() / name / "board.toml"
    if not path.is_file():
        known = ", ".join(list_platforms()) or "none found"
        raise STError(f"unknown platform {name!r} (available: {known})")
    try:
        import tomllib
    except ImportError:
        raise STError("platform files need Python 3.11+ (Raspberry Pi OS Bookworm or newer)")
    with open(path, "rb") as f:
        return Board(name, tomllib.load(f))
