import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extension"))
import kone_battery as kone


# HID report descriptors read from the attached receiver (10f5:5017) on 2026-12-12.
RECEIVER_MOUSE = bytes.fromhex(
    "05010902a1010901a100850105091901290815002501750195088102050109381581257f7508"
    "950181060501093009311601f826ff07750c16018026ff7f751095028106050c0a3802158125"
    "7f7508950181060600ff09f175089505150026ff008100c085060600ff0a01ff150026ff0075"
    "08951db102c0")
RECEIVER_CONFIG = bytes.fromhex(
    "05010980a1018503150026ff0319002aff03751095018100c0050c0901a1018504150026ff03"
    "19002aff03751095018100c00603ff0a00ffa101150026ff007508951d0920850881020921"
    "850991027508951d09228506b1027508953f0923850c8102c0")
# Replies captured from the receiver with the mouse awake, off the dock, at 80%.
# The receiver's 8-byte pairing identifier is replaced with 01..08.
RECEIVER_CONNECTED = bytes.fromhex(
    "06000008" "09" "0102030405060708" "01" "0000000000000000000000000000000000")
STATUS_80 = bytes.fromhex(
    "06014408" "11" "010150ffffffff143250143250" "4e0b18be" "0000000000000000")


def reply(header: bytes, payload: bytes = b"") -> bytes:
    data = bytearray(kone.REPORT_LENGTH)
    data[:len(header)] = header
    data[5:5 + len(payload)] = payload
    return bytes(data)


class FakeMouse(kone.Mouse):
    """Answers each GET with the next queued reply and records every SET."""

    def __init__(self, replies, product_id=kone.RECEIVER_ID):
        super().__init__(kone.Device("/dev/hidraw-test", product_id), delay=lambda _s: None)
        self.replies = list(replies)
        self.sent = []

    def _ioctl(self, data, write):
        if write:
            self.sent.append(data)
            return data
        return self.replies.pop(0)


class DescriptorTests(unittest.TestCase):
    def test_only_the_configuration_interface_is_selected(self):
        self.assertTrue(kone.is_config_interface(RECEIVER_CONFIG))
        # The mouse interface also has a feature report 6, but it is not the config channel.
        self.assertFalse(kone.is_config_interface(RECEIVER_MOUSE))

    def test_discover_reads_sysfs(self):
        with tempfile.TemporaryDirectory() as root:
            for name, hid_id, descriptor in (
                    ("hidraw2", "0003:000010F5:00005017", RECEIVER_MOUSE),
                    ("hidraw4", "0003:000010F5:00005017", RECEIVER_CONFIG),
                    ("hidraw6", "0003:000010F5:00005019", RECEIVER_CONFIG),
                    ("hidraw9", "0003:0000046D:0000C52B", RECEIVER_CONFIG)):
                device = Path(root) / name / "device"
                device.mkdir(parents=True)
                (device / "uevent").write_text(f"HID_ID={hid_id}\nHID_NAME=test\n")
                (device / "report_descriptor").write_bytes(descriptor)
            self.assertEqual(kone.discover(Path(root)), [kone.Device("/dev/hidraw4", 0x5017)])

    def test_cable_is_preferred_over_receiver(self):
        with tempfile.TemporaryDirectory() as root:
            for name, product in (("hidraw3", "5017"), ("hidraw8", "5015")):
                device = Path(root) / name / "device"
                device.mkdir(parents=True)
                (device / "uevent").write_text(f"HID_ID=0003:000010F5:0000{product}\n")
                (device / "report_descriptor").write_bytes(RECEIVER_CONFIG)
            self.assertEqual([d.node for d in kone.discover(Path(root))],
                             ["/dev/hidraw8", "/dev/hidraw3"])


class StatusTests(unittest.TestCase):
    def test_real_status_reply(self):
        self.assertEqual(kone.parse_status(STATUS_80), dict(battery=80, charging=False))

    def test_charging_flag(self):
        status = reply(bytes.fromhex("0601440803"), bytes.fromhex("01003c"))
        self.assertEqual(kone.parse_status(status), dict(battery=60, charging=True))

    def test_offline_mouse(self):
        status = reply(bytes.fromhex("0601440803"), bytes.fromhex("000100"))
        with self.assertRaises(kone.MouseOffline):
            kone.parse_status(status)

    def test_rejected_and_foreign_replies(self):
        with self.assertRaisesRegex(kone.MouseError, "rejected"):
            kone.parse_status(reply(bytes.fromhex("0601440703"), bytes.fromhex("010150")))
        with self.assertRaisesRegex(kone.MouseError, "unexpected"):
            kone.parse_status(reply(bytes.fromhex("0601450802"), bytes.fromhex("0105")))
        with self.assertRaisesRegex(kone.MouseError, "out-of-range"):
            kone.parse_status(reply(bytes.fromhex("0601440803"), bytes.fromhex("0101ff")))

    def test_receiver_session_sends_only_read_requests(self):
        mouse = FakeMouse([reply(bytes.fromhex("06000008")), RECEIVER_CONNECTED, STATUS_80])
        result = mouse.status()
        self.assertEqual(result["battery"], 80)
        self.assertFalse(result["low"])
        self.assertEqual([bytes(d[:5]).hex() for d in mouse.sent],
                         ["0600000400", "0600000500", "0601440700"])
        self.assertTrue(all(len(d) == kone.REPORT_LENGTH for d in mouse.sent))

    def test_cable_skips_receiver_handshake(self):
        mouse = FakeMouse([STATUS_80], product_id=0x5015)
        self.assertEqual(mouse.status()["battery"], 80)
        self.assertEqual(len(mouse.sent), 1)

    def test_mouse_missing_from_receiver(self):
        asleep = bytearray(RECEIVER_CONNECTED)
        asleep[13] = 0
        mouse = FakeMouse([reply(bytes.fromhex("06000008")), bytes(asleep)])
        with self.assertRaises(kone.MouseOffline):
            mouse.status()

    def test_late_reply_is_retried(self):
        stale = reply(bytes.fromhex("06000008"))
        mouse = FakeMouse([reply(bytes.fromhex("06000008")), RECEIVER_CONNECTED, stale, STATUS_80])
        self.assertEqual(mouse.status()["battery"], 80)

    def test_low_battery(self):
        low = reply(bytes.fromhex("0601440803"), bytes.fromhex("010114"))
        self.assertTrue(FakeMouse([low], product_id=0x5015).status()["low"])


class CommandTests(unittest.TestCase):
    def run_main(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = kone.main(list(args))
        return code, output.getvalue()

    def test_no_device_json(self):
        with patch.object(kone, "discover", return_value=[]):
            code, output = self.run_main("status", "--json")
        self.assertEqual(code, 1)
        self.assertIn("No Kone XP Air found", json.loads(output)["error"])

    def test_permission_error_json(self):
        with patch.object(kone, "discover", return_value=[kone.Device("/dev/x", 0x5017)]), \
                patch.object(kone.os, "open", side_effect=PermissionError(13, "denied")):
            code, output = self.run_main("status", "--json")
        self.assertEqual(code, 1)
        self.assertIn("udev", json.loads(output)["error"])

    def test_offline_flag_json(self):
        class Offline(kone.Mouse):
            def __enter__(self):
                return self

            def status(self):
                raise kone.MouseOffline("asleep")

        with patch.object(kone, "discover", return_value=[kone.Device("/dev/x", 0x5017)]), \
                patch.object(kone, "Mouse", Offline):
            code, output = self.run_main("status", "--json")
        self.assertEqual((code, json.loads(output)), (1, dict(error="asleep", offline=True)))


if __name__ == "__main__":
    unittest.main()
