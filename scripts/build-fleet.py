"""Builds data/fleet.txt: registration → airliner type, build date, MSN, line number, operator.

Sources (downloaded monthly by GitHub Actions in the public kflyer/contrail-data repository):
  * ADS-B Exchange basic aircraft database (registration, ICAO type, year built)
  * OpenSky Network aircraft database (registration, type, built date, serial and line number, operator)
Only airliner and regional types are kept. A registration may appear on several lines when it has been
carried by more than one airframe; the app picks the airframe that fits the flight's date and type.

Output line:  REG~TYPE~BUILT~MSN~LN~OPERATOR   (BUILT is YYYY, YYYY-MM or YYYY-MM-DD, or empty; a leading c marks an estimate from the serial number)
"""
import csv, gzip, io, json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import date

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
OUT_DIR = os.environ.get('FLEET_OUT', os.path.join(ROOT, 'data'))
OUT = os.path.join(OUT_DIR, 'fleet.txt')
META = os.path.join(OUT_DIR, 'fleet-meta.json')
csv.field_size_limit(10_000_000)

AIRLINER = re.compile(r'^(A1[89]N|A2[01]N|A318|A319|A320|A321|A30[0-9B]|A310|A33[0-9]|A34[0-9]|A35[0-9K]|A388|BCS[13]|'
                      r'B7[0-9][0-9A-Z]|B3[789XM]M|B37M|B38M|B39M|B3XM|B52X|'
                      r'E1[3-9][0-9]|E2[0-9][0-9]|E75[LS]|E17[05]|E19[05]|E29[05]|E135|E145|E45X|'
                      r'CRJ[1-9X]|AT4[0-9]|AT7[0-9]|ATP|DH8[A-D]|DHC7|'
                      r'MD8[0-9]|MD90|MD11|DC10|DC9[0-9]|DC8[0-9]|B46[1-3]|RJ[0-9][0-9]|RJ1H|F70|F100|F28|'
                      r'SU95|C919|AJ27|C909|A148|A158|SF34|SB20|D328|J328|JS41|L101|IL96|IL86|T204|T214|A124|YK42|AN24|AN26|AN28|AN32|AN72|AN74)$')
UA = {'User-Agent': 'Contrail flight log fleet builder (github.com/kflyer/Contrail)'}


def fetch(url, timeout=300):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    print(f'  fetched {url} ({len(data) / 1e6:.1f} MB)')
    return data


def norm_reg(r):
    r = (r or '').strip().upper().replace(' ', '')
    return r if 3 <= len(r) <= 10 and re.match(r'^[A-Z0-9-]+$', r) else ''


def norm_built(v):
    v = (v or '').strip()
    m = re.match(r'^((19[3-9]\d|20[0-4]\d))(-(\d\d))?(-(\d\d))?', v)
    if not m:
        return ''
    y, mo, d = m.group(1), m.group(4), m.group(6)
    if int(y) > date.today().year + 1:
        return ''
    return y + (f'-{mo}' if mo and mo != '00' else '') + (f'-{d}' if mo and mo != '00' and d and d != '00' else '')


def clean(v, n=40):
    return re.sub(r'[~\n\r|]', ' ', (v or '').strip())[:n]


def adsbx():
    rows = []
    raw = gzip.decompress(fetch('https://downloads.adsbexchange.com/downloads/basic-ac-db.json.gz'))
    for line in raw.decode('utf8', 'replace').splitlines():
        line = line.strip().rstrip(',')
        if not line.startswith('{'):
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        t = (o.get('icaotype') or o.get('t') or '').strip().upper()
        reg = norm_reg(o.get('reg') or o.get('r'))
        if not reg or not AIRLINER.match(t) or o.get('mil') is True:
            continue
        rows.append({'reg': reg, 'type': t, 'built': norm_built(str(o.get('year') or '')), 'msn': '', 'ln': '',
                     'op': clean(o.get('ownop')), 'hex': (o.get('icao') or '').lower()})
    print(f'  ADS-B Exchange: {len(rows)} airliners')
    return rows


def opensky_urls():
    urls = []
    try:
        xml = fetch('https://s3.opensky-network.org/data-samples?list-type=2&prefix=metadata/', 60)
        keys = [e.text for e in ET.fromstring(xml).iter() if e.tag.endswith('Key')]
        keys = sorted(k for k in keys if re.search(r'aircraft-?database.*\.csv$', k, re.I))
        print('  OpenSky files:', ', '.join(keys[-4:]))
        complete = [k for k in keys if 'complete' in k]
        for k in (complete or keys)[::-1][:2]:
            urls.append('https://s3.opensky-network.org/data-samples/' + k)
    except Exception as e:  # noqa: BLE001
        print('  OpenSky listing failed:', e)
    urls.append('https://opensky-network.org/datasets/metadata/aircraftDatabase.csv')
    return urls


