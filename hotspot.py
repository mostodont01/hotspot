#!/usr/bin/env python3
"""Wi-Fi hotspot that runs next to the normal Wi-Fi connection.

The Intel AX201 allows one station (normal Wi-Fi) plus one access point at the
same time, but only on one channel. So `hotspot on` creates a second interface
(ap0) through a small root helper (allowed by polkit without a password),
points NetworkManager's existing "Hotspot" profile at it and gives it the
channel the Wi-Fi is on right now.

    hotspot on | off | toggle | status | follow
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass

WIFI_IF = "wlo1"
AP_IF = "ap0"
PROFILE = "Hotspot"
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


def parse_active(nmcli_active: str) -> dict[str, str]:
    """Active connections `NAME:DEVICE` from `nmcli -t -f NAME,DEVICE con show --active`."""
    out = {}
    for line in nmcli_active.splitlines():
        # nmcli -t escapes ':' in values as '\:'
        parts = re.split(r"(?<!\\):", line)
        if len(parts) >= 2:
            out[parts[0].replace("\\:", ":")] = parts[1]
    return out


# ---------------------------------------------------------------- system


def run(*cmd: str, check: bool = True) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if check and p.returncode != 0:
        msg = (p.stderr or p.stdout).strip()
        raise HotspotError(f"{' '.join(cmd)}: {msg}")
    return p.stdout


def wifi_channel() -> Channel | None:
    return parse_channel(run("iw", "dev", WIFI_IF, "info", check=False))


def hotspot_device() -> str | None:
    return parse_active(run("nmcli", "-t", "-f", "NAME,DEVICE", "con", "show", "--active")).get(PROFILE)


def profile_channel() -> int:
    out = run("nmcli", "-g", "802-11-wireless.channel", "con", "show", PROFILE)
    return int(out.strip() or 0)


def helper(action: str) -> None:
    run("pkexec", HELPER, action)


def wait_for_device(name: str, timeout: float = 8.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for line in run("nmcli", "-t", "-f", "DEVICE,STATE", "dev").splitlines():
            dev, _, state = line.partition(":")
            if dev == name and state not in ("unmanaged", "unavailable"):
                return
        time.sleep(0.25)
    raise HotspotError(f"NetworkManager didn't pick up {name}")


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
    helper("add")
    try:
        wait_for_device(AP_IF)
        run("nmcli", "con", "modify", PROFILE,
            "connection.interface-name", AP_IF,
            "802-11-wireless.band", ch.band,
            "802-11-wireless.channel", str(ch.number))
        run("nmcli", "--wait", "20", "con", "up", PROFILE, "ifname", AP_IF)
    except Exception:
        helper("del")
        raise
    return f"hotspot on (channel {ch.number}, {'2.4' if ch.band == 'bg' else '5'} GHz)"


def off() -> str:
    if hotspot_device():
        run("nmcli", "con", "down", PROFILE, check=False)
    helper("del")
    return "hotspot off"


def follow() -> str:
    """Restart the hotspot if the Wi-Fi moved to another channel."""
    if not hotspot_device():
        return "hotspot off"
    ch = wifi_channel()
    if ch is None or ch.number == profile_channel():
        return "hotspot on, channel unchanged"
    off()
    return on()


def status() -> str:
    dev = hotspot_device()
    return f"on ({dev})" if dev else "off"


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    actions = {
        "on": on,
        "off": off,
        "toggle": lambda: off() if hotspot_device() else on(),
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
