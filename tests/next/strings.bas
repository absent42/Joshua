' SPDX-License-Identifier: MIT
' Strings through the Boriel wrappers: an empty one, a voice name of 259
' bytes, then 600 each of a literal and a built string on NextBuild's
' 1024-byte heap. The first two statuses go to 0x7000 and 0x7001. Built and
' run by test_boriel.py.
#include "../../next/lib/speech.bas"

DIM i AS UInteger
DIM t AS String

SpeechStart(10)
POKE $7000, SpeechSay("")
t = ""
FOR i = 1 TO 259
    t = t + "v"
NEXT i
POKE $7001, SpeechVoice(t)
t = "abc"
FOR i = 1 TO 600
    SpeechSay("Hello from Boriel.")
    SpeechSay(t + "d")
    SpeechWait(0)
NEXT i
SpeechClose()
SpeechWait(0)
