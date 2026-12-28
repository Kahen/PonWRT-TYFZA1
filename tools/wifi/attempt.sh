#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Read-only WPA2 attempt window. No configuration, capture or remote files.
export LC_ALL=C
usage() { echo "Usage: sh attempt.sh SECONDS CLIENT_WIFI_MAC" >&2; exit 2; }
[ "$#" -eq 2 ] || usage
case "$1" in ''|0*|*[!0-9]*) usage;; esac
[ "$1" -ge 2 ] || usage
[ "$1" -le 90 ] || usage
client=$(printf '%s' "$2" | tr A-F a-f)
[ "${#client}" = 17 ] || usage
printf '%s\n' "$client" |
	grep -Eq '^([0-9a-f][0-9a-f]:){5}[0-9a-f][0-9a-f]$' || usage
devs=$(iw dev 2>/dev/null | awk '
	/^phy#[0-9]+$/ {phy=substr($1,5)}
	$1=="Interface" {dev=$2}
	$1=="type" && $2=="AP" && phy~/^[0-9]+$/ &&
	    dev~/^(phy[0-9]+-ap[0-9]+|wlan[0-9]+|secondary_[0-9]+)$/ { print phy,dev }')
[ -n "$devs" ] || { echo 'no_supported_ap=1'; exit 3; }

# Two snapshots of the log ring. Never copy log text. Old log counts are
# baseline only, a ring rollover can invalidate any difference.
logs() {
	if ! logread -l 1 >/dev/null 2>&1; then echo "snapshot=$1 log=NA"; return; fi
	logread 2>/dev/null | awk -v c="$client" -v label="$1" '
	{ line=tolower($0); if (!index(line,c)) next }
	/hostapd/ {
		if (line~/ieee 802.11: authenticated/) auth++
		if (line~/ieee 802.11: (re)?associated/) assoc++
		if (line~/4-way handshake failed|possible-psk-mismatch/) fail++
		if (line~/pairwise key handshake completed/) complete++
		if (line~/ap-sta-connected /) connected++
		if (line~/ap-sta-disconnected /) left++
	}
	/kernel:/ && /failed to set key/ { key++; if (/hardware \(-67\)/) nolink++ }
	/dnsmasq-dhcp/ {
		if (/DHCPDISCOVER/) discover++
		if (/DHCPOFFER/) offer++
		if (/DHCPREQUEST/) request++
		if (/DHCPACK/) ack++
		if (/DHCPNAK/) nak++
	}
	END {
		printf "snapshot=%s auth=%d assoc=%d handshake_failed=%d handshake_done=%d connected=%d left=%d key_error=%d enolink=%d",label,auth,assoc,fail,complete,connected,left,key,nolink
		printf " discover=%d offer=%d request=%d ack=%d nak=%d\n",discover,offer,request,ack,nak
	}'
}
radio() {
	for dir in /sys/class/ieee80211/phy*/device; do
		[ -r "$dir/radio_role" ] || continue
		phy=${dir%/device}; phy=${phy##*/}
		printf '%s\n' "$phy" | grep -Eq '^phy[0-9]+$' || continue
		awk -v p="$phy" -v t="$1" '
		/^secondary_started=[01] role=[01] cam=[01] result=-?[0-9]+$/ ||
		/^bss=[01] ni_routed=[0-9]+ rx_ready=[0-9]+ pe_down_packets=[0-9]+ pe_up_bytes=[0-9]+$/ {
			print "snapshot=" t,p,$0
		}' "$dir/radio_role"
		if [ -r "$dir/radio_join" ]; then
			awk -v p="$phy" -v t="$1" '
			/^bss=[01] event=(auth_rx|auth_tx|assoc_rx|assoc_tx|m[13]_tx|m[24]_rx|sta_add|mapped|no_id|bad_id|wrong_bss|cam|dctl|ptk_hw|ptk_sw|ptk_error|authorized|revoked|removed) count=[0-9]+ seq=[0-9]+ rc=-?[0-9]+$/ {
				print "snapshot=" t,p,$0
			}' "$dir/radio_join"
		else
			echo "snapshot=$1 $phy radio_join=NA"
		fi
	done
}

logs start
radio start
sample=0
while :; do
	now=$(awk '$1~/^[0-9.]+$/ {print $1}' /proc/uptime)
	lease=NA
	if [ -r /tmp/dhcp.leases ]; then
		lease=$(awk -v c="$client" 'tolower($2)==c {n++} END {print n+0}' /tmp/dhcp.leases)
	fi
	printf '%s\n' "$devs" | while read -r phy dev; do
		link=$(readlink "/sys/class/net/$dev/master" 2>/dev/null)
		case "${link##*/}" in br-lan|br-wifi20) bridge=${link##*/};; '') bridge=none;; *) bridge=other;; esac
		port=$(cat "/sys/class/net/$dev/brport/state" 2>/dev/null)
		case "$port" in [0-4]) ;; *) port=NA;; esac
		state=$(ubus -t 2 call "hostapd.$dev" get_status 2>/dev/null |
			jsonfilter -e '@.status' 2>/dev/null)
		case "$state" in ENABLED|DISABLED|DFS|ACS|UNINITIALIZED) ;; *) state=NA;; esac
		result=$(iw dev "$dev" station dump 2>/dev/null && echo __OK__)
		info=$(printf '%s\n' "$result" | awk -v c="$client" '
			BEGIN {auth=assoc=ok="NA"}
			$1=="Station" {hit=tolower($2)==c; if(hit) found=1}
			$0=="__OK__" {readok=1}
			hit && ($2=="yes" || $2=="no") {
				if ($1=="authenticated:") auth=$2
				if ($1=="associated:") assoc=$2
				if ($1=="authorized:") ok=$2
			}
			END {printf "seen=%s auth=%s assoc=%s authorized=%s",readok ? found+0 : "NA",auth,assoc,ok}')
		printf 'sample=%d uptime=%s phy=%s ap=%s status=%s bridge=%s port=%s %s lease_rows=%s\n' \
			"$sample" "${now:-NA}" "$phy" "$dev" "$state" "$bridge" "$port" "$info" "$lease"
	done
	[ "$sample" -lt "$1" ] || break
	sleep 1
	sample=$((sample+1))
done
radio end
logs end
