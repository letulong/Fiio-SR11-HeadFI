# Makefile for naa-sr11d (FiiO SR11 NAA Daemon)
# Target: Ingenic X2000 MIPS32r2 Little-Endian (mipsel)

ZIG ?= $(shell command -v zig 2>/dev/null || echo $(HOME)/.zig/zig)
ifeq ($(origin CC),default)
  CC := $(ZIG) cc
endif
TARGET ?= mipsel-linux-musl
CFLAGS ?= -target $(TARGET) -mcpu=mips32r2 -static -O2 -s -Wall -Wextra -fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wformat -Wformat-security -I.
LDFLAGS ?= -lpthread

SRCS = main.c naa_discovery.c naa_control.c
BIN = naa-sr11d

# Z6: the pacing port stays compiled OUT by default (golden immediate-trigger
# semantics). `make PACING=1 [host]` builds the paced variant for the Z12
# cross-gdb work — do NOT ship a paced build until the segfault is rooted and
# a burst test validates it.
PACING ?= 0
ifeq ($(PACING),1)
  PACING_CFLAGS := -DZS_FLOW_PACING
endif

all: $(BIN)

$(BIN): $(SRCS)
	$(CC) $(CFLAGS) $(PACING_CFLAGS) -o $@ $(SRCS) $(LDFLAGS)

host:
	cc -O2 -Wall -Wextra -fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wformat -Wformat-security $(PACING_CFLAGS) -I. -o $(BIN)-host$(if $(filter 1,$(PACING)),-paced) $(SRCS) -lpthread

clean:
	rm -f $(BIN) $(BIN)-host $(BIN)-host-paced *.o

.PHONY: all host clean
