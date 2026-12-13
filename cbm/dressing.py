"""The dressing of a street: the small things that make a town look lived in.

A cell of the map has its roads, its buildings, its lamps and its trees. Between them it is bare: nothing at the
kerb, nothing outside a shop, nothing on a roof. This gives a cell those things: bollards and street-name signs at
its corners, bins, planters, benches, young trees in tubs, bicycle racks and parking meters along its pavements,
tables outside its shops, a letter box and bins at each house, benches and picnic tables in its parks, covers and
drains in its roads, and the plant that stands on a flat roof.

It is made in two places by the same function (`street_dressing`):
 * the Colab world-pack builder makes it for every cell of a pack (`world_pack.assemble_pack`), so a pack brings
   its dressing with it;
 * the manager makes it for a chunk that has none: one it fetched live, one of the made-up grid, one from a pack
   built before packs had dressing (`earth_stream.stream_chunk`).

The viewer draws all of a quarter of a cell's dressing as one shape, and only near the eye (`web/world.js`,
"The dressing of a street"), which is why a cell can be given a few hundred of these and a phone still keep up.

The rules, whoever places a thing:
 * Nothing stands on a carriageway. (A cover or a drain lies flat in one and is no obstacle: those alone do,
   in their own road and not where another road crosses it.)
 * A kerb thing stands on the pavement, between the kerb and `PAVEMENT_M` behind it, and only on a street that has
   a pavement (`PAVED`): not on a motorway, a trunk road, a service road, a bridge or in a tunnel.
 * A frontage thing stands behind the pavement, before the front of a building that is not a house.
 * Nothing is inside a building or in water, within `CLEAR_THING_M` of a lamp, a hydrant, a sign or a shelter,
   within `CLEAR_PLANT_M` of a tree, or within `CLEAR_OTHER_M` of another of these; and no two of a kind stand
   closer than the kind's `apart`.
 * A roof thing stands on a flat roof, all of it inside the roof's outline and away from its middle.
 * A cell is given at most `DRESSING_MOST` things on the ground and `DRESSING_ROOF_MOST` on its roofs. Where there
   would be more, the kinds that matter least (`rank`) are left out first.
"""
import math

DRESSING_VERSION = 2                # (1: half of a street's things were its drains and covers)
DRESSING_MOST = 360
DRESSING_ROOF_MOST = 140
PAVEMENT_M = 1.8                    # the pavement each side of a street (the viewer's ROAD_VERGE_M)
PAVED = ("primary", "secondary", "tertiary", "unclassified", "residential", "living_street")
NO_DRESSING_ROADS = ("motorway", "trunk", "motorway_link", "trunk_link")
CLEAR_THING_M = 1.2
CLEAR_PLANT_M = 0.9
CLEAR_OTHER_M = 0.9
STREET_PERIOD_M = 24.0              # the things along a street side come round again this often
COVER_STEP_M = 24.0                 # along a road: a drain at every other step, a cover at every fourth
FLAT_ROOF_MIN_M = 8.0               # a roof narrower than this is given nothing

