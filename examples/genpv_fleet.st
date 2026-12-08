(* =====================================================================
   Generic Generator / PV fleet inputs - IEC 61131-3 Structured Text
   - Up to 64 gens and 64 PV inverters (change constants to resize)
   - Function blocks use ARRAY[*] (variable-length) so the same FB
     works for any array size (CODESYS 3.5, TwinCAT 3, S7-1500 SCL)
   ===================================================================== *)


(* ---------------------------------------------------------------------
   GLOBAL CONSTANTS
   --------------------------------------------------------------------- *)
VAR_GLOBAL CONSTANT
    MAX_GENS : INT := 64;
    MAX_PV   : INT := 64;
END_VAR


(* ---------------------------------------------------------------------
   DATA TYPES
   --------------------------------------------------------------------- *)
TYPE ST_GenData :
STRUCT
    (* --- Config --- *)
    xEnabled    : BOOL;          (* slot in use *)
    rRated_kW   : REAL;          (* prime/continuous rating *)

    (* --- Live inputs --- *)
    rP_kW       : REAL;
    rQ_kVAr     : REAL;
    rFreq_Hz    : REAL;
    xRunning    : BOOL;          (* engine running *)
    xOnline     : BOOL;          (* gen breaker closed / on bus *)
    xCommsOk    : BOOL;          (* comms / data healthy *)

    (* --- Derived (written by FB) --- *)
    xValid      : BOOL;          (* enabled AND comms ok *)
    xContrib    : BOOL;          (* valid AND running AND online *)
END_STRUCT
END_TYPE

TYPE ST_PvData :
STRUCT
    (* --- Config --- *)
    xEnabled    : BOOL;
    rRated_kW   : REAL;          (* inverter AC rating *)

    (* --- Live inputs --- *)
    rP_kW       : REAL;
    rQ_kVAr     : REAL;
    rFreq_Hz    : REAL;
    rAvail_kW   : REAL;          (* available power, 0 if not provided *)
    xRunning    : BOOL;          (* inverter producing / grid-feeding *)
    xOnline     : BOOL;          (* AC contactor/breaker closed *)
    xCommsOk    : BOOL;

    (* --- Derived (written by FB) --- *)
    xValid      : BOOL;
    xContrib    : BOOL;
END_STRUCT
END_TYPE


(* ---------------------------------------------------------------------
   FB_GenFleet - aggregates any number of generators
   --------------------------------------------------------------------- *)
FUNCTION_BLOCK FB_GenFleet
VAR_IN_OUT
    aGen : ARRAY[*] OF ST_GenData;
END_VAR
VAR_INPUT
    rFreqLo_Hz : REAL := 45.0;   (* plausibility window for averaging *)
    rFreqHi_Hz : REAL := 55.0;
END_VAR
VAR_OUTPUT
    rTotalP_kW          : REAL;
    rTotalQ_kVAr        : REAL;
    rOnlineRated_kW     : REAL;
    rSpinReserve_kW     : REAL;  (* online rating - online P *)
    rAvgFreq_Hz         : REAL;
    rMinFreq_Hz         : REAL;
    rMaxFreq_Hz         : REAL;
    iNumEnabled         : INT;
    iNumRunning         : INT;
    iNumOnline          : INT;
    iNumCommsFail       : INT;
    xAnyOnline          : BOOL;
END_VAR
VAR
    i         : DINT;
    iLo, iHi  : DINT;
    rFreqSum  : REAL;
    iFreqCnt  : INT;
END_VAR

iLo := LOWER_BOUND(aGen, 1);
iHi := UPPER_BOUND(aGen, 1);

(* reset accumulators every scan *)
rTotalP_kW      := 0.0;
rTotalQ_kVAr    := 0.0;
rOnlineRated_kW := 0.0;
rFreqSum        := 0.0;
iFreqCnt        := 0;
rMinFreq_Hz     := 999.0;
rMaxFreq_Hz     := 0.0;
iNumEnabled     := 0;
iNumRunning     := 0;
iNumOnline      := 0;
iNumCommsFail   := 0;

