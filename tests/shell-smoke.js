// Run only in the isolated compositor started by run-shell-test.py.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as Scripting from 'resource:///org/gnome/shell/ui/scripting.js';

export const METRICS = {};
const UUID = 'kone-xp-air-battery@local';

function assert(condition, message) {
    if (!condition)
        throw new Error(message);
}

async function until(predicate) {
    for (let attempt = 0; attempt < 100; attempt++) {
        if (predicate())
            return;
        await Scripting.sleep(50);
    }
    throw new Error('Timed out waiting for the extension');
}

export async function run() {
    const settings = new Gio.Settings({schema_id: 'org.gnome.shell'});
    settings.set_boolean('disable-user-extensions', false);
    Main.extensionManager.enableExtension(UUID);
    await until(() => Main.extensionManager.lookup(UUID)?.stateObj);
    const installed = Main.extensionManager.lookup(UUID);
    assert(installed?.stateObj, `Extension did not load: ${installed?.error}`);
    const extension = installed.stateObj;
    await until(() => !extension._busy);
    assert(Main.panel.statusArea[UUID], 'Panel indicator is missing');

    // The real helper ran once: it shows a level, or a dash with a reason (no mouse or no access).
    assert(/^(\d+%|–)$/.test(extension._label.text), `Initial label was ${extension._label.text}`);
    assert(extension._detail.label.text.length > 0, 'Initial detail is empty');

    // Keep the rest independent of physical hardware and permissions.
    const originalRun = extension._run;
    let reply = {battery: 80, charging: false, low: false, name: 'Kone XP Air (wireless)'};
    let calls = 0;
    extension._run = async args => {
        calls++;
        assert(args[0] === 'status', `Unexpected helper command ${args}`);
        await Scripting.sleep(30);
        if (reply instanceof Error)
            throw reply;
        return {...reply};
    };

    await extension._refresh();
    assert(extension._label.text === '80%', `Battery label was ${extension._label.text}`);
    assert(!extension._charging.visible, 'Charging icon shown while on battery');
    assert(extension._detail.label.text.startsWith('On battery'), 'Missing "On battery" detail');

    // Opening the menu re-reads the battery.
    Main.overview.hide();
    const before = calls;
    extension._indicator.menu.open();
    await until(() => calls > before && !extension._busy);
    assert(extension._title.label.text.includes('80%'), 'Menu title lacks the level');

    await Scripting.sleep(250);
    const screenshot = GLib.getenv('KONE_TEST_SCREENSHOT');
    if (screenshot) {
        const stream = Gio.File.new_for_path(screenshot).replace(
            null, false, Gio.FileCreateFlags.REPLACE_DESTINATION, null);
        try {
            await new Shell.Screenshot().screenshot(false, stream);
        } finally {
            stream.close(null);
        }
    }
    extension._indicator.menu.close();

    reply = {battery: 15, charging: false, low: true, name: 'Kone XP Air (wireless)'};
    await extension._refresh();
    assert(extension._label.has_style_class_name('low'), 'Low battery is not highlighted');

    reply = {battery: 16, charging: true, low: true, name: 'Kone XP Air (wireless)'};
    await extension._refresh();
    assert(extension._charging.visible, 'Charging icon is missing');
    assert(!extension._label.has_style_class_name('low'), 'Charging mouse still marked low');

    // A sleeping mouse keeps the last reading, dimmed.
    reply = Object.assign(new Error('The mouse is asleep or out of range.'), {offline: true});
    await extension._refresh();
    assert(extension._label.text === '16%', 'Last reading was dropped');
    assert(extension._label.has_style_class_name('stale'), 'Stale reading is not dimmed');
    assert(!extension._charging.visible, 'Stale reading still claims charging');
    assert(extension._detail.label.text.includes('Last reading: 16%'), 'Last reading time missing');
    assert(extension._timer, 'No retry was scheduled');

    // A late response from the previous enable() must not update a new indicator.
    let resolveOld;
    extension._run = () => new Promise(resolve => {
        resolveOld = resolve;
    });
    const oldRefresh = extension._refresh();
    extension.disable();
    extension._run = originalRun;
    extension.enable();
    resolveOld({battery: 99, charging: false, low: false});
    await oldRefresh;
    await until(() => !extension._busy);
    assert(extension._label.text !== '99%', 'Stale async response changed a new indicator');
    assert(Main.panel.statusArea[UUID], 'Re-enabled panel indicator is missing');
    print('Kone shell smoke test: PASS (label, menu, low, charging, offline, lifecycle)');
}
