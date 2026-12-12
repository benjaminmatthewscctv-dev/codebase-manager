"""A test run stays out of the manager's own files (tests/_audit_isolation.py).

On 12 December 2026 a run of this suite wrote an empty office over the real one: a test that had built a fresh
office for itself left it in memory, a later test finished a task, which credits a trophy and saves the office,
and the save went to `data/office_lounge.json`. A manager restarted at that moment loaded it. These tests hold
the files that can be reached that way inside the run's own folder.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation as isolation  # noqa: E402
import test_world_feed as town  # noqa: E402
from cbm import (audit, context_engine, megaworld_storage, office, office_tower, reinforce,  # noqa: E402
                 sentinel_trust, world_hub)

VAULT_ON_D = Path("D:/TerraTwinMegaWorld")


def _inside(folder, path):
    path, folder = Path(path).resolve(), Path(folder).resolve()
    return path == folder or folder in path.parents


class ATestRunStaysOutOfLiveFiles(unittest.TestCase):
    def test_every_file_of_the_office_and_its_world_is_the_runs_own(self):
        places = {
            "the office": office._lounge_path(),
            "the chat archive": office._chat_dir(),
            "the world vault": megaworld_storage.MEGAWORLD_ROOT,
            "the world's progress": megaworld_storage.WORLD_PROGRESS_FILE,
            "the buildings": megaworld_storage.BUILDINGS_DB_FILE,
            "the homes": megaworld_storage.HOMES_FILE,
            "the lobby": megaworld_storage.LOBBY_FILE,
            "the vault's backups": megaworld_storage.BACKUPS_DIR,
            "the hub": world_hub.HUB_FILE,
            "the tower": office_tower.TOWER_FILE,
            "the sentinel's records": sentinel_trust.TRUST_FILE,
            "the sentinel's audits": sentinel_trust.AUDIT_LOG,
            "the Owner's context": context_engine._base_dir(),
            "the agents' lessons": reinforce._path(),
            "the audit log": audit.path(),
        }
        for what, where in places.items():
            with self.subTest(what):
                self.assertFalse(_inside(isolation.LIVE_DATA, where), f"{what} is in the live data folder: {where}")
                self.assertFalse(_inside(VAULT_ON_D, where), f"{what} is in the live world vault: {where}")
                self.assertTrue(_inside(isolation._DIR, where), f"{what} is outside the run's folder: {where}")

    def test_a_save_after_a_test_built_its_own_office_lands_in_the_runs_folder(self):
        with town._town(lambda *a, **kw: None):
            pass                                    # the fresh office is still in memory, as it was that day
        target = office._lounge_path()
        if target.exists():
            target.unlink()
        office._save_lounge()
        self.assertTrue(target.exists())
        self.assertTrue(_inside(isolation._DIR, target))

    def test_a_test_that_gives_the_manager_its_own_data_folder_still_gets_it(self):
        from unittest import mock
        from cbm import config
        with mock.patch.object(config, "DATA", isolation._DIR / "own-data"):
            self.assertEqual(office._lounge_path(), isolation._DIR / "own-data" / "office_lounge.json")
            self.assertEqual(reinforce._path(), isolation._DIR / "own-data" / "reinforcement.json")


if __name__ == "__main__":
    unittest.main()
