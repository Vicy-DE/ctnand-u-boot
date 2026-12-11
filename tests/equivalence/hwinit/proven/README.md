<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
# The proven U-Boot as source

The U-Boot that boots boards #2 to #4 from NAND ("ct4") is U-Boot v2023.01
with one configuration and three changed files. `../run.sh` rebuilds it from
the pinned release tarball and these two files:

| File | Content |
|---|---|
| `ct4.config` | its `.config`, unchanged; a derivative of U-Boot's Kconfig output (GPL-2.0+), kept byte for byte, so without a licence line of its own |
| `ct4-sources.patch` | its three changes against v2023.01: a build-host stub for pylibfdt, the `nand_block_checkbad()` bypass, the NAND controller node of the board's device tree |

They are test inputs. Neither is part of the ctnand patch series, and the
`nand_block_checkbad()` bypass in particular is what P4 of the series
replaces. With the archive of the binaries that ran (`PROVEN_DIR`),
`../run.sh` checks that both files are exactly the configuration and the
changed sources of the archived build tree.
