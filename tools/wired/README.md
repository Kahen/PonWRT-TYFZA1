# 光猫端只读采集

适用于 TYFZA1 的 RC3 与 wifi2。通过 SSH 送入内存，结果保存在电脑上，无须在光猫安装软件。每轮只采一台指定客户端的 IPv4 TCP/UDP 连接。请固定终端、服务器、端口、IPv4、测速方向及代理策略，单独跑一轮不采样的速度对照。

## 独立使用

已核对设备、SSH 指纹和登录权限后，亦可在电脑端的 POSIX shell 或 Windows **cmd.exe** 从本目录执行。示例地址和别名仅供演示，全部换成当轮对应值。第一项是测速客户端的内网 IPv4，末项是测速服务器的 IPv4，均不应填光猫管理地址。

```sh
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes my-tyfza1 sh -s -- 192.0.2.11 5201 40 down 203.0.113.5 < collect.sh > lan3-down.csv
```

- 服务器端口不确定时可填 `0`，服务器 IPv4 不确定时可省略末项。此时会混入客户端的其他连接。请关闭非必要下载并确认测速应用使用 IPv4。经另一个路由器 NAT 或代理转发时，要按光猫实际看到的源地址匹配，多个终端共用地址时无法单独归因。
- 时长可设 2–300 秒。独立运行时可先用 `idle` 采十秒。正式测速在收到首轮数据后空闲五秒，接着连续测速三十秒，末尾再留五秒空闲。上行用 `up`，下行用 `down`，测速工具自动切换方向用 `mixed`。该参数仅记录实验标签，每次都会采集双向计数。独立使用时另记启动、切换方向及结束的 UTC 时间。
- 检查 SSH 退出码为零、时间列单调、行数为 `10 × (时长 + 1)` 加一行表头。如遇卡顿、网络明显恶化或返回错误，停止本轮，用 Ctrl+C 中断。脚本不会改变网络配置，无需清理测速规则。需要更换接线、切换开关或安装固件的实验请另行安排维护窗口，复查并恢复当轮基线后再进入下一组。
- 分析时请保留一份 CSV 及每轮接线、方向、服务器是否固定、应用实测速率与负载时延即可。请勿提供完整配置、原始连接表、订阅、密钥、认证信息或设备备份。

## 在电脑上汇总

```sh
python3 summarize.py lan3-down.csv --first 7 --last 36 > lan3-down.json
```

样本 1 只作基线。示例取第 7 到 36 个样本对应的增量，实际按测速起止时刻选取，省略参数则包含全部间隔。缺帧、重复、缺少端口以及采样时间倒退会报错。每个端口分别报告上行和下行。全局 CPU、软中断和连接数只统计一次。

- `physical` 是整口 PM，`stable_fe_subset` 仅为选中客户端、可稳定匹配计数槽的 FE 子集，两者按各自有效时间加权。看各自的 intervals，null 为无有效数值。两者分母和计数口径可能不同，不能相减来推断回退流量。
- `fe_valid_intervals` 表示读取成功且没有条目错误的间隔。`fe_full_interval_count` 要求该方向至少有一个匹配且全部匹配项都可差分。只有 `both_directions_active_intervals` 能说明同一条连接上下行同时增长。若有效间隔为 0，不能解释成未命中。
- `policy_samples` 列出起止及周期性策略，包含 Full Cone、flowtable 的实际入口和 OpenClash 链数量。策略发生变化要分开重测。收集器不会添加 forward 计数规则。没有独立规则或内核跟踪时，无法仅凭该表精确计算软件流表二次查找失败率。

## 实机复测矩阵

先保持现有配置。逐个确认 LAN1 至 LAN4 的实际协商速率、双工和 PM 增量。管理电脑的 1G 连接不能代替被测端口证据。用固定测试终端、网线、IPv4 服务器、线程数和时长，分开记录局域网、有线直连公网和同口外接 AP。每组分别测上下行、单流与多流，至少重复三轮，保留不采集时的对照。速度应参照协商速率、PPPoE 带宽和协议开销。

只有在另行获准的维护窗口或备用机上再分别比较 RC3 与 wifi2、硬件请求与软件流表及普通转发。每次只变一个条件，使用新连接。固定 WAN 41、LAN 20、MTU 1492、Full Cone 和代理策略。先备份本机，禁止混用两台设备的数据。每次恢复后核对链路、PPPoE、原有流表入口、Full Cone、网桥和 OpenClash，再开始下一组。普通转发仅作对照。

## 离线基线

