/* SPDX-License-Identifier: GPL-2.0-only */
/* Two ordinary, separately beaconing APs. No non-transmitted BSSID,
 * second channel, or second radio scheduler. Callbacks hold the wiphy lock.
 * Keep the primary path (including STA and mesh) the sole owner of port 0.
 */
#define RTL_AX_MB1_CTRL 0xc568
#define RTL_AX_MB1_MASK (GENMASK(19, 16) | BIT(1))
#define RTL_AX_MB1_DROP 0xc63c
#define RTL_AX_MB1_DTIM 0xc541

static void rtl_ax_secondary_enable(struct rtl_ax_ap *radio, bool enable)
{
	unsigned long flags;

	spin_lock_irqsave(&radio->command_lock, flags);
	enable = enable && radio->ap_started && !radio->radar_required &&
		 !radio->dfs.in_cac && !radio->dfs.detected && !radio->dfs.error;
	/* Match the eight subspaces configured in rtl_ax_port0_start().
	 * Only MBID1 may be enabled here. Do not toggle port 0's beacon bit. */
	rtl_ax_port0_field(&radio->io, RTL_AX_MB1_CTRL, RTL_AX_MB1_MASK,
			   7U << 16 | (enable ? BIT(1) : 0));
	rtl_ax_port0_field(&radio->io, RTL_AX_MB1_DROP, BIT(1), enable ? 0 : BIT(1));
	spin_unlock_irqrestore(&radio->command_lock, flags);
}

static void rtl_ax_secondary_self_cam(struct rtl_ax_secondary *ap, u8 cam[60], bool valid)
{
	rtl_ax_role_cam(cam, RTL_AX_SECONDARY_ID, ap->address);
	cam[4] = RTL_AX_SECONDARY_ID;
	rtl_ax_secondary_cam(cam);
	if (!valid) {
		cam[8] &= ~1;
		cam[52] &= ~1;
	}
}

/* A lost ACK does not prove a command failed. Keep unresolved stages and
 * the old address until teardown succeeds, even across remove_interface. */
static int rtl_ax_secondary_release(struct rtl_ax_ap *radio)
{
	struct rtl_ax_secondary *ap = &radio->secondary;
	const struct rtl_ax_io *io = &radio->io;
	u8 command[4], cam[60];
	int ret;

	WRITE_ONCE(ap->started, false);
	if (ap->configured) {
		rtl_ax_secondary_enable(radio, false);
		ret = rtl_ax_port0_drop_mbid(radio, 1);
		if (ret)
			return ret;
		io->write8(io->ctx, RTL_AX_MB1_DTIM, ap->dtim);
		rtl_ax_port0_field(io, RTL_AX_MB1_CTRL, RTL_AX_MB1_MASK, ap->control);
		rtl_ax_port0_field(io, RTL_AX_MB1_DROP, BIT(1), ap->drop);
		ap->configured = false;
	}
	if (ap->role) {
		ret = rtl_ax_drop_station(radio, RTL_AX_SECONDARY_ID, IEEE80211_NUM_TIDS);
		if (ret)
			return ret;
		rtl_ax_store32(command, 0x4500 | RTL_AX_SECONDARY_ID);
		ret = rtl_ax_command(radio, RTL_AX_H2C_CMD, 1, 8, 4, command, sizeof(command), true);
		if (ret)
			return ret;
		ap->role = false;
	}
	if (ap->cam) {
		rtl_ax_secondary_self_cam(ap, cam, false);
		ret = rtl_ax_command(radio, RTL_AX_H2C_DATA, 1, 6, 0, cam, sizeof(cam), true);
		if (ret)
			return ret;
		ap->cam = false;
	}
	radio->peer_mbid[RTL_AX_SECONDARY_ID] = false;
	return 0;
}

