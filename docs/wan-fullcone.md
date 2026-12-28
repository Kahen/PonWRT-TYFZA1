# RC3 的 WAN Full Cone NAT 开关

进入「网络 → 防火墙 → 常规设置」主页，在 “Full Cone NAT (IPv4)” 下勾选 “Enable Full Cone NAT on WAN”，保存并应用。默认关闭。开关只绑定名称为 `wan` 的防火墙区域，包括匿名 UCI 节。它与流量卸载开关相互独立。没有 fw4 或 WAN 区域时不显示。

启用要求 WAN 开启 IPv4 地址伪装，且未限制伪装源或目的地址。条件不满足时控件只读并保留原值。更改伪装范围后应先保存并重新打开主页。取消勾选会删除可选项 `fullcone`。不会创建区域或修改 PPPoE、VLAN、OpenClash 和 PON 身份。Full Cone 会放宽已有 UDP 映射的入站来源限制，请按需启用。

## 构建与复核

使用项目锁定的 LuCI feed，通过现有补丁流程应用 `122-wan-fullcone.patch`。清除旧浏览器缓存后查看。源码测试命令为 `python3 scripts/test_luci_feedback.py <OpenWrt 根目录>`。测试会将整个补丁集应用两次，运行本次锁定版本的 Flag 解析逻辑，验证页面显示、勾选、取消、不可用条件和权限继承。

在获准改变配置的测试机上，先记录 WAN 区域、开关原值及现有规则。验证启用后 `fw4 check` 成功，且 `nft list chain inet fw4 srcnat_wan` 和 `nft list chain inet fw4 dstnat_wan` 分别出现 IPv4 fullcone 规则。恢复初始值后再次核对配置、两条链、PPPoE 与原有代理功能。只有配套内核和 fw4 支持时规则才会生效。

离线验证使用 RC3 内核、根文件系统和独立虚拟网络。默认关闭、开启、源限制、目的限制、IPv6、关闭伪装、模块不可用和恢复共八组。只有开启且条件齐备的一组出现两条规则。页面测试用模拟表单绑定，尚未以新固件进行真实浏览器和实机联测。
