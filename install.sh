#!/bin/sh
# Installs hotspot. Run as the normal user; the root part goes through pkexec.
#   ./install.sh          user part (command + GNOME extension)
#   ./install.sh --root   hostapd + root helper + polkit policy (asks for the password)
set -eu
here=$(cd "$(dirname "$0")" && pwd)

if [ "${1:-}" = "--root" ]; then
    exec pkexec sh -c "(command -v hostapd >/dev/null || apt-get install -y hostapd) &&
        systemctl disable --now hostapd.service 2>/dev/null; install -D -m 0755 -o root -g root '$here/root/hotspot-iface' /usr/local/libexec/hotspot-iface &&
        install -D -m 0644 -o root -g root '$here/root/cz.otos.hotspot.policy' /usr/share/polkit-1/actions/cz.otos.hotspot.policy &&
        install -D -m 0644 -o root -g root '$here/root/90-hotspot-ap0.conf' /etc/NetworkManager/conf.d/90-hotspot-ap0.conf &&
        nmcli general reload conf"
fi

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/gnome-shell/extensions"
ln -sfn "$here/hotspot.py" "$HOME/.local/bin/hotspot"
ln -sfn "$here/extension/hotspot-toggle@otos" "$HOME/.local/share/gnome-shell/extensions/hotspot-toggle@otos"
# A brand-new extension isn't known to a running Wayland shell, so `enable` fails until the
# next login. Adding it to the enabled list directly makes it load at that login by itself.
gnome-extensions enable hotspot-toggle@otos 2>/dev/null || {
    python3 - <<'PY'
import ast, subprocess
uuid = "hotspot-toggle@otos"
out = subprocess.run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                     capture_output=True, text=True).stdout.strip().removeprefix("@as ")
ids = ast.literal_eval(out or "[]")
if uuid not in ids:
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", str(ids + [uuid])], check=True)
PY
    echo "The hotspot button appears after you log out and back in."
}
echo "Installed. Root part: ./install.sh --root"