FOR i := iLo TO iHi DO
    aGen[i].xValid   := aGen[i].xEnabled AND aGen[i].xCommsOk;
    aGen[i].xContrib := aGen[i].xValid AND aGen[i].xRunning AND aGen[i].xOnline;

    IF aGen[i].xEnabled THEN
        iNumEnabled := iNumEnabled + 1;

        IF NOT aGen[i].xCommsOk THEN
            iNumCommsFail := iNumCommsFail + 1;
        END_IF

        IF aGen[i].xValid AND aGen[i].xRunning THEN
            iNumRunning := iNumRunning + 1;
        END_IF

        IF aGen[i].xContrib THEN
            iNumOnline      := iNumOnline + 1;
            rTotalP_kW      := rTotalP_kW + aGen[i].rP_kW;
            rTotalQ_kVAr    := rTotalQ_kVAr + aGen[i].rQ_kVAr;
            rOnlineRated_kW := rOnlineRated_kW + aGen[i].rRated_kW;

            IF (aGen[i].rFreq_Hz >= rFreqLo_Hz) AND (aGen[i].rFreq_Hz <= rFreqHi_Hz) THEN
                rFreqSum := rFreqSum + aGen[i].rFreq_Hz;
                iFreqCnt := iFreqCnt + 1;
                rMinFreq_Hz := MIN(rMinFreq_Hz, aGen[i].rFreq_Hz);
                rMaxFreq_Hz := MAX(rMaxFreq_Hz, aGen[i].rFreq_Hz);
            END_IF
        END_IF
    END_IF
END_FOR

xAnyOnline      := iNumOnline > 0;
rSpinReserve_kW := MAX(0.0, rOnlineRated_kW - rTotalP_kW);

IF iFreqCnt > 0 THEN
    rAvgFreq_Hz := rFreqSum / INT_TO_REAL(iFreqCnt);
ELSE
    rAvgFreq_Hz := 0.0;
    rMinFreq_Hz := 0.0;
    rMaxFreq_Hz := 0.0;
END_IF
END_FUNCTION_BLOCK


(* ---------------------------------------------------------------------
   FB_PvFleet - aggregates any number of PV inverters
   --------------------------------------------------------------------- *)
FUNCTION_BLOCK FB_PvFleet
VAR_IN_OUT
    aPv : ARRAY[*] OF ST_PvData;
END_VAR
VAR_INPUT
    rFreqLo_Hz : REAL := 45.0;
    rFreqHi_Hz : REAL := 55.0;
END_VAR
VAR_OUTPUT
    rTotalP_kW          : REAL;
    rTotalQ_kVAr        : REAL;
    rTotalAvail_kW      : REAL;
    rCurtailed_kW       : REAL;  (* available - actual *)
    rOnlineRated_kW     : REAL;
    rAvgFreq_Hz         : REAL;
    iNumEnabled         : INT;
    iNumRunning         : INT;
    iNumOnline          : INT;
    iNumCommsFail       : INT;
END_VAR
VAR
    i         : DINT;
    iLo, iHi  : DINT;
    rFreqSum  : REAL;
    iFreqCnt  : INT;
END_VAR

iLo := LOWER_BOUND(aPv, 1);
iHi := UPPER_BOUND(aPv, 1);

rTotalP_kW      := 0.0;
rTotalQ_kVAr    := 0.0;
rTotalAvail_kW  := 0.0;
rOnlineRated_kW := 0.0;
rFreqSum        := 0.0;
iFreqCnt        := 0;
iNumEnabled     := 0;
iNumRunning     := 0;
iNumOnline      := 0;
iNumCommsFail   := 0;

