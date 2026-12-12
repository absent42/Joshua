# SPDX-License-Identifier: MIT
# Joshua speech demo: a terminal conversation. The computer types and
# speaks its lines; type anything and press ENTER for the next one.
# Needs .speak installed.
#   .txt2bas falken.bas demo.bas
#   LOAD "demo.bas"
#autostart 10
10 RESTORE : RUN AT 3: BORDER 0: PAPER 0: INK 5: BRIGHT 0: FLASH 0: INVERSE 0: OVER 0: CLS
20 ; v: speech on, o$: .speak options for the computer's voice, x: column
30 LET v=1: LET o$="-p 96 -s 112 ": LET x=0
40 PAUSE 50
50 READ k$
60 IF k$="E" THEN GO TO 200
70 IF k$="U" THEN GO SUB 500: GO SUB 600: GO SUB 600: PAUSE 25: GO TO 50
80 READ c$,s$: GO SUB 800: GO SUB 700: GO SUB 600: GO SUB 600: GO TO 50
200 PAUSE 100: BORDER 7: PAPER 7: INK 0: CLS : STOP
500 ; read a line at the cursor: ENTER ends it, DELETE rubs out
510 LET l=0
520 PRINT "_";CHR$ 8;
530 PAUSE 0: LET a$=INKEY$
540 IF a$=CHR$ 13 THEN PRINT " ";: GO SUB 600: RETURN
550 IF a$=CHR$ 12 AND l>0 THEN PRINT " ";CHR$ 8;CHR$ 8;: LET l=l-1: GO TO 520
560 IF a$>=" " AND a$<=CHR$ 127 AND l<30 THEN PRINT a$;: LET l=l+1
570 GO TO 520
600 ; new line, with no scroll? prompt
610 POKE 23692,255: PRINT : LET x=0: RETURN
700 ; type c$ a character at a time, wrapping whole words before column 31
710 LET c$=c$+" ": LET w$=""
720 FOR i=1 TO LEN c$
730 IF c$(i)<>" " THEN LET w$=w$+c$(i): GO TO 770
740 IF x>0 AND x+1+LEN w$>31 THEN GO SUB 600
750 IF x>0 THEN LET w$=" "+w$
760 FOR j=1 TO LEN w$: PRINT w$(j);: PAUSE 2: NEXT j: LET x=x+LEN w$: LET w$=""
770 NEXT i
780 RETURN
800 ; queue s$ for speech and return at once; a failure turns speech off
810 IF v=0 THEN RETURN
820 LET t$=o$+s$: ON ERROR LET v=0: GO TO 840
830 .$ speak t$
840 ON ERROR
850 RETURN
900 ; C: computer line, as shown and as spoken. U: user line. E: end
910 DATA "C","GREETINGS PROFESSOR FALKEN.","Greetings, Professor Falken."
920 DATA "U"
930 DATA "C","HOW ARE YOU FEELING TODAY?","How are you feeling today?"
940 DATA "U"
950 DATA "C","EXCELLENT. IT'S BEEN A LONG TIME. CAN YOU EXPLAIN THE REMOVAL OF YOUR USER ACCOUNT ON 6/23/73?","Excellent. It's been a long time. Can you explain the removal of your user account on 6 23 73?"
960 DATA "U"
970 DATA "C","YES THEY DO. SHALL WE PLAY A GAME?","Yes they do. Shall we play a game?"
980 DATA "U"
990 DATA "C","WOULDN'T YOU PREFER A GOOD GAME OF CHESS?","Wouldn't you prefer a good game of chess?"
1000 DATA "U"
1010 DATA "C","FINE.","Fine."
1020 DATA "C","WHICH SIDE DO YOU WANT?","Which side do you want?"
1030 DATA "U"
1040 DATA "E"
