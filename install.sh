#!/usr/bin/env bash
# Installs BS The Legend of Zelda: Ancient Stone Tablets (English MSU-1 dub) as a
# standalone Linux game: builds the patched Snes9x engine, downloads the game data
# from the restoration project's own links, patches it, and adds a desktop entry.
#
# No game data is stored in this repository. Everything copyrighted is fetched from
# the BS Zelda Homepage (bszelda.zeldalegends.net) and the MSU-1 pack's Google Drive.
#
# usage: ./install.sh [--prefix DIR] [--no-desktop] [--keep-downloads] [--skip-engine]
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PREFIX="$HOME/Games/AncientStoneTablets"
DESKTOP=1
KEEP=0
SKIP_ENGINE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --prefix) PREFIX="$(readlink -m "$2")"; shift 2 ;;
        --no-desktop) DESKTOP=0; shift ;;
        --keep-downloads) KEEP=1; shift ;;
        --skip-engine) SKIP_ENGINE=1; shift ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

SITE="https://bszelda.zeldalegends.net/sekibanzips"
# Google Drive "AST / Original SPC" folder linked from the MSU-1 patch readme.
# In week order (w1_orig.7z .. w4_orig.7z); the folder lists them in a different order.
DRIVE_IDS=(0B68bmgtrAXQAaEU1NXpsS2FZeVE 0B68bmgtrAXQAbVdqMk1hWE1xa0k 0B68bmgtrAXQAeWxUVDZWOWlFOVU 0B68bmgtrAXQAekRUMDRMTFFYWEE)
DRIVE_KEYS=(0-ylKRrSJDU543CSMw8j28dw 0-Grk0up1O6uS3eIR92Swk3Q 0-uIrgQlN4ik4yRhPcTX57hQ 0-Y8aN6hgvRxqFWd9aiLAMKQ)
# Expected SHA-1 of each week's ROM after the MSU-1 patch, copier header removed.
ROM_SHA1=(b6dda984b49c23d81bfcb83ee9ffc8ad8bffa56f 2d577688967570d630a26d1e64e04e3c370fa2eb
          69c721541d022ea393f9e6fa3fdf52c3be12d58e 157a49fa2314ede6d7d9915b8bab8cbb6593c8d0)
SNES9X_TAG=1.63

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- checks
say "Checking tools"
missing=()
for t in git cmake ninja gcc g++ curl unzip bsdtar python3 pkg-config strip; do
    command -v "$t" >/dev/null || missing+=("$t")
done
for p in sdl2 gtk+-3.0 libpulse minizip libpng zlib xrandr wayland-client wayland-egl epoxy alsa; do
    [ "$SKIP_ENGINE" = 1 ] || pkg-config --exists "$p" || missing+=("pkg-config:$p")
