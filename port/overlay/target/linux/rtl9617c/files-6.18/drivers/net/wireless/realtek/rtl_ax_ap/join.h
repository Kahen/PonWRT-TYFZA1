/* SPDX-License-Identifier: GPL-2.0-only */
/* Included after struct rtl_ax_ap. Per-radio order, per-BSS totals. Only
 * management/handshake events take the lock. Never hold it across callbacks. */
static void rtl_ax_join_record(struct rtl_ax_ap *radio, bool second,
			       enum rtl_ax_join_event event, int result)
{
	struct rtl_ax_join_stat *stat = &radio->join[second][event];
	unsigned long flags;

	spin_lock_irqsave(&radio->join_lock, flags);
	stat->count++;
	stat->seq = ++radio->join_seq;
	stat->result = result;
	spin_unlock_irqrestore(&radio->join_lock, flags);
}

static void rtl_ax_join_program(struct rtl_ax_ap *radio, struct ieee80211_vif *vif,
				struct ieee80211_key_conf *key,
				enum rtl_ax_join_event event, int result)
{
	if (vif->type == NL80211_IFTYPE_AP && (key->flags & IEEE80211_KEY_FLAG_PAIRWISE))
		rtl_ax_join_record(radio, vif == radio->secondary.vif, event, result);
}

struct rtl_ax_join_match {
	struct rtl_ax_ap *radio;
	const u8 *receiver;
	enum rtl_ax_join_event event;
	int status;
};

static void rtl_ax_join_bssid(void *data, u8 *mac, struct ieee80211_vif *vif)
{
	struct rtl_ax_join_match *m = data;
	struct rtl_ax_ap *radio = m->radio;

	if (vif->type != NL80211_IFTYPE_AP || memcmp(m->receiver, mac, ETH_ALEN)) return;
	if (vif == READ_ONCE(radio->ap_vif))
		rtl_ax_join_record(radio, false, m->event, m->status);
	else if (vif == READ_ONCE(radio->secondary.vif) && READ_ONCE(radio->secondary.started))
		rtl_ax_join_record(radio, true, m->event, m->status);
}

static void rtl_ax_join_rx(struct rtl_ax_ap *radio, const struct rtl_ax_rx_packet *packet)
{
	const u8 *p = packet->payload;
	struct rtl_ax_join_match m;

	if (packet->crc_error || packet->icv_error || packet->bytes < 24 + FCS_LEN ||
	    (p[1] & 0x40) || !READ_ONCE(radio->ap_started))
		return;
	m.event = rtl_ax_join_frame(p, packet->bytes - FCS_LEN, packet->bytes - FCS_LEN,
				    false, false, &m.status);
	if (m.event == JOIN_NONE) return;
	/* Only rare connection frames need a lookup. mac80211 protects the
	 * active VIF addresses during concurrent AP stop or reconfiguration. */
	m.radio = radio;
	m.receiver = p + 4;
	ieee80211_iterate_active_interfaces_atomic(radio->hw, IEEE80211_IFACE_ITER_NORMAL,
						   rtl_ax_join_bssid, &m);
}

static void rtl_ax_join_tx(struct rtl_ax_ap *radio, struct sk_buff *skb,
			   struct ieee80211_vif *vif, bool encap)
{
	enum rtl_ax_join_event event;
	int status;

	if (!vif || vif->type != NL80211_IFTYPE_AP) return;
	/* At the submission boundary, not proof of over-the-air delivery. */
	event = rtl_ax_join_frame(skb->data, skb_headlen(skb), skb->len, true, encap, &status);
	if (event != JOIN_NONE)
		rtl_ax_join_record(radio, vif == READ_ONCE(radio->secondary.vif), event, status);
}

static ssize_t radio_join_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	static const char *const names[] = {
		"none", "auth_rx", "auth_tx", "assoc_rx", "assoc_tx",
		"m1_tx", "m2_rx", "m3_tx", "m4_rx",
		"sta_add", "mapped", "no_id", "bad_id", "wrong_bss",
		"cam", "dctl", "ptk_hw", "ptk_sw", "ptk_error", "authorized", "revoked", "removed",
	};
	struct rtl_ax_ap *radio = dev_get_drvdata(dev);
	struct rtl_ax_join_stat snapshot[2][JOIN_COUNT];
	unsigned int b, e, n = 0;
	unsigned long flags;

	BUILD_BUG_ON(ARRAY_SIZE(names) != JOIN_COUNT);
	BUILD_BUG_ON(2 * (JOIN_COUNT - 1) * 80 > PAGE_SIZE);
	spin_lock_irqsave(&radio->join_lock, flags);
	memcpy(snapshot, radio->join, sizeof(snapshot));
	spin_unlock_irqrestore(&radio->join_lock, flags);
	for (b = 0; b < 2; b++)
		for (e = 1; e < JOIN_COUNT; e++) {
			struct rtl_ax_join_stat *s = &snapshot[b][e];

			n += sysfs_emit_at(buf, n, "bss=%u event=%s count=%u seq=%u rc=%d\n",
					   b, names[e], s->count, s->seq, s->result);
		}
	return n;
}
static DEVICE_ATTR_RO(radio_join);
