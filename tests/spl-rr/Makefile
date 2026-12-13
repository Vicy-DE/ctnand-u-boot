# SPDX-License-Identifier: GPL-2.0-or-later
#
# tests/spl-rr: the SPL's NAND boot with the chip at a read-retry level (P17)
# and without a dead end (P18). Run it through ./run.sh (README.md); this file
# only builds.
#
#   make build    the two test programs
#   make clean    remove the work directory
#
# Inputs (read-only): the U-Boot tarball, patches/, P6 and P17 from dl/
# (./fetch.sh, pinned in inputs.lock), the .config of out/ctnand-rr-bc
# (./build.sh), and the NFC model and extract_c.py of tests/equivalence/format.
HERE       := $(abspath .)
REPO       ?= $(abspath ../..)
DL         ?= $(REPO)/dl
OUT        ?= $(REPO)/out
TEST_WORK  ?= $(REPO)/tests/work
UBOOT_TAR  ?= $(DL)/u-boot-2023.01.tar.bz2
PATCHES    ?= $(REPO)/patches
LOCK       ?= $(REPO)/inputs.lock
P6         ?= $(DL)/ctnand-readretry/P6-hynix-h27ucg8t2atr-read-retry.patch
P17        ?= $(DL)/ctnand-readretry/P17-spl-hynix-h27ucg8t2atr-read-retry.patch
CONFIG     ?= $(OUT)/ctnand-rr-bc/.config
SPLRR_WORK ?= $(TEST_WORK)/spl-rr
FORMAT     := $(REPO)/tests/equivalence/format

W   := $(SPLRR_WORK)
U   := $(W)/uboot
G   := $(W)/gen
O   := $(W)/obj
EX  := python3 $(FORMAT)/tools/extract_c.py
CC  ?= gcc
RAW := $(U)/drivers/mtd/nand/raw
# the U-Boot sources: as the cross build compiles them, warnings are the
# business of tests/check-warnings.py
UFLAGS := -O2 -g -w -DCONFIG_SPL_BUILD -I$(HERE)/csrc/shim -I$(FORMAT)/csrc \
	  -include $(U)/include/linux/kconfig.h
TFLAGS := -O2 -g -Wall -DCONFIG_SPL_BUILD -I$(HERE)/csrc -I$(FORMAT)/csrc -I$(G) \
	  -include $(U)/include/linux/kconfig.h
UHOST  := -DUSE_HOSTCC -include $(U)/include/compiler.h -idirafter $(U)/include

SERIES := $(addprefix $(PATCHES)/,$(shell sed 's/\#.*//' $(PATCHES)/series))

.PHONY: build clean
build: $(W)/test_spl_rr $(W)/test_spl_rr-norr

# ---- U-Boot 2023.01 + the base series + P6 + P17 (hashes of inputs.lock) ----
$(U)/.stamp: $(UBOOT_TAR) $(PATCHES)/series $(SERIES) $(P6) $(P17)
	@for f in u-boot-2023.01.tar.bz2:$(UBOOT_TAR) ctnand-readretry/P6-hynix-h27ucg8t2atr-read-retry.patch:$(P6) \
	          ctnand-readretry/P17-spl-hynix-h27ucg8t2atr-read-retry.patch:$(P17); do \
		want=$$(awk -v f="$${f%%:*}" '$$3 == f { print $$2 }' $(LOCK)); \
		have=$$(sha256sum "$${f#*:}" | cut -d' ' -f1); \
		[ -n "$$want" ] && [ "$$want" = "$$have" ] || { echo "sha256 mismatch (inputs.lock): $${f#*:}"; exit 1; }; \
	done
	rm -rf $(U) && mkdir -p $(U)
	tar -xjf $(UBOOT_TAR) -C $(U) --strip-components=1
	set -e; for p in $(SERIES) $(P6) $(P17); do patch -d $(U) -p1 -s < $$p; done
	touch $@

