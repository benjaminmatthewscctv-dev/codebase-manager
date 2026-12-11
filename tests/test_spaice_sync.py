"""Tests for SpAIce GitHub & Google Drive sync (`cbm/spaice_sync.py`)."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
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

                    # Colab GPU job manifest + notebook dispatch & pull
                    w_ctx = {"geo_anchor": {"origin_lat": 25.765, "origin_lon": -80.1918, "city": "Miami, FL"}, "buildings": [], "city_props": []}
                    disp = spaice_sync.dispatch_colab_job(w_ctx, radius_chunks=2)
                    self.assertTrue(disp["ok"])
                    self.assertIn("colab.research.google.com/drive/drv-123", disp["colab_url"])
                    nb_json = json.loads((data_dir / "colab" / spaice_sync.COLAB_NOTEBOOK_NAME).read_text(encoding="utf-8"))
                    # The build is processor work (see tests/test_world_pack.py): no GPU runtime is asked for.
                    self.assertNotIn("accelerator", nb_json["metadata"])
                    self.assertEqual(len(nb_json["cells"]), 5)
                    job_json = json.loads((data_dir / "colab" / spaice_sync.COLAB_JOB_MANIFEST_NAME).read_text(encoding="utf-8"))
                    self.assertEqual(job_json["target_states"], ["alabama", "florida", "georgia"])
                    self.assertGreaterEqual(len(job_json["major_cities"]), 20)
                    # Code bundle zip exists and contains cbm/earth_stream.py & cbm/world_sim.py for private-repo Colab fallback
                    bundle_zip = data_dir / "colab" / spaice_sync.COLAB_CODE_BUNDLE_NAME
                    self.assertTrue(bundle_zip.is_file())
                    with zipfile.ZipFile(bundle_zip, "r") as bzf:
                        bnames = bzf.namelist()
                        self.assertIn("cbm/earth_stream.py", bnames)
                        self.assertIn("cbm/world_sim.py", bnames)
                    # Every code cell in the generated Colab notebook compiles cleanly with zero syntax errors
                    for ci, cell in enumerate(nb_json["cells"]):
                        if cell.get("cell_type") == "code":
                            src = "".join(cell.get("source") or [])
                            compile(src, f"colab_cell_{ci}.py", "exec")
                            self.assertNotIn("check=True", src)

                    # Per-state separate Colab workspace (`alabama`) creates its own notebook & manifest
                    st_disp = spaice_sync.dispatch_colab_job(w_ctx, target_state="Alabama", separate_workspace=True)
                    self.assertTrue(st_disp["ok"])
                    self.assertEqual(st_disp["target_state"], "alabama")
                    self.assertEqual(st_disp["notebook_name"], "SpAIce_Colab_GPU_Alabama.ipynb")
                    al_job = json.loads((data_dir / "colab" / "colab_job_alabama.json").read_text(encoding="utf-8"))
                    self.assertEqual(al_job["target_states"], ["alabama"])
                    self.assertFalse(al_job["include_cities"])
                    self.assertEqual(al_job["major_cities"], [])
                    al_nb = json.loads((data_dir / "colab" / "SpAIce_Colab_GPU_Alabama.ipynb").read_text(encoding="utf-8"))
                    for ci, cell in enumerate(al_nb["cells"]):
                        if cell.get("cell_type") == "code":
                            compile("".join(cell.get("source") or []), f"al_cell_{ci}.py", "exec")

                    # Dedicated Colab Item Pack workspace & prompt parsing
                    ip_disp = spaice_sync.dispatch_colab_item_pack(
                        w_ctx,
                        items_prompt="solar drone dock, roadside taco stand, park fountain",
                        pack_name="street_props_v1",
                    )
                    self.assertTrue(ip_disp["ok"])
                    self.assertEqual(ip_disp["notebook_name"], spaice_sync.COLAB_ITEM_PACK_NOTEBOOK)
                    self.assertEqual(len(ip_disp["job"]["items"]), 3)
                    ip_nb = json.loads((data_dir / "colab" / spaice_sync.COLAB_ITEM_PACK_NOTEBOOK).read_text(encoding="utf-8"))
                    for ci, cell in enumerate(ip_nb["cells"]):
                        if cell.get("cell_type") == "code":
                            compile("".join(cell.get("source") or []), f"ip_cell_{ci}.py", "exec")

    def test_sqlite_world_pack_lookup_and_real_dem_preservation(self):
        import sqlite3, zlib
        from cbm import earth_stream
        with tempfile.TemporaryDirectory() as td:
            packs_dir = Path(td) / "world_packs"
            packs_dir.mkdir(parents=True)
            db_path = packs_dir / "alabama.sqlite"
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE chunks (cell_key TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, payload_zlib BLOB NOT NULL)")
            heights = [[round(12.5 + r * 0.4 + c * 0.2, 2) for c in range(17)] for r in range(17)]
            payload_obj = {
                "source": "world_pack:alabama",
                "biome_id": "southern_piedmont_texan",
                "buildings": [{"id": "b1", "cx": 18.0, "cz": -14.0, "span_x": 12.0, "span_z": 10.0, "height_m": 9.5, "is_house": False, "zone": "business", "footprint": [[12.0, -19.0], [24.0, -19.0], [24.0, -9.0], [12.0, -9.0]]}],
                "roads": [{"id": "r1", "highway": "primary", "width_m": 12.0, "points": [[-40.0, 0.0], [40.0, 0.0]]}],
                "zones": [],
                "world_objects": [{"kind": "traffic_signal", "x": 4.0, "z": 6.0, "label": "Red Mountain Signal"}],
                "flora": [],
                "guardrails": [],
                "crosswalks": [],
                "parked_cars": [],
                "traffic_lanes": [],
                "elevation": {"subdivisions": 16, "step_m": 20.0, "min_y_m": 12.5, "max_y_m": 22.1, "relief_span_m": 9.6, "base_asl_m": 195.0, "is_real_dem": True, "heights": heights},
            }
            conn.execute("INSERT INTO chunks VALUES (?, ?, ?, ?)", ("bham:0:0", 33.5186, -86.8104, zlib.compress(json.dumps(payload_obj).encode("utf-8"))))
            conn.commit()
            conn.close()

            with mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", packs_dir), \
                    mock.patch.object(earth_stream, "CHUNKS_DIR", Path(td) / "chunks"), \
                    mock.patch.object(earth_stream, "TILES_DIR", Path(td) / "tiles"), \
                    mock.patch.object(earth_stream, "ENRICH_FILE", Path(td) / "enrich.json"):
                earth_stream._enrich_loaded = False
                earth_stream._enrichments = {"chunks": {}, "queue": []}
                w = {"geo_anchor": {"origin_lat": 33.5186, "origin_lon": -86.8104, "city": "Birmingham, AL", "sector_id": "us-al-bhm"}, "buildings": [], "city_props": []}
                chk = earth_stream.stream_chunk(w, ix=0, iz=0, live_osm=False)
                self.assertEqual(chk["source"], "world_pack:alabama")
                self.assertTrue(chk["elevation"]["is_real_dem"])
                # The real shape of the ground comes through as it is. Its heights are measured from the anchor's own
                # ground (the middle of this cell, 17.3 above what the pack measured from), which stands at 0.
                got = chk["elevation"]["heights"]
                self.assertAlmostEqual(got[8][8], 0.0, places=1)
                self.assertAlmostEqual(got[0][0], 12.5 - 17.3, places=1)
                self.assertAlmostEqual(got[16][16] - got[0][0], heights[16][16] - heights[0][0], places=1)
                self.assertAlmostEqual(chk["elevation"]["base_asl_m"], 195.0 + 17.3, places=1)
                self.assertGreater(chk["buildings"][0]["ground_y"], got[0][0])
                self.assertLess(chk["buildings"][0]["ground_y"], got[16][16])
                # Close pooled sqlite connection so TemporaryDirectory cleans up cleanly on Windows
                with megaworld_storage._pack_lock:
                    for c in list(megaworld_storage._pack_conns.values()):
                        c.close()
                    megaworld_storage._pack_conns.clear()


if __name__ == "__main__":
    unittest.main()
