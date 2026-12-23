"""Mapped water, true to scale, for a world pack (`cbm/world_pack.py`).

A lake or a wide river is mapped as an area: one outline or many, with its islands cut out of it. This module cuts
such an area into the cells of a pack's grid, so that

* every cell has exactly its own part of the water: the bank where it is mapped, to within `SIMPLIFY_M`; the islands;
  and the whole square where the cell lies out in the middle of a lake or a river;
* the parts of neighbouring cells meet with no gap and no overlap;
* the surface has a height, from the measured ground under it: one for the whole of a lake, and for a river one
  that falls with its valley and is the same on both sides of a cell's edge.

The sea is not in a state's map file, which has only the line of the coast. It comes from a file of sea outlines
made from that line (`stage_sea`), and lies at 0 m, as far out as `SEA_REACH_DEG` from anything on land.

A river is mapped as a line as well. The line is drawn, as a ribbon with a width, only where there is no area.
Standard library only."""
import math
import zlib

from . import earth_stream, world_pack

SIMPLIFY_M = 1.0                 # an outline is kept to within this of where it is mapped
SMALLEST_M2 = 6.0                # a scrap of water smaller than this is not worth a shape
LEVEL_REACH_M = 960.0            # a river's surface at a point is worked out from the cells this near
SEA = "sea"                      # the name of the sea as an area of water: it has one level everywhere
SEA_REACH_DEG = 0.03             # 3 km: the sea is laid in squares this size that have land in them, and in those round them
COAST_FLOOR_M = 0.1              # no ground is lower than this: what the height data has under the sea is the sea's bed
FLOWS = {"river", "riverbank", "stream", "canal", "oxbow_stream", "ditch", "rapids", "stream_pool"}


# ---------------------------------------------------------------- outlines
def area_of(ring):
    """The area inside a ring, above nought when it runs anticlockwise (first coordinate to the right, second up)."""
    return 0.5 * sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))


def simplified(ring, tol):
    """The ring with the points left out that lie within `tol` of the line between those kept."""
    if len(ring) < 5:
        return list(ring)
    far = max(range(len(ring)), key=lambda i: (ring[i][0] - ring[0][0]) ** 2 + (ring[i][1] - ring[0][1]) ** 2)
    pts = ring + [ring[0]]
    keep = {0, far, len(ring)}
    todo = [(0, far), (far, len(ring))]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        ax, ay = pts[a]
        sx, sy = pts[b][0] - ax, pts[b][1] - ay
        len2 = sx * sx + sy * sy
        worst, at = tol * tol, -1
        for i in range(a + 1, b):
            px, py = pts[i][0] - ax, pts[i][1] - ay
            f = 0.0 if len2 < 1e-12 else max(0.0, min(1.0, (px * sx + py * sy) / len2))
            d = (px - sx * f) ** 2 + (py - sy * f) ** 2
            if d > worst:
                worst, at = d, i
        if at >= 0:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep) if i < len(ring)]


