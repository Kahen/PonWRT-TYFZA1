# TYFZA1 Full Cone NAT

The Linux 6.18 conntrack event patch, kernel package, and userspace patches
come from [ImmortalWrt commit 78eb1c4](https://github.com/immortalwrt/immortalwrt/tree/78eb1c4aeb24ef3f48676a682255beb7fa31bc8b).
The nftables and firewall4 patches target this project's locked OpenWrt
versions. The kernel event chain allows Full Cone and ctnetlink to receive
conntrack notifications concurrently.

Full Cone NAT is off by default. Enable it on an existing IPv4 masquerading
zone by adding `option fullcone '1'` to that zone in `/etc/config/firewall`.
Zone-specific masquerade address restrictions keep their existing behavior.
The build retains the original IPv6 and flow offload configuration defaults.

The workflow artifact contains the native sysupgrade image and signed APKs for
its kernel and userspace. The APKs belong to this build's ABI and signing key.

SPDX-License-Identifier: GPL-2.0-only
