(* TON: motor starts 2 s after Start is held.  TOF: fan keeps running
   1 s after motor stops.  Blinker toggles Lamp every 500 ms
   (+1 scan: the timer restarts on the scan after it fires, like a real PLC). *)
PROGRAM Timers
VAR_INPUT
    Start : BOOL;
END_VAR
VAR
    StartDelay : TON := (PT := T#2s);
    FanRunOn   : TOF := (PT := T#1s);
    BlinkTmr   : TON;
    Motor, Fan, Lamp : BOOL;
END_VAR
    StartDelay(IN := Start);
    Motor := StartDelay.Q;

    FanRunOn(IN := Motor, Q => Fan);

    BlinkTmr(IN := TRUE, PT := T#500ms);
    IF BlinkTmr.Q THEN
        Lamp := NOT Lamp;
        BlinkTmr(IN := FALSE);      (* reset, restarts next scan *)
    END_IF;
END_PROGRAM
