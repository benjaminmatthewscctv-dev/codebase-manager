"""US National Grid labels: one name for every square of the country.

The US National Grid is what FEMA and the fire services name a place by: "16S EE 379 432" is a square of 100 m, "16S EE"
the square of 100 km it lies in, and no other square in the country has that name. It is a UTM grid (metres east and
north in a zone six degrees wide) with letters for the large squares, so a label gives a place and a place gives a
label, with no list to look in. A world's own metres (`x`, `z` from its anchor) change with the anchor; these do not.

`label(lat, lon)` -> "16S EE 379 432"; `corner(label)` -> the (lat, lon) of its south-west corner;
`squares_in_box(...)` -> the squares of 100 m that lie in a box, for drawing them.
"""
import math
import re

A, F = 6378137.0, 1 / 298.257222101                              # NAD83 (GRS80), as the grid is laid out
K0 = 0.9996
_N = F / (2 - F)
_R = A / (1 + _N) * (1 + _N ** 2 / 4 + _N ** 4 / 64)              # the radius that makes the meridian come out right
_AL = (_N / 2 - 2 * _N ** 2 / 3 + 5 * _N ** 3 / 16, 13 * _N ** 2 / 48 - 3 * _N ** 3 / 5, 61 * _N ** 3 / 240)
_BE = (_N / 2 - 2 * _N ** 2 / 3 + 37 * _N ** 3 / 96, _N ** 2 / 48 + _N ** 3 / 15, 17 * _N ** 3 / 480)
_E = math.sqrt(F * (2 - F))
BANDS = "CDEFGHJKLMNPQRSTUVWX"                                   # eight degrees each, from 80 south
COLS = ("ABCDEFGH", "JKLMNPQR", "STUVWXYZ")                      # the letter east-west, by zone
ROWS = "ABCDEFGHJKLMNPQRSTUV"                                    # ... and north-south, every 2,000 km
SQUARE_M = 100.0
_LABEL = re.compile(r"^\s*(\d{1,2})\s*([C-HJ-NP-X])\s*([A-HJ-NP-Z])\s*([A-HJ-NP-V])\s*(\d*)\s*(\d*)\s*$", re.I)


def zone_of(lat, lon):
    return max(1, min(60, int((float(lon) + 180.0) // 6) + 1))


def to_utm(lat, lon, zone=None):
    """-> (zone, metres east, metres north), for the northern half of the Earth."""
    zone = zone or zone_of(lat, lon)
    phi = math.radians(float(lat))
    lam = math.radians(float(lon) - (zone * 6 - 183))
    t = math.sinh(math.atanh(math.sin(phi)) - _E * math.atanh(_E * math.sin(phi)))
    xi, eta = math.atan2(t, math.cos(lam)), math.asinh(math.sin(lam) / math.hypot(t, math.cos(lam)))
    e = eta + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, a in enumerate(_AL, 1))
    n = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, a in enumerate(_AL, 1))
    return zone, 500000.0 + K0 * _R * e, K0 * _R * n


def from_utm(zone, east, north):
    """-> (lat, lon)"""
    xi, eta = float(north) / (K0 * _R), (float(east) - 500000.0) / (K0 * _R)
    x = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(_BE, 1))
    y = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(_BE, 1))
    tau = math.sin(x) / math.hypot(math.sinh(y), math.cos(x))     # tan of the latitude on the sphere of the same angles
    phi = math.atan(tau)
    for _ in range(6):
        s = math.sin(phi)
        phi = math.asin(math.tanh(math.asinh(tau) + _E * math.atanh(_E * s)))
    return math.degrees(phi), zone * 6 - 183 + math.degrees(math.atan2(math.sinh(y), math.cos(x)))


