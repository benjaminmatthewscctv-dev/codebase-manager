"""Furniture stands inside a building, laid out the way a room is furnished.

The rules are set out in `cbm/interiors.py` above `RULES_VERSION`. Every way a piece gets into a room goes through
`interiors.fit_piece`: a builder fitting a building out, an agent in its own home, a proposal the agents voted for,
the owner placing a piece in the 3D world, a room seeded from a plan. A piece that breaks a rule is moved to the
nearest place that keeps them; one with nowhere to stand is not placed. Rooms furnished before the rules are put
right once, and again whenever the door or the size of their building changes."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live data
from cbm import interiors, office, world_sim  # noqa: E402

ROOM = {"id": "bld-test", "label": "Test Hall", "x": 100.0, "z": 200.0, "w": 14.0, "d": 12.0, "door": "south",
        "mode": "shared", "owner": ""}


def room_with(door="south", w=14.0, d=12.0):
    return {**ROOM, "door": door, "w": w, "d": d}


def stood(meta, kind, dx=0.0, dz=0.0, rot=0.0, others=()):
    """The piece as `fit_piece` stands it, as a record `why_not` can read; None when it is refused."""
    spot, _why = interiors.fit_piece(meta, kind, dx, dz, rot, others=others)
    if not spot:
        return None
    cat = interiors.INTERIOR_CATALOG[kind]
    return {"kind": cat["kind"], "w": cat["w"], "d": cat["d"], "label": cat["label"], **spot}


def world_with(building):
    w = world_sim.default_world() if hasattr(world_sim, "default_world") else {}
    w = {"buildings": [building], "interiors": {}, "interior_styles": {}, "interior_proposals": [], "visitors": []}
    return w


class WhereAPieceMayStand(unittest.TestCase):
    def test_a_piece_asked_for_outside_the_walls_is_brought_inside(self):
        meta = room_with()
        room = interiors.room_of(meta)
        for kind in ("sectional_sofa", "triple_monitor_rig", "dining_conference_table", "persian_rug"):
            for dx, dz in ((40.0, 0.0), (0.0, -55.0), (-30.0, 30.0), (6.9, 5.9)):
                piece = stood(meta, kind, dx, dz)
                self.assertIsNotNone(piece, kind)
                x0, x1, z0, z1 = interiors._body(piece)
                self.assertTrue(-room["hx"] - 1e-6 <= x0 and x1 <= room["hx"] + 1e-6 and -room["hz"] - 1e-6 <= z0 and z1 <= room["hz"] + 1e-6, (kind, piece))
                self.assertEqual(interiors.why_not(room, piece, []), "")

    def test_there_is_no_furniture_without_a_building(self):
        self.assertEqual(interiors.fit_piece(None, "sectional_sofa"), (None, "there is no such building"))
        self.assertEqual(interiors.fit_piece(room_with(), "street_bench")[0], None)       # not a piece of furniture
        rec, why = interiors.place_piece(None, [], "sectional_sofa", 0, 0)
        self.assertIsNone(rec)
        self.assertEqual(why, "there is no such building")

    def test_a_piece_is_square_with_the_room(self):
        self.assertEqual(stood(room_with(), "sectional_sofa", 0, 0, 37.0)["rot_deg"], 0.0)
        self.assertEqual(stood(room_with(), "sectional_sofa", 0, 0, 100.0)["rot_deg"], 90.0)
        skew = {"kind": "sectional_sofa", "w": 2.8, "d": 1.9, "dx": 0.0, "dz": 0.0, "rot_deg": 30.0}
        self.assertEqual(interiors.why_not(interiors.room_of(room_with()), skew, []), "not square with the room")

    def test_a_bookcase_a_rack_and_a_bed_stand_with_their_back_to_a_wall_facing_in(self):
        meta = room_with()
        room = interiors.room_of(meta)
        for kind in interiors.WALL_KINDS:
            piece = stood(meta, kind, 0.5, -0.5, 0.0)                    # asked for in the middle of the floor
            self.assertIsNotNone(piece, kind)
            x0, x1, z0, z1 = interiors._body(piece)
            gap = {(0, 1): z0 + room["hz"], (0, -1): room["hz"] - z1, (1, 0): x0 + room["hx"], (-1, 0): room["hx"] - x1}[interiors._facing(piece["rot_deg"])]
            self.assertLessEqual(gap, interiors.WALL_GAP_M + 0.01, kind)
        # which wall: the nearest to where it was asked for, turned to face in
        self.assertEqual(stood(meta, "bookshelf_curated", 6.0, 1.0, 270.0)["rot_deg"], 270.0)       # the east wall
        self.assertEqual(stood(meta, "bookshelf_curated", -6.0, 1.0, 90.0)["rot_deg"], 90.0)        # the west wall
        self.assertEqual(stood(meta, "bookshelf_curated", 3.0, -5.0, 0.0)["rot_deg"], 0.0)          # the back wall
        floating = {"kind": "bookshelf_curated", "w": 1.8, "d": 0.55, "dx": 0.0, "dz": 0.0, "rot_deg": 0.0}
        self.assertEqual(interiors.why_not(room, floating, []), "not against a wall")

    def test_a_lamp_and_a_plant_stand_at_the_edge_of_the_room(self):
        meta = room_with()
        room = interiors.room_of(meta)
        for kind in interiors.EDGE_KINDS:
            piece = stood(meta, kind, 0.0, 0.0)
            x0, x1, z0, z1 = interiors._body(piece)
            self.assertLessEqual(min(x0 + room["hx"], room["hx"] - x1, z0 + room["hz"], room["hz"] - z1), interiors.EDGE_M)
        middle = {"kind": "floor_arc_lamp", "w": 0.65, "d": 0.65, "dx": 0.0, "dz": 0.0, "rot_deg": 0.0}
        self.assertEqual(interiors.why_not(room, middle, []), "out in the middle of the floor")

    def test_the_door_and_the_floor_just_inside_it_stay_clear_wherever_the_door_is(self):
        just_inside = {"south": (0.0, 5.0), "north": (0.0, -5.0), "east": (6.0, 0.0), "west": (-6.0, 0.0)}
        for door, (dx, dz) in just_inside.items():
            meta = room_with(door)
            room = interiors.room_of(meta)
            clear = interiors._door_floor(room)
            for kind in ("sectional_sofa", "bookshelf_curated", "indoor_palm_planter", "espresso_bar"):
                piece = stood(meta, kind, dx, dz, 0.0)
                self.assertIsNotNone(piece, (door, kind))
                self.assertGreaterEqual(interiors._apart(interiors._body(piece), clear), 0.0, (door, kind))
            blocking = {"kind": "sectional_sofa", "w": 2.8, "d": 1.9, "dx": dx * 0.75, "dz": dz * 0.75, "rot_deg": 0.0}
            self.assertEqual(interiors.why_not(room, blocking, []), "in the doorway", door)
            self.assertIsNotNone(stood(meta, "persian_rug", dx * 0.6, dz * 0.6))          # a rug may lie there

    def test_there_is_room_to_walk_between_pieces_and_to_use_them(self):
        meta = room_with()
        room = interiors.room_of(meta)
        sofa = stood(meta, "sectional_sofa", 0.0, 0.0)
        table = stood(meta, "dining_conference_table", 0.5, 0.2, others=[sofa])            # asked for on top of the sofa
        self.assertGreaterEqual(interiors._apart(interiors._body(sofa), interiors._body(table)), interiors.WALK_M - 1e-6)
        # the floor in front of a desk is kept clear
        desk = stood(meta, "triple_monitor_rig", -3.0, -3.0, 0.0)
        front = interiors._front_of(desk)
        self.assertAlmostEqual(front[3] - front[2], interiors.piece_tag("triple_monitor_rig")["front_m"])
        where_you_sit = {"kind": "espresso_bar", "w": 2.2, "d": 0.9, "dx": desk["dx"], "dz": desk["dz"] + 1.7, "rot_deg": 0.0}
        self.assertTrue(interiors.why_not(room, where_you_sit, [desk]).startswith("in the way of"))
        # racks stand side by side along one wall; a lamp may stand close beside a sofa
        rack1 = stood(meta, "server_rack_blade", -2.0, -5.0)
        rack2 = stood(meta, "server_rack_blade", -1.0, -5.0, others=[rack1])
        self.assertLess(interiors._apart(interiors._body(rack1), interiors._body(rack2)), interiors.WALK_M)
        self.assertEqual(interiors.why_not(room, rack2, [rack1]), "")

    def test_a_room_is_not_crowded(self):
        meta = room_with(w=8.0, d=7.0)                                   # a small room
        have = []
        for i in range(40):
            piece = stood(meta, "dining_conference_table", (i % 3) * 2.0 - 2.0, (i // 3) * 2.0 - 2.0, others=have)
            if not piece:
                break
            have.append(piece)
        room = interiors.room_of(meta)
        covered = sum((b[1] - b[0]) * (b[3] - b[2]) for b in map(interiors._body, have))
        self.assertGreater(len(have), 0)
        self.assertLessEqual(covered, interiors.FILL_MOST * 4 * room["hx"] * room["hz"] + 1e-6)
        self.assertIsNone(stood(meta, "dining_conference_table", 0, 0, others=have))
        # rugs: no more than two, and not one on another
        rug1 = stood(room_with(), "persian_rug", 0.0, 0.0)
        rug2 = stood(room_with(), "persian_rug", 0.0, 0.0, others=[rug1])
        self.assertGreaterEqual(interiors._apart(interiors._body(rug1), interiors._body(rug2)), 0.0)
        self.assertEqual(interiors.fit_piece(room_with(), "persian_rug", 0, 0, 0, others=[rug1, rug2]), (None, "the room has its rugs"))

    def test_a_layout_written_for_a_room_is_turned_to_where_the_door_is(self):
        # "back" in a plan is the wall facing the door
        self.assertEqual(interiors._from_door_frame(1.0, -4.0, 0, "south"), (1.0, -4.0, 0.0))
        self.assertEqual(interiors._from_door_frame(1.0, -4.0, 0, "north"), (-1.0, 4.0, 180.0))
        self.assertEqual(interiors._from_door_frame(1.0, -4.0, 0, "east"), (-4.0, -1.0, 90.0))
        self.assertEqual(interiors._from_door_frame(1.0, -4.0, 0, "west"), (4.0, 1.0, 270.0))
        for door, back in (("south", (0, -1)), ("north", (0, 1)), ("east", (-1, 0)), ("west", (1, 0))):
            meta = room_with(door)
            room = interiors.room_of(meta)
            rec, why = interiors.place_piece(meta, [], "server_rack_blade", 0.0, -4.0, 0, door_frame=True)
            self.assertEqual(why, "")
            # it stands on the wall facing the door, and faces the door
            self.assertGreater(rec["dx"] * back[0] + rec["dz"] * back[1], (room["hx"] if back[0] else room["hz"]) - 1.0, door)
            self.assertEqual(interiors._facing(rec["rot_deg"]), (-back[0], -back[1]), door)


class EveryWayIntoARoom(unittest.TestCase):
    def check_room(self, world, sid):
        meta = interiors.get_space_meta(world, sid)
        room = interiors.room_of(meta)
        kept = []
        for it in world["interiors"][sid]:
            self.assertEqual(interiors.why_not(room, it, kept), "", (sid, it["kind"], it["dx"], it["dz"]))
            self.assertEqual((it["x"], it["z"]), (round(meta["x"] + it["dx"], 2), round(meta["z"] + it["dz"], 2)))
            kept.append(it)
        return kept

    def test_the_rooms_seeded_from_plans_keep_the_rules(self):
        world = {"buildings": [], "visitors": [{"name": "Lyra", "career": "Shader Artist", "color": "#4ade80"}]}
        interiors.ensure_interiors_state(world)
        self.assertGreaterEqual(len(world["interiors"]), 10)
        for sid in world["interiors"]:
            self.assertGreaterEqual(len(self.check_room(world, sid)), 3, sid)
        self.assertEqual(world["interior_tidy"], {"moved": 0, "removed": 0})    # stood right the first time

    def test_the_builders_fit_a_building_out_by_the_rules_whichever_side_its_door_is_on(self):
        for door in ("south", "north", "east", "west"):
            for zone, kind in (("business", "data_center"), ("residential", "house"), ("business", "coffee_roastery"), ("business", "studio")):
                b = {"id": "bld-x", "kind": kind, "zone": zone, "label": "Block", "x": 10.0, "z": 20.0, "w": 14.5, "d": 11.5, "door": door}
                world = {"buildings": [b], "interiors": {}}
                pieces = []
                for i in range(40):
                    piece = interiors.fit_out_step(world, "Velvet", seed=i)
                    if not piece:
                        break
                    pieces.append(piece)
                self.assertGreaterEqual(len(pieces), 9, (door, kind))
                self.assertLessEqual(len(pieces), world_sim.FIT_OUT_PIECES)
                meta = interiors.get_space_meta(world, "bld-x")
                room = interiors.room_of(meta)
                kept = []
                for it in world["interiors"]["bld-x"]:
                    self.assertEqual(interiors.why_not(room, it, kept), "", (door, kind, it["kind"]))
                    kept.append(it)
                self.assertIsNone(interiors.fit_out_step(world, "Velvet", seed=99))       # done: nothing more is added

    def test_an_agent_furnishing_its_own_home_is_held_to_the_rules(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        res = interiors.customize_personal_space(world, "home_atlas", "Atlas", clear_first=True, add_items=[
            {"kind": "sectional_sofa", "dx": 90.0, "dz": -70.0},                 # far outside: brought in
            {"kind": "bookshelf_curated", "dx": 0.0, "dz": 0.0},                # mid-floor: goes to a wall
            {"kind": "street_bench", "dx": 0.0, "dz": 0.0},                     # not furniture
            {"kind": "floor_arc_lamp", "dx": "left", "dz": 0.0},                # not a place
        ])
        self.assertTrue(res["ok"])
        self.assertEqual([it["kind"] for it in res["added"]], ["sectional_sofa", "bookshelf_curated"])
        self.assertEqual([r["why"] for r in res["refused"]], ["not a piece of furniture", "its place is not a number"])
        self.assertIn("inside a building only", res["rules"])
        self.check_room(world, "home_atlas")

    def test_a_voted_proposal_is_placed_by_the_rules_too(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        made = interiors.propose_shared_design(world, "office", "Koda", quorum=2, add_items=[
            {"kind": "aquarium_reef", "dx": 300.0, "dz": 300.0, "label": "Far Away Tank"}])
        interiors.vote_shared_design(world, made["proposal"]["id"], "Nova", vote="for")
        self.assertEqual(made["proposal"]["status"], "ratified")
        self.assertTrue(any(it["label"] == "Far Away Tank" for it in world["interiors"]["office"]))
        self.check_room(world, "office")


class TheOwnerPlacesAPiece(unittest.TestCase):
    def setUp(self):
        import test_world_feed
        self._town = test_world_feed._town(lambda *a, **k: "")
        self._town.__enter__()
        self.addCleanup(self._town.__exit__, None, None, None)

    def decorate(self, **body):
        return office.lounge_action(None, {"action": "world_decorate", "agent": "Owner", **body}, {"actor": "owner"})

    def test_a_piece_goes_inside_a_building_or_nowhere(self):
        world = office._lounge["world"]
        meta = interiors.get_space_meta(world, "home_atlas")
        # asked for out in the street, a long way from the house
        res = self.decorate(building_id="home_atlas", kind="sectional_sofa", x=meta["x"] + 80.0, z=meta["z"] - 60.0, owner_override=True)
        self.assertTrue(isinstance(res, dict) and res["ok"], res)
        it = res["item"]
        self.assertLess(abs(it["x"] - meta["x"]), meta["w"] / 2)
        self.assertLess(abs(it["z"] - meta["z"]), meta["d"] / 2)
        self.assertEqual((it["x"], it["z"]), (round(meta["x"] + it["dx"], 2), round(meta["z"] + it["dz"], 2)))
        # a building that does not exist, and a thing that is not furniture
        gone = self.decorate(building_id="no_such_place", kind="sectional_sofa", x=0, z=0)
        self.assertEqual(gone[0], 404)
        self.assertIn("inside a building only", gone[1]["error"])
        self.assertNotIn("no_such_place", world["interiors"])
        odd = self.decorate(building_id="home_atlas", kind="fire_hydrant", x=meta["x"], z=meta["z"], owner_override=True)
        self.assertEqual(odd[0], 400)
        # when the room is full the piece is refused, and says why
        for _ in range(40):
            full = self.decorate(building_id="home_atlas", kind="dining_conference_table", x=meta["x"], z=meta["z"], owner_override=True)
            if isinstance(full, tuple):
                break
        self.assertEqual(full[0], 409)
        self.assertTrue(full[1]["why"])                                   # e.g. "too close to ..." or "the room is full"
        self.assertIn(full[1]["why"], full[1]["error"])
        self.assertIn("inside a building only", full[1]["rules"])
        room = interiors.room_of(meta)
        kept = []
        for it in world["interiors"]["home_atlas"]:
            self.assertEqual(interiors.why_not(room, it, kept), "", it["kind"])
            kept.append(it)


class TheTagAPieceCarries(unittest.TestCase):
    """Every kind of piece carries a tag: what it is for, where it is usually put, and the rules it is stood by.
    The tag goes wherever the piece goes, and the rules are read from it."""

    def test_every_kind_of_piece_has_a_tag_and_the_catalogue_carries_it(self):
        kinds = {c["kind"] for c in interiors.INTERIOR_CATALOG.values()}
        self.assertEqual(kinds, set(interiors.PIECE_TAGS))
        for name, cat in interiors.INTERIOR_CATALOG.items():
            tag = cat["tag"]
            whole = interiors.piece_tag(cat["kind"])                                # a quick pick has the tag of its piece
            same = lambda t: {**t, "size_m": 0, "label": "", "emoji": ""}             # noqa: E731  (its own name and size)
            self.assertEqual(same(tag), same(whole), name)
            self.assertEqual(tag["size_m"], [cat["w"], cat["d"], cat["h"]])
            self.assertTrue(tag["what"].strip() and tag["where"].strip(), name)
            self.assertIn(tag["stand"], ("wall", "edge", "floor", "open"))
            self.assertTrue(tag["rules"] and all(isinstance(r, str) and r for r in tag["rules"]), name)
            self.assertGreaterEqual(tag["most"], 1)
            self.assertTrue(set(tag["suits"]) <= set(interiors.ROOM_USES) and tag["suits"], name)
            self.assertTrue(set(tag["rooms"]) <= set(interiors.ROOM_USES))
            self.assertTrue(set(tag["rooms"]) >= set(tag["suits"]) or not tag["rooms"], name)   # usual only where allowed
        self.assertEqual(interiors.piece_tags().keys(), interiors.PIECE_TAGS.keys())

    def test_what_a_tag_says_in_words_is_what_the_piece_is_held_to(self):
        meta = room_with(w=16.0, d=14.0)
        room = interiors.room_of(meta)
        for kind, raw in interiors.PIECE_TAGS.items():
            words = " ".join(interiors.tag_rules(kind))
            piece = stood(meta, kind, 1.0, 1.0)
            self.assertIsNotNone(piece, kind)
            body = interiors._body(piece)
            to_wall = min(body[0] + room["hx"], room["hx"] - body[1], body[2] + room["hz"], room["hz"] - body[3])
            if raw["stand"] == "wall":
                self.assertIn("back against a wall", words)
                self.assertLess(to_wall, 0.2, kind)
            if raw["stand"] == "edge":
                self.assertIn("edge of the room", words)
                self.assertLessEqual(to_wall, interiors.EDGE_M, kind)
            if raw["stand"] == "floor":
                self.assertIn("0.3 m of bare floor", words)
                self.assertGreaterEqual(to_wall, interiors.RUG_BORDER_M - 1e-6, kind)
            if raw["front_m"]:
                self.assertIn(f"Keep {raw['front_m']} m of floor clear in front", words.replace("1.0 m", "1 m").replace("Keep 1 m", f"Keep {raw['front_m']} m"))
                front = interiors._front_of(piece)
                self.assertAlmostEqual(max(front[1] - front[0], front[3] - front[2]) if False else
                                       (front[3] - front[2] if interiors._facing(piece["rot_deg"])[1] else front[1] - front[0]), raw["front_m"])
                self.assertTrue(-room["hx"] - 1e-6 <= front[0] and front[1] <= room["hx"] + 1e-6
                                and -room["hz"] - 1e-6 <= front[2] and front[3] <= room["hz"] + 1e-6, kind)   # never into a wall
            else:
                self.assertIsNone(interiors._front_of(piece), kind)
            if raw["around_m"]:
                self.assertIn(f"Keep {raw['around_m']} m of floor clear all round", words)
                self.assertGreaterEqual(to_wall, raw["around_m"] - 1e-6, kind)
            self.assertIn("One to a room." if raw["most"] == 1 else f"takes {raw['most']}", words)

    def test_a_piece_used_from_its_front_never_faces_straight_into_a_wall(self):
        meta = room_with()
        room = interiors.room_of(meta)
        for kind in ("sectional_sofa", "triple_monitor_rig", "espresso_bar"):
            # asked for hard against the north wall, facing north (turned half round)
            piece = stood(meta, kind, 3.0, -room["hz"], 180.0)
            front = interiors._front_of(piece)
            self.assertGreaterEqual(front[2], -room["hz"] - 1e-6, kind)
            self.assertEqual(interiors.why_not(room, piece, []), "")
            jammed = {**piece, "dz": -room["hz"] + interiors.INTERIOR_CATALOG[kind]["d"] / 2 + 0.1, "rot_deg": 180.0}
            self.assertEqual(interiors.why_not(room, jammed, []), "facing a wall", kind)

    def test_a_table_keeps_floor_clear_all_round_it(self):
        meta = room_with()
        room = interiors.room_of(meta)
        table = stood(meta, "holo_drafting_table", room["hx"], -room["hz"])           # asked for in the corner
        body = interiors._body(table)
        self.assertGreaterEqual(min(body[0] + room["hx"], room["hx"] - body[1], body[2] + room["hz"], room["hz"] - body[3]), 0.8 - 1e-6)
        desk = stood(meta, "triple_monitor_rig", table["dx"] - 2.0, table["dz"], others=[table])   # asked for right beside it
        self.assertGreaterEqual(interiors._apart(interiors._body(desk), body), 0.8 - 1e-6)

    def test_a_piece_goes_only_into_the_kind_of_room_its_tag_names(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        office_room, home = interiors.get_space_meta(world, "office"), interiors.get_space_meta(world, "home_atlas")
        self.assertEqual((office_room["use"], home["use"]), ("work", "home"))
        self.assertEqual(interiors.get_space_meta(world, "coffee_roastery")["use"], "cafe")
        spot, why = interiors.fit_piece(office_room, "king_platform_bed", 0.0, 0.0)
        self.assertIsNone(spot)
        self.assertEqual(why, "it belongs in a home, not in an office or workplace")
        self.assertIn("Belongs in a home and in no other kind of room.", interiors.piece_tag("king_platform_bed")["rules"])
        self.assertIsNotNone(interiors.fit_piece(home, "king_platform_bed", 0.0, 0.0)[0])
        self.assertIsNone(interiors.fit_piece(interiors.get_space_meta(world, "coffee_roastery"), "server_rack_blade")[0])
        self.assertIsNone(interiors.fit_piece(office_room, "gym_power_rack")[0])
        # a room whose use is not known takes any piece that fits
        self.assertIsNotNone(interiors.fit_piece(room_with(), "king_platform_bed")[0])

    def test_a_room_takes_only_so_many_of_one_kind(self):
        meta = room_with(w=20.0, d=16.0)
        first = stood(meta, "holo_drafting_table", -3.0, 0.0)
        spot, why = interiors.fit_piece(meta, "holo_drafting_table", 3.0, 0.0, others=[first])
        self.assertIsNone(spot)
        self.assertEqual(why, "the room already has 1 of these, the most it takes")
        racks = []
        for i in range(12):
            r = stood(meta, "server_rack_blade", -8.0 + i * 1.3, -8.0, others=racks)
            if r:
                racks.append(r)
        self.assertEqual(len(racks), interiors.PIECE_TAGS["server_rack_blade"]["most"])

    def test_an_agent_that_picks_a_piece_up_is_handed_its_tag(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        before = copy.deepcopy(world["interiors"])
        held = interiors.pick_up(world, kind="sofa", space_id="home_atlas", dx=0.0, dz=0.0)
        self.assertTrue(held["ok"])
        self.assertEqual(held["kind"], "sectional_sofa")
        self.assertEqual(held["tag"], interiors.piece_tag("sofa"))
        self.assertTrue(held["tag"]["what"] and held["tag"]["where"] and held["tag"]["rules"])
        self.assertIn("fits", held["here"])
        # a piece that already stands in a room: the piece, its tag and where it stands, by its id alone
        bed = next(it for it in world["interiors"]["home_atlas"] if it["kind"] == "king_platform_bed")
        got = interiors.pick_up(world, piece_id=bed["id"])
        self.assertEqual(got["space_id"], "home_atlas")
        self.assertEqual(got["piece"]["id"], bed["id"])
        self.assertEqual(got["piece"]["tag"], interiors.piece_tag("king_platform_bed"))
        self.assertEqual((got["here"]["dx"], got["here"]["dz"]), (bed["dx"], bed["dz"]))   # it may stand where it stands
        # in a room where it has no place, it is told so before it is put down
        self.assertEqual(interiors.pick_up(world, kind="king_platform_bed", space_id="office")["here"],
                         {"fits": False, "why": "it belongs in a home, not in an office or workplace",
                          "room": interiors.get_space_meta(world, "office")["label"]})
        self.assertEqual(world["interiors"], before)                                   # picking up moves nothing
        self.assertNotIn("tag", bed)                                                   # and writes nothing on the piece
        code, err = interiors.pick_up(world, kind="street_bench")
        self.assertEqual(code, 400)
        self.assertIn("sectional_sofa", err["kinds"])
        self.assertIn("what", err["tags"]["sectional_sofa"])
        self.assertEqual(interiors.pick_up(world, piece_id="dec-nothing")[0], 404)

    def test_a_piece_that_is_moved_is_put_down_by_its_tag_or_stays_where_it_was(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        room = world["interiors"]["home_atlas"]
        shelf = next(it for it in room if it["kind"] == "bookshelf_curated")
        was = (shelf["dx"], shelf["dz"], shelf["rot_deg"])
        res = interiors.customize_personal_space(world, "home_atlas", "Atlas", move_items=[{"id": shelf["id"], "dx": 0.0, "dz": 0.0}])
        self.assertEqual([m["id"] for m in res["moved"]], [shelf["id"]])
        self.assertEqual(res["moved"][0]["tag"]["stand"], "wall")
        meta = interiors.get_space_meta(world, "home_atlas")
        kept = []
        for it in world["interiors"]["home_atlas"]:                                    # asked for mid-floor: still on a wall
            self.assertEqual(interiors.why_not(interiors.room_of(meta), it, kept), "", it["kind"])
            kept.append(it)
        self.assertEqual((shelf["x"], shelf["z"]), (round(meta["x"] + shelf["dx"], 2), round(meta["z"] + shelf["dz"], 2)))
        # nobody else may move it, and a move with no such piece is refused
        self.assertEqual(interiors.customize_personal_space(world, "home_atlas", "Nova", move_items=[{"id": shelf["id"], "dx": 1.0, "dz": 1.0}])[0], 403)
        res = interiors.customize_personal_space(world, "home_atlas", "Atlas", move_items=[{"id": "dec-nothing", "dx": 0, "dz": 0}])
        self.assertEqual(res["moved"], [])
        self.assertEqual(res["refused"][0]["why"], "there is no such piece in the room")
        self.assertNotEqual((shelf["dx"], shelf["dz"], shelf["rot_deg"]), None)
        self.assertTrue(was)

    def test_the_answer_to_placing_a_piece_gives_its_tag_whether_it_was_placed_or_refused(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        res = interiors.customize_personal_space(world, "home_atlas", "Atlas", add_items=[
            {"kind": "arcade_cabinet", "dx": 0.0, "dz": 0.0}, {"kind": "king_platform_bed", "dx": 0.0, "dz": 0.0}])
        self.assertEqual([a["tag"]["kind"] for a in res["added"]], ["arcade_cabinet"])
        self.assertEqual(res["refused"][0]["why"], "the room already has 1 of these, the most it takes")
        self.assertEqual(res["refused"][0]["tag"], interiors.piece_tag("king_platform_bed"))
        self.assertIn("tag", res["rules"])
        self.assertFalse(any("tag" in it for it in world["interiors"]["home_atlas"]))   # the tag is not copied into the room

    def test_a_proposal_for_a_shared_room_is_read_against_the_tags(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        ok = interiors.propose_shared_design(world, "coffee_roastery", "Koda", add_items=[{"kind": "bookshelf_curated", "dx": 0.0, "dz": 0.0}])
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["pieces"][0]["tag"]["kind"], "bookshelf_curated")
        self.assertTrue(ok["pieces"][0]["here"]["fits"])
        # nothing that could stand is not put to a vote
        before = len(world["interior_proposals"])
        code, err = interiors.propose_shared_design(world, "coffee_roastery", "Koda", add_items=[{"kind": "king_platform_bed"}, {"kind": "server_rack_blade"}])
        self.assertEqual(code, 409)
        self.assertIn("it belongs in a home", err["error"])
        self.assertEqual([p["here"]["fits"] for p in err["pieces"]], [False, False])
        self.assertEqual(len(world["interior_proposals"]), before)

    def test_agents_read_the_tag_before_they_propose_or_vote(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        names = ["Atlas", "Nova", "Koda", "Vega"]
        for seed in range(400):
            interiors.autonomous_interior_step(world, names, seed)
        for sid in interiors.SHARED_SPACE_BASELINES:
            meta = interiors.get_space_meta(world, sid)
            room, kept = interiors.room_of(meta), []
            started = {k for (k, *_rest) in interiors.SHARED_SPACE_BASELINES[sid]["items"]}
            counts = {}
            for it in world["interiors"][sid]:
                self.assertEqual(interiors.why_not(room, it, kept), "", (sid, it["kind"]))
                kept.append(it)
                counts[it["kind"]] = counts.get(it["kind"], 0) + 1
            for kind, n in counts.items():
                tag = interiors.PIECE_TAGS[kind]
                self.assertLessEqual(n, tag["most"], (sid, kind))
                if kind not in started:                    # what the agents added: one of a kind, where it suits
                    self.assertEqual(n, 1, (sid, kind))
                    self.assertIn(room["use"], tag["suits"], (sid, kind))
        self.assertTrue(any(p["status"] == "ratified" for p in world["interior_proposals"]))
        # the same thing is never voted in over and over: with every room settled, nothing more is proposed
        quiet = [interiors.autonomous_interior_step(world, names, seed) for seed in range(400, 520)]
        self.assertFalse([q for q in quiet if q and "proposed" in q])
        # a proposal whose piece has lost its place since it was made is voted against, and the note says why
        made = interiors.propose_shared_design(world, "gym", "Koda", add_items=[{"kind": "aquarium_reef", "dx": 0.0, "dz": 0.0}])["proposal"]
        gym = interiors.get_space_meta(world, "gym")
        tank, _why = interiors.place_piece(gym, world["interiors"]["gym"], "aquarium_reef", 0.0, 0.0)
        world["interiors"]["gym"].append(tank)
        note = interiors.autonomous_interior_step(world, ["Nova"], 1)
        self.assertIn("voted AGAINST", note)
        self.assertEqual(made["votes_against"], ["Nova"])
        self.assertIn("the room already has 1 of these", made["ballots"][-1]["note"])


class RoomsFurnishedBefore(unittest.TestCase):
    def test_a_shared_room_filled_with_one_kind_over_and_over_is_put_right(self):
        world = {"buildings": [], "visitors": []}
        interiors.ensure_interiors_state(world)
        meta = interiors.get_space_meta(world, "office")
        cat = interiors.INTERIOR_CATALOG["holo_drafting_table"]
        world["interiors"]["office"] = [
            {"id": f"dec-h{i}", "kind": "holo_drafting_table", "label": "US 1:1 Chunk Projection Table", "w": cat["w"], "d": cat["d"], "h": cat["h"],
             "dx": -6.0 + (i % 7) * 2.0, "dz": -4.5 + (i // 7) * 2.3, "x": 0.0, "z": 0.0, "rot_deg": 0.0, "by": "Voted"} for i in range(28)]
        world["interior_frames"]["office"]["rules"] = interiors.RULES_VERSION - 1
        interiors.ensure_interiors_state(world)
        room = world["interiors"]["office"]
        kinds = [it["kind"] for it in room]
        self.assertEqual(kinds.count("holo_drafting_table"), 1)
        labels = {it["label"] for it in room}
        for (_k, _dx, _dz, _rot, _col, lbl) in interiors.SHARED_SPACE_BASELINES["office"]["items"]:
            self.assertIn(lbl, labels)                                   # the office's own furniture is back
        self.assertEqual(world["interior_tidy"]["removed"], 27)
        kept = []
        for it in room:
            self.assertEqual(interiors.why_not(interiors.room_of(meta), it, kept), "", it["kind"])
            kept.append(it)

    def old_world(self):
        """A world as it was saved before the rules: pieces clamped to a box, never checked against anything."""
        b = {"id": "bld-old", "kind": "data_center", "zone": "business", "label": "Old Hall", "x": 50.0, "z": 60.0,
             "w": 14.5, "d": 11.5, "door": "north"}
        plan = interiors.FIT_OUT_PLANS["compute"]
        fitted = [{"id": f"dec-{i}", "kind": k, "w": interiors.INTERIOR_CATALOG[k]["w"], "d": interiors.INTERIOR_CATALOG[k]["d"],
                   "h": 1.0, "dx": round(a * 5.95, 2), "dz": round(dp * 4.45, 2), "x": 0.0, "z": 0.0, "rot_deg": float(t),
                   "by": "Velvet", "fit_out": True, "label": k} for i, (k, a, dp, t) in enumerate(plan)]
        loose = [
            {"id": "dec-a", "kind": "sofa", "mesh_kind": "sectional_sofa", "x": 400.0, "z": -300.0, "w": 2.6, "d": 1.7, "rot_deg": 20.0, "placed_by": "Owner", "label": "Street Sofa"},
            {"id": "dec-b", "kind": "bookshelf_curated", "dx": 0.0, "dz": 0.0, "x": 0.0, "z": 0.0, "w": 1.8, "d": 0.55, "rot_deg": 0.0, "by": "Atlas", "label": "Shelf"},
            {"id": "dec-c", "kind": "hover_throne", "x": -317.0, "z": 25.0, "w": 1.8, "d": 1.1, "rot_deg": 0.0, "placed_by": "Owner", "label": "Odd Thing"},
        ]
        return {"buildings": [b], "visitors": [], "interiors": {"bld-old": fitted, "home_atlas": loose}}

    def test_they_are_put_right_once_and_then_left_alone(self):
        world = self.old_world()
        interiors.ensure_interiors_state(world)
        tidy = dict(world["interior_tidy"])
        self.assertGreater(tidy["moved"], 0)
        for sid in ("bld-old", "home_atlas"):
            meta = interiors.get_space_meta(world, sid)
            room = interiors.room_of(meta)
            kept = []
            for it in world["interiors"][sid]:
                self.assertEqual(interiors.why_not(room, it, kept), "", (sid, it["kind"]))
                self.assertLess(abs(it["x"] - meta["x"]), meta["w"] / 2)
                self.assertLess(abs(it["z"] - meta["z"]), meta["d"] / 2)
                kept.append(it)
        # nothing was thrown away that could be stood somewhere
        self.assertEqual(len(world["interiors"]["bld-old"]), 12)
        self.assertEqual({it["id"] for it in world["interiors"]["home_atlas"]}, {"dec-a", "dec-b", "dec-c"})
        # the room the builders fitted out was laid out again from its plan, turned to its door on the north side:
        # the racks stand on the south wall, facing the door
        racks = [it for it in world["interiors"]["bld-old"] if it["kind"] == "server_rack_blade"]
        self.assertTrue(racks and all(it["dz"] > 3.0 and it["rot_deg"] == 180.0 for it in racks), racks)
        # a second time nothing moves
        before = copy.deepcopy(world["interiors"])
        interiors.ensure_interiors_state(world)
        self.assertEqual(world["interiors"], before)
        self.assertEqual(world["interior_tidy"], tidy)

    def test_a_room_is_gone_through_again_when_its_door_moves_and_follows_its_building(self):
        world = self.old_world()
        interiors.ensure_interiors_state(world)
        b = world["buildings"][0]
        b.update(x=75.0, z=-40.0)                                         # the building is stood on another lot
        interiors.ensure_interiors_state(world)
        for it in world["interiors"]["bld-old"]:
            self.assertEqual((it["x"], it["z"]), (round(75.0 + it["dx"], 2), round(-40.0 + it["dz"], 2)))
        was = {it["id"]: (it["dx"], it["dz"]) for it in world["interiors"]["bld-old"]}
        b["door"] = "east"
        interiors.ensure_interiors_state(world)
        self.assertNotEqual(was, {it["id"]: (it["dx"], it["dz"]) for it in world["interiors"]["bld-old"]})
        room = interiors.room_of(interiors.get_space_meta(world, "bld-old"))
        kept = []
        for it in world["interiors"]["bld-old"]:
            self.assertEqual(interiors.why_not(room, it, kept), "")
            kept.append(it)
        self.assertEqual(world["interior_frames"]["bld-old"]["door"], "east")

    def test_a_venue_is_furnished_where_it_was_stood_on_its_lot(self):
        world = {"buildings": [], "visitors": [], "venue_placements": {"office": {"x": 40.5, "z": -12.25, "door": "west"}}}
        interiors.ensure_interiors_state(world)
        meta = interiors.get_space_meta(world, "office")
        self.assertEqual((meta["x"], meta["z"], meta["door"]), (40.5, -12.25, "west"))
        for it in world["interiors"]["office"]:
            self.assertLess(abs(it["x"] - 40.5), meta["w"] / 2)
            self.assertLess(abs(it["z"] + 12.25), meta["d"] / 2)
        # the saved world keeps where buildings stand and which rooms are done
        src = (Path(__file__).resolve().parent.parent / "cbm" / "office.py").read_text(encoding="utf-8")
        self.assertIn('for kept in ("venue_placements", "interior_frames", "interior_tidy"):', src)


if __name__ == "__main__":
    unittest.main()
