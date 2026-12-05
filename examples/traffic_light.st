(* Traffic light state machine with a pedestrian request button. *)
TYPE
    LightState : INT;
END_TYPE

PROGRAM TrafficLight
VAR_INPUT
    PedButton : BOOL;
END_VAR
VAR_OUTPUT
    Red, Yellow, Green, Walk : BOOL;
END_VAR
VAR
    State   : LightState := 0;   (* 0=RED 1=RED_YELLOW 2=GREEN 3=YELLOW 4=WALK *)
    StepTmr : TON;
    PedEdge : R_TRIG;
    PedReq  : BOOL;
    Elapsed : TIME;
END_VAR
VAR CONSTANT
    T_RED : TIME := T#3s;
    T_RY  : TIME := T#1s;
    T_GRN : TIME := T#4s;
    T_YEL : TIME := T#1s;
    T_WALK: TIME := T#2s;
END_VAR
    PedEdge(CLK := PedButton);
    IF PedEdge.Q THEN
        PedReq := TRUE;
    END_IF;

    CASE State OF
        0: StepTmr(IN := TRUE, PT := T_RED);
           IF StepTmr.Q THEN
               StepTmr(IN := FALSE);
               IF PedReq THEN State := 4; ELSE State := 1; END_IF;
           END_IF;
        1: StepTmr(IN := TRUE, PT := T_RY);
           IF StepTmr.Q THEN StepTmr(IN := FALSE); State := 2; END_IF;
        2: StepTmr(IN := TRUE, PT := T_GRN);
           IF StepTmr.Q THEN StepTmr(IN := FALSE); State := 3; END_IF;
        3: StepTmr(IN := TRUE, PT := T_YEL);
           IF StepTmr.Q THEN StepTmr(IN := FALSE); State := 0; END_IF;
        4: StepTmr(IN := TRUE, PT := T_WALK);
           IF StepTmr.Q THEN StepTmr(IN := FALSE); PedReq := FALSE; State := 1; END_IF;
    ELSE
        State := 0;
    END_CASE;
    Elapsed := StepTmr.ET;

    Red    := State = 0 OR State = 1 OR State = 4;
    Yellow := State = 1 OR State = 3;
    Green  := State = 2;
    Walk   := State = 4;
END_PROGRAM