def cut_at(rings, axis, at, above):
    """What of an area lies on one side of a line -> rings. `rings`: its outlines anticlockwise, its holes clockwise;
    the line is where coordinate `axis` is `at`, and the side kept is that above it (or below it)."""
    sign = 1.0 if above else -1.0
    out, chains = [], []
    for ring in rings:
        # (a point that lies on the line itself is taken to be a hair above it)
        side = [sign * ((p[axis] - at) or 1e-12) > 0 for p in ring]
        if all(side):
            out.append(ring)
            continue
        if not any(side):
            continue
        n, start = len(ring), side.index(False)
        chain = None
        for k in range(n):
            i, j = (start + k) % n, (start + k + 1) % n
            if side[i] != side[j]:
                p, q = ring[i], ring[j]
                f = (at - p[axis]) / (q[axis] - p[axis])
                other = p[1 - axis] + (q[1 - axis] - p[1 - axis]) * f
                cross = (at, other) if axis == 0 else (other, at)
                if side[j]:
                    chain = [cross, q]
                else:
                    chain.append(cross)
                    chains.append(chain)
                    chain = None
            elif side[j] and chain is not None:
                chain.append(ring[j])
    if not chains:
        return out
    # Along the line the area lies between the first place it is crossed and the second, the third and the fourth...
    ends = sorted([(c[0][1 - axis], 0, n) for n, c in enumerate(chains)] + [(c[-1][1 - axis], 1, n) for n, c in enumerate(chains)])
    follows = {}
    for a, b in zip(ends[0::2], ends[1::2]):
        if a[1] == b[1]:                                        # an outline that crosses itself: each piece is closed by itself
            follows = {n: n for n in range(len(chains))}
            break
        leaves, enters = (a, b) if a[1] == 1 else (b, a)
        follows[leaves[2]] = enters[2]
    done = set()
    for n in range(len(chains)):
        if n in done:
            continue
        ring, k = [], n
        while k not in done:
            done.add(k)
            ring += chains[k]
            k = follows[k]
        out.append(ring)
    return out


def shapes_of(rings):
    """Rings -> [(outline, [its holes])]: anticlockwise ones are outlines, clockwise ones holes."""
    outs = sorted((r for r in rings if len(r) >= 3 and area_of(r) > 0), key=area_of)
    shapes = [(r, []) for r in outs]
    for hole in (r for r in rings if len(r) >= 3 and area_of(r) < 0):
        # (a point of its own inside: the middle of one of its sides is never a corner of the outline)
        x, y = (hole[0][0] + hole[1][0]) / 2, (hole[0][1] + hole[1][1]) / 2
        for outline, holes in shapes:
            if earth_stream._point_in_ring(x, y, outline):
                holes.append(hole)
                break
    return shapes


def into_cells(outer_ll, holes_ll, keep=None):
    """An area cut into cells. `outer_ll`: its outline, `holes_ll`: its islands, as (lat, lon) -> rows of
    (gx, gz, [(outline, [holes])]), in metres east and south of the middle of the cell. `keep(gx, gz)`: which are wanted."""
    def ring_of(pts, anticlockwise):
        pts = [(float(lo), float(la)) for la, lo in pts]         # east to the right, north up
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 3:
            return None
        east = world_pack.M_PER_DEG_LON * world_pack._cos(pts[0][1])
        scaled = simplified([(x * east, y * world_pack.M_PER_DEG_LAT) for x, y in pts], SIMPLIFY_M)
        pts = [(x / east, y / world_pack.M_PER_DEG_LAT) for x, y in scaled]
        if len(pts) < 3:
            return None
        return pts if (area_of(pts) > 0) == anticlockwise else pts[::-1]

    outer = ring_of(outer_ll, True)
    if outer is None:
        return
    rings = [outer] + [h for h in (ring_of(h, False) for h in holes_ll or []) if h]
    lat_step = world_pack.CELL_M / world_pack.M_PER_DEG_LAT

    def strips(rings, axis, step, lo, hi):
        # halves it again and again, so that a long shore is not gone through once for every cell it has
        if not rings:
            return
        if hi == lo:
            yield lo, rings
            return
        mid = (lo + hi + 1) // 2
        yield from strips(cut_at(rings, axis, mid * step, False), axis, step, lo, mid - 1)
        yield from strips(cut_at(rings, axis, mid * step, True), axis, step, mid, hi)

    def span(rings, axis, step):
        vals = [p[axis] for r in rings for p in r]
        return math.floor(min(vals) / step + 1e-9), max(math.floor(min(vals) / step + 1e-9), math.ceil(max(vals) / step - 1e-9) - 1)

    for gz, row in strips(rings, 1, lat_step, *span(rings, 1, lat_step)):
        clat = (gz + 0.5) * lat_step
        lon_step = world_pack.CELL_M / (world_pack.M_PER_DEG_LON * world_pack._cos(clat))
        for gx, cell in strips(row, 0, lon_step, *span(row, 0, lon_step)):
            if keep and not keep(gx, gz):
                continue
            clon = (gx + 0.5) * lon_step
            found = []
            for outline, holes in shapes_of(cell):
                local = [_neat(r, clat, clon) for r in [outline] + holes]
                if len(local[0]) >= 3 and abs(area_of(local[0])) >= SMALLEST_M2:
                    found.append((local[0], [h for h in local[1:] if len(h) >= 3 and abs(area_of(h)) >= SMALLEST_M2]))
            if found:
                yield gx, gz, found


