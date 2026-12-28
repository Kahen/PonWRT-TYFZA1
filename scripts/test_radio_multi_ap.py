#!/usr/bin/env python3
"""Exercise the actual dual-AP callbacks with mock H2C, MMIO and mac80211."""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
driver = root / 'port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap'
pci = (driver / 'pci.c').read_text()
monitor = (driver / 'monitor.h').read_text()


def function(source, name):
    match = re.search(r'^static [^;{}]*?\b' + name + r'\([^;]*?\)\s*\{', source, re.M)
    return source[match.start():source.index('\n}', match.end())+2] + '\n'


for callback in ('add_interface', 'remove_interface', 'start_ap', 'stop_ap', 'set_key',
                 'bss_info_changed', 'conf_tx'):
    assert f'.{callback} = rtl_ax_multi_{callback},' in monitor
assert '.max = 2, .types = BIT(NL80211_IFTYPE_AP)' in monitor
assert 'radio->chip == RTL_AX_8852C ? ARRAY_SIZE(combinations) : 1' in monitor
assert 'RTL_AX_SECONDARY_ID : 128' in function(monitor, 'rtl_ax_station_add')
assert function(monitor, 'rtl_ax_station_add').count('rtl_ax_secondary_cam(cam)') == 2
assert 'rtl_ax_secondary_cmac(cmac)' in function(monitor, 'rtl_ax_ba_cmac')
assert 'rtl_ax_secondary_cam(cam)' in function(monitor, 'rtl_ax_station_release')
assert 'RTL_AX_SECONDARY_ID' in function(monitor, 'rtl_ax_monitor_tx')
assert 'secondary.vif' not in function(monitor, 'rtl_ax_net_setup_tc')
assert 'secondary.vif' not in function(monitor, 'rtl_ax_net_fill_forward_path')
code = r"""
#include <assert.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
#define BIT(i) (1U << (i))
#define GENMASK(h,l) ((~0U << (l)) & (~0U >> (31-(h))))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define ETH_ALEN 6
#define RTL_AX_AP_TRANSPORT_H
#define RTL_AX_H2C_CMD 0
#define RTL_AX_H2C_DATA 1
#define RTL_AX_H2C_LONG_DATA 2
#define IEEE80211_HE_PHY_CAP6_PPE_THRESHOLD_PRESENT 0x80
#define IEEE80211_HE_PHY_CAP9_NOMINAL_PKT_PADDING_POS 6
#define IEEE80211_HE_MAC_CAP1_TF_MAC_PAD_DUR_MASK 0x0c
#define IEEE80211_NUM_TIDS 16
#define IEEE80211_OFFLOAD_ENCAP_ENABLED 1
#define BSS_CHANGED_BEACON 1
#define BSS_CHANGED_BEACON_ENABLED 2
#define NL80211_IFTYPE_AP 3
#define NL80211_IFTYPE_MONITOR 6
#define NL80211_IFTYPE_STATION 2
#define GFP_KERNEL 0
#define kmalloc(len,flag) malloc(len)
#define kfree free
#define min(a,b) ((a)<(b)?(a):(b))
#define spin_lock_irqsave(lock,flags) ((flags)=0)
#define spin_unlock_irqrestore(lock,flags) ((void)(flags))
#define WRITE_ONCE(x,v) ((x)=(v))
#define ether_addr_copy(d,s) memcpy(d,s,6)
#define ether_addr_equal(a,b) (!memcmp(a,b,6))
#define is_valid_ether_addr(a) (!((a)[0]&1) && memcmp(a,"\0\0\0\0\0\0",6))
#define test_bit(i,b) ((b)[i])
#define for_each_set_bit(i,b,n) for((i)=0;(i)<(n);(i)++) if(test_bit(i,b))
#define ieee80211_vif_to_wdev(v) (v)
static void rtl_ax_store32(u8 *p,u32 v){memcpy(p,&v,4);}
static u32 rtl_ax_ap_read32(const u8 *p){u32 v;memcpy(&v,p,4);return v;}
struct ieee80211_sta_he_cap {bool has_he;struct {u8 mac_cap_info[6],phy_cap_info[11];}he_cap_elem;u8 ppe_thres[25];};
#include "port0.h"
#include "role.h"
#include "beacon.h"
struct ieee80211_bss_conf {unsigned beacon_int,dtim_period;bool enable_beacon;};
struct ieee80211_vif {u8 addr[6];unsigned type,offload_flags;struct ieee80211_bss_conf bss_conf;};
#define IEEE80211_KEY_FLAG_PAIRWISE BIT(0)
#define ENOLINK 67
struct ieee80211_sta {struct rtl_ax_station drv_priv[1];};
struct ieee80211_key_conf {unsigned flags;};
struct ieee80211_tx_queue_params;
enum set_key_cmd { SET_KEY, DISABLE_KEY };
"""
code += pci[pci.index('struct rtl_ax_secondary {'):pci.index('struct rtl_ax_ap {')]
code += r"""
struct rtl_ax_ap {
 struct rtl_ax_io io;struct rtl_ax_port0 port0;struct rtl_ax_secondary secondary;
 unsigned chip,beacon_bytes;u8 beacon_header[16];bool station_ids[128],peer_mbid[128];
 bool ap_started,radar_required;struct {bool in_cac,detected,error;}dfs;
 struct ieee80211_vif *ap_vif,*sta_vif;
};
struct ieee80211_hw {struct rtl_ax_ap *r;void *wiphy;};
#define rtl_ax_monitor_radio(hw) ((hw)->r)
static int beacon_tx_ant,fail,commands,stops,primary_keys,primary_changes,beacons,role,cam;
static bool pending;
static u8 regs[65536],before[65536];
static u8 read8(void *ctx,unsigned reg){return regs[reg];}
static void write8(void *ctx,unsigned reg,u8 value){assert(reg==0xc541);regs[reg]=value;}
static u32 read32(void *ctx,unsigned reg){return rtl_ax_ap_read32(regs+reg);}
static void write32(void *ctx,unsigned reg,u32 value){
 assert(reg==0xc568||reg==0xc63c);rtl_ax_store32(regs+reg,value);
}
static int rtl_ax_command(struct rtl_ax_ap *r,int q,int cat,int cls,int fn,u8 *p,unsigned n,bool ack){
 assert(cat==1);commands++;
 if(cls==9&&fn==8){assert(n==32 && p[31]==0x80);}
 else if(cls==9&&fn==27){assert(!ack&&n==24&&p[0]==8&&p[4]==1);}
 else if(cls==8&&fn==4){
  assert(ack&&n==4&&p[0]==127);assert(p[1]==0x41||p[1]==0x45);role=p[1]==0x41;
 }else if(cls==8&&fn==0){
  assert(p[0]==127&&n==4&&role);assert(rtl_ax_ap_read32(p)==(r->chip==0x52?0x4b04c17fU:0x4b04417fU));
 }else if(cls==6&&fn==0){
  assert(ack&&n==60&&p[4]==127&&p[32]==127&&p[12]==1&&p[48]==1);
  assert(ether_addr_equal(p+16,r->secondary.address)&&ether_addr_equal(p+54,p+16));
  cam=p[8]&1;assert(cam==(p[52]&1));
 }else if(cls==5&&fn==2){assert(n==68&&p[0]==255&&p[20]==0x10&&p[52]==0xf0);}
 else if(cls==5&&fn==9){assert(n==68&&p[0]==255);}
 else if(cls==5&&fn==16){
  assert(q==2&&!ack&&n==64&&p[3]==(128+10)&&p[1]==1&&p[4]==127);
  assert((p[5]>>4)==4&&ether_addr_equal(p+16+16,r->secondary.address));beacons++;
 }else assert(0);
 /* Fail after applying the command: the ACK may be lost. */
 return fail==commands?-ETIMEDOUT:0;
}
#define rtl_ax_command_flags(r,q,cat,cl,f,p,n,a,b) rtl_ax_command(r,q,cat,cl,f,p,n,a)
static int rtl_ax_drop_station(struct rtl_ax_ap *r,unsigned id,unsigned tid){
 assert(id==127&&tid==16);return pending?-EAGAIN:0;
}
"""
for name in ('rtl_ax_station_tables', 'rtl_ax_beacon_update', 'rtl_ax_port0_drop_mbid'):
    code += function(pci, name)
