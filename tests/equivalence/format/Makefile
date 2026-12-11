# SPDX-License-Identifier: GPL-2.0-or-later
#
# On-flash page format equivalence tests (see README.md).
#
#   make          build the model and run every comparison (= make run)
#   make build    only build work/libctnandsim.so and the image builder
#   make clean    remove work/
#
# Inputs (all read-only; override on the command line):
HERE       := $(abspath .)
REPO       ?= $(abspath ../../..)
HANDOFF    ?= $(abspath $(REPO)/../..)
UBOOT_TAR  ?= $(REPO)/dl/u-boot-2023.01.tar.bz2
PATCHES    ?= $(REPO)/patches
LOCK       ?= $(REPO)/inputs.lock
LINUX      ?= $(HANDOFF)/kernel/linux-6.12
BSP        ?= $(HANDOFF)/repo/drivers/sunxi-nand-v12
CTNAND_OUT ?= $(REPO)/out/ctnand
PROVEN_SPL ?= $(HANDOFF)/scratch/uboot-split/spl-hwinit-nand-2023.bin
CTNAND_DTBO ?= $(REPO)/dl/ctnand-dt/ctnand.dtbo
export UBOOT_TAR PATCHES LINUX BSP CTNAND_OUT PROVEN_SPL CTNAND_DTBO REPO

W   := $(HERE)/work
U   := $(W)/uboot
G   := $(W)/gen
EX  := python3 $(HERE)/tools/extract_c.py
CC  ?= gcc
CFLAGS := -O2 -g -fPIC -w -I$(HERE)/csrc -I$(G)
UHOST  := -DUSE_HOSTCC -include $(U)/include/compiler.h -idirafter $(U)/include

KSRC := $(LINUX)/drivers/mtd/nand/raw
BSRC := $(BSP)/lib/src

.PHONY: all run build clean
all: run

run: build
	python3 $(HERE)/py/run_tests.py

build: $(W)/libctnandsim.so $(W)/libctnandsim-splfix.so $(W)/sunxi-spl-image-builder

# ---- pristine U-Boot 2023.01 (sha256 from inputs.lock) + P13 ----
$(U)/.stamp: $(UBOOT_TAR) $(PATCHES)/0010-tools-sunxi-spl-image-builder-make-the-boot0-filler-.patch
	@want=$$(awk '$$3 == "u-boot-2023.01.tar.bz2" { print $$2 }' $(LOCK)); \
	 have=$$(sha256sum $(UBOOT_TAR) | cut -d' ' -f1); \
	 [ "$$want" = "$$have" ] || { echo "U-Boot tarball sha256 mismatch"; exit 1; }
	rm -rf $(U) && mkdir -p $(U)
	tar -xjf $(UBOOT_TAR) -C $(U) --strip-components=1
	cd $(U) && patch -p1 -s < $(PATCHES)/0010-tools-sunxi-spl-image-builder-make-the-boot0-filler-.patch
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

$(G)/linux_defs.h: tools/extract_c.py Makefile
	@mkdir -p $(G)
	{ $(EX) --defines $(KSRC)/sunxi_nand.c 'NFC_\w+'; \
	  $(EX) --defines $(LINUX)/include/linux/mtd/rawnand.h \
	    'NAND_CMD_\w+|NAND_BUSWIDTH_16|NAND_NEED_SCRAMBLING|NAND_NO_SUBPAGE_WRITE|NAND_SUBPAGE_READ|NAND_USES_DMA|NAND_BBM_\w+|NAND_CI_CELLTYPE_\w+'; \
	  $(EX) --defines $(LINUX)/include/linux/mtd/nand.h 'NAND_ECC_MAXIMIZE_STRENGTH'; } > $@

$(G)/linux_funcs.c: tools/extract_c.py Makefile
	@mkdir -p $(G)
	{ $(EX) $(KSRC)/nand_base.c $(LX_BASE); \
	  $(EX) $(KSRC)/sunxi_nand.c $(LX_FUNCS); } > $@

$(G)/bsp_funcs.c: tools/extract_c.py Makefile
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

# the same library with the candidate SPL fix of fix/ (item R2-fix only)
SPLFIX := fix/0001-mtd-rawnand-sunxi_nand_spl-keep-the-seed-period-after-a-read-error.patch
$(O)/spl-fix.o: csrc/glue_spl.c csrc/shim_spl/common.h $(U)/.stamp $(SPLFIX)
	@mkdir -p $(O) $(W)/splfix/drivers/mtd/nand/raw
	cp $(U)/drivers/mtd/nand/raw/sunxi_nand_spl.c $(W)/splfix/drivers/mtd/nand/raw/
	cd $(W)/splfix && patch -p1 -s < $(HERE)/$(SPLFIX)
	$(CC) $(CFLAGS) -Icsrc/shim_spl -c -o $(O)/sunxi_nand_spl-fix.o $(W)/splfix/drivers/mtd/nand/raw/sunxi_nand_spl.c
	ld -r -o $@ $(O)/sunxi_nand_spl-fix.o $(O)/glue_spl.o
	objcopy --keep-global-symbol=spl_boot --keep-global-symbol=spl_load_raw $@

$(W)/libctnandsim-splfix.so: $(O)/nfcsim.o $(O)/bch.o $(O)/spl-fix.o $(O)/uboot.o $(O)/linux.o $(O)/bsp.o $(O)/brom.o
	$(CC) -shared -o $@ $^ -lz

# the host tool exactly as tools/Makefile builds it (bch.o + the builder)
$(W)/sunxi-spl-image-builder: $(U)/.stamp
	@mkdir -p $(W)/ver
	echo '#define PLAIN_VERSION "2023.01"' > $(W)/ver/version.h
	$(CC) -O2 $(UHOST) -I$(W)/ver -o $@ $(U)/tools/sunxi-spl-image-builder.c $(U)/lib/bch.c

clean:
	rm -rf $(W)
