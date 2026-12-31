# stremio-reset

Clear your Stremio watch history, or empty or tidy your library, in one go. Stremio has no obvious bulk option for these.

One Python file, no dependencies. Your addons and account are not touched.

> Unofficial and not affiliated with Stremio. It uses the same API as the Stremio apps, which could change.

## Commands

| Command | What it does |
|---|---|
| `check` | Shows titles with watched marks. Changes nothing. |
| `reset` | Clears watched marks, progress and Continue Watching |
| `restore` | Undoes `reset` using the newest backup |
| `empty-library` | Removes every title from the library |
| `tidy-library` | Removes finished titles from the library but keeps their watched marks |
| `restore-library` | Undoes `empty-library` or `tidy-library` using the newest backup |
| `fix-episodes` | Copies the exact watched episodes from Simkl to Stremio |
| `restore-episodes` | Undoes `fix-episodes` using the newest backup |

`reset`, `empty-library`, `tidy-library` and `fix-episodes` save a backup and ask you to type a word before changing anything.

### Using the library as a watch-later list

`tidy-library` shows what it will remove and what stays before you confirm. It removes watched movies, and shows that have ended and whose released episodes are all watched (specials don't count).

It keeps unwatched titles, anything in progress, shows that haven't ended, and any show whose episodes it couldn't check.

### Fixing wrong episode marks

Some sync tools send only a count of watched episodes. Stremio lists specials first, so the marks can land on specials instead of the episodes you watched.

`fix-episodes` corrects shows whose regular episodes differ from Simkl. Simkl wins: it can also unmark episodes, and the preview shows which. Shows that Simkl and Stremio number differently are skipped.

It reads a Simkl library file less than an hour old. [trakt-to-simkl](https://github.com/JKawmi/trakt-to-simkl) saves one when you run its `changes` command:

```sh
python3 trakt_to_simkl.py changes
python3 stremio_reset.py fix-episodes
```

You can also pass the path of a JSON file from Simkl's `/sync/all-items` API that includes episodes.

## Usage

1. Sign in at https://web.stremio.com, open the browser console (F12) and run:

   ```js
   JSON.parse(localStorage.getItem("profile")).auth.key
   ```

2. Close Stremio on your other devices.
3. Run a command and paste the key when asked:

   ```sh
   python3 stremio_reset.py check
   python3 stremio_reset.py reset
   ```

4. Restart Stremio. If old data still shows, sign out and back in.

## Your key and data

- **The key works like a password. Never share it or put it in an issue.** It is typed in hidden, sent only to `api.strem.io`, and never saved.
- `tidy-library` and `fix-episodes` look up episode lists by show ID from Stremio's public catalog, `v3-cinemeta.strem.io`. Your key is not sent there.
- Backups are stored in `~/.config/stremio-reset/backups`, readable only by you. They contain your watch history.
- Sync addons can copy old data back into Stremio, so turn off library syncs first.

## Tests

```sh
python3 -m unittest
```

The tests run offline and never contact Stremio.

## License

[MIT](LICENSE)
