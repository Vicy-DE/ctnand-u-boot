# SPDX-License-Identifier: GPL-2.0-or-later
"""Every difference between the proven and the ctnand U-Boot that is
expected, with its origin. A difference that is not listed here, or that
does not have the listed values or status, is reported as UNEXPECTED-DIFF.

Origins: P<n> = patch of patches/series (P6: dl/ctnand-readretry),
ctnand.config / layout = the config fragments that build.sh merges.
"""

# --- .config ---------------------------------------------------------------
# symbol (without CONFIG_): (proven, new, used by, origin, reason)
# value: 'y' / 'n' (is not set) / None (absent: symbol not visible) /
# literal value as in .config / '*' (any value)
CONFIG = {
    # boot command, arguments, autoboot: U-Boot proper only
    'BOOTCOMMAND': ('*', '"run ctnand_bootcmd"', 'proper', 'ctnand.config, P3',
                    'boots through the ctnand environment (UBI/extlinux) instead of the fixed raw "nand read" chain of ct4'),
    'BOOTARGS': ('*', None, 'proper', 'ctnand.config',
                 'kernel command line comes from extlinux "append" / FIT bootargs'),
    'USE_BOOTARGS': ('y', 'n', 'proper', 'ctnand.config', 'see BOOTARGS'),
    'BOOTDELAY': ('2', '1', 'proper', 'ctnand.config', 'headless: shorter autoboot delay'),
    'AUTOBOOT_KEYED': ('n', 'y', 'proper', 'ctnand.config',
                       'only the string "ctnand" stops autoboot (UART noise does not)'),
    'AUTOBOOT_PROMPT': (None, '*', 'proper', 'ctnand.config', 'keyed autoboot'),
    'AUTOBOOT_STOP_STR': (None, '"ctnand"', 'proper', 'ctnand.config', 'keyed autoboot'),
    'AUTOBOOT_DELAY_STR': (None, '""', 'proper', 'ctnand.config', 'keyed autoboot (Kconfig default)'),
    'AUTOBOOT_ENCRYPTION': (None, 'n', 'proper', 'ctnand.config', 'keyed autoboot sub-option, off'),
    'AUTOBOOT_FLUSH_STDIN': (None, 'n', 'proper', 'ctnand.config', 'keyed autoboot sub-option, off'),
    'AUTOBOOT_KEYED_CTRLC': (None, 'n', 'proper', 'ctnand.config', 'Ctrl-C ignored while bootcmd runs'),
    'AUTOBOOT_USE_MENUKEY': ('n', None, 'proper', 'ctnand.config', 'invisible once AUTOBOOT_KEYED is set'),
    'BOOT_RETRY': ('n', 'y', 'proper', 'ctnand.config', 'reset after 120 s at the prompt'),
    'BOOT_RETRY_TIME': (None, '120', 'proper', 'ctnand.config', 'boot retry'),
    'BOOT_RETRY_MIN': (None, '120', 'proper', 'ctnand.config', 'boot retry (default = BOOT_RETRY_TIME)'),
    'RESET_TO_RETRY': (None, 'y', 'proper', 'ctnand.config', 'boot retry resets the board'),
    # commands
    'CMD_MTD': ('y', 'n', 'proper', 'ctnand.config', '"mtd" command replaced by "mtdparts"'),
    'CMD_MTDPARTS': ('n', 'y', 'proper', 'ctnand.config', 'partitions from MTDPARTS_DEFAULT'),
    'CMD_MTDPARTS_SHOW_NET_SIZES': (None, 'n', 'proper', 'ctnand.config', 'CMD_MTDPARTS sub-option, off'),
    'CMD_MTDPARTS_SPREAD': (None, 'n', 'proper', 'ctnand.config', 'CMD_MTDPARTS sub-option, off'),
    'CMD_NANDBCB': (None, 'n', 'proper', 'ctnand.config', 'visible with CMD_MTDPARTS, off'),
    'DFU_NAND': (None, 'n', 'proper', 'ctnand.config', 'visible with CMD_MTDPARTS, off'),
    'FASTBOOT_FLASH_NAND': (None, 'n', 'proper', 'ctnand.config', 'visible with CMD_MTDPARTS, off'),
    'FDT_FIXUP_PARTITIONS': (None, 'n', 'proper', 'ctnand.config', 'visible with CMD_MTDPARTS, off'),
    'CMD_NAND_TRIMFFS': ('y', 'n', 'proper', 'ctnand.config', 'write helper; the design never writes NAND'),
    # environment
    'ENV_IS_IN_FAT': ('y', 'n', 'proper', 'ctnand.config', 'no stored environment (no uboot.env from SD)'),
    'ENV_IS_NOWHERE': ('n', 'y', 'proper', 'ctnand.config', 'no stored environment'),
    'ENV_FAT_DEVICE_AND_PART': ('*', None, 'proper', 'ctnand.config', 'FAT env removed'),
    'ENV_FAT_FILE': ('*', None, 'proper', 'ctnand.config', 'FAT env removed'),
    'ENV_FAT_INTERFACE': ('*', None, 'proper', 'ctnand.config', 'FAT env removed'),
    'SYS_MMC_ENV_DEV': ('0', None, 'proper', 'ctnand.config', 'FAT/MMC env removed'),
    'SYS_MMC_ENV_PART': ('0', None, 'proper', 'ctnand.config', 'FAT/MMC env removed'),
    'ENV_SOURCE_FILE': ('""', '"ctnand"', 'proper', 'P3', 'default environment board/sunxi/ctnand.env'),
    'MTDIDS_DEFAULT': ('""', '"nand0=sunxi-nand.0"', 'proper', 'layout', 'uboot-mtdparts.config'),
    'MTDPARTS_DEFAULT': ('""', '*', 'proper', 'layout', 'uboot-mtdparts.config, all partitions "ro"'),
    # boot of the kernel
    'SYS_BOOTM_LEN': ('0x800000', '0x4000000', 'proper', 'ctnand.config', 'bootm may decompress up to 64 MiB (FIT kernels)'),
    'FIT_VERBOSE': ('n', 'y', 'proper', 'ctnand.config', 'diagnostics'),
    'PXE_STRICT_FDT': (None, 'y', 'proper', 'P10', 'skip extlinux labels with an unusable DTB'),
    'ZSTD': ('n', 'y', 'proper', 'P8', 'UBIFS zstd nodes'),
    'XXHASH': (None, 'y', 'proper', 'P8', 'selected by ZSTD'),
    'NAND_BBT_READONLY': (None, 'y', 'proper', 'P4', 'use the on-flash BBT of Linux, never write it'),
    'MTD_UBI_MIN_IO_PAGES': (None, '2', 'proper', 'P15 / ctnand.config',
                             'UBI minimum I/O unit of two 8192-byte pages (16384 B), as Linux writes the UBI '
                             'through mlcguard with unit_pages=2; the attach is always read-only'),
    'NAND_HYNIX_H27UCG8T2ATR_READ_RETRY': (None, 'y', 'proper', 'P6 (ctnand-rr only)',
                                           'Hynix read-retry in U-Boot proper; its SPL part is P17 (item R1)'),
    # version
    'LOCALVERSION_AUTO': ('y', 'n', 'proper+spl', 'build.sh',
                          'version suffix -ctnand-<input hash> set by build.sh (banner string only)'),
    # SPL NAND loader (P2)
    'SYS_NAND_U_BOOT_OFFS_REDUND': ('0x800000', '0xC00000', 'spl', 'P2 / ctnand.config',
                                    'copy B in block 6; proven: equal to OFFS, which compiles the fallback out'),
    'SPL_LEGACY_IMAGE_CRC_CHECK': ('n', 'y', 'spl', 'P2 / ctnand.config',
                                   'header and data CRC of the uImage are checked; P2 checks per copy'),
    'SPL_RAW_IMAGE_SUPPORT': ('y', 'n', 'spl', 'P2 / ctnand.config',
                              'a copy without uImage header fails (falls back) instead of being started raw'),
    # SPL: no dead end (P18)
    'SPL_NAND_LOAD_RETRY': (None, 'y', 'spl', 'P18 / ctnand.config',
                            'no U-Boot copy loaded: nand_init() (controller and chip reset) and every copy once more'),
    'SPL_SUNXI_NAND_RESCUE': (None, 'y', 'spl', 'P18 / ctnand.config',
                              'then watchdog resets, counted in the AXP209 data buffer, then the boot ROM\'s FEL mode'),
    'SPL_SUNXI_NAND_RESCUE_REG': (None, '0x04', 'spl', 'P18 / ctnand.config',
                                  'the count in AXP209 register 0x04, magic 0xbc in 0x05: the P9 boot counter'),
    'SPL_SUNXI_NAND_RESCUE_RESETS': (None, '3', 'spl', 'P18 / ctnand.config', 'at most 3 resets, then FEL'),
    # SPL memory layout before DRAM
    'SPL_SYS_MALLOC_F_LEN': ('0x2000', '0x400', 'spl', 'ctnand.config',
                             'the pre-DRAM malloc area below gd: nothing allocates before DRAM '
                             '(tests/check-static.py), and 7 KiB of it become room for the SRAM stack (item M2)'),
}

