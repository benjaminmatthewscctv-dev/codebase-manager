"""Build a pack of a place from OpenStreetMap and FEMA's USA Structures together, and its inventory.

  python scripts/build_usa_pack.py --pbf alabama-latest.osm.pbf --at 34.7298,-86.5859 --half-km 12 --name huntsville --out <folder>

1. Reads the state's OpenStreetMap file into a staging database (kept beside the pack: a second run does without).
2. Fetches FEMA's structures for the box (kept too), a page at a time (`cbm/structures.py`).
3. Puts the two together: measured heights and addresses for the map's buildings, and the buildings it lacks.
4. Writes `<name>.sqlite` (goes in the vault's `world_packs`) and `<name>.inventory.sqlite` (goes in `world_inventory`).

Nothing is written outside `--out` and `--tiles`. Needs `osmium`, `torch`, `numpy` and `Pillow`.
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cbm import inventory, structures, world_pack  # noqa: E402

CREDIT = "© OpenStreetMap contributors (ODbL); USA Structures: FEMA / Oak Ridge National Laboratory"


def stage(pbf, out):
    """The whole map file as staged once, and a copy of it for this run to add to."""
    kept, note = out / f"{pbf.name}.staging.sqlite", out / f"{pbf.name}.staging.json"
    if not (kept.is_file() and note.is_file()):
        kept.unlink(missing_ok=True)
        print(f"reading {pbf.name} ({pbf.stat().st_size / 1e6:.0f} MB)", flush=True)
        whole = world_pack.Staging(kept)
        read = world_pack.read_osm_pbf(pbf, whole)
        whole.close()
        note.write_text(json.dumps(read), encoding="utf-8")
    mine = out / "run.staging.sqlite"
    shutil.copy2(kept, mine)
    return world_pack.Staging(mine)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--at", required=True, help="LAT,LON")
    ap.add_argument("--half-km", type=float, default=12.0)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tiles", required=True, help="folder the elevation tiles are kept in")
    ap.add_argument("--without-fema", action="store_true", help="from the map alone, to compare with")
    a = ap.parse_args()
    out, (lat, lon), t0 = Path(a.out), (float(v) for v in a.at.split(",")), time.time()
    out.mkdir(parents=True, exist_ok=True)
    south, west, north, east = structures.box_round(lat, lon, a.half_km)
    staging, took = stage(Path(a.pbf), out), {}

    def done(what):
        took[what] = round(time.time() - t0 - sum(took.values()), 1)
        print(f"{what}: {took[what]} s", flush=True)

    done("map_file")
    combined = None
    try:
        if not a.without_fema:
            fema = out / f"fema-{a.name}.jsonl.gz"
            if not fema.is_file():
                wide = structures.box_round(lat, lon, a.half_km + 0.2)     # (a cell at the edge reaches a little beyond)
                structures.fetch_box(*wide, fema)
            done("structures_fetched")
            combined = structures.combine(staging, structures.read_file(fema))
            print(json.dumps(combined), flush=True)
            done("combined")

        def keep(gx, gz):
            la, lo = world_pack.cell_center(gx, gz)
            return south <= la <= north and west <= lo <= east

        centers = [world_pack.cell_center(gx, gz) for gx, gz in
                   staging.conn.execute("SELECT DISTINCT gx, gz FROM feat").fetchall() if keep(gx, gz)]
        sampler = world_pack.DemSampler(a.tiles, zoom=12, device="cpu", workers=4, fallback=world_pack.synthetic_grid)
        sampler.prefetch(centers)
        pack = out / f"{a.name}.sqlite"
        for f in (pack, Path(f"{pack}-wal"), Path(f"{pack}-shm")):
            f.unlink(missing_ok=True)
        maker, conn, stats = inventory.Maker(out / f"{a.name}.inventory.sqlite"), world_pack.open_pack(pack), None
        try:
            stats = world_pack.assemble_pack(staging, conn, a.name, sampler, total=len(centers), keep=keep, on_cell=maker.cell)
        finally:
            world_pack.close_pack(conn, meta={"name": a.name, "built_at": time.time(), "stats": stats, "combined": combined,
                                              "credit": CREDIT} if stats else None)
        done("pack")
        listed = maker.finish(meta={"credit": CREDIT, "box": [south, west, north, east]})
        done("inventory")
    finally:
        staging.close(remove=True)
    print(json.dumps({"pack": stats, "inventory": listed, "seconds": took,
                      "pack_mb": round(pack.stat().st_size / 1e6, 1),
                      "inventory_mb": round(maker.path.stat().st_size / 1e6, 1)}, indent=1))


if __name__ == "__main__":
    main()
