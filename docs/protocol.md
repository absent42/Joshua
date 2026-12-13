<!-- SPDX-License-Identifier: MIT -->
# Joshua protocol

How a program asks Joshua to speak: the bytes on the Next's Pi UART, the
commands, and what the Pi answers. It is enough to write a client that is
not the speech library, or a program that stands in for the Pi. Programs
that use the speech library do not need it: see [library.md](library.md).

This is protocol version 2. The constants are in `protocol/joshua_proto.h`
for C and `protocol/joshua_proto.inc` for assembly; the names below are
theirs.

The installer's file transfer over the Pi's SPI link, between `JSEND` on the
Next and `JSPI` on the Pi, is a separate protocol and shares nothing with this
one. Its page layout, steps and result codes are in `protocol/jspi_proto.h`
and `protocol/jspi_proto.inc`, with test vectors in
`protocol/jspi_vectors.json`. Numbers written 0x.. are hexadecimal. Values of
two bytes go low byte first.

## Overview

Three programs take part:

```
client                  joshua link                    joshuad
(on the Next)           (on the Pi's console)          (the speech daemon)

   requests, escaped       requests, as they are
 ----------------------> ------------------------->
   replies                 replies
 <---------------------- <-------------------------
        Pi UART               Unix socket
```

- The client sends requests. Each request is answered with exactly one
  reply, which carries the request's CMD and SEQ. Nothing else is ever sent
  to the client: there are no events.
- `joshua link` is started by the client itself, by typing its command line
  on the Pi's serial console. It checks each request's framing and passes it
  to the daemon over a Unix socket, then passes the reply back. It answers a
  few requests itself.
