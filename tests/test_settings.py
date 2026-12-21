# -*- coding: utf-8 -*-
"""Unit tests for settings validation and JSON round-trips."""

import json
import tempfile
import unittest
from pathlib import Path

from Henon import settings as settings_mod
from Henon.settings import (Settings, SettingsError, load_settings_json,
                            save_settings_json, validate)


class ValidateTests(unittest.TestCase):
    def test_defaults_are_valid(self):
        self.assertEqual(validate(Settings()), [])

    def test_bad_parameter_ranges(self):
        s = Settings()
        s.hena = 10.0
        s.henb = 5.0
        errors = validate(s)
        self.assertTrue(any("Parameter a" in e for e in errors))
        self.assertTrue(any("Parameter b" in e for e in errors))

    def test_inverted_view_rejected(self):
        s = Settings()
        s.xleft, s.xright = 2.0, -2.0
        errors = validate(s)
        self.assertTrue(any("Left x bound" in e for e in errors))

    def test_bad_int_fields(self):
        s = Settings()
        s.thread_count = 0
        s.drop_iter = -5
        errors = validate(s)
        self.assertTrue(any("thread count" in e for e in errors))
        self.assertTrue(any("drop iterations" in e for e in errors))


class JsonRoundTripTests(unittest.TestCase):
    def test_round_trip_with_unicode_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "设置" / "héllo wörld.henon"
            path.parent.mkdir(parents=True, exist_ok=True)
            s = Settings()
            s.hena = 1.2345
            s.thread_count = 3
            s.device_selection = [0, 1]
            save_settings_json(s, path)
            loaded = load_settings_json(path)
            self.assertEqual(loaded.hena, 1.2345)
            self.assertEqual(loaded.thread_count, 3)
            self.assertEqual(loaded.device_selection, [0, 1])
            self.assertEqual(loaded.to_dict(), s.to_dict())

    def test_save_refuses_invalid_settings(self):
        s = Settings()
        s.hena = 99.0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.henon"
            with self.assertRaises(SettingsError):
                save_settings_json(s, path)
            self.assertFalse(path.exists())

    def test_load_rejects_non_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "garbage.henon"
            path.write_text("this is not json", encoding="utf-8")
            with self.assertRaises(SettingsError):
                load_settings_json(path)

    def test_load_rejects_legacy_binary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.conf"
            # Invalid UTF-8 must be rejected by the JSON reader, never by a
            # pickle deserializer.
            path.write_bytes(b"\x80\x04\x95\x00")
            with self.assertRaises(SettingsError):
                load_settings_json(path)

    def test_load_rejects_wrong_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.henon"
            document = {"version": -1, "settings": Settings().to_dict()}
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(SettingsError):
                load_settings_json(path)

    def test_load_rejects_invalid_inner_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.henon"
            data = Settings().to_dict()
            data["hena"] = 99.0
            document = {"version": settings_mod.SETTINGS_VERSION,
                        "settings": data}
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(SettingsError):
                load_settings_json(path)


if __name__ == "__main__":
    unittest.main()