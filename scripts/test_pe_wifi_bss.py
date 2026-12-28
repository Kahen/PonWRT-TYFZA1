#!/usr/bin/env python3
"""Run the linked MIPS PE with two APs sharing the same NI queues."""
from pathlib import Path
import struct
import subprocess
import sys

from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN
from unicorn.mips_const import (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_PC,
                                UC_MIPS_REG_RA, UC_MIPS_REG_SP)
from pe_tx_ownership_fixture import initialize
from test_pe_downlink_gather import case as transmit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from check_pe_uplink_small_udp import case as receive

directory = Path(sys.argv[1])
symbols = subprocess.check_output(['llvm-nm-18', str(directory / 'pe-wd.elf')], text=True)
entry = next(int(s.split()[0], 16) for s in symbols.splitlines() if s.endswith(' ni_ingest'))


def mixed_batch():
    base, mb, ni, bar, epp, buf = 0x4000000, 0x4002000, 0x10000000, 0x12000000, 0x5000000, 0x6000000
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
    for addr, size in [(0x1fc00000, 0x10000), (base, 0x80000), (ni, 0x10000),
                       (bar, 0x10000), (epp, 0x1000), (buf, 0x10000)]:
        u.mem_map(addr, size)
    u.mem_write(0x1fc00000, (directory / 'pe-tx.bin').read_bytes())
    initialize(u, base)

    def put(addr, value):
        u.mem_write(addr, struct.pack('<I', value))

    def get(addr):
        return struct.unpack('<I', u.mem_read(addr, 4))[0]

    for i, v in [(2, bar | 0xa0000000), (25, epp), (114, 0x7060), (115, 0x7160), (167, 15)]:
        put(mb + i * 4, v)
    # Each wrong-port record follows the very same DA to exercise the cache.
    batch = [(1, 3), (1, 60), (2, 60), (2, 3), (2, 60), (1, 0), (2, 63), (1, 3)]
    put(ni + 0x659c, 1 << 24)
    put(ni + 0x7060, len(batch) * 8)
    mac = [None, bytes.fromhex('020000112233'), bytes.fromhex('020000112234')]
    for peer, port in ((1, 3), (2, 60)):
        put(base + 0x11a00 + peer * 4, 1)
        u.mem_write(base + 0xe400 + peer * 8, mac[peer])
        u.mem_write(base + 0x68000 + peer * 8, bytes([2, 1, 0, 0, 0, peer, port, 0]))
        put(base + 0xd000 + peer * 32 + 8, 26 << 16)
    for i, (peer, port) in enumerate(batch):
        at = buf + i * 2048
        frame = mac[peer] + bytes.fromhex('123456789abc08004500') + bytes(44)
        u.mem_write(at + 64, struct.pack('>II', 1 << 31, (len(frame) + 8) << 15))
        u.mem_write(at + 80, frame)
        put(epp + i * 8, at | 0x56)
        put(epp + i * 8 + 4, port << 14 | (len(frame) + 16))
    for reg, val in [(UC_MIPS_REG_A0, mb), (UC_MIPS_REG_A1, base), (UC_MIPS_REG_SP, base + 0x1fff0)]:
        u.reg_write(reg, val | 0xa0000000)
    u.reg_write(UC_MIPS_REG_RA, 0x9fc0fff0)
    u.emu_start(entry, 0x9fc0fff0, count=100000)
    assert u.reg_read(UC_MIPS_REG_PC) == 0x9fc0fff0
    assert get(ni + 0x7160) == len(batch) * 8 and get(mb + 40 * 4) == 4
    for peer, first, last in [(1, 0, 7), (2, 2, 4)]:
        assert get(base + 0x13000 + peer * 32) == 2
        assert get(base + 0x15000 + peer * 32) == buf + first * 2048
        assert get(buf + first * 2048) == buf + last * 2048
        assert get(base + 0x16000 + peer * 32) == buf + last * 2048


mixed_batch()
for radio, port in enumerate((3, 60)):
    for aggregate in (False, True):
        transmit([1514] * (4 if aggregate else 1), 7935, from_epp=True, compact_epp=True, wifi_id=port)
        for ipv6 in (False, True):
            for fault in (None, 'port', 'primary', 'transmitter', 'replay', 'admission'):
                result = receive(directory, radio, ipv6, 1000, wifi_id=port, amsdu=aggregate, corrupt=fault)
                assert bool(result['PE_to_NI']) == (fault is None), (radio, aggregate, ipv6, fault)

print('PE dual AP passed: mixed EPP and cached DA, NI IDs 3/60, BSSID, CCMP, A-MSDU and uplink fallback')
