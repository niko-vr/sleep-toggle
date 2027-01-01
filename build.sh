#!/bin/sh
# Build the Linux onedir package. End users run dist/SleepToggle/SleepToggle.
set -eu
cd "$(dirname "$0")"

python3 gen_icons.py
python3 -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name SleepToggle \
    --add-data "assets:assets" \
    --hidden-import linux_app \
    --hidden-import desktop_common \
    main.py

mkdir -p dist
tar -C dist -czf SleepToggle-linux-x86_64.tar.gz SleepToggle

# A .deb so the download is a normal Linux package. No root needed to build it.
DEB_ROOT="dist/deb/sleeptoggle_1.2.0_amd64"
rm -rf dist/deb
mkdir -p "$DEB_ROOT/DEBIAN" "$DEB_ROOT/opt/sleeptoggle" "$DEB_ROOT/usr/share/applications"
cp -a dist/SleepToggle/. "$DEB_ROOT/opt/sleeptoggle/"
cat > "$DEB_ROOT/DEBIAN/control" <<'EOF'
Package: sleeptoggle
Version: 1.2.0
Section: utils
Priority: optional
Architecture: amd64
Maintainer: niko-vr
Description: Block idle sleep until you switch it off
 SleepToggle keeps the machine awake while the toggle is on and
 returns to normal sleep when you switch it off or quit.
EOF
cat > "$DEB_ROOT/usr/share/applications/sleeptoggle.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=SleepToggle
Comment=Block idle sleep
Exec=/opt/sleeptoggle/SleepToggle
Icon=/opt/sleeptoggle/assets/sleep_allowed.png
Terminal=false
Categories=Utility;
EOF
cat > "$DEB_ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
ln -sfn /opt/sleeptoggle/SleepToggle /usr/local/bin/sleeptoggle
EOF
chmod 755 "$DEB_ROOT/DEBIAN/postinst"
dpkg-deb --build "$DEB_ROOT" SleepToggle-linux-amd64.deb
echo "Done: dist/SleepToggle/SleepToggle"
echo "Packages: SleepToggle-linux-x86_64.tar.gz SleepToggle-linux-amd64.deb"
