#!/usr/bin/env python3
"""Are the data sources the latest? Run at the start of every session (CLAUDE.md).
  check_sources.py            report only: local commit vs the remote tip for Hercules (stable), rAthena (master) and the ROenglishRE client files
  check_sources.py --update   fast-forward the clones (shallow, as setup.sh makes them) and refresh the client item file, then rebuild its index
Network failures are reported, never fatal (the session can carry on with the snapshot; the coverage line says how old it is).
Exit status: 0 current or unreachable, 1 something is behind. Record what moved: the verdicts of baseline.py depend on these commits."""
import argparse, json, os, re, subprocess, sys, urllib.request
from pathlib import Path
from common import ROOT, read_kv

CLONES = {'hercules': ('https://github.com/HerculesWS/Hercules.git', 'stable'), 'rathena': ('https://github.com/rathena/rathena.git', 'master')}

def git(*a, cwd=None):
    return subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True, timeout=120)

def remote_tip(url, branch):
    r = git('ls-remote', url, f'refs/heads/{branch}')
    return r.stdout.split()[0] if r.returncode == 0 and r.stdout.strip() else None

def local(d):
    p = Path(ROOT) / d
    if not (p / '.git').exists(): return None, None
    r = git('log', '-1', '--format=%H %cs', cwd=p)
    return tuple(r.stdout.split()) if r.returncode == 0 and r.stdout.strip() else (None, None)

def client_tip(ref='master'):
    try:
        with urllib.request.urlopen(urllib.request.Request(f'https://api.github.com/repos/llchrisll/ROenglishRE/commits/{ref}', headers={'User-Agent': 'game-data-tools'}), timeout=20) as r:
            return json.load(r)['sha']
    except Exception: return None

def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('--update', action='store_true'); a = ap.parse_args()
    behind = False
    for d, (url, branch) in CLONES.items():
        sha, day = local(d); tip = remote_tip(url, branch)
        if sha is None: print(f'{d:9} not cloned: run setup.sh'); behind = True; continue
        if tip is None: print(f'{d:9} {sha[:7]} ({day}): remote unreachable, cannot tell if it is the latest {branch}'); continue
        if tip == sha: print(f'{d:9} {sha[:7]} ({day}): latest {branch}'); continue
        behind = True
        if not a.update: print(f'{d:9} {sha[:7]} ({day}): BEHIND {branch} (remote {tip[:7]}); run check_sources.py --update'); continue
        r = git('fetch', '--depth', '1', 'origin', branch, cwd=Path(ROOT) / d); r2 = git('reset', '--hard', 'FETCH_HEAD', cwd=Path(ROOT) / d) if r.returncode == 0 else r
        print(f'{d:9} {sha[:7]} -> {tip[:7]}' if r2.returncode == 0 else f'{d:9} update failed: {(r2.stderr or r.stderr).strip()[:200]}')
    meta = read_kv(f'{ROOT}/pages/downloads/itemInfo.lua.meta'); tip = client_tip()
    cur = meta.get('commit')
    if not cur: print('client    itemInfo.lua not downloaded: run bin/fetch_iteminfo.sh')
    elif tip is None: print(f"client    {meta.get('variant')} @ {cur[:7]}: GitHub unreachable or rate limited, cannot tell")
    elif tip == cur: print(f"client    {meta.get('variant')} @ {cur[:7]}: latest ROenglishRE master")
    else:
        behind = True
        if not a.update: print(f"client    {meta.get('variant')} @ {cur[:7]}: BEHIND ROenglishRE master ({tip[:7]})")
        else:
            env = {**os.environ, 'GAME_DATA': ROOT, 'ITEMINFO_REF': tip, 'ITEMINFO_VARIANT': meta.get('variant', 'Renewal')}
            r = subprocess.run([str(Path(__file__).with_name('fetch_iteminfo.sh'))], env=env, capture_output=True, text=True)
            if r.returncode == 0: subprocess.run([sys.executable, str(Path(__file__).with_name('parse_iteminfo.py')), '--index'], env=env, capture_output=True); print(f'client    {cur[:7]} -> {tip[:7]}, index rebuilt')
            else: print('client    update failed: ' + r.stderr.strip()[:200])
    print('RMS and the iRO wiki are fetched per page on demand (bin/fetch_rms_data.py --refresh re-saves a page); they have no version to check.')
    if a.update and behind: print('Sources changed: re-run bin/baseline.py --claims item|mob|skill and compare with the previous run; other indexes (renewal-items) may be stale.')
    sys.exit(1 if behind and not a.update else 0)

if __name__ == '__main__': main()