def opensky():
    for url in opensky_urls():
        try:
            raw = fetch(url, 600).decode('utf8', 'replace')
        except Exception as e:  # noqa: BLE001
            print('  OpenSky download failed:', url, e)
            continue
        q = "'" if raw.lstrip().startswith("'") else '"'
        rd = csv.reader(io.StringIO(raw), quotechar=q)
        head = [h.strip().strip("'\"").lower() for h in next(rd)]
        ix = {h: i for i, h in enumerate(head)}
        g = lambda r, k: r[ix[k]].strip() if k in ix and ix[k] < len(r) else ''
        rows = []
        for r in rd:
            t = g(r, 'typecode').upper()
            reg = norm_reg(g(r, 'registration'))
            if not reg or not AIRLINER.match(t):
                continue
            built = norm_built(g(r, 'built')) or norm_built(g(r, 'firstflightdate'))
            rows.append({'reg': reg, 'type': t, 'built': built, 'msn': clean(g(r, 'serialnumber'), 16),
                         'ln': clean(g(r, 'linenumber'), 12), 'op': clean(g(r, 'operator') or g(r, 'owner')),
                         'hex': g(r, 'icao24').lower()})
        print(f'  OpenSky: {len(rows)} airliners from {url}')
        if rows:
            return rows
    return []


def merge(sources):
    """One entry per airframe. Airframes are keyed by Mode S hex where known, otherwise registration+type."""
    frames = {}
    for name, rows in sources:
        for r in rows:
            key = (r['reg'], r['hex'] or r['type'])
            cur = frames.get(key)
            if not cur:
                frames[key] = dict(r)
                continue
            for k in ('built', 'msn', 'ln', 'op', 'type'):
                # OpenSky (listed second) has the richer airframe detail; prefer the more precise build date
                if r[k] and (not cur[k] or (k == 'built' and len(r[k]) > len(cur[k]) and r[k][:4] == cur[k][:4]) or (k in ('msn', 'ln') and name == 'opensky')):
                    cur[k] = r[k]
    # collapse airframes that are the same aircraft under the same reg (same type and build year)
    by_reg = {}
    for f in frames.values():
        lst = by_reg.setdefault(f['reg'], [])
        dup = next((x for x in lst if x['type'] == f['type'] and (not x['built'] or not f['built'] or x['built'][:4] == f['built'][:4])), None)
        if dup:
            for k in ('built', 'msn', 'ln', 'op'):
                if f[k] and (not dup[k] or len(f[k]) > len(dup[k])):
                    dup[k] = f[k]
        else:
            lst.append(f)
    return by_reg


# ---- build-date estimates from serial numbers -------------------------------------------------------------
# Airbus, Embraer, Bombardier and ATR serials run in build order; Boeing's shared MSN pool roughly does too.
# For an airframe without a build date, take the median build date of the nearest serials of the same
# series that do have one, and only when those neighbours agree (within 3 years). Estimates are written
# with a leading "c" (circa). Hold-out test on known airframes: median error ~2 months, 90% within 1.5 years.
def series(t):
    if re.match(r'^(A31[89]|A32[01]|A19N|A20N|A21N)$', t): return 'A320'
    if re.match(r'^A3[34]\d$', t): return 'A330'
    if t.startswith('A35'): return 'A350'
    if t.startswith('A38'): return 'A380'
    if t.startswith('BCS'): return 'A220'
    if t.startswith('B7') or re.match(r'^B3[789X]M$', t): return 'BOEING'
    if t.startswith('A30') or t == 'A310': return 'A300'
    if t.startswith('AT'): return 'ATR'
    return t


def _yr(b):
    p = b.split('-')
    return int(p[0]) + ((int(p[1]) - 1) / 12 if len(p) > 1 else .5)


def estimate_built(by_reg, k=4):
    import bisect, statistics
    idx = {}
    for frames in by_reg.values():
        for f in frames:
            if f['built'] and f['msn'].isdigit():
                idx.setdefault(series(f['type']), []).append((int(f['msn']), _yr(f['built'])))
    for v in idx.values():
        v.sort()
    n = 0
    for frames in by_reg.values():
        for f in frames:
            pts = idx.get(series(f['type']))
            if f['built'] or not pts or not f['msn'].isdigit():
                continue
            i = bisect.bisect_left(pts, (int(f['msn']), -1))
            lo, hi = pts[max(0, i - k):i], pts[i:i + k]
            if len(lo) < 2 or len(hi) < 2:
                continue
            ys = sorted(p[1] for p in lo + hi)
            if ys[-2] - ys[1] > 3:
                continue
            y = statistics.median(ys)
            f['built'] = f'c{int(y)}-{int((y % 1) * 12) + 1:02d}'
            n += 1
    return n


def main():
    sources = []
    for name, fn in (('adsbx', adsbx), ('opensky', opensky)):
        try:
            sources.append((name, fn()))
        except Exception as e:  # noqa: BLE001
            print(f'  {name} failed: {e}')
    if not any(rows for _, rows in sources):
        sys.exit('No fleet source could be downloaded; leaving data/fleet.txt unchanged')
    by_reg = merge(sources)
    estimated = estimate_built(by_reg)
    print(f'  estimated build dates from serials: {estimated}')
    lines = []
    for reg in sorted(by_reg):
        for f in sorted(by_reg[reg], key=lambda x: x['built'] or '0'):
            lines.append('~'.join([reg, f['type'], f['built'], f['msn'], f['ln'], f['op']]))
    with open(OUT, 'w', encoding='utf8') as fh:
        fh.write('\n'.join(lines))
    meta = {'built': date.today().isoformat(), 'stamp': __import__('datetime').datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'registrations': len(by_reg), 'airframes': len(lines),
            'withBuildDate': sum(1 for l in lines if l.split('~')[2] and not l.split('~')[2].startswith('c')),
            'estimatedBuildDate': estimated,
            'sources': {n: len(r) for n, r in sources}}
    with open(META, 'w') as fh:
        json.dump(meta, fh, indent=1)
    print(json.dumps(meta))


if __name__ == '__main__':
    main()
