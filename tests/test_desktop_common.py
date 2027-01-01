import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from desktop_common import format_hotkey, parse_hotkey


class HotkeyTests(unittest.TestCase):
    def test_default_combo(self):
        mods, key = parse_hotkey("Ctrl+Alt+S")
        self.assertEqual(mods, frozenset({"ctrl", "alt"}))
        self.assertEqual(key, "S")
        self.assertEqual(format_hotkey(mods, key), "Ctrl+Alt+S")

    def test_rejects_missing_modifier(self):
        with self.assertRaises(ValueError):
            parse_hotkey("S")

    def test_rejects_two_keys(self):
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+A+B")


if __name__ == "__main__":
    unittest.main()
