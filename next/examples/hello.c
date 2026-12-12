/* SPDX-License-Identifier: MIT */
/* Start the link, say a phrase, wait for it to finish, close.
   Build from the repository root:
     zcc +zxn -vn -clib=sdcc_iy -Inext/lib next/examples/hello.c next/lib/speech_z88dk.asm -o hello -create-app
   Returns 0, or the status code of what failed. */
#include "speech.h"

static const char text[] = "Hello from the Spectrum Next.";

int main(void)
{
    unsigned char st;

    speech_start(SPEECH_IDLE_DEFAULT);
    st = speech_say(text, sizeof text - 1);     /* queued; sent once the link is up */
    if (!st)
        st = speech_wait(1);                    /* until it has been spoken */
    speech_close();
    speech_wait(0);                             /* until BYE is answered */
    return st;
}
