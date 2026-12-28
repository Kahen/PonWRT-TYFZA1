"""Exercise the BusyBox script with synthetic sysfs, debugfs and proc files."""
import csv
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from summarize import summary

SCRIPT = Path(__file__).with_name("collect.sh")
CLIENT, REMOTE, WAN = "192.0.2.11", "203.0.113.5", "198.51.100.100"
HEADER = ("hash input output pol_id dpid ingress_sid egress_sid age protocol source "
          "destination counter bytes packets drop_bytes drop_packets egress_word\n")
CT = (f"ipv4 2 tcp 6 src={CLIENT} dst={REMOTE} sport=33333 dport=65001 packets=3 bytes=128 "
      f"src={REMOTE} dst={WAN} sport=65001 dport=45678 packets=4 bytes=200 [HW_OFFLOAD] mark=0\n")
UP = f"23 lan4 pon0 0 5 0 123 1 6 {CLIENT}:33333 {REMOTE}:65001 "
DOWN = f"39 pon0 lan4 1 2 123 0 1 6 {REMOTE}:65001 {WAN}:45678 "
N = 2**63 + 2**32 - 10


def flows(n, slot="7", reply=DOWN):
    return (UP + f"0 {N+10*n} {12+n} 0 0 1234abcd\n" +
            reply + f"{slot} {N+400*n} {123+9*n} {4+5*n} {n} 01234567\n")


