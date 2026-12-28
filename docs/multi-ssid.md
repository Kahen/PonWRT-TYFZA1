# TYFZA1 双频多 SSID 测试版

基线为 `tyfza1-0.9.5-i1rc3-fullcone` 的 `08a1bae3e120d4250bc47593cc7a9e53febbf307`。保留 Full Cone、PPPoE 流表及有线卸载逻辑。升级不会自动增加 SSID、拆分 LAN 或改写光口参数。

## 能力和边界

- 2.4 GHz 和 5 GHz 各支持一个主 AP 和一个副 AP，最多四个同时广播。使用普通 AP，保留默认 BSSID 分配。无需开启 802.11ax 非传输 BSSID 选项。
- 同一射频共用信道、带宽、信标间隔和 EDCA。首轮建议中国区 2.4 GHz 信道 1 HT20，5 GHz 室内信道 36 HE80。需要 DFS 的信道仍限单 AP，不能把第二个 AP 用作同频 STA 或 Mesh。
- 主 AP 保留原有硬件加速路径。副 AP 使用 mac80211 的软件加密和 Linux 转发，CPU 占用可能更高。AP 模式保留 MACID 127 给副 AP，两者合计最多分配 126 个对端 ID。同一客户端 MAC 不可同时登记在同一射频的两个 BSS。
- 删除或替换主 AP 时，hostapd 会重建这一频段，已连接客户端可能短暂断开。不同密码不会自动带来网络隔离。
- 这是实机候选版本。离线测试能覆盖接口、信标命令、加密认证和网桥配置，射频实际发射、芯片固件应答、吞吐量及硬件交换隔离需要在对应板型上复测。

## 在 LuCI 中绑定到不同 LAN 口

进入 **网络 → 无线**，在同一个射频旁选择 **添加**，设置模式为 **接入点 AP**，填写不同的 SSID 和密码。首轮可选 WPA2-PSK 与 CCMP。通过每个热点的 **网络** 选择逻辑接口。若仅需多个名称访问同一个网络，可以都选现有 LAN。

要把不同热点分别接到不同物理口，需要独立的网桥。下面是实测过的虚拟拓扑示例，设备不会自动套用。

| 无线接口示例 | 逻辑网络 | 网桥 | 直接成员 |
|---|---|---|---|
| 2.4 GHz 主 AP | port1 | br-p1 | lan1 |
| 2.4 GHz 副 AP | port4 | br-p4 | lan4 |
| 5 GHz 主 AP | port2 | br-p2 | lan2 |
| 5 GHz 副 AP | port3 | br-p3 | lan3 |

1. 用该设备自己的备份，保留一条有线管理路径。先只拿一个空闲口试验。不要把登录口、现用下级 AP 口或 IPTV 口从原网桥移走。
2. 在 **网络 → 接口 → 设备** 检查现有桥和 VLAN。以普通未打标签的空闲 lan4 为例，在同一批待应用更改里从原桥移出 lan4，新建桥设备 br-p4，端口只勾选 lan4。一个普通端口只能属于一个桥。已有 VLAN 过滤或 lan4.20 等子接口时，先核对实际 VLAN 成员关系，不要把承载其他业务的父口重复加入新桥。
3. 在 **网络 → 接口** 创建 port4，设备选 br-p4。只需桥接到外部网络时可用不配置协议，由该网络提供 DHCP。需要光猫提供路由时，使用独立且不重叠的子网，按需配 DHCP、防火墙区域和到 WAN 的转发。隔离网络需禁止跨区域转发并限制路由器管理访问。保留原 WAN、PON VLAN 和 PPPoE 配置。
4. 在副 AP 的 **网络** 中只选 port4。无线接口由 netifd 动态加入桥，避免手工写死 phy 映射。审阅待应用更改，使用 LuCI 带回滚的应用方式。两频段同类热点也可选同一网络。
5. 若显示未绑定，先看对应 AP 是否已启动，再查网桥。无线端未关联、SSID 没有广播、没有分配 IP 是三种不同现象。

## 验证和恢复

通过有线连接，在变更前后分别执行以下只读检查。第一条汇总 AP、信道、直接桥成员和已认证客户端数量，不输出 SSID、MAC 或密码。VLAN 子接口和交换芯片内部转发状态需另外核对。

```sh
tyfza1-wifi-status
iw dev
bridge link
bridge vlan show
logread | grep -E 'hostapd|Failed to add BSS|Resource busy|rtl_ax_ap' | tail -60
```

- 用手机或另一无线终端扫描两个频段，逐一验证不同的 BSSID、密码、正确地址池和网关。交叉使用错误密码应被拒绝。给两组同时发流，确认各自目标端口可达，未授权的跨桥单播、广播、DHCP 和管理访问不通。
- `secondary_started=1 role=1 cam=1 result=0` 表示驱动已提交副热点，信标上传没有完成 ACK。还需在另一设备上确认真实广播和数据收发。
- 先停用副 AP，再启用，复核主 AP、另一频段、端口、DHCP 和 WAN。若配置失败，撤销刚才的无线及网桥改动，恢复该设备变更前的配置，核对管理地址、原网桥和 PPPoE。不可混用两台设备的校准、认证或备份数据。
- 回退到原 RC3 前先移除多余的 AP 配置。原 RC3 每个频段只有一个主接口，保留双 AP 配置可能导致整个射频起不来。

## 实现与回归

原版两颗芯片共用的 add_interface 在已有 AP 时返回 EBUSY，5 GHz 另有限制一个接口的组合。新分支给副 AP 分配独立的 MBID、BSSID CAM 和自身 MACID。端口 0 仍由主 AP 控制。对端建立、聚合更新、速率反馈、信标和延迟回收按所属 AP 分流，失败时保留未确认的角色，避免旧回收命令污染新接口。无线加速的 PE 邮箱仍只保存主 AP 地址。OpenWrt 补丁防止重载时把副 AP 直接重命名为主 AP。

```sh
mkdir -p artifacts logs
python3 scripts/test_radio_multi_ap.py
python3 scripts/test_wifi_notifier.py
python3 scripts/test_wifi_offload_transaction.py
python3 scripts/test_wifi_station_release.py
```
