/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Host model of the Pi debug slave over a shared image file: 2 MB SRAM, then
 * a control block the tests write to inject faults. Commands as
 * pi_debug_control_param.vhd:121-151 of the core source. */
#define _DEFAULT_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include "jspi_proto.h"
#include "spi.h"

#define SRAM_SIZE 0x200000u
#define IMG_SIZE (SRAM_SIZE + 0x40u)

/* Control block at SRAM_SIZE: u8 counts the model decrements, u32 counters it keeps. */
#define C_CORRUPT 0      /* corrupt this many A7 reads of more than CORRUPT_MIN data bytes */
#define C_CORRUPT_FAST 1 /* when 1, corrupt only above FAST_HZ */
#define C_DROP_W 2       /* drop this many A8 writes */
#define C_ZERO_VER 3     /* 1: the A1 reply is all zeros; 2: all 0xFF */
#define C_SEQ_FLIP 4     /* XOR 1 into byte JS_OFF_SEQ of this many 32-byte header reads */
#define C_ANS_FLIP 5     /* XOR 0x80 into byte JS_OFF_ANS of a page in this many A7 reads that hold it */
#define C_ANS_ARM 6      /* while non-zero C_ANS_FLIP waits; the next A8 write that lands clears it */
#define C_XFERS 8
#define C_HZ 12
#define C_WRITES 16
#define C_BLOCK_HZ 20    /* clock of the last A7 read of more than CORRUPT_MIN data bytes */
#define C_STAGE 24       /* 1: copy C_STAGED over a page header, 2: zero it; cleared once done */
#define C_STAGE_ON 25    /* 0: at the end of the next A8 write that lands, on the page written;
                          * 1: at the end of the next A7 read of more than CORRUPT_MIN data bytes, on the page read;
                          * 2: at the end of the next A8 write that is dropped, on its page */
#define C_STAGED 32      /* 32-byte header for C_STAGE 1 */

#define CORRUPT_MIN 64
#define FAST_HZ 1000000u
#define HDR_READ 32
#define PAGE_SIZE 0x2000u

_Static_assert(C_STAGED + HDR_READ <= IMG_SIZE - SRAM_SIZE, "staged header inside the control block");

#define CMD_VERSION 0xA1
#define CMD_SRAM_R 0xA7
#define CMD_SRAM_W 0xA8
#define MODEL_VERSION 0x10
#define MODEL_CAPS 0xFF

static int fd = -1;
static uint8_t *img;

static uint32_t get32(size_t off)
{
    const uint8_t *p = img + SRAM_SIZE + off;
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void put32(size_t off, uint32_t v)
{
    uint8_t *p = img + SRAM_SIZE + off;
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

int spi_open(const char *dev)
{
    struct stat st;

    fd = open(dev, O_RDWR | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size < (off_t)IMG_SIZE) {
        spi_close();
        errno = ENODEV;
        return -1;
    }
    img = mmap(NULL, IMG_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (img == MAP_FAILED) {
        int e = errno;
        img = NULL;
        spi_close();
        errno = e;
        return -1;
    }
    return 0;
}

static uint32_t sram_addr(const uint8_t *tx)
{
    return (uint32_t)(tx[1] & 0x1F) << 16 | (uint32_t)tx[2] << 8 | tx[3];
}

static size_t sram_len(const uint8_t *tx)
{
    return (size_t)tx[4] << 8 | tx[5];
}

/* Applies C_STAGE to the header of the page holding a when C_STAGE_ON is on. */
static void stage(uint32_t a, uint8_t on)
{
    uint8_t *ctl = img + SRAM_SIZE;
    uint8_t *h = img + (a & (SRAM_SIZE - 1) & ~(PAGE_SIZE - 1));

    if (!ctl[C_STAGE] || ctl[C_STAGE_ON] != on)
        return;
    if (ctl[C_STAGE] == 1)
        memcpy(h, ctl + C_STAGED, HDR_READ);
    else
        memset(h, 0, HDR_READ);
    ctl[C_STAGE] = 0;
}

static void sram_read(uint32_t hz, const uint8_t *tx, uint8_t *rx, size_t n)
{
    uint8_t *ctl = img + SRAM_SIZE;
    uint8_t *d = rx + 7;
    size_t count, len, i;
    uint32_t a, o;

    if (n < 7)
        return;
    count = n - 7;
    len = sram_len(tx);
    a = sram_addr(tx);
    for (i = 0; i < count && i < len; i++)
        d[i] = img[(a + i) & (SRAM_SIZE - 1)];
    if (count > CORRUPT_MIN)
        put32(C_BLOCK_HZ, hz);
    if (count > CORRUPT_MIN && ctl[C_CORRUPT] && (!ctl[C_CORRUPT_FAST] || hz > FAST_HZ)) {
        ctl[C_CORRUPT]--;
        d[count / 2] ^= 0xFF;
    }
    if (count == HDR_READ && ctl[C_SEQ_FLIP] && memcmp(d, JS_MAGIC, 8) == 0) {
        ctl[C_SEQ_FLIP]--;
        d[JS_OFF_SEQ] ^= 1;
    }
    o = a & (PAGE_SIZE - 1);
    if (ctl[C_ANS_FLIP] && !ctl[C_ANS_ARM] && o <= JS_OFF_ANS && JS_OFF_ANS - o < count) {
        ctl[C_ANS_FLIP]--;
        d[JS_OFF_ANS - o] ^= 0x80;
    }
    if (count > CORRUPT_MIN)
        stage(a, 1);
}

static void sram_write(const uint8_t *tx, size_t n)
{
    uint8_t *ctl = img + SRAM_SIZE;
    size_t count, len, i;
    uint32_t a;

    if (n < 6)
        return;
    put32(C_WRITES, get32(C_WRITES) + 1);
    a = sram_addr(tx);
    if (ctl[C_DROP_W]) {
        ctl[C_DROP_W]--;
        stage(a, 2);
        return;
    }
    count = n - 6;
    len = sram_len(tx);
    for (i = 0; i < count && i < len; i++)
        img[(a + i) & (SRAM_SIZE - 1)] = tx[6 + i];
    ctl[C_ANS_ARM] = 0;
    stage(a, 0);
}

int spi_xfer(uint32_t hz, const uint8_t *tx, uint8_t *rx, size_t n)
{
    if (!img) {
        errno = EBADF;
        return -1;
    }
    if (n > SPI_XFER_MAX) {
        errno = EMSGSIZE;
        return -1;
    }
    memset(rx, 0, n);
    put32(C_XFERS, get32(C_XFERS) + 1);
    put32(C_HZ, hz);
    if (n == 0)
        return 0;
    switch (tx[0]) {
    case CMD_VERSION:
        if (n >= 4 && img[SRAM_SIZE + C_ZERO_VER] == 2) {
            rx[2] = 0xFF;
            rx[3] = 0xFF;
        } else if (n >= 4 && !img[SRAM_SIZE + C_ZERO_VER]) {
            rx[2] = MODEL_VERSION;
            rx[3] = MODEL_CAPS;
        }
        break;
    case CMD_SRAM_R:
        sram_read(hz, tx, rx, n);
        break;
    case CMD_SRAM_W:
        sram_write(tx, n);
        break;
    default:
        break;
    }
    return 0;
}

void spi_close(void)
{
    if (img)
        munmap(img, IMG_SIZE);
    img = NULL;
    if (fd >= 0)
        close(fd);
    fd = -1;
}
