# hotspot

Wi-Fi hotspot that runs **next to** the normal Wi-Fi connection on Linux
(GNOME's own hotspot switches the Wi-Fi off), plus a **Hotspot** button in
GNOME's quick settings (Super+S).

Made for an Intel AX201 (iwlwifi), which allows one station + one access point
at the same time, but only on one channel:

- `hotspot on` asks a root helper (allowed by polkit without a password) to
  create a second interface `ap0` and run **hostapd** on it, with dnsmasq for
  DHCP/DNS and NAT (iptables rules that get past ufw), on the channel the Wi-Fi
  is on now (2.4 GHz, or 5 GHz channels 36–48 / 149–165; radar (DFS) channels
  are refused). Name and password come from NetworkManager's `Hotspot` profile.
- `hotspot off` stops it and removes `ap0`.

Why not NetworkManager for the AP: its wpa_supplicant first switches a new
interface to client mode, and the card refuses a second client interface
("Device or resource busy").
- `hotspot follow` restarts it on the new channel when the Wi-Fi moved; the
  GNOME button runs it whenever the Wi-Fi (re)connects.
- `hotspot toggle`, `hotspot status`.

Check your card first: `iw list` must show a combination with
`#{ managed } <= 1, #{ AP, ... } <= 1`. Interface names (`wlo1`, `ap0`) and the
profile name (`Hotspot`, create it once with GNOME Settings → Wi-Fi → Turn On
Wi-Fi Hotspot) are constants at the top of `hotspot.py` and `root/hotspot-iface`.

## Install

```sh
./install.sh          # command (~/.local/bin/hotspot) + GNOME extension
./install.sh --root   # hostapd + root helper + polkit policy (pkexec)
```

On Wayland, log out and in once so GNOME loads the extension.

## Tests

```sh
uvx pytest
```

MIT licence.
