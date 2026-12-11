/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Minimal kernel/U-Boot environment for driver functions that the Makefile
 * copies verbatim out of U-Boot's and Linux' sunxi_nand.c and nand_base.c
 * (tools/extract_c.py). Register accesses go to the NFC model.
 */
#ifndef SHIM_KERNEL_H
#define SHIM_KERNEL_H

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
#include "nfcsim.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int64_t loff_t_shim;
#define loff_t loff_t_shim

#define __iomem
#define unlikely(x)		(x)
#define likely(x)		(x)
#define BIT(x)			(1UL << (x))
#define GENMASK(h, l)		(((~0UL) << (l)) & (~0UL >> (63 - (h))))
#define ARRAY_SIZE(a)		(sizeof(a) / sizeof((a)[0]))
#define DIV_ROUND_UP(n, d)	(((n) + (d) - 1) / (d))
#define ALIGN(x, a)		(((x) + (a) - 1) & ~((a) - 1))
#define min(a, b)		((a) < (b) ? (a) : (b))
#define max(a, b)		((a) > (b) ? (a) : (b))
#define max_t(t, a, b)		((t)(a) > (t)(b) ? (t)(a) : (t)(b))
#define min_t(t, a, b)		((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define container_of(p, t, m)	((t *)((char *)(p) - offsetof(t, m)))
#define readl(a)		emu_readl((uintptr_t)(a))
#define writel(v, a)		emu_writel((v), (uintptr_t)(a))
#define memcpy_fromio(d, s, n)	memcpy((d), (const void *)(s), (n))
#define memcpy_toio(d, s, n)	memcpy((void *)(d), (s), (n))
#define udelay(x)		do { } while (0)
#define ndelay(x)		do { } while (0)
#define cpu_to_le16(x)		(x)
#define dev_err(d, ...)		fprintf(stderr, __VA_ARGS__)
#define pr_err(...)		fprintf(stderr, __VA_ARGS__)
#define WARN_ON(x)		(x)
#define EXPORT_SYMBOL(x)
#define EXPORT_SYMBOL_GPL(x)
#define GFP_KERNEL		0
#define kzalloc(n, f)		calloc(1, (n))
#define kfree(p)		free(p)
#define BITS_PER_BYTE		8
#define BITS_PER_LONG		64
#define ENOTSUPP		524

static inline int hweight8(unsigned int w)
{
	return __builtin_popcount(w & 0xff);
}

static inline int hweight32(unsigned int w)
{
	return __builtin_popcount(w);
}

static inline int hweight_long(unsigned long w)
{
	return __builtin_popcountl(w);
}

static inline int fls(int x)
{
	return x ? 32 - __builtin_clz((unsigned int)x) : 0;
}

#include <stdlib.h>

#endif
