#!/usr/bin/env python3
"""Wi-Fi hotspot that runs next to the normal Wi-Fi connection.

The Intel AX201 allows one station (normal Wi-Fi) plus one access point at the
same time, but only on one channel. So `hotspot on` asks a small root helper
(allowed by polkit without a password) to create a second interface (ap0) and
run hostapd + dnsmasq + NAT on it, on the channel the Wi-Fi is on right now.
Name and password come from NetworkManager's "Hotspot" profile.

    hotspot on | off | toggle | status | follow
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass

WIFI_IF = "wlo1"
AP_IF = "ap0"
PROFILE = "Hotspot"
STATE = "/run/hotspot/channel"
HELPER = "/usr/local/libexec/hotspot-iface"
DEFAULT_CHANNEL = 6  # when the Wi-Fi isn't connected


class HotspotError(Exception):
    pass


# ---------------------------------------------------------------- parsing


@dataclass(frozen=True)
class Channel:
    number: int
    freq: int  # MHz

    @property
    def band(self) -> str:
        """NetworkManager's band name: bg = 2.4 GHz, a = 5 GHz."""
        return "bg" if self.freq < 3000 else "a"


@dataclass(frozen=True)
class RegRule:
    start: float
    end: float
    flags: frozenset[str]


def parse_channel(iw_info: str) -> Channel | None:
    """Channel of an interface from `iw dev X info` (None when not connected)."""
    m = re.search(r"^\s*channel (\d+) \((\d+) MHz\)", iw_info, re.M)
    return Channel(int(m.group(1)), int(m.group(2))) if m else None


def parse_reg_rules(iw_reg: str, phy: str = "phy#0") -> list[RegRule]:
    """Rules of the card's own regulatory domain from `iw reg get`.

    Self-managed cards (iwlwifi) list their own section; without one the
    global section is used.
    """
    sections = re.split(r"^(?=global$|phy#\d+)", iw_reg, flags=re.M)
    chosen = next((s for s in sections if s.startswith(phy)), None)
    if chosen is None:
        chosen = next((s for s in sections if s.startswith("global")), "")
    rules = []
    for line in chosen.splitlines():
        m = re.match(r"\s*\((\d+(?:\.\d+)?) - (\d+(?:\.\d+)?) @ [^)]*\)(.*)", line)
        if not m:
            continue
        parts = [p.strip() for p in m.group(3).split(",")]
        flags = frozenset(p for p in parts if re.fullmatch(r"[A-Z0-9-]+", p))
        rules.append(RegRule(float(m.group(1)), float(m.group(2)), flags))
    return rules


def ap_allowed(freq: int, rules: list[RegRule]) -> bool:
    """Can an access point run on this frequency next to a station on it?

    A 20 MHz channel must fit inside rules that allow transmitting first
    (no PASSIVE-SCAN / NO-IR, or IR-CONCURRENT, which allows it while the
    station is connected on the same channel) and that aren't radar (DFS).
    """
    lo, hi = freq - 10, freq + 10
    covering = [r for r in rules if r.start < hi and r.end > lo]
    if not covering or min(r.start for r in covering) > lo or max(r.end for r in covering) < hi:
        return False
    for r in covering:
        if "DFS" in r.flags:
            return False
        no_ir = {"PASSIVE-SCAN", "NO-IR"} & r.flags
        if no_ir and "IR-CONCURRENT" not in r.flags:
            return False
    return True


# ---------------------------------------------------------------- system


def run(*cmd: str, check: bool = True, stdin: str | None = None) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, input=stdin)
    if check and p.returncode != 0:
        msg = (p.stderr or p.stdout).strip()
        raise HotspotError(msg or f"{' '.join(cmd)} failed")
    return p.stdout


def wifi_channel() -> Channel | None:
    return parse_channel(run("iw", "dev", WIFI_IF, "info", check=False))


def running_channel() -> int | None:
    """Channel of the running hotspot, None when it's off."""
    if not os.path.exists(f"/sys/class/net/{AP_IF}"):
        return None
    try:
        with open(STATE) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def credentials() -> tuple[str, str]:
    out = run("nmcli", "-s", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk",
              "con", "show", PROFILE)
    lines = out.splitlines()
    if len(lines) < 2 or not lines[0] or not lines[1]:
        raise HotspotError(f"NetworkManager profile '{PROFILE}' has no SSID or password "
                           "(set it once in Settings → Wi-Fi → Turn On Wi-Fi Hotspot)")
    return lines[0], lines[1]


def pick_channel() -> Channel:
    ch = wifi_channel()
    if ch is None:
        return Channel(DEFAULT_CHANNEL, 2407 + 5 * DEFAULT_CHANNEL)
    rules = parse_reg_rules(run("iw", "reg", "get"))
    if not ap_allowed(ch.freq, rules):
        raise HotspotError(
            f"Wi-Fi is on channel {ch.number} ({ch.freq} MHz), where the card may not "
            "run a hotspot (radar/DFS channel). Connect on 2.4 GHz or another 5 GHz "
            "channel (36-48) and try again."
        )
    return ch


def on() -> str:
    ch = pick_channel()
    ssid, psk = credentials()
    run("pkexec", HELPER, "start", str(ch.number), stdin=f"{ssid}\n{psk}\n")
    return f"hotspot '{ssid}' on (channel {ch.number}, {'2.4' if ch.band == 'bg' else '5'} GHz)"


def off() -> str:
    run("pkexec", HELPER, "stop")
    return "hotspot off"


def follow() -> str:
    """Restart the hotspot if the Wi-Fi moved to another channel."""
    current = running_channel()
    if current is None:
        return "hotspot off"
    ch = wifi_channel()
    if ch is None or ch.number == current:
        return "hotspot on, channel unchanged"
    return on()  # the helper stops the old one first


def status() -> str:
    ch = running_channel()
    return f"on (channel {ch})" if ch else "off"


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    actions = {
        "on": on,
        "off": off,
        "toggle": lambda: off() if running_channel() else on(),
        "status": status,
        "follow": follow,
    }
    if cmd not in actions:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    try:
        print(actions[cmd]())
    except HotspotError as e:
        print(f"hotspot: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
