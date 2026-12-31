#!/usr/bin/env python3
"""Reset Stremio watch history or empty the library. Addons and account are not touched.
  check    show what would be reset (changes nothing)
  reset    back up, ask for confirmation, clear watched marks and progress, verify
  restore  put the newest backup's watch history back
  empty-library    back up, ask for confirmation, remove every title from the library, verify
  tidy-library     back up, ask for confirmation, remove finished titles but keep their watched marks, verify
  restore-library  put the titles from the newest library backup back
  fix-episodes [FILE]  back up, ask for confirmation, copy watched episodes from a fresh Simkl export, verify
  restore-episodes     undo the newest fix-episodes
The Stremio key is typed in hidden, sent only to api.strem.io, and never saved.
tidy-library and fix-episodes also look up episode lists by show ID at v3-cinemeta.strem.io, without the key."""
import sys,os,json,glob,time,getpass,zlib,base64,urllib.request,urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
DIR=os.path.expanduser('~/.config/stremio-reset/backups')
SIMKL=os.path.expanduser('~/.config/trakt-to-simkl/snapshot.json')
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
def show_info(i):
    for _ in range(2):
        try:
            q=urllib.request.Request(f'https://v3-cinemeta.strem.io/meta/series/{i}.json',headers={'User-Agent':'stremio-reset/1.0'})
            with urllib.request.urlopen(q,timeout=15) as r: return json.load(r).get('meta')
        except (OSError,ValueError): pass
def number(e): return (e.get('season') or 0,e.get('episode') or e.get('number') or 0)
def decode(field,videos):
    """Set of watched (season, episode), or None if the watched field can't be matched to the episode list."""
    try:
        # Stremio stores "last watched video id:its position:zlib bitfield" over all videos, specials first.
        v=sorted(videos,key=number);anchor,pos,bits=field.rsplit(':',2);raw=zlib.decompress(base64.b64decode(bits))
        shift=[e['id'] for e in v].index(anchor)-(int(pos)-1)
    except (ValueError,KeyError,AttributeError,TypeError,zlib.error): return None
    bit=lambda k:0<=k<len(raw)*8 and raw[k>>3]>>(k&7)&1
    return {number(e) for k,e in enumerate(v) if bit(k-shift)}
