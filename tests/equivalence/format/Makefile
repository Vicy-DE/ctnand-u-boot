# SPDX-License-Identifier: GPL-2.0-or-later
#
# On-flash page format equivalence test: builds the NFC model with the
# drivers' own code. Run it through ./run.sh (see README.md); this file only
# builds.
#
#   make          = ./run.sh: build, then run every comparison
#   make record   = ./run.sh --record: and keep the results in results/
#   make build    only build the model libraries and the image builder
#   make clean    remove the work directory
#
# Inputs (all read-only; override on the command line or in the
# environment). Everything below DL comes from ./fetch.sh, pinned in
# inputs.lock; out/ctnand comes from ./build.sh.
HERE       := $(abspath .)
REPO       ?= $(abspath ../../..)
DL         ?= $(REPO)/dl
OUT        ?= $(REPO)/out
TEST_WORK  ?= $(REPO)/tests/work
UBOOT_TAR  ?= $(DL)/u-boot-2023.01.tar.bz2
PATCHES    ?= $(REPO)/patches
LOCK       ?= $(REPO)/inputs.lock
LINUX      ?= $(DL)/linux-6.12
BSP        ?= $(DL)/sunxi-nand-v12
CTNAND_OUT ?= $(OUT)/ctnand
CTNAND_DTBO ?= $(DL)/ctnand-dt/ctnand.dtbo
FORMAT_WORK ?= $(TEST_WORK)/equivalence-format
export REPO DL LINUX BSP CTNAND_OUT CTNAND_DTBO FORMAT_WORK

W   := $(FORMAT_WORK)
U   := $(W)/uboot
G   := $(W)/gen
EX  := python3 $(HERE)/tools/extract_c.py
CC  ?= gcc
CFLAGS := -O2 -g -fPIC -w -I$(HERE)/csrc -I$(G)
UHOST  := -DUSE_HOSTCC -include $(U)/include/compiler.h -idirafter $(U)/include

KSRC := $(LINUX)/drivers/mtd/nand/raw
BSRC := $(BSP)/lib/src

# the base series of the ctnand U-Boot, in the order of patches/series
SERIES := $(addprefix $(PATCHES)/,$(shell sed 's/\#.*//' $(PATCHES)/series))
# P14, the SPL fix that item R2 depends on (its control runs without it)
P14    := $(filter $(PATCHES)/%-mtd-rawnand-sunxi_spl-fix-the-seed-period-after-a-re.patch,$(SERIES))

.PHONY: all run record build clean
all: run

run:
	./run.sh

record:
	./run.sh --record

build: $(W)/libctnandsim.so $(W)/libctnandsim-nop14.so $(W)/sunxi-spl-image-builder

# ---- U-Boot 2023.01 (sha256 from inputs.lock) + the base series ----
$(U)/.stamp: $(UBOOT_TAR) $(PATCHES)/series $(SERIES)
	@want=$$(awk '$$3 == "u-boot-2023.01.tar.bz2" { print $$2 }' $(LOCK)); \
	 have=$$(sha256sum $(UBOOT_TAR) | cut -d' ' -f1); \
	 [ "$$want" = "$$have" ] || { echo "U-Boot tarball sha256 mismatch"; exit 1; }
	@[ -n "$(P14)" ] || { echo "P14 (sunxi_spl seed period fix) not found in $(PATCHES)/series"; exit 1; }
	rm -rf $(U) && mkdir -p $(U)
	tar -xjf $(UBOOT_TAR) -C $(U) --strip-components=1
	set -e; for p in $(SERIES); do patch -d $(U) -p1 -s < $$p; done
	touch $@