- `joshuad` holds the engines, the queue and the audio device. Programs on
  the Pi talk to it directly over the socket, with the same frames (see "The
  Unix socket").

Requests are taken strictly in order. A client should wait for a reply
before it sends the next request.

## Framing

A request:

| Offset | Field | Contents |
| :--- | :--- | :--- |
| 0 | SYNC | 0xAA |
| 1 | CMD | The command |
| 2 | SEQ | Any value, chosen by the client. The reply carries it back. |
| 3 | LEN low | Payload length, 0 to 1024 |
| 4 | LEN high | |
| 5 | Payload | LEN bytes |
| 5 + LEN | XOR | Exclusive-or of every byte from CMD to the end of the payload |

A reply:

| Offset | Field | Contents |
| :--- | :--- | :--- |
| 0 | SYNC | 0xA5 |
| 1 | CMD | The request's CMD |
| 2 | SEQ | The request's SEQ |
| 3 | STATUS | 0x00 is OK; see "Status codes" |
| 4 | LEN | Payload length, 0 to 255, in one byte |
| 5 | Payload | LEN bytes |
| 5 + LEN | XOR | Exclusive-or of every byte from CMD to the end of the payload |

A reply with a status other than OK has no payload. A request is at most
1030 bytes before escaping and a reply at most 261.

Fixed values:

| Value | Name | Meaning |
| :--- | :--- | :--- |
| 0xAA | `JP_SYNC_REQ` | First byte of a request |
| 0xA5 | `JP_SYNC_REP` | First byte of a reply |
| 1024 | `JP_MAX_REQ_PAYLOAD` | Most payload bytes in a request, and the most bytes in one utterance: one request or one job. Longer engine data goes as a PIECE stream. |
| 0x01 | `JP_PIECE_FIRST` | PIECE flags bit 0: a first piece, which starts a stream |
| 0x02 | `JP_PIECE_LAST` | PIECE flags bit 1: a last piece, which ends a stream |
| 1023 | `JP_PIECE_MAX` | Most engine data bytes in one PIECE, after its flags byte |
| 255 | `JP_MAX_REP_PAYLOAD` | Most payload bytes in a reply |
| 0x7D | `JP_ESC` | Escape prefix in a request on the UART |
| 0x80 | `JP_ESC_XOR` | An escaped byte is sent exclusive-ored with this |
| 2 | `JP_PROTO_VERSION` | Protocol version, HELLO reply byte 0 |
| 16 | `JP_QUEUE_SLOTS` | Jobs the daemon's queue holds, HELLO reply byte 4 |
| 6 | `JP_HELLO_LEN` | Payload length of an OK HELLO reply, the same in every protocol version |
| 4 | `JP_HELLO_REQ_LEN` | Payload length of a HELLO request; these 4 bytes are the same in every protocol version |
| 0 | `JP_CLIENT_LIB` | HELLO request byte 1: the speech library |
| 1 | `JP_CLIENT_LINK` | HELLO request byte 1: `joshua link` |
| 2 | `JP_CLIENT_TOOL` | HELLO request byte 1: the `joshua` command |
| 3 | `JP_CLIENT_CURRAH` | HELLO request byte 1: the Currah body |
| 255 | `JP_CLIENT_OTHER` | HELLO request byte 1: any other program |
| 10 | `JP_LINK_IDLE_DEFAULT` | Idle limit of `joshua link` in seconds when its command line gives none |
| 31 | `JP_VOICE_MAX` | Most bytes in a voice name |
| 249 | `JP_CURRAH_MAX` | Most bytes after the outcome byte in a CURRAH reply |

### Escaping on the UART

On the UART a client's request can reach the Pi's shell instead of
`joshua link`, if the link has gone. So that the shell never acts on one,
every byte of a request after SYNC - CMD, SEQ, both LEN bytes, the payload
and the XOR byte - is escaped when it is one of:

- 0x00 to 0x1F, and 0x7F
- `"` 0x22, `$` 0x24, `&` 0x26, `'` 0x27, `(` 0x28, `)` 0x29, `;` 0x3B,
  `<` 0x3C, `>` 0x3E, `\` 0x5C, the backquote 0x60, `|` 0x7C and `}` 0x7D

An escaped byte is sent as two: 0x7D, then the byte exclusive-ored with
0x80. Every other byte, including every byte from 0x80 up, is sent as it
is. LEN counts the payload before escaping and XOR is worked out on the
bytes before escaping.

The receiver, after SYNC, treats 0x7D as a prefix and exclusive-ors the byte
after it with 0x80. Both of these are faults: a byte of the set that arrives
without the prefix, and a prefix followed by a byte that does not give a
member of the set.

Replies are never escaped. Requests on the Unix socket are never escaped.

The library's HELLO request (protocol 2, kind 0, version 0.6) with SEQ 1,
before escaping and as sent on the UART:

```
AA 00 01 04 00 02 00 00 06 01
AA 7D 80 7D 81 7D 84 7D 80 7D 82 7D 80 7D 80 7D 86 7D 81
```

### Faults

| Fault | On the UART | On the Unix socket |
| :--- | :--- | :--- |
| The XOR byte is wrong | `joshua link` answers BADFRAME with the CMD and SEQ it read, no payload, and carries on | The daemon does the same |
| A frame does not start with 0xAA, or LEN is above 1024 | No reply. `joshua link` discards its input and exits (see "When the link exits"). | No reply. The daemon closes the connection. |
| An escaping fault | As the line above | Does not apply |
| More than 250 ms pass between two bytes of one request | As the line above | Does not apply |

## The UART and joshua link

The line is the Next's Pi UART: 115200 baud unless both ends have been set
otherwise, 8 data bits, no parity, 1 stop bit, no flow control. On the Pi it
is the serial console, where a shell (BusyBox ash on AlpineNext) is waiting
for a command.

### Opening a link

The speech library opens a link as follows, and another client should do
the same:

1. Empty the UART's transmit and receive buffers. Send 0x15, the line-kill
   character.
2. Wait 400 ms, discarding whatever arrives. Send 0x15 again.
3. Wait 10 ms. Send the command line: the characters `joshua link `, the
   idle limit in seconds as decimal digits, and 0x0A. For a limit of 10:
   `joshua link 10`.
4. Read for up to 2000 ms, looking for the HELLO reply that `joshua link`
   writes when it starts (below). The shell's echo of the command line and
   any other console text comes first and is ignored.
5. Send the client's own HELLO at once (see HELLO). Its reply shows that
   requests arrive as well as replies, and its byte 0 is the protocol
   version of the session.

A client sends its own HELLO before any other request, also when it uses a
link that is already up, such as one another program left up or opened
for it: the daemon logs the kind and version of each HELLO, and `joshua
link`'s HELLO at the start, or an earlier program's, says nothing about the
client now talking.

If a link from an earlier program is still running, the first 0x15 is a
fault to it, and it exits once its input has been quiet for 250 ms: that is
what the 400 ms are for. If the shell is there, each 0x15 clears whatever
is in its input line. No line end is sent before the command line, so
nothing left in the shell's line is run.

The idle limit is 0 to 255; 0 is no limit. `joshua link` with no number
uses 10.

### The HELLO at the start

When `joshua link` starts it puts the console into raw mode, connects to the
daemon and sends it a HELLO of its own (kind `JP_CLIENT_LINK`, the package
version). It then writes the daemon's reply to the
client with SEQ 0: 12 bytes, of which the first five are always
A5 00 00 00 06, followed by the six payload bytes (see HELLO) and the XOR
byte. For example, from daemon version 0.6 with engines 0, 1, 3 and 4 and
no ROMs:

```
A5 00 00 00 06 02 00 06 1B 10 00 09
```

If raw mode cannot be set, the daemon cannot be reached, or it does not
answer within 500 ms, `joshua link` writes a NODAEMON reply instead and
exits:

```
A5 00 00 F9 00 F9
```

A client finds either reply by sliding a window over the bytes it reads
and testing the header and the XOR byte. The HELLO reply payload is 6 bytes
in every protocol version, so a client can find the reply whatever its
byte 0 says. That byte answers `joshua link`'s own HELLO and says nothing
about the client's session: the client judges the version from the reply to
its own HELLO (step 5 above). The library gives up when that reply's byte 0
is not 2.

### While the link is up

| Limit | Time | When it passes |
| :--- | :--- | :--- |
| The first request, complete, after the link's HELLO reply | 5000 ms | A fault: the link exits |
| Between two bytes of one request | 250 ms | A fault: the link exits |
| The daemon's reply to the link | 150 ms; 800 ms for SPEAK, PHONEME and PIECE | The link answers the request NODAEMON and exits |
| Between requests | The idle limit, from the moment the last reply was written, or from the end of the speech if any is still queued or playing then | The link exits |

`joshua link` reads one request, passes it on, writes the reply, and only
then reads the next request.

A client should wait for a reply a little longer than the link waits for
the daemon, plus the time the bytes take on the line. The library waits
250 ms from the moment it wrote the request, and 1000 ms for SPEAK, PHONEME
and PIECE. A LIST reply that has begun to arrive is not timed out while
each tick reads some of it. The library's requests are at most 64 bytes on
the line.

Any request restarts the idle limit. A client with nothing to say sends a
STATUS now and then; the library sends one when a quarter of the limit has
passed since the last reply.

When the limit is reached the link asks the daemon for STATUS. If byte 0
is 1 (speech queued or playing), it asks again every 250 ms, and once it
reads 0 the whole limit runs again from that moment. Speech that has not
finished never ends the link early.

The link answers these itself, without the daemon:

- BYE: OK, no payload. The link then exits.
- A request whose XOR byte is wrong: BADFRAME.
- A request the daemon did not answer in time: NODAEMON. The link then
  exits.

### When the link exits

`joshua link` exits on BYE, at the idle limit, on a fault, when the daemon
stops answering, and when its input closes. On a fault it first reads and
discards input until none has arrived for 250 ms, for 2000 ms at most. It
then puts the console back as it found it, and the shell prints its prompt,
which the client sees as bytes that belong to no reply.

The session with the daemon ends with the link (see "Sessions"). Speech
already queued plays on.

Exit status, for a program on the Pi that starts it:

| Status | After |
| :--- | :--- |
| 0 | BYE, the idle limit, or input that closed between requests |
| 1 | Raw mode could not be set, the daemon could not be reached or stopped answering, or a reply could not be written |
| 2 | A fault, input that closed or failed part-way through a request, or a command line it does not accept |
| 128 + the signal number | SIGTERM, SIGHUP, SIGINT or SIGQUIT, after the same discarding of input as for a fault |

### Requests sent with no link up

A request sent after the link has gone reaches the shell as typed
characters. Because of the escaping it holds no line end, control
character, quote, separator, redirection or substitution, so it stays in
the shell's input line as plain words and is never run. It gets no
reply. The next open sequence clears it with its line-kill characters. A
client that gets no reply should open the link again.

The escaped set is what BusyBox ash acts on. Another shell would need more.

## Commands

| Value | Name | Request payload | Payload of an OK reply |
| :--- | :--- | :--- | :--- |
| 0x00 | `JP_CMD_HELLO` | 4 bytes or more: protocol, client kind, client version | 6 bytes: versions, engines, queue size, ROMs |
| 0x01 | `JP_CMD_SELECT` | Engine id | None |
| 0x02 | `JP_CMD_PARAM` | Parameter id, value | None |
| 0x03 | `JP_CMD_SPEAK` | Text, 0 to 1024 bytes | Ticket, 1 byte |
| 0x04 | `JP_CMD_PHONEME` | Engine data, 0 to 1024 bytes | Ticket, 1 byte |
| 0x05 | `JP_CMD_STOP` | None | None |
| 0x06 | `JP_CMD_STATUS` | None | 5 bytes: state, queue, engine, done counter |
| 0x07 | `JP_CMD_BYE` | None | None |
| 0x08 | `JP_CMD_VOICE` | Voice name, 1 to 31 bytes | None |
| 0x09 | `JP_CMD_ROMS` | None | ROM bits, 1 byte |
| 0x0A | `JP_CMD_CURRAH` | Form byte, then a string or a key code | Outcome byte, then up to 249 bytes |
| 0x0B | `JP_CMD_APPEND` | Offset, 2 bytes, then 0 to 1022 bytes | None |
| 0x0C | `JP_CMD_LIST` | Kind, then a start index of 2 bytes | More byte, then names |
| 0x0D | `JP_CMD_DEFAULTS` | 1 byte: 1 store, 0 reset | None |
| 0x0E | `JP_CMD_MARK` | None | 5 bytes: ticket, word position, word length, heard |
| 0x0F | `JP_CMD_PIECE` | Flags, then 0 to 1023 bytes of engine data | Ticket, 1 byte |

Every other command value is answered INVALID. So is a STOP, STATUS, BYE,
ROMS or MARK that carries a payload, and a HELLO whose payload is under 4
bytes. `joshua link` answers a BYE OK without looking at its length.

Every reply is written by the daemon's socket thread, which never waits for
synthesis or for sound to play. Only one reply is ever held back: a SPEAK,
PHONEME or PIECE that has to wait for the audio device to open (see "The
audio device and held replies").

"Pending bytes" below are the bytes APPEND has stored for the session's
next utterance.

### HELLO

Request payload, at least 4 bytes:

| Byte | Contents |
| :--- | :--- |
| 0 | Highest protocol version the client speaks: 2 |
| 1 | Client kind (below) |
| 2 | Client version, major |
| 3 | Client version, minor |

| Kind | Name | Client | Version it sends |
| :--- | :--- | :--- | :--- |
| 0 | `JP_CLIENT_LIB` | The speech library | `SP_LIB_MAJOR`, `SP_LIB_MINOR` |
| 1 | `JP_CLIENT_LINK` | `joshua link`, its HELLO at the start | The package version, major and minor |
| 2 | `JP_CLIENT_TOOL` | The `joshua` command (`joshua version`) | The package version, major and minor |
| 3 | `JP_CLIENT_CURRAH` | The Currah body, when it takes over the link the `currah` dot command opened | `CB_VERSION_MAJOR`, `CB_VERSION_MINOR` (`next/currah/currah.inc` in the source repository) |
| 255 | `JP_CLIENT_OTHER` | Any other program | Its own |

Kinds 4 to 254 are reserved for Joshua's own clients. Bytes after byte 3 are
reserved for later protocol versions; this daemon ignores them. A payload
under 4 bytes is answered INVALID with no payload. No other HELLO is
refused, by this daemon or a later one.

Reply payload:

| Byte | Contents |
| :--- | :--- |
| 0 | Protocol version of this session: 2 |
| 1 | Daemon version, major |
| 2 | Daemon version, minor |
| 3 | Engines present: bit n is set when engine id n can be selected |
| 4 | Queue slots: 16 |
| 5 | ROM bits, as found by the last scan (see "ROM bits") |

Byte 0 is the lower of the request's byte 0 and the highest version the
daemon speaks, when that is at least the lowest version it speaks.
Otherwise it is the daemon's lowest version, which is above the client's:
the client cannot speak it and gives up. This daemon speaks only version 2,
so it always answers 2.

The daemon keeps nothing from a HELLO: every session is protocol 2, with
or without one. It writes a
line to its log the first time it sees each kind, protocol and version
after it starts, for at most 16 of them: for example
`joshuad: client kind 0 protocol 2 version 0.6`.

Fixed in every protocol version, now and later: the framing of a HELLO
request and its reply, the request's first 4 bytes and the reply's 6-byte
layout. The protocol version changes only when the framing of other
requests or replies changes. A new command changes the daemon version
only; a client gates it on reply bytes 1 and 2, and a daemon older than the
command answers it INVALID.

Changes nothing else.

### SELECT

Payload: one byte, the engine id. Selects the engine the session's PARAM,
VOICE, SPEAK and PHONEME requests go to, and discards the pending bytes.
Each engine keeps its own parameters and voice within the session, so
selecting an engine again finds them as they were left.

- INVALID: the payload is not one byte, or the id is above 4. Nothing
  changes.
- NOENGINE: the id is known but the engine is not present. Nothing changes.

### PARAM

Payload: two bytes, a parameter id and a value. Sets one parameter of the
selected engine (see "Parameters"). With id 0 the selected engine's
parameters all go back to their defaults, the value byte is ignored, and
the voice is kept.

- INVALID: the payload is not two bytes, the id is 6 or above, or the
  engine does not take that id.
- NOENGINE: the selected engine is not present.

Does not change the pending bytes.

### VOICE

Payload: the voice name, 1 to 31 bytes, each 0x20 to 0x7E, with no
terminator. Sets the voice of the selected engine (see "Voices").

- INVALID: the length or a byte is out of range, or the engine does not
  know the name.
- NOENGINE: the selected engine is not present.
- NOROM: an SP0256 voice whose ROMs the daemon does not hold, or an SVOX
  Pico language code that is well formed but not installed.

Does not change the pending bytes.

### SPEAK and PHONEME

SPEAK queues text for the selected engine; PHONEME queues data in the
engine's own form (see "Text and data"). The utterance is the session's
pending bytes followed by the payload, 1 to 1024 bytes in all. The payload
may be empty when there are pending bytes.

The session's parameters and voice are copied into the job when it is
queued. Changing them afterwards does not change speech already queued.

An OK reply has one payload byte, the job's ticket (see "Tickets and the
done counter"). The request is checked in this order, and the first failure
is the status:

| Status | Reason |
| :--- | :--- |
| NOENGINE | The selected engine is not present |
| NOROM | SP0256: the voice's ROMs are not held, or SPEAK without the CTS256A-AL2 ROM on any voice but `currah`. SVOX Pico: the voice's language, or with no voice set any language, is not installed. |
| INVALID | The engine does not take this command: PHONEME on eSpeak NG or SVOX Pico, SPEAK on TMS5220, SPEAK on the SP0256 voice `012` |
| INVALID | The utterance is empty or longer than 1024 bytes |
| INVALID | SPEAK: the text holds a byte that is not allowed (see "Text and data") |
| INVALID | PHONEME on SP0256: a code outside the voice's range, or names (see "Text and data") with an unknown name or on `012` or `currah`. PHONEME on TMS5220: names (see "Text and data") with an unknown vocabulary or word, no names at all, or a bare name with no vocabulary set; or the voice names a vocabulary no longer installed. SPEAK on the SP0256 voice `currah`: the string does not parse. |
| FULL | The queue holds 16 jobs |
| AUDIOBUSY, AUDIOERR, AUDIOLATE | The audio device was closed and did not open (see "The audio device and held replies") |

After FULL, AUDIOBUSY or AUDIOLATE nothing was queued and the pending bytes
are kept: the client sends the same SPEAK or PHONEME again later. The library
does so every 500 ms for 10 seconds; a PIECE answered FULL it sends again with
no time limit, until the program closes the link. After any other status, OK
included, the pending bytes are discarded.

### APPEND

Payload: an offset of two bytes, then 0 to 1022 bytes to store there. The
bytes are written into the session's pending bytes at the offset, and the
pending length becomes the offset plus the count. So an APPEND at the
current length adds to the end, the same APPEND sent twice leaves the same
result, and an APPEND at offset 0 starts again.

- INVALID: the payload is shorter than two bytes, the offset is beyond the
  current pending length, or offset plus count is above 1024. Nothing
  changes.

APPEND lets a client send an utterance in pieces. The library uses it to
keep every request within 64 bytes on the line, the size of the Next
UART's transmit buffer. A client that can send long requests does not need
it.

The pending bytes are discarded by SELECT, by STOP, and by a SPEAK or
PHONEME as described above.

### STOP

Stops all speech in the daemon, whichever session asked for it: the job
being synthesised is abandoned, the jobs waiting are dropped, and sound not
yet played is discarded. Every job stopped is counted as done. Also
discards the session's pending bytes. The reply is OK and is sent at once;
the queue empties a moment later.

### STATUS

Reply payload:

| Byte | Contents |
| :--- | :--- |
| 0 | 1 while any job is waiting or being synthesised, or has sound not yet written to the audio device, else 0. The device's own buffer, about 100 ms, plays on after it reads 0. |
| 1 | Queue slots in use |
| 2 | Queue slots free: 16 less byte 1 |
| 3 | The session's selected engine id |
| 4 | The done counter |

Bytes 0, 1, 2 and 4 describe the whole daemon, not the session. Changes
nothing.

### BYE

Ends the session. On the UART `joshua link` answers OK and exits; the
daemon is not asked. On the Unix socket the daemon answers OK and closes
the connection. Speech already queued plays on.

### ROMS

Makes the daemon read its ROM folder and its TMS5220 vocabulary folder
again and answers with one byte, the ROM bits (see "ROM bits"). A client
sends it after ROM or vocabulary files have been added or removed. The
daemon also reads both folders when it starts. A job looks up the words
it names when it starts to play and keeps them to its end, even when their
vocabulary is replaced or removed meanwhile; a job still queued finds the
vocabularies held when its turn comes, and plays nothing if a word it
names is gone.

### CURRAH

Turns a Currah MicroSpeech string, or a key code, into the bytes the Currah
unit would speak, using the tables in the Currah ROM. Nothing is spoken and
nothing in the session changes, whatever engine is selected. The bytes are
spoken by sending them with PHONEME to the SP0256 voice `currah`, after
clearing bit 7 of a key's last byte: PHONEME refuses a byte above 0x7F.

Request payload, byte 0 is the form:

| Value | Name | Rest of the payload |
| :--- | :--- | :--- |
| 0x00 | `JP_CURRAH_PARSE` | The string, 1 to 1023 bytes |
| 0x01 | `JP_CURRAH_KEY` | One byte: the key code, as the Spectrum's LAST K holds it |

Reply payload with status OK, byte 0 is the outcome:

| Value | Name | Rest of the payload |
| :--- | :--- | :--- |
| 0x00 | `JP_CURRAH_OK` | The bytes, 0 to 249. For a string, one byte per allophone: bits 5 to 0 the allophone, bit 6 set for the higher intonation. A full stop gives two bytes, and the string's bytes always end with one added pause, 0x00, which counts toward the 249. For a key, the unit's key echo, with bit 7 set on the last byte; none when the key has no entry. |
| 0x01 | `JP_CURRAH_BAD` | The string has an error. Two bytes: the offset in the string, counted from its first byte, where the Currah unit would show its question mark. That is the character after the one the parse stopped on, or the last character when it stopped there. |
| 0x02 | `JP_CURRAH_LONG` | The result is longer than 249 bytes |

- INVALID: the payload is empty, the form is neither value, a string of no
  bytes, or a key form that is not exactly two bytes.
- NOROM: the daemon does not hold the Currah ROM.

### LIST

Lists the names the selected engine takes, in pages. Request payload,
exactly three bytes: the kind, then the index of the first name wanted,
two bytes.

| Value | Name | Kind |
| :--- | :--- | :--- |
| 0x00 | `JP_LIST_VOICES` | Voice names (see "Voices") |
| 0x01 | `JP_LIST_VARIANTS` | Variant names, which follow a voice name after a `+` |
| 0x02 | `JP_LIST_WORDS` | TMS5220: the words of the session's vocabulary, in stored order (see "Voices"); none when no vocabulary is set. Other engines give none. |

Reply payload with status OK: byte 0 is 1 when names remain after those in
this reply, else 0. Then whole names from the index on, each ended by 0x00,
as many as fit in the rest of the 255 bytes; a name is never split. The
next page starts at the index plus the number of names received. An index
at or past the end, a kind the engine does not have, or an engine with no
lists, gives byte 0 as 0 and no names.

- INVALID: the payload is not three bytes.
- NOENGINE: the selected engine is not present.

Changes nothing, and uses no queue slot. The lists are fixed when the
daemon starts, except the SP0256 list, which follows the ROMs held, and
the TMS5220 lists, which follow the vocabularies held.

A LIST for engine 0's voices from index 0, and a reply holding `en` and
`fr` and no more, on the Unix socket:

```
AA 0C 01 03 00 00 00 00 0E
A5 0C 01 00 07 00 65 6E 00 66 72 00 15
```

### DEFAULTS

Sets what a new session starts with. Request payload, one byte:

- 1: this session's settings are stored, all of them: the selected engine
  and, for every engine, its parameters and its voice. Every session
  opened from then on starts with them.
- 0: the stored settings are forgotten. New sessions start from the
  configuration again (see "Sessions").

INVALID: the payload is not one byte of 0 or 1. The reply carries no
payload. DEFAULTS changes nothing in the session that sends it or in other
sessions already open, and PARAM Reset still returns an engine's parameters
to the engine's own defaults. The stored settings are held in memory only:
a restart of the daemon forgets them.

Storing the settings, and the reply, on the Unix socket:

```
AA 0D 01 01 00 01 0C
A5 0D 01 00 00 0C
```

### MARK

Says which word is being heard now, so that a program can highlight it or
move a mouth in step with the sound. Reply payload:

| Byte | Contents |
| :--- | :--- |
| 0 | Ticket of the job being heard; 0xFF when byte 4 is 0 |
| 1, 2 | Character position of the word being heard in the job's SPEAK text, low byte first, counted from 1 |
| 3 | The word's length in characters |
| 4 | 1 while a job is being heard, else 0 |

Bytes 1 to 3 are 0 before the job's first word and for every job on an
engine that gives no word positions: only eSpeak NG gives them, for SPEAK
text. A position counts characters, so for ASCII text it is the word's
byte offset in the text plus 1. With byte 4 at 0 the reply is
`FF 00 00 00 00`; a job's ticket can be 0xFF, so byte 4, not byte 0, says
whether a job is being heard. After STOP, MARK reads idle at once.

MARK describes the whole daemon, not the session, and changes nothing.
"Heard" is the sound leaving the device: the daemon takes the device's own
buffer, about 100 ms, off what it has written, so the word changes as it is
heard, not as it is written. How close that is on the Next has still to be
measured on the board.

The word at position 7, 4 characters long, of job 3, on the Unix socket:

```
AA 0E 01 00 00 0F
A5 0E 01 00 05 03 07 00 04 01 0B
```

### PIECE

Carries engine data longer than one request as a stream of pieces. Each
piece is queued as a job of its own, in the engine's own form as for
PHONEME. The utterance (the pending bytes followed by the payload, as for
PHONEME) is a flags byte, then 1 to 1023 bytes of engine data; a last piece
that is not also a first piece may carry none.

| Bit | Name | Meaning |
| :--- | :--- | :--- |
| 0 | `JP_PIECE_FIRST` | A first piece: starts a new stream, ending any the session held |
| 1 | `JP_PIECE_LAST` | A last piece: ends the stream |

The other bits are 0. A stream is the pieces of one session from a first
piece to a last piece; a piece with both bits is a stream of one. PHONEME
is never part of a stream. An OK reply has one payload byte, the piece's
ticket, as for PHONEME; the done counter, STATUS and MARK work per piece.
Each piece carries the session's parameters and voice as they are when it
is queued, so a PARAM between pieces takes effect at the piece boundary.

The session holds at most one stream, in one of three states:

| State | Set by | A continuing piece (bit 0 clear) |
| :--- | :--- | :--- |
| none | Session start; a last piece; a stream ended as below | INVALID |
| open | An accepted first piece without bit 1 | Continues the stream if its engine and voice are the stream's; else INVALID and the stream ends |
| stopped | STOP from any session while open, or a piece answered OK after a STOP came while its reply was held | Queued as any piece (FULL and held replies as usual); OK with a ticket, plays nothing, counted done in its turn; a last piece returns the state to none |

States change when a piece is answered, not while its reply is held for
the audio device (see "The audio device and held replies").

- After FULL, AUDIOBUSY or AUDIOLATE nothing was queued and nothing
  changes: the client sends the same piece again.
- Any other refusal (INVALID, NOENGINE, NOROM, AUDIOERR) ends the stream:
  state none, so every later continuing piece of it is INVALID and a
  stream with a hole never plays on.
- The stream belongs to the connection: DEFAULTS does not store it, and a
  new session starts with none.

The request is checked in this order, and the first failure is the status:

| Status | Reason |
| :--- | :--- |
| NOENGINE | The selected engine is not present |
| NOROM | As for PHONEME |
| INVALID | The engine does not stream: eSpeak NG and SVOX Pico. TMS5220 raw data and SP0256 data (codes, or names, each piece's names complete in itself) stream; TMS5220 names do not: a first piece starting with 0xFF is INVALID, and a continuing piece starting with 0xFF is raw LPC data, not names. |
| INVALID | The utterance is empty or longer than 1024 bytes; a flags bit other than bits 0 and 1 is set; or no engine data in a piece that is not a last piece only |
| INVALID | The engine data fails the checks PHONEME makes |
| INVALID | A continuing piece with the state none, or, while open, with an engine or voice not the stream's |
| FULL | The queue holds 16 jobs |
| AUDIOBUSY, AUDIOERR, AUDIOLATE | As for PHONEME |

Each streaming engine holds one stream at a time. A SPEAK, a PHONEME or a
first piece on the same engine, from any session, ends the held stream: its
remaining pieces are answered OK but play nothing, are counted done, and
the daemon logs them. A continuing piece of a stream the engine no longer
holds plays nothing and leaves the held stream as it is, and jobs on other
engines between pieces do not disturb it. STOP ends every held stream. The
sound runs on across a piece boundary when the next piece arrives before
the one before it has finished playing; when it is late, the sound stops
at the boundary and resumes when it arrives. Streams are for continuous
data sent promptly.

## Sessions

A session is one connection to the daemon. On the UART it is one run of
`joshua link`, from its HELLO to its exit. The daemon serves 32 sessions at
once and closes a connection made beyond that.

A session holds:

- The selected engine.
- For each engine, its parameters and its voice.
- The pending bytes, up to 1024.
- Its PIECE stream state (see "PIECE"), which DEFAULTS does not store.

A new session starts with the settings stored by DEFAULTS, if any. If none are
stored, it starts with the daemon's default engine selected (engine 0 unless
`engine` in `/etc/joshua.conf` says otherwise), every engine's parameters at
their defaults and every voice at the engine's default. Either way it has no
pending bytes. A client that needs a particular engine selects it; a link that
has been opened again is a new session, so the client sends its settings
again.

### The queue

The daemon has one queue for all sessions. It holds 16 jobs, counting the
jobs that are waiting, the one being synthesised, and those whose sound is
still playing. A SPEAK, PHONEME or PIECE that finds it full is answered
FULL.
Jobs are spoken in the order they were accepted.

### Tickets and the done counter

The daemon keeps two counters of one byte each, both 0 when it starts and
both wrapping from 255 to 0: jobs accepted, and jobs done. The ticket in a
SPEAK, PHONEME or PIECE reply is the accepted counter after it has counted that
job, so the first ticket is 1. STATUS byte 4 is the done counter, and byte
1 is accepted less done.

A job is done when all its sound has gone to the audio device, or when it
was stopped. The job with ticket T is done when `(done - T) mod 256` is
below 128. A client that only wants to know when everything has been said
waits for STATUS byte 0 to read 0.

The counters belong to the whole daemon, so jobs from other sessions move
them too.

### The audio device and held replies

The daemon opens the Pi's audio device when there is something to say and
closes it when nothing has played for 2 seconds (`linger_ms` in
`/etc/joshua.conf`). A SPEAK, PHONEME or PIECE that passes its checks while
the device is closed is not answered until the device has opened:

| Result | Reply |
| :--- | :--- |
| The device opened | OK with a ticket. FULL if the queue filled meanwhile; AUDIOERR if the device closed again and would not reopen. |
| Another program holds the device | AUDIOBUSY |
| The device failed to open | AUDIOERR |
| Neither within 750 ms of the request | AUDIOLATE. The open goes on, so a later attempt may find the device open. |

While a session's reply is held, the daemon does not read that session's
further requests; they wait. Other sessions are served, and their SPEAK,
PHONEME and PIECE requests are held behind the first, in order.

If a STOP arrives while a request is held and the device then opens, the
held request is answered OK with a ticket, nothing is spoken, and the job
is counted done in its turn. It is answered FULL if the queue has no room.

## Engines

| Id | Name | Engine | SPEAK | PHONEME | PIECE |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 0 | `JP_ENG_ESPEAK` | eSpeak NG | Text | INVALID | INVALID |
| 1 | `JP_ENG_PICO` | SVOX Pico | Text | INVALID | INVALID |
| 2 | Unassigned | Never present | | | |
| 3 | `JP_ENG_SP0256` | SP0256 allophone chip | Text, with a ROM | Allophone codes | As PHONEME, each piece's names complete in itself |
| 4 | `JP_ENG_TMS5220` | TMS5220 LPC chip | INVALID | LPC data, or word names | LPC data |

HELLO byte 3 says which are present. An engine can be absent in a daemon
that has it built in: eSpeak NG is absent when its data is not installed.

### Parameters

Every parameter value is one byte, 0 to 255. The defaults are pitch 128,
speed 128 and volume 255 on every engine.

| Id | Name | eSpeak NG | SVOX Pico | SP0256 and TMS5220 |
| :--- | :--- | :--- | :--- | :--- |
| 0 | `JP_PARAM_RESET` | All parameters to their defaults | The same | The same |
| 1 | `JP_PARAM_PITCH` | Pitch: eSpeak's 0 to 99 scale, value x 100 / 256 | Pitch level: 50 to 200 percent, 128 is 100 | One setting with speed |
| 2 | `JP_PARAM_SPEED` | Words a minute: 80 + value x 190 / 256 | Speed level: 20 to 500 percent, 128 is 100 | Playback rate: the chip's normal rate x 2 to the power (value - 128) / 128 |
| 3, 4 | Unassigned | INVALID | INVALID | INVALID |
| 5 | `JP_PARAM_VOLUME` | Loudness, value / 255 of full | The same | The same |
| 6 | `JP_PARAM_COUNT` | Not an id: the number of ids. INVALID. | The same | The same |

On SP0256 and TMS5220 the playback rate changes pitch and speed together,
so setting either id sets both to the value: 128 is the chip's normal
clock, 0 is half, 255 is nearly double.

### Voices

A voice name is matched as described for each engine. A session's voice for
an engine stays until another VOICE for that engine; to go back to the
default, name it.

eSpeak NG. The name is a voice name or language code of the eSpeak NG data
installed, such as `en`, `en-us`, `fr` or `de`, matched without regard to
case. The default is `en`. A language code that several voices list
selects the one with the highest priority for it in the data, so `en` and
`en-gb` are English (Great Britain). A variant may follow after a `+`, as in `en+f3`
or `fr+whisper`: it is the name of a file in the data's `voices/!v` folder,
matched exactly, and is everything after the first `+`. A file is not
accepted as a variant when its name starts with a digit or a full stop,
holds a `+`, or is longer than 29 bytes, so eSpeak's numbered variants
such as `en+3` are INVALID. The whole name must fit 31 bytes.
LIST gives the language codes, each once, sorted, and the variants,
sorted. Voice names such as `English (America)` are not listed.

SVOX Pico. The name is a language code such as `en-GB` or `fr-FR`, matched
without regard to case, of a language installed in the daemon's
`pico_data` folder (a `<language>_ta.bin` and a `<language>_<speaker>_sg.bin`
file). The default is empty, which is `en-GB`, or the first language held
when `en-GB` is not. A well-formed code that is not installed is NOROM.
LIST gives the installed languages, sorted, and no variants.

SP0256. Names are matched exactly:

| Voice | ROMs it needs | PHONEME codes | SPEAK |
| :--- | :--- | :--- | :--- |
| `table` (the default) | None | 0x00 to 0x5C | English text, with the CTS256A-AL2 ROM |
| `al2` | SP0256-AL2 | 0x00 to 0x3F | English text, with the CTS256A-AL2 ROM |
| `012` | SP0256-012 | 0x01 to 0x2A | INVALID |
| `currah` | SP0256-AL2 and Currah | 0x00 to 0x7F: bits 5 to 0 the allophone, bit 6 the higher intonation | A Currah MicroSpeech string |

LIST gives the voices in this order, those whose ROMs are held. There
are no variants.

TMS5220. The voice names a chip, `5220` or `5200` (for data encoded for the
TMS5200), matched exactly, or an installed vocabulary (see "Text and
data"), matched without regard to case. The default is empty, which is the
`5220` chip:

| Voice | Data: played on | Names: bare names from | Names: played on |
| :--- | :--- | :--- | :--- |
| Empty (the default) | `5220` | The `tms_vocab` vocabulary | Each word's own vocabulary's chip |
| `5220`, `5200` | That chip | The `tms_vocab` vocabulary | That chip, for every word, `vocab/WORD` included |
| A vocabulary name | That vocabulary's chip | That vocabulary | Each word's own vocabulary's chip |

So the voice `5200` plays any vocabulary's words on the TMS5200. Bare names
need a vocabulary: the voice, when it names one, or else the `tms_vocab`
setting of the daemon (unset by default). With neither, or with
`tms_vocab` naming a vocabulary that is not installed, a bare name gives
INVALID; there is no fallback to another vocabulary. `vocab/WORD` names
need no vocabulary set. LIST gives `5220`, `5200`, then the installed
vocabulary names sorted, and no variants. LIST of `JP_LIST_WORDS` (0x02)
gives the words of the vocabulary bare names come from, as above.

### Text and data

SPEAK text, on every engine, may hold only the bytes 0x20 to 0x7E and
well-formed UTF-8 sequences. Control characters, 0x7F, and the code points
U+0080 to U+009F are refused, as are overlong sequences, surrogates and
code points above U+10FFFF. There is no terminator, and a line end is not
allowed: one request is one utterance.

PHONEME data:

- SP0256: one allophone code a byte, in the range the voice takes. The
  engine adds no pauses: the pause codes 0x00 to 0x04 are sent where they
  are wanted. The voice `currah` alone ends each job with one pause,
  code 0x00, as the Currah unit does.
- SP0256 names: data whose first byte is 0xFF holds allophone names after it,
  in ASCII, separated by one or more spaces, at least one. A name is one of
  the 64 names of codes 0x00 to 0x3F (PA1 to BB2, in the order of the table in
  [SP0256 allophones](reference.md#sp0256-allophones) of the reference), `#`
  and a number word for 0x40 to 0x5C (`#ONE` to `#THOUSAND`, `#FORTY` for
  0x55), or a decimal number 0 to 92; any case. Each name stands for its code
  and the codes are then checked against the voice's range. An unknown name,
  or names on the voices `012` and `currah`, give INVALID.
