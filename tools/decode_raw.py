#!/usr/bin/env python3
"""Turn an ebusd log with raw logging on (`ebusctl raw`) into one line per telegram.

usage: decode_raw.py LOG [--csv encon/3c.Sky300.csv ...] [--not-from 31] [--from 1f]
                     [--since HH:MM:SS] [--until HH:MM:SS] [--pbsb 4091 ...] [--max-repeat N] [--summary]

--pbsb keeps only these commands. --max-repeat N hides, in the timeline, telegrams (same sender, target,
PBSB and data) that occur more than N times in the selection, which removes the periodic chatter.

--summary prints each different telegram once (sender, target, PBSB, data) with its count, first and
last time and the number of different answers, instead of the timeline.

Reads lines such as
  2026-12-24 23:41:02.123 [bus notice] <3c...   (an optional `docker logs -t` timestamp in front is ignored)
and prints: time, QQ>ZZ, PBSB, master data, answer, a name from the CSV when one matches, and notes
(crc error, no ack, cut). Stdlib only.
"""
import argparse
import os
import re
import sys

LINE = re.compile(r'(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d\.\d+) \[bus notice\] (.*)$')
MASTER_NIBBLES = {0x0, 0x1, 0x3, 0x7, 0xF}


def is_master(a):
    return (a >> 4) in MASTER_NIBBLES and (a & 0xF) in MASTER_NIBBLES


def crc8(data):
    """eBUS CRC (polynomial 0x9b), over the bytes as sent on the wire (escaped)."""
    crc = 0
    for b in data:
        for i in range(8):
            poly = 0x9B if crc & 0x80 else 0
            crc = ((crc << 1) & 0xFF) | ((b >> (7 - i)) & 1)
            crc ^= poly
    return crc


def escape(b):
    return [0xA9, 0x00] if b == 0xA9 else [0xA9, 0x01] if b == 0xAA else [b]


class Reader:
    def __init__(self, wire):
        self.w, self.p = wire, 0

    def left(self):
        return len(self.w) - self.p

    def byte(self):
        """next logical byte (unescaped) and its wire bytes"""
        if self.p >= len(self.w):
            raise IndexError
        b = self.w[self.p]
        self.p += 1
        if b == 0xA9:
            if self.p >= len(self.w):
                raise IndexError
            n = self.w[self.p]
            self.p += 1
            return (0xA9 if n == 0 else 0xAA), [0xA9, n]
        return b, [b]


def parse(wire):
    """wire bytes between two SYN -> dict"""
    r = Reader(wire)
    t = {'notes': []}
    try:
        raw = []
        hdr = []
        for _ in range(5):
            b, w = r.byte()
            hdr.append(b)
            raw += w
        qq, zz, pb, sb, nn = hdr
        data = []
        for _ in range(nn):
            b, w = r.byte()
            data.append(b)
            raw += w
        crc, _ = r.byte()
        t.update(qq=qq, zz=zz, pbsb='%02x%02x' % (pb, sb), data=data)
        if crc != crc8(raw):
            t['notes'].append('master crc error')
        t['kind'] = 'BC' if zz == 0xFE else 'MM' if is_master(zz) else 'MS'
        if zz != 0xFE:
            if not r.left():
                t['notes'].append('no ack: nobody answered')
                return t
            ack, _ = r.byte()
            if ack != 0x00:
                t['notes'].append('ack=%02x' % ack)
            if t['kind'] == 'MS':
                if not r.left():
                    t['notes'].append('acked, no answer')
                    return t
                raw = []
                n2, w = r.byte()
                raw += w
                ans = []
                for _ in range(n2):
                    b, w = r.byte()
                    ans.append(b)
                    raw += w
                crc, _ = r.byte()
                t['answer'] = ans
                if crc != crc8(raw):
                    t['notes'].append('answer crc error')
                try:
                    ack, _ = r.byte()
                    if ack != 0x00:
                        t['notes'].append('final ack=%02x' % ack)
                except IndexError:
                    t['notes'].append('no final ack')
        if r.left():
            t['notes'].append('extra bytes: ' + bytes(wire[r.p:]).hex())
    except IndexError:
        t['notes'].append('cut: ' + bytes(wire).hex())
    return t


def load_csv(paths):
    """(zz, pbsb, id-prefix hex) -> name, from ebusd CSV files named ZZ.<circuit>.csv"""
    names = []
    for path in paths:
        m = re.match(r'([0-9a-f]{2})\.', os.path.basename(path))
        file_zz = m.group(1) if m else ''
        with open(path, encoding='utf-8') as f:
            for line in f:
                if line.startswith('#') or line.startswith('*') or not line.strip():
                    continue
                c = line.rstrip('\n').split(',')
                if len(c) < 8 or not re.fullmatch(r'[0-9a-fA-F]{4}', c[6] or ''):
                    continue
                zz = (c[5] or file_zz).lower()
                names.append((zz, c[6].lower(), c[7].lower(), '%s %s' % (c[0], c[2])))
    names.sort(key=lambda n: -len(n[2]))  # longest id first
    return names