# ---- the configuration of the shipped build, as autoconf.h ----
# P17 on (as built) and off (the control)
$(G)/rr/generated/autoconf.h $(G)/norr/generated/autoconf.h: $(CONFIG) Makefile
	@mkdir -p $(G)/rr/generated $(G)/norr/generated
	sed -n -e 's/^\(CONFIG_[A-Za-z0-9_]*\)=y$$/#define \1 1/p' \
	       -e 's/^\(CONFIG_[A-Za-z0-9_]*\)=\(.*\)$$/#define \1 \2/p' $(CONFIG) \
		> $(G)/rr/generated/autoconf.h
	grep -q '^#define CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY 1$$' $(G)/rr/generated/autoconf.h
	grep -q '^#define CONFIG_SPL_SUNXI_NAND_RESCUE 1$$' $(G)/rr/generated/autoconf.h
	grep -v '^#define CONFIG_SPL_NAND_HYNIX_H27UCG8T2ATR_READ_RETRY ' \
		$(G)/rr/generated/autoconf.h > $(G)/norr/generated/autoconf.h

# ---- code copied verbatim out of the patched tree ----
# spl_nand.c defines spl_nand_load_image() twice, the first one for
# SPL_NAND_RAW_ONLY (not set): that branch is blanked out (line numbers
# kept), and the #line directives name the real file
$(G)/spl_nand_x.c: $(U)/.stamp $(FORMAT)/tools/extract_c.py Makefile
	@mkdir -p $(G)
	python3 -c 'import sys, re; s = open(sys.argv[1]).read(); \
		a = s.index("#if defined(CONFIG_SPL_NAND_RAW_ONLY)"); b = s.index("\n#else\n", a); \
		sys.stdout.write(s[:a] + re.sub(r"[^\n]", "", s[a:b]) + s[b:])' \
		$(U)/common/spl/spl_nand.c > $(G)/spl_nand-noraw.c
	$(EX) $(G)/spl_nand-noraw.c spl_nand_get_uboot_raw_page spl_nand_load_copy \
		spl_nand_load_image | sed 's|$(G)/spl_nand-noraw.c|$(U)/common/spl/spl_nand.c|' > $@
$(G)/board_x.c: $(U)/.stamp $(FORMAT)/tools/extract_c.py Makefile
	@mkdir -p $(G)
	$(EX) $(U)/arch/arm/mach-sunxi/board.c spl_nand_load_failed > $@
$(G)/board_defs.h: $(U)/.stamp $(FORMAT)/tools/extract_c.py Makefile
	@mkdir -p $(G)
	$(EX) --defines $(U)/arch/arm/mach-sunxi/board.c 'NAND_RESCUE_\w+' > $@

# ---- objects ----
$(O)/nfcsim.o: $(FORMAT)/csrc/nfcsim.c $(FORMAT)/csrc/nfcsim.h $(U)/.stamp
	@mkdir -p $(O)
	$(CC) -O2 -g -w -idirafter $(U)/include -c -o $@ $(FORMAT)/csrc/nfcsim.c
$(O)/bch.o: $(U)/.stamp
	@mkdir -p $(O)
	$(CC) -O2 -g -w $(UHOST) -c -o $@ $(U)/lib/bch.c
$(O)/hynix_rr.o: $(U)/.stamp
	@mkdir -p $(O)
	$(CC) -O2 -g -w -c -o $@ $(RAW)/hynix_rr.c
$(O)/spl-%.o: $(U)/.stamp $(G)/%/generated/autoconf.h $(wildcard csrc/shim/*.h csrc/shim/*/*.h)
	@mkdir -p $(O)
	$(CC) $(UFLAGS) -I$(G)/$* -c -o $@ $(RAW)/sunxi_nand_spl.c
$(O)/test-rr.o: csrc/test_spl_rr.c $(G)/spl_nand_x.c $(G)/board_x.c $(G)/board_defs.h $(G)/rr/generated/autoconf.h
	@mkdir -p $(O)
	$(CC) $(TFLAGS) -I$(G)/rr -c -o $@ csrc/test_spl_rr.c
$(O)/test-norr.o: csrc/test_spl_rr.c $(G)/spl_nand_x.c $(G)/board_x.c $(G)/board_defs.h $(G)/norr/generated/autoconf.h
	@mkdir -p $(O)
	$(CC) $(TFLAGS) -DSPLRR_CONTROL -I$(G)/norr -c -o $@ csrc/test_spl_rr.c

$(W)/test_spl_rr: $(O)/test-rr.o $(O)/spl-rr.o $(O)/hynix_rr.o $(O)/nfcsim.o $(O)/bch.o
	$(CC) -o $@ $^ -lz
$(W)/test_spl_rr-norr: $(O)/test-norr.o $(O)/spl-norr.o $(O)/nfcsim.o $(O)/bch.o
	$(CC) -o $@ $^ -lz

clean:
	rm -rf $(W)