RC3 与 wifi2 发布镜像各自的内核、模块与用户空间在隔离 ARM64 虚拟机内，分别用 lan1 至 lan4 四个虚拟端口运行 11 组，共 88 组。使用 PPPoE、VLAN 41、模拟 PCP 5、br-lan.20 和 MTU 1492。PCP 5 是实验输入，不能推断运营商的实际标记。硬件请求在虚拟设备上回退到软件路径。两种流表测试预热后，测量段 TCP 的普通 forward 双向计数都为 0，UDP 为 1/1，普通转发 UDP 为 65/65。组内核对规则，结束时恢复配置文件并核对哈希，销毁实验网络。

wifi1 到 wifi2 的差异中，Realtek 以太网目录只变动 rtl9617c-wifi.c。未直接修改 rtl9617c-fe.c、PON 文件或通用流表补丁。无法排除无线活动、PE 资源和队列的间接影响。以上验证没有真实 FE、PON 或 PHY，不能用来声明物理带宽达标。历史测速不能替代新版本同条件实测。

## 先确认样本有效

每个 `sample` 有十行，`lan1` 至 `lan4` 和内置 `wifi` 各一对 `up/down`。外接 AP 走光猫有线端口，手机显示无线连接不能证明回程物理端口。第一轮只建基线。数值为 `NA` 时不补零。含义相同的全局字段在十行中重复，不能相加。

1. 用同一时刻的 `carrier`、`link_mbps`、`full_duplex`、该口 `pm_mbps` 与 `matched / dpid` 确认实际路径。2.5G 版 LAN1–4 依次对应 NI 4、2、1、0，4GE 版 LAN1 为 NI 3。下行检查 `dpid`，上行出口是 PON。若其他口的 PM 同时大量增长，需要排除背景流量和换口、漫游。
2. 先看 `ct_ok` 和 `fe_ok`。取值为 0 表示来源不可用、表头不符或匹配存在歧义。无权读取 debugfs、目录未挂载或 FE 表查询失败时，其他可用的 PM、CPU 和链路数据仍会输出。脚本从不主动挂载文件系统。即便 `fe_ok=1`，若 `fe_errors>0`，仍有部分条目读取失败。
3. 对比 `ct_hw` 与 `paired`，再看 `stable` 和 `paired_active`。例如 51 条连接中 46 条带硬件标记，46 对 FE 规则中仅 3 条下行有可差分槽，则下行计数覆盖上限为 3/46，约 6.5%。若对向无槽，`paired_active=NA`。不可把 3 条流的字节外推到全部连接。
4. RC2 和 RC3 通过 `flows_dq` 查看已发布动作的 `deep_queue` 位。目标下行有 46 条匹配且 `dq_enabled=46` 表示全部选择 DeepQ。结合 `lan_dq / attempts / shaper_rc / programmed_mbps` 核对最近一次限速配置尝试。看到动作位和成功的配置记录，仍不能断言实际排队、到达终端或无丢包。
5. 对照同口有线与外接 AP 模式，观察 PC 端速率、到网关与远端的时延及丢包。若延迟仅在外接 AP 上升，应优先分离无线和 AP 队列。若直连也出现同类现象，结合两端重传、FE 丢弃、物理口 PM 和 CPU 变化继续定位。单个测速节点或单轮峰值不足以判定固件瓶颈。

## VLAN 41 的预期入口

在 `pon0.41` 上拨号且 LAN 使用 `br-lan.20` 的标准实验拓扑中，查看 `fw_sample=1` 的行，并同时核对 `ft_add` 和 `ft_hw`。下表只描述流表入口位置，不代表设备配置或命中率。硬件模式在剥离 VLAN 前检查报文，所以 `ft_pon41=0` 不代表丢了 VLAN。

| 方式 | ft_pon0 | ft_pon41 | ft_lan20 |
| --- | --- | --- | --- |
| RC1、RC2 仅软件 | 0 | 1 | 1 |
| RC3 仅软件 | 1 | 1 | 1 |
| RC1 至 RC3 硬件请求且探测通过 | 1 | 0 | 0 |

这些字段只反映 `inet fw4` 的 `ft`。如果另建过流表或代理重定向，仍需要单独判断实际流向。不要为获得某一行组合在主光猫上切换开关。

## 字段速查