def find_name(names, t):
    zz = '%02x' % t['zz']
    data = bytes(t['data']).hex()
    hits = [n[3] for n in names if n[0] in (zz, 'fe', '') and n[1] == t['pbsb'] and data.startswith(n[2])
            and (n[0] == zz or t['zz'] == 0xFE or n[0] == '')]
    seen = []
    for h in hits:
        if h not in seen:
            seen.append(h)
    return ' | '.join(seen[:3])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('log')
    ap.add_argument('--csv', action='append', default=[])
    ap.add_argument('--not-from', action='append', default=[], help='hide telegrams from this master (hex)')
    ap.add_argument('--from', dest='only_from', action='append', default=[], help='only telegrams from this master')
    ap.add_argument('--since', default='')
    ap.add_argument('--until', default='')
    ap.add_argument('--pbsb', action='append', default=[])
    ap.add_argument('--max-repeat', type=int, default=0)
    ap.add_argument('--summary', action='store_true')
    a = ap.parse_args()
    names = load_csv(a.csv)
    carry = ''
    carry_time = None
    shown = total = 0
    groups = {}
    collisions = 0
    rows = []
    pbsb = [x.lower() for x in a.pbsb]
    with open(a.log, encoding='utf-8', errors='replace') as f:
        for line in f:
            m = LINE.search(line)
            if not m:
                continue
            ts, body = m.group(1)[11:], m.group(2).strip()
            if not re.match(r'(\.\.\.)?[<>]', body):
                continue  # other bus notices (new master, symbol rate)
            cont_in = body.startswith('...')
            cont_out = body.endswith('...')
            hexs = re.sub(r'[<>.\s]', '', body)
            if cont_in and carry:
                hexs, ts = carry + hexs, carry_time
            carry, carry_time = '', None
            if cont_out:
                carry, carry_time = hexs, ts
                continue
            try:
                wire = list(bytes.fromhex(hexs))
            except ValueError:
                print('%s  ?? %s' % (ts, body))
                continue
            if len(wire) < 3:
                # a lone byte is what is left of two masters starting at once (wired AND of their addresses)
                collisions += 1
                continue
            total += 1
            t = parse(wire)
            if 'qq' not in t:
                print('%s  ?? %s' % (ts, ' '.join(t['notes'])))
                continue
            q = '%02x' % t['qq']
            if q in a.not_from or (a.only_from and q not in a.only_from):
                continue
            if (a.since and ts < a.since) or (a.until and ts > a.until):
                continue
            if pbsb and t['pbsb'] not in pbsb:
                continue
            shown += 1
            ans = bytes(t['answer']).hex(' ') if 'answer' in t else '-'
            key = (q, '%02x' % t['zz'], t['pbsb'], bytes(t['data']).hex(' ') or '(none)')
            if a.summary:
                g = groups.setdefault(key, {'n': 0, 'first': ts, 'answers': {}, 'name': find_name(names, t)})
                g['n'] += 1
                g['last'] = ts
                g['answers'][ans] = g['answers'].get(ans, 0) + 1
                continue
            rows.append((key, '%s  %s>%02x %s %s  %-24s / %-30s %s%s' % (
                ts, q, t['zz'], t['kind'], t['pbsb'], bytes(t['data']).hex(' ') or '(none)', ans,
                find_name(names, t), ('  [' + '; '.join(t['notes']) + ']') if t['notes'] else '')))
    counts = {}
    for key, _ in rows:
        counts[key] = counts.get(key, 0) + 1
    hidden = 0
    for key, text in rows:
        if a.max_repeat and counts[key] > a.max_repeat:
            hidden += 1
            continue
        print(text)
    if hidden:
        print('# %d periodic telegrams hidden (--max-repeat %d)' % (hidden, a.max_repeat), file=sys.stderr)
    for key, g in sorted(groups.items()):
        answers = sorted(g['answers'].items(), key=lambda x: -x[1])
        print('%s>%s %s  %-24s x%-5d %s..%s  %s' % (key[0], key[1], key[2], key[3], g['n'], g['first'], g['last'], g['name']))
        for ans, n in answers[:4]:
            print('        / %-40s x%d' % (ans, n))
        if len(answers) > 4:
            print('        / ... %d more different answers' % (len(answers) - 4))
    print('# %d telegrams shown of %d, %d arbitration collisions' % (shown, total, collisions), file=sys.stderr)


if __name__ == '__main__':
    main()
