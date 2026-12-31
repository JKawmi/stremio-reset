#!/usr/bin/env python3
"""Clean up or reset your Stremio library and watch history. Addons and account are not touched.

  check          show what clean would do (changes nothing)
  clean          correct episode marks from Simkl, then remove finished titles from the library
  reset          clear all watched marks and progress
  empty-library  remove every title from the library
  undo [FILE]    undo the newest change, or the one saved in FILE

Every change shows a preview, saves a backup and asks first.
The Stremio key is typed in hidden, sent only to api.strem.io, and never saved.
"""
import base64
import getpass
import glob
import json
import os
import sys
import textwrap
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

DIR = os.path.expanduser('~/.config/stremio-reset/backups')
SIMKL_LOGIN = os.path.expanduser('~/.config/trakt-to-simkl')  # written by trakt-to-simkl's login
AGENT = {'User-Agent': 'stremio-reset/2.0'}
CLEAR = {'lastWatched': None, 'timeWatched': 0, 'timeOffset': 0, 'overallTimeWatched': 0,
         'timesWatched': 0, 'flaggedWatched': 0, 'video_id': None, 'watched': None}
# What undo puts back for each kind of backup. The last three kinds were made by version 1.
UNDO = {'clean': ('library', 'watched'), 'reset': ('state',), 'empty': ('library',),
        'episodes': ('watched',), 'stremio': ('state',), 'library': ('library',)}


# --- requests ----------------------------------------------------------------

