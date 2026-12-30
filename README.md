# stremio-reset

Clear your Stremio watch history or empty your library in one go. Stremio has no obvious bulk option for either.

One Python file, no dependencies. Your addons and account are not touched.

> Unofficial and not affiliated with Stremio. It uses the same API as the Stremio apps, which could change.

## Commands

| Command | What it does |
|---|---|
| `check` | Shows titles with watched marks. Changes nothing. |
| `reset` | Clears watched marks, progress and Continue Watching |
| `restore` | Undoes `reset` using the newest backup |
| `empty-library` | Removes every title from the library |
| `restore-library` | Undoes `empty-library` using the newest backup |

`reset` and `empty-library` save a backup and ask you to type a word before changing anything.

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
- Backups are stored in `~/.config/stremio-reset/backups`, readable only by you. They contain your watch history.
- Sync addons can copy old data back into Stremio, so turn off library syncs first.

## Tests

```sh
python3 -m unittest
```

The tests run offline and never contact Stremio.

## License

[MIT](LICENSE)
