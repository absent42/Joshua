/* SPDX-License-Identifier: MIT */
/* Calls every C entry of the speech library once with arguments a test can
   recognise on the wire. Returns 0, or the number of the step that failed.
   Built and run by test_lib_api.py. */
#include "speech.h"

static const unsigned char ph[] = { 0x1B, 0x07 };
static unsigned char lb[255];

int main(void)
{
    speech_start(7);
    if (speech_wait(0)) return 1;
    if (speech_select(3)) return 2;
    if (speech_param(2, 0x91)) return 3;
    if (speech_voice("al2")) return 4;
    if (speech_defaults(1)) return 20;
    if (speech_wait(0)) return 5;
    if (speech_add("ab", 2)) return 6;
    if (speech_say("cd", 2)) return 7;
    if (speech_phoneme(ph, 2)) return 8;
    if (speech_wait(0)) return 9;
    lb[0] = 0xEE;
    if (speech_list(1, 0x0102, lb)) return 26;
    if (speech_wait(0)) return 27;
    if (speech_listed() != (SP_L_READY | 1 << 8)) return 28;
    if (lb[0] != 0) return 29;       /* the tick wrote the more byte over the 0xEE */
    if ((speech_state() & 0xFF) != SP_UP) return 10;
    if (speech_error()) return 11;
    if (speech_error_cmd() != SP_CMD_LINK) return 24;
    if (speech_refresh()) return 12;
    speech_mark();
    speech_pump(40);
    if (speech_mark()[3] != 5) return 23;
    speech_tick(20);
    if (speech_room() < 1000) return 13;
    if (speech_hello()[0] != 2) return 14;
    if (speech_status()[3] != 3) return 15;
    if (speech_audio(1)) return 16;
    if (speech_stop()) return 17;
    if (speech_close()) return 18;
    speech_wait(0);
    if ((speech_state() & 0xFF) != SP_OFF) return 19;
    speech_attach(7);
    if (speech_wait(0)) return 21;
    speech_leave();
    if ((speech_state() & 0xFF) != SP_OFF) return 22;
    speech_restart(42);
    if (speech_wait(0)) return 25;
    return 0;
}