def call(name, body):
    request = urllib.request.Request('https://api.strem.io/api/' + name, json.dumps(body).encode(),
                                     {'Content-Type': 'application/json', **AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            d = json.load(r)
    except urllib.error.URLError as e:
        sys.exit(f'Stremio request failed: {e}')
    if d.get('error'):
        sys.exit(f"Stremio said: {d['error'].get('message', d['error'])}")
    return d['result']


def fetch(key):
    return {i['_id']: i for i in call('datastoreGet', {'authKey': key, 'collection': 'libraryItem', 'ids': [], 'all': True})}


def put(key, items):
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
    items = [{**i, '_mtime': stamp} for i in items]
    for n in range(0, len(items), 50):
        call('datastorePut', {'authKey': key, 'collection': 'libraryItem', 'changes': items[n:n + 50]})
        print(f'  sent {min(n + 50, len(items))}/{len(items)}')


def show_info(i):
    """Status and episode list from Stremio's public catalog, or None."""
    for _ in range(2):
        try:
            request = urllib.request.Request(f'https://v3-cinemeta.strem.io/meta/series/{i}.json', headers=AGENT)
            with urllib.request.urlopen(request, timeout=15) as r:
                return json.load(r).get('meta')
        except (OSError, ValueError):
            pass


def simkl_shows():
    """{imdb id: (title, watched (season, episode) set)}, or None without a trakt-to-simkl login."""
    try:
        with open(SIMKL_LOGIN + '/config.json') as c, open(SIMKL_LOGIN + '/token.json') as t:
            client, token = json.load(c)['client_id'], json.load(t)['access_token']
    except FileNotFoundError:
        return None
    query = urllib.parse.urlencode({'client_id': client, 'app-name': 'stremio-reset', 'app-version': '2.0', 'extended': 'full',
                                    'episode_watched_at': 'yes', 'include_all_episodes': 'original'})

    def get(kind):
        request = urllib.request.Request(f'https://api.simkl.com/sync/all-items/{kind}?{query}', headers={'Authorization': 'Bearer ' + token, **AGENT})
        with urllib.request.urlopen(request, timeout=120) as r:
            return (json.load(r) or {}).get(kind) or []
    try:
        with ThreadPoolExecutor(2) as pool:
            entries = [x for kind in pool.map(get, ('shows', 'anime')) for x in kind]
    except urllib.error.URLError as e:
        sys.exit(f"Could not read Simkl: {e}. If the login expired, run trakt-to-simkl's login again.")
    out = {}
    for x in entries:
        show = x.get('show') or x.get('anime')
        seen = {(s['number'], e['number']) for s in x.get('seasons') or [] for e in s.get('episodes') or [] if e.get('watched_at')}
        if show['ids'].get('imdb') and seen:
            out[show['ids']['imdb']] = (show['title'], seen)
    return out


# --- Stremio items -----------------------------------------------------------

def state(item):
    return item.get('state') or {}


def dirty(item):
    return any(state(item).get(k) for k in CLEAR)


def watched(item):
    return any(state(item).get(k) for k in ('watched', 'timesWatched', 'flaggedWatched'))


def out_of_library(item):
    return {**item, 'removed': True, 'temp': False}


def number(video):
    return video.get('season') or 0, video.get('episode') or video.get('number') or 0


def regular(eps):
    return {e for e in eps if e[0]}


def decode(field, videos):
    """Set of watched (season, episode), or None if the watched field can't be matched to the episode list."""
    if not field:
        return set()
    try:
        # Stremio stores "last watched video id:its position:zlib bitfield" over all videos, specials first.
        videos = sorted(videos, key=number)
        anchor, position, bits = field.rsplit(':', 2)
        raw = zlib.decompress(base64.b64decode(bits))
        shift = [v['id'] for v in videos].index(anchor) - (int(position) - 1)
    except (ValueError, KeyError, zlib.error):
        return None
    return {number(v) for k, v in enumerate(videos) if 0 <= k - shift < len(raw) * 8 and raw[(k - shift) >> 3] >> ((k - shift) & 7) & 1}


def encode(seen, videos):
    videos = sorted(videos, key=number)
    raw, on = bytearray((len(videos) + 7) // 8), [k for k, v in enumerate(videos) if number(v) in seen]
    for k in on:
        raw[k >> 3] |= 1 << (k & 7)
    return f"{videos[on[-1]]['id']}:{on[-1] + 1}:{base64.b64encode(zlib.compress(bytes(raw))).decode()}"


# --- backups -----------------------------------------------------------------

def confirm(word, question, items, kind):
    """Save the untouched items, then ask."""
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    path = f'{DIR}/{kind}-{datetime.now():%Y%m%d-%H%M%S-%f}.json'
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        json.dump(items, f)
    print('Backup saved:', path)
    if input(f'Type {word} to {question}: ').strip() != word:
        os.remove(path)
        sys.exit('Cancelled, nothing changed. The unused backup was removed.')


def apply(key, before, changed):
    """Send the changed items, read everything back and compare."""
    put(key, changed)
    after, want = fetch(key), {**before, **{i['_id']: i for i in changed}}
    same = lambda a, b: bool(a.get('removed')) == bool(b.get('removed')) and state(a) == state(b)
    wrong = [i.get('name') or k for k, i in want.items() if k not in after or not same(after[k], i)]
    print(f"{sum(not i.get('removed') for i in after.values())} titles in your library, {sum(map(watched, after.values()))} with watched marks")
    print('Checked: everything is as expected.' if not wrong else f"NOT as expected: {', '.join(wrong)}\nRun undo to go back, or ignore this if you used Stremio meanwhile.")


def undo(key, items, path=None):
    files = [f for f in glob.glob(DIR + '/*.json') if os.path.basename(f).split('-')[0] in UNDO]
    path = path or max(files, key=lambda f: os.path.basename(f).split('-', 1)[1], default=None)
    kind = os.path.basename(path or '').split('-')[0]
    if kind not in UNDO:
        sys.exit('No backup found.' if not path else 'That is not a stremio-reset backup.')
    with open(path) as f:
        saved = json.load(f)
    if kind == 'stremio':  # version 1 saved every title, not only the changed ones
        saved = [i for i in saved if dirty(i)]
    if kind == 'library':
        saved = [i for i in saved if not i.get('removed') or i.get('temp')]
    changed = []
    for old in saved:
        new = {**items.get(old['_id'], old)}
        if 'library' in UNDO[kind]:
            new.update(removed=old.get('removed', False), temp=old.get('temp', False))
        if 'state' in UNDO[kind]:
            new['state'] = state(old)
        if 'watched' in UNDO[kind]:
            new['state'] = {**state(new), 'watched': state(old).get('watched')}
        if new != items.get(old['_id']):
            changed.append(new)
    print(f"Backup: {path}\nPuts back: {' and '.join({'library': 'library titles', 'watched': 'episode marks', 'state': 'watch history'}[u] for u in UNDO[kind])}")
    if not changed:
        print('Nothing to undo, everything already matches this backup.')
    elif input(f'Type undo to put {len(changed)} titles back: ').strip() != 'undo':
        sys.exit('Cancelled, nothing changed.')
    else:
        apply(key, items, changed)


# --- clean -------------------------------------------------------------------

def names(eps):
    return ' '.join('S%02dE%02d' % e for e in sorted(eps)[:4]) + (f' and {len(eps) - 4} more' if len(eps) > 4 else '')


def fix_episodes(items, simkl, info):
    """Items whose regular episodes differ from Simkl, corrected."""
    fixed, skipped = {}, 0
    print('\nEpisode marks to correct from Simkl:')
    for i, (title, want) in sorted(simkl.items(), key=lambda x: x[1][0]):
        videos = (info.get(i) or {}).get('videos') or []
        known, have, problem = set(map(number, videos)), None, None
        if i not in items:
            problem = 'not in Stremio'
        elif not videos:
            problem = 'no episode list found'
        elif len(known) < len(videos) or regular(want) - known:
            problem = 'Simkl and Stremio number its episodes differently'
        else:
            have = decode(state(items[i]).get('watched'), videos)
            problem = 'could not read its Stremio marks' if have is None else None
        if problem:
            skipped += 1
            print(f'   {title}: skipped, {problem}')
        elif regular(have) != regular(want):
            add, drop, specials = regular(want - have), regular(have - want), len({e for e in have - want if not e[0]})
            print(f'   {title}: {len(regular(have))} -> {len(regular(want))} episodes' + (f', mark {names(add)}' if add else '')
                  + (f', UNMARK {names(drop)}' if drop else '') + (f', clear {specials} specials' if specials else ''))
            fixed[i] = {**items[i], 'state': {**state(items[i]), 'watched': encode(want & known, videos)}}
    print(f'   {len(fixed)} to correct, {skipped} skipped, {len(simkl) - len(fixed) - skipped} already right')
    return fixed


def why_keep(item, info):
    """Reason to leave a watched title in the library, or None if it is finished. Anything unclear is kept."""
    if state(item).get('timeOffset'):
        return 'in progress'
    if item['type'] == 'movie':
        return None
    videos, today = (info or {}).get('videos') or [], datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    released = {number(v) for v in videos if v.get('season') and (v.get('released') or v.get('firstAired') or '9') < today}
    seen = decode(state(item).get('watched'), videos)
    if not seen or not released:
        return 'could not check episodes'
    if released - seen:
        return f'{len(released & seen)}/{len(released)} episodes watched'
    return None if info.get('status') == 'Ended' else 'up to date, show not ended'


def finished(items, info):
    """Watched titles that can leave the library."""
    seen = sorted((i for i in items.values() if not i.get('removed') and i.get('type') in ('movie', 'series') and watched(i)),
                  key=lambda i: i.get('name') or '')
    keep = {i['_id']: why_keep(i, info.get(i['_id'])) for i in seen}
    print('\nStarted or watched, but staying in the library:')
    for i in seen:
        if keep[i['_id']]:
            print(f"   {i.get('name')}: {keep[i['_id']]}")
    done = [i for i in seen if not keep[i['_id']]]
    for label, kind in (('Shows', 'series'), ('Movies', 'movie')):
        titles = [i.get('name') or i['_id'] for i in done if i['type'] == kind]
        print(f'\n{label} to remove from the library, still marked as watched: {len(titles)}')
        if titles:
            print(textwrap.fill(', '.join(titles), 100, initial_indent='   ', subsequent_indent='   ', break_on_hyphens=False))
    size = sum(not i.get('removed') for i in items.values())
    print(f'\nLibrary: {size} titles, {len(done)} to remove, {size - len(done)} staying')
    return done


def clean(key, items, simkl, preview):
    ids = {i['_id'] for i in items.values() if i.get('type') == 'series' and not i.get('removed') and watched(i)} | set(simkl or {}) & set(items)
    print(f'Looking up episodes of {len(ids)} shows...')
    with ThreadPoolExecutor(8) as pool:
        info = dict(zip(ids, pool.map(show_info, ids)))
    if simkl is None:
        print('No Simkl login found, so episode marks are left as they are. See the README.')
    changed = fix_episodes(items, simkl, info) if simkl else {}
    fixes = len(changed)
    done = finished({**items, **changed}, info)
    changed.update({i['_id']: out_of_library(i) for i in done})
    if preview or not changed:
        print('Nothing was changed.' if changed else 'Already clean.')
        return
    confirm('clean', f'correct {fixes} shows and remove {len(done)} finished titles', [items[i] for i in changed], 'clean')
    apply(key, items, list(changed.values()))


# --- commands ----------------------------------------------------------------

def main(args):
    cmd = args[0] if args else ''
    if cmd not in ('check', 'clean', 'reset', 'empty-library', 'undo') or len(args) > (2 if cmd == 'undo' else 1):
        sys.exit(__doc__)
    simkl = simkl_shows() if cmd in ('check', 'clean') else None
    key = getpass.getpass('Paste your Stremio key (hidden): ').strip().strip('"\'')
    if not key:
        sys.exit('No key entered.')
    items = fetch(key)
    print(f"{len(items)} titles stored, {sum(not i.get('removed') for i in items.values())} in your library, {sum(map(watched, items.values()))} with watched marks")
    if cmd in ('check', 'clean'):
        return clean(key, items, simkl, cmd == 'check')
    if cmd == 'undo':
        return undo(key, items, *args[1:])
    if cmd == 'reset':
        todo, question, kind = [i for i in items.values() if dirty(i)], 'clear watch history on {} titles', 'reset'
        changed = [{**i, 'state': {**state(i), **CLEAR}} for i in todo]
    else:
        todo, question, kind = [i for i in items.values() if not i.get('removed') or i.get('temp')], 'remove all {} titles from the library', 'empty'
        changed = list(map(out_of_library, todo))
    if not todo:
        print('Already empty.')
        return
    print(textwrap.fill(', '.join(sorted(i.get('name') or i['_id'] for i in todo)), 100, break_on_hyphens=False))
    confirm(kind, question.format(len(todo)), todo, kind)
    apply(key, items, changed)


if __name__ == '__main__':
    main(sys.argv[1:])
