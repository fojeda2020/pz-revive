# pz-revive

Bring a dead Project Zomboid (Build 42) character back to life by repairing their save record.

Built after a character died instantly after using debug mode, and the usual fix (setting `isDead` to 0 in DB Browser) didn't work. The character kept dying on frame 1, even with the game paused.

## Why the usual fix doesn't work

Project Zomboid doesn't save a character's overall health. Every time the save loads, the game works it out again from the 17 body parts. Each part's missing health is weighted (head and neck count most, hands least), and the weighted total is capped at 100:

```
overall health = 100 - min(100, sum of (100 - part health) x part weight)
```

If the character's body parts are damaged enough, overall health comes out to 0 and the game kills the character on the first update. Clearing the `isDead` flag doesn't help, because the game marks them dead again right away. God Mode doesn't help either, because the death check runs before you can turn it on.

## What it fixes

- Marks the character alive (`isDead = 0`)
- Sets all 17 body parts to full health
- Sets zombie infection and fever to 0 and turns off the infection timers
- Clears bites, scratches, cuts, bleeding, deep wounds, fractures, burns, glass and bullets

It doesn't touch inventory, skills, traits, position or anything else.

## Requirements

- Windows, macOS or Linux
- [Python 3.8 or newer](https://www.python.org/downloads/). On Windows, tick **"Add python.exe to PATH"** during install.
- Nothing else. The tool only uses Python's built-in libraries.

## How to use

1. **Close Project Zomboid completely.**
2. Find your save folder. On Windows it's usually:
   `C:\Users\<you>\Zomboid\Saves\<game mode>\<save name>\`
3. **Windows:** drag `players.db` from that folder onto `revive.bat`.
   **Other systems:** `python3 revive.py "/path/to/players.db"`
4. Check the summary it prints, then type `y` to apply.

The tool always saves a timestamped backup next to the original (`players.db.backup-YYYYMMDD-HHMMSS`) before changing anything.

### After reviving

- Launch the game with `-debug` in Steam launch options, load the save, and turn on **God Mode** right away. Leave it on for a minute, then save.
- A zombie copy of your character may be standing where they died. Be ready for it.
- If the game offers to make a new character on that save, don't accept. That replaces the revived one.

### Options

| Option | What it does |
|---|---|
| `--dry-run` | Shows what it found and what it would change, and writes nothing |
| `--yes` | Skips the confirmation prompt |
| `--force` | Runs on a game version that hasn't been tested (it still refuses to write if the data doesn't check out) |

## Safety

The save data is a binary format the developers can change in any update, so the tool is built to fail safely rather than guess:

- **No hardcoded positions.** It scans the character data for the body-damage section, and only accepts a location if all 17 body parts and the surrounding fields read back as valid values. If it finds zero or more than one match, it stops.
- **Version check.** It only runs on save versions it has been tested on, unless you pass `--force`.
- **Self-check.** After patching, it reads the data back, confirms the character's health computes to 100, and confirms the data size hasn't changed.
- **Verified write.** After writing, it runs SQLite's integrity check and compares what was stored. If anything is off, it restores the backup automatically.

Tested on world version `251` (Build 42, December 2026).

## If it breaks after a game update

You'll see an error and nothing will be changed. Please [open an issue](https://github.com/fojeda2020/pz-revive/issues) with:

- Your game version (shown on the main menu)
- The full output of the tool
- If you're comfortable sharing it, a zipped copy of the `players.db`

## Disclaimer

Use at your own risk. Keep your own backup of the save folder as well. This tool isn't affiliated with The Indie Stone.

## License

MIT. See [LICENSE](LICENSE).
