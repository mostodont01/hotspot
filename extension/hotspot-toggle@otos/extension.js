// Quick settings (Super+S) button for `hotspot`: Wi-Fi hotspot next to the
// normal Wi-Fi. The state comes from NetworkManager, so it also follows
// `hotspot on/off` typed in a terminal.
import GObject from 'gi://GObject';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import NM from 'gi://NM';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {QuickToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';

const PROFILE = 'Hotspot';
const WIFI_IF = 'wlo1';
const HOTSPOT = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'hotspot']);

const HotspotToggle = GObject.registerClass(
class HotspotToggle extends QuickToggle {
    _init() {
        super._init({
            title: 'Hotspot',
            iconName: 'network-wireless-hotspot-symbolic',
            toggleMode: false,
        });
        this._busy = false;
        this._client = null;
        this._signals = [];
        this.connect('clicked', () => this._onClicked());

        NM.Client.new_async(null, (_obj, res) => {
            try {
                this._client = NM.Client.new_finish(res);
            } catch (e) {
                logError(e, 'hotspot-toggle: no NetworkManager');
                return;
            }
            for (const sig of ['active-connection-added', 'active-connection-removed'])
                this._signals.push([this._client, this._client.connect(sig, () => this._sync())]);
            this._watchWifi();
            this._sync();
        });
    }

    _hotspot() {
        return this._client?.get_active_connections().find(c => c.get_id() === PROFILE) ?? null;
    }

    _sync() {
        const ac = this._hotspot();
        const activating = ac && ac.get_state() !== NM.ActiveConnectionState.ACTIVATED;
        this.checked = Boolean(ac);
        this.subtitle = this._busy || activating ? '…' : (ac ? 'On' : null);
        if (ac && !ac._hotspotWatched) {
            ac._hotspotWatched = true;
            ac.connect('notify::state', () => this._sync());
        }
    }

    // When the Wi-Fi moves to another network / channel, the hotspot must follow it.
    _watchWifi() {
        const dev = this._client.get_device_by_iface(WIFI_IF);
        if (!dev)
            return;
        this._signals.push([dev, dev.connect('state-changed', (_d, state) => {
            if (state === NM.DeviceState.ACTIVATED && this._hotspot() && !this._busy)
                this._run('follow');
        })]);
    }

    _onClicked() {
        if (this._busy)
            return;
        this._run(this._hotspot() ? 'off' : 'on');
    }

    _run(action) {
        this._busy = true;
        this._sync();
        let proc;
        try {
            proc = Gio.Subprocess.new([HOTSPOT, action],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE);
        } catch (e) {
            this._busy = false;
            this._sync();
            Main.notifyError('Hotspot', `Can't run ${HOTSPOT}: ${e.message}`);
            return;
        }
        proc.communicate_utf8_async(null, null, (p, res) => {
            this._busy = false;
            try {
                const [, , stderr] = p.communicate_utf8_finish(res);
                if (!p.get_successful())
                    Main.notifyError('Hotspot', (stderr || `hotspot ${action} failed`).trim());
            } catch (e) {
                Main.notifyError('Hotspot', e.message);
            }
            this._sync();
        });
    }

    destroy() {
        for (const [obj, id] of this._signals)
            obj.disconnect(id);
        this._signals = [];
        super.destroy();
    }
});

const HotspotIndicator = GObject.registerClass(
class HotspotIndicator extends SystemIndicator {
    _init() {
        super._init();
        this.quickSettingsItems.push(new HotspotToggle());
    }

    destroy() {
        this.quickSettingsItems.forEach(item => item.destroy());
        super.destroy();
    }
});

export default class HotspotToggleExtension extends Extension {
    enable() {
        this._indicator = new HotspotIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);
    }

    disable() {
        this._indicator.destroy();
        this._indicator = null;
    }
}