| 字段 | 口径和限制 |
| --- | --- |
| `epoch_s`、`start_s / fe_start_s / pm_start_s / end_s` | 光猫系统 Unix 秒和四个开机后秒数。分别对应读连接表前、读 FE 前、读 PM 前和本轮结束。采样非原子，实际间隔以相邻时间戳为准。Windows 主程序另加 `pc_epoch_ms` 校准列。光猫未同步时间时优先用校准列。 |
| `phase / lan / direction` | 试验标签、端口与流向。下载按 PON RX、LAN TX，上传按 LAN RX、PON TX。 |
| `ct / ct_tcp / ct_hw / ct_sw` | 符合筛选的 IPv4 TCP+UDP 总数、TCP 数、硬件标记数、仅软件标记数。使用 conntrack 原始五元组配上行，以实际回复五元组配下行，兼容 NAT 端口变化。可识别时排除当前 SSH 连接。 |
| `matched / paired / age_gt1` | 单方向匹配条目数、同一连接在同一接口的双向条目数、年龄字段大于 1 的条目数。年龄是快照，不能直接换算命中量。内置 Wi-Fi 匹配 `phyN-apM` 和 `wlanN`。 |
| `slotted / stable / coverage_pct / active` | 有计数槽数、与上一帧身份和槽位一致且未回退的可差分数、`100 × stable / matched`、字节和包数均有增量的条目数。覆盖率反映计数可见性。首帧无可差分条目。 |
| `paired_stable / paired_active` | 同一连接两个方向均可差分、均产生字节和包增量的数目。数值在同口上下行重复。首帧、换槽、回绕、计数回退或断采均不能做有效配对差分。快速删除再按完全相同身份重建的条目可能无法识别。 |
| `bytes / packets / drop_bytes / drop_packets` | 仅可差分 FE 子集的字节、包及丢弃增量。全局 FE 统计槽有限，计数器有覆盖才可解释。硬件下游队列、AP 和无线丢包不能由此排除。 |
| `dpid / pol_id / dq_enabled` | 唯一目的端口号、唯一策略索引及动作位为 1 的匹配数。多值时相应索引为 `NA`。RC1 读取原 `flows`，无动作位时 `dq_enabled=NA`。不会根据 `egress_word` 猜测。 |
| `pm_bytes / pm_packets / pm_mbps` | NI MAC 物理口全量字节、包增量和按实际采样间隔折算的 Mbps。按 304 字节大端记录跳过 EPON 专用第 0 条。含其他终端、后台业务和帧开销，不能当成测速应用净吞吐。 |
| `pm_rx13 / pm_rx8 / pm_tx7` | NI MAC 的 RX 无效帧、RX CRC、TX CRC 增量，同口两行重复。无效帧可能涉及长度异常或内部 FIFO 溢出，无法单独定位队列。 |
| `net_bytes / net_packets / net_errors / net_drop / net_crc_errors` | Linux 接口统计增量，CRC 仅取 RX。`pon0_bytes / ppp_bytes` 是相应方向全接口增量，每个端口重复显示。硬件旁路可不增加 Linux 字节计数。 |
| `ni / lan_dq / attempts / programmed_mbps / burst_256b / shaper_rc` | 物理编号、出队索引、累计配置尝试次数、最后一次成功尝试的目标速率和突发单位数、最近返回码。RC2 和 RC3 的驱动缓存仅在最新尝试成功时报告值。突发单位为 256 字节。成功码为 0，断链后须结合当前载波判断。 |
| `cpu0_pct` 至 `cpu3_pct`、`busiest_pct / softirq_pct` | 核心忙碌率、同一间隔中最忙核、全核按 tick 加权的软中断时间占比。空闲包括 iowait。 |
| `net_rx_irq / net_tx_irq / softnet_drop / softnet_squeeze` | NET_RX、NET_TX 软中断次数增量和 Linux softnet 丢弃、预算耗尽增量。与芯片排队丢弃口径不同。 |
| `o5 / ppp_carrier / fe_enabled / fe_total / fe_slots / fe_counted / fe_rejected` | 光口是否 O5、PPPoE 载波、FE 开关、全机规则数、统计槽总数、有槽流数、安装拒绝增量。拒绝数不是报文丢弃数。 |
| `gem_ready / gem_paths / gem41_paths / gem41_index / gem41_queue / gem41_matched` | 业务路径状态、全路径数、含下行优先级映射的 VLAN 41 单播配置数量、唯一内部索引和队列编号、FE 下行 `pol_id` 与这些索引匹配的数目。路径表截断或字段缺失时不推断。无 GEM 字节计数或实际 PCP 信息。 |
| `dq_ready / dq_pool_buffers / dq_puc_enable` | 从 `pon_deepq` 读取的 PON 全局配置状态、每池缓冲个数、PUC 使能字。不能作为 LAN 端口队列占用值。 |
| `puc_ready / puc_error / puc_bp_word / pdc_ready / pdc_error / pdc_gem41_to_fe` | PUC、PDC 配置状态与错误码，PUC 回压寄存器字按十进制输出。PDC 只抽查 0、31、63、64、127、192、255。唯一索引恰好入样且目的为 24、未旁路、策略索引一致时末列为 1。索引 8 未入样时为 `NA`。 |
| `fw_sample / uci_sw / uci_hw / ft_hw / ft_add` | 起止及每 5 个间隔才读取防火墙和 PUC/PDC。采样标记为 1 时核对 UCI 软件与硬件开关、活动 `ft` 的硬件标志和 forward 入口规则。其他时间或不可用时为 `NA`。 |
| `ft_pon0 / ft_pon41 / ft_lan20` | 分别表示 fw4 的 ft 是否明确列出 `pon0`、`pon0.41` 和 `br-lan.20`。只在读到完整入口列表时报告 0 或 1。没有设备列表、没有流表或本轮未读取时为 NA。 |
| `fullcone_snat / fullcone_dnat / upnp_hooks / upnp_running` | fw4 的分区 Full Cone 出入规则数、miniupnpd 钩子数和进程状态。钩子存在与 UPnP 实际映射成功须分别验证。 |
| `ct_marked / ct_reply_changed / ct_proxy_candidate` | 有标记、回复来源与原目标不一致、且新端口命中过已识别的 OpenClash 代理端口的连接数。候选端口使用最近一次有效防火墙快照。DNAT 也可能改变回复端点。 |
| `oc_chains / oc_metered / oc_packets / oc_bytes` | 识别 `inet fw4` 中以 openclash 开头的相关链和带显式计数器的 redirect、tproxy 规则。按同一链、句柄和规则内容比较两个防火墙快照，增量为全机合计。规则替换、无计数器或不可见时为 `NA`。TUN、其他表和无显式端口的代理可能完全不可见。没有计数不能排除代理命中。 |

