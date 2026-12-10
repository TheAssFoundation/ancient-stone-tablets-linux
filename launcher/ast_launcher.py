#!/usr/bin/env python3
"""The Legend of Zelda: Ancient Stone Tablets - launcher.

Makes the four weekly broadcasts behave like one game:

  * remembers the active chapter and starts it directly,
  * all chapters share one battery save (the restoration project's
    "same ROM name, shared save folder" method), so items carry over,
  * a chapter only counts as finished when the game reaches its RESULTS
    screen - never merely because the window was closed,
  * closing mid-chapter leaves a suspend point (emulator snapshot, which
    restores the game clock and the MSU-1 broadcast audio position together),
  * every launch backs the save up first; replays run on their own copy.
"""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

APP_ID = "ancient-stone-tablets"
TITLE = "The Legend of Zelda: Ancient Stone Tablets"
CHAPTERS = 4
EXIT_CONTINUE = 42

INSTALL = Path(__file__).resolve().parent.parent
ENGINE = INSTALL / "bin" / "ast-engine"
GAME = INSTALL / "game"
SHADER = INSTALL / "share" / "shaders" / "sharp-bilinear.slangp"


def data_root() -> Path:
    override = os.environ.get("AST_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_ID


DATA = data_root()
SAVES = DATA / "saves"            # the campaign's shared battery save (ast.srm)
SUSPEND = DATA / "suspend"        # campaign suspend point
SNAPSHOTS = DATA / "snapshots"    # save as it was at the start/end of each chapter
BACKUPS = DATA / "backups"
REPLAY = DATA / "replay"          # isolated saves for replays
CONFIG = DATA / "config"
LOGS = DATA / "logs"
RUN = DATA / "run"
CAMPAIGN = DATA / "campaign.json"
SETTINGS = DATA / "settings.json"

# Time limit: "original" is the broadcast as it aired. The other two use the
# restoration project's Timeless patch (see build_timeless.py): the last minute
# of the hour repeats until the chapter's goal is met.
TIMER_MODES = {
    "original": ("Original", "The hour ends when the clock runs out, as broadcast."),
    "visible": ("No time limit, clock shown", "The last minute repeats until both tablets are found "
                                              "(Chapter 4: until Ganon is defeated)."),
    "hidden": ("No time limit, clock hidden", "Same, with the clock removed from the screen."),
}

AUTO_BACKUPS_KEPT = 30
DISCARDED_KEPT = 10


# --------------------------------------------------------------------------
# small helpers


def log(msg: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / "launcher.log"
    try:
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(LOGS / "launcher.log.1")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def sha1(path: Path):
    if not path.is_file():
        return None
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copy2(src, tmp)
    tmp.replace(dst)


def prune(directory: Path, pattern: str, keep: int) -> None:
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime)
    for old in files[:-keep] if keep else files:
        try:
            old.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# campaign state


def load_campaign() -> dict:
    c = {"version": 1, "active": 1, "started": {}, "completed": {}, "finished": False}
    if CAMPAIGN.is_file():
        try:
            c.update(json.loads(CAMPAIGN.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            log(f"campaign.json unreadable ({e}); keeping a copy and starting from defaults")
            shutil.copy2(CAMPAIGN, CAMPAIGN.with_name(f"campaign.json.broken-{stamp()}"))
    c["active"] = min(max(int(c.get("active", 1)), 1), CHAPTERS)
    return c


def save_campaign(c: dict) -> None:
    atomic_write(CAMPAIGN, json.dumps(c, indent=2, sort_keys=True) + "\n")


def load_settings() -> dict:
    settings = {"timer": "original"}
    try:
        settings.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if settings.get("timer") not in TIMER_MODES:
        settings["timer"] = "original"
    return settings


def save_settings(settings: dict) -> None:
    atomic_write(SETTINGS, json.dumps(settings, indent=2, sort_keys=True) + "\n")


def rom_path(chapter: int) -> Path:
    """The chapter's ROM for the selected timer mode (original if a variant is missing)."""
    mode = load_settings()["timer"]
    if mode != "original":
        variant = GAME / f"week{chapter}-timer-{mode}" / "ast.sfc"
        if variant.is_file() and (variant.parent / "ast.msu").exists():
            return variant
        log(f"timer mode '{mode}' has no ROM for chapter {chapter}; using the original")
    return GAME / f"week{chapter}" / "ast.sfc"


# --------------------------------------------------------------------------
# save slots


class Slot:
    """A battery save plus its suspend point."""

    def __init__(self, name: str, saves: Path, suspend: Path):
        self.name = name
        self.saves = saves
        self.suspend_dir = suspend
        self.srm = saves / "ast.srm"
        self.state = suspend / "suspend.state"
        self.meta = suspend / "suspend.json"

    def suspend_info(self, chapter: int):
        """Return the suspend metadata if it is safe to resume, else None."""
        if not (self.state.is_file() and self.meta.is_file()):
            return None
        try:
            meta = json.loads(self.meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if meta.get("chapter") != chapter:
            return None
        # The snapshot embeds the battery save as it was when suspended. Only
        # resume when the save on disk is still that same save; otherwise
        # loading the snapshot would roll newer progress back.
        if meta.get("srm_sha1") != sha1(self.srm):
            return None
        return meta

    def discard_suspend(self, reason: str) -> None:
        if self.state.is_file():
            dst = BACKUPS / "discarded" / f"{stamp()}-{self.name}-suspend.state"
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                self.state.replace(dst)
                log(f"suspend point for {self.name} set aside ({reason}) -> {dst.name}")
            except OSError as e:
                log(f"could not set aside suspend point: {e}")
            prune(BACKUPS / "discarded", "*-suspend.state", DISCARDED_KEPT)
        for p in (self.meta, self.state.with_name("suspend.state.tmp")):
            try:
                p.unlink()
            except OSError:
                pass


CAMPAIGN_SLOT = Slot("campaign", SAVES, SUSPEND)


def replay_slot(chapter: int) -> Slot:
    base = REPLAY / f"chapter{chapter}"
    return Slot(f"replay{chapter}", base / "saves", base / "suspend")


def backup_auto(slot: Slot, chapter: int, why: str) -> None:
    """Keep a rolling history of the battery save (only when it changed)."""
    if not slot.srm.is_file():
        return
    directory = BACKUPS / "auto"
    directory.mkdir(parents=True, exist_ok=True)
    digest = sha1(slot.srm)
    latest = sorted(directory.glob(f"*-{slot.name}-*.srm"), key=lambda p: p.stat().st_mtime)
    if latest and sha1(latest[-1]) == digest:
        return
    dst = directory / f"{stamp()}-{slot.name}-ch{chapter}-{why}.srm"
    copy_file(slot.srm, dst)
    prune(directory, "*.srm", AUTO_BACKUPS_KEPT)


# --------------------------------------------------------------------------
# emulator configuration (regenerated on every launch; nothing to configure)

KEYBOARD = {
    "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
    "Start": "Return", "Select": "BackSpace",
    "A": "x", "B": "z", "X": "s", "Y": "a", "L": "q", "R": "w",
}


def osd_size() -> int:
    """On-screen text height in device pixels, sized for the display."""
    try:
        screen = qt_app().primaryScreen()
        height = screen.size().height() * screen.devicePixelRatio()
        return int(min(max(round(height / 40), 20), 96))
    except Exception:
        return 36


def write_engine_config(slot: Slot) -> None:
    states = slot.suspend_dir
    misc = RUN / "engine-misc"
    for d in (slot.saves, states, misc, CONFIG / "snes9x"):
        d.mkdir(parents=True, exist_ok=True)
    windowed = os.environ.get("AST_WINDOWED") == "1"
    driver = os.environ.get("AST_VIDEO_DRIVER", "vulkan")
    lines = [
        "# Generated by the Ancient Stone Tablets launcher on every start.",
        "[Display]",
        f"FullscreenOnOpen = {'false' if windowed else 'true'}",
        "ChangeDisplayResolution = false",
        "ScaleToFit = true",
        "ShowOverscanArea = false",
        "MaintainAspectRatio = true",
        "Multithreading = false",
        "BilinearFilter = false",
        "ForceInvertedByteOrder = false",
        "AspectRatio = 3",            # 4:3 with an integer line multiple
        "SoftwareScaleFilter = 0",    # no smoothing / eagle / xBRZ filters
        "ScanlineFilterIntensity = 0",
        "HiresEffect = 1",
        f"HardwareAcceleration = {driver}",
        "SplashBackground = 0",
        "AutoVRR = true",             # exact 60.0988 Hz pacing in fullscreen
        f"OSDSize = {osd_size()}",
        "MessageDisplayTime = 0",
        "[OpenGL]",
        "VSync = true",
        "ReduceInputLag = false",
        "EnableCustomShaders = true",
        f"ShaderFile = {SHADER}",
        "[Sound]",
        "MuteSound = false",
        "MuteSoundDuringTurbo = false",
        "BufferSize = 64",
        "Driver = 1",                 # PulseAudio API (PipeWire)
        "InputRate = 32040",
        "DynamicRateControl = true",
        "DynamicRateControlLimit = 5",
        "AutomaticInputRate = false",
        "PlaybackRate = 7",
        "[Files]",
        f"LastDirectory = {misc}",
        f"LastShaderDirectory = {misc}",
        f"SRAMDirectory = {slot.saves}",
        f"SaveStateDirectory = {states}",
        f"CheatDirectory = {misc}",
        f"PatchDirectory = {misc}",
        f"ExportDirectory = {misc}",
        "[Window State]",
        "MainWidth = 1195",
        "MainHeight = 896",
        "UIVisible = false",
        "Fullscreen = false",
        "EnableIcons = false",
        "[Behavior]",
        "PauseEmulationWhenFocusLost = true",
        "DefaultESCKeyBehavior = 1",
        "PreventScreensaver = true",
        "UseModalDialogs = true",
        "RewindBufferSize = 0",
        "RewindGranularity = 5",
        "CurrentSaveSlot = 0",
        "[Emulation]",
        "EmulateTransparency = true",
        "DisplayTime = false",
        "DisplayFrameRate = false",
        "DisplayPressedKeys = false",
        "DisplayIndicators = false",
        "SpeedControlMethod = 0",     # original speed, timer paced
        "SaveSRAMEveryNSeconds = 2",
        "BlockInvalidVRAMAccess = true",
        "AllowDPadContradictions = false",
        "[Hacks]",
        "SuperFXClockMultiplier = 100",
        "SoundInterpolationMethod = 2",
        "RemoveSpriteLimit = false",
        "OverclockCPU = false",
        "EchoBufferHack = false",
        "[Input]",
        "ControllerPort0 = joypad",
        "ControllerPort1 = none",
        "JoystickThreshold = 40",
        "[Joypad 0]",
    ]
    lines += [f"{button} = Keyboard {key}" for button, key in KEYBOARD.items()]
    lines += [
        "[Shortcuts]",
        "GTK_fullscreen = Keyboard F11",
        "GTK_quit = Keyboard Ctrl+q",
        "",
    ]
    atomic_write(CONFIG / "snes9x" / "snes9x.conf", "\n".join(lines))


def read_status(path: Path) -> dict:
    status = {}
    try:
        for line in path.read_text().splitlines():
            key, _, value = line.partition("=")
            status[key.strip()] = int(value)
    except (OSError, ValueError):
        pass
    return status


def run_engine(chapter: int, slot: Slot, resume_state=None):
    """Run one play session. Returns (exit_code, status, seconds)."""
    write_engine_config(slot)
    RUN.mkdir(parents=True, exist_ok=True)
    status_file = RUN / "status"
    status_file.unlink(missing_ok=True)

    env = os.environ.copy()
    env["XDG_CONFIG_HOME"] = str(CONFIG)
    env["AST_SUSPEND_STATE"] = str(slot.state)
    env["AST_STATUS_FILE"] = str(status_file)
    if "AST_GDK_BACKEND" in env:
        env["GDK_BACKEND"] = env["AST_GDK_BACKEND"]
    elif env.get("WAYLAND_DISPLAY"):
        # Native Wayland: the engine presents through wp_fractional_scale +
        # wp_viewporter, i.e. true device pixels even at 175 % desktop scale.
        env["GDK_BACKEND"] = "wayland"
    env.setdefault("PULSE_PROP", f"application.name='{TITLE}' application.icon_name={APP_ID} media.role=game")
    env["SDL_APP_NAME"] = TITLE
    env.pop("DESKTOP_STARTUP_ID", None)

    cmd = [str(ENGINE)]
    if resume_state:
        cmd += ["-snapshot", str(resume_state)]
    rom = rom_path(chapter)
    cmd.append(str(rom))

    LOGS.mkdir(parents=True, exist_ok=True)
    engine_log = LOGS / "engine.log"
    if engine_log.exists():
        engine_log.replace(LOGS / "engine.log.1")
    log(f"engine start: chapter {chapter}, slot {slot.name}, resume={'yes' if resume_state else 'no'}, "
        f"rom={rom.parent.name}")
    t0 = time.monotonic()
    with open(engine_log, "wb") as lf:
        rc = subprocess.call(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT, cwd=str(DATA))
    elapsed = time.monotonic() - t0
    status = read_status(status_file)
    log(f"engine exit: rc={rc} after {elapsed:.0f}s status={status}")
    return rc, status, elapsed


# --------------------------------------------------------------------------
# user interface (only shown when there is a real choice to make)

_app = None


def qt_app():
    global _app
    if _app is None:
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtGui import QIcon

        QApplication.setDesktopFileName(APP_ID)
        _app = QApplication([APP_ID])
        _app.setApplicationName(APP_ID)
        _app.setApplicationDisplayName(TITLE)
        icon = INSTALL / "share" / "icons" / f"{APP_ID}.svg"
        if icon.is_file():
            _app.setWindowIcon(QIcon(str(icon)))
    return _app


def choose(heading: str, text: str, options, default: int = 0, cancellable: bool = True):
    """Full-screen, controller/keyboard driven chooser.

    options: list of (label, description). Returns the index or None.
    """
    forced = os.environ.get("AST_AUTO_CHOICE")
    if forced is not None:  # used by the automated tests
        picks = forced.split(",")
        pick = picks.pop(0)
        os.environ["AST_AUTO_CHOICE"] = ",".join(picks) if picks else "none"
        log(f"auto choice for '{heading}': {pick}")
        return None if pick in ("none", "") else int(pick)

    from ast_ui import Chooser

    app = qt_app()
    dialog = Chooser(TITLE, heading, text, options, default, cancellable)
    dialog.showFullScreen()
    dialog.raise_()
    dialog.activateWindow()
    app.exec()
    return dialog.result_index


def notify(heading: str, text: str) -> None:
    choose(heading, text, [("OK", "")], cancellable=True)


def confirm(heading: str, text: str, yes: str, no: str = "Cancel") -> bool:
    return choose(heading, text, [(no, ""), (yes, "")], default=0) == 1


# --------------------------------------------------------------------------
# flows


def verify_install():
    missing = []
    if not os.access(ENGINE, os.X_OK):
        missing.append(str(ENGINE))
    for ch in range(1, CHAPTERS + 1):
        for name in ("ast.sfc", "ast.msu", "ast-1.pcm", "ast-2.pcm", "ast-3.pcm", "ast-4.pcm"):
            p = GAME / f"week{ch}" / name
            if not p.is_file():
                missing.append(str(p))
    return missing


def hhmm(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%a %-d %b, %H:%M")
    except ValueError:
        return iso


def play(chapter: int, slot: Slot, campaign=None):
    """Play one chapter on a slot. Returns 'continue', 'done', 'finished' or 'cancel'.

    campaign is the campaign dict when this is campaign play (so that chapter
    completion advances the story); None for replays.
    """
    resume_state = None
    info = slot.suspend_info(chapter)
    if info:
        pick = choose(
            f"Chapter {chapter}",
            f"You stopped in the middle of this chapter on {hhmm(info.get('created', ''))}.",
            [
                ("Resume", "Continue exactly where you left off. The game clock and the broadcast "
                           "audio pick up at the same moment."),
                ("Restart this chapter's broadcast", f"Keep your items and progress, but begin the hour "
                                                     f"again at {chapter}:05."),
            ],
        )
        if pick is None:
            return "cancel"
        if pick == 0:
            resume_state = RUN / "resume.state"
            RUN.mkdir(parents=True, exist_ok=True)
            shutil.copy2(slot.state, resume_state)
        else:
            slot.discard_suspend("player chose to restart the broadcast")
    elif slot.state.exists() or slot.meta.exists():
        slot.discard_suspend("no longer matches the battery save")

    backup_auto(slot, chapter, "before")
    rc, status, elapsed = run_engine(chapter, slot, resume_state)
    backup_auto(slot, chapter, "after")

    if resume_state:
        resume_state.unlink(missing_ok=True)

    if not status and rc != 0:
        # The engine died before it could report anything.
        if resume_state is None and slot.suspend_info(chapter) is None:
            slot.discard_suspend("engine failed")
        if elapsed < 20:
            tail = ""
            try:
                tail = "\n".join((LOGS / "engine.log").read_text(errors="replace").splitlines()[-6:])
            except OSError:
                pass
            notify("The game could not start", f"Details were written to {LOGS / 'engine.log'}\n\n{tail}")
        return "done"

    if status.get("results"):
        slot.discard_suspend("chapter finished")
        if campaign is not None and campaign["active"] == chapter and not campaign.get("finished"):
            complete_chapter(campaign, chapter)
            if chapter >= CHAPTERS:
                return "finished"
            return "continue" if rc == EXIT_CONTINUE else "done"
        return "done"

    if status.get("suspended") and slot.state.is_file():
        atomic_write(slot.meta, json.dumps({
            "chapter": chapter,
            "slot": slot.name,
            "created": now_iso(),
            "srm_sha1": sha1(slot.srm),
        }, indent=2) + "\n")
    else:
        # Closed on the title screen / menus, or the engine went away without
        # saying goodbye: any older suspend point is checked again next time.
        if status:
            slot.discard_suspend("session ended outside gameplay")
    return "done"


def complete_chapter(c: dict, chapter: int) -> None:
    srm = CAMPAIGN_SLOT.srm
    if srm.is_file():
        copy_file(srm, SNAPSHOTS / f"chapter{chapter}-complete.srm")
        copy_file(srm, BACKUPS / "chapters" / f"{stamp()}-chapter{chapter}-complete.srm")
    c["completed"][str(chapter)] = now_iso()
    if chapter < CHAPTERS:
        c["active"] = chapter + 1
    else:
        c["finished"] = True
    save_campaign(c)
    log(f"chapter {chapter} complete; active chapter is now {c['active']}")


def begin_chapter(c: dict, chapter: int) -> None:
    """Record the battery save as it is when a chapter is first started."""
    if str(chapter) in c["started"]:
        return
    srm = CAMPAIGN_SLOT.srm
    if srm.is_file():
        copy_file(srm, SNAPSHOTS / f"chapter{chapter}-start.srm")
    c["started"][str(chapter)] = now_iso()
    save_campaign(c)


def play_campaign(c: dict) -> None:
    while True:
        chapter = c["active"]
        begin_chapter(c, chapter)
        outcome = play(chapter, CAMPAIGN_SLOT, c)
        if outcome == "continue":
            continue
        if outcome == "finished":
            notify("The End", "You have finished all four chapters of Ancient Stone Tablets.\n"
                              "Start the game again to replay a chapter or begin a new adventure.")
        return


def can_replay(c: dict, chapter: int) -> bool:
    return chapter == 1 or (SNAPSHOTS / f"chapter{chapter}-start.srm").is_file()


def play_replay(c: dict, chapter: int) -> None:
    slot = replay_slot(chapter)
    if slot.suspend_info(chapter) is None:
        # Fresh replay: start from the save as it was when the chapter began.
        slot.discard_suspend("new replay")
        slot.saves.mkdir(parents=True, exist_ok=True)
        start = SNAPSHOTS / f"chapter{chapter}-start.srm"
        if slot.srm.exists():
            slot.srm.unlink()
        if start.is_file():
            copy_file(start, slot.srm)
    play(chapter, slot, None)


def restart_chapter(c: dict) -> bool:
    chapter = c["active"]
    if not confirm(
        f"Restart Chapter {chapter}?",
        f"Your save goes back to how it was when Chapter {chapter} began. "
        "The current save is kept in the backups folder.",
        f"Restart Chapter {chapter}",
    ):
        return False
    slot = CAMPAIGN_SLOT
    slot.discard_suspend("chapter restarted")
    if slot.srm.is_file():
        copy_file(slot.srm, BACKUPS / "discarded" / f"{stamp()}-campaign-ch{chapter}-before-restart.srm")
    start = SNAPSHOTS / f"chapter{chapter}-start.srm"
    if start.is_file():
        copy_file(start, slot.srm)
    elif slot.srm.exists():
        slot.srm.unlink()
    if c.get("finished") and chapter == CHAPTERS:
        c["finished"] = False
        c["completed"].pop(str(chapter), None)
        save_campaign(c)
    return True


def skip_ahead(c: dict) -> bool:
    chapter = c["active"]
    if chapter >= CHAPTERS:
        return False
    if not confirm(
        f"Continue to Chapter {chapter + 1}?",
        f"Use this if you finished Chapter {chapter} but the game did not move on by itself. "
        "Your items and progress come with you.",
        f"Continue to Chapter {chapter + 1}",
    ):
        return False
    CAMPAIGN_SLOT.discard_suspend("moved on to the next chapter")
    complete_chapter(c, chapter)
    return True


def new_campaign(c: dict):
    if not confirm(
        "Start a new adventure?",
        "The current adventure - saves, suspend points and chapter progress - is moved to the "
        "backups folder, and the story begins again with Chapter 1.",
        "Start a new adventure",
    ):
        return None
    archive = BACKUPS / "campaigns" / stamp()
    archive.mkdir(parents=True, exist_ok=True)
    for p in (SAVES, SUSPEND, SNAPSHOTS, REPLAY, CAMPAIGN):
        if p.exists():
            shutil.move(str(p), str(archive / p.name))
    log(f"new campaign; previous one archived to {archive}")
    return load_campaign()


def timer_menu() -> None:
    settings = load_settings()
    modes = list(TIMER_MODES)
    pick = choose("Time limit", "Applies from the next time a chapter is started or resumed.",
                  [TIMER_MODES[m] for m in modes], default=modes.index(settings["timer"]))
    if pick is not None:
        settings["timer"] = modes[pick]
        save_settings(settings)
        log(f"timer mode set to {modes[pick]}")


def menu(c: dict) -> None:
    while True:
        chapter = c["active"]
        options, actions = [], []
        if c.get("finished"):
            heading, text = "Adventure complete", "All four chapters are finished."
        else:
            heading = f"Chapter {chapter} of {CHAPTERS}"
            text = "Your adventure so far: " + (
                ", ".join(f"Chapter {k} complete" for k in sorted(c["completed"])) or "just beginning") + "."
            resumable = CAMPAIGN_SLOT.suspend_info(chapter) is not None
            options.append((f"{'Resume' if resumable else 'Play'} Chapter {chapter}", "Continue the adventure."))
            actions.append(("play", None))
        for k in range(1, CHAPTERS + 1):
            if (k < chapter or c.get("finished")) and can_replay(c, k):
                options.append((f"Replay Chapter {k}", "Plays on a separate copy of your save - "
                                                       "the adventure itself is not touched."))
                actions.append(("replay", k))
        if not c.get("finished"):
            options.append((f"Restart Chapter {chapter}", f"Go back to the beginning of Chapter {chapter}."))
            actions.append(("restart", None))
            if chapter < CHAPTERS:
                options.append((f"Continue to Chapter {chapter + 1}", "Move on by hand."))
                actions.append(("skip", None))
        else:
            options.append((f"Restart Chapter {CHAPTERS}", "Play the final chapter again in your adventure."))
            actions.append(("restart", None))
        options.append((f"Time limit: {TIMER_MODES[load_settings()['timer']][0]}", "Change whether the hour can run out."))
        actions.append(("timer", None))
        options.append(("Start a new adventure", "Begin again from Chapter 1. The current adventure is archived."))
        actions.append(("new", None))
        options.append(("Quit", ""))
        actions.append(("quit", None))

        pick = choose(heading, text, options)
        if pick is None:
            return
        action, arg = actions[pick]
        if action == "play":
            play_campaign(c)
            return
        if action == "replay":
            play_replay(c, arg)
            return
        if action == "restart":
            if restart_chapter(c):
                play_campaign(c)
                return
        elif action == "skip":
            if skip_ahead(c):
                play_campaign(c)
                return
        elif action == "timer":
            timer_menu()
        elif action == "new":
            fresh = new_campaign(c)
            if fresh is not None:
                c = fresh
                play_campaign(c)
                return
        else:
            return


def main() -> int:
    parser = argparse.ArgumentParser(prog=APP_ID, description=TITLE)
    parser.add_argument("--menu", action="store_true", help="open chapter select / options")
    parser.add_argument("--replay", type=int, metavar="N", help="replay chapter N on a separate save")
    parser.add_argument("--status", action="store_true", help="print campaign status and exit")
    args = parser.parse_args()

    for d in (DATA, SAVES, SUSPEND, SNAPSHOTS, BACKUPS, LOGS, RUN):
        d.mkdir(parents=True, exist_ok=True)

    if args.status:
        c = load_campaign()
        print(json.dumps({"data": str(DATA), "campaign": c, "timer": load_settings()["timer"],
                          "suspend": CAMPAIGN_SLOT.suspend_info(c["active"]),
                          "save_sha1": sha1(CAMPAIGN_SLOT.srm)}, indent=2))
        return 0

    lock = open(RUN / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("already running; second launch ignored")
        return 0

    missing = verify_install()
    if missing:
        log("missing files: " + ", ".join(missing))
        notify("Game files are missing", "The installation is incomplete:\n" + "\n".join(missing[:6]))
        return 1

    c = load_campaign()
    log(f"launch: args={sys.argv[1:]} active={c['active']} finished={c.get('finished')}")

    if args.replay:
        if not (1 <= args.replay <= CHAPTERS) or not can_replay(c, args.replay):
            notify("Chapter not available", "That chapter has not been reached yet.")
            return 1
        play_replay(c, args.replay)
    elif args.menu or c.get("finished"):
        menu(c)
    else:
        play_campaign(c)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # last resort: leave a trace, never a silent failure
        import traceback

        log("fatal: " + traceback.format_exc())
        raise
