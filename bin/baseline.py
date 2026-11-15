#!/usr/bin/env python3
"""The baseline: for one item, monster, skill or mechanic, does uaRO differ from official, and how sure are we? Design: docs/baseline.md.
  baseline.py item <id|name>          baseline.py mob <id|name>          baseline.py skill <const|name|id>          baseline.py mechanic <battle option>
  baseline.py --claims [item|mob|skill]   one verdict line for every change the uaRO wiki currently claims (data/uaro-claims.jsonl)
  baseline.py override <kind> <id> --field NAME=VALUE ... --source screenshot|patch-note|author-note|client|wiki --ref TEXT [--date YYYY-MM-DD]
                                       [--change modified|added|removed|same]     record uaRO-side evidence in data/uaro-overrides.jsonl
  baseline.py --overrides             check and list data/uaro-overrides.jsonl
  baseline.py --coverage              what each layer holds right now, and the gaps
Add --json for machine output. The compare_*.py tools print the same verdict after their tables.

Layers (see docs/baseline.md): official = client text, iRO wiki, RateMyServer; emulators = Hercules, rAthena (each pre-re and re); uaRO = overrides, then Hercules.
Every verdict carries change (same / differs / unknown), status (confirmed / unconfirmed / unknown), confidence (high / medium / low) and which sources agree or disagree.
"""
import argparse, functools, glob, json, os, re, sys
from datetime import date
from pathlib import Path
import common
from common import ROOT

AUTH = {'screenshot': 5, 'patch-note': 4, 'author-note': 3, 'client': 2, 'wiki': 1}   # uaRO-side evidence, strongest first; wiki = the uaRO wiki's own claim
CONFIRMING = 1                                                                        # evidence of this authority or higher makes a verdict "confirmed"; the maintainer accepts the uaRO wiki's claims at their word (every type counts)
PRIORITY = ['client', 'herc', 'rath', 'rms', 'irowiki']                               # tie-break order among official evidence
FIELDS = {'item': ['Buy', 'Sell', 'Weight', 'Atk', 'Def', 'Slots', 'Level'],
          'mob': ['Level', 'Hp', 'Exp', 'JExp', 'Atk', 'Def', 'Mdef', 'Str', 'Agi', 'Vit', 'Int', 'Dex', 'Luk', 'Size', 'Race', 'Element', 'Speed'],
          'skill': ['MaxLevel', 'Range', 'Element', 'SP', 'CastTime', 'AfterCast', 'CoolDown', 'Quest'],
          'mechanic': ['Value']}
ERA_MODE = {'pre-re': 'pre-re', 'renewal-only': 're'}

def group_mode(label):
    """'herc pre-re' -> ('herc', 'pre-re'); 'client' -> ('client', None)."""
    g, _, m = label.partition(' ')
    return g, (m or None)

def norm(v):
    """Comparable form of a value: trimmed, lower case, numbers without a trailing .0, booleans folded to yes/no."""
    if v is None: return None
    s = str(v).strip().lower()
    if s.endswith('%') and re.fullmatch(r'[\d.]+%', s): s = s[:-1]
    if s in ('true', 'on'): return 'yes'
    if s in ('false', 'off'): return 'no'
    try:
        f = float(s); return str(int(f)) if f == int(f) else str(f)
    except ValueError: return re.sub(r'\s+', ' ', s)

# ---------------------------------------------------------------- loaders: {label: record or None}, record fields are strings

@functools.lru_cache(maxsize=None)
def _item_index(label):
    """{id: record, lower-case name: record} for one emulator database, parsed once (a sweep looks up hundreds of items)."""
    import compare_item as ci, yaml
    g, mode = group_mode(label); out = {}
    if g == 'herc':
        for b in ci.herc_blocks(f'{ROOT}/hercules/db/{mode}/item_db.conf'):
            rec = {'Name': ci.herc_get(b, 'Name'), 'Type': (ci.herc_get(b, 'Type') or '').replace('IT_', ''), 'Buy': ci.herc_get(b, 'Buy'), 'Sell': ci.herc_get(b, 'Sell'),
                   'Weight': ci.herc_get(b, 'Weight'), 'Atk': ci.herc_get(b, 'Atk'), 'Def': ci.herc_get(b, 'Def'), 'Slots': ci.herc_get(b, 'Slots'),
                   'Level': ci.herc_get(b, 'Level') or ci.herc_get(b, 'EquipLv'), '_id': ci.herc_get(b, 'Id')}
            if rec['_id']: out[rec['_id']] = rec; out[(rec['Name'] or '').lower()] = rec
    else:
        for f in sorted(glob.glob(f'{ROOT}/rathena/db/{mode}/item_db_*.yml')):
            for d in yaml.load(Path(f).read_text(encoding='utf-8'), Loader=common.YAML_LOADER).get('Body', []):
                rec = {'Name': d.get('Name'), 'Type': d.get('Type'), 'Buy': d.get('Buy'), 'Sell': d.get('Sell'), 'Weight': d.get('Weight'), 'Atk': d.get('Attack'),
                       'Def': d.get('Defense'), 'Slots': d.get('Slots'), 'Level': d.get('EquipLevelMin'), '_id': str(d['Id'])}
                out[rec['_id']] = rec; out[(rec['Name'] or '').lower()] = rec
    return out

