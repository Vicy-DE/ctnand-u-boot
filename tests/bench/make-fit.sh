#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# FIT image in the slot format that U-Boot's ctnand_slot_boot expects, for
# bench test T6 (from RAM over FEL) and as the reference for ctnand-slot-sync:
# kernel (zImage, load/entry 0x42000000), ramdisk, DTB with ctnand.dtbo merged
# and /chosen/bootargs set; sha256 for each; data embedded (no mkimage -E),
# so that the FDT header's totalsize is the image size.
#
# usage: make-fit.sh VMLINUZ INITRD DTB DTBO "BOOTARGS" OUT.itb [MKIMAGE]
set -euo pipefail
[ $# -ge 6 ] || { sed -n 3,10p "$0"; exit 2; }
vmlinuz=$1 initrd=$2 dtb=$3 dtbo=$4 bootargs=$5 out=$6 mkimage=${7:-mkimage}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp "$vmlinuz" "$tmp/kernel"
cp "$initrd" "$tmp/initrd"
fdtoverlay -i "$dtb" -o "$tmp/merged.dtb" "$dtbo"
fdtput -t s "$tmp/merged.dtb" /chosen bootargs "$bootargs"
cat > "$tmp/slot.its" <<'ITS'
/dts-v1/;
/ {
	description = "ctnand FIT slot";
	#address-cells = <1>;
	images {
		kernel-1 {
			data = /incbin/("kernel");
			type = "kernel"; arch = "arm"; os = "linux"; compression = "none";
			load = <0x42000000>; entry = <0x42000000>;
			hash-1 { algo = "sha256"; };
		};
		ramdisk-1 {
			data = /incbin/("initrd");
			type = "ramdisk"; arch = "arm"; os = "linux"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
		fdt-1 {
			data = /incbin/("merged.dtb");
			type = "flat_dt"; arch = "arm"; compression = "none";
			hash-1 { algo = "sha256"; };
		};
	};
	configurations {
		default = "conf-1";
		conf-1 { kernel = "kernel-1"; ramdisk = "ramdisk-1"; fdt = "fdt-1"; };
	};
};
ITS
(cd "$tmp" && "$mkimage" -f slot.its slot.itb >/dev/null)
size=$(stat -c %s "$tmp/slot.itb")
[ "$size" -le $((40 << 20)) ] || echo "make-fit.sh: WARNING: $size B > 40 MiB (slot is 48 MiB incl. bad blocks)" >&2
cp "$tmp/slot.itb" "$out"
echo "$out: $size bytes"
