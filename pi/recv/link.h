/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Pi debug slave commands over spi.h; pi_debug_control_param.vhd:121-151 of the core source. */
#ifndef JSPI_LINK_H
#define JSPI_LINK_H

#include <stddef.h>
#include <stdint.h>

/* Data bytes in one SRAM read: SPI_XFER_MAX less command, address, length and junk. */
#define LINK_READ_MAX 4089
/* Clock of link_version and link_write4. */
#define LINK_HZ 2000000u

/* tx A1 00 00 00; version rx[2], caps rx[3]. 0, or -1 with errno. */
int link_version(uint8_t *version, uint8_t *caps);
/* SRAM read of n bytes at addr, split at LINK_READ_MAX. 0, or -1 with errno. */
int link_read(uint32_t hz, uint32_t addr, uint8_t *buf, size_t n);
/* SRAM write of 4 bytes at addr, then a read-back. 0 when the 4 bytes read back
 * equal; -1 with errno EIO when they differ, or the transfer's errno. */
int link_write4(uint32_t addr, const uint8_t b[4]);

#endif
