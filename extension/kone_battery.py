#!/usr/bin/python3
"""Turtle Beach (ROCCAT) Kone XP Air battery helper for Linux (Python standard library only).

Protocol reference: Keksuccino/Kone-XP-Air-Manager-MacOS (KoneDeviceClient.swift).
The mouse's configuration collection (Generic Desktop 0x01, usage 0x80) carries a
30-byte vendor feature report 0x06. The helper only sends read requests: it never
enables Swarm's "software active" mode or writes settings.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import sys
import time


VENDOR_ID = 0x10F5
PRODUCTS = {0x5017: "Kone XP Air (wireless)", 0x5015: "Kone XP Air (USB cable)"}
RECEIVER_ID = 0x5017

REPORT_ID = 0x06
REPORT_LENGTH = 30
CONTEXT = 0x01
STATUS_COMMAND = 0x44
READ = 0x07
REPLY = 0x08

# The configuration collection: Usage Page (Generic Desktop), Usage (System Control).
CONFIG_COLLECTION = bytes.fromhex("05010980")
LOW_BATTERY = 20


class MouseError(Exception):
    """A device, protocol, or permission error suitable for display in the UI."""


class MouseOffline(MouseError):
    """The receiver answers, but the mouse is asleep, switched off, or out of range."""


@dataclass(frozen=True)
class Device:
    node: str
    product_id: int

    @property
    def name(self) -> str:
        return PRODUCTS[self.product_id]


def is_config_interface(descriptor: bytes) -> bool:
    """The configuration interface starts with the System Control collection
    and declares feature report 0x06 (a Report ID item followed by a Feature item)."""
    if not descriptor.startswith(CONFIG_COLLECTION):
        return False
    report = descriptor.find(bytes((0x85, REPORT_ID)))
    return report >= 0 and descriptor.find(b"\xb1", report) >= 0


def discover(sys_root: Path = Path("/sys/class/hidraw")) -> list[Device]:
    devices = []
    for entry in sorted(sys_root.glob("hidraw*")):
        device_path = entry / "device"
        try:
            fields = dict(line.split("=", 1) for line in
                          (device_path / "uevent").read_text().splitlines() if "=" in line)
            bus, vendor, product = (int(part, 16) for part in fields["HID_ID"].split(":"))
            if bus != 3 or vendor != VENDOR_ID or product not in PRODUCTS:
                continue
            if is_config_interface((device_path / "report_descriptor").read_bytes()):
                devices.append(Device(f"/dev/{entry.name}", product))
        except (OSError, KeyError, ValueError):
            continue
    # Prefer the cable: with both connected, it is the one that charges the mouse.
    return sorted(devices, key=lambda device: device.product_id != 0x5015)


def request(*header: int) -> bytes:
    data = bytearray(REPORT_LENGTH)
    data[0] = REPORT_ID
    data[1:1 + len(header)] = bytes(header)
    return bytes(data)


def parse_status(response: bytes) -> dict:
    """Decode the reply to command 0x44: [06, ctx, 44, 08, length, payload...]."""
    if (len(response) < 8 or response[0] != REPORT_ID or response[1] != CONTEXT
            or response[2] != STATUS_COMMAND):
        raise MouseError("The mouse returned an unexpected response.")
    if response[3] != REPLY:
        raise MouseError("The mouse rejected the status request.")
    length = response[4]
    if not 3 <= length <= REPORT_LENGTH - 5:
        raise MouseError("The mouse returned an invalid status response.")
    payload = response[5:5 + length]
    if payload[0] != 1:
        raise MouseOffline("The mouse is asleep or out of range. Move it to wake it up.")
    battery = payload[2]
    if battery > 100:
        raise MouseError("The mouse returned an out-of-range battery level.")
    # Swarm reports 0 in the second byte while the mouse is charging.
    return dict(battery=battery, charging=payload[1] == 0)


def receiver_has_mouse(response: bytes) -> bool:
    return (len(response) > 13 and response[0] == REPORT_ID and response[1] == 0
            and response[3] == REPLY and response[13] == 1)


class Mouse:
    def __init__(self, device: Device, delay=time.sleep):
        self.device = device
        self.delay = delay
        self.fd = None

    def __enter__(self) -> Mouse:
        try:
            self.fd = os.open(self.device.node, os.O_RDWR | os.O_CLOEXEC)
            # Request and reply share one feature report: never interleave two helpers.
            for attempt in range(20):
                try:
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if attempt == 19:
                        raise
                    self.delay(0.05)
            return self
        except Exception:
            self.__exit__()
            raise

    def __exit__(self, *_args):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _ioctl(self, data: bytes, write: bool) -> bytes:
        """HIDIOCSFEATURE / HIDIOCGFEATURE on Linux's asm-generic ioctl ABI."""
        buffer = bytearray(data)
        number = 0x06 if write else 0x07
        code = (3 << 30) | (len(buffer) << 16) | (ord("H") << 8) | number
        received = fcntl.ioctl(self.fd, code, buffer, True)
        if write and received != len(buffer):
            raise MouseError("The USB report could not be sent completely.")
        return bytes(buffer[:received])

    def _transact(self, data: bytes, wait: float) -> bytes:
        self._ioctl(data, write=True)
        self.delay(wait)
        return self._ioctl(request(), write=False)

    def status(self) -> dict:
        if self.device.product_id == RECEIVER_ID:
            self._transact(request(0, 0, 0x04), 0.05)
            if not receiver_has_mouse(self._transact(request(0, 0, 0x05), 0.05)):
                raise MouseOffline("The mouse is asleep or out of range. Move it to wake it up.")
        error = None
        for wait in (0.09, 0.2, 0.4):
            response = self._transact(request(CONTEXT, STATUS_COMMAND, READ), wait)
            try:
                result = parse_status(response)
                break
            except MouseOffline:
                raise
            except MouseError as caught:
                error = caught
        else:
            raise error
        return dict(device=self.device.node, name=self.device.name,
                    low=result["battery"] <= LOW_BATTERY, **result)


def error_message(error: Exception) -> str:
    if isinstance(error, PermissionError):
        return "No permission to access the USB device. Follow the udev setup in the README."
    if isinstance(error, FileNotFoundError):
        return "The receiver was disconnected. Check the USB connection."
    if isinstance(error, BlockingIOError):
        return "Another battery check is in progress. Try again in a moment."
    if isinstance(error, OSError):
        return f"Could not talk to the receiver ({error.strerror or error})."
    return str(error)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Battery level of a Turtle Beach Kone XP Air")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="show the battery level")
    status.add_argument("--json", action="store_true")
    status.add_argument("--device", help="e.g. /dev/hidraw4 (default: detect)")
    args = parser.parse_args(argv)
    try:
        devices = discover()
        if args.device:
            devices = [device for device in devices if device.node == args.device]
        if not devices:
            raise MouseError("No Kone XP Air found. Check the receiver or USB cable.")
        with Mouse(devices[0]) as mouse:
            result = mouse.status()
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            state = "charging" if result["charging"] else "on battery"
            print(f'{result["name"]}: {result["battery"]}% ({state})')
        return 0
    except (OSError, MouseError) as error:
        message = error_message(error)
        if args.json:
            print(json.dumps(dict(error=message, offline=isinstance(error, MouseOffline)),
                             ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
