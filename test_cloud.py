import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import bot

class CloudTests(unittest.TestCase):
    def test_volume(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_ID":"test", "RAILWAY_VOLUME_MOUNT_PATH":d}, clear=True):
            self.assertEqual(bot.history_path(), Path(d)/"name_history.sqlite3")
    def test_missing_volume(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_ID":"test"}, clear=True):
            with self.assertRaises(SystemExit): bot.history_path()
    def test_missing_token(self):
        with patch.dict(os.environ, {"RAILWAY_ENVIRONMENT_ID":"test"}, clear=True):
            with self.assertRaises(SystemExit): bot.get_token()
    def test_local_path(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(bot.history_path(), bot.BASE/"name_history.sqlite3")