def _neat(ring, clat, clon):
    out = []
    for lo, la in ring:
        p = list(world_pack.to_local(la, lo, clat, clon))
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 0.05:
            out.append(p)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 0.05:
        out.pop()
    return out


def in_water(x, z, zone):
    """Whether a point is in a zone of water and not on an island in it."""
    return (earth_stream._point_in_ring(x, z, zone["points"])
            and not any(earth_stream._point_in_ring(x, z, h) for h in zone.get("holes") or []))


# ---------------------------------------------------------------- the sea
def stage_sea(staging, pieces):
    """The sea, from its outlines [(outline, [island, ...]), ...] as (lat, lon), in the cells round the land that is
    staged already -> how many cells have some of it."""
    staging.finish()
    near = set()
    for gx, gz in staging.conn.execute("SELECT DISTINCT gx, gz FROM feat"):
        lat, lon = world_pack.cell_center(gx, gz)
        a, b = math.floor(lat / SEA_REACH_DEG), math.floor(lon / SEA_REACH_DEG)
        if (a, b, 0) not in near:
            near.add((a, b, 0))
            near.update((a + i, b + j) for i in (-1, 0, 1) for j in (-1, 0, 1))

    def keep(gx, gz):
        lat, lon = world_pack.cell_center(gx, gz)
        return (math.floor(lat / SEA_REACH_DEG), math.floor(lon / SEA_REACH_DEG)) in near

    for outer, holes in pieces:                                # (a piece has the same name in every state)
        name = zlib.crc32(repr([(round(la, 6), round(lo, 6)) for la, lo in outer]).encode())
        staging.add_water(SEA, outer, holes, keep=keep, part=f"{SEA}-{name:08x}")
    staging.finish()
    return staging.conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT gx, gz FROM feat WHERE kind = ? AND rank <= 0 "
                                "AND body LIKE '%\"area\":\"sea\"%')", (world_pack.KIND_ZONE,)).fetchone()[0]