# Header-only #defines in u-boot.cfg (not Kconfig symbols)
DEFINES = {
    'CONFIG_EXTRA_ENV_SETTINGS': ('proper', 'P3', 'default environment: ctnand.env instead of the sunxi distro-boot env'),
}

# --- device tree -------------------------------------------------------------
# (node path, property): (proven, new) as dtc text; None = absent
DTB = {
    ('/soc/nand-controller@1c03000/nand@0', 'nand-ecc-strength'):
        (None, '<0x28>', 'P1', 'BCH 40 bit, as Linux writes the UBI partition; '
         'the value the proven U-Boot took implicitly from nand_ids.c'),
    ('/soc/nand-controller@1c03000/nand@0', 'nand-ecc-step-size'):
        (None, '<0x400>', 'P1', '1024-byte ECC steps, as Linux; the proven implicit value'),
    ('/soc/nand-controller@1c03000/nand@0', 'nand-on-flash-bbt'):
        (None, '', 'P1', "use Linux's bad-block table (with P4 read-only)"),
}

# --- machine code --------------------------------------------------------------
# name: (allowed statuses, origin, reason)
SPL_SYMBOLS = {
    'preloader_console_init': ({'STRINGS'}, 'build.sh',
        'banner string only: "U-Boot SPL 2023.01-ctnand-<id> (<SOURCE_DATE_EPOCH>)" instead of the July build date'),
    'board_init_r': ({'CODE'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK',
        'struct spl_image_info gains dcrc_data/dcrc_length/dcrc (+12 bytes: memset 36->48, frame +16); '
        "the inlined spl_load_image() gains U-Boot's generic data-CRC check (crc32_wd, "
        '"SPL: Image data CRC check failed!"), which P2 skips by clearing dcrc_length after its own check. '
        'Boot order, loader loop, spl_check_board_image, spl_perform_fixups, jump_to_image_no_args: same calls'),
    'spl_parse_image_header': ({'CODE'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n',
        'no "assume raw u-boot.bin" fallback: data without uImage magic returns -EINVAL'),
    'spl_set_header_raw_uboot': ({'ONLY-A'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n', 'raw-image fallback removed'),
    'spl_get_image_pos': ({'ONLY-A'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n', 'only used by the raw-image fallback'),
    '_binman_sym_magic': ({'ONLY-A'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n', 'binman symbols of the raw-image fallback'),
    '_binman_u_boot_any_prop_image_pos': ({'ONLY-A'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n', 'binman symbols of the raw-image fallback'),
    '_binman_u_boot_any_prop_size': ({'ONLY-A'}, 'P2 / SPL_RAW_IMAGE_SUPPORT=n', 'binman symbols of the raw-image fallback'),
    'spl_parse_legacy_header': ({'CODE'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK',
        'header CRC check ("SPL: Image header CRC check failed!") and the data CRC parameters are stored'),
    'image_check_hcrc': ({'ONLY-B'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK', 'uImage header CRC'),
    'crc32': ({'ONLY-B'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK', 'lib/crc32.c'),
    'crc32_no_comp': ({'ONLY-B'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK', 'lib/crc32.c'),
    'crc32_wd': ({'ONLY-B'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK', 'lib/crc32.c'),
    'crc_table': ({'ONLY-B'}, 'P2 / SPL_LEGACY_IMAGE_CRC_CHECK', 'lib/crc32.c table (1 KiB)'),
    'spl_nand_load_image': ({'CODE'}, 'P2, P18',
        'loads copy A (0x800000) through spl_nand_load_copy(); on any error prints '
        '"SPL: U-Boot copy at 0x800000 bad (<err>), trying 0xc00000" and loads copy B (P2). If neither '
        'loads: "SPL: NAND reset, trying again", nand_init() and both copies once more, then '
        'spl_nand_load_failed() (P18)'),
    'spl_nand_load_failed': ({'ONLY-B'}, 'P18 / SPL_SUNXI_NAND_RESCUE',
        'only when no U-Boot copy loads, also after the NAND reset: reads the count in the AXP209 data '
        'buffer (pmic_bus_read/write, registers 0x04/0x05), and below 3 increments it, reads it back and '
        'resets by the watchdog (reset_cpu(), unchanged); otherwise return_to_fel() to the boot ROM\'s FEL '
        'entry 0xffff0020. After DRAM init, on the DRAM stack'),
    'board_init_f_alloc_reserve': ({'CODE'}, 'ctnand.config SPL_SYS_MALLOC_F_LEN',
        'one immediate: the reserve below SPL_STACK is gd + 0x400 instead of gd + 0x2000, so the '
        'pre-DRAM stack starts at 0x7b00 instead of 0x5f00 (item M2); nothing allocates before DRAM'),
    'conf.0': ({'ONLY-A'}, 'P18',
        'the configuration that nand_spl_load_image() keeps in a function static is now nand_conf at file '
        'scope, so that nand_init() can clear it'),
    'nand_conf': ({'ONLY-B'}, 'P18', 'see conf.0: the same 24-byte struct nfc_config, in .bss'),
    'nand_init': ({'CODE'}, 'P18',
        'one store more before the unchanged controller and chip reset: nand_conf.valid = false, so that '
        'the reads after a second nand_init() detect and apply the page format again'),
    'spl_nand_load_copy': ({'ONLY-B'}, 'P2',
        'spl_nand_load_element() (inlined, unchanged) + data CRC check of this copy'),
    'nand_spl_load_image': ({'CODE'}, 'P14, P18',
        'sunxi_nand_spl.c: nand_read_buffer(), which GCC inlines here together with the format '
        'detection, keeps the seed period in a register and restores it when the re-read of an '
        'uncorrectable page fails, and does not retry with a period of 0 (P14); the configuration is the '
        'file-scope nand_conf instead of a function static (P18). The register allocation of the whole '
        'function changes with it; item L1 checks that the source differs only there and in nand_init(). '
        'Runs after DRAM init, on the DRAM stack'),
}

# U-Boot proper, hardware-related files only (see HW_PREFIXES in hwinit.py)
PROPER_HW_SYMBOLS = {
    'env_get_location': ({'CODE'}, 'ctnand.config ENV_IS_NOWHERE',
        'board/sunxi/board.c: returns ENVL_NOWHERE instead of FAT (no stored environment); not hardware init'),
    'ofnode_get_path': ({'ONLY-A'}, 'ctnand.config CMD_MTD=n',
        'drivers/core/ofnode.c: its only caller was do_mtd_list (cmd/mtd.c)'),
}

# U-Boot proper, everything else: informational attribution by source file
PROPER_OTHER_ORIGINS = [
    ('lib/zstd/', 'P8 zstd'), ('lib/xxhash.c', 'P8 zstd (XXHASH)'),
    ('lib/abuf.c', 'P8 zstd (abuf wrapper)'), ('fs/ubifs/', 'P8 / P11a / P11b UBIFS'),
    ('drivers/mtd/ubi/', 'P15 UBI minimum I/O unit / P16 VID header read'),
    ('boot/pxe_utils.c', 'P10 / P12 extlinux'), ('boot/bootretry.c', 'BOOT_RETRY'),
    ('common/autoboot.c', 'AUTOBOOT_KEYED / BOOT_RETRY'), ('common/main.c', 'BOOT_RETRY'),
    ('common/cli_', 'BOOT_RETRY (readline timeout)'), ('cmd/mem.c', 'BOOT_RETRY (readline timeout)'),
    ('cmd/i2c.c', 'BOOT_RETRY (readline timeout)'),
    ('cmd/mtdparts.c', 'CMD_MTDPARTS'), ('cmd/mtd.c', 'CMD_MTD=n'),
    ('cmd/legacy-mtd-utils.c', 'CMD_MTDPARTS'), ('drivers/mtd/mtd_uboot.c', 'MTDIDS/MTDPARTS_DEFAULT'),
    ('cmd/flash.c', 'CMD_MTDPARTS (help text)'), ('drivers/dfu/', 'CMD_MTDPARTS'),
    ('drivers/fastboot/', 'version string / CMD_MTDPARTS'),
    ('env/', 'ENV_IS_NOWHERE, P3'), ('cmd/nvedit.c', 'ENV_IS_NOWHERE'), ('fs/fat/', 'ENV_IS_IN_FAT=n'),
    ('drivers/mmc/mmc.c', 'ENV_IS_IN_FAT=n (mmc_get_env_dev)'),
    ('drivers/mtd/nand/raw/nand_base.c', 'proven ct3 "checkbad returns 0" hack vs P4 + nand-on-flash-bbt'),
    ('drivers/mtd/nand/raw/nand_bbt.c', 'P4 read-only BBT'),
    ('drivers/mtd/nand/raw/nand_util.c', 'CMD_NAND_TRIMFFS=n'), ('cmd/nand.c', 'CMD_NAND_TRIMFFS=n / CMD_MTDPARTS'),
    ('boot/bootm', 'SYS_BOOTM_LEN / FIT_VERBOSE'), ('boot/image', 'FIT_VERBOSE'),
    ('common/fdt_support.c', 'version string'), ('lib/smbios.c', 'version string'),
    ('drivers/usb/gadget/g_dnl.c', 'version string'),
]

# Directories whose code initialises or drives SoC hardware in U-Boot proper
HW_PREFIXES = (
    'arch/arm/mach-sunxi/', 'board/sunxi/', 'arch/arm/cpu/', 'arch/arm/lib/',
    'drivers/power/', 'drivers/clk/', 'drivers/pinctrl/', 'drivers/gpio/',
    'drivers/serial/', 'drivers/i2c/', 'drivers/ram/', 'drivers/timer/',
    'drivers/core/', 'drivers/reset/', 'drivers/phy/allwinner/',
    'drivers/video/sunxi/', 'drivers/mmc/sunxi_mmc.c', 'drivers/net/sun',
    'drivers/net/designware.c', 'drivers/mtd/nand/raw/sunxi_nand.c',
    'common/board_f.c', 'common/board_r.c', 'common/memsize.c', 'common/init/',
)