# ---- code copied verbatim out of the drivers ----
UB_FUNCS := to_sunxi_nand to_sunxi_nfc sunxi_nfc_wait_int sunxi_nfc_wait_cmd_fifo_empty \
	sunxi_nfc_read_buf sunxi_nfc_write_buf sunxi_nfc_read_byte sunxi_nfc_cmd_ctrl \
	sunxi_nfc_randomizer_page_seeds sunxi_nfc_randomizer_ecc512_seeds \
	sunxi_nfc_randomizer_ecc1024_seeds sunxi_nfc_randomizer_step \
	sunxi_nfc_randomizer_state sunxi_nfc_randomizer_config sunxi_nfc_randomizer_enable \
	sunxi_nfc_randomizer_disable sunxi_nfc_randomize_bbm sunxi_nfc_randomizer_write_buf \
	sunxi_nfc_randomizer_read_buf sunxi_nfc_hw_ecc_enable sunxi_nfc_hw_ecc_disable \
	sunxi_nfc_user_data_to_buf sunxi_nfc_hw_ecc_read_chunk sunxi_nfc_hw_ecc_read_extra_oob \
	sunxi_nfc_hw_ecc_read_page sunxi_nfc_hw_ecc_read_subpage sunxi_nand_hw_common_ecc_ctrl_init
UB_BASE  := nand_command_lp nand_check_erased_buf nand_check_erased_ecc_chunk \
	nand_block_bad nand_get_bits_per_cell

LX_FUNCS := to_sunxi_nand to_sunxi_nfc sunxi_nfc_wait_events sunxi_nfc_wait_cmd_fifo_empty \
	sunxi_nfc_dma_op_prepare sunxi_nfc_dma_op_cleanup sunxi_nfc_select_chip \
	sunxi_nfc_read_buf sunxi_nfc_write_buf \
	sunxi_nfc_randomizer_page_seeds sunxi_nfc_randomizer_ecc512_seeds \
	sunxi_nfc_randomizer_ecc1024_seeds sunxi_nfc_randomizer_step \
	sunxi_nfc_randomizer_state sunxi_nfc_randomizer_config sunxi_nfc_randomizer_enable \
	sunxi_nfc_randomizer_disable sunxi_nfc_randomize_bbm sunxi_nfc_randomizer_write_buf \
	sunxi_nfc_randomizer_read_buf sunxi_nfc_hw_ecc_enable sunxi_nfc_hw_ecc_disable \
	sunxi_nfc_user_data_to_buf sunxi_nfc_buf_to_user_data \
	sunxi_nfc_hw_ecc_get_prot_oob_bytes sunxi_nfc_hw_ecc_set_prot_oob_bytes \
	sunxi_nfc_hw_ecc_update_stats sunxi_nfc_hw_ecc_correct sunxi_nfc_hw_ecc_read_chunk \
	sunxi_nfc_hw_ecc_read_extra_oob sunxi_nfc_hw_ecc_read_chunks_dma \
	sunxi_nfc_hw_ecc_write_chunk sunxi_nfc_hw_ecc_write_extra_oob \
	sunxi_nfc_hw_ecc_read_page sunxi_nfc_hw_ecc_read_page_dma \
	sunxi_nfc_hw_ecc_read_subpage sunxi_nfc_hw_ecc_read_subpage_dma \
	sunxi_nfc_hw_ecc_write_page sunxi_nfc_hw_ecc_write_subpage \
	sunxi_nfc_hw_ecc_write_page_dma sunxi_nfc_hw_ecc_read_oob sunxi_nfc_hw_ecc_write_oob \
	sunxi_nand_ooblayout_ecc sunxi_nand_ooblayout_free sunxi_nand_ooblayout_ops \
	sunxi_nand_hw_ecc_ctrl_init
LX_BASE  := nand_bbm_get_next_page nand_block_bad nand_check_erased_buf \
	nand_check_erased_ecc_chunk nand_get_bits_per_cell

$(G)/uboot_defs.h: $(U)/.stamp tools/extract_c.py Makefile
	@mkdir -p $(G)
	{ $(EX) --defines $(U)/drivers/mtd/nand/raw/sunxi_nand.c 'NFC_\w+'; \
	  $(EX) --defines $(U)/include/linux/mtd/rawnand.h \
	    'NAND_CMD_\w+|NAND_NCE|NAND_CLE|NAND_ALE|NAND_CTRL_\w+|NAND_BUSWIDTH_16|NAND_NEED_SCRAMBLING|NAND_ROW_ADDR_3|NAND_NO_SUBPAGE_WRITE|NAND_LARGE_BADBLOCK_POS|NAND_CI_CELLTYPE_\w+'; \
	  $(EX) --defines $(U)/include/linux/mtd/bbm.h 'NAND_BBT_SCANLASTPAGE|NAND_BBT_SCAN2NDPAGE'; \
	  $(EX) $(U)/include/linux/mtd/rawnand.h nand_opcode_8bits; } > $@

