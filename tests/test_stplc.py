import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from piplc import Runtime, parse            # noqa: E402
from piplc.lexer import STError             # noqa: E402


def run(src, scans=1, prog="MAIN", step_ms=100, before=None):
    rt = Runtime(parse(src))
    inst = rt.add_program(prog)
    for i in range(scans):
        rt.now = i * step_ms
        if before:
            before(i, inst)
        rt.scan()
    return inst.vars


class Language(unittest.TestCase):
    def test_arith_and_types(self):
        v = run("""PROGRAM Main VAR a : INT := 32767; b : SINT; d : DINT; r : REAL;
                   m : INT; q : INT; u : BYTE := 16#FF; END_VAR
                   a := a + 1; b := 200; d := 7 / 2; r := 7.0 / 2.0;
                   m := -7 MOD 3; q := -7 / 2; u := u + 1; END_PROGRAM""")
        self.assertEqual(v["A"], -32768)        # INT wraps
        self.assertEqual(v["B"], -56)           # SINT wraps
        self.assertEqual(v["D"], 3)
        self.assertEqual(v["R"], 3.5)
        self.assertEqual(v["M"], -1)            # sign of dividend
        self.assertEqual(v["Q"], -3)            # truncate toward zero
        self.assertEqual(v["U"], 0)

    def test_precedence_and_logic(self):
        v = run("""PROGRAM Main VAR x : INT; b : BOOL; w : WORD := 16#F0F0; n : WORD; END_VAR
                   x := 2 + 3 * 4 ** 2 - (1 + 1);
                   b := NOT FALSE AND 3 > 2 OR FALSE;
                   n := w AND 16#FF00 XOR 16#0001;
                   END_PROGRAM""")
        self.assertEqual(v["X"], 48)
        self.assertTrue(v["B"])
        self.assertEqual(v["N"], 0xF001)

    def test_case_ranges_and_lists(self):
        src = """PROGRAM Main VAR i : INT; out : INT; END_VAR
                 CASE i OF 1, 2: out := 10; 3..5: out := 20; ELSE out := 99; END_CASE;
                 i := i + 1; END_PROGRAM"""
        seen = []
        run(src, scans=7, before=lambda n, inst: seen.append(inst.vars["OUT"]))
        self.assertEqual(seen, [0, 99, 10, 10, 20, 20, 20])

    def test_loops(self):
        v = run("""PROGRAM Main VAR i, s, w, r : INT; END_VAR
                   FOR i := 10 TO 0 BY -2 DO s := s + i; END_FOR;
                   WHILE TRUE DO w := w + 1; IF w >= 5 THEN EXIT; END_IF; END_WHILE;
                   REPEAT r := r + 3; UNTIL r > 10 END_REPEAT;
                   END_PROGRAM""")
        self.assertEqual((v["S"], v["W"], v["R"]), (30, 5, 12))

    def test_arrays_and_bits(self):
        v = run("""PROGRAM Main VAR m : ARRAY[1..2, 1..3] OF INT; a : ARRAY[0..3] OF INT := [1, 2, 2(7)];
                   i, j, t : INT; w : WORD; bit : BOOL; END_VAR
                   FOR i := 1 TO 2 DO FOR j := 1 TO 3 DO m[i, j] := i * 10 + j; END_FOR; END_FOR;
                   t := m[2, 3] + a[3];
                   w.3 := TRUE; w.0 := TRUE; bit := w.3;
                   END_PROGRAM""")
        self.assertEqual(v["T"], 30)
        self.assertEqual(v["W"], 9)
        self.assertTrue(v["BIT"])

    def test_user_function_and_fb(self):
        v = run("""FUNCTION Add3 : INT VAR_INPUT a, b, c : INT; END_VAR Add3 := a + b + c; END_FUNCTION
                   FUNCTION_BLOCK Acc VAR_INPUT x : INT; END_VAR VAR_OUTPUT total : INT; END_VAR
                     total := total + x; END_FUNCTION_BLOCK
                   FUNCTION Swap : BOOL VAR_IN_OUT p, q : INT; END_VAR VAR t : INT; END_VAR
                     t := p; p := q; q := t; Swap := TRUE; END_FUNCTION
                   PROGRAM Main VAR r : INT; k : Acc; t : INT; x : INT := 1; y : INT := 2; END_VAR
                     r := Add3(1, 2, 3) + Add3(c := 10, a := 0, b := 0);
                     k(x := 5, total => t);
                     Swap(p := x, q := y);
                   END_PROGRAM""", scans=3)
        self.assertEqual(v["R"], 16)
        self.assertEqual(v["T"], 15)            # FB keeps state between scans
        self.assertEqual((v["X"], v["Y"]), (2, 1))  # swapped 3 times

    def test_strings_and_conversions(self):
        v = run("""PROGRAM Main VAR s : STRING; n : INT; r : REAL := 2.5; t : TIME; END_VAR
                   s := CONCAT('Hello', ', ', 'PLC'); n := REAL_TO_INT(r) + LEN(s);
                   t := T#1m30s + T#500ms; END_PROGRAM""")
        self.assertEqual(v["S"], "Hello, PLC")
        self.assertEqual(v["N"], 13)            # 2.5 rounds to 3
        self.assertEqual(v["T"], 90500)

    def test_struct_type_and_globals(self):
        v = run("""TYPE Point : STRUCT x : INT; y : INT := 4; END_STRUCT; END_TYPE
                   VAR_GLOBAL G : INT := 7; END_VAR
                   PROGRAM Main VAR p : Point; s : INT; END_VAR VAR_EXTERNAL G : INT; END_VAR
                   p.x := 3; s := p.x * p.y + G; G := G + 1; END_PROGRAM""")
        self.assertEqual(v["S"], 19)

    def test_struct_without_semicolon_and_array_star(self):
        src = """TYPE Pt :
                 STRUCT
                     x : REAL;
                     on : BOOL;
                 END_STRUCT
                 END_TYPE
                 VAR_GLOBAL CONSTANT N : INT := 3; END_VAR
                 FUNCTION_BLOCK Sum
                 VAR_IN_OUT a : ARRAY[*] OF Pt; END_VAR
                 VAR_OUTPUT s : REAL; lo, hi : DINT; END_VAR
                 VAR i : DINT; END_VAR
                 lo := LOWER_BOUND(a, 1); hi := UPPER_BOUND(a, 1); s := 0.0;
                 FOR i := lo TO hi DO
                     IF a[i].on THEN s := s + a[i].x; END_IF
                     a[i].x := a[i].x + 1.0;
                 END_FOR
                 END_FUNCTION_BLOCK
                 PROGRAM Main
                 VAR pts : ARRAY[1..N] OF Pt; f : Sum; w : WORD := 5; b0, b1 : BOOL; total : REAL;
                     fs : ARRAY[0..1] OF R_TRIG; k : INT; END_VAR
                 pts[1].on := TRUE; pts[3].on := w.2;
                 f(a := pts);
                 total := f.s;
                 b0 := w.0; b1 := w.1;
                 w.1 := TRUE;
                 FOR k := 0 TO 1 DO fs[k](CLK := pts[k + 1].on); END_FOR
                 END_PROGRAM"""
        v = run(src, scans=2)
        self.assertEqual(v["TOTAL"], 2.0)                   # scan 2: pts[1].x and pts[3].x are 1.0
        self.assertEqual((v["F"].vars["LO"], v["F"].vars["HI"]), (1, 3))
        self.assertEqual(v["PTS"].data[1].vars["X"], 2.0)   # changed in place by the FB
        self.assertEqual((v["B0"], v["B1"], v["W"]), (True, True, 7))
        self.assertEqual(v["FS"].data[0].vars["Q"], False)  # rising edge on scan 1 only
        with self.assertRaises(STError):
            run("PROGRAM Main VAR a : ARRAY[*] OF INT; END_VAR END_PROGRAM")

    def test_errors_have_line_numbers(self):
        with self.assertRaises(STError) as cm:
            parse("PROGRAM Main\nVAR a : INT; END_VAR\na := ;\nEND_PROGRAM")
        self.assertIn("line 3", str(cm.exception))
        with self.assertRaises(STError):
            run("PROGRAM Main VAR a : INT; END_VAR a := b; END_PROGRAM")
        with self.assertRaises(STError):
            run("PROGRAM Main VAR CONSTANT k : INT := 1; END_VAR k := 2; END_PROGRAM")
        with self.assertRaises(STError):
            run("PROGRAM Main VAR a : ARRAY[0..2] OF INT; END_VAR a[3] := 1; END_PROGRAM")