static int rtl_ax_multi_add_interface(struct ieee80211_hw *hw, struct ieee80211_vif *vif)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	struct rtl_ax_secondary *ap = &radio->secondary;
	int ret;

	if (vif->type == NL80211_IFTYPE_MONITOR)
		return 0;
	if (ap->vif)
		return -EBUSY;
	if (ap->role || ap->cam || ap->configured) {
		ret = rtl_ax_secondary_release(radio);
		if (ret)
			return ret;
	}
	if (!radio->ap_vif || radio->ap_vif->type != NL80211_IFTYPE_AP ||
	    vif->type != NL80211_IFTYPE_AP)
		return rtl_ax_monitor_add_interface(hw, vif);
	if (!is_valid_ether_addr(vif->addr) || ether_addr_equal(vif->addr, radio->ap_vif->addr))
		return -EADDRNOTAVAIL;
	if (radio->radar_required || radio->dfs.in_cac)
		return -EBUSY;
	vif->offload_flags &= ~IEEE80211_OFFLOAD_ENCAP_ENABLED;
	WRITE_ONCE(ap->vif, vif);
	return 0;
}

static int rtl_ax_secondary_start(struct ieee80211_hw *hw, struct ieee80211_vif *vif,
	struct ieee80211_bss_conf *conf)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	struct rtl_ax_secondary *ap = &radio->secondary;
	const struct rtl_ax_io *io = &radio->io;
	unsigned int i, id = RTL_AX_SECONDARY_ID;
	u8 unpause[32], command[4], cam[60];
	int ret;

	if (!radio->ap_started || ap->started || radio->radar_required ||
	    radio->dfs.in_cac || radio->dfs.detected || radio->dfs.error)
		return -EBUSY;
	if (conf->beacon_int != radio->port0.interval || conf->beacon_int < 8)
		return -EINVAL;
	/* Do not let a deferred peer invalidation overwrite a new BSSID. */
	if (test_bit(id, radio->station_ids))
		return -EBUSY;
	for_each_set_bit(i, radio->station_ids, RTL_AX_SECONDARY_ID)
		if (radio->peer_mbid[i])
			return -EBUSY;
	ret = rtl_ax_secondary_release(radio);
	if (ret)
		return ret;
	ether_addr_copy(ap->address, vif->addr);
	rtl_ax_role_unpause(unpause, id);
	ret = rtl_ax_command_flags(radio, RTL_AX_H2C_CMD, 1, 9, 8, unpause, sizeof(unpause), true, false);
	if (ret)
		return ret;
	rtl_ax_role_create(command, id, false);
	ap->role = true;
	ret = rtl_ax_command(radio, RTL_AX_H2C_CMD, 1, 8, 4, command, sizeof(command), true);
	if (ret)
		goto fail;
	rtl_ax_role_join(command, id, radio->chip == RTL_AX_8852C ? 3 : 1, false);
	ret = rtl_ax_command(radio, RTL_AX_H2C_CMD, 1, 8, 0, command, sizeof(command), true);
	if (ret)
		goto fail;
	rtl_ax_secondary_self_cam(ap, cam, true);
	ap->cam = true;
	ret = rtl_ax_command(radio, RTL_AX_H2C_DATA, 1, 6, 0, cam, sizeof(cam), true);
	if (ret)
		goto fail;
	radio->peer_mbid[id] = true;
	ret = rtl_ax_station_tables(radio, id);
	if (ret)
		goto fail;
	ap->control = io->read32(io->ctx, RTL_AX_MB1_CTRL) & RTL_AX_MB1_MASK;
	ap->drop = io->read32(io->ctx, RTL_AX_MB1_DROP) & BIT(1);
	ap->dtim = io->read8(io->ctx, RTL_AX_MB1_DTIM);
	ap->configured = true;
	rtl_ax_secondary_enable(radio, false);
	io->write8(io->ctx, RTL_AX_MB1_DTIM, conf->dtim_period);
	ret = rtl_ax_ap_template(hw, vif, conf);
	if (ret)
		goto fail;
	WRITE_ONCE(ap->started, true);
	rtl_ax_secondary_enable(radio, true);
	return 0;
fail:
	rtl_ax_secondary_release(radio);
	return ret;
}

static int rtl_ax_multi_start_ap(struct ieee80211_hw *hw, struct ieee80211_vif *vif,
	struct ieee80211_bss_conf *conf)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);

	if (vif != radio->secondary.vif)
		return rtl_ax_ap_start(hw, vif, conf);
	radio->secondary.result = rtl_ax_secondary_start(hw, vif, conf);
	return radio->secondary.result;
}