$(G)/uboot_funcs.c: $(U)/.stamp tools/extract_c.py Makefile
	@mkdir -p $(G)
	{ $(EX) $(U)/drivers/mtd/nand/raw/nand_base.c $(UB_BASE); \
	  $(EX) $(U)/drivers/mtd/nand/raw/sunxi_nand.c $(UB_FUNCS); } > $@

$(G)/linux_defs.h: tools/extract_c.py Makefile $(KSRC)/sunxi_nand.c
	@mkdir -p $(G)
	{ $(EX) --defines $(KSRC)/sunxi_nand.c 'NFC_\w+'; \
	  $(EX) --defines $(LINUX)/include/linux/mtd/rawnand.h \
	    'NAND_CMD_\w+|NAND_BUSWIDTH_16|NAND_NEED_SCRAMBLING|NAND_NO_SUBPAGE_WRITE|NAND_SUBPAGE_READ|NAND_USES_DMA|NAND_BBM_\w+|NAND_CI_CELLTYPE_\w+'; \
	  $(EX) --defines $(LINUX)/include/linux/mtd/nand.h 'NAND_ECC_MAXIMIZE_STRENGTH'; } > $@

$(G)/linux_funcs.c: tools/extract_c.py Makefile $(KSRC)/sunxi_nand.c $(KSRC)/nand_base.c
	@mkdir -p $(G)
	{ $(EX) $(KSRC)/nand_base.c $(LX_BASE); \
	  $(EX) $(KSRC)/sunxi_nand.c $(LX_FUNCS); } > $@

$(G)/bsp_funcs.c: tools/extract_c.py Makefile $(BSRC)/nfc/nfc_w.c
	@mkdir -p $(G)
	{ $(EX) $(BSRC)/physic/nand_simple_r.c NandStorageInfo random_seed; \
	  $(EX) $(BSRC)/nfc/nfc_r.c pagesize ddr_param dumphex32 dumpreg nfc_repeat_mode_enable \
	    nfc_repeat_mode_disable _wait_cmdfifo_free _wait_cmd_finish _dma_config_start \
	    _reset _check_ecc _disable_ecc _enable_ecc _enter_nand_critical \
	    _exit_nand_critical _set_addr nfc_set_cmd_register NFC_SetRandomSeed \
	    NFC_RandomEnable NFC_RandomDisable NFC_GetStatus NFC_SelectChip NFC_SelectRb \
	    NFC_DeSelectChip NFC_DeSelectRb NFC_CheckRbReady NFC_ChangMode NFC_SetEccMode; \
	  $(EX) $(BSRC)/physic/nand_simple_r.c _add_cmd_list _cal_addr_in_chip _cal_real_chip \
	    _cal_real_rb _read_status _wait_rb_ready _pending_dma_irq_sem _cal_random_seed \
	    _pending_rb_irq_sem; \
	  $(EX) $(BSRC)/nfc/nfc_w.c _wait_twb NFC_Write NFC_Write_1K NFC_Erase \
	    _read_in_page_mode_1K NFC_Read_1K; \
	  $(EX) $(BSRC)/physic/nand_simple_w.c _write_signle_page _write_signle_page_1K \
	    _erase_single_block PHY_SimpleWrite PHY_SimpleWrite_1K PHY_SimpleErase; \
	  $(EX) $(BSRC)/physic/nand_phy.c _read_single_page_1K PHY_SimpleRead_1K; } > $@

# ---- objects; every component keeps only its API symbols global ----
O := $(W)/obj
$(O)/bch.o: $(U)/.stamp
	@mkdir -p $(O)
	$(CC) $(CFLAGS) $(UHOST) -c -o $@ $(U)/lib/bch.c

