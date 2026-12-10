#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
app="$project_dir/desktop/dist/NaeemDL.app"
python_bin="$project_dir/.venv/bin/python"

if ! "$python_bin" -c 'import PySide6, colab_cli' 2>/dev/null; then
    printf '%s\n' 'Create .venv and install desktop/requirements.txt before building the launcher.' >&2
    exit 1
fi

mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
iconset="$work/NaeemDL.iconset"
mkdir "$iconset"
logo="$project_dir/desktop/assets/naeemdl.png"
for size in 16 32 128 256 512; do
    double=$((size * 2))
    sips -z "$size" "$size" "$logo" --out "$iconset/icon_${size}x${size}.png" >/dev/null
    sips -z "$double" "$double" "$logo" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/NaeemDL.icns"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>NaeemDL</string>
    <key>CFBundleIdentifier</key>
    <string>io.naeemdl.desktop</string>
    <key>CFBundleName</key>
    <string>NaeemDL</string>
    <key>CFBundleDisplayName</key>
    <string>NaeemDL</string>
    <key>CFBundleIconFile</key>
    <string>NaeemDL.icns</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>0.1.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>LSArchitecturePriority</key>
    <array>
        <string>arm64</string>
        <string>x86_64</string>
    </array>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
PLIST

cat > "$app/Contents/MacOS/NaeemDL" <<'LAUNCHER'
#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../../../../.." && pwd)
if ! test -x "$project_dir/.venv/bin/python" || ! test -f "$project_dir/desktop/__main__.py"; then
    /usr/bin/osascript -e 'display alert "NaeemDL could not start" message "Keep the app inside desktop/dist and install the dependencies described in the repository README."'
    exit 1
fi

cd "$project_dir"
exec "$project_dir/.venv/bin/python" -m desktop
LAUNCHER

chmod +x "$app/Contents/MacOS/NaeemDL"
plutil -lint "$app/Contents/Info.plist"
printf '%s\n' "$app"
