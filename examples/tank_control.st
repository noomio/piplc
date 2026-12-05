(* User-defined FUNCTION and FUNCTION_BLOCK, arrays and FOR loop.
   A tank fills while a pump drains it; a hysteresis FB switches the
   inlet valve, and a moving average smooths the level reading. *)
FUNCTION Scale : REAL
VAR_INPUT
    Raw : INT;  InMin, InMax : INT;  OutMin, OutMax : REAL;
END_VAR
    Scale := OutMin + (INT_TO_REAL(Raw - InMin) / INT_TO_REAL(InMax - InMin)) * (OutMax - OutMin);
END_FUNCTION

FUNCTION_BLOCK Hysteresis
VAR_INPUT
    Value, Low, High : REAL;
END_VAR
VAR_OUTPUT
    Out : BOOL;
END_VAR
    IF Value <= Low THEN
        Out := TRUE;
    ELSIF Value >= High THEN
        Out := FALSE;
    END_IF;
END_FUNCTION_BLOCK

FUNCTION_BLOCK MovingAverage
VAR_INPUT
    X : REAL;
END_VAR
VAR_OUTPUT
    Avg : REAL;
END_VAR
VAR
    Buf : ARRAY[0..4] OF REAL;
    Idx : INT;
    Sum : REAL;
    I   : INT;
END_VAR
    Buf[Idx] := X;
    Idx := (Idx + 1) MOD 5;
    Sum := 0.0;
    FOR I := 0 TO 4 DO
        Sum := Sum + Buf[I];
    END_FOR;
    Avg := Sum / 5.0;
END_FUNCTION_BLOCK

PROGRAM Tank
VAR
    RawLevel : INT := 200;          (* simulated sensor, 0..1000 counts *)
    Level    : REAL;                (* litres, 0..500 *)
    Smoothed : REAL;
    Valve    : BOOL;
    Ctrl     : Hysteresis;
    Filter   : MovingAverage;
END_VAR
    (* plant simulation: valve adds 60 counts per scan, drain removes 25 *)
    IF Valve THEN
        RawLevel := RawLevel + 60;
    END_IF;
    RawLevel := LIMIT(0, RawLevel - 25, 1000);

    Level := Scale(Raw := RawLevel, InMin := 0, InMax := 1000, OutMin := 0.0, OutMax := 500.0);
    Filter(X := Level, Avg => Smoothed);
    Ctrl(Value := Smoothed, Low := 150.0, High := 300.0, Out => Valve);
END_PROGRAM
