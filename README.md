# Kone XP Air Battery for GNOME

English | [日本語](README.ja.md)

A GNOME Shell extension that shows the battery level of a Turtle Beach (formerly ROCCAT) Kone XP Air mouse in the top bar. The official Swarm II software is Windows-only, and GNOME's power manager (UPower) does not see this mouse.

![The top bar shows a mouse icon and "80%"; the menu shows "Kone XP Air 80%", "On battery · Updated 16:29" and "Refresh"](docs/ui-preview.png)

## Features

- Mouse icon and battery percentage in the top bar
- A charging icon while the mouse charges
- The percentage turns red at 20% or below when not charging
- Re-reads every 5 minutes and whenever the menu opens
- While the mouse sleeps or is out of range, keeps the last reading dimmed and retries every minute
- A command-line helper

The extension only sends status read requests; it never changes mouse settings.

## Requirements

| Item | Requirement |
| --- | --- |
| Desktop | Ubuntu 26.04 / GNOME Shell 50 / Wayland |
| Mouse | Turtle Beach Kone XP Air (wireless receiver `10f5:5017`) |
| Python | 3.10+ (`/usr/bin/python3`, standard library only) |

A direct USB cable connection (`10f5:5015`) is handled too, but untested on hardware.

## Install

```sh
git clone https://github.com/kelsonire/gnome-turtle-beach.git
cd gnome-turtle-beach
# Let the desktop user access the mouse's USB HID nodes
sudo install -m 0644 udev/70-kone-xp-air-battery.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
# Build and install the extension
make install
```

**Log out and back in**, then run `gnome-extensions enable kone-xp-air-battery@local`.

### Command line

```sh
/usr/bin/python3 extension/kone_battery.py status          # Kone XP Air (wireless): 80% (on battery)
/usr/bin/python3 extension/kone_battery.py status --json
```

## Troubleshooting

| Message | What to do |
| --- | --- |
| No Kone XP Air found | Check the receiver or USB cable. |
| No permission to access the USB device | Run the `sudo` commands in [Install](#install) and replug the receiver. |
| The mouse is asleep or out of range | Move the mouse to wake it; the extension retries within a minute. |
| The receiver is not responding | Replug the receiver. |

## Remove

```sh
gnome-extensions disable kone-xp-air-battery@local
gnome-extensions uninstall kone-xp-air-battery@local
sudo rm /etc/udev/rules.d/70-kone-xp-air-battery.rules
sudo udevadm control --reload-rules
```

## Development

- `extension/extension.js`: the top-bar indicator; USB I/O runs in a child process so the Shell never blocks.
- `extension/kone_battery.py`: finds the configuration interface (Generic Desktop / System Control collection), sends status request `06 01 44 07` as feature report 0x06, and reads `payload[2]` of the reply `06 01 44 08 <len> <payload>` as the battery level. `payload[0]` is the link state; `payload[1] == 0` means charging.
- `make test` runs unit tests and a syntax check; `make shell-test` runs the UI in an isolated headless GNOME session and saves `dist/ui-preview.png`.

Protocol reference: [Kone XP Air Manager for macOS](https://github.com/Keksuccino/Kone-XP-Air-Manager-MacOS).