def load_item(key):
    import compare_item as ci, rms
    labels = ['herc pre-re', 'herc re', 'rath pre-re', 'rath re']
    srcs = {l: ci.norm(_item_index(l).get(key.lower())) for l in labels}
    iid = key if key.isdigit() else next((s['_id'] for s in srcs.values() if s and s.get('_id')), None)
    if iid and not key.isdigit():   # a name can differ between databases: reload the others by id
        for l in labels:
            if not srcs[l]: srcs[l] = ci.norm(_item_index(l).get(iid))
    ir = ci.from_irowiki(iid) if iid else None
    srcs['irowiki'] = ci.norm(ir[0], emulator=False) if ir else None
    cl = ci.from_client(iid) if iid else None
    srcs['client'] = ci.norm(cl[0], emulator=False) if cl else None
    for m in ('pre-re', 're'):
        r = rms.load('item', m, iid) if iid else None
        srcs[f'rms {m}'] = ci.norm(r, emulator=False) if r else None
    name = next((v['Name'] for k, v in srcs.items() if v and v.get('Name') and k.startswith(('client', 'irowiki'))), None) or next((v['Name'] for v in srcs.values() if v and v.get('Name')), None)
    text = {'client (' + common.client_label(ROOT) + ')': ' '.join(cl[1]) if cl else None, 'irowiki': ir[1] if ir else None}
    return {'id': iid, 'name': name, 'sources': srcs, 'extra': {'client_variant': common.client_file_info(ROOT)['index'].get('variant'), 'text': text}}

@functools.lru_cache(maxsize=None)
def _mobs():
    import compare_mob as cm
    return {'herc pre-re': cm.herc('pre-re'), 'herc re': cm.herc('re'), 'rath pre-re': cm.rath('pre-re'), 'rath re': cm.rath('re')}

@functools.lru_cache(maxsize=None)
def _aegis_items():
    """{aegis name: (item id, is a card)} from the Hercules renewal item database (a superset of the pre-renewal one) and rAthena's."""
    import compare_item as ci
    out = {}
    for b in ci.herc_blocks(f'{ROOT}/hercules/db/re/item_db.conf'):
        i, n = ci.herc_get(b, 'Id'), ci.herc_get(b, 'Name')
        if i and n: out[n] = (i, ci.herc_get(b, 'Type') == 'IT_CARD')
    for f in glob.glob(f'{ROOT}/rathena/db/re/item_db_*.yml'):
        for i, n, t in re.findall(r'^  - Id: (\d+)\n    AegisName: (\S+)\n(?:    .*\n)*?    Type: (\w+)', Path(f).read_text(encoding='utf-8'), re.M): out.setdefault(n.strip('"\''), (i, t == 'Card'))
    return out

def pct(rate):
    """Drop rate out of 10000 -> percent string."""
    return f'{rate / 100:.2f}'.rstrip('0').rstrip('.') + '%'

def drop_fields(rec):
    """Drop rows 'Drop:<item id>' / 'MvpDrop:<item id>' at the uaRO server rates (item x5 capped, MvP drop x3, cards x5, boss cards x1), the way the wiki states them."""
    import renewal_items
    items = _aegis_items(); out = {}
    boss, mvp = rec.pop('Boss', False), rec.pop('Mvp', False)
    for field, prefix, k in (('Drops', 'Drop', 'drop'), ('MvpDrops', 'MvpDrop', 'mvp')):
        for aegis, rate in (rec.pop(field, None) or {}).items():
            iid, card = items.get(aegis, (aegis, False))
            out[f'{prefix}:{iid}'] = pct(renewal_items.uaro_rate(rate, k, card, boss, mvp)[0])
    return out

