/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef RTL_AX_JOIN_FRAME_H
#define RTL_AX_JOIN_FRAME_H

/* No payload, address, key, nonce or replay counter leaves the classifier.
 * Only look at the fixed prefix. total excludes FCS, head is linear data. */
enum rtl_ax_join_event {
	JOIN_NONE, JOIN_AUTH_RX, JOIN_AUTH_TX, JOIN_ASSOC_RX, JOIN_ASSOC_TX,
	JOIN_M1, JOIN_M2, JOIN_M3, JOIN_M4,
	JOIN_ADD, JOIN_MAPPED, JOIN_NO_ID, JOIN_BAD_ID, JOIN_WRONG_BSS,
	JOIN_CAM, JOIN_DCTL, JOIN_PTK, JOIN_SW, JOIN_KEY_ERROR, JOIN_AUTHORIZED, JOIN_REVOKED,
	JOIN_REMOVE, JOIN_COUNT
};

static inline enum rtl_ax_join_event
rtl_ax_join_frame(const unsigned char *p, unsigned int head, unsigned int total,
		  bool tx, bool encap, int *status)
{
	static const unsigned char snap[] = { 0xaa, 0xaa, 3, 0, 0, 0, 0x88, 0x8e };
	unsigned int off, info, body;

	*status = 0;
	if (head > total) return JOIN_NONE;
	if (encap) {
		if (!tx || head < 14 || p[12] != 0x88 || p[13] != 0x8e)
			return JOIN_NONE;
		off = 14;
	} else {
		/* Ignore protected frames, fragments, WDS and unsupported subtypes. */
		if (head < 24 || (p[1] & 0x44) || (p[22] & 15))
			return JOIN_NONE;
		if (!(p[1] & 3)) {
			if (p[0] == 0xb0 && head >= 30) {
				*status = p[28] | p[29] << 8;
				return tx ? JOIN_AUTH_TX : JOIN_AUTH_RX;
			}
			if (!tx && ((p[0] == 0 && head >= 28) ||
				    (p[0] == 0x20 && head >= 34)))
				return JOIN_ASSOC_RX;
			if (tx && (p[0] == 0x10 || p[0] == 0x30) && head >= 30) {
				*status = p[26] | p[27] << 8;
				return JOIN_ASSOC_TX;
			}
			return JOIN_NONE;
		}
		if ((p[1] & 3) != (tx ? 2 : 1) || (p[0] != 8 && p[0] != 0x88))
			return JOIN_NONE;
		off = 24;
		if (p[0] == 0x88) {
			if (head < 26 || (p[24] & 0x80)) return JOIN_NONE;
			off += (p[1] & 0x80) ? 6 : 2;
		}
		if (head < off + sizeof(snap) || memcmp(p + off, snap, sizeof(snap)))
			return JOIN_NONE;
		off += sizeof(snap);
	}
	if (head < off + 7) return JOIN_NONE;
	p += off;
	body = p[2] << 8 | p[3];
	/* WPA2 RSN EAPOL-Key, pairwise only. Classify by direction and
	 * Install/ACK/MIC/Secure; skip request, error and SMK frames. */
	if (p[0] < 1 || p[0] > 3 || p[1] != 3 || p[4] != 2 ||
	    body < 95 || body > total - off - 4)
		return JOIN_NONE;
	info = p[5] << 8 | p[6];
	if (!(info & 8) || (info & 0x2c00)) return JOIN_NONE;
	switch (info & 0x3c0) {
	case 0x080: return tx ? JOIN_M1 : JOIN_NONE;
	case 0x100: return tx ? JOIN_NONE : JOIN_M2;
	case 0x3c0: return tx ? JOIN_M3 : JOIN_NONE;
	case 0x300: return tx ? JOIN_NONE : JOIN_M4;
	default: return JOIN_NONE;
	}
}
#endif
