' SPDX-License-Identifier: MIT
' The game of game.asm in NextBuild's Boriel ZX Basic: nextlib_ints.bas's
' interrupt handler ticks the library through MyCustomISR, and the game only
' queues lines.
' Build: open it in NextBuild and press F5 (see docs/library.md). The file
' must be on NextBuild's drive; from another drive, open it through a
' junction such as: mklink /J C:\joshua D:\joshua
'
' Catch the falling ball with the bat. O and P move the bat, Q quits with a
' soft reset to the NextZXOS menu, SPACE starts a new game after three misses. A catch says the score and a miss
' says "Missed.", unless this program's speech is still playing.
#define CUSTOMISR
#define NOAYFX
#include <nextlib.bas>
#include <nextlib_ints.bas>
#include "../lib/speech.bas"

CONST PLAIN AS UByte = 56               ' white paper, black ink
CONST BAT AS UByte = 8                  ' blue paper
CONST BALL AS UByte = 16                ' red paper
CONST BATROW AS UByte = 22
CONST BATMAX AS UByte = 29

DIM tickMs AS UByte = 20
DIM score, misses, batX, ballX, ballY, gameOver, fallT, delay, frames AS UByte
DIM seed AS UInteger

SUB MyCustomISR()
    SpeechTick(tickMs)
END SUB

FUNCTION Digits(n AS UByte) AS String
    IF n >= 100 THEN RETURN CHR(48 + n / 100) + CHR(48 + (n / 10) MOD 10) + CHR(48 + n MOD 10)
    IF n >= 10 THEN RETURN CHR(48 + n / 10) + CHR(48 + n MOD 10)
    RETURN CHR(48 + n)
END FUNCTION

' Said only if nothing of this program is queued or playing.
SUB SayOptional(t AS String)
    IF (SpeechFlags() bAND 3) = 0 THEN SpeechSay(t)
END SUB

' Bat cells to batAttr, ball cell to ballAttr.
SUB Paint(batAttr AS UByte, ballAttr AS UByte)
    DIM a AS UInteger
    a = ballY
    POKE 22528 + (a << 5) + ballX, ballAttr
    a = 22528 + 32 * BATROW + batX
    POKE a, batAttr
    POKE a + 1, batAttr
    POKE a + 2, batAttr
END SUB

' Row 0: SCORE at column 0, MISSED at 10, the link at 22.
SUB Row0()
    DIM t AS String
    DIM st AS UByte
    t = "SCORE " + Digits(score) + "          "
    t = t(TO 9) + "MISSED " + Digits(misses) + "            "
    st = SpeechState()
    IF st = SP_UP THEN
        t = t(TO 21) + "SPEECH    "
    ELSEIF st >= SP_WAIT THEN
        t = t(TO 21) + "NO SPEECH "
    ELSE
        t = t(TO 21) + "          "
    END IF
    PRINT AT 0, 0; t;
END SUB

' 16-bit xorshift: x ^= x << 7, x >> 9, x << 8.
SUB NewBall()
    seed = seed bXOR (seed << 7)
    seed = seed bXOR (seed >> 9)
    seed = seed bXOR (seed << 8)
    ballX = seed bAND 31
    ballY = 2
END SUB

SUB NewGame()
    SpeechStop()
    SpeechSay("Ready.")
    score = 0
    misses = 0
    fallT = 0
    gameOver = 0
    batX = 14
    delay = 8
    seed = $ACE1
    CLS
    NewBall()
END SUB

' The ball falls a row every delay frames; on the bat's row it is caught or
' missed, and a new ball starts.
SUB Fall()
    fallT = fallT + 1
    IF fallT >= delay THEN
        fallT = 0
        ballY = ballY + 1
        IF ballY = BATROW THEN
            IF ballX >= batX AND ballX <= batX + 2 THEN
                score = score + 1
                SayOptional(Digits(score))
            ELSE
                misses = misses + 1
                IF misses >= 3 THEN
                    gameOver = 1
                    SpeechStop()
                    SpeechSay("Game over. You scored " + Digits(score) + ".")
                ELSE
                    SayOptional("Missed.")
                END IF
            END IF
            NewBall()
        END IF
    END IF
END SUB

' One frame of the game. Returns 1 when Q is pressed.
FUNCTION GameFrame() AS UByte
    DIM k AS UByte
    frames = frames + 1
    IF (IN 64510 bAND 1) = 0 THEN RETURN 1
    Paint(PLAIN, PLAIN)
    IF gameOver THEN
        IF (IN 32766 bAND 1) = 0 THEN NewGame()
    ELSE
        IF frames bAND 1 THEN
            k = IN 57342
            IF (k bAND 2) = 0 AND batX > 0 THEN batX = batX - 1
            IF (k bAND 1) = 0 AND batX < BATMAX THEN batX = batX + 1
        END IF
        Fall()
        IF score >= 30 THEN
            delay = 2
        ELSE
            delay = 8 - score / 5
        END IF
    END IF
    Paint(BAT, BALL)
    Row0()
    RETURN 0
END FUNCTION

PAPER 7: INK 0: BRIGHT 0: FLASH 0
OUT $243B, 5                            ' NR 0x05 bit 2: 1 = 60 Hz
IF IN $253B bAND 4 THEN tickMs = 17
SpeechStart(JP_LINK_IDLE_DEFAULT)       ' before the handler can run
NewGame()
ASM
    ei                                  ; nextlib.bas left interrupts off
    halt                                ; SetUpIM runs the handler once: just after a
                                        ; frame interrupt, line 192 is far off
END ASM
SetUpIM()
DO
    ASM
        halt
    END ASM
LOOP UNTIL GameFrame()
ASM
    di
    nextreg $22, 0                      ; the frame interrupt back, the line one off
    im 1
    ei
END ASM
SpeechClose()
SpeechWait(0)                           ' until BYE is answered
ASM
    nextreg $02, 1                      ; a NEX has no BASIC to return to: soft reset
END ASM