- TMS5220: LPC data as the chip's Speak External command takes it, but not
  starting with 0xFF (names, below; as LPC a stop frame). Otherwise it is
  not checked. Speech ends at the data's stop frame, or at its last byte.
- TMS5220 names: data whose first byte is 0xFF holds word names after it,
  in ASCII, separated by one or more spaces, at least one. A name is `WORD`,
  a word of the session's vocabulary (see "Voices"), or `vocab/WORD`, a word
  of the installed vocabulary `vocab`; both parts are matched without regard
  to case. Vocabularies are installed on the Pi with `joshua vocab install`.
  An unknown vocabulary or word, no names, or a bare name with no
  vocabulary set, gives INVALID. The words play in order, each from a fresh
  decoder start to its stop frame or last byte; a word may be longer than
  1024 bytes.

### ROM bits

HELLO byte 5 and the ROMS reply say which user-supplied ROMs the daemon
holds:

| Value | Name | ROM | Used for |
| :--- | :--- | :--- | :--- |
| 0x01 | `JP_ROM_CTS256A` | CTS256A-AL2 | English text on the SP0256 voices `table` and `al2` |
| 0x02 | `JP_ROM_AL2` | SP0256-AL2 | The voices `al2` and `currah` |
| 0x08 | `JP_ROM_012` | SP0256-012 | The voice `012` |
| 0x10 | `JP_ROM_CURRAH` | Currah MicroSpeech | The CURRAH command and the voice `currah` |

