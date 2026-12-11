# -*- coding: utf-8 -*-
import os
import json
import requests
import numpy as np
import shapely
from shapely.geometry import Polygon, MultiPolygon, LineString, Point
import osmnx as ox
import trimesh
from rasterio.io import MemoryFile

SPAICE_DRIVE = "/content/drive/MyDrive/SpAIce"
US_OUT = f"{SPAICE_DRIVE}/world_assets/us_1to1"
os.makedirs(US_OUT, exist_ok=True)

LAT, LON = 34.7304, -86.5861
wp_file = f"{SPAICE_DRIVE}/telemetry_logs/world_progress.json"
if os.path.exists(wp_file):
    with open(wp_file) as f:
        anchor = json.load(f).get("geo_anchor", {})
        LAT = float(anchor.get("lat", LAT))
        LON = float(anchor.get("lon", LON))

RADIUS_M = 500
deg_pad = 0.006
bbox = f"{LON - deg_pad},{LAT - deg_pad},{LON + deg_pad},{LAT + deg_pad}"
usgs_url = (
    "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
    f"?bbox={bbox}&bboxSR=4326&size=128,128&imageSR=4326&format=tiff&pixelType=F32&f=image"
)

try:
    resp = requests.get(usgs_url, timeout=20)
    with MemoryFile(resp.content) as mem:
        with mem.open() as ds:
            elev_grid = ds.read(1)
    base_elev = float(np.nanmin(elev_grid))
    rel_elev = np.nan_to_num(elev_grid - base_elev, nan=0.0)
except Exception as e:
    print("USGS fallback terrain active:", e)
    base_elev = 195.0
    xs_f = np.linspace(-RADIUS_M, RADIUS_M, 128)
    zs_f = np.linspace(-RADIUS_M, RADIUS_M, 128)
    xx_f, zz_f = np.meshgrid(xs_f, zs_f)
    rel_elev = 3.0 * np.sin(xx_f / 140.0) * np.cos(zz_f / 140.0) + 3.0

rows, cols = rel_elev.shape
xs = np.linspace(-RADIUS_M, RADIUS_M, cols)
zs = np.linspace(-RADIUS_M, RADIUS_M, rows)
xx, zz = np.meshgrid(xs, zs)
verts = np.column_stack([xx.ravel(), rel_elev.ravel(), zz.ravel()])
faces = []
for r in range(rows - 1):
    for c in range(cols - 1):
        i0 = r * cols + c
        faces.append([i0, i0 + cols, i0 + 1])
        faces.append([i0 + 1, i0 + cols, i0 + cols + 1])

terrain_mesh = trimesh.Trimesh(vertices=verts, faces=np.array(faces))
terrain_mesh.export(f"{US_OUT}/sector_0_0_terrain.glb")

def sample_ground_y(x, z):
    ci = int(np.clip((x + RADIUS_M) / (2 * RADIUS_M) * (cols - 1), 0, cols - 1))
    ri = int(np.clip((z + RADIUS_M) / (2 * RADIUS_M) * (rows - 1), 0, rows - 1))
    return float(rel_elev[ri, ci])

gdf = ox.features_from_point(
    (LAT, LON),
    tags={"building": True, "highway": True, "landuse": True, "natural": True},
    dist=RADIUS_M
)
gdf_utm = ox.projection.project_gdf(gdf)
union_geom = gdf_utm.geometry.union_all() if hasattr(gdf_utm.geometry, "union_all") else gdf_utm.unary_union
center_pt = union_geom.centroid

building_meshes, road_meshes, foliage_instances, colliders = [], [], []

for _, row in gdf_utm.iterrows():
    geom = row.geometry
    if geom is None or geom.is_empty:
        continue
    shifted = shapely.affinity.translate(geom, xoff=-center_pt.x, yoff=-center_pt.y)

    if isinstance(row.get("building"), str):
        polys = [shifted] if isinstance(shifted, Polygon) else (list(shifted.geoms) if isinstance(shifted, MultiPolygon) else [])
        levels = row.get("building:levels")
        try:
            h = float(levels) * 3.5 if levels and str(levels).replace(".", "").isdigit() else 7.5
        except Exception:
            h = 7.5
        for p in polys:
            try:
                m = trimesh.creation.extrude_polygon(p, height=h)
                m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
                gy = sample_ground_y(p.centroid.x, -p.centroid.y)
                m.apply_translation([0, gy, 0])
                building_meshes.append(m)
                bmin, bmax = m.bounds
                colliders.append({"min": bmin.round(2).tolist(), "max": bmax.round(2).tolist()})
            except Exception:
                pass

    elif isinstance(row.get("highway"), str) and isinstance(shifted, LineString):
        road_poly = shifted.buffer(4.0)
        if isinstance(road_poly, Polygon):
            try:
                rm = trimesh.creation.extrude_polygon(road_poly, height=0.15)
                rm.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
                gy = sample_ground_y(shifted.centroid.x, -shifted.centroid.y)
                rm.apply_translation([0, gy + 0.05, 0])
                road_meshes.append(rm)
            except Exception:
                pass

    elif row.get("natural") in ["wood", "scrub", "tree_row"] or row.get("landuse") in ["forest", "park", "grass", "meadow"]:
        polys = [shifted] if isinstance(shifted, Polygon) else (list(shifted.geoms) if isinstance(shifted, MultiPolygon) else [])
        for p in polys:
            minx, miny, maxx, maxy = p.bounds
            for tx in np.arange(minx, maxx, 12.0):
                for ty in np.arange(miny, maxy, 12.0):
                    if p.contains(Point(tx, ty)):
                        gx, gz = float(tx), float(-ty)
                        foliage_instances.append({
                            "asset_id": "tree_deciduous_01" if row.get("natural") == "wood" else "tree_evergreen_01",
                            "pos": [round(gx, 2), round(sample_ground_y(gx, gz), 2), round(gz, 2)],
                            "rot_y": round(float((abs(hash((tx, ty))) % 360) * np.pi / 180), 3),
                            "scale": round(0.85 + (abs(hash((ty, tx))) % 35) / 100.0, 2)
                        })

(trimesh.util.concatenate(building_meshes) if building_meshes else trimesh.creation.box([1, 1, 1])).export(f"{US_OUT}/sector_0_0_buildings.glb")
(trimesh.util.concatenate(road_meshes) if road_meshes else trimesh.creation.box([1, 0.1, 1])).export(f"{US_OUT}/sector_0_0_roads.glb")

with open(f"{US_OUT}/sector_0_0_instances.json", "w") as f:
    json.dump({"origin_gps": {"lat": LAT, "lon": LON, "base_elevation_m": round(base_elev, 2)}, "instances": foliage_instances}, f, indent=2)

with open(f"{US_OUT}/world_streaming_manifest.json", "w") as f:
    json.dump({
        "sector_id": "sector_0_0",
        "origin_gps": {"lat": LAT, "lon": LON},
        "meshes": {
            "terrain": "sector_0_0_terrain.glb",
            "buildings": "sector_0_0_buildings.glb",
            "roads": "sector_0_0_roads.glb"
        },
        "instances_file": "sector_0_0_instances.json",
        "colliders": colliders
    }, f, indent=2)
