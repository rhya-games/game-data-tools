#!/usr/bin/env python3
"""Read the uaRO wiki's Changes pages into data/uaro-claims.jsonl: what the wiki currently CLAIMS uaRO changed (the lowest-authority uaRO layer).
  import_wiki_changes.py --wiki <docs folder> [--dry-run]
Pages: item-changes.md (kind item), monster-changes.md (kind mob), class-changes.md (kind skill-or-mechanic, no ids: matched by name).
One line per table row: {kind, id (first id, or null), ids, name, section, uaro, page, line, wiki_commit}. Free text, kept verbatim
(markup trimmed; the Original column is not read: it is the wiki's own idea of official, and the official side comes from the databases, RMS and the client; "(was X)" stays in the uaRO text): the wiki has no structured values, so baseline.py uses a claim only as "the wiki says this differs", never as a value.
Rewrites the whole file; the claims file is regenerated from the wiki, so edit the wiki or data/uaro-overrides.jsonl, not this file."""
import argparse, json, os, re, subprocess, sys
from pathlib import Path
from common import ROOT

PAGES = {'item-changes.md': 'item', 'monster-changes.md': 'mob', 'class-changes.md': 'class'}

def clean(s):
    s = re.sub(r'\[\]\(\)\{\s*#[\w-]+\s*\}', '', s)             # anchors
    s = re.sub(r'\{\s*\.[\w-]+\s*\}', '', s)                       # attribute lists such as `1098`{ .copy }
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', s)                   # images
    s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)               # links
    s = re.sub(r'\s*<br\s*/?>\s*', '\n', s).replace('`', '')
    return '\n'.join(l.strip() for l in s.split('\n')).strip()

def rows(text):
    """Yield (line number, section heading, header cells, cells) for every table body row."""
    head, section, cols = None, '', None
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith('#'): section = line.lstrip('#').strip()
        if not line.startswith('|'): head = None; continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if head is None: head = cells; cols = None; continue
        if cols is None:
            cols = True
            if all(re.fullmatch(r':?-+:?', c) for c in cells): continue
        yield n, section, head, cells

def parse(page, kind, text):
    out = []
    for n, section, head, cells in rows(text):
        if len(cells) != len(head): continue
        h = [x.lower() for x in head]
        col = 'uaro changes' if 'uaro changes' in h else 'description' if kind == 'item' and 'description' in h else None   # item-changes.md holds the uaRO text under Description
        if col is None: continue
        idc = next((i for i, x in enumerate(h) if x in ('item id', 'id')), None)
        ids = [int(x) for x in re.findall(r'(?<![\d\[])\d{3,6}(?![\d%])', re.sub(r'\[\d\]', '', cells[idc]))] if idc is not None else []
        out.append({'kind': kind, 'id': ids[0] if ids else None, 'ids': ids, 'name': clean(cells[0]).split('\n')[0], 'section': section,
                    'uaro': clean(cells[h.index(col)]), 'page': page, 'line': n})
    return out

def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--wiki', required=True); ap.add_argument('--dry-run', action='store_true'); a = ap.parse_args()
    wiki = Path(a.wiki)
    commit = subprocess.run(['git', '-C', str(wiki), 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip() or None
    claims = []
    for page, kind in PAGES.items():
        f = wiki / page
        if not f.exists(): print(f'warning: {f} not found, skipped', file=sys.stderr); continue
        found = parse(page, kind, f.read_text(encoding='utf-8'))
        if not found: sys.exit(f'error: no claims read from {f} (did its table headers change?); nothing written')
        claims += found
    for c in claims: c['wiki_commit'] = commit
    by = {}
    for c in claims: by[c['kind']] = by.get(c['kind'], 0) + 1
    print(f'{len(claims)} claims: ' + ', '.join(f'{k} {v}' for k, v in sorted(by.items())) + f' (wiki @ {commit})')
    if not a.dry_run:
        out = Path(ROOT) / 'data/uaro-claims.jsonl'
        out.write_text(''.join(json.dumps(c, ensure_ascii=False) + '\n' for c in claims), encoding='utf-8'); print(f'wrote {out}')

if __name__ == '__main__': main()
