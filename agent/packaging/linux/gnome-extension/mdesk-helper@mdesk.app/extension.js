// mDesk helper — GNOME Shell extension (GNOME 45+, ES modules).
//
// GNOME on Wayland has no public API for "which window is in front". This extension owns the
// session-bus name app.mdesk.Helper and exports ONE read-only method, FocusedWindow, returning
// the focused window's WM_CLASS (the app id on Wayland), title and process id. Nothing else:
// no screenshots, no input, no network, no settings.
import Gio from 'gi://Gio';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const BUS_NAME = 'app.mdesk.Helper';
const OBJECT_PATH = '/app/mdesk/Helper';
const IFACE_XML = `
<node>
  <interface name="app.mdesk.Helper">
    <method name="FocusedWindow">
      <arg type="s" direction="out" name="wm_class"/>
      <arg type="s" direction="out" name="title"/>
      <arg type="u" direction="out" name="pid"/>
    </method>
  </interface>
</node>`;

class Helper {
    FocusedWindow() {
        const win = global.display.get_focus_window();
        if (!win)
            return ['', '', 0];
        const pid = win.get_pid();
        return [win.get_wm_class() ?? '', win.get_title() ?? '', pid > 0 ? pid : 0];
    }
}

export default class MDeskHelperExtension extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE_XML, new Helper());
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
        this._ownerId = Gio.bus_own_name_on_connection(
            Gio.DBus.session, BUS_NAME, Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        if (this._ownerId) {
            Gio.bus_unown_name(this._ownerId);
            this._ownerId = 0;
        }
        this._dbus?.unexport();
        this._dbus = null;
    }
}