static void rtl_ax_multi_stop_ap(struct ieee80211_hw *hw, struct ieee80211_vif *vif,
	struct ieee80211_bss_conf *conf)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	struct rtl_ax_secondary *ap = &radio->secondary;

	if (vif == ap->vif) {
		ap->result = rtl_ax_secondary_release(radio);
		return;
	}
	if (ap->started) {
		ap->result = rtl_ax_secondary_release(radio);
		cfg80211_stop_iface(hw->wiphy, ieee80211_vif_to_wdev(ap->vif), GFP_KERNEL);
	}
	rtl_ax_ap_stop(hw, vif, conf);
}

static void rtl_ax_multi_remove_interface(struct ieee80211_hw *hw, struct ieee80211_vif *vif)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	struct rtl_ax_secondary *ap = &radio->secondary;

	if (vif == ap->vif) {
		ap->result = rtl_ax_secondary_release(radio);
		WRITE_ONCE(ap->vif, NULL);
		return;
	}
	if (vif == radio->ap_vif && ap->started)
		rtl_ax_multi_stop_ap(hw, vif, &vif->bss_conf);
	rtl_ax_monitor_remove_interface(hw, vif);
}

static void rtl_ax_multi_bss_info_changed(struct ieee80211_hw *hw,
	struct ieee80211_vif *vif, struct ieee80211_bss_conf *conf, u64 changed)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	struct rtl_ax_secondary *ap = &radio->secondary;

	if (vif != ap->vif) {
		rtl_ax_ap_changed(hw, vif, conf, changed);
		return;
	}
	if (!ap->started)
		return;
	if (changed & BSS_CHANGED_BEACON) {
		ap->result = rtl_ax_ap_template(hw, vif, conf);
		if (ap->result) {
			rtl_ax_secondary_enable(radio, false);
			cfg80211_stop_iface(hw->wiphy, ieee80211_vif_to_wdev(vif), GFP_KERNEL);
			return;
		}
	}
	if (changed & BSS_CHANGED_BEACON_ENABLED)
		rtl_ax_secondary_enable(radio, conf->enable_beacon);
}

static int rtl_ax_multi_conf_tx(struct ieee80211_hw *hw, struct ieee80211_vif *vif,
	unsigned int link, u16 ac, const struct ieee80211_tx_queue_params *params)
{
	/* SCC uses one EDCA table. The primary AP programs it. */
	if (vif == rtl_ax_monitor_radio(hw)->secondary.vif)
		return 0;
	return rtl_ax_ap_conf_tx(hw, vif, link, ac, params);
}

static int rtl_ax_multi_set_key(struct ieee80211_hw *hw, enum set_key_cmd cmd,
	struct ieee80211_vif *vif, struct ieee80211_sta *sta, struct ieee80211_key_conf *key)
{
	struct rtl_ax_ap *radio = rtl_ax_monitor_radio(hw);
	int ret;

	if (vif == radio->secondary.vif) {
		struct rtl_ax_station *station = sta ? (void *)sta->drv_priv : NULL;

		/* Each client owns its DCTL and pairwise CAM. The second BSS
		 * has no separate group key role, so leave its GTK in mac80211. */
		if (!station || !(key->flags & IEEE80211_KEY_FLAG_PAIRWISE))
			return cmd == SET_KEY ? 1 : 0;
		if (!station->macid || station->macid >= RTL_AX_SECONDARY_ID ||
		    !radio->peer_mbid[station->macid]) {
			if (cmd != SET_KEY) return 0;
			rtl_ax_join_record(radio, true, !station->macid ? JOIN_NO_ID :
				station->macid >= RTL_AX_SECONDARY_ID ? JOIN_BAD_ID :
				JOIN_WRONG_BSS, -ENOLINK);
			return -ENOLINK;
		}
	}
	ret = rtl_ax_set_key(hw, cmd, vif, sta, key);
	if (cmd == SET_KEY && vif->type == NL80211_IFTYPE_AP && sta &&
	    (key->flags & IEEE80211_KEY_FLAG_PAIRWISE))
		rtl_ax_join_record(radio, vif == radio->secondary.vif,
			!ret ? JOIN_PTK : ret == 1 ? JOIN_SW : JOIN_KEY_ERROR, ret);
	return ret;
}