def _name(zone, band, east, north, digits):
    col = COLS[(zone - 1) % 3][int(east // 100000) - 1]
    row = ROWS[(int(north // 100000) + (5 if zone % 2 == 0 else 0)) % 20]
    head = f"{zone}{band} {col}{row}"
    if not digits:
        return head
    step = 10 ** (5 - digits)
    return f"{head} {int(east % 100000) // step:0{digits}d} {int(north % 100000) // step:0{digits}d}"


def _band(lat):
    return BANDS[max(0, min(19, int((float(lat) + 80.0) // 8)))]


def label(lat, lon, digits=3):
    """The name of the square a place lies in. `digits`: 2 is a square of 1 km, 3 of 100 m, 4 of 10 m, 5 of 1 m."""
    zone, east, north = to_utm(lat, lon)
    return _name(zone, _band(lat), east, north, digits)


def tidy(text):
    """A label however it was typed ("16see379432") as `label` writes it, or "" when it is none."""
    m = _LABEL.match(str(text or ""))
    if not m:
        return ""
    e, n = m.group(5), m.group(6)
    if not n and len(e) % 2 == 0:
        e, n = e[:len(e) // 2], e[len(e) // 2:]
    if len(e) != len(n) or len(e) > 5 or not 1 <= int(m.group(1)) <= 60:
        return ""
    if m.group(3).upper() not in COLS[(int(m.group(1)) - 1) % 3]:
        return ""
    head = f"{int(m.group(1))}{m.group(2).upper()} {(m.group(3) + m.group(4)).upper()}"
    return f"{head} {e} {n}" if e else head


def corner(text):
    """-> (lat, lon, side in metres) of a square's south-west corner, or None when the label is none."""
    name = tidy(text)
    if not name:
        return None
    parts = name.split()
    zone, band, (col, row) = int(parts[0][:-1]), parts[0][-1], parts[1]
    digits = len(parts[2]) if len(parts) > 2 else 0
    step = 10 ** (5 - digits)
    east = (COLS[(zone - 1) % 3].index(col) + 1) * 100000.0 + (int(parts[2]) * step if digits else 0)
    north = ((ROWS.index(row) - (5 if zone % 2 == 0 else 0)) % 20) * 100000.0 + (int(parts[3]) * step if digits else 0)
    low = -80.0 + 8 * BANDS.index(band)
    if low < 0:
        return None                                              # (the southern half: not this country)
    floor_n = to_utm(low, zone * 6 - 183, zone)[2] - 100000.0      # the letters come round again every 2,000 km
    while north < floor_n:
        north += 2000000.0
    lat, lon = from_utm(zone, east, north)
    return lat, lon, float(step)


def squares_in_box(south, west, north, east, limit=400):
    """The squares of 100 m whose middle lies in a box -> [(label, middle (lat, lon), [four corners (lat, lon)])],
    the corners going round from the south-west. No more than `limit` of them."""
    out = []
    z0, z1 = zone_of(south, west), zone_of(south, east)
    for zone in range(z0, z1 + 1):
        pts = [to_utm(la, lo, zone) for la in (south, north) for lo in (west, east)]
        e0, e1 = min(p[1] for p in pts), max(p[1] for p in pts)
        n0, n1 = min(p[2] for p in pts), max(p[2] for p in pts)
        for i in range(int(e0 // SQUARE_M), int(e1 // SQUARE_M) + 1):
            for j in range(int(n0 // SQUARE_M), int(n1 // SQUARE_M) + 1):
                e, n = i * SQUARE_M, j * SQUARE_M
                la, lo = from_utm(zone, e + SQUARE_M / 2, n + SQUARE_M / 2)
                if not (south <= la < north and west <= lo < east) or zone_of(la, lo) != zone:
                    continue
                out.append((_name(zone, _band(la), e, n, 3), (la, lo),
                            [from_utm(zone, e + dx, n + dy) for dx, dy in ((0, 0), (SQUARE_M, 0), (SQUARE_M, SQUARE_M), (0, SQUARE_M))]))
                if len(out) >= limit:
                    return out
    return out
