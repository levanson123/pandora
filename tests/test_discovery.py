import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandora.discovery as discovery


class DiscoveryTest(unittest.TestCase):
    def test_loads_missing_config_as_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(discovery, "CONFIG_PATH", Path(directory) / "config.json"):
                self.assertEqual(discovery.load_config(), {})

    def test_save_and_load_config(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(discovery, "CONFIG_PATH", Path(directory) / "config.json"):
                saved = discovery.save_config({"adb_path": "C:\\adb.exe", "adb_port": 16384})
                self.assertEqual(saved["adb_port"], 16384)
                self.assertEqual(discovery.load_config()["adb_path"], "C:\\adb.exe")

    def test_detect_adb_devices_classifies_status(self):
        completed = Mock(
            returncode=0,
            stdout=b"List of devices attached\n127.0.0.1:16384\tdevice product:test\n",
            stderr=b"",
        )
        with patch("subprocess.run", return_value=completed):
            devices = discovery.detect_adb_devices("C:\\adb.exe")
        self.assertEqual(devices[0]["status"], "device")
        self.assertEqual(devices[0]["port"], 16384)

    def test_select_mumu_device_prefers_known_mumu_port(self):
        devices = [
            {"serial": "emulator-5554", "status": "device", "port": None},
            {"serial": "127.0.0.1:16384", "status": "device", "port": 16384},
        ]
        with patch.object(discovery, "detect_adb_devices", return_value=devices):
            selected = discovery.select_mumu_device("C:\\adb.exe")
        self.assertEqual(selected, "127.0.0.1:16384")


if __name__ == "__main__":
    unittest.main()