# kind -> where it goes ("kerb", "front", "lot", "park", "road", "roof"); `edge`: metres from the kerb to its
# middle (kerb things); `wide` along the street by `deep` across it, as the viewer draws it; `apart`: the least
# distance between two of the kind; `rank`: what is left out last (0) to first when a cell has too many.
KINDS = {
    "street_sign":    {"where": "kerb", "edge": 0.45, "wide": 0.3, "deep": 0.3, "apart": 12.0, "rank": 0},
    "litter_bin":     {"where": "kerb", "edge": 0.55, "wide": 0.6, "deep": 0.6, "apart": 20.0, "rank": 1},
    "mailbox_post":   {"where": "lot",  "edge": 0.45, "wide": 0.4, "deep": 0.5, "apart": 6.0, "rank": 1},
    "bike_rack":      {"where": "kerb", "edge": 0.95, "wide": 2.2, "deep": 0.9, "apart": 30.0, "rank": 2},
    "tree_tub":       {"where": "kerb", "edge": 0.8, "wide": 0.9, "deep": 0.9, "apart": 11.0, "rank": 2},
    "kerb_bench":     {"where": "kerb", "edge": 0.75, "wide": 1.7, "deep": 0.6, "apart": 22.0, "rank": 2},
    "planter":        {"where": "kerb", "edge": 0.95, "wide": 1.5, "deep": 0.8, "apart": 14.0, "rank": 2},
    "cafe_set":       {"where": "front", "wide": 1.9, "deep": 1.2, "apart": 2.4, "rank": 2},
    "parking_meter":  {"where": "kerb", "edge": 0.4, "wide": 0.3, "deep": 0.3, "apart": 5.5, "rank": 3},
    "park_bench":     {"where": "park", "wide": 1.8, "deep": 0.7, "apart": 12.0, "rank": 3},
    "picnic_table":   {"where": "park", "wide": 1.9, "deep": 1.6, "apart": 14.0, "rank": 3},
    "bollard":        {"where": "kerb", "edge": 0.35, "wide": 0.3, "deep": 0.3, "apart": 1.2, "rank": 4},
    "news_box":       {"where": "kerb", "edge": 0.6, "wide": 0.6, "deep": 0.5, "apart": 45.0, "rank": 4},
    "sandwich_board": {"where": "front", "wide": 0.7, "deep": 0.6, "apart": 8.0, "rank": 4},
    "wheelie_bins":   {"where": "lot",  "wide": 1.3, "deep": 0.8, "apart": 6.0, "rank": 5},
    "park_bin":       {"where": "park", "wide": 0.6, "deep": 0.6, "apart": 25.0, "rank": 5},
    "drain":          {"where": "road", "wide": 0.6, "deep": 0.4, "apart": 20.0, "rank": 6},
    "manhole":        {"where": "road", "wide": 0.8, "deep": 0.8, "apart": 25.0, "rank": 6},
    "roof_ac":        {"where": "roof", "wide": 2.0, "deep": 1.3, "rank": 0},
    "roof_hatch":     {"where": "roof", "wide": 1.6, "deep": 1.6, "rank": 0},
    "roof_vent":      {"where": "roof", "wide": 0.7, "deep": 0.7, "rank": 1},
    "roof_dish":      {"where": "roof", "wide": 1.2, "deep": 1.2, "rank": 1},
    "roof_solar":     {"where": "roof", "wide": 3.4, "deep": 2.0, "rank": 1},
}
KIND_LIST = sorted(KINDS)           # a thing is sent as the place of its kind in this list
FLAT = tuple(k for k, r in KINDS.items() if r["where"] == "road")

# What stands along one side of a street, in each stretch of STREET_PERIOD_M: (metres into the stretch, kind, in
# how many stretches it comes: 1 = every one, 2 = every other...). By what the street has beside it there:
# shops and offices, houses, or nothing.
ALONG = {
    "shop": ((2.0, "planter", 1), (4.8, "kerb_bench", 2), (7.0, "parking_meter", 1), (12.5, "parking_meter", 1),
             (10.0, "bike_rack", 2), (14.6, "tree_tub", 2), (17.6, "litter_bin", 2), (20.6, "news_box", 3)),
    "home": ((6.0, "tree_tub", 3), (15.0, "litter_bin", 5), (19.5, "kerb_bench", 4)),
    "open": ((3.0, "tree_tub", 3), (9.0, "litter_bin", 4), (13.5, "kerb_bench", 3)),
}
SHOP_KINDS = ("retail", "commercial", "restaurant", "cafe", "supermarket", "shop", "kiosk", "hotel", "civic", "public")


def _hash(a, b, c=0):
    n = (int(a) * 73856093) ^ (int(b) * 19349663) ^ (int(c) * 83492791)
    n = (n ^ (n >> 13)) * 1274126177 & 0xFFFFFFFF
    return (n ^ (n >> 16)) & 0xFFFF


