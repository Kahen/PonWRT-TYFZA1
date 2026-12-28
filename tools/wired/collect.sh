#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# TYFZA1. Stream numeric CSV only; do not mount debugfs, open a capture,
# alter policy, reset counters, save raw records, or write to the device.
export LC_ALL=C
usage() {
    echo 'Usage: sh collect.sh CLIENT_IPV4 PORT_OR_0 SECONDS idle|mixed|down|up [SERVER_IPV4]' >&2
    exit 2
}
[ "$#" -eq 4 ] || [ "$#" -eq 5 ] || usage
case "$1" in ''|*[!0-9.]*) usage;; esac
case "$2" in ''|0?*|*[!0-9]*) usage;; esac
case "$3" in ''|0*|*[!0-9]*) usage;; esac
case "$4" in idle|mixed|down|up) ;; *) usage;; esac
if [ "$#" -eq 5 ]; then case "$5" in ''|*[!0-9.]*) usage;; esac; fi
[ "${#1}" -le 15 ] && [ "${#2}" -le 5 ] && [ "${#3}" -le 3 ] && [ "${#5}" -le 15 ] || usage
[ "$2" -le 65535 ] && [ "$3" -ge 2 ] && [ "$3" -le 300 ] || usage
# Test fixtures, only absolute paths limited to safe characters in shell commands.
case "${MOCK_SNAPSHOTS:-}" in *[!A-Za-z0-9_./-]*) usage;; /*|'') ;; *) usage;; esac

exec awk -v ip="$1" -v port="$2" -v duration="$3" -v phase="$4" -v server="${5:-}" \
    -v mock="${MOCK_SNAPSHOTS:-}" '
function ipv4(ip,    v,i) {
    if (split(ip,v,/[.]/)!=4) return 0
    for (i=1;i<=4;i++) if (v[i]!~/^(0|[1-9][0-9]?[0-9]?)$/ || v[i]>255) return 0
    return 1
}
function first(path,    rc,line) {
    rc=(getline line < path); close(path)
    return rc==1 ? line : "NA"
}
function uint(s) { return s~/^[0-9]+$/ ? s : "NA" }
function clock_s(    a) {
    split(first(root "/proc/uptime"),a)
    if (a[1]!~/^[0-9]+([.][0-9]+)?$/) exit 1
    return a[1]
}
# Scalar read-only commands. All commands are constants; none interpolate IPs or ports.
function query(cmd,fixture,    rc,line) {
    if (mock!="") return first(root "/mock/" fixture)
    cmd=cmd " 2>/dev/null"
    rc=(cmd | getline line); if (close(cmd)!=0) return "NA"
    return rc==1 ? line : "NA"
}
function fields(line,a,    n,f,i,kv) {
    delete a
    n=split(line,f)
    for (i=1;i<=n;i++) if (split(f[i],kv,"=")==2) a[kv[1]]=kv[2]
}
function rawhex(x,    i,n) {
    if (!length(x) || length(x)>8 || x!~/^[a-fA-F0-9]+$/) return "NA"
    for (i=1;i<=length(x);i++) n=n*16+index("0123456789abcdef",tolower(substr(x,i,1)))-1
    return sprintf("%.0f",n)
}
# Decimal chunks keep low digits above 2^53. A decrease or excessive delta means unknown.
function diff(a,b,    i,j) {
    if (a!~/^[0-9]+$/ || b!~/^[0-9]+$/) return -1
    i=length(a)-9; j=length(b)-9
    return ((i>0?substr(a,1,i):0)-(j>0?substr(b,1,j):0))*1000000000 + \
           (substr(a,i>0?i+1:1)-substr(b,j>0?j+1:1))
}
function number(x) { return x<0 || x>9007199254740991 ? "NA" : sprintf("%.0f",x) }
function delta(key,val,    x) {
    x=diff(val,cumulative[key])
    cumulative[key]=val
    return number(x)
}
# Strictly allow-list generated output. No raw strings from the OS are passed through.
function csv(name,    i,n,k,result,keys) {
    n=split(name,keys)
    for(i=1;i<=n;i++) {
        k=keys[i]
        result=result "," (v[k]~/^-?[0-9]+([.][0-9]+)?$/ ? v[k] : "NA")
    }
    return result
}
function header() {
    fixed="sample epoch_s start_s fe_start_s pm_start_s end_s phase lan direction"
    feCols="ct ct_hw ct_sw fe_errors matched slotted stable coverage_pct bytes packets drop_bytes drop_packets"
    feCols=feCols " pm_bytes pm_packets active paired paired_stable paired_active dq_enabled"
    feCols=feCols " age_gt1 dpid pol_id gem41_matched fe_ok ct_ok ct_tcp ct_marked ct_reply_changed ct_proxy_candidate"
    lanCols="pm_mbps pm_rx13 pm_rx8 pm_tx7 ni carrier link_mbps full_duplex lan_dq attempts programmed_mbps burst_256b shaper_rc"
    lanCols=lanCols " net_bytes net_packets net_errors net_drop net_crc_errors pon0_bytes ppp_bytes"
    cpuCols="cpu0_pct cpu1_pct cpu2_pct cpu3_pct busiest_pct softirq_pct net_rx_irq net_tx_irq softnet_drop softnet_squeeze"
    ponCols="o5 ppp_carrier fe_enabled fe_total fe_slots fe_counted fe_rejected gem_ready gem_paths gem41_paths gem41_queue gem41_index"
    ponCols=ponCols " dq_ready dq_pool_buffers dq_puc_enable puc_ready puc_error puc_bp_word pdc_ready pdc_error pdc_gem41_to_fe"
    fwCols="fw_sample uci_sw uci_hw ft_hw ft_add ft_pon0 ft_pon41 ft_lan20 fullcone_snat fullcone_dnat upnp_hooks upnp_running oc_chains oc_metered oc_packets oc_bytes"
    columns=feCols " " lanCols " " cpuCols " " ponCols " " fwCols
    names=fixed " " columns; gsub(" ",",",names); print names
}
# Read actual nft state only at the endpoints and every 5th interval.
# Terse listing excludes set elements. Discard raw chains and rules in memory.
function firewall(    cmd,f,rc,line,chain,oc,i,q,mode,target,n,x,j,key,rule,count,bytes,nt,pk,by,ok,mark,ruleid,full,seen,up,packet,tail,ft_hw,ft_add,fc_s,fc_d,hooks,listed) {
    v["fw_sample"]=0
    if (n_sample!=1 && n_sample!=duration+1 && (n_sample-1)%5) return
    q=sprintf("%c",39)
    v["uci_sw"]=query("uci -q get " q "firewall.@defaults[0].flow_offloading" q,"sw")
    v["uci_hw"]=query("uci -q get " q "firewall.@defaults[0].flow_offloading_hw" q,"hw")
    v["upnp_running"]=mock!="" ? first(root "/mock/upnp") : (system("pidof miniupnpd >/dev/null 2>&1")==0 ? 1 : 0)
    cmd=mock!="" ? "cat " root "/mock/fw 2>/dev/null" : "nft -n -a -t list table inet fw4 2>/dev/null"
    delete proxyPort; delete terminal; delete fresh; delete seen
    proxyVisible=0
    v["fw_sample"]=1
    while ((rc=(cmd | getline line))>0) {
        sub(/^[ \t]+/,"",line)
        if (line~/^table inet fw4 [\{]/) { full=1; continue }
        if (line~/^chain / || line~/^flowtable /) {
            split(line,f); chain=f[2]; mode=f[1]
            oc=(mode=="chain" && tolower(chain)~/^openclash([_-]|$)/)
            if (oc) nt++
            continue
        }
        if (line~/^[}]/) { chain=mode=""; oc=0; continue }
        if (mode=="flowtable" && chain=="ft") {
            if (line~/flags[ \t]+offload/) ft_hw=1
            if (line~/^devices[ \t]*=[ \t]*[{].*[}]/) {
                sub(/^devices[ \t]*=[ \t]*[{]/,"",line)
                sub(/[}].*$/,"",line)
                n=split(line,f,",")
                for (i=1;i<=n;i++) {
                    gsub(/^[ \t]+|[ \t]+$/,"",f[i])
                    gsub(/^"|"$/,"",f[i])
                    hooks[f[i]]=1
                }
                listed=1
            }
            continue
        }
        if (mode!="chain") continue
        ruleid=""
        if (line ~ /# handle [0-9]+$/) { split(line,f); ruleid=f[length(f)] }
        sub(/[ \t]+comment .*/,"",line)
        if (chain=="forward" && line~/flow (add|offload) @ft([ \t]|$)/) ft_add=1
        if (line~/(^|[ \t])fullcone([ \t]|$)/) {
            if (chain~/^srcnat_/) fc_s++
            if (chain~/^dstnat_/) fc_d++
        }
        if (line~/jump upnp_(pre|post)routing([ \t]|$)/ || line~/jump upnp_forward([ \t]|$)/) up++
        if (!oc || line!~/(^|[ \t])(redirect|tproxy)([ \t]|$)/) continue
        n=split(line,f); pk=by=""
        for(i=1;i<=n;i++) {
            if (f[i]=="to" && f[i+1]~/^:[0-9]+$/) proxyPort[substr(f[i+1],2)]=1
            if (f[i]=="counter" && f[i+1]=="packets" && f[i+3]=="bytes") { pk=f[i+2]; by=f[i+4] }
        }
        if (ruleid=="" || pk!~/^[0-9]+$/ || by!~/^[0-9]+$/) continue
        sub(/counter packets [0-9]+ bytes [0-9]+/,"counter",line)
        key=chain SUBSEP ruleid SUBSEP line
        terminal[key]=pk " " by
    }
    ok=(close(cmd)==0 && rc==0 && full)
    if (!ok) { delete previousOC; delete proxyPort; return }
    proxyVisible=length(proxyPort)>0
    v["ft_hw"]=ft_hw+0; v["ft_add"]=ft_add+0
    if (listed) {
        v["ft_pon0"]=hooks["pon0"]+0
        v["ft_pon41"]=hooks["pon0.41"]+0
        v["ft_lan20"]=hooks["br-lan.20"]+0
    }
    v["fullcone_snat"]=fc_s+0; v["fullcone_dnat"]=fc_d+0
    v["upnp_hooks"]=up+0; v["oc_chains"]=nt+0; v["oc_metered"]=length(terminal)
    ok=(length(terminal)>0 && length(terminal)==length(previousOC))
    for (key in terminal) {
        if (!(key in previousOC)) { ok=0; break }
        split(terminal[key],f); split(previousOC[key],x)
        for (i=1;i<=2;i++) {
            j=diff(f[i],x[i]); if (j<0) ok=0; fresh[i]+=j
        }
    }
    if (ok) { v["oc_packets"]=number(fresh[1]); v["oc_bytes"]=number(fresh[2]) }
    delete previousOC
    for (key in terminal) previousOC[key]=terminal[key]
}
function tuple(i) {
    return $4 "|" substr($i,5) ":" substr($(i+2),7) "|" substr($(i+1),5) ":" substr($(i+3),7)
}
function conntrack(    i,j,a,b,pair,x,y) {
    if ($1!="ipv4" || ($3!="tcp" && $3!="udp")) return
    for (i=5;i<=NF && $i!~/^src=/;i++);
    if ($i!="src=" ip) return
    if ($(i+1)!~/^dst=/ || $(i+2)!~/^sport=/ || $(i+3)!~/^dport=/) { ct_bad=1; return }
    if (port+0 && $(i+3)!="dport=" port) return
    if (server!="" && $(i+1)!="dst=" server) return
    if ($3=="tcp" && ip==ssh[1] && $(i+2)=="sport=" ssh[2] && $(i+1)=="dst=" ssh[3] && $(i+3)=="dport=" ssh[4]) return
    for (j=i+4;j<=NF && $j!~/^src=/;j++);
    if (j+3>NF || $(j+1)!~/^dst=/ || $(j+2)!~/^sport=/ || $(j+3)!~/^dport=/) { ct_bad=1; return }
    ct++; if ($3=="tcp") tcp++
    if (/\[HW_OFFLOAD\]/) hw++; else if (/\[OFFLOAD\]/) sw++
    if (/ mark=[1-9][0-9]*/) marked++
    if (substr($(i+1),5)!=substr($j,5) || substr($(i+3),7)!=substr($(j+2),7)) {
        changed++
        if (substr($(j+2),7) in proxyPort) cand++
    }
    a="up|" tuple(i); b="down|" tuple(j); pair=a "|" b
    if (a in pairs || b in pairs) { ct_bad=1; return }
    pairs[a]=pairs[b]=pair
}
function unique(a,k,x) {
    if (!(k in a)) a[k]=x
    else if (a[k]!=x) a[k]="NA"
}
function flow(    d,lan,k,f,j,id,route,dq,iface) {
    if (/error=/) errors++
    if ($2=="pon0") { d="down"; iface=$3 }
    else if ($3=="pon0") { d="up"; iface=$2 }
    else return
    if (iface~/^lan[1-4]$/) lan=iface
    else if (iface~/^(phy[0-9]+-ap[0-9]+|wlan[0-9]+)$/) lan="wifi"
    else return
    k=d "|" $9 "|" $10 "|" $11
    if (!(k in pairs)) return
    if (++seen[k]>1 || $1!~/^[0-9]+$/ || $4!~/^[0-9]+$/ || $5!~/^[0-9]+$/ || $8!~/^[0-9]+$/) { bad=1; return }
    f=lan "," d
    matched[f]++
    if ($8>1) raised[f]++
    unique(dpid,f,$5); unique(pol,f,$4)
    if (d=="down" && ($4 in idx41)) linked[f]++
    # Directly observe bit 7 in flows_dq. Never derive it from the interface word.
    dq="NA"
    if ($12!~/^error=/) {
        if (NF!=17+ext || (ext && $18!~/^[01]$/)) { bad=1; return }
        if (ext) { dq=$18; dqsum[f]+=dq }
    } else dqmiss[f]=1
    if (++legs[iface,pairs[k]]==2) paired[lan]++
    if ($12=="-" || $12~/^error=/) return
    if ($12!~/^[0-9]+$/ || $12>=32 || ++slots[$12]>1) { bad=1; return }
    for (j=13;j<=16;j++) if ($j!~/^[0-9]+$/) { bad=1; return }
    slotted[f]++
    id=f "|" iface "|" pairs[k] "|" $1 "|" $4 "|" $5 "|" $6 "|" $7 "|" $12 "|" $17 "|" dq
    cur[id]=$13 " " $14 " " $15 " " $16
    connection[id]=iface "|" pairs[k]
}
function compare(    k,a,b,j,x,f,ok,lan) {
    delete stable; delete sums
    delete active; delete both; delete growing; delete stable_legs; delete active_legs
    if (bad) delete cur
    for (k in cur) if (k in prev) {
        split(cur[k],a); split(prev[k],b); ok=1
        for (j=1;j<=4;j++) if ((x[j]=diff(a[j],b[j]))<0) ok=0
        if (!ok) continue
        f=substr(k,1,index(k,"|")-1)
        lan=substr(f,1,index(f,",")-1)
        stable[f]++
        if (++stable_legs[lan,connection[k]]==2) both[lan]++
        if (x[1]>0 && x[2]>0) {
            active[f]++
            if (++active_legs[lan,connection[k]]==2) growing[lan]++
        }
        for (j=1;j<=4;j++) sums[f,j]+=x[j]
    }
    delete prev
    for (k in cur) prev[k]=cur[k]
}
function scan(    path,rc,h,line) {
    ct=hw=sw=bad=ct_bad=errors=ext=tcp=changed=marked=cand=0
    delete pairs; delete seen; delete matched; delete slotted; delete cur
    delete slots; delete legs; delete paired; delete connection; delete raised
    delete dpid; delete pol; delete linked; delete dqsum; delete dqmiss
    start=clock_s()
    path=root "/proc/net/nf_conntrack"
    while ((rc=(getline < path))>0) conntrack()
    close(path)
    if (rc<0) ct_bad=1
    v["ct_ok"]=1-ct_bad
    if (!ct_bad) {
        v["ct"]=ct; v["ct_hw"]=hw; v["ct_sw"]=sw; v["ct_tcp"]=tcp
        v["ct_marked"]=marked; v["ct_reply_changed"]=changed
        if (proxyVisible) v["ct_proxy_candidate"]=cand
    }
    fe=clock_s()
    path=root "/sys/kernel/debug/rtl9617c-fe/flows_dq"
    if ((getline line < path)>0) ext=1
    else { close(path); path=root "/sys/kernel/debug/rtl9617c-fe/flows"; line=""; getline line < path }
    h="hash input output pol_id dpid ingress_sid egress_sid age protocol source destination counter bytes packets drop_bytes drop_packets egress_word"
    if (ct_bad || line!=h (ext?" deep_queue":"")) bad=1
    if (!bad) while ((rc=(getline < path))>0) flow()
    close(path)
    if (rc<0) bad=1
    compare()
    v["fe_ok"]=1-bad
    if (!bad) v["fe_errors"]=errors
}
function pm_read(    cmd,words,i,q,rc) {
    pm=clock_s(); delete high; delete low
    # Record zero is EPON data and is deliberately skipped on ITU equipment.
    q=sprintf("%c",39)
    cmd="dd if=" pon "/pm_counters bs=304 skip=1 count=4 2>/dev/null | hexdump -v -e " q "8/1 \"%u \" \"\\n\"" q " 2>/dev/null"
    while ((rc=(cmd | getline))>0) {
        if (NF!=8) words=-1000
        high[words+0]=(($1*256+$2)*256+$3)*256+$4
        low[words+0]=(($5*256+$6)*256+$7)*256+$8
        words++
    }
    if (close(cmd)!=0 || rc<0 || words!=152) delete high
}
function pm_delta(k) {
    if (!(k in high) || !(k in oldh)) return "NA"
    return number((high[k]-oldh[k])*4294967296+(low[k]-oldl[k]))
}
function pm_save(    k) {
    delete oldh; delete oldl
    for (k in high) { oldh[k]=high[k]; oldl[k]=low[k] }
    last_pm=pm
}
function fe_columns(f,lan,d,    j) {
    v["matched"]=v["slotted"]=v["stable"]=v["coverage_pct"]=v["active"]="NA"
    v["paired"]=v["paired_stable"]=v["paired_active"]=v["dq_enabled"]="NA"
    v["age_gt1"]=v["dpid"]=v["pol_id"]=v["gem41_matched"]="NA"
    for (j=1;j<=4;j++) v[fe_counts[j]]="NA"
    if (bad) return
    v["matched"]=matched[f]+0; v["slotted"]=slotted[f]+0; v["stable"]=stable[f]+0
    if (matched[f]) v["coverage_pct"]=sprintf("%.1f",100*stable[f]/matched[f])
    if (stable[f]) {
        for (j=1;j<=4;j++) v[fe_counts[j]]=number(sums[f,j])
        v["active"]=active[f]+0
    }
    v["paired"]=paired[lan]+0; v["paired_stable"]=both[lan]+0
    if (both[lan]) v["paired_active"]=growing[lan]+0
    if (ext && !dqmiss[f]) v["dq_enabled"]=dqsum[f]+0
    v["age_gt1"]=raised[f]+0; v["dpid"]=dpid[f]; v["pol_id"]=pol[f]
    if (d=="down" && gem_ok) v["gem41_matched"]=linked[f]+0
}
function lan_columns(p,lan,d,    i,k,m,dir,ni,net,key,dx) {
    for (i=1;i<=nl;i++) v[lan_fields[i]]="NA"
    dx=d=="down"
    # For downlink look at LAN TX and WAN RX. These are whole-interface counters.
    dir=dx?"rx":"tx"
    if (p==1) {
        v["pon0_bytes"]=delta("pon0" dir,first(root "/sys/class/net/pon0/statistics/" dir "_bytes"))
        v["ppp_bytes"]=delta("ppp" dir,first(root "/sys/class/net/pppoe-wan/statistics/" dir "_bytes"))
    }
    if (p==5) return
    m=(p-1)*38
    k=m+4-dx
    v["pm_bytes"]=pm_delta(k); v["pm_packets"]=pm_delta(k+2)
    if (last_pm!="" && pm>last_pm && v["pm_bytes"]!="NA")
        v["pm_mbps"]=sprintf("%.3f",v["pm_bytes"]*8/(pm-last_pm)/1000000)
    v["pm_rx13"]=pm_delta(m+2); v["pm_rx8"]=pm_delta(m+12); v["pm_tx7"]=pm_delta(m+11)
    ni=p==1 ? ni1 : 4-p
    v["ni"]=ni
    if (ni in attempts) {
        v["attempts"]=attempts[ni]; v["lan_dq"]=shaper[ni]
        if (attempts[ni]>0) {
            v["shaper_rc"]=result[ni]
            if (!result[ni]) {
                v["programmed_mbps"]=rate[ni]; v["burst_256b"]=burst[ni]
            }
        }
    }
    net=root "/sys/class/net/" lan "/"
    v["carrier"]=uint(first(net "carrier"))
    if (v["carrier"]=="1") {
        v["link_mbps"]=uint(first(net "speed"))
        key=first(net "duplex")
        if (key=="full" || key=="half") v["full_duplex"]=(key=="full")
    }
    dir=dx?"tx":"rx"; net=net "statistics/" dir "_"
    for(i=1;i<=4;i++) {
        key=net_keys[i]
        v[out_keys[i]]=delta(lan dir key,first(net key))
    }
    if (!dx) v["net_crc_errors"]=delta(lan "crc",first(net "crc_errors"))
}
function load_shaper(    path,line,r) {
    delete attempts; delete shaper; delete rate; delete burst; delete result
    path=ni_path "/lan_dq_programmed"
    if ((getline line < path)>0 && line=="ni dq attempts mbps burst_256b rc")
        while ((r=(getline < path))>0) {
            if (NF!=6 || $1!~/^[0-4]$/ || ($1 in attempts) || $2!=8+$1 || $3!~/^[0-9]+$/ || $4!~/^[0-9]+$/ ||
                $5!~/^[0-9]+$/ || $6!~/^-?[0-9]+$/) { delete attempts; break }
            shaper[$1]=$2; attempts[$1]=$3; rate[$1]=$4; burst[$1]=$5; result[$1]=$6+0
        }
    if (r<0) delete attempts
    close(path)
}
function optics(    x,path,line,n,ok,count,j,sel,ni,a,b,choices,rc,q,hit,idx) {
    fields(first(pon "/mac"),x)
    if (x["activation"]~/^O[0-9]+$/) v["o5"]=(x["activation"]=="O5")
    v["ppp_carrier"]=uint(first(root "/sys/class/net/pppoe-wan/carrier"))
    fields(first(pon "/fe"),x)
    v["fe_enabled"]=x["enabled"]; v["fe_total"]=x["flows"]
    v["fe_counted"]=x["counted_flows"]; v["fe_slots"]=x["counter_slots"]
    v["fe_rejected"]=delta("fe_rejected",x["rejected"])
    fields(first(ni_path "/pon_deepq"),x)
    v["dq_ready"]=x["configured"]; v["dq_pool_buffers"]=x["buffers_per_pool"]
    v["dq_puc_enable"]=rawhex(x["puc_enable"])
    load_shaper()
    # data_path may be truncated to one sysfs page. Do not guess absent paths.
    delete idx41; gem_ok=0; path=pon "/data_path"
    if ((getline line < path)>0) {
        fields(line,x)
        v["gem_ready"]=x["configured"]; v["gem_paths"]=x["paths"]
        ok=(x["configured"]=="1" && x["paths"]~/^[0-9]+$/)
        while ((rc=(getline line < path))>0) {
            fields(line,x); n++
            if (x["index"]!~/^[0-9]+$/ || x["queue"]!~/^[0-9]+$/ || x["vlan"]!~/^[0-9]+$/ ||
                x["multicast"]!~/^[01]$/ || rawhex(x["downstream_pbits"])=="NA") ok=0
            if (x["vlan"]!=41 || x["multicast"]!="0" || rawhex(x["downstream_pbits"])+0==0) continue
            idx=x["index"]; idx41[idx]=1; count++
            unique(choices,"index",idx); unique(choices,"queue",x["queue"])
        }
        if (ok && rc==0 && n+0==v["gem_paths"]) {
            gem_ok=1; v["gem41_paths"]=count+0
            v["gem41_index"]=choices["index"]; v["gem41_queue"]=choices["queue"]
        }
    }
    close(path)
    # Read the normal sysfs status attributes only. Their indirect table queries
    # take locks, so sample them sparsely. The PDC sample is not exhaustive.
    if (v["fw_sample"]!=1) return
    fields(first(pon "/puc"),x)
    v["puc_ready"]=x["configured"]; v["puc_error"]=x["error"]
    v["puc_bp_word"]=rawhex(x["backpressure"])
    path=pon "/pdc"; sel=v["gem41_index"]
    if ((getline line < path)>0) {
        fields(line,x)
        v["pdc_ready"]=x["configured"]; v["pdc_error"]=x["error"]
        while ((getline line < path)>0) {
            fields(line,x)
            if (sel~/^[0-9]+$/ && x["index"]==sel && x["destination"]~/^[0-9]+$/ &&
                x["bypass"]~/^[01]$/ && x["pol_id"]~/^[0-9]+$/)
                v["pdc_gem41_to_fe"]=(x["destination"]=="24" && x["bypass"]=="0" && x["pol_id"]==sel)
        }
    }
    close(path)
}
function cpu(    path,c,i,a,b,t,idle,soft,count,busiest,j,rc,ok,percent,total,softsum,rx,tx,s,dropped,squeeze,x,y) {
    path=root "/proc/stat"; delete current_cpu
    while ((rc=(getline < path))>0) if ($1~/^cpu[0-3]$/ && NF>=9) {
        c=$1; t=0
        for(i=2;i<=9;i++) t+=$i
        idle=$5+$6; soft=$8
        current_cpu[c]=sprintf("%.0f %.0f %.0f",t,idle,soft)
        if (!(c in old_cpu)) continue
        split(old_cpu[c],a)
        t-=a[1]; idle-=a[2]; soft-=a[3]
        if (t<=0 || idle<0 || idle>t || soft<0 || soft>t) continue
        count++; total+=t; softsum+=soft
        percent=100*(t-idle)/t
        v[c "_pct"]=sprintf("%.1f",percent)
        if (percent>busiest) busiest=percent
    }
    close(path)
    delete old_cpu
    if (rc==0) for (c in current_cpu) old_cpu[c]=current_cpu[c]
    if (count>0) {
        v["busiest_pct"]=sprintf("%.1f",busiest)
        v["softirq_pct"]=sprintf("%.1f",100*softsum/total)
    }
    path=root "/proc/softirqs"
    while ((getline < path)>0) if ($1=="NET_RX:" || $1=="NET_TX:") {
        s=0
        for (i=2;i<=NF;i++) s+=$i
        if ($1=="NET_RX:") rx=sprintf("%.0f",s)
        else tx=sprintf("%.0f",s)
    }
    close(path)
    v["net_rx_irq"]=delta("net_rx",rx); v["net_tx_irq"]=delta("net_tx",tx)
    path=root "/proc/net/softnet_stat"; count=0; ok=1
    while ((rc=(getline < path))>0) {
        x=rawhex($2); y=rawhex($3)
        if (x=="NA" || y=="NA") ok=0
        dropped+=x; squeeze+=y; count++
    }
    close(path)
    ok=(ok && count && rc==0)
    v["softnet_drop"]=delta("dropped",ok?sprintf("%.0f",dropped):"NA")
    v["softnet_squeeze"]=delta("squeeze",ok?sprintf("%.0f",squeeze):"NA")
}
function rows(    p,d,lan,dir,stamp,block,f,tail,previous,ended) {
    # The ppp and pon totals are shared by all jacks, never sum them across rows.
    for (p=1;p<=5;p++) for (d=0;d<2;d++) {
        lan=(p==5?"wifi":"lan" p); dir=(d?"down":"up")
        f=lan "," dir
        fe_columns(f,lan,dir)
        v["pm_bytes"]=v["pm_packets"]="NA"
        lan_columns(p,lan,dir)
        if (p==1) wan[dir]=v["pon0_bytes"] " " v["ppp_bytes"]
        else { split(wan[dir],previous); v["pon0_bytes"]=previous[1]; v["ppp_bytes"]=previous[2] }
        block[p,d]=phase "," f csv(columns)
    }
    ended=clock_s()
    stamp=n_sample "," epoch "," start "," fe "," pm "," ended ","
    for (p=1;p<=5;p++) for (d=0;d<2;d++) print stamp block[p,d]
    fflush()
}
BEGIN {
    if (!ipv4(ip) || (server!="" && !ipv4(server))) exit 2
    split(ENVIRON["SSH_CONNECTION"],ssh)
    split("bytes packets drop_bytes drop_packets",fe_counts)
    split("bytes packets errors dropped",net_keys)
    split("net_bytes net_packets net_errors net_drop",out_keys)
    header(); nl=split(lanCols,lan_fields)
    for (n_sample=1;n_sample<=duration+1;n_sample++) {
        delete v
        root=mock!="" ? mock "/" n_sample : ""
        pon=root "/sys/bus/platform/devices/4f5500000.pon"
        ni_path=root "/sys/bus/platform/devices/4f4300000.ethernet"
        if (n_sample==1) {
            board=first(root "/tmp/sysinfo/board_name")
            ni1=board=="tianyi,tyfza1-2p5g"?4:(board=="tianyi,tyfza1"?3:"NA")
        }
        tick=clock_s()
        if (n_sample==1) origin=tick
        epoch=uint(query("date +%s","epoch"))
        if (epoch=="NA") exit 1
        firewall(); optics(); cpu(); scan(); pm_read(); rows(); pm_save()
        if (mock=="" && n_sample<=duration) {
            wait_s=origin+n_sample-clock_s()
            if (wait_s<0.05) { wait_s=0.05; origin=clock_s()+wait_s-n_sample }
            # Both TYFZA1 BusyBox builds accept only integer seconds.
            # ucode sleeps in milliseconds. Interpolate only a local integer.
            if (system(sprintf("ucode -e \"sleep(%.0f)\"",1000*wait_s))!=0) exit 1
        }
    }
}
'
