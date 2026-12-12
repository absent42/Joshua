/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Commands that exist only in JOSHUA_TEST builds. Not part of the protocol. */
#ifndef JOSHUA_TEST_CMD_H
#define JOSHUA_TEST_CMD_H

/* Reply: session engine id, its 6 param bytes, then its voice bytes. */
#define JT_CMD_DUMP 0x7F

#endif