class StdFBs(unittest.TestCase):
    def test_ton_tof_tp(self):
        src = """PROGRAM Main VAR i : BOOL; t1 : TON; t2 : TOF; t3 : TP; END_VAR
                 t1(IN := i, PT := T#300ms); t2(IN := i, PT := T#300ms); t3(IN := i, PT := T#300ms);
                 END_PROGRAM"""
        trace = []

        def before(n, inst):
            inst.vars["I"] = 1 <= n <= 5
            if n:
                trace.append((inst.vars["T1"].vars["Q"], inst.vars["T2"].vars["Q"],
                              inst.vars["T3"].vars["Q"]))
        run(src, scans=11, before=before)
        ton = [t[0] for t in trace]
        tof = [t[1] for t in trace]
        tp = [t[2] for t in trace]
        # after scan n (t = n*100ms): IN true from 100ms to 500ms
        # trace[k] = outputs after scan k (t = k*100ms); IN is TRUE for scans 1..5
        self.assertEqual(ton, [False, False, False, False, True, True, False, False, False, False])
        self.assertEqual(tof, [False, True, True, True, True, True, True, True, True, False])
        self.assertEqual(tp, [False, True, True, True, False, False, False, False, False, False])

    def test_counters_and_edges(self):
        src = """PROGRAM Main VAR c : BOOL; u : CTU; d : CTD; r : R_TRIG; f : F_TRIG; nr, nf : INT;
                 sr : SR; END_VAR
                 u(CU := c, PV := 2); d(CD := c, LD := u.CV = 0, PV := 2);
                 r(CLK := c); f(CLK := c);
                 IF r.Q THEN nr := nr + 1; END_IF; IF f.Q THEN nf := nf + 1; END_IF;
                 sr(S1 := u.Q, R := FALSE);
                 END_PROGRAM"""
        v = run(src, scans=8, before=lambda n, inst: inst.vars.__setitem__("C", n % 2 == 1))
        self.assertEqual(v["U"].vars["CV"], 4)
        self.assertTrue(v["U"].vars["Q"])
        self.assertEqual(v["D"].vars["CV"], -2)
        self.assertEqual((v["NR"], v["NF"]), (4, 3))
        self.assertTrue(v["SR"].vars["Q1"])


