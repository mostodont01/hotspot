import hotspot
from hotspot import Channel, ap_allowed, parse_active, parse_channel, parse_reg_rules

IW_INFO = """Interface wlo1
\tifindex 2
\twdev 0x1
\taddr 18:cc:18:93:8c:ad
\ttype managed
\tchannel 1 (2412 MHz), width: 20 MHz, center1: 2412 MHz
\ttxpower 22.00 dBm
"""

IW_REG = """global
country 00: DFS-UNSET
\t(2402 - 2472 @ 40), (N/A, 20), (N/A)
\t(5170 - 5250 @ 80), (N/A, 20), (N/A), AUTO-BW, PASSIVE-SCAN

phy#0 (self-managed)
country CZ: DFS-UNSET
\t(2402 - 2437 @ 40), (6, 22), (N/A), AUTO-BW, NO-HT40MINUS, NO-80MHZ, NO-160MHZ
\t(2422 - 2462 @ 40), (6, 22), (N/A), AUTO-BW, NO-80MHZ, NO-160MHZ
\t(2447 - 2482 @ 40), (6, 22), (N/A), AUTO-BW, NO-HT40PLUS, NO-80MHZ, NO-160MHZ
\t(5170 - 5190 @ 160), (6, 22), (N/A), NO-OUTDOOR, AUTO-BW, IR-CONCURRENT, NO-HT40MINUS, NO-320MHZ, PASSIVE-SCAN
\t(5190 - 5210 @ 160), (6, 22), (N/A), NO-OUTDOOR, AUTO-BW, IR-CONCURRENT, NO-HT40PLUS, NO-320MHZ, PASSIVE-SCAN
\t(5210 - 5230 @ 160), (6, 22), (N/A), NO-OUTDOOR, AUTO-BW, IR-CONCURRENT, NO-HT40MINUS, NO-320MHZ, PASSIVE-SCAN
\t(5230 - 5250 @ 160), (6, 22), (N/A), NO-OUTDOOR, AUTO-BW, IR-CONCURRENT, NO-HT40PLUS, NO-320MHZ, PASSIVE-SCAN
\t(5250 - 5270 @ 160), (6, 22), (0 ms), DFS, AUTO-BW, NO-HT40MINUS, NO-320MHZ, PASSIVE-SCAN
\t(5735 - 5755 @ 80), (6, 22), (N/A), AUTO-BW, NO-HT40MINUS, NO-160MHZ, NO-320MHZ
\t(5755 - 5775 @ 80), (6, 22), (N/A), AUTO-BW, NO-HT40PLUS, NO-160MHZ, NO-320MHZ
"""


def test_parse_channel():
    assert parse_channel(IW_INFO) == Channel(1, 2412)
    assert parse_channel("Interface wlo1\n\ttype managed\n") is None


def test_band():
    assert Channel(1, 2412).band == "bg"
    assert Channel(36, 5180).band == "a"


def test_reg_uses_phy_section():
    rules = parse_reg_rules(IW_REG)
    assert len(rules) == 10
    assert rules[0].start == 2402 and rules[0].end == 2437
    assert "IR-CONCURRENT" in rules[3].flags


def test_reg_falls_back_to_global():
    rules = parse_reg_rules(IW_REG.split("phy#0")[0])
    assert [r.start for r in rules] == [2402, 5170]


def test_ap_allowed():
    rules = parse_reg_rules(IW_REG)
    assert ap_allowed(2412, rules)   # ch 1
    assert ap_allowed(2472, rules)   # ch 13
    assert ap_allowed(5180, rules)   # ch 36, IR-CONCURRENT
    assert ap_allowed(5240, rules)   # ch 48
    assert not ap_allowed(5260, rules)  # ch 52, DFS
    assert ap_allowed(5765, rules)   # ch 153
    assert not ap_allowed(5500, rules)  # not covered at all


def test_passive_without_concurrent_is_refused():
    rules = parse_reg_rules(IW_REG.split("phy#0")[0])
    assert ap_allowed(2412, rules)
    assert not ap_allowed(5180, rules)


def test_parse_active():
    out = "Strejda Mára :wlo1\nHotspot:ap0\nweird\\:name:eth0\nlo:lo\n"
    assert parse_active(out) == {
        "Strejda Mára ": "wlo1", "Hotspot": "ap0", "weird:name": "eth0", "lo": "lo",
    }


class FakeSystem:
    """Records commands; answers the read-only ones."""

    def __init__(self, wifi_info=IW_INFO, active="Strejda Mára:wlo1\n"):
        self.wifi_info = wifi_info
        self.active = active
        self.calls = []

    def run(self, *cmd, check=True):
        self.calls.append(cmd)
        if cmd[:3] == ("iw", "dev", "wlo1"):
            return self.wifi_info
        if cmd[:2] == ("iw", "reg"):
            return IW_REG
        if "--active" in cmd:
            return self.active
        if cmd[-1] == "dev":
            return "wlo1:connected\nap0:disconnected\n"
        if cmd[:2] == ("nmcli", "--wait"):
            self.active += "Hotspot:ap0\n"
        return ""


def install(monkeypatch, fake):
    monkeypatch.setattr(hotspot, "run", fake.run)


def test_on_uses_wifi_channel(monkeypatch):
    fake = FakeSystem()
    install(monkeypatch, fake)
    assert "channel 1" in hotspot.on()
    assert ("pkexec", hotspot.HELPER, "add") in fake.calls
    modify = next(c for c in fake.calls if "modify" in c)
    assert modify[-6:] == ("connection.interface-name", "ap0",
                           "802-11-wireless.band", "bg", "802-11-wireless.channel", "1")


def test_on_refuses_dfs_before_touching_anything(monkeypatch):
    fake = FakeSystem(wifi_info="\tchannel 52 (5260 MHz), width: 80 MHz\n")
    install(monkeypatch, fake)
    try:
        hotspot.on()
        raise AssertionError("should fail")
    except hotspot.HotspotError as e:
        assert "DFS" in str(e)
    assert not any(c[0] == "pkexec" for c in fake.calls)


def test_on_without_wifi_uses_default(monkeypatch):
    fake = FakeSystem(wifi_info="Interface wlo1\n")
    install(monkeypatch, fake)
    assert "channel 6" in hotspot.on()


def test_on_cleans_up_on_failure(monkeypatch):
    fake = FakeSystem()

    def failing(*cmd, check=True):
        if cmd[:2] == ("nmcli", "--wait"):
            raise hotspot.HotspotError("boom")
        return fake.run(*cmd, check=check)

    monkeypatch.setattr(hotspot, "run", failing)
    try:
        hotspot.on()
    except hotspot.HotspotError:
        pass
    assert fake.calls[-1] == ("pkexec", hotspot.HELPER, "del")


def test_off(monkeypatch):
    fake = FakeSystem(active="Hotspot:ap0\n")
    install(monkeypatch, fake)
    assert hotspot.off() == "hotspot off"
    assert ("nmcli", "con", "down", "Hotspot") in fake.calls
    assert fake.calls[-1] == ("pkexec", hotspot.HELPER, "del")


def test_follow_restarts_only_on_change(monkeypatch):
    fake = FakeSystem(active="Hotspot:ap0\n")
    install(monkeypatch, fake)
    monkeypatch.setattr(hotspot, "profile_channel", lambda: 1)
    assert hotspot.follow() == "hotspot on, channel unchanged"
    monkeypatch.setattr(hotspot, "profile_channel", lambda: 11)
    assert hotspot.follow().startswith("hotspot on (channel 1")


def test_main_usage():
    assert hotspot.main(["hotspot", "nonsense"]) == 2
