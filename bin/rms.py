"""RateMyServer (RMS) pages as a data layer: where the saved pages live, and parsers that turn them into the same field names the
emulator loaders use (see baseline.py). Read-only: pages are saved by fetch_rms_data.py (through save_page.sh) and never modified.

RMS keeps separate pre-renewal and renewal databases for items and monsters (page=item_db / re_item_db, mob_db / re_mob_db). A skill page
carries a Pre-Re block, a Renewal block and an iRO block (the classic client description) on one page.
Values are official iRO values at the default 1x rates, not uaRO's.
"""
import html, os, re
from pathlib import Path
from common import ROOT

PAGE = {('item', 'pre-re'): 'item_db&item_id={}', ('item', 're'): 're_item_db&item_id={}',
        ('mob', 'pre-re'): 'mob_db&mob_id={}', ('mob', 're'): 're_mob_db&mob_id={}',
        ('skill', 'pre-re'): 'skill_db&skid={}', ('skill', 're'): 'skill_db&skid={}'}  # one skill page serves both modes

def url(kind, mode, key):
    return 'https://ratemyserver.net/index.php?page=' + PAGE[(kind, mode)].format(key)

def slug(u):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', re.sub(r'^[a-z]+://[^/]+/?', '', u)).strip('_')

def page_file(kind, mode, key, root=None):
    return Path(root or ROOT) / 'pages/ratemyserver.net' / slug(url(kind, mode, key))

def flat(raw):
    """Page -> list of text tokens (one per tag boundary), scripts and styles dropped."""
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', raw, flags=re.S)
    t = re.sub(r'<[^>]+>', '\x00', t)
    return [x for x in (re.sub(r'\s+', ' ', html.unescape(p)).strip() for p in t.split('\x00')) if x]

def after(tokens, label, start=0):
    """The token after the first `label` token at or after `start` (None if absent)."""
    for i in range(start, len(tokens) - 1):
        if tokens[i] == label: return tokens[i + 1]
    return None

def num(s):
    m = re.match(r'-?\d[\d,]*(?:\.\d+)?', (s or '').strip())
    return m.group(0).replace(',', '') if m else None

def parse_item(raw):
    """Item page -> {Name, Type, Buy, Sell, Weight, Atk, Def, Slots, Level, Description, Script} (strings; absent fields omitted)."""
    t = flat(raw)
    start = next((i for i, x in enumerate(t) if x.startswith('Item ID#')), None)
    if start is None: return None
    t = t[start:]
    out = {'_id': num(t[0].split('#')[1])}
    for field, label, fn in [('Type', 'Type', None), ('Buy', 'Buy', num), ('Sell', 'Sell', num), ('Weight', 'Weight', num), ('Atk', 'Attack', num),
                             ('Def', 'Defense', num), ('Level', 'Required Lvl', num), ('Slots', 'Slot', num)]:
        v = after(t, label)
        if v is not None: out[field] = fn(v) if fn else v
    if 'Level' not in out and after(t, 'Required Lvl') is not None: out['Level'] = None
    d = [i for i, x in enumerate(t) if x == 'Description']
    if d:
        end = next((i for i in range(d[0] + 1, len(t)) if t[i] in ('Item Script', 'Dropped By', 'Obtainable From')), len(t))
        out['Description'] = ' '.join(t[d[0] + 1:end])
    return out

def parse_mob(raw):
    """Monster page -> {Level, Hp, Exp, JExp, Atk, Def, Mdef, Str.., Size, Race, Element} (strings)."""
    t = flat(raw)
    start = next((i for i, x in enumerate(t) if re.search(r'Mob-ID#\d+', x)), None)
    if start is None: return None
    sec = t[start:]
    out = {'_id': re.search(r'Mob-ID#(\d+)', t[start]).group(1)}
    for field, label, fn in [('Hp', 'HP', num), ('Level', 'Level', num), ('Race', 'Race', None), ('Element', 'Property', None), ('Size', 'Size', None),
                             ('Exp', 'Base Exp', num), ('JExp', 'Job Exp', num), ('Atk', 'Attack', None), ('Def', 'Def', num), ('Mdef', 'Magic Def', num),
                             ('Str', 'Str', num), ('Agi', 'Agi', num), ('Vit', 'Vit', num), ('Int', 'Int', num), ('Dex', 'Dex', num), ('Luk', 'Luk', num)]:
        v = after(sec, label)
        if v is not None: out[field] = fn(v) if fn else v
    m = re.match(r'(.+?)\s*\(', t[start])
    if m: out['Name'] = m.group(1).strip()
    return out

def parse_skill(raw, mode):
    """Skill page -> {Const, MaxLevel, Range, Element, SP, Description} from the Pre-Re block (mode 'pre-re') or the Renewal block ('re'),
    plus 'iRO' (the classic client description). Pages show two blocks when pre-renewal and renewal differ; a single block serves both."""
    t = flat(raw)
    starts = [i for i, x in enumerate(t) if re.match(r'Skill ID# \d+', x)]
    if not starts: return None
    blocks = [t[a:b] for a, b in zip(starts, starts[1:] + [len(t)])]
    block = blocks[0] if mode == 'pre-re' or len(blocks) < 2 else blocks[1]
    out = {'_id': re.search(r'#\s*(\d+)', block[0]).group(1)}
    m = re.match(r'\(?([A-Z0-9_]+)\)?', block[1]) if len(block) > 1 else None
    if m: out['Const'] = m.group(1)
    v = after(block, 'Max Lv')
    if v: out['MaxLevel'] = num(v)
    v = after(block, 'Range')
    if v and re.match(r'\d+ cells?', v): out['Range'] = num(v)
    v = after(block, 'Property')
    if v: out['Element'] = v
    if 'SP Cost' in block:
        i = block.index('SP Cost') + 1
        vals = []
        while i < len(block) and re.fullmatch(r'\d+', block[i]): vals.append(block[i]); i += 1
        if vals: out['SP'] = vals[0] if len(set(vals)) == 1 else ','.join(vals)
    e = block.index('Effect') if 'Effect' in block else None
    if e is not None:
        end = next((i for i in range(e + 1, len(block)) if block[i] in ('Other Notes', 'Cast Delay', 'SP Cost')), len(block))
        out['Description'] = ' '.join(block[e + 1:end])
    last = blocks[-1]
    i = next((k for k, x in enumerate(last) if x.startswith('iRO:')), None)
    if i is not None:
        end = next((k for k in range(i + 1, len(last)) if last[k] == 'back to top'), len(last))
        out['iRO'] = ' '.join(last[i + 1:end])
    return out

PARSE = {'item': lambda raw, mode: parse_item(raw), 'mob': lambda raw, mode: parse_mob(raw), 'skill': parse_skill}

def load(kind, mode, key, root=None):
    """Parsed record from the saved page for this thing and mode, or None when the page was not saved (or the thing has no page)."""
    f = page_file(kind, mode, key, root)
    if not f.exists(): return None
    return PARSE[kind](f.read_text(encoding='utf-8', errors='replace'), mode)
