/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * boot0-decode RAW OUT [strength]: decode raw pages (8192 + 640 B each) in the
 * boot ROM page format: descramble (seed 0x4a80), BCH over 1 KiB + 4 B,
 * print the corrected bits per page (-74: uncorrectable), write the data.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <linux/bch.h>
static uint16_t lfsr_step(uint16_t s,int n){while(n--) s=((s>>1)|((((s>>0)^(s>>1))&1)<<14))&0x7fff;return s;}
static void scr(uint8_t*d,int n){uint16_t st=lfsr_step(0x4a80,15);for(int i=0;i<n;i++){d[i]^=st;st=lfsr_step(st,8);}}
static uint8_t rev(uint8_t b){uint8_t r=0;for(int i=0;i<8;i++) if(b&(1<<i)) r|=0x80>>i;return r;}
static void swap(uint8_t*d,int n){for(int i=0;i<n;i++)d[i]=rev(d[i]);}
int main(int c,char**v){
 int t=c>3?atoi(v[3]):64, ps=c>4?atoi(v[4]):8192, oob=c>5?atoi(v[5]):640, us=c>6?atoi(v[6]):1024;
 int eb=(t*14+7)/8; if(eb&1)eb++; int steps=us/1024, cs=1024+4+eb;
 struct bch_control*b=init_bch(14,t,0x5803);
 FILE*f=fopen(v[1],"rb"),*o=fopen(v[2],"wb"); uint8_t*pg=malloc(ps+oob); unsigned el[128]; int p=0;
 while(fread(pg,ps+oob,1,f)==1){
  int allff=1; for(int i=0;i<cs;i++) if(pg[i]!=0xff){allff=0;break;}
  if(allff){printf("page %d: erased\n",p++);continue;}
  scr(pg,steps*cs);
  for(int s=0;s<steps;s++){
   uint8_t*d=pg+s*cs; swap(d,cs);
   int n=decode_bch(b,d,1028,d+1028,NULL,NULL,el);
   if(n>0) for(int i=0;i<n;i++){ if(el[i]<1028*8) d[el[i]>>3]^=1<<(el[i]&7);}  
   swap(d,cs);
   printf("page %d step %d: bitflips %d  user %02x %02x %02x %02x\n",p,s,n,d[1024],d[1025],d[1026],d[1027]);
   fwrite(d,1024,1,o);
  } p++;
 } return 0;}
