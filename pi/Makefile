# SPDX-License-Identifier: GPL-3.0-or-later
CC ?= cc
VERSION ?= 0.6.1
VERSION_MAJOR = $(word 1,$(subst ., ,$(VERSION)))
VERSION_MINOR = $(word 2,$(subst ., ,$(VERSION)))
# JOSHUA_HOST selects the audio_file backend; other builds use audio_alsa.
CFLAGS = -std=c11 -Wall -Wextra -Werror -pthread -I../protocol -Isrc -DJOSHUA_TEST -DJOSHUA_HOST \
         -DJOSHUA_VERSION_MAJOR=$(VERSION_MAJOR) -DJOSHUA_VERSION_MINOR=$(VERSION_MINOR) \
         '-DJOSHUA_VERSION="$(VERSION)"'
OUT = ../build/pi-host

# Library sources shared by all host programs; later tasks append here.
SRCS = src/frame.c

# Daemon sources beyond SRCS.
DAEMON_SRCS = src/joshuad.c src/server.c src/session.c src/queue.c src/config.c \
              src/engines.c src/engine_test.c src/audio.c src/audio_file.c \
              src/synth.c src/resample.c src/engine_espeak.c src/engine_sp0256.c src/sp0256_voices.c \
              src/sp0256_exact.c src/engine_tms5220.c src/roms.c src/tms7000.c src/cts256a.c \
              src/currah.c src/times.c src/engine_pico.c src/vocab.c src/vocabs.c

# eSpeak NG, built by scripts/fetch-espeak.sh.
ESPEAK_SRC = third_party/espeak-ng-1.52.0
ESPEAK_BUILD = third_party/espeak-ng-build
ESPEAK_LIBS = $(ESPEAK_BUILD)/src/libespeak-ng/libespeak-ng.a $(ESPEAK_BUILD)/src/ucd-tools/libucd.a

