/* SPDX-License-Identifier: GPL-3.0-or-later */
/* spidev backend. The device's mode and default speed are left as the
 * system set them; the clock goes in each transfer. */
#define _DEFAULT_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/spi/spidev.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "spi.h"

static int fd = -1;

int spi_open(const char *dev)
{
    uint8_t mode = 0;

    fd = open(dev, O_RDWR | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (ioctl(fd, SPI_IOC_RD_MODE, &mode) < 0) {
        int e = errno;
        spi_close();
        errno = e;
        return -1;
    }
    if (mode != SPI_MODE_0) {
        spi_close();
        errno = EPROTO;
        return -1;
    }
    return 0;
}

int spi_xfer(uint32_t hz, const uint8_t *tx, uint8_t *rx, size_t n)
{
    struct spi_ioc_transfer t;

    if (n > SPI_XFER_MAX) {
        errno = EMSGSIZE;
        return -1;
    }
    memset(&t, 0, sizeof t);
    t.tx_buf = (uintptr_t)tx;
    t.rx_buf = (uintptr_t)rx;
    t.len = (uint32_t)n;
    t.speed_hz = hz;
    t.bits_per_word = 8;
    while (ioctl(fd, SPI_IOC_MESSAGE(1), &t) < 0) {
        if (errno != EINTR)
            return -1;
    }
    return 0;
}

void spi_close(void)
{
    if (fd >= 0)
        close(fd);
    fd = -1;
}
