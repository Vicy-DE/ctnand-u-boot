/* SPDX-License-Identifier: GPL-2.0-or-later */
/* BROM probe stub for sun7i: prints "<ID>" marker on UART0 (PB22/PB23), then enters FEL. */
	.arm
	.text
	.globl _start
_start:
	b	_main
	.ascii	"eGON.BT0"
	.word	0x5F0A6C39	/* checksum placeholder */
	.word	0		/* length, patched */
	.fill	0x60 - 0x14, 1, 0
_main:
	ldr	r1, =0x01c20000		/* CCU */
	ldr	r2, [r1, #0x6c]
	orr	r2, r2, #(1 << 16)	/* APB1 gate UART0 */
	str	r2, [r1, #0x6c]
	ldr	r1, =0x01c20800		/* PIO */
	ldr	r2, [r1, #0x2c]		/* PB_CFG2 */
	bic	r2, r2, #0x77000000
	orr	r2, r2, #0x22000000	/* PB22/PB23 = UART0 */
	str	r2, [r1, #0x2c]
	ldr	r1, =0x01c28000		/* UART0 */
	mov	r2, #0x80
	str	r2, [r1, #0x0c]		/* LCR: DLAB */
	mov	r2, #13
	str	r2, [r1, #0x00]		/* DLL: 24 MHz / 16 / 115200 */
	mov	r2, #0
	str	r2, [r1, #0x04]
	mov	r2, #3
	str	r2, [r1, #0x0c]		/* 8N1 */
	mov	r2, #1
	str	r2, [r1, #0x08]		/* FIFO on */
	adr	r3, msg
1:	ldrb	r2, [r3], #1
	cmp	r2, #0
	beq	3f
2:	ldr	r0, [r1, #0x14]
	tst	r0, #0x20
	beq	2b
	str	r2, [r1, #0x00]
	b	1b
3:	ldr	r0, [r1, #0x14]		/* wait until the shifter is empty */
	tst	r0, #0x40
	beq	3b
	mrc	p15, 0, r0, c1, c0, 0
	tst	r0, #(1 << 13)
	moveq	lr, #0x20
	ldrne	lr, =0xffff0020
	bx	lr
	.ltorg
msg:	.ascii	"\r\nBROMSTUB "
id:	.ascii	"ID______________"
	.asciz	"\r\n"
