CC ?= aarch64-linux-gnu-gcc
CFLAGS ?= -O2 -Wall -Wextra

all: mt6895-gps-bridge libmnld_shim.so

mt6895-gps-bridge: mt6895-gps-bridge.c
	$(CC) $(CFLAGS) -o $@ $< -lutil

libmnld_shim.so: mnld_shim.c
	clang --target=aarch64-linux-gnu -O2 -fPIC -shared -nostdlib -ffreestanding -fno-stack-protector -fuse-ld=lld -o $@ $<

clean:
	rm -f mt6895-gps-bridge libmnld_shim.so