code += function(monitor, 'rtl_ax_peer_vif')
code += r"""
static int rtl_ax_ap_template(struct ieee80211_hw *hw,struct ieee80211_vif *v,struct ieee80211_bss_conf *c){
 u8 frame[48]={};ether_addr_copy(frame+16,v->addr);
 return rtl_ax_beacon_update(hw->r,frame,sizeof(frame),34,4,v==hw->r->secondary.vif);
}
static int rtl_ax_monitor_add_interface(struct ieee80211_hw *hw,struct ieee80211_vif *v){
 if(hw->r->ap_vif)return -EBUSY;
 hw->r->ap_vif=v;return 0;
}
static void rtl_ax_monitor_remove_interface(struct ieee80211_hw *hw,struct ieee80211_vif *v){
 if(hw->r->ap_vif==v)hw->r->ap_vif=NULL;
}
#define rtl_ax_ap_start(hw,v,c) ((hw)->r->ap_started=true,0)
#define rtl_ax_ap_stop(hw,v,c) ((hw)->r->ap_started=false)
#define cfg80211_stop_iface(w,v,f) (stops++)
#define rtl_ax_ap_changed(hw,v,c,changes) (primary_changes++)
#define rtl_ax_ap_conf_tx(hw,v,l,a,p) 42
#include "join-frame.h"
static enum rtl_ax_join_event join_event;
static int join_rc, key_rc;
#define rtl_ax_join_record(r,b,e,rc) do { assert(b);join_event=(e);join_rc=(rc); } while (0)
#define rtl_ax_set_key(hw,cmd,v,s,k) (++primary_keys, key_rc)
#include "multi-ap.h"
static void exercise(unsigned chip){
 struct rtl_ax_ap r={.chip=chip,.port0={.interval=100},.io={.read8=read8,.read32=read32,.write8=write8,.write32=write32}};
 struct ieee80211_hw hw={.r=&r};
 struct ieee80211_vif a={.addr={0x10,1,2,3,4,5},.type=3,.offload_flags=1};
 struct ieee80211_vif b=a,c=a;
 struct ieee80211_bss_conf *conf=&b.bss_conf;
 *conf=(struct ieee80211_bss_conf){100,3,true};
 memset(regs,0xa0,sizeof(regs));memcpy(before,regs,sizeof(regs));
 stops=primary_keys=primary_changes=beacons=commands=role=cam=fail=0;
 assert(!rtl_ax_multi_add_interface(&hw,&a));
 assert(rtl_ax_multi_add_interface(&hw,&b)==-EADDRNOTAVAIL);
 b.addr[0]|=2;b.type=2;
 assert(rtl_ax_multi_add_interface(&hw,&b)==-EBUSY);
 b.type=3;assert(!rtl_ax_multi_add_interface(&hw,&b));assert(!b.offload_flags&&a.offload_flags);
 assert(rtl_ax_multi_add_interface(&hw,&c)==-EBUSY);
 assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-EBUSY);
 assert(!rtl_ax_multi_start_ap(&hw,&a,conf));
 r.radar_required=true;assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-EBUSY);r.radar_required=false;
 conf->beacon_int=200;assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-EINVAL);conf->beacon_int=100;
 r.station_ids[127]=true;assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-EBUSY);r.station_ids[127]=false;
 r.station_ids[7]=r.peer_mbid[7]=true;assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-EBUSY);
 r.station_ids[7]=r.peer_mbid[7]=false;assert(!commands);
 for(fail=1;fail<=7;fail++){
  commands=0;assert(rtl_ax_multi_start_ap(&hw,&b,conf)==-ETIMEDOUT);
  assert(!role&&!cam&&!r.secondary.started&&r.ap_started&&!r.peer_mbid[127]);
  assert(!memcmp(before,regs,sizeof(regs)));
 }
 fail=0;assert(!rtl_ax_multi_start_ap(&hw,&b,conf)&&role&&cam);
 assert(regs[0xc541]==3&&(regs[0xc568]&2)&&!(regs[0xc63c]&2));
 assert(!r.beacon_bytes&&r.ap_vif==&a&&r.secondary.vif==&b);
 assert(rtl_ax_peer_vif(&r,9)==&a);r.peer_mbid[9]=true;assert(rtl_ax_peer_vif(&r,9)==&b);
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,NULL,NULL)==1&&!primary_keys);
 assert(!rtl_ax_multi_set_key(&hw,DISABLE_KEY,&b,NULL,NULL)&&!primary_keys);
 key_rc=1;
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&a,NULL,NULL)==1&&primary_keys==1);
 struct ieee80211_key_conf pair={.flags=IEEE80211_KEY_FLAG_PAIRWISE},group={0};
 struct ieee80211_sta sta={.drv_priv={{.macid=3}}};
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair)==-ENOLINK);
 assert(join_event==JOIN_WRONG_BSS && join_rc==-ENOLINK);
 sta.drv_priv[0].macid=0;
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair)==-ENOLINK);
 assert(join_event==JOIN_NO_ID && join_rc==-ENOLINK && primary_keys==1);
 sta.drv_priv[0].macid=3;
 r.peer_mbid[3]=true;
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&group)==1&&primary_keys==1);
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair)==1 && primary_keys==2);
 assert(join_event==JOIN_SW && join_rc==1);
 key_rc=-EBUSY;
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair)==-EBUSY && primary_keys==3);
 assert(join_event==JOIN_KEY_ERROR && join_rc==-EBUSY);
 key_rc=0;
 assert(!rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair) && primary_keys==4);
 assert(join_event==JOIN_PTK && !join_rc);
 assert(!rtl_ax_multi_set_key(&hw,DISABLE_KEY,&b,&sta,&pair) && primary_keys==5);
 r.peer_mbid[3]=false;
 sta.drv_priv[0].macid=127;
 assert(rtl_ax_multi_set_key(&hw,SET_KEY,&b,&sta,&pair)==-ENOLINK);
 assert(join_event==JOIN_BAD_ID && join_rc==-ENOLINK && primary_keys==5);
 assert(rtl_ax_multi_conf_tx(&hw,&a,0,0,NULL)==42&&!rtl_ax_multi_conf_tx(&hw,&b,0,0,NULL));
 beacons=0;conf->enable_beacon=false;rtl_ax_multi_bss_info_changed(&hw,&b,conf,3);
 assert(!(regs[0xc568]&2)&&beacons==1&&!primary_changes);
 conf->enable_beacon=true;rtl_ax_multi_bss_info_changed(&hw,&b,conf,2);assert(regs[0xc568]&2);
 pending=true;rtl_ax_multi_stop_ap(&hw,&b,conf);assert(r.secondary.result==-EAGAIN&&role&&cam);
 assert(rtl_ax_peer_vif(&r,9)==NULL);pending=false;
 for(int step=1;step<=3;step++){
  fail=0;assert(!rtl_ax_multi_start_ap(&hw,&b,conf));fail=commands+step;
  rtl_ax_multi_stop_ap(&hw,&b,conf);assert(r.secondary.result==-ETIMEDOUT);
  assert(!r.secondary.started&&r.ap_started&&!(regs[0xc568]&2));
  rtl_ax_multi_stop_ap(&hw,&b,conf);assert(!r.secondary.result&&!cam&&!role);
  assert(!memcmp(regs,before,sizeof(regs)));
 }
 rtl_ax_multi_remove_interface(&hw,&b);assert(r.ap_started&&!r.secondary.vif);
 b.addr[5]++;assert(!rtl_ax_multi_add_interface(&hw,&b));assert(!rtl_ax_multi_start_ap(&hw,&b,conf));
 rtl_ax_multi_stop_ap(&hw,&a,conf);assert(stops==1&&!r.ap_started&&!r.secondary.started);
 rtl_ax_multi_remove_interface(&hw,&b);rtl_ax_multi_remove_interface(&hw,&a);
 assert(!r.ap_vif&&!r.secondary.vif&&!cam&&!role&&!memcmp(regs,before,sizeof(regs)));
}
int main(void){
 exercise(RTL_AX_8192XB);exercise(RTL_AX_8852C);
 puts("PASS both radios: admission, MBID1 CAM/CCTL/beacon, keys, 7 start and 3 stop faults, pending TX, removal and reuse");
}
"""
with tempfile.TemporaryDirectory(prefix='multi-ap-') as work:
    path = Path(work)
    (path / 'test.c').write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-parameter', '-fsanitize=address,undefined',
                    '-I', driver, path / 'test.c', '-o', path / 'test'], check=True)
    subprocess.run([path / 'test'], check=True)