def load_mob(key):
    import rms
    data = _mobs()
    ids = sorted({i for d in data.values() for i, v in d.items() if str(i) == key or (v['Name'] or '').lower() == key.lower()})
    if not ids: return None
    i = ids[0]
    srcs = {k: ({f: (None if v is None else str(v)) for f, v in d[i].items() if f not in ('Drops', 'MvpDrops', 'Boss', 'Mvp')} if i in d else None) for k, d in data.items()}
    for k, d in data.items():
        if i in d: srcs[k].update(drop_fields(dict(d[i])))
    for m in ('pre-re', 're'):
        r = rms.load('mob', m, i)
        if r and m == 're': r.pop('Atk', None)   # RMS shows renewal ATK/MATK as text; the emulators' ATK/MATK pair is not comparable
        srcs[f'rms {m}'] = r
    name = next((v['Name'] for v in srcs.values() if v and v.get('Name')), None)
    return {'id': str(i), 'name': name, 'sources': srcs, 'extra': {'other_ids': [str(x) for x in ids[1:]]}}

@functools.lru_cache(maxsize=None)
def _skills():
    import compare_skill as cs
    return {'herc pre-re': cs.herc('pre-re'), 'herc re': cs.herc('re'), 'rath pre-re': cs.rath('pre-re'), 'rath re': cs.rath('re')}

def load_skill(key):
    import rms
    data = _skills()
    ids = sorted({i for d in data.values() for i, v in d.items() if str(i) == key or (v['Const'] or '').lower() == key.lower() or (v['Name'] or '').lower() == key.lower()})
    if not ids: return None
    i = ids[0]
    srcs = {k: ({f: (None if v is None else str(v)) for f, v in d[i].items()} if i in d else None) for k, d in data.items()}
    for m in ('pre-re', 're'):
        srcs[f'rms {m}'] = rms.load('skill', m, i)
    for rec in srcs.values():   # the databases pad per-level lists past the skill's max level; drop the padding
        if rec and str(rec.get('MaxLevel') or '').isdigit():
            for f in ('Range', 'SP', 'CastTime', 'AfterCast', 'CoolDown'):
                v = rec.get(f)
                if v and ',' in v:
                    vals = v.split(',')[:int(rec['MaxLevel'])]; rec[f] = vals[0] if len(set(vals)) == 1 else ','.join(vals)
    name = next((v['Name'] for v in srcs.values() if v and v.get('Name')), None)
    const = next((v['Const'] for v in srcs.values() if v and v.get('Const')), None)
    return {'id': str(i), 'name': f'{name} ({const})' if const else name, 'sources': srcs, 'extra': {'const': const, 'plain': name}}

def _conf(dirpath):
    out = {}
    for f in sorted(glob.glob(f'{dirpath}/*.conf')):
        for l in Path(f).read_text(encoding='utf-8', errors='replace').splitlines():
            m = re.match(r'^([A-Za-z_][\w]*)\s*:\s*([^/\s][^/]*?)\s*(?://.*)?$', l)
            if m and m.group(1) != 'import': out[m.group(1).lower()] = {'Value': m.group(2).strip(), '_file': os.path.basename(f)}
    return out

def load_mechanic(key):
    h, r = _conf(f'{ROOT}/hercules/conf/map/battle'), _conf(f'{ROOT}/rathena/conf/battle')
    k = key.lower()
    if k not in h and k not in r: return None
    return {'id': k, 'name': k, 'sources': {'herc': h.get(k), 'rath': r.get(k)}, 'extra': {}}

LOADERS = {'item': load_item, 'mob': load_mob, 'skill': load_skill, 'mechanic': load_mechanic}

# ---------------------------------------------------------------- uaRO layer: overrides (evidence) and claims (the wiki's say-so)

