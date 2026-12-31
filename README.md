# stremio-reset

Clean up your Stremio library, or clear your watch history, in one go. Stremio has no obvious bulk option for these.

One Python file, no dependencies. Your addons and account are not touched.

> Unofficial and not affiliated with Stremio or Simkl. It uses the same API as the Stremio apps, which could change.

## Commands

| Command | What it does |
|---|---|
| `check` | Shows what `clean` would do. Changes nothing. |
| `clean` | Corrects episode marks from Simkl, then removes finished titles from the library |
| `reset` | Clears watched marks, progress and Continue Watching |
| `empty-library` | Removes every title from the library |
| `undo` | Undoes the newest change |

Every change shows a preview, saves a backup and asks you to type a word first. Afterwards it reads your library back to check the result.

To undo an older change, pass its backup file: `undo ~/.config/stremio-reset/backups/FILE.json`.

## Usage

1. Sign in at https://web.stremio.com, open the browser console (F12) and run:

   ```js
   JSON.parse(localStorage.getItem("profile")).auth.key
   ```

2. Close Stremio on your other devices.
3. Run a command and paste the key when asked:

   ```sh
   python3 stremio_reset.py check
   python3 stremio_reset.py clean
   ```

4. Restart Stremio. If old data still shows, sign out and back in.

## What `clean` does

**Removes finished titles,** so the library works as a watch-later list. Finished means watched movies, and ended shows with every released episode watched (specials don't count). They stay marked as watched. Unwatched titles, anything in progress, shows that haven't ended and shows it couldn't check all stay.

**Corrects episode marks (optional, needs Simkl).** Some sync tools send only a count of watched episodes. Stremio lists specials first, so the marks can land on specials instead of the episodes you watched. `clean` copies the exact episodes from Simkl:

- Log in once with [trakt-to-simkl](https://github.com/JKawmi/trakt-to-simkl): `python3 trakt_to_simkl.py login`. Without that login, this step is skipped.
- Simkl wins, so episodes can also be unmarked. The preview shows which.
- Shows that Simkl and Stremio number differently are skipped.

## Your key and data

- **The key works like a password. Never share it or put it in an issue.** It is typed in hidden, sent only to `api.strem.io`, and never saved.
- `check` and `clean` look up episode lists by show ID in Stremio's public catalog, `v3-cinemeta.strem.io`. If you logged in with trakt-to-simkl, they also read your shows from `api.simkl.com` with that login. They never change Simkl.
- Backups are stored in `~/.config/stremio-reset/backups`, readable only by you. They contain your watch history.
- Sync addons can copy old data back into Stremio, so turn off full library syncs first.

## Tests

```sh
python3 -m unittest
```

The tests run offline and never contact Stremio or Simkl.

## License

[MIT](LICENSE)