def _text_hash(text):
    n = 2166136261
    for ch in str(text):
        n = ((n ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return n


def _in_ring(x, z, pts):
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, zi = pts[i][0], pts[i][1]
        xj, zj = pts[j][0], pts[j][1]
        if (zi > z) != (zj > z) and x < (xj - xi) * (z - zi) / (zj - zi) + xi:
            inside = not inside
        j = i
    return inside


class _Roads:
    """The stretches of a cell's roads, kept by where they are, so that "what road is this near?" looks at the
    few stretches about the point and not at every stretch of the cell."""
    SQUARE_M = 24.0

    def __init__(self, roads):
        self.roads = roads
        self.squares = {}
        # a road that runs over or under the others, or is no street: nothing is put at where it "meets" another
        self.apart = [str(rd.get("highway") or "") in NO_DRESSING_ROADS or bool(rd.get("bridge") or rd.get("tunnel")) for rd in roads]
        for ri, rd in enumerate(roads):
            pts = rd.get("points") or []
            half = float(rd.get("width_m") or 9.0) * 0.5
            for k in range(len(pts) - 1):
                x0, z0, x1, z1 = pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]
                reach = half + 4.0
                for sx in range(int(math.floor((min(x0, x1) - reach) / self.SQUARE_M)), int(math.floor((max(x0, x1) + reach) / self.SQUARE_M)) + 1):
                    for sz in range(int(math.floor((min(z0, z1) - reach) / self.SQUARE_M)), int(math.floor((max(z0, z1) + reach) / self.SQUARE_M)) + 1):
                        self.squares.setdefault((sx, sz), []).append((ri, k, x0, z0, x1, z1, half))

    def about(self, x, z):
        return self.squares.get((int(math.floor(x / self.SQUARE_M)), int(math.floor(z / self.SQUARE_M))), ())

    @staticmethod
    def _to(x, z, x0, z0, x1, z1):
        dx, dz = x1 - x0, z1 - z0
        seg = dx * dx + dz * dz
        t = 0.0 if seg < 1e-9 else max(0.0, min(1.0, ((x - x0) * dx + (z - z0) * dz) / seg))
        return math.hypot(x - (x0 + dx * t), z - (z0 + dz * t)), t

    def on_carriageway(self, x, z, pad=0.0, but=None):
        """Whether a point is on a carriageway (or within `pad` of one), leaving the road `but` out."""
        for ri, _k, x0, z0, x1, z1, half in self.about(x, z):
            if ri != but and self._to(x, z, x0, z0, x1, z1)[0] < half + pad:
                return True
        return False

    def crossings(self, ri):
        """Where other roads cross road `ri` -> [(metres along it, half the width of the road that crosses)]"""
        pts = self.roads[ri].get("points") or []
        out, s = [], 0.0
        for k in range(len(pts) - 1):
            x0, z0, x1, z1 = pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]
            dx, dz = x1 - x0, z1 - z0
            ln = math.hypot(dx, dz)
            if ln < 0.5:
                continue
            seen = set()
            for sx in range(int(math.floor(min(x0, x1) / self.SQUARE_M)), int(math.floor(max(x0, x1) / self.SQUARE_M)) + 1):
                for sz in range(int(math.floor(min(z0, z1) / self.SQUARE_M)), int(math.floor(max(z0, z1) / self.SQUARE_M)) + 1):
                    for rj, m, a0, b0, a1, b1, half in self.squares.get((sx, sz), ()):
                        if rj == ri or (rj, m) in seen or self.apart[rj]:
                            continue
                        seen.add((rj, m))
                        ex, ez = a1 - a0, b1 - b0
                        den = dx * ez - dz * ex
                        if abs(den) < 1e-9:
                            continue
                        t = ((a0 - x0) * ez - (b0 - z0) * ex) / den
                        u = ((a0 - x0) * dz - (b0 - z0) * dx) / den
                        if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
                            out.append((s + t * ln, half))
            s += ln
        out.sort()
        kept = []
        for at, half in out:
            if not kept or at - kept[-1][0] > 6.0:
                kept.append((at, half))
        return kept

    def meets(self, ri, end_x, end_z):
        """Whether the end of road `ri` at this point is a junction: another road runs through it, or two others
        end there. (One other road that also ends there is the same street going on under another name.)"""
        ends = 0
        seen = set()
        for rj, k, x0, z0, x1, z1, _half in self.about(end_x, end_z):
            if rj == ri or rj in seen or self.apart[rj]:
                continue
            dist, t = self._to(end_x, end_z, x0, z0, x1, z1)
            if dist > 1.2:
                continue
            pts = self.roads[rj].get("points") or []
            at_its_end = (k == 0 and t < 0.02) or (k == len(pts) - 2 and t > 0.98)
            if not at_its_end:
                return True
            seen.add(rj)
            ends += 1
        return ends >= 2


