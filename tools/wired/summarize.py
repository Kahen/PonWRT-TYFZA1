#!/usr/bin/env python3
"""Summarize complete collector frames without imputing missing FE counters."""
import argparse
import csv
import json
import math
import statistics

PORTS = ('lan1', 'lan2', 'lan3', 'lan4', 'wifi')
DIRECTIONS = ('up', 'down')
HOOKS = ('uci_sw', 'uci_hw', 'ft_add', 'ft_hw', 'ft_lan20', 'ft_pon41', 'ft_pon0',
         'fullcone_snat', 'fullcone_dnat', 'oc_chains')


def number(row, name):
    value = row[name]
    if value == 'NA':
        return None
    result = float(value) if '.' in value else int(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError('invalid counter ' + name)
    return result


def median(series):
    values = [v for v in series if v is not None]
    return round(statistics.median(values), 2) if values else None


def summary(rows, first=2, last=None):
    frames = {}
    for row in rows:
        seq = int(row['sample'])
        k = (row['lan'], row['direction'])
        frame = frames.setdefault(seq, {})
        if k in frame or None in row or None in row.values():
            raise ValueError('duplicate or malformed row')
        frame[k] = row
    if len(frames) < 2 or list(frames) != list(range(1, len(frames)+1)):
        raise ValueError('missing or reordered samples')
    expected = {(port, d) for port in PORTS for d in DIRECTIONS}
    prev = None
    for frame in frames.values():
        if set(frame) != expected:
            raise ValueError('incomplete port or direction matrix')
        stamps = {(r['phase'], number(r,'fe_start_s'), number(r,'pm_start_s')) for r in frame.values()}
        if len(stamps) != 1:
            raise ValueError('inconsistent frame')
        phase, fe, pm = stamps.pop()
        if phase not in ('up', 'down', 'idle', 'mixed') or fe is None or pm is None or pm < fe:
            raise ValueError('invalid timestamp or phase')
        if prev and (prev[0] != phase or fe <= prev[1] or pm <= prev[2]):
            raise ValueError('phase or monotonic clock changed')
        prev = phase, fe, pm
    last = len(frames) if last is None else last
    if not 2 <= first <= last <= len(frames):
        raise ValueError('select increments between sample 2 and the last sample')
    seqs = range(first, last+1)

    def global_row(i):
        return frames[i]['lan1','down']

    def rate(samples, field, stamp):
        # Integrate each source on its own clock. Missing intervals stay missing.
        amounts = elapsed = 0
        valid = 0
        for i, row in zip(seqs, samples):
            n = number(row,field)
            if n is not None:
                amounts += n
                elapsed += number(row,stamp) - number(global_row(i-1),stamp)
                valid += 1
        return {'mbps': round(8*amounts / elapsed / 1e6, 3) if valid else None,
                'intervals': valid}

    def counter(rows, field):
        values = [number(r,field) for r in rows]
        return sum(values) if None not in values else None

    samples = [global_row(i) for i in seqs]
    out = {'phase': phase, 'first': first, 'last': last, 'intervals': len(samples),
           'busiest_cpu_median_pct': median(number(r,'busiest_pct') for r in samples),
           'softirq_median_pct': median(number(r,'softirq_pct') for r in samples),
           'softnet_drop': counter(samples,'softnet_drop'),
           'softnet_squeeze': counter(samples,'softnet_squeeze'),
           'hw_marked_intervals': sum((number(r,'ct_hw') or 0)>0 for r in samples),
           'conntrack_valid_intervals': sum(r['ct_ok']=='1' for r in samples),
           'policy_samples': {i: {k:number(global_row(i), k) for k in HOOKS}
                              for i in frames if global_row(i)['fw_sample']=='1'}, 'ports': {}}
    for port in PORTS:
        pair = {}
        for d in DIRECTIONS:
            rows = [frames[i][port,d] for i in seqs]
            good = [r for r in rows if r['fe_ok']=='1' and r['fe_errors']=='0']
            valid = [r if r['fe_ok']=='1' and r['fe_errors']=='0' else
                     dict(r,bytes='NA',drop_packets='NA') for r in rows]
            pair[d] = {
                'physical': rate(rows, 'pm_bytes', 'pm_start_s'),
                'stable_fe_subset': rate(valid, 'bytes', 'fe_start_s'),
                'fe_valid_intervals': len(good),
                'fe_full_interval_count': sum(r['matched']==r['stable'] and
                                              (number(r,'matched') or 0)>0 for r in good),
                'fe_active_intervals': sum((number(r,'active') or 0)>0 for r in good),
                'fe_drop_packets': counter(valid, 'drop_packets'),
                'net_drop': counter(rows, 'net_drop'),
                'net_errors': counter(rows, 'net_errors')}
        # The same-port pair and link fields repeat in both directions.
        rows = [frames[i][port,'down'] for i in seqs]
        good = [r for r in rows if r['fe_ok']=='1' and r['fe_errors']=='0']
        pair['both_directions_active_intervals'] = sum(
            (number(r,'paired_active') or 0)>0 for r in good)
        pair['observed_link_mbps'] = sorted({number(r,'link_mbps') for r in rows
                                             if r['carrier']=='1' and r['link_mbps']!='NA'})
        pair['half_duplex_intervals'] = sum(r['carrier']=='1' and r['full_duplex']=='0' for r in rows)
        out['ports'][port] = pair
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv')
    parser.add_argument('--first', type=int, default=2)
    parser.add_argument('--last', type=int)
    args = parser.parse_args()
    try:
        with open(args.csv, newline='', encoding='utf-8-sig') as source:
            print(json.dumps(summary(csv.DictReader(source), args.first, args.last), indent=2))
    except (KeyError, ValueError, csv.Error, OSError, OverflowError) as exc:
        parser.error(str(exc))
