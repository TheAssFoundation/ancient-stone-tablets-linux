# BS Zelda: Ancient Stone Tablets for Linux

A one-command installer that turns **BS The Legend of Zelda: Ancient Stone Tablets**, the 1997
Satellaview broadcast game, into a standalone Linux game: one menu icon, fullscreen, controller
ready, all four chapters played as one adventure with the **English MSU-1 dub** (the voiced radio
drama and CD-quality score that originally streamed alongside the game).

**This repository contains no game data.** The installer downloads the ROMs, patches and the
broadcast audio/video from the fan restoration project's own links (see Credits) and patches them
locally. The game was never sold and is not commercially available; the restoration project hosts
it on that basis and says it will remove it if Nintendo asks.

## What you get

- **One game, four chapters.** The launcher remembers your chapter, starts it directly, and moves
  on to the next chapter only when the game reaches its RESULTS screen (closing the window never
  counts as finishing). All chapters share one battery save, the restoration project's documented
  shared-save method, so items and hearts carry over.
- **Suspend and resume.** Quitting mid-chapter stores a snapshot; next launch offers *Resume*
  (game clock and broadcast audio continue from the same moment) or *Restart this chapter's
  broadcast*.
- **Backups.** The save is backed up before and after every session and at every chapter start and
  end. Replays of earlier chapters run on a separate copy of the save.
- **Controllers.** Any pad SDL recognises (Xbox, PlayStation, Flydigi in XInput mode, 8BitDo ...)
  works with a positional SNES layout, D-pad or left stick, hot-plugging, and auto-pause when the
  pad disconnects. Keyboard works too.
- **Pause and save-and-quit from the controller**, a full-screen chapter menu, and an optional
  **no time limit** mode (the restoration project's Timeless patch, merged with the MSU-1 patch).
- **Display.** Fullscreen, 4:3 with integer line scaling, a sharp pixel-art shader (nearest
  neighbour at integer factors), original 60.1 Hz game speed, native Wayland or X11.

## Requirements

- Linux with Vulkan, PipeWire or PulseAudio, Python 3 with PyQt6 (python-evdev optional).
- Build tools for the engine. On Arch / CachyOS:

  ```sh
  sudo pacman -S --needed base-devel cmake ninja git curl unzip libarchive \
      sdl2-compat gtk3 libpulse alsa-lib minizip libpng libxrandr wayland libepoxy \
      python-pyqt6 python-evdev librsvg
  ```

  gtkmm3 is needed too. If it isn't installed and `pacman` is available, the installer fetches it
  into a private build folder and bundles the runtime libraries, without touching the system. On
  other distributions install your gtkmm-3.0 development package.
- About 7 GB free disk space during install (4 GB afterwards) and a 2.5 GB download.

## Install

```sh
git clone https://github.com/TheAssFoundation/ancient-stone-tablets-linux
cd ancient-stone-tablets-linux
./install.sh                      # installs to ~/Games/AncientStoneTablets
./install.sh --prefix /some/dir   # or somewhere else
```

Options: `--no-desktop` (skip the menu entry), `--keep-downloads`, `--skip-engine` (reuse an engine
already in the prefix). Every patched ROM is checked against a known SHA-1 before it is used.

Then start **The Legend of Zelda: Ancient Stone Tablets** from your application menu.
Right-click the icon for **Chapter Select and Options** (replays, restart a chapter, time limit,
new adventure).

## Controls

| Action | Controller (Xbox layout) | Keyboard |
| --- | --- | --- |
| Move | D-pad or left stick | Arrow keys |
| SNES A / B / X / Y | B / A / Y / X (SNES positions) | X / Z / S / A |
| L / R | LB / RB (or LT / RT) | Q / W |
| Start / Select | Start / Back | Enter / Backspace |
| Pause (stops clock and broadcast audio) | Right-stick click, Guide, or Start+Select | Esc |
| Resume | Start | Esc or Enter |
| Save and quit | Hold Select for 1 s while paused | Q while paused, or Ctrl+Q |
| Fullscreen / windowed | - | F11 |
| Continue after the RESULTS screen | Start | Enter |

## Files

- Game, engine, launcher: the install prefix (default `~/Games/AncientStoneTablets`).
- Saves, suspend points, backups, logs: `~/.local/share/ancient-stone-tablets/`.
- Uninstall: `<prefix>/uninstall.sh` (keeps saves; add `--purge-saves` to delete them).

## How it works

| Path | Purpose |
| --- | --- |
| `install.sh` | Builds the engine, downloads and verifies the data, patches, installs. |
| `engine/ast.patch` | Patch for Snes9x 1.63's GTK port: SDL GameController input, pause / save-and-quit, suspend snapshot on exit, RESULTS-screen detection from the MSU-1 track and game state, window identity, bottom-centre OSD. |
| `launcher/ast_launcher.py` | Chapter tracking, shared save, suspend/resume, backups, replays, engine configuration (regenerated on every start). |
| `launcher/ast_ui.py` | Full-screen chooser driven by keyboard or controller (evdev). |
| `launcher/build_timeless.py` | Builds the no-time-limit ROMs: applies the Timeless patch and merges its clock routine with the MSU-1 patch's (both rewrite `$00:F930`; the merge keeps the "start broadcast track at minute 6" hook). |
| `tools/ips.py` | Minimal IPS patcher. |
| `share/` | Pixel-art shader, icon, desktop entry template. |

Notes: the no-time-limit modes were soak-tested headless (four simulated hours per chapter, goal
reached via memory flag); beyond the broadcast hour the dub track has ended, so overtime has no
narration.

## Credits

- **BS Zelda Homepage** restoration team: <https://bszelda.zeldalegends.net/sekibanfiles.shtml>
  (Official Week 1-4 restoration: base, indoors, upgrade, translation, sublines, intro/end patches by
  Roto, Dreamer Nom, Euclid, Duke Serkol, Con/Conn, Mottzilla, MadHatter, David, Beno and others).
- **English Dub MSU-1 patch** by Conn; broadcast PCM/video by Conn, Trovsky and Scratcher, based on
  work by DJ Emergency and FirebrandX; voice cast Kira, Daniel, Onay, Erock, Smash, Collin and Wolff:
  <https://www.zeldix.net/t792-bs-zelda-ancient-stone-tablets-english-dub>
- **Timeless patch** by Conn and JamesBond007.
- **Snes9x** <https://github.com/snes9xgit/snes9x>, used under the Snes9x license (non-commercial).
  `engine/ast.patch` is a modification of Snes9x and is distributed under that license.

## License

The installer, launcher, tools, shader and icon are MIT licensed (see `LICENSE`).
`engine/ast.patch` follows the Snes9x license. The Legend of Zelda is a trademark of Nintendo;
this project is not affiliated with or endorsed by Nintendo.