# SVOX Pico, unpacked by scripts/fetch-pico.sh and compiled here with its own flags.
PICO_SRC = third_party/svox-pico-422a3bb/lib
PICO_C = $(wildcard $(PICO_SRC)/*.c)
PICO_CFLAGS = -O2 -w -I$(PICO_SRC)
PICO_LIB = $(OUT)/pico/libsvoxpico.a
REL_PICO_LIB = $(REL_OUT)/pico/libsvoxpico.a

# Host test programs: name -> tests/<name>.c
TESTS = frame_vectors

OBJS = $(patsubst src/%.c,$(OUT)/%.o,$(SRCS))
DAEMON_OBJS = $(patsubst src/%.c,$(OUT)/%.o,$(DAEMON_SRCS))

# Client sources beyond SRCS; no engines, ALSA or eSpeak.
CLIENT_SRCS = client/joshua.c client/oneshot.c client/link.c client/vocab_cmd.c src/config.c src/roms.c src/vocab.c

.PHONY: host joshuad joshua alsa_check $(TESTS)
host: $(addprefix $(OUT)/,$(TESTS)) $(OUT)/joshuad $(OUT)/joshua $(OUT)/sp0256_dump $(OUT)/spvoice_dump $(OUT)/tms5220_dump $(OUT)/tms7000_run $(OUT)/cts_dump \
      $(OUT)/currah_dump $(OUT)/vocab_dump $(OUT)/jspi $(OUT)/recv_spi_dev.o

$(TESTS): %: $(OUT)/%
joshuad: $(OUT)/joshuad
# Compiles the ALSA backend against the system alsa-lib headers; no link.
alsa_check: $(OUT)/audio_alsa.o

$(OUT)/%.o: src/%.c $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

# These carry VERSION: rebuilt when the Makefile changes.
$(OUT)/joshuad.o $(OUT)/server.o $(OUT)/joshua: Makefile

$(OUT)/engine_espeak.o: CFLAGS += -isystem $(ESPEAK_SRC)/src/include

$(ESPEAK_LIBS):
	@echo "eSpeak NG is not built: run pi/scripts/fetch-espeak.sh" >&2; exit 1

$(PICO_SRC)/picoapi.h:
	@echo "SVOX Pico is not fetched: run pi/scripts/fetch-pico.sh" >&2; exit 1

$(OUT)/engine_pico.o: CFLAGS += -isystem $(PICO_SRC)
$(OUT)/engine_pico.o: $(PICO_SRC)/picoapi.h

$(OUT)/pico/%.o: $(PICO_SRC)/%.c $(PICO_SRC)/picoapi.h
	mkdir -p $(OUT)/pico
	$(CC) $(PICO_CFLAGS) -c $< -o $@

$(PICO_LIB): $(patsubst $(PICO_SRC)/%.c,$(OUT)/pico/%.o,$(PICO_C))
	rm -f $@
	$(AR) rcs $@ $^

$(OUT)/joshuad: $(DAEMON_OBJS) $(OBJS) $(ESPEAK_LIBS) $(PICO_LIB)
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) $(DAEMON_OBJS) $(OBJS) $(ESPEAK_LIBS) $(PICO_LIB) -lm -o $@

joshua: $(OUT)/joshua

$(OUT)/joshua: $(CLIENT_SRCS) $(OBJS) $(wildcard client/*.h) $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -Iclient $(CLIENT_SRCS) $(OBJS) -o $@

# Release build: no JOSHUA_TEST or JOSHUA_HOST, ALSA backend, eSpeak NG static.
# Run inside the ARM container by scripts/build-release.sh.
REL_OUT ?= ../build/pi-release
REL_CFLAGS = -std=c11 -O2 -Wall -Wextra -Werror -pthread -I../protocol -Isrc \
             -DJOSHUA_VERSION_MAJOR=$(VERSION_MAJOR) -DJOSHUA_VERSION_MINOR=$(VERSION_MINOR) \
             '-DJOSHUA_VERSION="$(VERSION)"'
REL_DAEMON_OBJS = $(patsubst src/%.c,$(REL_OUT)/%.o,$(filter-out src/engine_test.c src/audio_file.c,$(DAEMON_SRCS)) src/audio_alsa.c)
REL_OBJS = $(patsubst src/%.c,$(REL_OUT)/%.o,$(SRCS))

.PHONY: release
release: $(REL_OUT)/joshuad $(REL_OUT)/joshua $(REL_OUT)/JSPI

# JSPI: static, no threads, no test options.
REL_JSPI_SRCS = $(filter-out recv/spi_model.c,$(wildcard recv/*.c))

$(REL_OUT)/%.o: src/%.c $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(REL_OUT)
	$(CC) $(REL_CFLAGS) -c $< -o $@

# These carry VERSION: rebuilt when the Makefile changes.
$(REL_OUT)/joshuad.o $(REL_OUT)/server.o $(REL_OUT)/joshua: Makefile

$(REL_OUT)/engine_espeak.o: REL_CFLAGS += -isystem $(ESPEAK_SRC)/src/include
$(REL_OUT)/engine_pico.o: REL_CFLAGS += -isystem $(PICO_SRC)
$(REL_OUT)/engine_pico.o: $(PICO_SRC)/picoapi.h

$(REL_OUT)/pico/%.o: $(PICO_SRC)/%.c $(PICO_SRC)/picoapi.h
	mkdir -p $(REL_OUT)/pico
	$(CC) $(PICO_CFLAGS) -c $< -o $@

$(REL_PICO_LIB): $(patsubst $(PICO_SRC)/%.c,$(REL_OUT)/pico/%.o,$(PICO_C))
	rm -f $@
	$(AR) rcs $@ $^

$(REL_OUT)/joshuad: $(REL_DAEMON_OBJS) $(REL_OBJS) $(ESPEAK_LIBS) $(REL_PICO_LIB)
	$(CC) $(REL_CFLAGS) $(REL_DAEMON_OBJS) $(REL_OBJS) $(ESPEAK_LIBS) $(REL_PICO_LIB) -lasound -lm -o $@

$(REL_OUT)/joshua: $(CLIENT_SRCS) $(REL_OBJS) $(wildcard client/*.h) $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(REL_OUT)
	$(CC) $(REL_CFLAGS) -Iclient $(CLIENT_SRCS) $(REL_OBJS) -o $@

$(REL_OUT)/JSPI: $(REL_JSPI_SRCS) $(wildcard recv/*.h) ../protocol/jspi_proto.h
	mkdir -p $(REL_OUT)
	$(CC) -std=c11 -Os -ffunction-sections -fdata-sections -Wl,--gc-sections -Wall -Wextra -Werror -static -I../protocol -Irecv $(REL_JSPI_SRCS) -o $@

# JSPI receiver; the host build runs over the slave model in recv/spi_model.c.
JSPI_SRCS = recv/jspi.c recv/recv.c recv/link.c recv/crc16.c

$(OUT)/jspi: $(JSPI_SRCS) recv/spi_model.c $(wildcard recv/*.h) ../protocol/jspi_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -Irecv $(JSPI_SRCS) recv/spi_model.c -o $@

# Compiles the spidev backend against the system kernel headers; no link.
$(OUT)/recv_spi_dev.o: recv/spi_dev.c recv/spi.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -Irecv -c $< -o $@

SP_VOICE_OBJS = $(OUT)/engine_sp0256.o $(OUT)/sp0256_voices.o $(OUT)/sp0256_exact.o $(OUT)/roms.o \
                $(OUT)/cts256a.o $(OUT)/tms7000.o $(OUT)/currah.o

$(OUT)/sp0256_dump: tests/sp0256_dump.c $(SP_VOICE_OBJS) $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/sp0256_dump.c $(SP_VOICE_OBJS) -lm -o $@

$(OUT)/spvoice_dump: tests/spvoice_dump.c $(SP_VOICE_OBJS) $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/spvoice_dump.c $(SP_VOICE_OBJS) -lm -o $@

$(OUT)/cts_dump: tests/cts_dump.c $(OUT)/cts256a.o $(OUT)/tms7000.o $(wildcard src/*.h)
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/cts_dump.c $(OUT)/cts256a.o $(OUT)/tms7000.o -o $@

$(OUT)/currah_dump: tests/currah_dump.c $(OUT)/currah.o $(OUT)/sp0256_exact.o $(OUT)/roms.o $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/currah_dump.c $(OUT)/currah.o $(OUT)/sp0256_exact.o $(OUT)/roms.o -o $@

$(OUT)/tms5220_dump: tests/tms5220_dump.c $(OUT)/engine_tms5220.o $(OUT)/vocabs.o $(OUT)/vocab.o $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/tms5220_dump.c $(OUT)/engine_tms5220.o $(OUT)/vocabs.o $(OUT)/vocab.o -lm -o $@

$(OUT)/vocab_dump: tests/vocab_dump.c $(OUT)/vocab.o $(wildcard src/*.h)
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/vocab_dump.c $(OUT)/vocab.o -o $@

$(OUT)/tms7000_run: tests/tms7000_run.c $(OUT)/tms7000.o $(wildcard src/*.h)
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) tests/tms7000_run.c $(OUT)/tms7000.o -o $@

$(OUT)/%: tests/%.c $(OBJS) $(wildcard src/*.h) ../protocol/joshua_proto.h
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) $< $(OBJS) -o $@