def overrides(root=None):
    f = Path(root or ROOT) / 'data/uaro-overrides.jsonl'
    return [json.loads(l) for l in f.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')] if f.exists() else []

def check_override(o):
    """List of problems with one override record (empty when fine)."""
    bad = []
    if o.get('kind') not in FIELDS: bad.append(f"kind must be one of {', '.join(FIELDS)}")
    if o.get('id') in (None, ''): bad.append('id missing')
    if o.get('change', 'modified') not in ('modified', 'added', 'removed', 'same'): bad.append('change must be modified, added, removed or same')
    src = o.get('source') or {}
    if src.get('type') not in AUTH: bad.append(f"source.type must be one of {', '.join(AUTH)}")
    if not src.get('ref'): bad.append('source.ref missing (say where the evidence is: screenshot path, patch note file, ...)')
    for f in (o.get('fields') or {}):
        if o.get('kind') in FIELDS and f not in FIELDS[o['kind']] + ['Name', 'Script', 'Effect']: bad.append(f"unknown field {f} for {o['kind']}")
    return bad

def best_overrides(kind, key, root=None):
    """{field: override} the strongest evidence per field (highest authority, then newest date), plus the strongest thing-level change override."""
    rows = [o for o in overrides(root) if o.get('kind') == kind and str(o.get('id')).lower() == str(key).lower()]
    rank = lambda o: (AUTH.get(o['source']['type'], 0), o['source'].get('date') or '')
    fields, change = {}, None
    for o in sorted(rows, key=rank):
        for f, v in (o.get('fields') or {}).items(): fields[f] = (v, o)
        if o.get('change', 'modified') in ('added', 'removed', 'same') and not o.get('fields'): change = o
    return fields, change

def claims_for(kind, tid, names, root=None):
    f = Path(root or ROOT) / 'data/uaro-claims.jsonl'
    if not f.exists(): return []
    sq = common._squash
    want = {sq(n) for n in names if n}
    out = []
    for c in map(json.loads, f.read_text(encoding='utf-8').splitlines()):
        if kind in ('item', 'mob') and c['kind'] == kind and tid and int(tid) in c['ids']: out.append(c)
        elif kind == 'skill' and c['kind'] == 'class':
            parts = [c['name']] + [p for p in re.split(r'\s*/\s*|\s*\(', c['name'])]
            if want & {sq(p.rstrip(')')) for p in parts if p}: out.append(c)
    return out

CLAIM_PATTERNS = {'item': {'Level': r'^Required Level (\d+)', 'Atk': r'^ATK (\d+)\s*$', 'Def': r'^DEF (\d+)\s*$', 'Weight': r'^Weight (\d+)\s*$', 'Slots': r'^(?:(\d) slots?|(No) slots)\s*$'},
                  'mob': {'Hp': r'^HP ([\d,]+)\s*$', 'Level': r'^Level (\d+)\s*$'}}

def drop_claims(text, names=None):
    """'Healing Staff (1625): 0.35%' and 'Yggdrasil Leaf: drop removed' lines -> {'Drop:<id>': '0.35%'}. A line without an id takes it from `names` ({name: id})."""
    out, ids = {}, ({} if isinstance(names, str) else dict(names or {}))
    if isinstance(names, str):   # the Original column: learn name -> id from its lines
        ids = {m.group(1): m.group(2) for l in names.split('\n') for m in [re.match(r'^(.+?)\s*\((\d+)\):', l.strip())] if m}
    for line in (text or '').split('\n'):
        line = re.sub(r'\s*\(was[^)]*\)\s*$', '', line.strip())   # "(was 0.50%)": the wiki's own Original, ignored
        m = re.match(r'^(.+?)\s*(?:\((\d+)\)|\s(\d{3,6}))?:\s*(?:([\d.]+)%|(drop removed|removed))\s*$', line)
        iid = m and (m.group(2) or m.group(3) or ids.get(m.group(1)))
        if iid: out[f'Drop:{iid}'] = (m.group(4) + '%') if m.group(4) else '0%'
    return out

def claim_values(kind, text, ref_text=None):
    """Structured values the wiki's free text states outright on a line of its own ("Required Level 85", "HP 12,500,000"): {field: value}. Nothing is guessed from sentences."""
    out = {}
    if kind == 'mob': out.update(drop_claims(text, ref_text))
    for f, pat in CLAIM_PATTERNS.get(kind, {}).items():
        m = re.search(pat, text or '', re.M)
        if m: out[f] = '0' if 'No' in m.groups() else next(g for g in m.groups() if g).replace(',', '')
    return out

def claim_skill_ids(root=None):
    """Skill ids whose name matches a row of the wiki's class-changes page (those rows carry no id)."""
    f = Path(root or ROOT) / 'data/uaro-claims.jsonl'
    if not f.exists(): return []
    sq = common._squash
    names = {}
    for c in map(json.loads, f.read_text(encoding='utf-8').splitlines()):
        if c['kind'] == 'class':
            for p in [c['name']] + re.split(r'\s*/\s*|\s*\(', c['name']): names[sq(p.rstrip(')'))] = c['name']
    ids = set()
    for d in _skills().values():
        for i, v in d.items():
            if sq(v.get('Name') or '') in names or sq(v.get('Const') or '') in names: ids.add(i)
    return sorted(ids)

def _line_key(l): return re.sub(r'[^a-z0-9%+.]', '', l.lower())

def claim_parts(c):
    """The wiki's own words, split by line: what uaRO states that the Original column does not have ('stated'), what the Original had that uaRO no longer lists
    ('dropped'), and how many lines are the same. Taken at the wiki's word; kept apart from the database layers, never merged into their values."""
    orig = [l for l in c['original'].split('\n') if l.strip() and l.strip() != '–']
    new = [l for l in c['uaro'].split('\n') if l.strip()]
    ok, nk = {_line_key(l) for l in orig}, {_line_key(l) for l in new}
    return {'page': c['page'], 'line': c['line'], 'stated': [l for l in new if _line_key(l) not in ok], 'dropped': [l for l in orig if _line_key(l) not in nk],
            'unchanged': sum(1 for l in new if _line_key(l) in ok)}

# ---------------------------------------------------------------- judging

def era_of(kind, sources):
    if kind == 'mechanic': return 'both'
    if any(sources.get(k) for k in ('herc pre-re', 'rath pre-re', 'rms pre-re')): return 'pre-re'
    if any(sources.get(k) for k in ('herc re', 'rath re', 'rms re')): return 'renewal-only'
    return None

def voting(kind, era, sources, client_variant):
    """Labels whose values count as official evidence for this era, in tie-break order; the rest are context (shown, not counted)."""
    out, context = [], []
    for label, rec in sources.items():
        if not rec: continue
        g, m = group_mode(label)
        if kind == 'mechanic': ok = True
        elif m: ok = ERA_MODE.get(era) == m
        else: ok = era == 'renewal-only' or (g == 'client' and client_variant == 'Pre-Renewal')   # client text and iRO wiki describe the current (renewal) client
        (out if ok else context).append(label)
    key = lambda l: PRIORITY.index(group_mode(l)[0])
    return sorted(out, key=key), sorted(context, key=key)

def official_value(field, sources, voters):
    vals = [(l, sources[l][field]) for l in voters if sources[l].get(field) not in (None, '')]
    if not vals: return None
    groups = {}
    for l, v in vals: groups.setdefault(norm(v), []).append((l, v))
    best = sorted(groups.values(), key=lambda g: (-len(g), min(PRIORITY.index(group_mode(l)[0]) for l, _ in g)))
    win, rest = best[0], best[1:]
    tie = bool(rest) and len(rest[0]) == len(win)
    conf = 'high' if len(win) >= 2 and not rest else ('low' if tie else 'medium')
    return {'value': win[0][1], 'agree': [l for l, _ in win], 'disagree': {l: v for g in rest for l, v in g}, 'confidence': conf}

def judge(kind, key, root=None):
    t = LOADERS[kind](key)
    if not t: return None
    srcs = t['sources']
    era = era_of(kind, srcs)
    variant = t['extra'].get('client_variant')
    voters, context = voting(kind, era, srcs, variant) if era else ([], list(srcs))
    ov_fields, ov_change = best_overrides(kind, t['id'], root)
    claims = claims_for(kind, t['id'], [t['name'], t['extra'].get('plain'), t['extra'].get('const')], root)
    for c in claims:   # a value the wiki states for uaRO counts as the weakest override (unconfirmed)
        for f, v in claim_values(kind, c['uaro'], c['original']).items(): ov_fields.setdefault(f, (v, {'source': {'type': 'wiki', 'ref': f"{c['page']}:{c['line']}"}}))
    base = 'herc' if kind == 'mechanic' else f'herc {ERA_MODE.get(era, "pre-re")}'
    rows, notes = [], []
    extra = sorted({f for r in srcs.values() if r for f in r if f.startswith(('Drop:', 'MvpDrop:'))} | {f for f in ov_fields if f.startswith(('Drop:', 'MvpDrop:'))})
    for f in FIELDS[kind] + extra:
        off = official_value(f, srcs, voters)
        ov = ov_fields.get(f)
        if ov:
            ty = ov[1]['source']['type']
            uval, basis, strong = ov[0], (f"uaRO wiki claim ({ov[1]['source']['ref']})" if ty == 'wiki' else f"override ({ty}: {ov[1]['source']['ref']})"), AUTH[ty] >= CONFIRMING
        elif srcs.get(base) and srcs[base].get(f) not in (None, ''):
            uval, basis, strong = srcs[base][f], f'{base} (inferred, no uaRO evidence)', False
        else: uval, basis, strong = None, None, False
        if off is None and uval is None: continue
        if off is None and uval is not None and f.startswith(('Drop:', 'MvpDrop:')) and voters:   # official has no such drop: uaRO added it
            change, status, conf = 'differs', ('confirmed' if strong else 'unconfirmed'), 'high'
            basis += ' [drop not in official data: added]'
        elif off is None or uval is None: change, status, conf = 'unknown', 'unknown', 'low'
        else:
            change = 'same' if norm(off['value']) == norm(uval) else 'differs'
            status = 'confirmed' if strong else 'unconfirmed'
            conf = off['confidence']
        rows.append({'field': f, 'official': off['value'] if off else None, 'official_agree': off['agree'] if off else [], 'official_disagree': off['disagree'] if off else {},
                     'uaro': uval, 'basis': basis, 'change': change, 'status': status, 'confidence': conf})
    for c in claims:   # does the wiki's "Original" column match what the official sources say?
        for f, v in claim_values(kind, c['original']).items():
            o = next((r for r in rows if r['field'] == f and r['official'] is not None), None)
            if o and norm(o['official']) != norm(v): notes.append(f"{c['page']}:{c['line']}: the wiki's Original says {f.replace('Drop:', 'drop of item ')} {v}, but the official sources say {o['official']} ({', '.join(o['official_agree'])}).")
    # existence and mode-sensitivity notes
    if era == 'renewal-only': notes.append('Renewal-only content: compared with its renewal version (uaRO added it on top of the pre-renewal base).')
    if era == 'pre-re':
        mode_diff = [f for f in FIELDS[kind] if srcs.get('herc pre-re') and srcs.get('herc re') and norm(srcs['herc pre-re'].get(f)) != norm(srcs['herc re'].get(f)) and srcs['herc re'].get(f) not in (None, '')]
        if mode_diff: notes.append('Hercules pre-re and re differ in ' + ', '.join(mode_diff) + ': uaRO could use either; check in game before relying on it.')
    if voters and len(voters) == 1 and group_mode(voters[0])[0] in ('herc', 'rath'): notes.append(f'Only {voters[0]} is available as official evidence: emulator data, no client, wiki or RMS to cross-check.')
    if kind == 'mechanic': notes.append('Mechanics: both emulators ship their own defaults; neither is an iRO source. Use overrides/claims (screenshots, patch notes) for the uaRO side.')
    if kind == 'mob' and extra: notes.append('Drop rows are official drop rates with the uaRO server multipliers applied (item x5 capped at 100%, MvP drop x3, cards x5, MvP and mini-boss cards x1), the way the wiki states them. RateMyServer drops are not compared yet.')
    if kind == 'item' and not srcs.get('client'): notes.append('No client text for this id (index/iteminfo.jsonl).')
    text = {k: v for k, v in (t['extra'].get('text') or {}).items() if v}
    for label, rec in srcs.items():
        if rec and label.startswith('rms'):
            if rec.get('Description'): text[label] = rec['Description']
            if rec.get('iRO'): text.setdefault('rms iRO text', rec['iRO'])
    # overall
    diffs = [r for r in rows if r['change'] == 'differs']
    overall = {'change': 'unknown', 'status': 'unknown', 'confidence': 'low', 'reason': ''}
    if ov_change and ov_change.get('change') in ('added', 'removed'):
        o = ov_change
        overall = {'change': o['change'], 'status': 'confirmed' if AUTH[o['source']['type']] >= CONFIRMING else 'unconfirmed', 'confidence': 'high', 'reason': f"override ({o['source']['type']}: {o['source']['ref']})"}
    elif not srcs or not any(srcs.values()): pass
    elif not voters and not ov_fields and not claims: overall['reason'] = 'no official evidence for this era'
    elif diffs:
        confirmed = all(r['status'] == 'confirmed' for r in diffs)
        overall = {'change': 'differs', 'status': 'confirmed' if confirmed else 'unconfirmed', 'confidence': max((r['confidence'] for r in diffs), key=['high', 'medium', 'low'].index),
                   'reason': 'fields differ: ' + ', '.join(r['field'] for r in diffs)}
        if confirmed: overall['confidence'] = 'high'
        elif all(r['basis'] and r['basis'].startswith('herc') for r in diffs): overall['reason'] += ' (Hercules differs from the other official sources; counts as a change until the maintainer says it is intended)'
    elif claims:
        stated = sum(len(claim_parts(c)['stated']) for c in claims)
        overall = {'change': 'differs', 'status': 'confirmed', 'confidence': 'medium', 'reason': f'taken from the uaRO wiki ({stated} stated line(s)); the compared database fields do not show it, see "uaRO wiki states"'}
    elif rows:
        sure = any(r['status'] == 'confirmed' and r['change'] == 'same' for r in rows) or (ov_change and ov_change.get('change') == 'same')
        known = [r for r in rows if r['change'] != 'unknown']
        overall = {'change': 'same' if known else 'unknown', 'status': 'confirmed' if sure else ('unconfirmed' if known else 'unknown'),
                   'confidence': 'high' if sure else ('medium' if known and all(r['confidence'] == 'high' for r in known) else 'low'),
                   'reason': 'compared fields match' + ('' if sure else '; uaRO assumed equal to the Hercules baseline (no uaRO-side evidence)') + '; item/skill effects and scripts are not compared field by field'}
    return {'kind': kind, 'id': t['id'], 'name': t['name'], 'era': era, 'uaro_baseline': base if era else None, 'voting': voters, 'context': context,
            'fields': rows, 'claims': [{'page': c['page'], 'line': c['line'], 'original': c['original'], 'uaro': c['uaro']} for c in claims], 'parts': [claim_parts(c) for c in claims], 'text': text,
            'overall': overall, 'notes': notes, 'other_ids': t['extra'].get('other_ids', [])}

# ---------------------------------------------------------------- output

def lines(v):
    o = v['overall']
    out = [f"== Baseline verdict: {v['kind']} {v['id']} {v['name'] or ''}",
           f"Era: {v['era'] or 'unknown (not in any database)'}; uaRO baseline: {v['uaro_baseline'] or '-'}; counted as official: {', '.join(v['voting']) or 'nothing'}"
           + (f"; shown but not counted: {', '.join(v['context'])}" if v['context'] else ''),
           f"Verdict: {o['change']}  status={o['status']}  confidence={o['confidence']}" + (f"  ({o['reason']})" if o['reason'] else '')]
    if v['fields']:
        out.append(f"  {'field':9} {'official':22} {'uaRO':22} {'change':8} {'status':12} conf    basis / sources")
        for r in v['fields']:
            src = f"agree: {', '.join(r['official_agree'])}" + ('; disagree: ' + ', '.join(f'{k}={x}' for k, x in r['official_disagree'].items()) if r['official_disagree'] else '')
            out.append(f"  {r['field']:9} {str(r['official'] if r['official'] is not None else '-')[:22]:22} {str(r['uaro'] if r['uaro'] is not None else '-')[:22]:22} {r['change']:8} {r['status']:12} {r['confidence']:7} {r['basis'] or '-'} | {src}")
    for p in v['parts']:
        out.append(f"  uaRO wiki states ({p['page']}:{p['line']}, taken at its word; separate from the database layers):")
        out += [f'    + {l}' for l in p['stated']] + [f'    - {l}  (in the wiki Original, no longer listed)' for l in p['dropped']] + ([f"    = {p['unchanged']} line(s) unchanged"] if p['unchanged'] else [])
    if v['parts'] and v['text']:
        out.append('  what the other layers say in words (not compared line by line):')
        out += [f'    {k}: {x[:220]}' for k, x in v['text'].items()]
    out += [f'  note: {n}' for n in v['notes']]
    out.append('  Nothing here is authoritative: the tools cannot see iRO or uaRO. "unconfirmed" means no uaRO-side evidence yet (screenshot, patch note); ask the maintainer.')
    return out

def print_verdict(kind, key):
    """Called by compare_item / compare_mob / compare_skill after their tables."""
    try: v = judge(kind, key)
    except Exception as e:   # the verdict must never hide the comparison tables above it
        print(f'\n(baseline verdict unavailable: {e})'); return
    print('\n' + '\n'.join(lines(v)) if v else '\n(baseline: not found)')

def cmd_claims(kind, as_json):
    f = Path(ROOT) / 'data/uaro-claims.jsonl'
    if not f.exists(): sys.exit('error: data/uaro-claims.jsonl missing; run bin/import_wiki_changes.py --wiki <docs folder>')
    seen, res = set(), []
    for c in map(json.loads, f.read_text(encoding='utf-8').splitlines()):
        k = {'class': 'skill'}.get(c['kind'], c['kind'])
        if kind and k != kind: continue
        key = str(c['id']) if c['id'] else c['name'].split(' / ')[0].split(' (')[0]
        if (k, key) in seen: continue
        seen.add((k, key))
        try: v = judge(k, key)
        except Exception as e: v = None
        res.append((k, key, c['name'], v))
    if as_json: print(json.dumps([{'kind': k, 'key': key, 'wiki_name': n, 'verdict': v} for k, key, n, v in res], ensure_ascii=False, indent=1)); return
    for k, key, n, v in res:
        if not v: print(f'{k:6} {key:>8}  {n[:34]:34} not found in any database (uaRO addition, or a name to look up by hand)'); continue
        o = v['overall']; why = ', '.join(r['field'] for r in v['fields'] if r['change'] == 'differs') or '-'
        print(f"{k:6} {key:>8}  {n[:34]:34} {o['change']:8} {o['status']:11} {o['confidence']:6} era={v['era']}  db fields differing: {why}")

def cmd_overrides():
    n = bad = 0
    for o in overrides():
        n += 1; p = check_override(o)
        if p: bad += 1; print(f"BAD {o.get('kind')} {o.get('id')}: " + '; '.join(p))
        else: print(f"{o['kind']:8} {o['id']!s:>8} {o.get('change', 'modified'):9} {o['source']['type']:12} {o['source'].get('date') or '-':10} {json.dumps(o.get('fields') or {}, ensure_ascii=False)}  {o['source']['ref']}")
    print(f'{n} overrides, {bad} with problems'); return bad

def cmd_add_override(a):
    fields = dict(x.split('=', 1) for x in a.field)
    o = {'kind': a.kind, 'id': int(a.id) if a.id.isdigit() else a.id, 'change': a.change, 'fields': fields,
         'source': {'type': a.source, 'ref': a.ref, 'date': a.date or date.today().isoformat()}}
    if a.note: o['note'] = a.note
    p = check_override(o)
    if p: sys.exit('error: ' + '; '.join(p))
    f = Path(ROOT) / 'data/uaro-overrides.jsonl'
    with open(f, 'a', encoding='utf-8') as fh: fh.write(json.dumps(o, ensure_ascii=False) + '\n')
    print(f'added to {f}: {json.dumps(o, ensure_ascii=False)}')

def cmd_coverage():
    """What each layer holds right now, so gaps are visible."""
    import subprocess
    def commit(d):
        r = subprocess.run(['git', '-C', f'{ROOT}/{d}', 'log', '-1', '--format=%h %cs'], capture_output=True, text=True)
        return r.stdout.strip() or 'not a git clone'
    pages = lambda pat: len(glob.glob(f'{ROOT}/pages/{pat}'))
    info = common.client_file_info(ROOT)['index']
    rows = [('official: client text', f"{info.get('variant', 'not built')} itemInfo @ {info.get('commit', '-')[:10]} (items only; no skills, monsters or mechanics)"),
            ('official: iRO wiki (db.irowiki.org)', f"{pages('db.irowiki.org/db_item-info_*')} saved item pages (items only)"),
            ('official: RMS items', f"{pages('ratemyserver.net/index.php_page_item_db_item_id_[0-9]*[0-9]')} pre-re, {pages('ratemyserver.net/index.php_page_re_item_db_item_id_[0-9]*[0-9]')} re pages saved"),
            ('official: RMS monsters', f"{pages('ratemyserver.net/index.php_page_mob_db_mob_id_[0-9]*[0-9]')} pre-re, {pages('ratemyserver.net/index.php_page_re_mob_db_mob_id_[0-9]*[0-9]')} re pages saved"),
            ('official: RMS skills', f"{pages('ratemyserver.net/index.php_page_skill_db_skid_[0-9]*[0-9]')} pages saved (pre-re, renewal and iRO text on each)"),
            ('Hercules (pre-re + re)', commit('hercules')), ('rAthena (pre-re + re)', commit('rathena')),
            ('uaRO: overrides', f'{len(overrides())} records (data/uaro-overrides.jsonl; maintainer evidence)'),
            ('uaRO: wiki claims', f"{sum(1 for _ in open(f'{ROOT}/data/uaro-claims.jsonl')) if os.path.exists(f'{ROOT}/data/uaro-claims.jsonl') else 0} rows (data/uaro-claims.jsonl; from the wiki's Changes pages)")]
    for k, v in rows: print(f'{k:38} {v}')
    print('\nNot stored yet: item scripts and effects (compared only through the wiki claims), monster skills and spawns, iRO wiki skill and monster pages, official mechanics (the emulators only ship their own defaults).')

def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument('args', nargs='*'); ap.add_argument('--json', action='store_true'); ap.add_argument('--claims', nargs='?', const='', choices=['', 'item', 'mob', 'skill'])
    ap.add_argument('--overrides', action='store_true'); ap.add_argument('--coverage', action='store_true'); ap.add_argument('--field', action='append', default=[]); ap.add_argument('--source', choices=list(AUTH))
    ap.add_argument('--ref'); ap.add_argument('--date'); ap.add_argument('--change', default='modified'); ap.add_argument('--note')
    a = ap.parse_args()
    if a.coverage: return cmd_coverage()
    if a.overrides: sys.exit(1 if cmd_overrides() else 0)
    if a.claims is not None: return cmd_claims(a.claims, a.json)
    if a.args[:1] == ['override']:
        if len(a.args) != 3 or not a.source or not a.ref: sys.exit('usage: baseline.py override <kind> <id> --field NAME=VALUE ... --source TYPE --ref TEXT [--date D] [--change C]')
        a.kind, a.id = a.args[1], a.args[2]; return cmd_add_override(a)
    if len(a.args) != 2 or a.args[0] not in LOADERS: ap.error('give: item|mob|skill|mechanic <key>')
    kind, key = a.args
    v = judge(kind, key)
    if not v:
        sys.exit(f'No {kind} matches {key!r} in any source.')
    print(json.dumps(v, ensure_ascii=False, indent=1) if a.json else '\n'.join(lines(v)))
    if not a.json:
        if v['other_ids']: print(f"  (the name matches more IDs: {', '.join(v['other_ids'][:8])}; use an ID)")
        p = common.precedence_note()
        if p: print('\n' + p)

if __name__ == '__main__': main()
