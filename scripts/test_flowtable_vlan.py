#!/usr/bin/env python3
"""Exercise the prepared kernel's ingress flow key with all VLAN TCI values."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


PRELUDE = r"""
#include <assert.h>
#include <stdint.h>
#include <linux/if_ether.h>
#include <arpa/inet.h>

/* A switch case in the kernel parser requires a constant expression. */
#undef htons
#if __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#define htons(x) __builtin_bswap16(x)
#else
#define htons(x) (x)
#endif

struct vlan_ethhdr { uint16_t h_vlan_TCI; };
struct pppoe_hdr { uint16_t sid; };
struct sk_buff {
    uint16_t vlan_tci, vlan_proto, protocol;
    struct vlan_ethhdr mac;
    struct pppoe_hdr network;
};
struct flow_offload_tuple {
    struct { uint16_t id, proto; } encap[2];
};
#define skb_vlan_tag_present(skb) ((skb)->vlan_proto != 0)
#define skb_mac_header(skb) (&(skb)->mac)
#define skb_network_header(skb) (&(skb)->network)
"""

CASES = r"""
int main(void)
{
    for (unsigned int tci = 0; tci <= UINT16_MAX; tci++) {
        struct sk_buff skb = {
            .vlan_tci = tci, .vlan_proto = htons(ETH_P_8021Q),
            .protocol = htons(ETH_P_PPP_SES), .network.sid = htons(0xf123),
        };
        struct flow_offload_tuple wan = {}, inband = {}, stacked = {};
        unsigned int vid = tci & 0xfff;

        /* Outer tag in RX metadata, full-width PPPoE session inside. */
        nf_flow_tuple_encap(&skb, &wan);
        assert(wan.encap[0].id == vid && wan.encap[0].proto == htons(ETH_P_8021Q));
        assert(wan.encap[1].id == 0xf123 && wan.encap[1].proto == htons(ETH_P_PPP_SES));
        assert(skb.vlan_tci == tci);

        skb.vlan_proto = 0;
        skb.protocol = htons(ETH_P_8021Q);
        skb.mac.h_vlan_TCI = htons(tci);
        nf_flow_tuple_encap(&skb, &inband);
        assert(inband.encap[0].id == vid && inband.encap[0].proto == htons(ETH_P_8021Q));
        assert(skb.mac.h_vlan_TCI == htons(tci));

        skb.vlan_proto = htons(ETH_P_8021AD);
        skb.vlan_tci = 0xb000 | 41;
        nf_flow_tuple_encap(&skb, &stacked);
        assert(stacked.encap[0].id == 41 && stacked.encap[0].proto == htons(ETH_P_8021AD));
        assert(stacked.encap[1].id == vid && stacked.encap[1].proto == htons(ETH_P_8021Q));
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True, help="Prepared Linux source tree")
    kernel = parser.parse_args().kernel
    source = (kernel / "net/netfilter/nf_flow_table_ip.c").read_text()
    start = source.index("static void nf_flow_tuple_encap(")
    end = source.index("\n}", start) + 2
    header = (kernel / "include/linux/if_vlan.h").read_text()
    macros = re.findall(r"^#define (?:VLAN_VID_MASK\b|skb_vlan_tag_get(?:_id)?\().*$",
                        header, re.M)
    with tempfile.TemporaryDirectory(prefix="flow-vlan-") as work:
        binary = Path(work) / "test"
        code = "\n".join([PRELUDE, *macros, source[start:end], CASES])
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-",
                        "-o", binary], input=code, text=True, check=True)
        subprocess.run([binary], cwd=work, check=True)
    print("PASS: all 65536 TCIs for metadata + PPPoE, inline and stacked VLANs")


if __name__ == "__main__":
    main()
