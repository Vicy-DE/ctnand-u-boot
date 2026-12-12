// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * QEMU TCG plugin for tests/qemu-leds: logs every guest store to the PIO
 * port H registers of the A20 (0x01c208fc..0x01c2091f), which QEMU's A10
 * does not emulate, so that the LED stage writes of the debug build can be
 * checked. Output (qemu -d plugin): "PIOH store 0x<addr> = 0x<value>".
 * U-Boot maps memory 1:1, so the virtual address is the physical one.
 */
#include <stdio.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

static void mem_cb(unsigned int vcpu, qemu_plugin_meminfo_t info,
		   uint64_t vaddr, void *udata)
{
	char buf[96];
	qemu_plugin_mem_value v;

	if (vaddr < 0x01c208fc || vaddr >= 0x01c20920 ||
	    !qemu_plugin_mem_is_store(info))
		return;
	v = qemu_plugin_mem_get_value(info);
	snprintf(buf, sizeof(buf), "PIOH store 0x%08llx = 0x%08x\n",
		 (unsigned long long)vaddr, (unsigned int)v.data.u32);
	qemu_plugin_outs(buf);
}

static void tb_trans(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
	size_t i, n = qemu_plugin_tb_n_insns(tb);

	for (i = 0; i < n; i++)
		qemu_plugin_register_vcpu_mem_cb(qemu_plugin_tb_get_insn(tb, i),
						 mem_cb, QEMU_PLUGIN_CB_NO_REGS,
						 QEMU_PLUGIN_MEM_W, NULL);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
					   const qemu_info_t *info,
					   int argc, char **argv)
{
	qemu_plugin_register_vcpu_tb_trans_cb(id, tb_trans);
	return 0;
}
