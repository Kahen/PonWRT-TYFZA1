#!/usr/bin/env python3
"""Exercise actual connection diagnostics, including short/nonlinear frames."""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
driver = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap'
monitor = (driver / 'monitor.h').read_text()
assert '.sta_state = rtl_ax_join_state,' in monitor
assert monitor.index('rtl_ax_join_tx(') < monitor.index('rtl_ax_tx_submit(radio->tx, hw, skb, rate,')
assert 'rtl_ax_join_rx(radio, packet);' in monitor
state = monitor[monitor.index('static int rtl_ax_join_state('):]
state = state[:state.index('\n}')+2]
helpers = (driver / 'join.h').read_text().split('static ssize_t radio_join_show')[0]
code = r"""
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include "join-frame.h"
typedef unsigned char u8;
#define FCS_LEN 4
#define ETH_ALEN 6
#define READ_ONCE(x) (x)
#define spin_lock_irqsave(l,f) do { f=1; } while (0)
#define spin_unlock_irqrestore(l,f) assert(f)
#define ARRAY_SIZE(a) (sizeof(a)/sizeof(*(a)))
#define NL80211_IFTYPE_AP 3
struct rtl_ax_join_stat { unsigned count, seq; int result; };
struct ieee80211_vif { int type; };
struct rtl_ax_ap {
 struct rtl_ax_join_stat join[2][JOIN_COUNT]; unsigned join_seq;
 bool ap_started, peer_mbid[128]; struct ieee80211_hw *hw; struct ieee80211_vif *ap_vif;
 struct { bool started; u8 address[6]; struct ieee80211_vif *vif; } secondary;
};
struct rtl_ax_rx_packet { u8 *payload; unsigned bytes; bool crc_error,icv_error; };
struct sk_buff { u8 *data; unsigned len,head; };
#define skb_headlen(s) ((s)->head)
struct rtl_ax_station { unsigned macid; };
struct ieee80211_sta { struct rtl_ax_station drv_priv[1]; };
struct ieee80211_hw { struct rtl_ax_ap *radio; };
#define IEEE80211_IFACE_ITER_NORMAL 0
#define IEEE80211_KEY_FLAG_PAIRWISE 1
struct ieee80211_key_conf { unsigned flags; };
static void ieee80211_iterate_active_interfaces_atomic(struct ieee80211_hw *hw, unsigned flags,
 void (*fn)(void *,u8 *,struct ieee80211_vif *),void *data) {
 u8 main[6]={2}; assert(!flags); fn(data,main,hw->radio->ap_vif);
 fn(data,hw->radio->secondary.address,hw->radio->secondary.vif);
}
enum ieee80211_sta_state { IEEE80211_STA_AUTH,IEEE80211_STA_ASSOC,IEEE80211_STA_AUTHORIZED };
#define rtl_ax_monitor_radio(hw) ((hw)->radio)
static int rc;
#define rtl_ax_sta_state(h,v,s,o,n) rc
""" + helpers + state + r"""
int main(void) {
 unsigned char p[160]={0};
 struct ieee80211_vif a={3}, b={3};
 struct rtl_ax_ap r={.ap_started=true,.secondary={.started=true,.vif=&b}};
 struct rtl_ax_rx_packet rx={.payload=p,.bytes=34};
 struct sk_buff tx={p,30,30};
 struct ieee80211_hw h={&r};
 struct ieee80211_sta sta={.drv_priv={{3}}};
 int status;
 r.hw=&h;r.ap_vif=&a; r.secondary.address[0]=6;
 p[0]=0xb0; p[4]=10; rtl_ax_join_rx(&r,&rx); assert(!r.join_seq);
 p[4]=2; rx.crc_error=true; rtl_ax_join_rx(&r,&rx); assert(!r.join_seq);
 rx.crc_error=false; rtl_ax_join_rx(&r,&rx); assert(r.join[0][JOIN_AUTH_RX].seq==1);
 p[4]=6; rtl_ax_join_rx(&r,&rx); assert(r.join[1][JOIN_AUTH_RX].seq==2);
 p[28]=13; rtl_ax_join_tx(&r,&tx,&b,false); assert(r.join[1][JOIN_AUTH_TX].result==13);
 p[0]=0; rtl_ax_join_rx(&r,&rx); assert(r.join[1][JOIN_ASSOC_RX].count==1);
 p[0]=0x10; p[26]=17; rtl_ax_join_tx(&r,&tx,&a,false);
 assert(r.join[0][JOIN_ASSOC_TX].result==17);
 rc=-EBUSY; assert(rtl_ax_join_state(&h,&b,&sta,0,1)==rc);
 assert(r.join[1][JOIN_ADD].result==rc&&!r.join[1][JOIN_MAPPED].count);
 rc=0; r.peer_mbid[3]=true; assert(!rtl_ax_join_state(&h,&b,&sta,0,1));
 assert(r.join[1][JOIN_MAPPED].seq>r.join[1][JOIN_ADD].seq);
 unsigned info[]={0x8a,0x10a,0x13ca,0x30a};
 for(unsigned m=0;m<4;m++) for(unsigned q=0;q<4;q++) {
  bool out=!(m&1), encap=q==3;
  if(encap&&!out)continue;
  unsigned hdr=q==0?24:q==1?26:30,off=encap?14:hdr+8,len=off+99;
  memset(p,0,sizeof(p));
  if(!encap) {
   p[0]=q?0x88:8; p[1]=(out?2:1)|(q==2?128:0); p[4]=6;
   p[hdr]=p[hdr+1]=0xaa;p[hdr+2]=3;
  }
  p[off-2]=0x88;p[off-1]=0x8e;p[off]=2;p[off+1]=3;p[off+3]=95;p[off+4]=2;
  p[off+5]=info[m]>>8;p[off+6]=info[m];
  for(unsigned n=0;n<len;n++) assert(!rtl_ax_join_frame(p,n,n,out,encap,&status));
  for(unsigned n=0;n<off+7;n++) assert(!rtl_ax_join_frame(p,n,len,out,encap,&status));
  assert(rtl_ax_join_frame(p,off+7,len,out,encap,&status)==JOIN_M1+m);
  assert(!rtl_ax_join_frame(p,len,len,!out,encap,&status));
  p[off+6]^=8; assert(!rtl_ax_join_frame(p,len,len,out,encap,&status)); p[off+6]^=8;
  p[off+5]|=8; assert(!rtl_ax_join_frame(p,len,len,out,encap,&status)); p[off+5]&=~8;
  if(!encap){
   p[1]|=64; assert(!rtl_ax_join_frame(p,len,len,out,encap,&status)); p[1]&=~64;
   p[22]=1; assert(!rtl_ax_join_frame(p,len,len,out,encap,&status)); p[22]=0;
   p[1]|=8; /* retry still counts */
  }
  if(out){ tx.len=tx.head=len; rtl_ax_join_tx(&r,&tx,&b,encap); }
  else { rx.bytes=len+4; rtl_ax_join_rx(&r,&rx); }
  assert(r.join[1][JOIN_M1+m].count==q+1 && !r.join[0][JOIN_M1+m].count);
 }
 struct ieee80211_key_conf key={0};
 rtl_ax_join_program(&r,&b,&key,JOIN_CAM,0); assert(!r.join[1][JOIN_CAM].count);
 key.flags=1; rtl_ax_join_program(&r,&b,&key,JOIN_CAM,0);
 rtl_ax_join_program(&r,&b,&key,JOIN_DCTL,-ETIMEDOUT);
 assert(r.join[1][JOIN_CAM].count==1 && !r.join[0][JOIN_CAM].count);
 assert(r.join[1][JOIN_DCTL].result==-ETIMEDOUT);
 assert(!rtl_ax_join_state(&h,&b,&sta,1,2));
 assert(r.join[1][JOIN_AUTHORIZED].seq>r.join[1][JOIN_M4].seq);
 assert(!rtl_ax_join_state(&h,&b,&sta,2,1));
 assert(!rtl_ax_join_state(&h,&b,&sta,1,0));
 assert(r.join[1][JOIN_REMOVE].seq>r.join[1][JOIN_REVOKED].seq);
 puts("PASS AP/BSSID separation, STA lifecycle, M1-M4, CCMP boundaries, truncation, retries");
}
"""
with tempfile.TemporaryDirectory() as tmp:
    test = Path(tmp) / 'join.c'
    binary = Path(tmp) / 'join'
    test.write_text(code)
    flags = ['-fsanitize=address,undefined', '-no-pie'] if os.getenv('SANITIZE') else []
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', *flags,
                    '-I', driver, test, '-o', binary], check=True)
    subprocess.run([binary], check=True)