The other bits read 0.

## Status codes

Sent in a reply:

| Value | Name | Meaning |
| :--- | :--- | :--- |
| 0x00 | `JP_ST_OK` | Done, or queued |
| 0xF6 | `JP_ST_AUDIOLATE` | The audio device did not open within 750 ms. Not queued; send again. |
| 0xF7 | `JP_ST_AUDIOERR` | The audio device could not be opened. Not queued. |
| 0xF8 | `JP_ST_NOROM` | The request needs a ROM the daemon does not hold |
| 0xF9 | `JP_ST_NODAEMON` | From `joshua link`: the daemon cannot be reached or did not answer. The link has exited. |
| 0xFA | `JP_ST_AUDIOBUSY` | Another program on the Pi holds the audio device. Not queued; send again. |
| 0xFB | `JP_ST_NOENGINE` | The engine is not present |
| 0xFC | `JP_ST_BADFRAME` | The request's XOR byte was wrong. Nothing was done. |
| 0xFD | `JP_ST_FULL` | The queue is full. Not queued; send again. |
| 0xFE | `JP_ST_INVALID` | An unknown command, a wrong length, an id or value out of range, or text or data the engine does not take |

Never sent: the speech library's own codes, listed so that no later
protocol version uses them for anything else.

| Value | Name | Meaning in the library |
| :--- | :--- | :--- |
| 0xF0 | `JP_ST_TIMEOUT` | An exchange failed: no reply in time, or a damaged one |
| 0xF1 | `JP_ST_NOLINK` | No link: the open found no Pi, or another protocol version |
| 0xF2 | `JP_ST_NOROOM` | The library's own queue has no room |
| 0xF3 | `JP_ST_SPEED` | No link, and the UART saw framing errors: the Next and the Pi run the link at different speeds |