$(O)/nfcsim.o: csrc/nfcsim.c csrc/nfcsim.h $(U)/.stamp
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -idirafter $(U)/include -c -o $@ csrc/nfcsim.c

$(O)/spl.o: csrc/glue_spl.c csrc/shim_spl/common.h $(U)/.stamp
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -Icsrc/shim_spl -c -o $(O)/sunxi_nand_spl.o $(U)/drivers/mtd/nand/raw/sunxi_nand_spl.c
	$(CC) $(CFLAGS) -c -o $(O)/glue_spl.o csrc/glue_spl.c
	ld -r -o $@ $(O)/sunxi_nand_spl.o $(O)/glue_spl.o
	objcopy --keep-global-symbol=spl_boot --keep-global-symbol=spl_load_raw $@

$(O)/uboot.o: csrc/glue_uboot.c csrc/shim_kernel.h $(G)/uboot_defs.h $(G)/uboot_funcs.c
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -c -o $@ csrc/glue_uboot.c
	objcopy --keep-global-symbol=uboot_init --keep-global-symbol=uboot_read_page \
		--keep-global-symbol=uboot_read_subpage --keep-global-symbol=uboot_block_bad $@

$(O)/linux.o: csrc/glue_linux.c csrc/shim_kernel.h $(G)/linux_defs.h $(G)/linux_funcs.c
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -c -o $@ csrc/glue_linux.c
	objcopy --keep-global-symbol=linux_init --keep-global-symbol=linux_write_page \
		--keep-global-symbol=linux_write_page_raw --keep-global-symbol=linux_read_page \
		--keep-global-symbol=linux_block_bad --keep-global-symbol=linux_ooblayout $@

$(O)/bsp.o: csrc/glue_bsp.c $(G)/bsp_funcs.c
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -I$(BSRC)/include -c -o $@ csrc/glue_bsp.c
	objcopy --keep-global-symbol=bsp_init --keep-global-symbol=bsp_erase \
		--keep-global-symbol=bsp_write --keep-global-symbol=bsp_read_1k \
		--keep-global-symbol=bsp_seed $@

$(O)/brom.o: csrc/glue_brom.c csrc/nfcsim.h
	@mkdir -p $(O)
	$(CC) $(CFLAGS) -c -o $@ csrc/glue_brom.c

$(W)/libctnandsim.so: $(O)/nfcsim.o $(O)/bch.o $(O)/spl.o $(O)/uboot.o $(O)/linux.o $(O)/bsp.o $(O)/brom.o
	$(CC) -shared -o $@ $^ -lz

# the same library with P14 taken out again (control of item R2)
$(O)/spl-nop14.o: $(O)/spl.o $(U)/.stamp
	@mkdir -p $(O) $(W)/nop14
	cp $(U)/drivers/mtd/nand/raw/sunxi_nand_spl.c $(W)/nop14/sunxi_nand_spl.c
	cd $(W)/nop14 && patch -R -s sunxi_nand_spl.c < $(P14)
	$(CC) $(CFLAGS) -Icsrc/shim_spl -c -o $(O)/sunxi_nand_spl-nop14.o $(W)/nop14/sunxi_nand_spl.c
	ld -r -o $@ $(O)/sunxi_nand_spl-nop14.o $(O)/glue_spl.o
	objcopy --keep-global-symbol=spl_boot --keep-global-symbol=spl_load_raw $@

$(W)/libctnandsim-nop14.so: $(O)/nfcsim.o $(O)/bch.o $(O)/spl-nop14.o $(O)/uboot.o $(O)/linux.o $(O)/bsp.o $(O)/brom.o
	$(CC) -shared -o $@ $^ -lz

# the host tool exactly as tools/Makefile builds it (bch.o + the builder)
$(W)/sunxi-spl-image-builder: $(U)/.stamp
	@mkdir -p $(W)/ver
	echo '#define PLAIN_VERSION "2023.01"' > $(W)/ver/version.h
	$(CC) -O2 $(UHOST) -I$(W)/ver -o $@ $(U)/tools/sunxi-spl-image-builder.c $(U)/lib/bch.c

clean:
	rm -rf $(W)
