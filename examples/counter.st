(* Count rising edges of a push button with CTU. Reset input clears it. *)
PROGRAM Counter
VAR_INPUT
    Button AT %IX0.0 : BOOL;
    Reset  AT %IX0.1 : BOOL;
END_VAR
VAR_OUTPUT
    Done   AT %QX0.0 : BOOL;
END_VAR
VAR
    Ctr   : CTU;
    Count : INT;
END_VAR
    Ctr(CU := Button, R := Reset, PV := 3, Q => Done, CV => Count);
END_PROGRAM