## Test vectors

`protocol/vectors.json` is a list of frames for testing an encoder or a
parser. Each entry has:

| Field | Contents |
| :--- | :--- |
| `name` | What the entry is |
| `kind` | `req` or `rep` |
| `cmd`, `seq` | The header fields |
| `status` | The reply's status; null for a request |
| `payload_hex` | The payload |
| `frame_hex` | The whole frame. Requests are as on the Unix socket, not escaped. |
| `valid` | False for a frame a parser must refuse |

An encoder given the fields of a valid entry must produce `frame_hex`. A
parser given `frame_hex` must accept the valid entries and return their
fields, and refuse the two that are not valid: `hello_reply_bad_xor`, whose
XOR byte is wrong, and `speak_len_1025`, whose LEN is above the limit. To
test the UART form, escape each valid request as described above and check
that unescaping gives it back.

## The Unix socket

Programs on the Pi reach the daemon at `/run/joshua.sock`, a stream socket,
or wherever `joshuad -s` put it. The `joshua` client takes another path
from the `JOSHUA_SOCK` environment variable.

The frames, commands and statuses are those above, with these differences:

- Requests are not escaped.
- The daemon sends nothing when a client connects, and no HELLO is needed:
  a session that has had none is protocol 2, for ever.
- BYE is answered by the daemon, which then closes the connection. Closing
  the connection without a BYE ends the session as well.