done
python3 -c 'import PyQt6.QtWidgets' 2>/dev/null || missing+=("python:PyQt6")
if [ ${#missing[@]} -gt 0 ]; then
    echo "Missing: ${missing[*]}"
    echo "On Arch/CachyOS:  sudo pacman -S --needed base-devel cmake ninja git curl unzip libarchive \\"
    echo "                  sdl2-compat gtk3 libpulse alsa-lib minizip libpng libxrandr wayland libepoxy \\"
    echo "                  python-pyqt6 python-evdev librsvg"
    die "install the missing packages and run again"
fi
python3 -c 'import evdev' 2>/dev/null || echo "note: python-evdev not found; the chapter menu will work with keyboard only"

mkdir -p "$PREFIX"
avail=$(df -Pk "$PREFIX" | awk 'NR==2{print $4}')
[ "$avail" -gt $((7 * 1024 * 1024)) ] || die "need about 7 GB free in $PREFIX (4 GB installed + temporary downloads)"

WORK="$PREFIX/.install-work"
mkdir -p "$WORK"
cleanup() { [ "$KEEP" = 1 ] || rm -rf "$WORK"; }
trap cleanup EXIT

fetch() {  # url dest [expected_size] [retries]
    local url=$1 dest=$2 size=${3:-} tries=${4:-8}
    if [ -f "$dest" ] && { [ -z "$size" ] || [ "$(stat -c %s "$dest")" = "$size" ]; }; then return 0; fi
    curl -fsSL --connect-timeout 30 --retry "$tries" --retry-all-errors --retry-delay 3 -A 'Mozilla/5.0' -C - -o "$dest.part" "$url" \
        || die "download failed: $url"
    mv "$dest.part" "$dest"
    if [ -n "$size" ] && [ "$(stat -c %s "$dest")" != "$size" ]; then
        die "$(basename "$dest") has an unexpected size; the source may have changed: $url"
    fi
}

site_fetch() {  # file dest: the restoration site, falling back to its Internet Archive copy when the site is down
    local f=$1 dest=$2
    [ -s "$dest" ] && return 0
    if curl -fsSL --connect-timeout 20 --retry 2 --retry-all-errors --retry-delay 3 -A 'Mozilla/5.0' -o "$dest.part" "$SITE/$f"; then
        mv "$dest.part" "$dest"
    else
        rm -f "$dest.part"
        echo "  $SITE is not answering; using the Internet Archive copy of $f"
        fetch "https://web.archive.org/web/2025id_/http://bszelda.zeldalegends.net/sekibanzips/$f" "$dest"
    fi
    unzip -tq "$dest" >/dev/null || die "$f is not a valid zip archive"
}

# ---------------------------------------------------------------- engine
if [ "$SKIP_ENGINE" = 0 ]; then
    say "Building the engine (Snes9x $SNES9X_TAG + ast.patch)"
    SRC="$WORK/snes9x"
    rm -rf "$SRC"
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$SNES9X_TAG" https://github.com/snes9xgit/snes9x "$SRC"
    git -C "$SRC" submodule update -q --init --depth 1 external/SPIRV-Cross external/glslang external/vulkan-headers external/cubeb
    git -C "$SRC" apply "$HERE/engine/ast.patch"

    DEPS=""
    LIBS=()
    if ! pkg-config --exists gtkmm-3.0; then
        command -v pacman >/dev/null || die "gtkmm-3.0 development files not found; install gtkmm3 (or your distro's gtkmm-3.0 dev package)"
        say "gtkmm3 not installed; fetching it into a private build prefix (no system changes)"
        DEPS="$WORK/deps"
        mkdir -p "$DEPS/pkgs" "$DEPS/root"
        for u in $(pacman -Sp gtkmm3 glibmm atkmm pangomm cairomm libsigc++); do
            fetch "$u" "$DEPS/pkgs/$(basename "$u")"
            bsdtar -xf "$DEPS/pkgs/$(basename "$u")" -C "$DEPS/root" 2>/dev/null
        done
        sed -i "s|^prefix=/usr|prefix=$DEPS/root/usr|" "$DEPS"/root/usr/lib/pkgconfig/*.pc
        export PKG_CONFIG_PATH="$DEPS/root/usr/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
        LIBS=(libgtkmm-3.0.so.1 libgdkmm-3.0.so.1 libatkmm-1.6.so.1 libpangomm-1.4.so.1 libcairomm-1.0.so.1
              libgiomm-2.4.so.1 libglibmm-2.4.so.1 libsigc-2.0.so.0)
    fi
    # Snes9x includes "unzip.h"; minizip's pkg-config drops /usr/include as a system path, so add its subfolder.
    MZ="$(pkg-config --cflags minizip)"
    for d in "$(pkg-config --variable=includedir minizip)/minizip" /usr/include/minizip; do
        [ -f "$d/unzip.h" ] && MZ="$MZ -I$d" && break
    done
    BUILD="$WORK/build"
    LDFLAGS_EXTRA=""
    [ -n "$DEPS" ] && LDFLAGS_EXTRA="-L$DEPS/root/usr/lib"
    cmake -S "$SRC/gtk" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DUSE_PORTAUDIO=OFF -DUSE_OSS=OFF -DUSE_XV=OFF -DDEBUGGER=OFF -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -DCMAKE_CXX_FLAGS="$MZ -include cstdint" \
        -DCMAKE_C_FLAGS="$MZ" \
        -DCMAKE_EXE_LINKER_FLAGS="$LDFLAGS_EXTRA" -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
        -DCMAKE_INSTALL_RPATH='$ORIGIN/../lib' > "$WORK/cmake.log" 2>&1 \
        || { tail -30 "$WORK/cmake.log"; die "cmake configure failed (log: $WORK/cmake.log)"; }
    ninja -C "$BUILD" -j "$(( $(nproc) > 2 ? $(nproc) - 1 : 1 ))" > "$WORK/build.log" 2>&1 \
        || { grep -m 20 -E 'error|FAILED' "$WORK/build.log"; KEEP=1; die "engine build failed (log: $WORK/build.log)"; }
    mkdir -p "$PREFIX/bin" "$PREFIX/lib"
    install -m 755 "$BUILD/snes9x-gtk" "$PREFIX/bin/ast-engine"
    strip "$PREFIX/bin/ast-engine"
    for l in "${LIBS[@]}"; do cp -L "$DEPS/root/usr/lib/$l" "$PREFIX/lib/"; done
    if ldd "$PREFIX/bin/ast-engine" | grep -q 'not found'; then
        ldd "$PREFIX/bin/ast-engine" | grep 'not found'
        die "the engine is missing libraries"
    fi
else
    [ -x "$PREFIX/bin/ast-engine" ] || die "--skip-engine given but $PREFIX/bin/ast-engine does not exist"
fi

# ---------------------------------------------------------------- game data
say "Downloading the restoration project's files"
DL="$WORK/dl"
mkdir -p "$DL"
for f in ast1.zip ast2.zip ast3.zip ast4.zip ast_msu.zip ast_timeless.zip; do site_fetch "$f" "$DL/$f"; done

say "Downloading the MSU-1 broadcast audio and video (about 2.4 GB)"
SIZES=(608471852 613432727 626004806 603186909)
for k in 0 1 2 3; do
    fetch "https://drive.usercontent.google.com/download?id=${DRIVE_IDS[$k]}&export=download&resourcekey=${DRIVE_KEYS[$k]}&confirm=t" \
          "$DL/w$((k + 1))_orig.7z" "${SIZES[$k]}"
done

say "Patching and laying out the four chapters"
EX="$WORK/extract"
rm -rf "$EX"
mkdir -p "$EX/msu" "$EX/timeless"
unzip -q -o "$DL/ast_msu.zip" -d "$EX/msu"
unzip -q -o "$DL/ast_timeless.zip" -d "$EX/timeless"
for i in 1 2 3 4; do
    mkdir -p "$EX/rom$i" "$EX/w$i"
    unzip -q -o "$DL/ast$i.zip" -d "$EX/rom$i"
    smc=$(find "$EX/rom$i" -iname "bszelda_ast$i.smc" | head -1)
    [ -n "$smc" ] || die "bszelda_ast$i.smc not found in ast$i.zip"
    dest="$PREFIX/game/week$i"
    mkdir -p "$dest"
    python3 -I "$HERE/tools/ips.py" "$smc" "$EX/msu/ast_w${i}_msu1.ips" "$dest/ast.sfc" --strip-header >/dev/null
    got=$(sha1sum "$dest/ast.sfc" | cut -d' ' -f1)
    [ "$got" = "${ROM_SHA1[$((i - 1))]}" ] || die "week $i ROM checksum mismatch ($got); the downloads may have changed"
    bsdtar -xf "$DL/w${i}_orig.7z" -C "$EX/w$i"
    msu=$(find "$EX/w$i" -name "bszelda_ast$i.msu" | head -1)
    [ -n "$msu" ] || die "bszelda_ast$i.msu missing from w${i}_orig.7z"
    mv -f "$msu" "$dest/ast.msu"
    for pcm in $(find "$EX/w$i" -name "bszelda_ast$i-*.pcm"); do
        b=$(basename "$pcm")
        mv -f "$pcm" "$dest/ast-${b#bszelda_ast$i-}"
    done
    for n in 1 2 3 4; do [ -s "$dest/ast-$n.pcm" ] || die "week $i track $n missing"; done
    rm -rf "$EX/w$i" "$EX/rom$i"
    [ "$KEEP" = 1 ] || rm -f "$DL/w${i}_orig.7z"
    echo "  chapter $i ok"
done
[ -s "$PREFIX/game/week4/ast-5.pcm" ] || die "week 4 ending track missing"

say "Installing the launcher and the optional no-time-limit chapters"
mkdir -p "$PREFIX/launcher" "$PREFIX/share/patches/timeless" "$PREFIX/share/shaders" "$PREFIX/share/icons"
install -m 755 "$HERE/launcher/ast_launcher.py" "$PREFIX/launcher/"
install -m 644 "$HERE/launcher/ast_ui.py" "$PREFIX/launcher/"
install -m 755 "$HERE/launcher/build_timeless.py" "$PREFIX/launcher/"
install -m 644 "$HERE"/share/shaders/* "$PREFIX/share/shaders/"
install -m 644 "$HERE/share/icons/ancient-stone-tablets.svg" "$PREFIX/share/icons/"
cp -r "$(dirname "$(find "$EX/timeless" -type d -name timeless_clockhide | head -1)")"/. "$PREFIX/share/patches/timeless/"
python3 -s "$PREFIX/launcher/build_timeless.py" >/dev/null
install -m 755 "$HERE/uninstall.sh" "$PREFIX/"
install -m 644 "$HERE/README.md" "$PREFIX/"
cat > "$PREFIX/bin/ancient-stone-tablets" <<'EOS'
#!/bin/sh
# The Legend of Zelda: Ancient Stone Tablets
here="$(dirname "$(readlink -f "$0")")"
exec /usr/bin/python3 -s "$here/../launcher/ast_launcher.py" "$@"
EOS
chmod 755 "$PREFIX/bin/ancient-stone-tablets"

if [ "$DESKTOP" = 1 ]; then
    say "Adding the application menu entry and icon"
    DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
    mkdir -p "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
    cp "$HERE/share/icons/ancient-stone-tablets.svg" "$DATA/icons/hicolor/scalable/apps/"
    if command -v rsvg-convert >/dev/null; then
        for s in 48 64 128 256 512; do
            mkdir -p "$DATA/icons/hicolor/${s}x${s}/apps"
            rsvg-convert -w $s -h $s "$HERE/share/icons/ancient-stone-tablets.svg" \
                -o "$DATA/icons/hicolor/${s}x${s}/apps/ancient-stone-tablets.png"
        done
    fi
    sed "s|@PREFIX@|$PREFIX|g" "$HERE/share/ancient-stone-tablets.desktop.in" > "$DATA/applications/ancient-stone-tablets.desktop"
    command -v update-desktop-database >/dev/null && update-desktop-database -q "$DATA/applications" || true
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || true
    command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
fi

say "Done"
echo "Installed to $PREFIX ($(du -sh "$PREFIX" | cut -f1))."
echo "Start it from your application menu (The Legend of Zelda: Ancient Stone Tablets) or run $PREFIX/bin/ancient-stone-tablets"
