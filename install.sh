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
gnome-extensions enable hotspot-toggle@otos 2>/dev/null ||
    echo "Log out and back in, then: gnome-extensions enable hotspot-toggle@otos"
echo "Installed. Root part: ./install.sh --root"
