#!/usr/bin/env python3
"""Read-only collector tests with synthetic traces, two BSSes and missing data."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

source = Path(__file__).resolve().parents[1] / 'tools/wifi/attempt.sh'
shell = ['busybox', 'ash'] if shutil.which('busybox') else ['sh']
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    def fixture(name, payload, executable=False):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(('#!/bin/sh\n' if executable else '') + payload)
        if executable:
            path.chmod(0o755)
    def run(*args):
        result = subprocess.run(shell + [str(root / 'run'), *args],
            env=dict(os.environ, PATH=directory+':'+os.environ['PATH']), capture_output=True, text=True)
        assert all(word not in result.stdout + result.stderr for word in
                   ('SECRET', '02:11:', '192.0.2.', 'CAM=', 'guest.local'))
        return result
    fixture('run',source.read_text().replace('/sys/',directory+'/sys/')
            .replace('/tmp/dhcp.leases',directory+'/leases')
            .replace('logread ',directory+'/logread ').replace('sleep 1',directory+'/sleep 1'))
    fixture('iw', """case "$2" in
    '') printf 'phy#0\\n Interface phy0-ap0\\n ssid SECRET\\n type AP\\n Interface phy0-ap1\\n type AP\\n';;
    phy0-ap0) echo 'Station 02:11:22:33:44:55 (on phy0-ap0)'; echo ' authorized: yes';;
    phy0-ap1) echo 'Station 02:11:22:33:44:66 (on phy0-ap1)'; echo ' authenticated: yes'; echo ' associated: yes'; echo ' authorized: no';;
    *) exit 9;;
esac""", True)
    fixture('ubus','echo ENABLED',True)
    fixture('jsonfilter','cat',True)
    fixture('sleep','exit 0',True)
    fixture('leases','100 02:11:22:33:44:66 192.0.2.11 guest.local SECRET\n')
    fixture('sys/class/net/phy0-ap1/brport/state','3\n')
    (root / 'sys/class/net/phy0-ap1/master').symlink_to('../../br-wifi20')
    fixture('sys/class/ieee80211/phy0/device/radio_role',
            'CAM=SECRET\nsecondary_started=1 role=1 cam=1 result=0\n')
    fixture('sys/class/ieee80211/phy0/device/radio_join',
            'bss=1 event=no_id count=1 seq=7 rc=-67\nbss=1 event=SECRET count=0 seq=0 rc=0\n')
    fixture('logread',"""cat <<'END'
hostapd: phy0-ap1: STA 02:11:22:33:44:66 IEEE 802.11: associated
hostapd: phy0-ap0: STA 02:11:22:33:44:55 WPA: pairwise key handshake completed
kernel: phy0-ap1: failed to set key (0, 02:11:22:33:44:66) to hardware (-67)
dnsmasq-dhcp: DHCPACK(br-wifi20) 192.0.2.11 02:11:22:33:44:66 SECRET
END""", True)
    c='02:11:22:33:44:66'
    assert run('0',c).returncode==2 and run('2','invalid').returncode==2
    result = run('2',c)
    assert result.returncode==0, result.stderr
    out=result.stdout
    assert out.count('ap=phy0-ap0 status=ENABLED bridge=none port=NA seen=0')==3
    assert out.count('bridge=br-wifi20 port=3 seen=1 auth=yes assoc=yes authorized=no lease_rows=1')==3
    assert out.count('event=no_id count=1 seq=7 rc=-67')==2
    assert out.count('assoc=1 handshake_failed=0 handshake_done=0')==2
    assert out.count('key_error=1 enolink=1')==2 and out.count('ack=1 nak=0')==2
    fixture('logread','exit 1',True)
    (root/'sys/class/ieee80211/phy0/device/radio_join').unlink()
    (root/'leases').unlink()
    out=run('2',c).stdout
    assert 'log=NA' in out and 'radio_join=NA' in out and 'lease_rows=NA' in out
print('PASS target isolation, two snapshots, missing fields, MAC/SSID/IP/CAM redaction')
