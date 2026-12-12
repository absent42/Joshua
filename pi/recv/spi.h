/* SPDX-License-Identifier: GPL-3.0-or-later */
/* SPI master to the Next's Pi debug slave. One backend is linked: spi_dev.c
 * (spidev) or spi_model.c (host tests). */
#ifndef JSPI_SPI_H
#define JSPI_SPI_H

#include <stddef.h>
#include <stdint.h>

/* Longest transfer, all bytes under one chip select. */
#define SPI_XFER_MAX 4096

/* 0, or -1 with errno; errno EPROTO when the device mode is not 0. */
int spi_open(const char *dev);
/* One transfer of n bytes under one chip select at hz; 0, or -1 with errno. */
int spi_xfer(uint32_t hz, const uint8_t *tx, uint8_t *rx, size_t n);
void spi_close(void);

#endif