## 边界与验证

脚本仅查询常规 sysfs、debugfs、procfs、UCI 和 nftables 状态，使用固件 BusyBox 和 ucode。不会修改配置、清零统计、开启抓包、读取 `qm_state`、操作裸寄存器或挂载 debugfs。驱动部分读取会锁表及选择间接表项，存在额外开销。建议缩短占用主设备的采样时长。当前固件未提供覆盖每个 LAN 队列的独立入队、出队、排队深度、拥塞丢弃、PAUSE/PFC 和调度计数。本脚本不会用其他字段代替。

CSV 输出仅保留预定义标签和数值。地址、端口、MAC、原始五元组、GEM ID、认证值、代理节点及原始规则不会写入 CSV。SSH 参数和测试客户端地址可能在本机命令历史或当前进程列表中可见。请自行保管原始日志，勿公开包含敏感内容的屏幕截图。

开发复测可在装有 BusyBox 和 Python 3 的 Linux 电脑上运行 `python3 -B test_collect.py -v`。只使用合成文件，不能在实机设置 `MOCK_SNAPSHOTS`。测试包括 NAT、51 条连接仅 3 个下行槽、漫游、计数回退、缺失字段、时间控制和脱敏。离线 ARM64 验证使用实际内核及根文件系统中的程序，虚拟接口不具备 RTL9617C 硬件。

参考实现为 [驱动提交 cad858f](https://github.com/Kahen/PonWRT-TYFZA1/tree/cad858f12c10fa0c3ba7325fa8058143c17c334b/port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/ethernet/realtek) 与 [NI MIB 寄存器含义](https://github.com/jameywine/GPL-for-GP3000/blob/5090fbcb6ba743dd7b1314811ef557bad0460147/bootloader/u-boot-2022.10/board/realtek_10G_PON/common/ne/taurus/aal_ni_l2.c#L197-L263)。

## RC4 有线候选版

固件已内置 `tyfza1-wired-sample`，与上面的 collect.sh 参数相同。在核对过主机指纹的电脑上可直接用以下方式采集，示例地址需换成本轮实际客户端和服务器。

```sh
ssh -T -o StrictHostKeyChecking=yes my-tyfza1 tyfza1-wired-sample 192.0.2.11 5201 40 down 203.0.113.5 > lan3-down.csv
```

旧的 LAN 出队整形器在 1G 和 2.5G 都给出 6 个 256 字节单位，按双 VLAN 最大帧 1526 字节计算只余 10 字节。在分批补充额度的模型中，如果余额加上下一批时超过上限，超过部分会丢失。此版将一个最大帧和原有的最小补充额度相加。期望 `burst_256b` 在 1G 为 8，在 2.5G 为 11，在 10/100M 仍为 6。保留协商速率、各口映射、PON 队列和 FE 准入规则。该参数按物理出口生效，所有走该 LAN DQ 的流量均受影响。

模型覆盖不同帧长和补充粒度。真实芯片的补充周期、计费口径及实际改善尚待测量。在同一端口上与 RC3 比较吞吐和带载延迟。如出现掉包增加、延迟恶化或其他回归，应在获准的维护窗口回退至已备份的原版。
