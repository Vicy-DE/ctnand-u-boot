# SPDX-License-Identifier: GPL-2.0-or-later
# stub.bin for probe.py; boot0-decode for raw dumps (U=<U-Boot 2023.01 tree>)
CROSS ?= arm-linux-gnueabihf-
U ?= ../../work/equivalence-format/uboot

stub.bin: stub.S
	$(CROSS)as -march=armv7-a -o stub.o $<
	$(CROSS)ld -Ttext 0 -o stub.elf stub.o
	$(CROSS)objcopy -O binary stub.elf $@

boot0-decode: boot0-decode.c
	$(CC) -O2 -DUSE_HOSTCC -include $(U)/include/compiler.h -idirafter $(U)/include -o $@ $< $(U)/lib/bch.c

clean:
	rm -f stub.o stub.elf stub.bin boot0-decode
	rm -rf work
