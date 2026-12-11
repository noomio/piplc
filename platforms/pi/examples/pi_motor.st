(* Raspberry Pi demo: start/stop a motor with two push buttons.
   - Start (normally open) and Stop (normally closed, fail-safe) buttons
   - Motor output latches on (seal-in), drops on Stop or after 30 s run time
   - Run lamp blinks while the motor is starting (first 2 s), then stays on
   - Counts how many times the motor was started
   Wiring is in pi_motor.toml (Raspberry Pi 4 Model B). *)
PROGRAM PiMotor
VAR
    StartBtn  AT %IX0.0 : BOOL;     (* GPIO17, button to GND *)
    StopOk    AT %IX0.1 : BOOL;     (* GPIO27, NC button to GND: TRUE = not pressed *)
    Motor     AT %QX0.0 : BOOL;     (* GPIO22 -> relay / LED *)
    RunLamp   AT %QX0.1 : BOOL;     (* GPIO23 -> LED *)
    StartEdge : R_TRIG;
    RunTime   : TON := (PT := T#30s);
    Starting  : TON := (PT := T#2s);
    Blink     : TON := (PT := T#250ms);
    BlinkOn   : BOOL;
    Starts    : CTU := (PV := 9999);
END_VAR
    StartEdge(CLK := StartBtn);

    (* seal-in circuit, stop and timeout win *)
    Motor := (StartEdge.Q OR Motor) AND StopOk AND NOT RunTime.Q;
    RunTime(IN := Motor);
    Starting(IN := Motor);

    Blink(IN := Motor AND NOT Blink.Q);
    IF Blink.Q THEN
        BlinkOn := NOT BlinkOn;
    END_IF;
    RunLamp := Motor AND (Starting.Q OR BlinkOn);

    Starts(CU := Motor);
END_PROGRAM
