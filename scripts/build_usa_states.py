"""Build the packs of whole states that lie beside each other, and their inventories: OpenStreetMap's map, FEMA's
buildings and the sea, with the cells on a state line whole in the packs of both.

  python scripts/build_usa_states.py --out <folder> --tiles <folder> --sea water_polygons.shp \
      --state alabama,AL,alabama-latest.osm.pbf,AL_Structures.gdb --state georgia,GA,...  [--step stage|tiles|build]

stage   each state's files into a staging database, all states at once (`<name>.staged.json` says it is done)
join    the cells the states have in common, made whole in each of them
tiles   says how many elevation tiles are missing; fetches them only with `--fetch-tiles`
build   how high the water lies, then one pack and one inventory after the other, on `--workers` processors

Every step is skipped when its result is there. Nothing is written outside `--out` and `--tiles`. Needs `osmium`,
`pyogrio`, `torch`, `numpy` and `Pillow`.
"""
import argparse
import itertools
import json
import multiprocessing
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cbm import inventory, structures, water, world_pack  # noqa: E402

CREDIT = "© OpenStreetMap contributors (ODbL); USA Structures: FEMA / Oak Ridge National Laboratory; elevation: Mapzen terrain tiles"


def say(*what):
    print(time.strftime("%H:%M:%S"), *what, flush=True)


def sea_pieces(shp, box):
    """The outlines of the sea that touch a box (south, west, north, east) -> [(outline, islands), ...]"""
    import pyogrio
    south, west, north, east = box
    _meta, _fid, shapes, _cols = pyogrio.raw.read(str(shp), columns=[], bbox=(west, south, east, north))
    for shape in shapes:
        rings = [[(la, lo) for lo, la in r] for r in structures._rings_of_wkb(shape)]
        if rings:
            yield rings[0], rings[1:]


def stage(job):
    """One state into its staging database."""
    name, code, pbf, gdb, sea, out = job
    note, path, took = Path(out) / f"{name}.staged.json", Path(out) / f"{name}.staging.sqlite", {}
    if note.is_file():
        return name, json.loads(note.read_text(encoding="utf-8"))
    path.unlink(missing_ok=True)
    staging, t = world_pack.Staging(path), time.time()

    def done(what, result):
        nonlocal t
        took[what] = {"seconds": round(time.time() - t), "result": result}
        say(name, what, took[what])
        t = time.time()

    done("map", world_pack.read_osm_pbf(pbf, staging))
    import pyogrio
    west, south, east, north = pyogrio.read_info(str(gdb))["total_bounds"]
    def progress(n, of, stats):
        if n % 100 == 0:
            say(name, f"structures: {n} of {of} tiles, {stats['structures']:,} read, {stats['added']:,} added")

    done("structures", structures.combine_state(staging, lambda box: structures.read_gdb(gdb, code, box), (south, west, north, east), progress))
    if sea:                                                      # (last, as it is laid round all that is there)
        done("sea_cells", water.stage_sea(staging, sea_pieces(sea, (south - 0.2, west - 0.2, north + 0.2, east + 0.2))))
    staging.close()
    note.write_text(json.dumps(took), encoding="utf-8")
    return name, took


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", action="append", required=True, help="name,CODE,map.osm.pbf,structures.gdb")
    ap.add_argument("--sea", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--tiles", required=True, help="folder the elevation tiles are kept in")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--step", choices=("stage", "tiles", "build"), default="build", help="the last step to do")
    ap.add_argument("--fetch-tiles", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    states = [s.split(",") for s in a.state]
    with multiprocessing.get_context("spawn").Pool(min(4, len(states))) as pool:
        for _name, _took in pool.imap_unordered(stage, [(*s, a.sea, str(out)) for s in states]):
            pass
    paths = {s[0]: out / f"{s[0]}.staging.sqlite" for s in states}
    for one, other in itertools.combinations(paths, 2):
        note = out / f"{one}+{other}.joined.json"
        if not note.is_file():
            pair = [world_pack.Staging(paths[n]) for n in (one, other)]
            got = structures.share_border(*pair)
            for s in pair:
                s.close()
            note.write_text(json.dumps(got), encoding="utf-8")
            say(one, "and", other, got)
    if a.step == "stage":
        return
    sampler = world_pack.DemSampler(a.tiles, zoom=12, device="cpu", offline=not a.fetch_tiles, workers=8,
                                    fallback=world_pack.synthetic_grid, floor_m=water.COAST_FLOOR_M)
    centers = []
    for name, path in paths.items():
        staging = world_pack.Staging(path)
        mine = [world_pack.cell_center(*c) for c in staging.conn.execute("SELECT DISTINCT gx, gz FROM feat")]
        staging.close()
        missing = [t for t in sampler.tiles_for(mine) if not sampler._file(*t).is_file()]
        say(name, f"{len(mine):,} cells, {len(missing):,} elevation tiles missing")
        centers += mine
    if a.fetch_tiles:
        sampler.prefetch(centers)
        say("tiles", sampler.stats)
    if a.step == "tiles":
        return
    if any(not sampler._file(*t).is_file() for t in sampler.tiles_for(centers)):
        say("(some cells have no elevation tile: they get made-up ground)")
    levels = water.Levels()
    for path in paths.values():                                  # a lake two states share lies at one height
        staging = world_pack.Staging(path)
        world_pack._water_levels(staging, sampler, levels=levels, finish=False)
        staging.close()
    levels.finish()
    say(f"water: {len(levels.lakes):,} lakes and ponds, {len(levels.flow):,} cells of river")
    for name, path in paths.items():
        pack, listing = out / f"{name}.sqlite", out / f"state-{name}.inventory.sqlite"
        note = out / f"{name}.built.json"
        if note.is_file():
            continue
        pack.unlink(missing_ok=True)
        t, maker, conn, stats = time.time(), inventory.Maker(listing), world_pack.open_pack(pack), None

        def progress(n, of, got):
            if n % 300 == 0:
                say(name, f"{n} of {of} blocks, {got['cells']:,} cells, {got['buildings']:,} buildings")

        try:
            stats = world_pack.assemble_parallel(path, conn, name, levels, a.tiles, a.workers, on_cell=maker.cell,
                                                 progress=progress, floor_m=water.COAST_FLOOR_M)
        finally:
            world_pack.close_pack(conn, meta={"name": name, "built_at": time.time(), "stats": stats, "credit": CREDIT} if stats else None)
        listed = maker.finish(meta={"credit": CREDIT})
        result = {"pack": stats, "inventory": listed, "seconds": round(time.time() - t), "pack_mb": round(pack.stat().st_size / 1e6),
                  "inventory_mb": round(listing.stat().st_size / 1e6)}
        note.write_text(json.dumps(result), encoding="utf-8")
        say(name, json.dumps(result))


if __name__ == "__main__":
    main()
