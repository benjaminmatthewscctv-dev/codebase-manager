---
name: threejs-openworld-gamedev
description: Curated Three.js Open-World & 1:1 Geospatial Rendering Skill for Dispatch 3D World builder agents. Synthesizes CloudAI-X/threejs-skills, majidmanzarpour/threejs-game-skills, and Claude-Code-Game-Studios open-world LOD/game-loop architecture, pinned to Dispatch's Three.js r147 WebGL PBR + OSM chunk streaming engine.
---

# Three.js Open-World & 1:1 Geospatial Game Developer Skill

Use this skill whenever building, optimizing, or extending the Dispatch 1:1 US 3D Open World (`web/world.js`, `web/world-join.js`, `cbm/earth_stream.py`, `cbm/world_sim.py`).

## 1. Engine Target & Version Pinning (`Three.js r147` WebGL PBR)
- **Bundled runtime:** `web/vendor/three.min.js` (`r147` classic `THREE.*` global namespace; works across desktop browsers, Android WebView APK, and `:8775` remote portal with zero build step).
- **Color & Tone Mapping:** Use `renderer.outputEncoding = THREE.sRGBEncoding` and `renderer.toneMapping = THREE.ACESFilmicToneMapping`. Do **not** use r152+ `outputColorSpace` / `SRGBColorSpace` or r165+ WebGPU `TSL` nodes unless upgrading `three.min.js`.
- **PBR Reflections (IBL):** Always populate `scene.environment` via `THREE.PMREMGenerator` from a procedural sky/ground environment scene so metallic glass facades (`metalness > 0.5`), vehicle clearcoats, and water surfaces render crisp horizon reflections instead of black diffuse fallbacks.

## 2. Draw-Call & Geometry Architecture (`threejs-performance`)
1. **`THREE.InstancedMesh` First:** Any repeated street asset (trees, shrubs, highway W-beam guardrails, streetlights, hydrants, bollards, parked cars, window mullions) MUST use `InstancedMesh` (with `computeBoundingSphere()` called after updating `instanceMatrix`) so thousands of instances render in 1 draw call.
2. **Unit Geometry & Material Pooling:** Never instantiate `new THREE.BoxGeometry(...)` or identical `new THREE.MeshStandardMaterial(...)` inside per-building loops. Share one unit `BoxGeometry(1, 1, 1)` scaled with `mesh.scale.set(w, h, d)` and cache materials by `(color, roughness, metalness, map)` key.
3. **3-Tier Distance LOD (`LOD0 / LOD1 / LOD2`):**
   - `LOD0 (< 220m)`: Full extruded footprint + roof architecture + `detailGroup` (porches, balconies, edges, fences, rooftop HVAC/water tanks, interior props) + dynamic shadows.
   - `LOD1 (220m – 520m)`: Core building massing, road network, and instanced flora visible; hide `detailGroup` micro-geometry and disable per-prop shadow casting.
   - `LOD2 (> 520m)`: Hide distant chunk groups behind exponential atmospheric horizon fog (`THREE.FogExp2`).
4. **Zero-GC Render Loop (`requestAnimationFrame`):** Never allocate `new THREE.Vector3()`, `new THREE.Matrix4()`, or `new THREE.Color()` inside `renderFrame()`. Pre-allocate module-scoped scratch objects.

## 3. Dynamic Open-World Lighting & Shadows (`threejs-lighting`)
- **Camera-Tracked Texel-Snapped Sun Shadows:** Never leave `DirectionalLight` shadow bounds frozen at `(0, 0)`. Follow the active focus `[fx, fz]` snapped to `4m` increments (`Math.round(fx / 4) * 4`) with `sun.target.position` updated (`sun.target.updateMatrixWorld()`), `2048x2048` shadow map (`1024` in fast mobile mode), `shadow.bias = -0.0004`, and `shadow.normalBias = 0.02`.
- **Single Shadow Caster Budget:** Only the primary `sunLight` casts real-time shadows; streetlamps, neon signs, and emergency beacons use emissive materials (`emissiveIntensity`) rather than extra shadow-casting `PointLight`s.

## 4. Custom Shaders & Game Feel (`threejs-shaders` & `threejs-game-skills`)
- Extend `MeshStandardMaterial` via `material.onBeforeCompile` rather than replacing PBR lighting from scratch when adding vertex wind sway, water wave ripples, or interior window depth parallax.
- **1:1 Geospatial & Zoning Rules:** Respect `cbm/earth_stream.py` Liang-Barsky road-setback clearances—never place buildings across OSM road polylines; anchor offices/retail to `business` parcels and personal homes to `residential` parcels.
- **Disposal Discipline:** Whenever unloading an old chunk, dispose only chunk-unique `ExtrudeGeometry`/`EdgesGeometry` buffers; never `.dispose()` shared pooled geometries or cached atlas textures.