# ---------------------------------------------------------------- how high the surface lies
class Levels:
    """The height of the water's surface, worked out from the ground of the cells that have water. Give it every
    such cell with its ground in metres above the sea (`add`); then `put_on` sets the heights on a cell's zones."""

    def __init__(self):
        self.lakes, self.flow = {}, {}                         # {lake: [height, ...]}, {(gx, gz): height}

    def add(self, gx, gz, zones, heights):
        n, half = len(heights) - 1, world_pack.CELL_M / 2
        step = world_pack.CELL_M / n
        for zone in zones:
            if zone["area"] == SEA:
                continue
            got = [heights[j][i] for j in range(n + 1) for i in range(n + 1)
                   if in_water(min(half - 0.5, max(0.5 - half, i * step - half)), min(half - 0.5, max(0.5 - half, j * step - half)), zone)]
            for x, z in zone["points"]:                        # (narrow water may have none of the ground's points in it)
                i, j = round((x + half) / step), round((z + half) / step)
                if len(got) < 12:
                    got.append(heights[max(0, min(n, j))][max(0, min(n, i))])
            got.sort()
            low = got[len(got) // 5]                           # low in what was found: the rest has some of the bank in it
            if zone.get("flows"):
                self.flow[(gx, gz)] = min(low, self.flow.get((gx, gz), low))
            else:
                self.lakes.setdefault(zone["area"], []).append(low)

    def finish(self):
        self.lakes = {k: sorted(v)[len(v) // 2] for k, v in self.lakes.items()}
        self.lakes[SEA] = 0.0

    def river_at(self, gx, gz, x, z):
        """The height of a river's surface at a point of a cell: the same whichever cell it is asked of."""
        lat, lon = world_pack.cell_center(gx, gz)
        east = world_pack.M_PER_DEG_LON * world_pack._cos(lat)
        lat, lon = lat - z / world_pack.M_PER_DEG_LAT, lon + x / east
        total = weight = 0.0
        reach = int(LEVEL_REACH_M // world_pack.CELL_M) + 1
        for rz in range(gz - reach, gz + reach + 1):
            mid = world_pack.cell_center(0, rz)
            lon_step = world_pack.CELL_M / (world_pack.M_PER_DEG_LON * world_pack._cos(mid[0]))
            here = math.floor(lon / lon_step)
            dz = (mid[0] - lat) * world_pack.M_PER_DEG_LAT
            for rx in range(here - reach, here + reach + 1):
                h = self.flow.get((rx, rz))
                if h is None:
                    continue
                w = 1.0 - math.hypot(((rx + 0.5) * lon_step - lon) * east, dz) / LEVEL_REACH_M
                if w > 0:
                    total += h * w * w
                    weight += w * w
        return total / weight if weight else None

    def put_on(self, gx, gz, zones, base):
        """The zones of a cell with their heights on them, measured from `base` as the cell's ground is."""
        out = []
        for zone in zones:
            if zone.get("kind") == "water" and "area" in zone:
                zone = dict(zone)
                area, flows = zone.pop("area"), zone.pop("flows", 0)
                if flows:
                    if self.river_at(gx, gz, 0.0, 0.0) is not None:
                        zone["levels"] = [[round(self.river_at(gx, gz, x, z) - base, 2) for x, z in ring]
                                          for ring in [zone["points"]] + (zone.get("holes") or [])]
                elif area in self.lakes:
                    zone["level"] = round(self.lakes[area] - base, 2)
            out.append(zone)
        return out


# ---------------------------------------------------------------- the lines of rivers
def off_the_water(waterways, zones, step=8.0):
    """The lines of rivers and streams with what runs through a mapped area of water taken out of them (the area is
    drawn there, at its own width). A line goes one step into the water, so that a stream meets its lake."""
    wet = [z for z in zones if z.get("kind") == "water"]
    if not wet:
        return waterways
    out = []
    for ww in waterways:
        pts = ww["points"]
        fine = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            n = max(1, math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
            fine += [[round(a[0] + (b[0] - a[0]) * k / n, 2), round(a[1] + (b[1] - a[1]) * k / n, 2)] for k in range(1, n + 1)]
        dry = [not any(in_water(x, z, w) for w in wet) for x, z in fine]
        if all(dry):
            out.append(ww)
            continue
        runs, i = [], 0
        while i < len(fine):
            if not dry[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(fine) and dry[j + 1]:
                j += 1
            if j > i:
                runs.append(fine[max(0, i - 1):j + 2])
            i = j + 1
        for n, run in enumerate(runs):
            out.append({**ww, "id": f"{ww['id']}~{n}" if n else ww["id"], "points": _straightened(run)})
    return out


def _straightened(run):
    """A line without the points that were only put in to look at it closely."""
    out = [run[0]]
    for i in range(1, len(run) - 1):
        (ax, az), (bx, bz), (cx, cz) = out[-1], run[i], run[i + 1]
        if abs((bx - ax) * (cz - az) - (bz - az) * (cx - ax)) > 0.15 * max(1.0, math.hypot(cx - ax, cz - az)):
            out.append(run[i])
    return out + [run[-1]]
