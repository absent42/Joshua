/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JSPI_CRC16_H
#define JSPI_CRC16_H

#include <stddef.h>
#include <stdint.h>

/* CRC-16/CCITT-FALSE: polynomial 0x1021, no reflection, start with 0xFFFF. */
uint16_t crc16(uint16_t crc, const uint8_t *p, size_t n);

#endif
