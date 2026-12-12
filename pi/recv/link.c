/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <errno.h>
#include <string.h>

#include "link.h"
#include "spi.h"

#define CMD_VERSION 0xA1
#define CMD_SRAM_R 0xA7
#define CMD_SRAM_W 0xA8
#define READ_HDR 7  /* A7 a2 a1 a0 l1 l0 junk */
#define READ_JUNK 6 /* index of the junk byte; data follows */
#define WRITE_HDR 6 /* A8 a2 a1 a0 l1 l0 */

_Static_assert(READ_HDR + LINK_READ_MAX == SPI_XFER_MAX, "one read fills one transfer");

static uint8_t tx[SPI_XFER_MAX];
static uint8_t rx[SPI_XFER_MAX];

static void sram_hdr(uint8_t cmd, uint32_t addr, size_t n)
{
    tx[0] = cmd;
    tx[1] = (uint8_t)((addr >> 16) & 0x1F);
    tx[2] = (uint8_t)(addr >> 8);
    tx[3] = (uint8_t)addr;
    tx[4] = (uint8_t)(n >> 8);
    tx[5] = (uint8_t)n;
}

int link_version(uint8_t *version, uint8_t *caps)
{
    memset(tx, 0, 4);
    tx[0] = CMD_VERSION;
    if (spi_xfer(LINK_HZ, tx, rx, 4) < 0)
        return -1;
    *version = rx[2];
    *caps = rx[3];
    return 0;
}

int link_read(uint32_t hz, uint32_t addr, uint8_t *buf, size_t n)
{
    while (n) {
        size_t k = n < LINK_READ_MAX ? n : LINK_READ_MAX;

        sram_hdr(CMD_SRAM_R, addr, k);
        memset(tx + READ_JUNK, 0, 1 + k);
        if (spi_xfer(hz, tx, rx, READ_HDR + k) < 0)
            return -1;
        memcpy(buf, rx + READ_HDR, k);
        buf += k;
        addr += (uint32_t)k;
        n -= k;
    }
    return 0;
}

int link_write4(uint32_t addr, const uint8_t b[4])
{
    uint8_t back[4];

    sram_hdr(CMD_SRAM_W, addr, 4);
    memcpy(tx + WRITE_HDR, b, 4);
    if (spi_xfer(LINK_HZ, tx, rx, WRITE_HDR + 4) < 0)
        return -1;
    if (link_read(LINK_HZ, addr, back, 4) < 0)
        return -1;
    if (memcmp(back, b, 4) != 0) {
        errno = EIO;
        return -1;
    }
    return 0;
}
