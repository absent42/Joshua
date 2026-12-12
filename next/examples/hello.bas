' SPDX-License-Identifier: MIT
' Start the link, say a phrase, wait for it to finish, close.
' This program has no interrupt handler of its own that ticks the library:
' SpeechWait does the ticking while it waits.
' Build: open it in NextBuild and press F5 (see docs/library.md). The file
' must be on NextBuild's drive; from another drive, open it through a
' junction such as: mklink /J C:\joshua D:\joshua
' Prints 0, or the status code of what failed, then a key resets the Next:
' a NEX has no BASIC to return to.
#include "../lib/speech.bas"

DIM result, keys AS UByte

SpeechStart(JP_LINK_IDLE_DEFAULT)
result = SpeechSay("Hello from the Spectrum Next.")    ' queued; sent once the link is up
IF result = JP_ST_OK THEN result = SpeechWait(1)        ' until it has been spoken
SpeechClose()
SpeechWait(0)                                           ' until BYE is answered
PRINT result
PRINT "Press a key."
DO
    keys = IN 254 bAND 31
LOOP UNTIL keys = 31                                    ' every key up
DO
    keys = IN 254 bAND 31
LOOP UNTIL keys <> 31                                   ' then one down
ASM
    nextreg $02, 1                                      ; soft reset
END ASM