def encode(seen,videos):
    v=sorted(videos,key=number);raw=bytearray((len(v)+7)//8);on=[k for k,e in enumerate(v) if number(e) in seen]
    for k in on: raw[k>>3]|=1<<(k&7)
    return f"{v[on[-1]]['id']}:{on[-1]+1}:{base64.b64encode(zlib.compress(bytes(raw))).decode()}"
def episodes(field,videos):
    """(watched, released) episode counts without specials, or None if unreadable."""
    seen=decode(field,videos)
    if seen is None: return None
    out={number(e) for e in videos if e.get('season') and (e.get('released') or e.get('firstAired') or '9')<now()}
    return len(out&seen),len(out)
def why_keep(i,info):
    """Reason to leave a watched title in the library, or None if it is finished. Anything unclear is kept."""
    s=i.get('state',{})
    if s.get('timeOffset'): return 'in progress'
    if i.get('type')=='movie': return None
    n=episodes(s.get('watched'),(info or {}).get('videos') or [])
    if not n or not n[1]: return 'could not check episodes'
    if n[0]<n[1]: return f'{n[0]}/{n[1]} episodes watched'
    return None if info.get('status')=='Ended' else 'up to date, show not ended'
def tidy(key,items):
    seen=[i for i in items if not i.get('removed') and i.get('type') in('movie','series') and watched(i)]
    ids=[i['_id'] for i in seen if i['type']=='series']
    print(f'Checking episodes of {len(ids)} shows...')
    with ThreadPoolExecutor(8) as p: info=dict(zip(ids,p.map(show_info,ids)))
    seen=sorted(((i,why_keep(i,info.get(i['_id']))) for i in seen),key=lambda x:x[0].get('name',''))
    todo=[i for i,w in seen if not w];size=sum(not i.get('removed') for i in items)
    print('Started or watched, but staying in the library:')
    for i,w in seen:
        if w: print('  ',i.get('name'),'-',w)
    print('Finished, to be removed from the library:')
    for i in todo: print('  ',i.get('name'),f"({i['type']})")
    print(f'{size} titles in your library: {len(todo)} to remove, {size-len(todo)} staying')
    if not todo: print('Nothing to tidy.');return
    print('Backup saved:',backup(items,'library'))
    if input(f'Type tidy to remove {len(todo)} finished titles: ').strip()!='tidy': sys.exit('Cancelled, nothing changed.')
    put(key,[{**i,'removed':True,'temp':False,'_mtime':now()} for i in todo])
    after={i['_id']:i for i in fetch(key)};gone={i['_id'] for i in todo}
    ok=all(i['_id'] in after and bool(after[i['_id']].get('removed'))==(i['_id'] in gone or bool(i.get('removed'))) for i in items)
    print('Titles left in library:',sum(not i.get('removed') for i in after.values()),'- as expected' if ok else '- NOT as expected, use restore-library to undo')
    print('Watched marks unchanged:',all(after.get(i['_id'],{}).get('state')==i.get('state') for i in todo))
def simkl_shows(path):
    """{imdb id: (title, watched (season, episode) set)} from a Simkl /sync/all-items JSON file."""
    if not os.path.exists(path): sys.exit(f'No Simkl file at {path}. See the README.')
    if time.time()-os.path.getmtime(path)>3600: sys.exit(f'{path} is over an hour old. Refresh it first, see the README.')
    d=json.load(open(path));out={}
    for x in (d.get('shows') or [])+(d.get('anime') or []):
        eps={(q['number'],e['number']) for q in x.get('seasons') or [] for e in q.get('episodes') or []}
        if x['show']['ids'].get('imdb') and eps: out[x['show']['ids']['imdb']]=(x['show']['title'],eps)
    return out
def names(eps):
    eps=sorted(eps);return ' '.join('S%02dE%02d'%e for e in eps[:4])+(f' and {len(eps)-4} more' if len(eps)>4 else '')
def fix(key,items,path):
    want=simkl_shows(path);cur={i['_id']:i for i in items};todo=[];skip=[]
    print(f'Checking episodes of {len(want)} shows...')
    with ThreadPoolExecutor(8) as p: info=dict(zip(want,p.map(show_info,want)))
    regular=lambda eps:{e for e in eps if e[0]}
    for i,(title,eps) in sorted(want.items(),key=lambda x:x[1][0]):
        videos=(info[i] or {}).get('videos') or [];field=cur.get(i,{}).get('state',{}).get('watched');known={number(e) for e in videos}
        have=decode(field,videos) if field else set()
        if i not in cur: skip.append((title,'not in Stremio'))
        elif not videos: skip.append((title,'no episode list found'))
        elif have is None: skip.append((title,'could not read its Stremio marks'))
        elif len(known)<len(videos) or regular(eps)-known: skip.append((title,'Simkl and Stremio number its episodes differently'))
        elif regular(have)!=regular(eps): todo.append((title,cur[i],eps&known,regular(eps)-have,regular(have)-eps,len(have-eps-regular(have)),videos))
    for t,why in skip: print('   skipped:',t,'-',why)
    for t,_,eps,add,drop,sp,_ in todo:
        print(f"   {t}: {len(regular(eps))-len(add)+len(drop)} -> {len(regular(eps))} episodes"+(f', mark {names(add)}' if add else '')+(f', UNMARK {names(drop)}' if drop else '')+(f', clear {sp} specials' if sp else ''))
    print(f'{len(todo)} shows to fix, {len(skip)} skipped, {len(want)-len(todo)-len(skip)} already right')
    if not todo: return
    print('Backup saved:',backup([x[1] for x in todo],'episodes'))
    if input(f'Type fix to correct {len(todo)} shows: ').strip()!='fix': sys.exit('Cancelled, nothing changed.')
    put(key,[{**i,'_mtime':now(),'state':{**i['state'],'watched':encode(eps,v)}} for _,i,eps,_,_,_,v in todo])
    after={i['_id']:i for i in fetch(key)}
    bad=[t for t,i,eps,_,_,_,v in todo if decode(after.get(i['_id'],{}).get('state',{}).get('watched'),v)!=eps]
    print('Shows not matching Simkl:',bad or 'none')
def unfix(key,items):
    f=sorted(glob.glob(DIR+'/episodes-*.json'))
    if not f: sys.exit('No episodes backup found.')
    cur={i['_id']:i for i in items};old=[i for i in json.load(open(f[-1])) if i['_id'] in cur]
    print('Backup:',f[-1])
    if input(f'Type restore to put old episode marks back on {len(old)} shows: ').strip()!='restore': sys.exit('Cancelled.')
    put(key,[{**cur[i['_id']],'_mtime':now(),'state':{**cur[i['_id']]['state'],'watched':i['state'].get('watched')}} for i in old]);print('Restored.')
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
def main(cmd,path=SIMKL):
    if cmd not in('check','reset','restore','empty-library','tidy-library','restore-library','fix-episodes','restore-episodes'): sys.exit(__doc__)
    if cmd=='fix-episodes': simkl_shows(path)
    key=getpass.getpass('Paste your Stremio key (hidden): ').strip().strip('"\'')
    if not key: sys.exit('No key entered.')
    items=fetch(key);todo=[i for i in items if dirty(i)]
    print(f"{len(items)} titles stored, {sum(map(watched,items))} with watched marks, {len(todo)} with any history or progress")
    if cmd=='tidy-library': return tidy(key,items)
    if cmd=='fix-episodes': return fix(key,items,path)
    if cmd=='restore-episodes': return unfix(key,items)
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
if __name__=='__main__': main(*(sys.argv[1:3] or ['']))