class _Spots:
    """Where things already stand, kept by where they are: [(x, z, clear_m)] in each square."""
    SQUARE_M = 6.0

    def __init__(self):
        self.squares = {}

    def add(self, x, z, clear_m):
        self.squares.setdefault((int(math.floor(x / self.SQUARE_M)), int(math.floor(z / self.SQUARE_M))), []).append((x, z, clear_m))

    def too_near(self, x, z, own_m=0.0):
        sx, sz = int(math.floor(x / self.SQUARE_M)), int(math.floor(z / self.SQUARE_M))
        for ax in (sx - 1, sx, sx + 1):
            for az in (sz - 1, sz, sz + 1):
                for px, pz, clear in self.squares.get((ax, az), ()):
                    if math.hypot(x - px, z - pz) < clear + own_m:
                        return True
        return False


def _footprint(x, z, fx, fz, wide, deep):
    """The middle and the four corners of a thing `wide` along the street by `deep` across it, whose front faces
    (fx, fz)."""
    ax, az = -fz, fx
    hw, hd = wide / 2.0, deep / 2.0
    return [(x, z)] + [(x + ax * a * hw + fx * b * hd, z + az * a * hw + fz * b * hd) for a in (-1, 1) for b in (-1, 1)]


def _yaw(fx, fz):
    """The turn, in whole degrees, of a thing whose front faces (fx, fz): the viewer's `rotation.y`."""
    return int(round(math.degrees(math.atan2(fx, fz)))) % 360


def _along_road(pts):
    """-> [(metres from the start, x, z, ux, uz, length)] for each stretch of a road"""
    out, s = [], 0.0
    for k in range(len(pts) - 1):
        dx, dz = pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]
        ln = math.hypot(dx, dz)
        if ln < 0.5:
            continue
        out.append((s, pts[k][0], pts[k][1], dx / ln, dz / ln, ln))
        s += ln
    return out, s


def _at(stretches, s):
    """The point `s` metres along a road -> (x, z, ux, uz)"""
    for start, x, z, ux, uz, ln in stretches:
        if s <= start + ln:
            return x + ux * (s - start), z + uz * (s - start), ux, uz
    start, x, z, ux, uz, ln = stretches[-1]
    return x + ux * ln, z + uz * ln, ux, uz


