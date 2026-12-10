# -*- coding: utf-8 -*-
import os
import json
import trimesh

SPAICE_DRIVE = "/content/drive/MyDrive/SpAIce"
LIB_OUT = f"{SPAICE_DRIVE}/world_assets/asset_library"
os.makedirs(LIB_OUT, exist_ok=True)

def make_prototype(asset_id, category, mesh, color_rgba, slots):
    mesh.visual.vertex_colors = color_rgba
    out_path = f"{LIB_OUT}/{asset_id}.glb"
    mesh.export(out_path)
    return {
        "asset_id": asset_id,
        "category": category,
        "glb_file": f"{asset_id}.glb",
        "poly_count": int(len(mesh.faces)),
        "bounds_m": [round(x, 2) for x in mesh.extents.tolist()],
        "customizable_slots": slots
    }

trunk = trimesh.creation.cylinder(radius=0.25, height=3.0, sections=8)
trunk.apply_translation([0, 1.5, 0])
canopy_d = trimesh.creation.icosphere(subdivisions=2, radius=2.2)
canopy_d.apply_translation([0, 4.2, 0])
canopy_e = trimesh.creation.cone(radius=1.8, height=4.8, sections=10)
canopy_e.apply_translation([0, 4.6, 0])

lamp_pole = trimesh.creation.cylinder(radius=0.08, height=5.0, sections=8)
lamp_pole.apply_translation([0, 2.5, 0])
hydrant = trimesh.creation.cylinder(radius=0.18, height=0.85, sections=10)
hydrant.apply_translation([0, 0.425, 0])
bench = trimesh.creation.box(extents=[1.8, 0.5, 0.6])
bench.apply_translation([0, 0.25, 0])

coupe = trimesh.creation.box(extents=[1.9, 1.35, 4.5])
coupe.apply_translation([0, 0.675, 0])
pickup = trimesh.creation.box(extents=[2.05, 1.75, 5.4])
pickup.apply_translation([0, 0.875, 0])
storefront = trimesh.creation.box(extents=[8.0, 4.2, 6.0])
storefront.apply_translation([0, 2.1, 0])
agent_hub = trimesh.creation.box(extents=[10.0, 5.0, 10.0])
agent_hub.apply_translation([0, 2.5, 0])

catalog = [
    make_prototype("tree_deciduous_01", "foliage", trimesh.util.concatenate([trunk, canopy_d]), [46, 111, 64, 255], ["canopy_tint", "scale"]),
    make_prototype("tree_evergreen_01", "foliage", trimesh.util.concatenate([trunk, canopy_e]), [28, 82, 48, 255], ["pine_tint", "scale"]),
    make_prototype("prop_street_lamp_01", "street_prop", lamp_pole, [70, 75, 80, 255], ["emissive_color", "pole_metal"]),
    make_prototype("prop_fire_hydrant_01", "street_prop", hydrant, [205, 38, 38, 255], ["paint_color"]),
    make_prototype("prop_bench_01", "street_prop", bench, [139, 90, 43, 255], ["wood_stain", "frame_metal"]),
    make_prototype("veh_muscle_coupe_01", "vehicle", coupe, [30, 34, 42, 255], ["body_paint", "metallic", "roughness", "wheel_rims"]),
    make_prototype("veh_pickup_truck_01", "vehicle", pickup, [180, 185, 190, 255], ["body_paint", "bed_accessory"]),
    make_prototype("struct_modular_storefront_01", "building_module", storefront, [165, 92, 72, 255], ["facade_tint", "awning_color", "sign_emissive"]),
    make_prototype("struct_agent_hub_01", "building_module", agent_hub, [52, 73, 94, 255], ["wall_accent", "interior_glow"])
]

with open(f"{LIB_OUT}/asset_catalog.json", "w") as f:
    json.dump({"version": "1.0", "assets": catalog}, f, indent=2)