class TestFE(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=SCRIPT.parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.busybox = Path(shutil.which("busybox")).resolve()
        for name in ("awk", "cat", "dd", "hexdump", "date", "sleep"):
            (self.root / name).symlink_to(self.busybox)

    def snap(self, n, fe, ct=CT, pm=True):
        base = self.root / str(n)
        files = {"mock/epoch": f"{1760000000+n}\n", "proc/uptime": f"{n}.35 3.25\n", "proc/net/nf_conntrack": ct,
                 "sys/kernel/debug/rtl9617c-fe/flows": HEADER + fe}
        for name, data in files.items():
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
        if pm:
            path = base / "sys/bus/platform/devices/4f5500000.pon/pm_counters"
            path.parent.mkdir(parents=True)
            buf = bytearray(5 * 304)
            for p in range(1, 5):
                struct.pack_into(">QQQQ", buf, 304*p+24, N+40*p*n, N+3*p*n, 8*p*n, p*n)
            path.write_bytes(buf)

    def put(self, n, path, data):
        p = self.root / str(n) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data)

    def sample(self, n, client=CLIENT, rc=0, port="65001", remote=None, phase="down", env_extra=None, script=None):
        if n == 2 and not rc:
            shutil.copytree(self.root / "2", self.root / "3", dirs_exist_ok=True)
            self.put(3,"proc/uptime","3.35 1.15\n")
            self.put(3,"mock/epoch","1760000003\n")
            n = 3
        env = dict(os.environ, PATH=str(self.root), MOCK_SNAPSHOTS=str(self.root))
        env.update(env_extra or {})
        args = [client, port, str(n-1), phase]
        if remote is not None:
            args.append(remote)
        result = subprocess.run([self.busybox, "ash", "-s", "--", *args], env=env, text=True,
                                input=script or SCRIPT.read_text(), capture_output=True, timeout=15)
        self.assertEqual(result.returncode, rc, result.stderr)
        for sensitive in (CLIENT, WAN, REMOTE, "65001", "45678", "dummy_password", "ABCDEF",
                          "01:23:45:67", "99999", "7892", "1234abcd"):
            self.assertNotIn(sensitive, result.stdout + result.stderr)
        if not rc:
            self.assertEqual(result.stderr,"")
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        self.assertEqual(len(rows), 10*n if not rc else 0)
        for row in rows:
            self.assertNotIn(None, row)
            self.assertNotIn(None, row.values())
            for key, value in row.items():
                if key not in ("phase", "lan", "direction"):
                    self.assertRegex(value,r"^(NA|-?[0-9]+([.][0-9]+)?)$",key)
            self.assertEqual(row["phase"],phase)
            self.assertRegex(row["lan"],r"^(lan[1-4]|wifi)$")
            self.assertIn(row["direction"],("up","down"))
        return {(int(r["sample"]), r["lan"], r["direction"]): r for r in rows}

    def test_summary(self):
        for n in (1, 2, 3):
            self.snap(n, flows(n))
        data = self.sample(3)
        for (seq, port, direction), row in data.items():
            row['softnet_drop'] = '2'
            row['pm_start_s'] = str(seq*2)
            if seq > 1 and port=='lan4' and direction=='down':
                row['pm_bytes'] = '200000000'
                row['bytes'] = '100000000'
        result = summary(data.values())
        self.assertEqual(result['softnet_drop'],4)  # no tenfold double count
        self.assertEqual(result['hw_marked_intervals'],2)
        d = result['ports']['lan4']['down']
        self.assertEqual(d['stable_fe_subset'],dict(mbps=800.0,intervals=2))
        self.assertEqual(d['physical'],dict(mbps=800.0,intervals=2))
        self.assertEqual(result['ports']['lan4']['both_directions_active_intervals'],2)
        self.assertIsNone(result['ports']['lan2']['down']['stable_fe_subset']['mbps'])
        data[2,'lan4','down']['fe_errors']='1'
        d = summary(data.values(),2,2)['ports']['lan4']['down']
        self.assertIsNone(d['stable_fe_subset']['mbps'])
        self.assertIsNone(d['fe_drop_packets'])
        self.assertEqual(d['fe_active_intervals'],0)
        with self.assertRaises(ValueError):
            summary(data.values(),1)
        with self.assertRaises(ValueError):
            summary([*data.values(),data[2,'lan4','down']])
        data[3,'lan2','up']['fe_start_s']='1'
        with self.assertRaises(ValueError):
            summary(data.values())
        del data[3,'lan2','up']
        with self.assertRaises(ValueError):
            summary(data.values())

    def test_nat_and_pm(self):
        extra = DOWN.replace("45678", "45679") + "9 123 23 0 0 01234567\n"
        for n in (1, 2):
            self.snap(n, flows(n) + extra + extra.replace("1 6 ", "1 17 "),
                      CT + CT.replace(CLIENT, "192.0.2.110").replace("45678", "45679"))
        data = self.sample(2)
        self.assertEqual(data[1,"lan4","down"]["bytes"], "NA")
        d = data[2,"lan4","down"]
        self.assertEqual([d[k] for k in ("ct","ct_hw","matched","slotted","stable","coverage_pct",
                                        "bytes","packets","drop_bytes","drop_packets")],
                         ["1","1","1","1","1","100.0","400","9","5","1"])
        self.assertEqual(data[2,"lan4","up"]["bytes"], "10")
        for direction in ("up", "down"):
            row = data[2,"lan4",direction]
            self.assertEqual([row[k] for k in ("active", "paired", "paired_stable", "paired_active")],
                             ["1", "1", "1", "1"])
            self.assertEqual(data[1,"lan4",direction]["paired_active"], "NA")
        for p in range(1, 5):
            for direction, b, packets in (("down", 40*p, 8*p), ("up", 3*p, p)):
                r = data[2, f"lan{p}", direction]
                self.assertEqual((r["pm_bytes"],r["pm_packets"]), (str(b), str(packets)))

    def test_discontinuity(self):
        self.snap(1, flows(0))
        self.snap(2, flows(3, "8"))
        self.snap(3, flows(1, "8"))
        self.snap(4, UP + "- - - - - -\n" + DOWN + "- - - - - 12345678\n", pm=False)
        self.snap(5, flows(8))
        self.snap(6, flows(9, reply=DOWN.replace("45678", "45671")), CT.replace("45678", "45671"))
        self.snap(7, DOWN+"error=-5\n23 error=-5\n")
        self.snap(8, flows(10))
        self.snap(9, flows(10))
        data = self.sample(9)
        for n in range(1,9):
            self.assertEqual(data[n,"lan4","down"]["bytes"], "NA")
        self.assertEqual(data[4,"lan4","down"]["slotted"], "0")
        self.assertEqual(data[5,"lan4","up"]["pm_bytes"], "NA")
        self.assertEqual(data[6,"lan4","up"]["bytes"], "NA")
        self.assertEqual(data[7,"lan4","down"]["fe_errors"], "2")
        self.assertEqual(data[9,"lan4","down"]["bytes"], "0")
        self.assertEqual(data[9,"lan4","down"]["paired_active"], "0")
        self.assertEqual(data[2,"lan4","down"]["paired_stable"], "0")
        self.assertEqual(data[2,"lan4","down"]["paired"], "1")

    def test_partial(self):
        for n in (1,2):
            self.snap(n, flows(n) + DOWN.replace("45678","54321") + "- - - - - 12345678\n",
                      CT + CT.replace("33333","22222").replace("45678","54321"))
        d = self.sample(2)[2,"lan4","down"]
        self.assertEqual((d["matched"], d["coverage_pct"], d["bytes"]), ("2","50.0","400"))

    def test_mismatched_connections_and_jacks(self):
        other = CT.replace("33333","33334").replace("45678","45679")
        for n in range(1,5):
            reply = DOWN.replace("45678","45679") if n <= 2 else DOWN.replace("lan4","lan2")
            self.snap(n, flows(n, reply=reply), CT + other)
        data = self.sample(4)
        for n,lan in ((2,"lan4"), (4,"lan2")):
            self.assertEqual(data[n,"lan4","up"]["active"], "1")
            self.assertEqual(data[n,lan,"down"]["active"], "1")
            for row in (data[n,"lan4","up"], data[n,lan,"down"]):
                self.assertEqual([row[k] for k in ("paired","paired_stable","paired_active")],
                                 ["0","0","NA"])

    def test_overflow_and_ambiguous_slot(self):
        # Cross 10^9 decimal chunk boundaries above 2^53. Age can change
        # between samples. A 32-bit packet counter wrap must invalidate a delta.
        for n in (1,2,3):
            packets = 2**32 - 3 + n
            up = UP + f"0 123 {packets % 2**32} 0 0 11111111\n"
            total = 18_000_000_000_000_000_000 - 5 + 3*n
            down = DOWN.replace(" 1 6 ",f" {n} 6 ") + f"7 {total} {n} {total} {n} 01234567\n"
            self.snap(n, up + down)
        self.snap(4, flows(4, "0"))
        self.snap(5, flows(5))
        data = self.sample(5)
        d = data[2,"lan4","down"]
        self.assertEqual((d["bytes"],d["drop_bytes"],d["paired_stable"],d["paired_active"]),
                         ("3","3","1","0"))
        self.assertEqual(data[3,"lan4","up"]["packets"], "NA")
        self.assertEqual(data[4,"lan4","down"]["slotted"], "NA")
        self.assertEqual(data[5,"lan4","down"]["bytes"], "NA")

    def test_truncated_pm_and_counter_restart(self):
        for n in range(1,6):
            self.snap(n, flows(n))
        pm = Path("sys/bus/platform/devices/4f5500000.pon/pm_counters")
        path = self.root / "2" / pm
        path.write_bytes(path.read_bytes()[:-1])
        (self.root / "4" / pm).write_bytes((self.root / "1" / pm).read_bytes())
        data = self.sample(5)
        for n in (2,3,4):
            self.assertEqual(data[n,"lan4","down"]["pm_bytes"], "NA")
            self.assertEqual(data[n,"lan4","down"]["bytes"], "400")
        self.assertEqual(data[5,"lan4","up"]["pm_bytes"], "48")

    def test_udp_roaming_and_ambiguity(self):
        udp = CT.replace("tcp 6", "udp 17 155").replace("[HW_OFFLOAD]", "[OFFLOAD]")
        for n in range(1, 5):
            source = flows(n).replace(" 1 6 ", " 1 17 ").replace("lan4","lan1" if n==1 else "lan3")
            self.snap(n, source, udp if n<4 else udp*2)
        data = self.sample(4)
        self.assertEqual(data[2,"lan3","down"]["bytes"], "NA")
        self.assertEqual(data[3,"lan3","down"]["bytes"], "400")
        self.assertEqual(data[3,"lan3","up"]["ct_sw"], "1")
        self.assertEqual(data[4,"lan3","up"]["matched"], "NA")

    def sysfs(self, n, *, index=8, queue=3, paths=1):
        pon = "sys/bus/platform/devices/4f5500000.pon/"
        net = "sys/bus/platform/devices/4f4300000.ethernet/"
        self.put(n,"tmp/sysinfo/board_name","tianyi,tyfza1-2p5g\n")
        self.put(n,net+"lan_dq_programmed",
                 "ni dq attempts mbps burst_256b rc\n0 8 0 0 0 0\n1 9 5 1000 6 0\n"
                 "2 10 2 1000 6 -110\n3 11 0 0 0 0\n4 12 1 2500 6 0\n")
        self.put(n,net+"pon_deepq","configured=1 memory=ABCDEF buffers_per_pool=512 puc_enable=000000ff\n")
        self.put(n,pon+"mac","prepared=1 protocol=xgpon activation=O5 hardware_state=3 onu_id=99999\n")
        self.put(n,pon+"fe",f"available=1 enabled=1 flows=92 counter_slots=32 counted_flows=32 rejected={n*3}\n")
        self.put(n,pon+"puc","configured=1 error=0 backpressure=80000001\nport0=ABCDEF\n")
        self.put(n,pon+"pdc","configured=1 error=0\nindex=31 destination=24 bypass=0 pol_id=31\n")
        self.put(n,pon+"data_path",f"configured=1 error=0 paths={paths} session=99999 profiles=0\n"
                 f"gem=99999 index={index} alloc=99999 tcont=1 queue={queue} vlan=41 multicast=0 downstream_pbits=ff ipv4_groups={REMOTE}\n")
        for dev in ("lan1", "lan2", "lan3", "lan4", "pppoe-wan","pon0"):
            path = "sys/class/net/"+dev+"/"
            self.put(n,path+"carrier","1\n" if dev!="lan4" else "0\n")
            self.put(n,path+"speed", "2500\n" if dev=="lan1" else "1000\n")
            self.put(n,path+"duplex","full\n")
            for key,val in (("tx_bytes",20),("tx_errors",1),("tx_dropped",3),("rx_bytes",300),
                            ("rx_errors",8),("rx_crc_errors",6),("rx_dropped",4)):
                self.put(n,path+"statistics/"+key,str(N+n*val)+"\n")
        self.put(n,"proc/stat","cpu 1 2 3 4 5 6 7 8 9 0\n"+"".join(
            f"cpu{i} {n*i} 0 {5*n} {n*(92-i)} 0 0 {3*n} 0 {3*n} 0\n" for i in range(4)))
        self.put(n,"proc/softirqs",f"NET_RX: {n} 2 3 4\n NET_TX: 5 6 {n*3} 0\n")
        self.put(n,"proc/net/softnet_stat",f"ffaabbcc {n*2:08x} {n*16:08x} 00000\n")
        self.put(n,"mock/upnp","1\n")
        self.put(n,"mock/sw","1\n")
        self.put(n,"mock/hw","1\n")
        self.put(n,"mock/fw",f"""table inet fw4 {{ # handle 5
    flowtable ft {{ # handle 1
        flags offload
    }}
    chain forward {{ # handle 10
        meta l4proto {{ tcp, udp }} flow add @ft # handle 22
        jump upnp_forward comment "Hook into miniupnpd forwarding chain" # handle 23
    }}
    chain srcnat_wan {{
        meta nfproto ipv4 fullcone comment "!fw4: Apply wan Full Cone SNAT" # handle 24
    }}
    chain dstnat_wan {{
        meta nfproto ipv4 fullcone comment "!fw4: Apply wan Full Cone DNAT" # handle 25
    }}
    chain openclash {{
        ip saddr {CLIENT} ct mark 0x1234abcd counter packets {N+2*n} bytes {N+5*n} redirect to :7892 comment "dummy_password" # handle 300
        counter packets {n*11} bytes {n*900} return # handle 400
    }}
}}\n""")

    def test_new_firmware_all_interfaces(self):
        for n in range(1,4):
            self.snap(n,flows(n)); self.sysfs(n)
            self.put(n,"sys/kernel/debug/rtl9617c-fe/flows_dq",HEADER.rstrip()+" deep_queue\n"+
                     UP + f"0 {55*n} {4*n} 0 0 1234abcd 0\n"+
                     DOWN.replace(" 1 2 123 0 1 6 "," 8 0 123 0 2 6 ") + f"1 {300*n} {4*n} 0 0 1234abcd 1\n")
        d = self.sample(3)
        last=d[3,"lan4","down"]
        for k,val in (("matched",1),("dpid",0),("pol_id",8),("bytes",300),("age_gt1",1),
                      ("dq_enabled",1),("gem41_index",8),("gem41_matched",1),("gem41_queue",3),
                      ("gem41_paths",1),("gem_ready",1),("dq_ready",1),("dq_pool_buffers",512),
                      ("dq_puc_enable",255),("fe_enabled",1),("fe_rejected",3),("fe_counted",32),
                      ("o5",1),("puc_ready",1),("puc_bp_word",2147483649),("pdc_error",0),
                      ("pdc_gem41_to_fe","NA"),("net_drop",3),("net_errors",1),("net_bytes",20),
                      ("ppp_bytes",300),("pon0_bytes",300),("carrier",0),("full_duplex","NA"),
                      ("link_mbps","NA"),("attempts",0),("programmed_mbps","NA"),("shaper_rc","NA"),
                      ("cpu0_pct","8.0"),("busiest_pct","11.0"),("softirq_pct","3.0"),("net_tx_irq",3),
                      ("net_rx_irq",1),("softnet_squeeze",16),("softnet_drop",2),("fw_sample",1),
                      ("ft_add",1),("fullcone_snat",1),("fullcone_dnat",1),("ft_hw",1),
                      ("oc_chains",1),("oc_metered",1),("oc_packets",4),("oc_bytes",10),
                      ("upnp_running",1),("upnp_hooks",1),("ct_marked",0),("ct_proxy_candidate",0)):
            self.assertEqual(last[k],str(val),k)
        self.assertEqual(d[3,"lan4","up"]["dq_enabled"],"0")
        self.assertEqual(d[3,"lan4","up"]["net_crc_errors"],"6")
        self.assertEqual(d[3,"lan4","up"]["ppp_bytes"],"20")
        self.assertEqual(d[2,"lan4","up"]["uci_hw"],"NA")
        self.assertEqual(d[2,"lan4","up"]["puc_ready"],"NA")
        self.assertEqual(d[3,"lan2","up"]["shaper_rc"],"-110")
        self.assertEqual(d[3,"lan2","up"]["programmed_mbps"],"NA")
        for lan,ni,mbps in (("lan1",4,2500),("lan3",1,1000)):
            row=d[3,lan,"down"]
            self.assertEqual([row[x] for x in ("ni","lan_dq","attempts","programmed_mbps","burst_256b",
                             "link_mbps","full_duplex")],list(map(str,[ni,ni+8,1 if ni==4 else 5,mbps,6,mbps,1])))

    def test_fixed_peer_or_all_ports(self):
        extra=CT.replace("65001","64000").replace("45678","47777")
        other=CT.replace(REMOTE,"203.0.113.12").replace("45678","49998")
        shell=CT.replace(REMOTE,"192.0.2.1").replace("65001","22").replace("45678","46666").replace("33333","32111")
        for n in (1,2):
            self.snap(n,flows(n),CT+extra+other+shell)
        env={"SSH_CONNECTION":f"{CLIENT} 32111 192.0.2.1 22"}
        self.assertEqual(self.sample(2,port="0",remote=REMOTE)[2,"lan4","up"]["ct"],"2")
        self.assertEqual(self.sample(3,port="0",env_extra=env)[2,"lan4","up"]["ct"],"3")
        x=self.sample(3,remote=REMOTE)[2,"lan4","up"]
        self.assertEqual((x["matched"],x["ct"],x["dq_enabled"]),("1","1","NA"))
        self.assertEqual(self.sample(3,remote="203.0.113.12")[2,"lan4","up"]["matched"],"0")

    def test_oc_redirect_and_rule_replacement(self):
        for n in range(1,4):
            self.snap(n,"",CT.replace(f"src={REMOTE} dst={WAN} sport=65001","src=192.0.2.1 dst=192.0.2.4 sport=7892").replace("mark=0","mark=4"))
            self.sysfs(n)
        f=self.root/"3/mock/fw"
        f.write_text(f.read_text().replace("handle 300","handle 301"))
        d=self.sample(3)
        for n in (1,2,3):
            down=d[n,"lan4","down"]
            self.assertEqual([down[k] for k in ("ct_marked","ct_reply_changed","ct_proxy_candidate","oc_bytes")],["1","1","1","NA"])
        f.write_text("table inet fw4 {\nchain forward {\n }\n}\n")
        x=self.sample(3)[3,"lan4","up"]
        self.assertEqual([x[k] for k in ("fullcone_snat","fullcone_dnat","ft_hw","oc_chains","ct_proxy_candidate")],["0","0","0","0","NA"])

    def test_lan3_limited_counter_evidence(self):
        for n in range(1,4):
            lines=[]; ct=[]
            for i in range(51):
                def move(s):
                    return s.replace("lan4","lan3").replace("33333",str(11000+i)).replace("45678",str(13000+i))
                ct.append(move(CT) if i<46 else move(CT).replace("[HW_OFFLOAD]",""))
                if i>=46: continue
                lines.append(move(UP)+"- - - - - 12345678 1\n")
                line=move(DOWN.replace(" 1 2 123 0 1 6 "," 8 1 123 0 2 6 "))
                lines.append(line+(f"{i} {60*n} {4*n} 0 0 12345678 1\n" if i<3 else "- - - - - 12345678 1\n"))
            self.snap(n,"","".join(ct)); self.sysfs(n)
            self.put(n,"sys/kernel/debug/rtl9617c-fe/flows_dq",HEADER.rstrip()+" deep_queue\n"+"".join(lines))
        x=self.sample(3)[2,"lan3","down"]
        self.assertEqual([x[k] for k in ("ct","ct_hw","matched","paired","slotted","stable","active","dq_enabled",
                         "coverage_pct","paired_active","bytes","gem41_matched","age_gt1")],
                         ["51","46","46","46","3","3","3","46","6.5","NA","180","46","46"])

    def test_missing_fe_or_pm(self):
        for n in (1,2,3):
            self.snap(n,flows(n))
        (self.root/"2/sys/kernel/debug/rtl9617c-fe/flows").unlink()
        d=self.sample(3)
        x=d[2,"lan1","up"]
        self.assertEqual([x[k] for k in ("ct","ct_ok","fe_ok","paired","bytes","pm_bytes")],["1","1","0","NA","NA","3"])
        self.assertEqual(d[3,"lan4","down"]["bytes"],"NA")

    def test_wifi_roam_and_bad_header(self):
        for n in range(1,5):
            f=flows(n).replace("lan4","phy1-ap0")
            if n==3:
                f=f.replace("pon0 phy1-ap0","pon0 phy0-ap0")
            self.snap(n,f)
        self.put(4,"sys/kernel/debug/rtl9617c-fe/flows_dq",HEADER.rstrip()+" unexpected\n")
        d=self.sample(4)
        self.assertEqual(d[2,"wifi","down"]["paired_active"],"1")
        self.assertEqual(d[2,"wifi","down"]["pm_bytes"],"NA")
        self.assertEqual(d[3,"wifi","down"]["paired"],"0")
        self.assertEqual(d[3,"wifi","down"]["bytes"],"NA")
        self.assertEqual(d[4,"wifi","up"]["fe_ok"],"0")

    def test_unavailable_and_board_mapping(self):
        for n in (1,2,3):
            self.snap(n,flows(n)); self.sysfs(n,index=31,paths=(2 if n==1 else 1))
            self.put(n,"tmp/sysinfo/board_name","tianyi,tyfza1\n")
        d=self.sample(3)
        self.assertEqual(d[1,"lan1","down"]["gem41_paths"],"NA")
        self.assertEqual(d[1,"lan1","down"]["pdc_gem41_to_fe"],"NA")
        self.assertEqual(d[3,"lan1","down"]["pdc_gem41_to_fe"],"1")
        self.assertEqual(d[3,"lan1","down"]["ni"],"3")
        self.assertEqual(d[3,"lan1","down"]["gem41_matched"],"0")

    def test_bad_input_and_timestamps(self):
        for kwargs in (dict(port="0;true"),dict(port="08"),dict(port="65536"),dict(remote=""),
                       dict(phase="x"),dict(remote="1.2.3.4;id"),dict(remote="0.2.01.6"),dict(client="8.8.8.88a"),
                       dict(env_extra={"MOCK_SNAPSHOTS":"/tmp/bad$(id)"})):
            self.sample(3,rc=2,**kwargs)
        self.snap(1,flows(1)); self.put(1,"mock/epoch","dummy_password")
        self.sample(3,rc=1)

    def test_real_sampler_timing_command_in_mock(self):
        # The firmware does not support fractional arguments for BusyBox sleep.
        # Exercise the non-mocked scheduling branch with mock data and a stub
        # ucode binary checking its argv. Real-world wait times are not used.
        for n in (1,2,3):
            self.snap(n,flows(n))
        calls=self.root/"waits"
        code=self.root/"ucode"
        code.write_text("""#!/bin/sh
[ "$#" = 2 ] && [ "$1" = "-e" ] || exit 1
echo "$2" >> "$MOCK_SNAPSHOTS/waits"
""")
        code.chmod(0o700)
        code=SCRIPT.read_text().replace('if (mock=="" && n_sample<=duration)', 'if (n_sample<=duration)')
        self.sample(3, script=code)
        self.assertEqual(calls.read_text().splitlines(),["sleep(1000)", "sleep(1000)"])

    def test_faulty_shaper_and_incomplete_gem_attributes(self):
        root="sys/bus/platform/devices"
        for n in (1,2,3):
            self.snap(n,flows(n))
            self.sysfs(n,index=31)
            for path,key,value in (
                ("4f4300000.ethernet/lan_dq_programmed","4 12 1 2500 6 0","4 12 1 2500 6 0\n4 12 1 1000 6 0"),
                ("4f5500000.pon/data_path","downstream_pbits=ff","downstream_pbits=??"),
            ):
                p=self.root/str(n)/root/path
                p.write_text(p.read_text().replace(key,value))
            fw=self.root/str(n)/"mock/fw"
            fw.write_text(fw.read_text().replace("flow add @ft","flow offload @ft"))
        data=self.sample(3)[3,"lan1","down"]
        self.assertEqual(data["programmed_mbps"],"NA")
        self.assertEqual(data["gem41_matched"],"NA")
        self.assertEqual(data["gem41_paths"],"NA")
        self.assertEqual(data["ft_add"],"1")

    def test_pppoe_exact_ingress_devices(self):
        originals={}
        for n in range(1,4):
            self.snap(n,flows(n))
            self.sysfs(n)
            originals[n]=(self.root/str(n)/"mock/fw").read_text()
        for listing, want in [
            ('"pon0", "br-lan.20", "pon0.41"', ("1","1","1")),
            ('"br-lan.20", "pon0.41"', ("0","1","1")),
            ('lan4, pon0', ("1","0","0")),
            ('"pon0.410", "br-lan.200", "vpon0"', ("0","0","0")),
            (None, ("NA","NA","NA")),
        ]:
            for n in range(1,4):
                fw=self.root/str(n)/"mock/fw"
                mark="flags offload"
                data=originals[n]
                if listing is not None:
                    data=data.replace(mark, "devices = { " + listing + " }\n        " + mark)
                fw.write_text(data)
            rows=self.sample(3)
            for n in range(1,4):
                got=tuple(rows[n,"lan4","down"][key] for key in ("ft_pon0","ft_pon41","ft_lan20"))
                self.assertEqual(got,want if n!=2 else ("NA","NA","NA"))

    def test_hardware_error_word_order(self):
        for n in (1,2,3):
            self.snap(n,flows(n))
            pm=self.root/str(n)/"sys/bus/platform/devices/4f5500000.pon/pm_counters"
            buf=bytearray(pm.read_bytes())
            for port in range(1,5):
                for index in (1,10,11):
                    struct.pack_into(">Q",buf,304*port+8+8*index,N+n*(index+port))
            pm.write_bytes(buf)
        data=self.sample(3)
        for port in range(1,5):
            for direction in ("up","down"):
                x=data[2,f"lan{port}",direction]
                self.assertEqual([x[k] for k in ("pm_rx13","pm_tx7","pm_rx8")],
                                 list(map(str,[1+port,10+port,11+port])))

    def test_arguments(self):
        self.sample(1, rc=2)
        self.sample(2, client="192.0.2.999", rc=2)


if __name__ == "__main__":
    unittest.main()
