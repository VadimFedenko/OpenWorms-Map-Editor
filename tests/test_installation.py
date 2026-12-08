from base64 import b64encode
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "core")]

from convert import read_source
from local_installation import installation_request
from maps import DEFAULT_INFO, metadata


class InstallationTests(unittest.TestCase):
    def setUp(self):
        state = TemporaryDirectory(dir=ROOT)
        self.addCleanup(state.cleanup)
        self.root = Path(state.name)
        for folder in ("DATA/Level", "User/SavedLevels", "User/Games"):
            (self.root / folder).mkdir(parents=True)

    def attach(self):
        return installation_request({"action": "local_attach", "path": str(self.root)})["token"]

    def test_attachment_does_not_index_replays_and_pages_are_bounded(self):
        with patch("local_installation.directory_index") as index:
            token = self.attach()
            index.assert_not_called()
        games = self.root / "User" / "Games"
        for number in range(25):
            (games / f"Replay {number}.WAgame").touch()
        (games / "Unrelated.bin").touch()
        request = {"action": "local_page", "token": token, "source": "games", "page": 2}
        result = installation_request(request)
        self.assertEqual((result["page"], result["pages"]), (2, 4))
        self.assertEqual([entry["name"] for entry in result["entries"]],
                         [f"Replay {number}.WAgame" for number in range(16, 24)])
        dropdown = installation_request({**request, "page": 1, "size": 10})
        self.assertEqual(len(dropdown["entries"]), 10)
        self.assertEqual(dropdown["entries"][0]["name"], "Replay 10.WAgame")

    def test_replay_thumbnail_can_skip_settings(self):
        replay = self.root / "User" / "Games" / "Map.WAgame"
        payload = pack("<I", 2) + metadata(DEFAULT_INFO)
        header = b"WA" + pack("<HI", 20, len(payload)) + payload
        replay.write_bytes(header + pack("<I", 100_000) + bytes(100_000))
        self.assertEqual(read_source(replay, thumbnail=True), header + bytes(4))
        self.assertEqual(len(read_source(replay)), len(header) + 100_004)

    def test_save_uses_only_the_selected_savedlevels_folder(self):
        token = self.attach()
        (self.root / "User" / "SavedLevels" / "Custom").mkdir()
        request = {"token": token, "source": "saved", "name": "New.lev", "parts": ["Custom"]}
        raw = metadata(DEFAULT_INFO)
        write = {**request, "action": "local_write", "data": b64encode(raw).decode("ascii")}
        self.assertEqual(installation_request(write), {"name": "New.lev"})
        self.assertEqual(installation_request(write), {"exists": "New.lev"})
        saved = self.root / "User" / "SavedLevels" / "Custom" / "New.lev"
        self.assertEqual(saved.read_bytes(), raw)
        self.assertFalse((saved.parent.parent / "New.lev").exists())
        with self.assertRaisesRegex(ValueError, "to SavedLevels"):
            installation_request({**write, "source": "games", "parts": []})
        with self.assertRaises(ValueError):
            installation_request({**write, "parts": [".. "]})


if __name__ == "__main__":
    unittest.main()
