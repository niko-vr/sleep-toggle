#!/bin/sh
# Build SleepToggle.app. End users open the app; they do not run Python.
set -eu
cd "$(dirname "$0")"

python3 gen_icons.py
python3 -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name SleepToggle \
    --add-data "assets:assets" \
    --hidden-import mac_app \
    --hidden-import desktop_common \
    --osx-bundle-identifier com.nikovr.sleeptoggle \
    main.py

# PyInstaller --windowed on Mac writes dist/SleepToggle.app
if [ -d dist/SleepToggle.app ]; then
  ditto -c -k --keepParent dist/SleepToggle.app SleepToggle-macos.zip
else
  echo "SleepToggle.app was not produced" >&2
  exit 1
fi
echo "Done: dist/SleepToggle.app"
echo "Package: SleepToggle-macos.zip"
