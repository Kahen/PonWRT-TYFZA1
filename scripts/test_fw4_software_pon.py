#!/usr/bin/env python3
"""Exercise a built fw4.uc with ucode. Pass --module <rootfs>/usr/share/ucode/fw4.uc."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess

tree = Path(__file__).resolve().parents[1] / "sources/openwrt"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--module", type=Path, required=True)
parser.add_argument("--ucode", default=str(tree / "staging_dir/hostpkg/bin/ucode"),
                    help="ucode command, optionally prefixed by an emulator")
args = parser.parse_args()
source = args.module.read_text()


def method(name):
    match = re.search(r"^\t" + name + r": function\(\) \{.*?^\t\},", source, re.M | re.S)
    if not match:
        raise ValueError(f"Cannot find fw4 method {name}")
    return match[0]


# Run both the netifd interface import and the selection logic. Substitute
# only external inputs, the already tested lower-device resolver and nft probe.
script = """
let cfg;
let ubus = { connect: () => ({
    call: (obj, op) => obj == "network.interface" ? { interface: cfg.ifaces } : {},
    disconnect: () => null
}) };
let fs = { access: path => index(cfg.paths, path) >= 0 };
function resolve_lower_devices(status, name) { return cfg.lower[name] ?? [name]; }
function nft_try_hw_offload(devices) { return cfg.hw_ok; }
let fw4 = {
    zones: () => cfg.zones,
    warn: msg => null,
    default_option: function(key) { return this.state.defaults[key]; },
""" + "\n".join(method(name) for name in (
    "read_ubus", "resolve_hw_offload_devices", "resolve_offload_devices"
)) + """
};
for (let test in cases) {
    cfg = test;
    fw4.state = fw4.read_ubus();
    fw4.state.defaults = { flow_offloading: cfg.sw, flow_offloading_hw: cfg.hw };
    let devices = fw4.resolve_offload_devices();
    print(sprintf("%J", [devices, fw4.state.defaults.flow_offloading_hw]), "\\n");
}
"""

cases = []
expected = {}
lan = "br-lan.20"
wan = "pon0.41"


def case(label, devices, *, proto="pppoe", vlan=wan, lower="pon0", sw=True, hw=False,
         hw_ok=True, selected=True, present=True, duplicate=False, empty=False):
    links = [lan] + ([vlan] if selected else [])
    if duplicate:
        links.extend(["pon0", vlan])
    paths = [lan] + ([vlan] if present else [])
    if lower:
        paths.extend([lower, f"{vlan}/lower_{lower}"])
    ifaces = [{"interface": "wan", "up": True, "device": vlan,
               "l3_device": "pppoe-wan", "proto": proto}]
    cases.append(dict(sw=sw, hw=hw, hw_ok=hw_ok, ifaces=[] if empty else ifaces,
                      zones=[] if empty else [{"related_physdevs": links}],
                      paths=["/sys/class/net/" + p for p in paths],
                      lower={lan: ["lan4"], vlan: [lower] if lower else [vlan]}))
    expected[label] = [sorted(devices), hw and hw_ok]


case("software", [lan, wan, "pon0"])
case("other VLAN name", [lan, "service", "pon0"], vlan="service")
case("already hooked", [lan, wan, "pon0"], duplicate=True)
case("disabled", [], sw=False)
case("IPoE", [lan, wan], proto="dhcp")
case("no protocol", [lan, wan], proto=None)
case("no parent", [lan, wan], lower=None)
case("other parent", [lan, wan], lower="eth0")
case("unselected WAN", [lan], selected=False)
case("vanished WAN", [lan], present=False)
case("empty topology", [], empty=True)
case("hardware", ["lan4", "pon0"], hw=True)
case("hardware fallback", [lan, wan, "pon0"], hw=True, hw_ok=False)

run = subprocess.run([*shlex.split(args.ucode), "-"], check=True, text=True,
                     input="let cases = " + json.dumps(cases) + ";\n" + script,
                     stdout=subprocess.PIPE)
results = [json.loads(line) for line in run.stdout.splitlines()]
for (name, want), got in zip(expected.items(), results, strict=True):
    if got != want:
        raise AssertionError(f"{name}: expected {want}, got {got}")
print(f"fw4 PON PPPoE software ingress: {len(expected)} cases passed")