class Cli(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "piplc", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)

    def test_examples_check(self):
        r = self.cli("check", *[f"examples/{f}" for f in sorted(os.listdir(os.path.join(ROOT, "examples"))) if f.endswith(".st")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)

    def test_fleet_example_paths(self):
        r = self.cli("run", "examples/genpv_fleet.st", "--sim", "-c", "10ms", "-n", "5",
                     "-s", "0:aGenRaw[1].iP=1000", "-s", "0:aGenRaw[1].wStatus=3", "-s", "0:aGenRaw[1].uiFreq=5000",
                     "-s", "0:aGenRaw[1].xCommsOk=TRUE", "-w", "Psum,fbGens.iNumOnline,aGen[1].xOnline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Psum=100  fbGens.iNumOnline=1  aGen[1].xOnline=TRUE", r.stdout)

    def test_counter_run(self):
        r = self.cli("run", "examples/counter.st", "--sim", "-n", "10", "-w", "Count,Done",
                     *sum([["-s", f"{i}:Button={'TRUE' if i % 2 else 'FALSE'}"] for i in range(1, 8)], []))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Count=3  Done=TRUE", r.stdout)

    def test_realtime_clock(self):
        r = self.cli("run", "examples/timers.st", "-c", "20ms", "-d", "700ms", "-s", "0:Start=TRUE",
                     "-w", "Lamp")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Lamp=TRUE", r.stdout)
        self.assertIn("real-time", r.stderr)

    def test_error_exit_code(self):
        r = self.cli("run", "examples/counter.st", "--sim", "-n", "1", "-w", "Nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown watch", r.stderr)


if __name__ == "__main__":
    unittest.main()
