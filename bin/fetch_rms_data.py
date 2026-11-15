#!/usr/bin/env python3
"""Save RateMyServer pages for items, monsters and skills, the RMS layer of baseline.py.
  fetch_rms_data.py item|mob|skill ID [ID ...]   [--mode pre-re|re|both] [--delay SECONDS] [--refresh]
  fetch_rms_data.py item|mob|skill --claims       every id the uaRO wiki claims a change for (data/uaro-claims.jsonl; skills matched by name)
Items and monsters have separate pre-renewal and renewal pages (default --mode both); a skill page holds both. Pages are saved unmodified
under pages/ratemyserver.net/ through save_page.sh (an existing page is reused unless --refresh), one request per --delay seconds (default 1).
A thing RMS has no page for is listed as not fetched. Official iRO values at 1x rates; RMS knows nothing of uaRO's own changes."""
import argparse, json, os, subprocess, sys, time
from pathlib import Path
import rms
from common import ROOT

def fetch(kind, mode, key, refresh=False, delay=1.0):
    """True if the page is now saved (fetched or already there), False if RMS has none. Sleeps after a real request."""
    f = rms.page_file(kind, mode, key)
    if f.exists() and not refresh: return True
    r = subprocess.run([str(Path(__file__).with_name('save_page.sh')), rms.url(kind, mode, key)], env={**os.environ, 'GAME_DATA': ROOT}, capture_output=True, text=True)
    time.sleep(delay)
    return r.returncode == 0 and f.exists()

def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('kind', choices=['item', 'mob', 'skill']); ap.add_argument('ids', nargs='*')
    ap.add_argument('--mode', choices=['pre-re', 're', 'both'], default='both'); ap.add_argument('--delay', type=float, default=1.0)
    ap.add_argument('--refresh', action='store_true'); ap.add_argument('--claims', action='store_true')
    a = ap.parse_args()
    ids = list(a.ids)
    if a.claims and a.kind == 'skill':
        import baseline; ids += [str(i) for i in baseline.claim_skill_ids()]
    elif a.claims:
        f = Path(ROOT) / 'data/uaro-claims.jsonl'
        if not f.exists(): sys.exit('error: data/uaro-claims.jsonl missing; run bin/import_wiki_changes.py first')
        ids += [str(r['id']) for r in map(json.loads, f.read_text().splitlines()) if r.get('kind') == a.kind and r.get('id')]
    ids = sorted(set(ids), key=int)
    if not ids: sys.exit('error: give ids or --claims')
    modes = ['pre-re', 're'] if a.mode == 'both' else [a.mode]
    if a.kind == 'skill': modes = ['pre-re']  # one page
    missing = []
    for n, i in enumerate(ids, 1):
        for m in modes:
            if not fetch(a.kind, m, i, a.refresh, a.delay): missing.append(f'{i} ({m})')
        if n % 20 == 0: print(f'  {n}/{len(ids)}')
    print(f'{len(ids)} ids, {len(missing)} pages not fetched' + (': ' + ', '.join(missing) if missing else ''))

if __name__ == '__main__': main()
