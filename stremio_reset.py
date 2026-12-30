#!/usr/bin/env python3
"""Reset Stremio watch history or empty the library. Addons and account are not touched.
  check    show what would be reset (changes nothing)
  reset    back up, ask for confirmation, clear watched marks and progress, verify
  restore  put the newest backup's watch history back
  empty-library    back up, ask for confirmation, remove every title from the library, verify
  restore-library  put the titles from the newest library backup back
The Stremio key is typed in hidden, sent only to api.strem.io, and never saved."""
import sys,os,json,glob,getpass,urllib.request,urllib.error
from datetime import datetime,timezone
DIR=os.path.expanduser('~/.config/stremio-reset/backups')
CLEAR={'lastWatched':None,'timeWatched':0,'timeOffset':0,'overallTimeWatched':0,'timesWatched':0,'flaggedWatched':0,'video_id':None,'watched':None}
def call(name,body):
    q=urllib.request.Request('https://api.strem.io/api/'+name,json.dumps(body).encode(),{'Content-Type':'application/json','User-Agent':'stremio-reset/1.0'})
    try:
        with urllib.request.urlopen(q,timeout=60) as r: d=json.load(r)
    except urllib.error.URLError as e: sys.exit(f'Stremio request failed: {e}')
    if d.get('error'): sys.exit(f"Stremio said: {d['error'].get('message',d['error'])}")
    return d['result']
def fetch(key): return call('datastoreGet',{'authKey':key,'collection':'libraryItem','ids':[],'all':True})
def dirty(i): return any(i.get('state',{}).get(k) for k in CLEAR)
def watched(i): s=i.get('state',{});return bool(s.get('watched') or s.get('timesWatched') or s.get('flaggedWatched'))
def now(): return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'
def cleared(i): return {**i,'_mtime':now(),'state':{**i.get('state',{}),**CLEAR}}
def put(key,items):
    for n in range(0,len(items),50):
        call('datastorePut',{'authKey':key,'collection':'libraryItem','changes':items[n:n+50]});print(f'  sent {min(n+50,len(items))}/{len(items)}')
def backup(items,kind='stremio'):
    os.makedirs(DIR,mode=0o700,exist_ok=True);p=f"{DIR}/{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f: json.dump(items,f)
    assert json.load(open(p))==items;return p
def library(cmd,key,items):
    inlib=lambda l:{i['_id'] for i in l if not i.get('removed')}
    if cmd=='empty-library':
        todo=[i for i in items if not i.get('removed') or i.get('temp')]
        print(f'{len(inlib(items))} titles in your library')
        if not todo: print('Already empty.');return
        for i in sorted(todo,key=lambda i:i.get('name','')): print('  ',i.get('name'),f"({i.get('type')})")
        print('Backup saved:',backup(items,'library'))
        if input(f'Type empty to remove all {len(todo)} titles: ').strip()!='empty': sys.exit('Cancelled, nothing changed.')
        put(key,[{**i,'removed':True,'temp':False,'_mtime':now()} for i in todo])
        print('Titles left in library:',len(inlib(fetch(key))));return
    f=sorted(glob.glob(DIR+'/library-*.json'))
    if not f: sys.exit('No library backup found.')
    cur={i['_id']:i for i in items};old=[i for i in json.load(open(f[-1])) if not i.get('removed') or i.get('temp')]
    print('Backup:',f[-1])
    if input(f'Type restore to put {len(old)} titles back: ').strip()!='restore': sys.exit('Cancelled.')
    put(key,[{**cur.get(i['_id'],i),'removed':i.get('removed',False),'temp':i.get('temp',False),'_mtime':now()} for i in old])
    print('Titles in library:',len(inlib(fetch(key))))
def main(cmd):
    if cmd not in('check','reset','restore','empty-library','restore-library'): sys.exit(__doc__)
    key=getpass.getpass('Paste your Stremio key (hidden): ').strip().strip('"\'')
    if not key: sys.exit('No key entered.')
    items=fetch(key);todo=[i for i in items if dirty(i)]
    print(f"{len(items)} titles stored, {sum(map(watched,items))} with watched marks, {len(todo)} with any history or progress")
    if cmd in('empty-library','restore-library'): return library(cmd,key,items)
    if cmd=='check':
        for i in sorted((i for i in items if watched(i)),key=lambda i:i.get('name','')): print('  ',i.get('name'),f"({i.get('type')})",'- not in library list' if i.get('removed') else '')
        return
    if cmd=='restore':
        f=sorted(glob.glob(DIR+'/stremio-*.json'))
        if not f: sys.exit('No backup found.')
        old={i['_id']:i for i in json.load(open(f[-1])) if dirty(i)}
        cur={i['_id']:i for i in items};todo=[{**cur.get(k,i),'_mtime':now(),'state':i['state']} for k,i in old.items()]
        print('Backup:',f[-1])
        if input(f'Type restore to put history back on {len(todo)} titles: ').strip()!='restore': sys.exit('Cancelled.')
        put(key,todo);print('Restored.');return
    if not todo: print('Already clean.');return
    print('Backup saved:',backup(items))
    if input(f'Type reset to clear watch history on {len(todo)} titles: ').strip()!='reset': sys.exit('Cancelled, nothing changed.')
    put(key,[cleared(i) for i in todo]);after=fetch(key);left=[i.get('name') for i in after if dirty(i)]
    lib=lambda l:{i['_id'] for i in l if not i.get('removed')}
    print('Still has history:',left if left else 'none');print('Library titles unchanged:',lib(items)==lib(after),len(lib(after)))
if __name__=='__main__': main(sys.argv[1] if len(sys.argv)>1 else '')
