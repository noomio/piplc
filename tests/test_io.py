import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from piplc import Runtime, parse                  # noqa: E402
from piplc.io import IOManager, load_config       # noqa: E402
from piplc.lexer import STError                   # noqa: E402

try:
    from gpiozero import Device
    from gpiozero.pins.mock import MockFactory
except ImportError:                               # not on this machine
    Device = None

EX = os.path.join(ROOT, "platforms", "pi", "examples")


def motor_rt():
    rt = Runtime(parse(open(os.path.join(EX, "pi_motor.st")).read()))
    inst = rt.add_program("PIMOTOR")
    return rt, inst


def write_cfg(text, ext=".toml"):
    f = tempfile.NamedTemporaryFile("w", suffix=ext, delete=False)
    f.write(text)
    f.close()
    return f.name


class Config(unittest.TestCase):
    def test_example_config(self):
        backend, points = load_config(os.path.join(EX, "pi_motor.toml"))
        self.assertEqual(backend, "gpio")          # from platforms/pi/board.toml
        self.assertEqual({p.addr: p.phys for p in points},
                         {"%IX0.0": 11, "%IX0.1": 13, "%QX0.0": 15, "%QX0.1": 16})
        self.assertEqual({p.addr: p.pin for p in points},
                         {"%IX0.0": 17, "%IX0.1": 27, "%QX0.0": 22, "%QX0.1": 23})

    def test_json_config(self):
        path = write_cfg('{"backend": "sim", "outputs": {"%QX0.0": {"pin": 5}}}', ".json")
        self.assertEqual(load_config(path)[0], "sim")

    def test_bad_configs(self):
        bad = [
            '[inputs]\n"%QX0.0" = { pin = 1 }',                       # output in inputs
            '[inputs]\n"%IW0" = { pin = 1 }',                         # not a bit address
            '[inputs]\n"%IX0.0" = { pin = 1 }\n"%IX0.1" = { pin = 1 }',  # pin used twice
            '[inputs]\n"%IX0.0" = { pin = 1, pul = "up" }',            # typo in key
            '[outputs]\n"%QX0.0" = { }',                               # no pin
        ]
        for text in bad:
            with self.assertRaises(STError, msg=text):
                load_config(write_cfg(text))

    def test_platform_pin_checks(self):
        with self.assertRaises(STError):            # GPIO30 is not on the 40-pin header
            load_config(write_cfg('platform = "pi"\n[outputs]\n"%QX0.0" = { pin = 30 }'))
        with self.assertRaises(STError):            # fixed I2C pull-up, pull-down impossible
            load_config(write_cfg('platform = "pi"\n[inputs]\n"%IX0.0" = { pin = 2, pull = "down" }'))
        with self.assertRaises(STError):
            load_config(write_cfg('platform = "nosuchboard"'))
        _, points = load_config(write_cfg('platform = "pi"\n[outputs]\n"%QX0.0" = { pin = 14 }'))
        self.assertIn("UART", points[0].warning)    # usable, but warned

    def test_address_must_exist_in_program(self):
        rt, _ = motor_rt()
        _, points = load_config(write_cfg('[outputs]\n"%QX3.0" = { pin = 5 }'))
        with self.assertRaises(STError):
            IOManager(rt, points, "sim")


class SimIO(unittest.TestCase):
    def test_debounce_and_seal_in(self):
        rt, inst = motor_rt()
        _, points = load_config(os.path.join(EX, "pi_motor.toml"))
        io = IOManager(rt, points, "sim")
        motor = []

        def scan(ms):
            rt.now = ms
            io.read_inputs(ms)
            rt.scan()
            io.write_outputs()
            motor.append(inst.vars["MOTOR"])

        io.set("StopOk", True)
        for t in range(0, 50, 10):
            scan(t)
        io.set("StartBtn", True)
        scan(50)                       # 10ms glitch, shorter than 20ms debounce
        io.set("StartBtn", False)
        for t in range(60, 100, 10):
            scan(t)
        self.assertFalse(any(motor))
        io.set("%IX0.0", True)         # real press, by address this time
        for t in range(100, 200, 10):
            scan(t)
        self.assertTrue(inst.vars["MOTOR"])
        self.assertTrue(io.backend.levels["%QX0.0"])
        io.close()
        self.assertFalse(io.backend.levels["%QX0.0"])   # safe state on stop


@unittest.skipIf(Device is None, "gpiozero not installed")
class MockGpio(unittest.TestCase):
    def setUp(self):
        Device.pin_factory = MockFactory()

    def tearDown(self):
        Device.pin_factory.reset()

    def test_buttons_drive_motor_pin(self):
        rt, inst = motor_rt()
        _, points = load_config(os.path.join(EX, "pi_motor.toml"))
        io = IOManager(rt, points, "gpio")
        f = Device.pin_factory
        start, stop, motor = f.pin(17), f.pin(27), f.pin(22)
        start.drive_high()             # released (pull-up)
        stop.drive_low()               # NC stop button closed = OK

        t = [0]

        def run(ms):
            for _ in range(ms // 10):
                rt.now = t[0]
                io.read_inputs(t[0])
                rt.scan()
                io.write_outputs()
                t[0] += 10

        run(50)
        self.assertEqual(motor.state, 0)
        start.drive_low()              # press start
        run(50)
        start.drive_high()
        run(50)
        self.assertEqual(motor.state, 1)
        self.assertEqual(inst.vars["STARTS"].vars["CV"], 1)
        stop.drive_high()              # press stop (opens NC contact)
        run(50)
        self.assertEqual(motor.state, 0)

        # forcing an input from the console works on real pins too
        stop.drive_low()
        run(50)
        io.set("StartBtn", True)
        run(30)
        self.assertEqual(motor.state, 1)
        io.close()
        self.assertEqual(motor.state, 0)   # driven to safe state


if __name__ == "__main__":
    unittest.main()
