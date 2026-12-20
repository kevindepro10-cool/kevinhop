#!/usr/bin/env bash
# kevin hop, stdlib only, no pip install needed.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/kevinhop"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"

command -v python3 >/dev/null 2>&1 || { echo "python3 missing"; exit 1; }
python3 -c 'import tkinter' >/dev/null 2>&1 || echo "note: tkinter missing, use --headless"

mkdir -p "$DEST" "$BIN"
cp -r "$SRC/kevinhop" "$DEST/"
cp "$SRC/run.py" "$DEST/"

cat > "$BIN/kevin-hop" <<'SHIM'
#!/usr/bin/env bash
exec python3 "${XDG_DATA_HOME:-$HOME/.local/share}/kevinhop/run.py" "$@"
SHIM
chmod +x "$BIN/kevin-hop"

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/kevin-hop.service" <<UNIT
[Unit]
Description=kevin hop, keeps OpenCode working at the free limit
After=network-online.target

[Service]
Type=simple
ExecStart=$BIN/kevin-hop --headless
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT

echo "installed: $BIN/kevin-hop"
echo "check:     kevin-hop --doctor"
echo "headless:  kevin-hop --headless"
echo "service:   systemctl --user enable --now kevin-hop.service"