def street_dressing(roads, buildings, zones=None, waterways=None, world_objects=None, flora=None, parked_cars=None,
                    crosswalks=None, seed=0, box=None, wet=None, most=DRESSING_MOST, roof_most=DRESSING_ROOF_MOST):
    """The dressing of one cell -> {"v", "kinds", "at": [[kind, x, z, yaw]], "roof": [[kind, x, z, yaw, building id]]}.

    `roads` are as the viewer is sent them (their widths those of their class: `earth_stream.with_uniform_roads`),
    `buildings` with their `arch`. `box` = (min x, min z, max x, max z) is the cell: nothing is put outside it
    (the cell next door puts its own there). `wet(x, z)` says where water is. A roof thing names its building: the
    stream gives it the height of that roof when the chunk is sent (`settle_dressing`)."""
    roads = [rd for rd in (roads or []) if len(rd.get("points") or []) >= 2]
    buildings = list(buildings or [])
    net = _Roads(roads)
    taken = _Spots()
    for o in (world_objects or []):
        taken.add(float(o.get("x") or 0.0), float(o.get("z") or 0.0), CLEAR_THING_M)
    for f in (flora or []):
        taken.add(float(f.get("x") or 0.0), float(f.get("z") or 0.0), CLEAR_PLANT_M)
    walks = [(float(c.get("x") or 0.0), float(c.get("z") or 0.0)) for c in (crosswalks or [])]
    parked = _Spots()
    for c in (parked_cars or []):
        parked.add(float(c.get("x") or 0.0), float(c.get("z") or 0.0), 4.5)
    blds = []                                                   # (cx, cz, half x, half z, building)
    by_square = {}
    for b in buildings:
        cx, cz = float(b.get("cx") or 0.0), float(b.get("cz") or 0.0)
        hx, hz = float(b.get("span_x") or 12.0) * 0.5, float(b.get("span_z") or 10.0) * 0.5
        blds.append((cx, cz, hx, hz, b))
        for sx in range(int(math.floor((cx - hx - 14.0) / 32.0)), int(math.floor((cx + hx + 14.0) / 32.0)) + 1):
            for sz in range(int(math.floor((cz - hz - 14.0) / 32.0)), int(math.floor((cz + hz + 14.0) / 32.0)) + 1):
                by_square.setdefault((sx, sz), []).append(len(blds) - 1)

    def near_buildings(x, z):
        return (blds[i] for i in by_square.get((int(math.floor(x / 32.0)), int(math.floor(z / 32.0))), ()))

    def in_building(x, z, pad=0.3):
        return any(abs(x - cx) <= hx + pad and abs(z - cz) <= hz + pad for cx, cz, hx, hz, _b in near_buildings(x, z))

    def beside(x, z, reach=12.0):
        """What the street has beside it at a point: "shop", "home" or "open"."""
        best, what = reach, "open"
        for cx, cz, hx, hz, b in near_buildings(x, z):
            d = math.hypot(max(0.0, abs(x - cx) - hx), max(0.0, abs(z - cz) - hz))
            if d < best:
                best, what = d, ("home" if b.get("is_house") else "shop")
        return what

    found = []                                                  # (rank, order, kind, x, z, yaw)
    last = {}                                                   # kind -> [(x, z)]

    def put(kind, x, z, fx, fz, order, own=None):
        rule = KINDS[kind]
        if box and not (box[0] <= x < box[2] and box[1] <= z < box[3]):
            return False
        pts = _footprint(x, z, fx, fz, rule["wide"], rule["deep"])
        flat = rule["where"] == "road"
        if not flat and any(net.on_carriageway(px, pz, 0.05) for px, pz in pts):
            return False
        if any(in_building(px, pz) for px, pz in pts):
            return False
        if wet and any(wet(px, pz) for px, pz in pts):
            return False
        if flat:
            if any(math.hypot(x - wx, z - wz) < 4.5 for wx, wz in walks) or net.on_carriageway(x, z, 1.0, but=own):
                return False
        elif taken.too_near(x, z, max(rule["wide"], rule["deep"]) * 0.5 - 0.3):
            return False
        if any(math.hypot(x - px, z - pz) < rule["apart"] for px, pz in last.get(kind, ())):
            return False
        if not flat:
            taken.add(x, z, CLEAR_OTHER_M + max(rule["wide"], rule["deep"]) * 0.5 - 0.3)
        last.setdefault(kind, []).append((x, z))
        found.append((rule["rank"], order, kind, round(x, 1), round(z, 1), _yaw(fx, fz)))
        return True

    order = 0
    # ---- along the streets, and at their corners
    for ri, rd in enumerate(roads):
        hw = str(rd.get("highway") or "residential")
        if hw in NO_DRESSING_ROADS or rd.get("bridge") or rd.get("tunnel"):
            continue
        pts = rd.get("points") or []
        stretches, total = _along_road(pts)
        if not stretches or total < 12.0:
            continue
        half = float(rd.get("width_m") or 9.0) * 0.5
        rid = _text_hash(rd.get("id") or ri) ^ (int(seed) * 2654435761 & 0xFFFFFFFF)
        paved = hw.replace("_link", "") in PAVED
        if paved:
            # a street-name sign and a pair of bollards where the street meets another: just past the corner, the
            # sign on the right of the way the street runs, the bollards across from it
            meets = [(s_j, other, (1, -1)) for s_j, other in net.crossings(ri)]
            if total >= 20.0 and net.meets(ri, pts[0][0], pts[0][1]):
                meets.append((0.0, half, (1,)))
            if total >= 20.0 and net.meets(ri, pts[-1][0], pts[-1][1]):
                meets.append((total, half, (-1,)))
            for s_j, other, ways in meets:
                for way in ways:
                    s_sign = s_j + way * (other + 3.2)
                    if not 1.0 <= s_sign <= total - 1.0:
                        continue
                    x, z, ux, uz = _at(stretches, s_sign)
                    nx, nz = -uz, ux
                    side = float(way)
                    if way > 0 or len(ways) == 1:
                        order += 1
                        put("street_sign", x + nx * side * (half + KINDS["street_sign"]["edge"]), z + nz * side * (half + KINDS["street_sign"]["edge"]), -nx * side, -nz * side, order)
                    for gap in (1.6, 2.9):
                        s_b = s_j + way * (other + gap)
                        if not 1.0 <= s_b <= total - 1.0:
                            continue
                        bx, bz, bux, buz = _at(stretches, s_b)
                        bnx, bnz = -buz, bux
                        kx, kz = bx - bnx * side * (half + KINDS["bollard"]["edge"]), bz - bnz * side * (half + KINDS["bollard"]["edge"])
                        if beside(kx, kz, 16.0) == "shop":
                            order += 1
                            put("bollard", kx, kz, bnx * side, bnz * side, order)
            # what stands along each side
            for side in (1.0, -1.0):
                phase = (_hash(rid, 7 if side > 0 else 11) % 1200) / 100.0
                period = 0
                start = phase - STREET_PERIOD_M
                while start < total:
                    for off, kind, share in ALONG["shop"] + ALONG["home"] + ALONG["open"]:
                        s = start + off
                        if s < 9.0 or s > total - 9.0:
                            continue                            # (the corners are kept for the sign and the crossing)
                        x, z, ux, uz = _at(stretches, s)
                        nx, nz = -uz, ux
                        kx, kz = x + nx * side * (half + KINDS[kind]["edge"]), z + nz * side * (half + KINDS[kind]["edge"])
                        what = beside(kx, kz)
                        if (off, kind, share) not in ALONG[what] or (period + _hash(rid, share, 3)) % share:
                            continue
                        if kind == "parking_meter" and not parked.too_near(x + nx * side * (half - 1.2), z + nz * side * (half - 1.2)):
                            continue                            # a meter stands where cars are parked
                        order += 1
                        put(kind, kx, kz, -nx * side, -nz * side, order)
                    start += STREET_PERIOD_M
                    period += 1
        # the covers and the drains in the road itself
        s = 14.0 + (_hash(rid, 5) % 900) / 100.0
        n = 0
        while s < total - 10.0:
            x, z, ux, uz = _at(stretches, s)
            nx, nz = -uz, ux
            order += 1
            if n % 4 == 1:
                off = half * (0.42 if (_hash(rid, n, 9) & 1) else -0.42)
                put("manhole", x + nx * off, z + nz * off, ux, uz, order, own=ri)
            elif n % 2 == 0:
                side = 1.0 if n % 4 else -1.0                  # (the gutter of one side, then of the other)
                put("drain", x + nx * side * (half - 0.32), z + nz * side * (half - 0.32), -nx * side, -nz * side, order, own=ri)
            s += COVER_STEP_M
            n += 1

    # ---- before the shops, and at the houses
    for bi, (cx, cz, hx, hz, b) in enumerate(blds):
        best = None
        for sx in (-1, 0, 1):
            for sz in (-1, 0, 1):
                for ri, _k, x0, z0, x1, z1, half in net.squares.get((int(math.floor(cx / net.SQUARE_M)) + sx * 1, int(math.floor(cz / net.SQUARE_M)) + sz * 1), ()):
                    rd = roads[ri]
                    if str(rd.get("highway") or "").replace("_link", "") not in PAVED or rd.get("bridge") or rd.get("tunnel"):
                        continue
                    dx, dz = x1 - x0, z1 - z0
                    seg = dx * dx + dz * dz
                    t = 0.0 if seg < 1e-9 else max(0.0, min(1.0, ((cx - x0) * dx + (cz - z0) * dz) / seg))
                    px, pz = x0 + dx * t, z0 + dz * t
                    d = math.hypot(cx - px, cz - pz)
                    if best is None or d < best[0]:
                        ln = math.sqrt(seg) or 1.0
                        best = (d, px, pz, half, dx / ln, dz / ln)
        if not best or best[0] < 1.0 or best[0] > 42.0:
            continue
        d, px, pz, half, ux, uz = best
        vx, vz = (px - cx) / d, (pz - cz) / d                   # from the building to its street
        reach = min(hx / abs(vx) if abs(vx) > 1e-6 else 1e9, hz / abs(vz) if abs(vz) > 1e-6 else 1e9)   # to its front
        front_half = abs(ux) * hx + abs(uz) * hz                # half its front, along the street
        bh = _text_hash(b.get("id") or bi) ^ int(seed)
        if b.get("is_house"):
            order += 1
            lot = (bh % 5 - 2) * 0.5
            put("mailbox_post", px - vx * (half + KINDS["mailbox_post"]["edge"]) + ux * lot, pz - vz * (half + KINDS["mailbox_post"]["edge"]) + uz * lot, vx, vz, order)
            if bh % 2 == 0:
                order += 1
                side = 1.0 if bh % 4 == 0 else -1.0
                put("wheelie_bins", cx + vx * (reach + 0.7) + ux * side * max(0.0, front_half - 1.0), cz + vz * (reach + 0.7) + uz * side * max(0.0, front_half - 1.0), vx, vz, order)
            continue
        room = d - reach - (half + PAVEMENT_M)                  # between the pavement and its front
        if room < 1.0:
            continue                                            # its front is at the pavement: no room before it
        height = float(b.get("height_m") or 10.0)
        shop = str(b.get("kind") or "") in SHOP_KINDS or (str(b.get("zone") or "") in ("business", "mixed", "commercial") and height < 22.0)
        if not shop:
            continue
        sets = 0 if (bh % 3 == 2 or room < 1.7) else (1 + (bh >> 3) % 3)
        slots = [o for o in (-4.4, -2.2, 2.2, 4.4, -6.6, 6.6) if abs(o) <= front_half - 1.0]
        for off in slots[:sets]:
            order += 1
            put("cafe_set", cx + vx * (reach + 1.0) + ux * off, cz + vz * (reach + 1.0) + uz * off, vx, vz, order)
        if sets == 0 or bh % 2:
            order += 1
            off = min(front_half - 0.6, 1.1) * (1.0 if bh % 4 < 2 else -1.0)
            put("sandwich_board", cx + vx * (reach + 0.6) + ux * off, cz + vz * (reach + 0.6) + uz * off, vx, vz, order)

    # ---- in the parks
    for zi, zn in enumerate(zones or []):
        pts = zn.get("points") or []
        if zn.get("kind") not in ("park", "grass") or len(pts) < 3:
            continue
        x0, z0 = min(p[0] for p in pts), min(p[1] for p in pts)
        x1, z1 = max(p[0] for p in pts), max(p[1] for p in pts)
        step, n = 13.0, 0
        gx = x0 + step * 0.5
        while gx < x1 and n < 18:
            gz = z0 + step * 0.5
            while gz < z1 and n < 18:
                h = _hash(int(gx * 3) + zi * 131, int(gz * 3), seed)
                x, z = gx + (h % 70) / 10.0 - 3.5, gz + ((h >> 4) % 70) / 10.0 - 3.5
                kind = ("park_bench", "picnic_table", "park_bench", "park_bin", "park_bench")[h % 5] if zn.get("kind") == "park" else (None, "park_bench", None, "park_bench", None)[h % 5]
                ang = (h >> 7) % 8 * (math.pi / 4.0)
                if kind and _in_ring(x, z, pts) and not net.on_carriageway(x, z, PAVEMENT_M + 1.0):
                    order += 1
                    if put(kind, x, z, math.sin(ang), math.cos(ang), order):
                        n += 1
                gz += step
            gx += step

    found.sort(key=lambda f: (f[0], f[1]))
    at = [[KIND_LIST.index(kind), x, z, yaw] for _rank, _order, kind, x, z, yaw in found[:max(0, int(most))]]

    # ---- on the flat roofs
    roof = []
    for bi, (cx, cz, hx, hz, b) in enumerate(blds):
        arch = b.get("arch") or {}
        height = float(b.get("height_m") or 10.0)
        fp = b.get("footprint") or []
        if (b.get("is_house") or b.get("roof_shape") in ("gable", "hip") or min(hx, hz) * 2.0 < FLAT_ROOF_MIN_M or len(fp) < 3
                or (arch.get("setback_tier") and height >= 24.0)):
            continue
        if box and not (box[0] <= cx < box[2] and box[1] <= cz < box[3]):
            continue
        bh = _text_hash(b.get("id") or bi) ^ int(seed)
        many = max(1, min(5, int((hx * hz * 4.0) // 110.0) + 1))
        spots = [(0.30, 0.28), (-0.30, 0.30), (0.32, -0.28), (0.0, 0.36), (0.0, -0.36), (-0.28, -0.30)]
        if arch.get("rooftop_water_tank"):
            spots = spots[:5]                                   # (the tank stands in that corner)
        placed = []
        for n in range(len(spots)):
            if len(placed) >= many:
                break
            fx_, fz_ = spots[(n + bh) % len(spots)]
            x, z = cx + fx_ * hx * 2.0, cz + fz_ * hz * 2.0
            kind = ("roof_ac", "roof_vent", "roof_hatch", "roof_ac", "roof_dish", "roof_solar", "roof_vent")[(bh >> (n + 2)) % 7]
            if kind == "roof_solar" and min(hx, hz) < 7.0:
                kind = "roof_vent"
            if kind == "roof_hatch" and any(k == "roof_hatch" for k, _x, _z in placed):
                kind = "roof_ac"
            rule = KINDS[kind]
            quarter = ((bh >> 5) + n) % 2
            fx, fz = (1.0, 0.0) if quarter else (0.0, 1.0)
            if not all(_in_ring(px, pz, fp) for px, pz in _footprint(x, z, fx, fz, rule["wide"] + 0.8, rule["deep"] + 0.8)):
                continue
            if any(math.hypot(x - px, z - pz) < 2.6 for _k, px, pz in placed):
                continue
            placed.append((kind, x, z))
            roof.append((rule["rank"], len(roof), [KIND_LIST.index(kind), round(x, 1), round(z, 1), _yaw(fx, fz), str(b.get("id") or "")]))
    roof.sort(key=lambda r: (r[0], r[1]))
    return {"v": DRESSING_VERSION, "kinds": KIND_LIST, "at": at, "roof": [r[2] for r in roof[:max(0, int(roof_most))]]}


def roof_top_m(building):
    """How far above the ground at its middle the top of a building's flat roof is, as the viewer draws it: its
    walls rise a little past its height where they are rounded off, and a cornice lies on top of that."""
    arch = building.get("arch") or {}
    return float(building.get("height_m") or 10.0) + (0.5 if arch.get("cornice") else 0.15)


def settle_dressing(dressing, roads, buildings, wet=None, taken_boxes=None):
    """A cell's dressing as the viewer is sent it. What a pack brought was placed by the pack's own roads and
    buildings; the chunk that is sent may differ (a road made the width of its class, a building taken away for
    one a builder put up, water). So each thing is looked at once more: one on a carriageway, in a building, in
    water or on a lot that is taken (`taken_boxes`: [(x, z, half x, half z)]) is left out. A roof thing is given
    the height of its roof ([kind, x, z, yaw, y]) or left out with its building."""
    if not isinstance(dressing, dict) or not isinstance(dressing.get("kinds"), list):
        return None
    kinds = [str(k) for k in dressing["kinds"]]
    net = _Roads([rd for rd in (roads or []) if len(rd.get("points") or []) >= 2])
    blds = [(float(b.get("cx") or 0.0), float(b.get("cz") or 0.0), float(b.get("span_x") or 12.0) * 0.5,
             float(b.get("span_z") or 10.0) * 0.5) for b in (buildings or [])]
    lots = list(taken_boxes or [])
    at = []
    for it in dressing.get("at") or []:
        try:
            k, x, z, yaw = int(it[0]), float(it[1]), float(it[2]), int(it[3])
            kind = kinds[k]
        except (TypeError, ValueError, IndexError):
            continue
        rule = KINDS.get(kind)
        if not rule or rule["where"] == "roof":
            continue
        if rule["where"] != "road" and net.on_carriageway(x, z, min(rule["wide"], rule["deep"]) * 0.5):
            continue
        if any(abs(x - bx) <= hx + 0.2 and abs(z - bz) <= hz + 0.2 for bx, bz, hx, hz in blds):
            continue
        if any(abs(x - bx) <= hx + 0.6 and abs(z - bz) <= hz + 0.6 for bx, bz, hx, hz in lots):
            continue
        if wet and wet(x, z):
            continue
        at.append([KIND_LIST.index(kind), round(x, 1), round(z, 1), yaw % 360])
    by_id = {str(b.get("id")): b for b in (buildings or []) if b.get("id")}
    roof = []
    for it in dressing.get("roof") or []:
        try:
            k, x, z, yaw, bid = int(it[0]), float(it[1]), float(it[2]), int(it[3]), str(it[4])
            kind = kinds[k]
        except (TypeError, ValueError, IndexError):
            continue
        b = by_id.get(bid)
        if not b or kind not in KINDS or KINDS[kind]["where"] != "roof":
            continue
        base = b.get("ground_y")
        if base is None:
            continue
        roof.append([KIND_LIST.index(kind), round(x, 1), round(z, 1), yaw % 360, round(float(base) + roof_top_m(b), 2)])
    return {"v": DRESSING_VERSION, "kinds": KIND_LIST, "at": at, "roof": roof}


def shifted(dressing, dx, dz):
    """A pack cell's dressing moved by (dx, dz) into the world's own metres."""
    if not isinstance(dressing, dict):
        return dressing
    out = dict(dressing)
    for key in ("at", "roof"):
        out[key] = [[it[0], round(float(it[1]) + dx, 1), round(float(it[2]) + dz, 1)] + list(it[3:])
                    for it in (dressing.get(key) or []) if isinstance(it, (list, tuple)) and len(it) >= 4]
    return out
