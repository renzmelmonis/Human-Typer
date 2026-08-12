#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

if ! .venv/bin/python -c 'import PyInstaller' 2>/dev/null; then
  echo "Install build dependencies first: .venv/bin/python -m pip install -r requirements-dev.txt" >&2
  exit 1
fi

TCL_SCRIPTS="$(.venv/bin/python -c 'import tkinter; print(tkinter.Tcl().eval("info library"))')"
TK_SCRIPTS="${TCL_SCRIPTS/Tcl.framework/Tk.framework}"
if [[ ! -f "$TCL_SCRIPTS/init.tcl" || ! -f "$TK_SCRIPTS/tk.tcl" ]]; then
  echo "Could not locate the Tcl/Tk script libraries used by this Python installation." >&2
  exit 1
fi

rm -rf \
  "$PROJECT_DIR/build" \
  "$PROJECT_DIR/Distributions/Seigyo" \
  "$PROJECT_DIR/Distributions/Seigyo.app"

.venv/bin/python tools/generate_cinematic_sounds.py
.venv/bin/python tools/build_icon.py
.venv/bin/python -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name Seigyo \
  --osx-bundle-identifier app.seigyo.humantyper \
  --distpath "$PROJECT_DIR/Distributions" \
  --specpath build \
  --collect-submodules pynput \
  --hidden-import objc \
  --hidden-import Foundation \
  --icon "$PROJECT_DIR/assets/icons/seigyo.icns" \
  --add-data "$PROJECT_DIR/assets:assets" \
  --add-data "$TCL_SCRIPTS:tcl8.6" \
  --add-data "$TK_SCRIPTS:tk8.6" \
  "$PROJECT_DIR/src/seigyo.py"

/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 1.3.6" Distributions/Seigyo.app/Contents/Info.plist
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string 19" Distributions/Seigyo.app/Contents/Info.plist
/usr/bin/codesign --force --deep --sign - Distributions/Seigyo.app
# PyInstaller's ad-hoc signature normally identifies each build by its changing
# code hash. Give the outer app a stable designated requirement so macOS TCC can
# recognize subsequent local builds as the same Accessibility-approved app.
/usr/bin/codesign --force --sign - \
  --requirements '=designated => identifier "app.seigyo.humantyper"' \
  Distributions/Seigyo.app
/usr/bin/touch Distributions/Seigyo.app
rm -rf "$PROJECT_DIR/Distributions/Seigyo"
rm -rf "$PROJECT_DIR/build"

echo "Built only: $PROJECT_DIR/Distributions/Seigyo.app"
