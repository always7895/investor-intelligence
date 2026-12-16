#!/usr/bin/env python3
import argparse,re,sys,time;from pathlib import Path;_b=re.compile('(?:freshness-read|sealed-sync)-[0-9a-f]{32}\\.json|sealed-sync-retry-\\d{8}T\\d{6}Z-[0-9a-f]{12}\\.json');_a=24*3600
def sweep(runtime_root,now=None):
 e=Path(runtime_root).resolve();b=(e/'data'/'cache').resolve()
 if e not in b.parents or b.name!='cache'or(e/'data'/'cache').is_symlink():raise ValueError('CACHE_OUTSIDE_RUNTIME_ROOT')
 if not b.is_dir():return(0,0)
 now=time.time()if now is None else now;c=0;d=0
 for a in(a for a in b.iterdir()if not(not _b.fullmatch(a.name)or a.is_symlink()or(not a.is_file()))if not(now-a.stat().st_mtime<=_a and((d:=(d+1)),True)[-1])):
  try:a.unlink();c+=1
  except OSError:d+=1
 return(c,d)
def main():
 c=argparse.ArgumentParser();c.add_argument('--runtime-root',type=Path,required=True)
 try:a,b=sweep(c.parse_args().runtime_root)
 except ValueError as e:print('SWEEP_REFUSED '+str(e),file=sys.stderr);return 2
 print('SWEEP_CACHE_TMP deleted=%d kept=%d'%(a,b));return 0
if __name__=='__main__':sys.exit(main())