FOR i := iLo TO iHi DO
    aPv[i].xValid   := aPv[i].xEnabled AND aPv[i].xCommsOk;
    aPv[i].xContrib := aPv[i].xValid AND aPv[i].xRunning AND aPv[i].xOnline;

    IF aPv[i].xEnabled THEN
        iNumEnabled := iNumEnabled + 1;

        IF NOT aPv[i].xCommsOk THEN
            iNumCommsFail := iNumCommsFail + 1;
        END_IF

        IF aPv[i].xValid AND aPv[i].xRunning THEN
            iNumRunning := iNumRunning + 1;
        END_IF

        IF aPv[i].xContrib THEN
            iNumOnline      := iNumOnline + 1;
            rTotalP_kW      := rTotalP_kW + aPv[i].rP_kW;
            rTotalQ_kVAr    := rTotalQ_kVAr + aPv[i].rQ_kVAr;
            rOnlineRated_kW := rOnlineRated_kW + aPv[i].rRated_kW;

            (* if inverter doesn't report available power, assume = actual *)
            IF aPv[i].rAvail_kW > 0.0 THEN
                rTotalAvail_kW := rTotalAvail_kW + aPv[i].rAvail_kW;
            ELSE
                rTotalAvail_kW := rTotalAvail_kW + aPv[i].rP_kW;
            END_IF

            IF (aPv[i].rFreq_Hz >= rFreqLo_Hz) AND (aPv[i].rFreq_Hz <= rFreqHi_Hz) THEN
                rFreqSum := rFreqSum + aPv[i].rFreq_Hz;
                iFreqCnt := iFreqCnt + 1;
            END_IF
        END_IF
    END_IF
END_FOR

rCurtailed_kW := MAX(0.0, rTotalAvail_kW - rTotalP_kW);

IF iFreqCnt > 0 THEN
    rAvgFreq_Hz := rFreqSum / INT_TO_REAL(iFreqCnt);
ELSE
    rAvgFreq_Hz := 0.0;
END_IF
END_FUNCTION_BLOCK


(* ---------------------------------------------------------------------
   OPTIONAL: raw Modbus block per unit + generic scaling loop
   Adjust register layout / scale factors to suit the controller
   (e.g. ComAp, DSE, Woodward, SMA, Fronius).
   --------------------------------------------------------------------- *)
TYPE ST_RawUnit :
STRUCT
    iP      : INT;    (* kW  x10  *)
    iQ      : INT;    (* kVAr x10 *)
    uiFreq  : UINT;   (* Hz  x100 *)
    wStatus : WORD;   (* bit0 = running, bit1 = breaker closed *)
    xCommsOk: BOOL;   (* from Modbus master diagnostics *)
END_STRUCT
END_TYPE


(* ---------------------------------------------------------------------
   GLOBAL DATA
   --------------------------------------------------------------------- *)
VAR_GLOBAL
    aGen     : ARRAY[1..MAX_GENS] OF ST_GenData;
    aPv      : ARRAY[1..MAX_PV]   OF ST_PvData;
    aGenRaw  : ARRAY[1..MAX_GENS] OF ST_RawUnit;   (* filled by Modbus master *)
    aPvRaw   : ARRAY[1..MAX_PV]   OF ST_RawUnit;
END_VAR


(* ---------------------------------------------------------------------
   PRG_Plant - example usage
   --------------------------------------------------------------------- *)
PROGRAM PRG_Plant
VAR
    fbGens : FB_GenFleet;
    fbPv   : FB_PvFleet;
    i      : INT;
    xInit  : BOOL := TRUE;

    (* --- Internal derived: plant totals, online gens + online PV --- *)
    PsumGen : REAL;  (* kW   - online gens *)
    QsumGen : REAL;  (* kVAr - online gens *)
    PsumPv  : REAL;  (* kW   - online PV   *)
    QsumPv  : REAL;  (* kVAr - online PV   *)
    Psum    : REAL;  (* kW   - gens + PV   *)
    Qsum    : REAL;  (* kVAr - gens + PV   *)
END_VAR

(* one-shot config - or load from retain/recipe/HMI *)
IF xInit THEN
    FOR i := 1 TO 4 DO
        aGen[i].xEnabled  := TRUE;
        aGen[i].rRated_kW := 500.0;
    END_FOR
    FOR i := 1 TO 10 DO
        aPv[i].xEnabled  := TRUE;
        aPv[i].rRated_kW := 110.0;
    END_FOR
    xInit := FALSE;
END_IF

(* map raw -> engineering units *)
FOR i := 1 TO MAX_GENS DO
    aGen[i].rP_kW    := INT_TO_REAL(aGenRaw[i].iP) * 0.1;
    aGen[i].rQ_kVAr  := INT_TO_REAL(aGenRaw[i].iQ) * 0.1;
    aGen[i].rFreq_Hz := UINT_TO_REAL(aGenRaw[i].uiFreq) * 0.01;
    aGen[i].xRunning := aGenRaw[i].wStatus.0;
    aGen[i].xOnline  := aGenRaw[i].wStatus.1;
    aGen[i].xCommsOk := aGenRaw[i].xCommsOk;
END_FOR

FOR i := 1 TO MAX_PV DO
    aPv[i].rP_kW    := INT_TO_REAL(aPvRaw[i].iP) * 0.1;
    aPv[i].rQ_kVAr  := INT_TO_REAL(aPvRaw[i].iQ) * 0.1;
    aPv[i].rFreq_Hz := UINT_TO_REAL(aPvRaw[i].uiFreq) * 0.01;
    aPv[i].xRunning := aPvRaw[i].wStatus.0;
    aPv[i].xOnline  := aPvRaw[i].wStatus.1;
    aPv[i].xCommsOk := aPvRaw[i].xCommsOk;
END_FOR

(* aggregate *)
fbGens(aGen := aGen);
fbPv(aPv := aPv);

(* plant P/Q sum - only units that are valid, running and online
   (the FBs already exclude anything offline or with bad comms) *)
PsumGen := fbGens.rTotalP_kW;
QsumGen := fbGens.rTotalQ_kVAr;
PsumPv  := fbPv.rTotalP_kW;
QsumPv  := fbPv.rTotalQ_kVAr;

Psum := PsumGen + PsumPv;
Qsum := QsumGen + QsumPv;

(* use results, e.g.
   fbGens.rTotalP_kW, fbGens.rSpinReserve_kW, fbGens.iNumOnline,
   fbPv.rTotalP_kW, fbPv.rCurtailed_kW ... *)
END_PROGRAM
