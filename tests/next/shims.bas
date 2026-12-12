' SPDX-License-Identifier: MIT
' Calls every Boriel wrapper of the speech library once with arguments a test
' can recognise on the wire, as shims.c does for C. 0x7006: 0, or the number
' of the step that failed; the read-back values go to 0x7000 on. Built and run
' by test_boriel.py.
#include "../../next/lib/speech.bas"

DIM result AS UByte
DIM a AS UInteger
DIM lb(254) AS UByte

result = 0
SpeechStart(7)
IF SpeechWait(0) THEN result = 1: GOTO finish
IF SpeechSelect(3) THEN result = 2: GOTO finish
IF SpeechParam(2, 145) THEN result = 3: GOTO finish
IF SpeechVoice("al2") THEN result = 4: GOTO finish
IF SpeechDefaults(1) THEN result = 20: GOTO finish
IF SpeechWait(0) THEN result = 5: GOTO finish
IF SpeechAdd("ab") THEN result = 6: GOTO finish
IF SpeechSay("cd") THEN result = 7: GOTO finish
IF SpeechPhoneme(CHR$(27) + CHR$(7)) THEN result = 8: GOTO finish
IF SpeechWait(0) THEN result = 9: GOTO finish
POKE @lb(0), 238
IF SpeechList(1, 258, @lb(0)) THEN result = 26: GOTO finish
IF SpeechWait(0) THEN result = 27: GOTO finish
IF SpeechListed() <> SP_L_READY THEN result = 28: GOTO finish
POKE $7007, SpeechListLen()
POKE $7008, lb(0)
IF SpeechState() <> SP_UP THEN result = 10: GOTO finish
IF SpeechError() THEN result = 11: GOTO finish
IF SpeechErrorCmd() <> SP_CMD_LINK THEN result = 24: GOTO finish
IF SpeechRefresh() THEN result = 12: GOTO finish
a = SpeechMark()
SpeechPump(40)
a = SpeechMark()
POKE $7000, PEEK(a + 3)
SpeechTick(20)
a = SpeechRoom()
POKE UInteger $7001, a
a = SpeechHello()
POKE $7003, PEEK(a)
a = SpeechStatus()
POKE $7004, PEEK(a + 3)
POKE $7005, SpeechFlags()
IF SpeechAudio(1) THEN result = 16: GOTO finish
IF SpeechStop() THEN result = 17: GOTO finish
IF SpeechClose() THEN result = 18: GOTO finish
SpeechWait(0)
IF SpeechState() <> SP_OFF THEN result = 19: GOTO finish
SpeechAttach(7)
IF SpeechWait(0) THEN result = 21: GOTO finish
SpeechLeave()
IF SpeechState() <> SP_OFF THEN result = 22: GOTO finish
SpeechRestart(42)
IF SpeechWait(0) THEN result = 25
finish:
POKE $7006, result
