"""Tests for SpAIce GitHub & Google Drive sync (`cbm/spaice_sync.py`)."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cbm import config, megaworld_storage, spaice_sync  # noqa: E402


class SpaiceSyncTests(unittest.TestCase):
    def test_backup_zip_manifest_and_drive_upload_tracking(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "data"
            wdb_dir = root / "world_db"
            bkp_dir = root / "backups"
            data_dir.mkdir(parents=True)
            wdb_dir.mkdir(parents=True)
            bkp_dir.mkdir(parents=True)

            (data_dir / "reinforcement.json").write_text('{"episodes": 4}', encoding="utf-8")
            (data_dir / "jobs.jsonl").write_text('{"id":"j1","state":"done"}\n', encoding="utf-8")
            (wdb_dir / "world_progress.json").write_text('{"buildings": 6}', encoding="utf-8")
            (wdb_dir / "model_intelligence.json").write_text('{"models": []}', encoding="utf-8")

            with mock.patch.object(config, "DATA", data_dir), \
                    mock.patch.object(spaice_sync, "STATE_FILE", data_dir / "spaice_sync_state.json"), \
                    mock.patch.object(megaworld_storage, "WORLD_DB_DIR", wdb_dir), \
                    mock.patch.object(megaworld_storage, "BACKUPS_DIR", bkp_dir):
                bkp = spaice_sync.create_spaice_backup_zip(out_dir=bkp_dir)
                self.assertTrue(bkp["path"].is_file())
                self.assertGreaterEqual(bkp["files"], 4)
                with zipfile.ZipFile(bkp["path"], "r") as zf:
                    names = zf.namelist()
                    self.assertIn("data/reinforcement.json", names)
                    self.assertIn("world_db/world_progress.json", names)

                with mock.patch.object(spaice_sync, "_run_gdrive", return_value=(0, json.dumps({"id": "drv-123"}), "")) as mg:
                    res = spaice_sync.sync_drive(include_large_weights=False)
                    self.assertTrue(res["ok"])
                    self.assertGreater(mg.call_count, 0)
                    self.assertTrue((data_dir / "spaice_sync_state.json").is_file())
                    # Second call with unchanged files skips re-uploading tracked items
                    mg.reset_mock()
                    res2 = spaice_sync.sync_drive(include_large_weights=False)
                    self.assertTrue(res2["ok"])
                    self.assertTrue(any(x["action"] == "unchanged" for x in res2["results"]["replay_buffers"]))


if __name__ == "__main__":
    unittest.main()
