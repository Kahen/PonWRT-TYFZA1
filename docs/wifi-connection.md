# 追踪能看见热点却无法连接的问题

基线是公开的 [wifi2](https://github.com/Kahen/PonWRT-TYFZA1/releases/tag/tyfza1-0.9.5-i1rc3-fc-wifi2)。本补丁仅供诊断。它不改密码、加密方式、授权条件、网桥或加速准入。无需先换固件即可运行下列只读脚本。

## 采一次有效尝试

用已核对 SSH 指纹的管理电脑，在 `tools/wifi` 目录通过 POSIX shell 或 Windows cmd.exe 执行。示例用了虚构地址。将主机别名和终端在该 SSID 使用的当前 Wi-Fi MAC 换成实际值。手机常按 SSID 随机化 MAC。命令参数可能保留在本机历史或临时进程列表。

```sh
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes my-tyfza1 sh -s -- 20 02:11:22:33:44:66 < attempt.sh > attempt.txt
```

1. 通过有线管理路径操作，先确认目标频段、热点、客户端和 BSSID。一次只让一个终端尝试接入一个热点，避免自动漫游。采样开始几秒后发起一次连接，记录发起时间和手机报错。电脑本地命令在发送前即被拒绝时不能计作一次接入。
2. 分别标注主、副热点和频段。脚本只识别标准的 phyN-apN、wlanN 和实验用 secondary_N 接口。输出的接口列表在启动时获取。没有看到目标时先核实随机地址、目标频段及是否已经发起。不要粘贴完整 logread、无线配置、密码或备份。
3. 首先看 AP 是否 ENABLED。每个样本中 `seen` 是内核是否列出目标客户端，`auth` 是 802.11 认证，`assoc` 是关联，`authorized` 是受控端口是否已放行。约一秒一次的快照可能漏掉短暂状态。`NA` 表示不可用。起止日志只计算与目标地址相符的事件，需比较差值。日志轮转或历史记录淘汰会使差值失效。无新增日志也可能是日志级别不足。
4. `port=3` 表示桥端口处于转发状态。检查实际网络需要的桥及 VLAN 成员、DHCP 接口和地址池。桥名只保留两个已知名字，其他桥显示 other。已授权且有 Discover 无 Offer，优先排查 DHCP 监听、桥转发和 VLAN。出现 ACK 才有本轮服务器应答证据，旧的 `lease_rows` 不能证明本轮已拿到地址。地址正常后再查网关、DNS、转发和策略。主副 SSID 同桥时可能共用一个地址池，不能据此判断隔离。

## 仅本地驱动分支新增的 radio_join

每个无线设备的 `/sys/class/ieee80211/phy*/device/radio_join` 输出只读计数，原版没有该文件。它们是每个 BSS 所有客户端的合计。BSS 0/1 表示驱动主/副角色，不能仅按接口后缀推断。每项显示累计次数 count、该事件最近一次的无线设备内序号 seq、返回值或管理帧状态码 rc。比较同一次启动中的两份快照。重试会重复计数，多终端同时连接时无法还原某一终端的完整顺序。没有记录任何密钥、地址、帧正文或重放计数器。

| 观测 | 可验证的阶段 |
|---|---|
| auth_rx / auth_tx，assoc_rx / assoc_tx | 管理帧收取和准备提交。应答 rc 为 802.11 状态码。TX 不代表空口已发出或被确认。 |
| sta_add，mapped | 从已认证进入关联的驱动返回值，及返回成功时客户端编号和所属 BSS 是否一致。 |
| m1_tx，m2_rx，m3_tx，m4_rx | 常规 WPA2 RSN 单播四次握手的帧类型。按方向和 Key Info 分类，不验证 MIC。组密钥、受保护帧、分片、聚合子帧和线性区头部不足的帧不计。 |
| no_id，bad_id，wrong_bss | 副热点安装单播密钥时编号为零、保留或越界、归属不符。返回 -ENOLINK，未发出 CAM 写命令。 |
| cam，dctl | 单播密钥 CAM 和客户端 DCTL 写命令各自返回值。超时后不能判断芯片是否已写入。 |
| ptk_hw，ptk_sw，ptk_error | 驱动最终返回 0、1 或其他错误。无效编号在前一检查被拒绝，单独统计。 |
| authorized，revoked，removed | mac80211 授权、撤销和拆除站点。获授权后才进一步看 DHCP 和双向数据。 |

[wifi1 到 wifi2 的差异](https://github.com/Kahen/PonWRT-TYFZA1/compare/9121b9118ecfb2da78e80900bf1a4ed140e02ec6...9ba80901d815561235ba5b72d9b9b1f81227fbad)中，wifi1 在副 AP 的 SET_KEY 返回 1，交由 mac80211 加密。wifi2 检查单播客户端编号和归属，再写入硬件。Linux 6.18.55 的 `net/mac80211/key.c` 在启用 SW_CRYPTO_CONTROL 时只将 1 视作主动选择软件加密，-ENOLINK 会导致安装失败。没有对齐的现场日志证明该分支被触发。只有复现相同的失败后，才考虑在获准的备用机上对比仅副 AP 使用软件 CCMP 的测试版本。不得跳过授权、忽略残留密钥或放宽认证。

## 已完成的离线检查

- `SANITIZE=1 python3 scripts/test_radio_join.py` 覆盖帧长度、错误方向、重试、按 BSSID 区分、授权顺序和命令结果。另运行 test_radio_multi_ap.py、test_radio_key_cleanup.py 和 test_wifi_attempt.py。
- ARM64 模块以 Linux 6.18.55 编译。模拟芯片响应验证双频四个 AP 的创建。独立 mac80211_hwsim 环境分别使用 wifi1 和 wifi2 用户空间，5 GHz 信道 36 的单 AP、双 AP 同桥、双 AP 分桥共六组，WPA2-PSK/CCMP、正确密钥、错误密钥和预期网段 DHCP 均符合预期。分桥场景先停用实验 DHCP，确认仍可获授权，再启动并核对租约。
- 上述测试均不包含真实射频、实际 CAM 或 LAN 口硬件转发。没有改变实机设置。当前不能从 AP 已启动、旧配置错误、未看到授权终端或虚拟测试通过得出现场根因。