- NODAEMON is never sent.
- No time limits apply to the client. `joshua` itself waits 500 ms for a
  reply, and 1000 ms for SPEAK, PHONEME and PIECE.

## A session on the UART

A client opens a link, sets a speed and a voice, speaks, waits for the end
and closes. Requests are shown as sent, escaped.

The open sequence: 0x15, 400 ms, 0x15, 10 ms, then `joshua link 10` and
0x0A. The link's HELLO reply arrives after the shell's echo:

```
A5 00 00 00 06 02 00 06 1B 10 00 09
```

The library's HELLO (protocol 2, kind 0, version 0.6), SEQ 1, and its
reply:

```
AA 7D 80 7D 81 7D 84 7D 80 7D 82 7D 80 7D 80 7D 86 7D 81
A5 00 01 00 06 02 00 06 1B 10 00 08
```

SELECT engine 0:

```
AA 7D 81 7D 82 7D 81 7D 80 7D 80 7D 82
A5 01 02 00 00 03
```

PARAM speed 160:

```
AA 7D 82 7D 83 7D 82 7D 80 7D 82 A0 A1
A5 02 03 00 00 01
```

VOICE `en+f3`. The XOR byte is 0x7C, which is in the escaped set:

```
AA 7D 88 7D 84 7D 85 7D 80 65 6E 2B 66 33 7D FC
A5 08 04 00 00 0C
```

SPEAK `Hello (world)`. Both brackets are escaped. The reply's ticket is 1:

```
AA 7D 83 7D 85 7D 8D 7D 80 48 65 6C 6C 6F 20 7D A8 77 6F 72 6C 64 7D A9 7D 8A
A5 03 05 00 01 01 06
```

STATUS while it speaks: speaking, 1 slot used, 15 free, engine 0, done
counter 0:

```
AA 7D 86 7D 86 7D 80 7D 80 7D 80
A5 06 06 00 05 01 01 0F 00 00 0A
```

STATUS after the end: idle, 16 free, done counter 1:

```
AA 7D 86 7D 87 7D 80 7D 80 7D 81
A5 06 07 00 05 00 00 10 00 01 15
```

BYE. The link answers and exits:

```
AA 7D 87 7D 88 7D 80 7D 80 7D 8F
A5 07 08 00 00 0F
```

The same SPEAK on the Unix socket, not escaped:

```
AA 03 05 0D 00 48 65 6C 6C 6F 20 28 77 6F 72 6C 64 29 0A
```
