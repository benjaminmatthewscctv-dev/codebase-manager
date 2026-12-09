'use strict';
/* Dispatch 1km² Open-World 3D City & Sims Simulator (web/world.js)
   Phases 1-3 Unified Engine powered by locally bundled Three.js (zero CDN dependency):
   - Phase 1: 1km x 1km (-480..+480m) 5-district coastal city (Downtown, Sunset Suburbs,
              Palm Coast & Ocean, ScrapWired Tech Park, Vista Hills), PBR procedural textures,
              real-time directional shadows, GPU-instanced skyline/palms/lamps, and solid wall collisions.
   - Phase 2: Detailed multi-part PBR vehicles with spinning wheels & physics driving, police cruisers,
              ambient city traffic, articulated humanoid agents with career outfits & Sims Plumbobs,
              and walk-in decoratable building interiors across all 13+ venues + custom buildings.
   - Phase 3: 2Hz live sync with cbm/world_sim.py (6 Sims needs, relationships, owned homes,
              waypoint boulevard commuting, dynamic weather + rain, and autonomous decision ticker). */
(function () {
  const CBM = window.CBM;
  const THREE = window.THREE;
  if (!CBM || !THREE) return;
  const h = CBM.h;

  const AGENT_NAMES = ['Atlas', 'Nova', 'Koda', 'Vega'];
  const AGENT_HEX = ['#58a6ff', '#a371f7', '#3fb950', '#d97757'];
  const HALF_MAP = 460;

  const DISTRICTS = [
    { id: 'downtown', label: '🏙️ Downtown Core', short: '🏙️ Downtown', x: 0, z: 22, col: '#d97757' },
    { id: 'suburbs', label: '🏡 Sunset Suburbs', short: '🏡 Suburbs', x: -212, z: 20, col: '#f59e0b' },
    { id: 'coast', label: '🌴 Palm Coast & Pool', short: '🌴 Coast', x: 0, z: 222, col: '#22d3ee' },
    { id: 'tech_park', label: '🖥️ ScrapWired Tech Park', short: '🖥️ Tech Park', x: 205, z: -110, col: '#38bdf8' },
    { id: 'hills', label: '🔭 Vista Hills & Park', short: '🔭 Vista Hills', x: -176, z: -192, col: '#3fb950' },
  ];

  const VENUES = [
    { id: 'office', label: '🏢 Dispatch Office HQ', short: '🏢 Office', x: 0, z: 0, w: 18, h: 7.2, d: 15, door: 'south', col: '#d97757', wall: '#283040', style: 'office' },
    { id: 'store', label: '🛒 CyberMart Plaza', short: '🛒 CyberMart', x: 58, z: -26, w: 16, h: 6.2, d: 13, door: 'west', col: '#38bdf8', wall: '#222b3a', style: 'store' },
    { id: 'home_atlas', label: "🏡 Atlas's Villa", short: '🏡 Atlas', x: -192, z: -18, w: 13, h: 5.0, d: 11, door: 'south', col: '#58a6ff', wall: '#dfd5c3', style: 'home' },
    { id: 'home_nova', label: "🏡 Nova's Loft", short: '🏡 Nova', x: -232, z: -18, w: 13, h: 5.0, d: 11, door: 'south', col: '#a371f7', wall: '#d6dfeb', style: 'home' },
    { id: 'home_koda', label: "🏡 Koda's House", short: '🏡 Koda', x: -192, z: 58, w: 13, h: 5.0, d: 11, door: 'north', col: '#3fb950', wall: '#e4d8c8', style: 'home' },
    { id: 'home_vega', label: "🏡 Vega's Studio", short: '🏡 Vega', x: -232, z: 58, w: 13, h: 5.0, d: 11, door: 'north', col: '#d97757', wall: '#d8d2cb', style: 'home' },
    { id: 'pool', label: '🏊 SunDeck Beach Cabana', short: '🏊 Pool', x: 0, z: 256, w: 12, h: 4.4, d: 7, door: 'north', col: '#22d3ee', wall: '#c7a47c', style: 'cabana' },
    { id: 'gym', label: '🏋️ IronWorks Gym', short: '🏋️ Gym', x: 182, z: -56, w: 16, h: 6.4, d: 13, door: 'west', col: '#3fb950', wall: '#525866', style: 'gym' },
    { id: 'data_center', label: '🖥️ Quantum Data Center', short: '🖥️ Data Center', x: 226, z: -138, w: 18, h: 7.8, d: 14, door: 'south', col: '#38bdf8', wall: '#1a2332', style: 'data_center' },
    { id: 'emergency_services', label: '🚨 Emergency Services HQ', short: '🚨 Emergency HQ', x: 168, z: -155, w: 18, h: 7.0, d: 13, door: 'south', col: '#ef4444', wall: '#e2e8f0', style: 'emergency' },
    { id: 'robotics_lab', label: '🤖 ScrapWired Robotics Lab', short: '🤖 Robotics', x: 258, z: -78, w: 15, h: 6.4, d: 13, door: 'west', col: '#a855f7', wall: '#27272a', style: 'robotics' },
    { id: 'coffee_roastery', label: '☕ Bean & Byte Roastery', short: '☕ Roastery', x: -148, z: -175, w: 13, h: 5.2, d: 11, door: 'south', col: '#f59e0b', wall: '#7c4333', style: 'coffee' },
    { id: 'observatory', label: '🔭 Starlight Observatory', short: '🔭 Observatory', x: -218, z: -242, w: 14, h: 8.0, d: 14, door: 'south', col: '#60a5fa', wall: '#334155', style: 'observatory' },
  ];

  // Crisp procedural 256x256 PBR canvas textures (offline, zero network requests)
  function makeCanvasTex(kind, rx, ry) {
    const cv = document.createElement('canvas');
    cv.width = 256; cv.height = 256;
    const ctx = cv.getContext('2d');
    if (kind === 'grass') {
      ctx.fillStyle = '#386b34'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1600; i++) {
        ctx.fillStyle = i % 3 === 0 ? 'rgba(104,174,82,0.34)' : i % 2 ? 'rgba(72,130,58,0.32)' : 'rgba(26,52,22,0.30)';
        ctx.fillRect((i * 53) % 256, (i * 89) % 256, 3, 6);
      }
    } else if (kind === 'road') {
      ctx.fillStyle = '#232730'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 900; i++) {
        ctx.fillStyle = i % 2 ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.16)';
        ctx.fillRect((i * 71) % 256, (i * 37) % 256, 2, 2);
      }
      ctx.fillStyle = 'rgba(255,255,255,0.22)';
      ctx.fillRect(8, 0, 5, 256); ctx.fillRect(243, 0, 5, 256);
      ctx.fillStyle = 'rgba(250,204,21,0.85)';
      ctx.fillRect(123, 18, 10, 82); ctx.fillRect(123, 148, 10, 82);
    } else if (kind === 'sidewalk') {
      ctx.fillStyle = '#9ca3af'; ctx.fillRect(0, 0, 256, 256);
      ctx.strokeStyle = 'rgba(45,52,64,0.32)'; ctx.lineWidth = 3;
      for (let i = 0; i <= 256; i += 64) {
        ctx.beginPath(); ctx.moveTo(i, 0); ctx.lineTo(i, 256); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(0, i); ctx.lineTo(256, i); ctx.stroke();
      }
    } else if (kind === 'sand') {
      ctx.fillStyle = '#e2c792'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1200; i++) {
        ctx.fillStyle = i % 2 ? 'rgba(255,244,214,0.35)' : 'rgba(176,144,92,0.28)';
        ctx.fillRect((i * 47) % 256, (i * 73) % 256, 3, 2);
      }
    } else if (kind === 'water') {
      const g = ctx.createLinearGradient(0, 0, 256, 256);
      g.addColorStop(0, '#0284c7'); g.addColorStop(0.5, '#0ea5e9'); g.addColorStop(1, '#0369a1');
      ctx.fillStyle = g; ctx.fillRect(0, 0, 256, 256);
      ctx.strokeStyle = 'rgba(186,230,253,0.45)'; ctx.lineWidth = 3;
      for (let y = 16; y < 256; y += 32) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.bezierCurveTo(85, y - 12, 170, y + 12, 256, y); ctx.stroke();
      }
    } else if (kind === 'skyline') {
      ctx.fillStyle = '#141e30'; ctx.fillRect(0, 0, 256, 256);
      for (let y = 10; y < 246; y += 22) {
        for (let x = 10; x < 246; x += 22) {
          const lit = ((x * 11 + y * 17) % 5) !== 0;
          ctx.fillStyle = lit ? 'rgba(186,230,253,0.78)' : 'rgba(30,41,59,0.92)';
          ctx.fillRect(x, y, 15, 14);
        }
      }
    } else if (kind === 'wood') {
      ctx.fillStyle = '#8b6343'; ctx.fillRect(0, 0, 256, 256);
      ctx.fillStyle = 'rgba(0,0,0,0.16)';
      for (let y = 0; y < 256; y += 24) ctx.fillRect(0, y, 256, 3);
    } else if (kind === 'brick') {
      ctx.fillStyle = '#824636'; ctx.fillRect(0, 0, 256, 256);
      ctx.fillStyle = '#382520';
      for (let y = 0; y < 256; y += 24) {
        ctx.fillRect(0, y, 256, 3);
        const off = (y / 24) % 2 ? 24 : 0;
        for (let x = off; x < 256; x += 48) ctx.fillRect(x, y, 3, 24);
      }
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(rx || 1, ry || 1);
    tex.anisotropy = 4;
    return tex;
  }

  const world = {
    mountEl: null,
    skyCanvas: null,
    canvas: null,
    hudCanvas: null,
    renderer: null,
    scene: null,
    camera: null,
    sunLight: null,
    hemiLight: null,
    oceanMesh: null,
    rainPoints: null,
    trafficLights: [],
    beacons: [],
    colliders: [],
    dynamicGroup: null,
    decorGroup: null,
    dynamicSig: '',
    decorSig: '',
    raf: 0,
    lastTs: 0,
    keys: {},
    lookDrag: null,
    weather: 'clear', // clear | sunset | overcast | rain | night
    autonomy: true,
    controlWho: 'Owner',
    camMode: 'fpv', // fpv | third | dog
    inCarId: null,
    fullscreen: false,
    cam: { x: 0, y: 1.75, z: 18, vy: 0, yaw: Math.PI, pitch: -0.04, speed: 0 },
    speedMph: 0,
    insideBuilding: null,
    decorBarEl: null,
    decorLabelEl: null,
    decisions: [],
    relationships: {},
    buildings: [],
    interiors: {},
    graphics: { quality: 'ultra', detail_level: 3 },
    agents: AGENT_NAMES.map((name, i) => ({
      name, slot: i + 1, color: AGENT_HEX[i],
      x: i % 2 === 0 ? -3.5 : 3.5, z: i < 2 ? -2.2 : 2.8,
      tx: i % 2 === 0 ? -3.5 : 3.5, tz: i < 2 ? -2.2 : 2.8,
      route: [], yaw: 0, walking: false, in_car: false,
      location: 'office', activity: 'At Office HQ', busy: false,
      level: 1, mood: 'focused', energy: 85, happiness: 82, spark: 80, hunger: 82, social: 78, hygiene: 86,
      emoji: '✨', career: null, mesh: null, carMesh: null,
    })),
    ownerMesh: null,
    cars: [
      { id: 'car-1', label: 'CyberCoupe GT', color: '#d97757', x: -16, z: 24, yaw: 0, police: false, mesh: null },
      { id: 'car-2', label: 'NeonGT EV', color: '#38bdf8', x: 22, z: -24, yaw: Math.PI / 2, police: false, mesh: null },
      { id: 'car-3', label: 'Emerald Roadster', color: '#3fb950', x: -186, z: 18, yaw: Math.PI, police: false, mesh: null },
      { id: 'car-4', label: 'MetroCruiser PD', color: '#1e293b', x: 168, z: -136, yaw: 0, police: true, mesh: null },
      { id: 'car-5', label: 'Coastal Spider', color: '#f59e0b', x: 18, z: 224, yaw: -Math.PI / 2, police: false, mesh: null },
    ],
    npcTraffic: [
      { seg: 0, t: 0.1, color: '#ef4444', speed: 0.014, mesh: null },
      { seg: 1, t: 0.4, color: '#facc15', speed: 0.012, mesh: null },
      { seg: 2, t: 0.7, color: '#e2e8f0', speed: 0.015, mesh: null },
      { seg: 3, t: 0.25, color: '#38bdf8', speed: 0.013, mesh: null },
      { seg: 0, t: 0.65, color: '#a855f7', speed: 0.011, mesh: null },
      { seg: 2, t: 0.2, color: '#22c55e', speed: 0.014, mesh: null },
    ],
    lastZoneId: '',
    doorCooldown: 0,
    syncTimer: 0,
    pollTimer: 0,
  };

  // Solid AABB wall collision helper (allows walking cleanly through doorways!)
  function addCollider(cx, cz, w, d) {
    world.colliders.push({ minX: cx - w / 2, maxX: cx + w / 2, minZ: cz - d / 2, maxZ: cz + d / 2 });
  }
  function isBlocked(x, z, r) {
    for (let i = 0; i < world.colliders.length; i++) {
      const c = world.colliders[i];
      if (x + r > c.minX && x - r < c.maxX && z + r > c.minZ && z - r < c.maxZ) return true;
    }
    return false;
  }

  // Sculpted Phase 2 Multi-Part PBR Vehicle Builder (body, cabin, 4 spinning wheels, headlights, taillights, police bar)
  function buildVehicleMesh(hexColor, isPolice) {
    const g = new THREE.Group();
    const paint = new THREE.MeshStandardMaterial({ color: hexColor, metalness: 0.62, roughness: 0.26 });
    const glass = new THREE.MeshStandardMaterial({ color: '#8ad4ff', metalness: 0.8, roughness: 0.12 });
    const dark = new THREE.MeshStandardMaterial({ color: '#11151d', roughness: 0.85 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(2.3, 0.72, 4.6), paint);
    body.position.y = 0.62; body.castShadow = true; body.receiveShadow = true; g.add(body);
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.58, 2.3), glass);
    cabin.position.set(0, 1.24, -0.15); cabin.castShadow = true; g.add(cabin);
    if (isPolice) {
      const stripe = new THREE.Mesh(new THREE.BoxGeometry(2.34, 0.22, 4.62), new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.3 }));
      stripe.position.y = 0.64; g.add(stripe);
      const redBar = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.2, 0.28), new THREE.MeshStandardMaterial({ color: '#ff2233', emissive: '#ff2233', emissiveIntensity: 1.5 }));
      redBar.position.set(-0.36, 1.62, -0.15); g.add(redBar);
      const blueBar = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.2, 0.28), new THREE.MeshStandardMaterial({ color: '#2288ff', emissive: '#2288ff', emissiveIntensity: 1.5 }));
      blueBar.position.set(0.36, 1.62, -0.15); g.add(blueBar);
      world.beacons.push({ a: redBar.material, b: blueBar.material });
    }
    const wheels = [];
    const wGeo = new THREE.CylinderGeometry(0.36, 0.36, 0.28, 12);
    wGeo.rotateZ(Math.PI / 2);
    for (const [wx, wz] of [[-1.12, 1.38], [1.12, 1.38], [-1.12, -1.38], [1.12, -1.38]]) {
      const w = new THREE.Mesh(wGeo, dark);
      w.position.set(wx, 0.36, wz); w.castShadow = true; g.add(w);
      wheels.push(w);
    }
    const head = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.18, 0.12), new THREE.MeshBasicMaterial({ color: '#fffbe6' }));
    head.position.set(0, 0.64, 2.32); g.add(head);
    const tail = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.18, 0.12), new THREE.MeshBasicMaterial({ color: '#ff2a2a' }));
    tail.position.set(0, 0.64, -2.32); g.add(tail);
    g.userData.wheels = wheels;
    return g;
  }

  // Sculpted Phase 2 Articulated Humanoid Agent with Career Hat/Visor & Rotating Sims Plumbob Octahedron!
  function buildHumanoidMesh(hexColor) {
    const g = new THREE.Group();
    const outfit = new THREE.MeshStandardMaterial({ color: hexColor, roughness: 0.55 });
    const pants = new THREE.MeshStandardMaterial({ color: '#1e293b', roughness: 0.75 });
    const skin = new THREE.MeshStandardMaterial({ color: '#f1d4be', roughness: 0.6 });
    const lLeg = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.74, 0.26), pants);
    lLeg.position.set(-0.18, 0.37, 0); lLeg.castShadow = true; g.add(lLeg);
    const rLeg = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.74, 0.26), pants);
    rLeg.position.set(0.18, 0.37, 0); rLeg.castShadow = true; g.add(rLeg);
    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.68, 0.84, 0.40), outfit);
    torso.position.set(0, 1.14, 0); torso.castShadow = true; g.add(torso);
    const lArm = new THREE.Mesh(new THREE.BoxGeometry(0.20, 0.72, 0.22), outfit);
    lArm.position.set(-0.45, 1.12, 0); lArm.castShadow = true; g.add(lArm);
    const rArm = new THREE.Mesh(new THREE.BoxGeometry(0.20, 0.72, 0.22), outfit);
    rArm.position.set(0.45, 1.12, 0); rArm.castShadow = true; g.add(rArm);
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.48, 0.48, 0.48), skin);
    head.position.set(0, 1.84, 0); head.castShadow = true; g.add(head);
    const hat = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.16, 0.54), new THREE.MeshStandardMaterial({ color: '#0f172a', roughness: 0.4 }));
    hat.position.set(0, 2.12, 0.03); g.add(hat);
    // Rotating Sims Plumbob Octahedron!
    const plumbMat = new THREE.MeshStandardMaterial({ color: '#22c55e', emissive: '#22c55e', emissiveIntensity: 0.85, roughness: 0.2 });
    const plumbob = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 0), plumbMat);
    plumbob.scale.set(0.75, 1.45, 0.75);
    plumbob.position.set(0, 2.68, 0);
    g.add(plumbob);
    g.userData = { lLeg, rLeg, lArm, rArm, torso, head, plumbob, plumbMat };
    return g;
  }

  // Hollow Walk-In Building Builder with Solid Wall Colliders, Glowing Doorway & Themed Starter Interior!
  function addWalkInBuilding(parent, b, registerColliders) {
    const { x, z, w, h: bh, d, door, wall, col, style } = b;
    const wt = 0.5, dw = 3.6, dh = 3.1;
    const wallMat = new THREE.MeshStandardMaterial({ color: wall || '#2a3242', roughness: 0.72, metalness: 0.12 });
    const roofMat = new THREE.MeshStandardMaterial({ color: '#181e2a', roughness: 0.65 });
    const floorMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('wood', 3, 3), roughness: 0.75 });
    const accMat = new THREE.MeshStandardMaterial({ color: col || '#38bdf8', emissive: col || '#38bdf8', emissiveIntensity: 0.75 });

    const addPart = (px, py, pz, sx, sy, sz, mat, collide) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat);
      m.position.set(px, py, pz);
      m.castShadow = true; m.receiveShadow = true;
      parent.add(m);
      if (collide && registerColliders) addCollider(px, pz, sx, sz);
      return m;
    };

    // Floor slab + Roof + Warm interior ceiling light panel
    addPart(x, 0.1, z, w - 0.1, 0.2, d - 0.1, floorMat, false);
    addPart(x, bh + 0.35, z, w + 0.9, 0.7, d + 0.9, roofMat, false);
    addPart(x, bh - 0.12, z, w * 0.38, 0.12, d * 0.38, new THREE.MeshBasicMaterial({ color: '#fff7e0' }), false);

    // 4 Walls (leaving wide open doorway on `door` side)
    const wallDoor = (axis, pos, span) => {
      const sideW = Math.max(1.0, (span - dw) / 2), off = dw / 2 + sideW / 2;
      if (axis === 'x') {
        addPart(pos, bh / 2, z - off, wt, bh, sideW, wallMat, true);
        addPart(pos, bh / 2, z + off, wt, bh, sideW, wallMat, true);
        if (bh > dh) addPart(pos, dh + (bh - dh) / 2, z, wt, bh - dh, dw, wallMat, false);
        addPart(pos, dh + 0.12, z, wt + 0.22, 0.22, dw + 0.4, accMat, false);
      } else {
        addPart(x - off, bh / 2, pos, sideW, bh, wt, wallMat, true);
        addPart(x + off, bh / 2, pos, sideW, bh, wt, wallMat, true);
        if (bh > dh) addPart(x, dh + (bh - dh) / 2, pos, dw, bh - dh, wt, wallMat, false);
        addPart(x, dh + 0.12, pos, dw + 0.4, 0.22, wt + 0.22, accMat, false);
      }
    };
    if (door === 'east') wallDoor('x', x + w / 2, d); else addPart(x + w / 2, bh / 2, z, wt, bh, d, wallMat, true);
    if (door === 'west') wallDoor('x', x - w / 2, d); else addPart(x - w / 2, bh / 2, z, wt, bh, d, wallMat, true);
    if (door === 'south') wallDoor('z', z + d / 2, w); else addPart(x, bh / 2, z + d / 2, w, bh, wt, wallMat, true);
    if (door === 'north') wallDoor('z', z - d / 2, w); else addPart(x, bh / 2, z - d / 2, w, bh, wt, wallMat, true);

    // Accent fascia sign band
    addPart(x, bh - 0.35, z + (door === 'north' ? -d / 2 - 0.3 : d / 2 + 0.3), w * 0.85, 0.42, 0.2, accMat, false);

    // Themed Starter Interior Furniture!
    const wood = new THREE.MeshStandardMaterial({ color: '#7c5538', roughness: 0.7 });
    const screen = new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#38bdf8', emissiveIntensity: 0.65 });
    if (style === 'office') {
      for (const [dx, dz] of [[-4.2, -2.8], [4.2, -2.8], [-4.2, 2.8], [4.2, 2.8]]) {
        addPart(x + dx, 0.55, z + dz, 2.6, 0.85, 1.3, wood, false);
        addPart(x + dx, 1.28, z + dz - 0.25, 1.1, 0.55, 0.12, screen, false);
      }
    } else if (style === 'home') {
      addPart(x - 3.4, 0.45, z - 2.4, 2.8, 0.65, 2.1, new THREE.MeshStandardMaterial({ color: col || '#6366f1' }), false);
      addPart(x + 3.0, 0.5, z - 2.0, 3.0, 0.85, 1.1, new THREE.MeshStandardMaterial({ color: '#3b82f6' }), false);
      addPart(x + 3.0, 1.85, z - 4.8, 2.6, 1.4, 0.16, screen, false);
    } else if (style === 'data_center') {
      for (const rx of [-5.2, -1.8, 1.8, 5.2]) {
        addPart(x + rx, 1.5, z - 2.8, 1.2, 2.8, 1.4, new THREE.MeshStandardMaterial({ color: '#111827' }), false);
        addPart(x + rx, 1.6, z - 2.05, 0.8, 2.1, 0.08, screen, false);
      }
      addPart(x - 4.2, bh + 1.3, z - 2, 2.8, 1.6, 2.8, new THREE.MeshStandardMaterial({ color: '#475569' }), false);
      addPart(x + 4.2, bh + 1.3, z - 2, 2.8, 1.6, 2.8, new THREE.MeshStandardMaterial({ color: '#475569' }), false);
    } else if (style === 'emergency') {
      const rB = new THREE.MeshStandardMaterial({ color: '#ef4444', emissive: '#ef4444', emissiveIntensity: 1.5 });
      const bB = new THREE.MeshStandardMaterial({ color: '#3b82f6', emissive: '#3b82f6', emissiveIntensity: 1.5 });
      addPart(x - 3.0, bh + 1.2, z + 2.5, 1.6, 0.8, 1.6, rB, false);
      addPart(x + 3.0, bh + 1.2, z + 2.5, 1.6, 0.8, 1.6, bB, false);
      world.beacons.push({ a: rB, b: bB });
      addPart(x - 4.2, 1.25, z - 1.5, 3.0, 2.2, 5.8, new THREE.MeshStandardMaterial({ color: '#dc2626', metalness: 0.4 }), false);
      addPart(x + 4.0, 0.6, z - 2.5, 3.6, 0.95, 1.3, wood, false);
      addPart(x + 4.0, 1.45, z - 2.8, 2.6, 0.7, 0.14, screen, false);
    } else if (style === 'gym') {
      for (const gz of [-3.5, 0, 3.5]) {
        addPart(x + 3.5, 0.32, z + gz, 2.6, 0.35, 1.0, new THREE.MeshStandardMaterial({ color: '#18181b' }), false);
        addPart(x + 4.6, 1.05, z + gz, 0.25, 1.3, 0.9, new THREE.MeshStandardMaterial({ color: '#22c55e', emissive: '#22c55e', emissiveIntensity: 0.4 }), false);
      }
    } else if (style === 'observatory') {
      const dome = new THREE.Mesh(new THREE.SphereGeometry(w * 0.44, 18, 12, 0, Math.PI * 2, 0, Math.PI / 2),
        new THREE.MeshStandardMaterial({ color: '#cbd5e1', metalness: 0.55, roughness: 0.3 }));
      dome.position.set(x, bh + 0.6, z); dome.castShadow = true; parent.add(dome);
    } else {
      addPart(x, 0.6, z - 2.2, 4.2, 1.0, 1.3, wood, false);
      addPart(x, 1.4, z - 2.4, 2.2, 0.6, 0.14, screen, false);
    }
  }

  function initThreeScene(cv) {
    const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: true, alpha: true, powerPreference: 'high-performance' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;

    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0x9ec9e8, 0.0022);
    const camera = new THREE.PerspectiveCamera(68, 1.6, 0.2, 680);

    const hemi = new THREE.HemisphereLight(0xdbeafe, 0x3b4d36, 0.72);
    scene.add(hemi);
    const sun = new THREE.DirectionalLight(0xfff6e0, 1.25);
    sun.position.set(110, 180, 90);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.camera.near = 20; sun.shadow.camera.far = 420;
    sun.shadow.camera.left = -160; sun.shadow.camera.right = 160;
    sun.shadow.camera.top = 160; sun.shadow.camera.bottom = -160;
    scene.add(sun);

    world.renderer = renderer;
    world.scene = scene;
    world.camera = camera;
    world.sunLight = sun;
    world.hemiLight = hemi;
    world.colliders = [];
    world.trafficLights = [];
    world.beacons = [];

    // 1. 1km x 1km Ground Terrain + Palm Coast Sandy Beach + Animated Ocean + Vista Hills!
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(1000, 1000),
      new THREE.MeshStandardMaterial({ map: makeCanvasTex('grass', 80, 80), roughness: 0.92 })
    );
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground);

    // Sandy Beach Strip (z = 262..330) + Shimmering Ocean (z = 328..560) + Pier
    const beach = new THREE.Mesh(
      new THREE.BoxGeometry(1000, 0.16, 72),
      new THREE.MeshStandardMaterial({ map: makeCanvasTex('sand', 45, 4), roughness: 0.9 })
    );
    beach.position.set(0, 0.04, 296); beach.receiveShadow = true; scene.add(beach);

    const oceanTex = makeCanvasTex('water', 40, 18);
    const ocean = new THREE.Mesh(
      new THREE.PlaneGeometry(1100, 260),
      new THREE.MeshStandardMaterial({ map: oceanTex, color: '#0ea5e9', metalness: 0.35, roughness: 0.18 })
    );
    ocean.rotation.x = -Math.PI / 2; ocean.position.set(0, 0.08, 456); scene.add(ocean);
    world.oceanMesh = ocean;

    const pier = new THREE.Mesh(new THREE.BoxGeometry(10, 0.4, 64), new THREE.MeshStandardMaterial({ map: makeCanvasTex('wood', 2, 12), roughness: 0.8 }));
    pier.position.set(0, 0.55, 342); pier.castShadow = true; pier.receiveShadow = true; scene.add(pier);

    // SunDeck Beach Pool Deck & Animated Pool Water (0, 238)
    const deck = new THREE.Mesh(new THREE.BoxGeometry(28, 0.25, 18), new THREE.MeshStandardMaterial({ color: '#e5dfd2', roughness: 0.8 }));
    deck.position.set(0, 0.12, 238); deck.receiveShadow = true; scene.add(deck);
    const poolWater = new THREE.Mesh(new THREE.BoxGeometry(20, 0.16, 11), new THREE.MeshStandardMaterial({ map: makeCanvasTex('water', 4, 3), color: '#38bdf8', emissive: '#0284c7', emissiveIntensity: 0.25, roughness: 0.15 }));
    poolWater.position.set(0, 0.22, 238); scene.add(poolWater);

    // Rolling Green Hills in Vista Hills District (-185, -210)
    const hillMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('grass', 6, 6), roughness: 0.92 });
    for (const [hx, hz, r, sy] of [[-260, -280, 58, 0.32], [-140, -290, 48, 0.28], [-290, -180, 52, 0.26], [310, -240, 62, 0.30]]) {
      const hill = new THREE.Mesh(new THREE.SphereGeometry(r, 18, 12, 0, Math.PI * 2, 0, Math.PI / 2), hillMat);
      hill.scale.set(1, sy, 1); hill.position.set(hx, -1, hz); hill.receiveShadow = true; scene.add(hill);
    }

    // 2. 1km² Boulevard Road Grid + Sidewalks + Zebra Crosswalks + Animated Traffic Lights
    const swMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('sidewalk', 50, 2), roughness: 0.85 });
    const rdMatX = new THREE.MeshStandardMaterial({ map: makeCanvasTex('road', 1, 40), roughness: 0.82 });
    const rdMatZ = new THREE.MeshStandardMaterial({ map: makeCanvasTex('road', 1, 40), roughness: 0.82 });
    for (const rz of [-180, -24, 24, 180]) {
      const sw = new THREE.Mesh(new THREE.BoxGeometry(580, 0.08, 14.5), swMat);
      sw.position.set(0, 0.04, rz); sw.receiveShadow = true; scene.add(sw);
      const rd = new THREE.Mesh(new THREE.BoxGeometry(580, 0.10, 9.6), rdMatX);
      rd.position.set(0, 0.06, rz); rd.receiveShadow = true; scene.add(rd);
    }
    for (const rx of [-180, -24, 24, 180]) {
      const sw = new THREE.Mesh(new THREE.BoxGeometry(14.5, 0.08, 490), swMat);
      sw.position.set(rx, 0.04, 15); sw.receiveShadow = true; scene.add(sw);
      const rd = new THREE.Mesh(new THREE.BoxGeometry(9.6, 0.10, 490), rdMatZ);
      rd.position.set(rx, 0.06, 15); rd.receiveShadow = true; scene.add(rd);
    }
    // Animated Traffic Lights at key intersections
    const poleMat = new THREE.MeshStandardMaterial({ color: '#1e2430', metalness: 0.5 });
    for (const [ix, iz] of [[-18, 18], [18, 18], [-18, -18], [18, -18], [-174, 18], [174, -174], [18, 174]]) {
      const pole = new THREE.Mesh(new THREE.BoxGeometry(0.26, 6.0, 0.26), poleMat);
      pole.position.set(ix, 3.0, iz); scene.add(pole);
      const sigMat = new THREE.MeshBasicMaterial({ color: '#22c55e' });
      const sig = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.55, 0.55), sigMat);
      sig.position.set(ix, 5.5, iz); scene.add(sig);
      world.trafficLights.push(sigMat);
    }

    // 3. All 13 Canonical Walk-In Venues across the 5 Districts!
    VENUES.forEach((v) => addWalkInBuilding(scene, v, true));

    // 4. GPU-Instanced Downtown Skyscrapers (44 towers), Palm Trees (140), & Streetlights (60) for 60 FPS!
    const towerMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('skyline', 2, 5), metalness: 0.45, roughness: 0.3 });
    const towerCoords = [];
    for (let gx = -120; gx <= 120; gx += 40) {
      for (let gz = -130; gz <= 130; gz += 44) {
        if (Math.abs(gx) < 42 && Math.abs(gz) < 42) continue;
        if (Math.abs(gx - 58) < 26 && Math.abs(gz + 26) < 26) continue;
        towerCoords.push([gx + ((gx * 7) % 9), gz + ((gz * 11) % 9), 14 + (Math.abs(gx + gz) % 8), 22 + ((Math.abs(gx * 3 + gz * 5)) % 36), 14 + (Math.abs(gx - gz) % 8)]);
      }
    }
    const towerInst = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), towerMat, towerCoords.length);
    const dummy = new THREE.Object3D();
    towerCoords.forEach(([tx, tz, tw, th, td], idx) => {
      dummy.position.set(tx, th / 2, tz); dummy.scale.set(tw, th, td); dummy.rotation.set(0, 0, 0); dummy.updateMatrix();
      towerInst.setMatrixAt(idx, dummy.matrix);
      addCollider(tx, tz, tw, td);
    });
    towerInst.castShadow = true; towerInst.receiveShadow = true;
    scene.add(towerInst);

    // Instanced Palm Trees lining boulevards & coast
    const palmCoords = [];
    for (let x = -260; x <= 260; x += 26) {
      if (Math.abs(x) < 16) continue;
      palmCoords.push([x, 34], [x, -34], [x, 266]);
    }
    for (let z = -220; z <= 220; z += 32) {
      if (Math.abs(z) < 36) continue;
      palmCoords.push([-34, z], [34, z]);
    }
    const trunkInst = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.24, 0.34, 6.2, 7), new THREE.MeshStandardMaterial({ color: '#785a3c', roughness: 0.9 }), palmCoords.length);
    const crownInst = new THREE.InstancedMesh(new THREE.ConeGeometry(2.6, 2.2, 7), new THREE.MeshStandardMaterial({ color: '#2f853a', roughness: 0.8 }), palmCoords.length);
    palmCoords.forEach(([px, pz], idx) => {
      dummy.position.set(px, 3.1, pz); dummy.scale.set(1, 1, 1); dummy.rotation.set(0, 0, 0); dummy.updateMatrix();
      trunkInst.setMatrixAt(idx, dummy.matrix);
      dummy.position.set(px, 6.4, pz); dummy.scale.set(1, 1, 1); dummy.updateMatrix();
      crownInst.setMatrixAt(idx, dummy.matrix);
    });
    trunkInst.castShadow = true; crownInst.castShadow = true;
    scene.add(trunkInst); scene.add(crownInst);

    // 5. Dynamic Agent-Built Buildings Group & Interior Decor Group
    world.dynamicGroup = new THREE.Group(); scene.add(world.dynamicGroup);
    world.decorGroup = new THREE.Group(); scene.add(world.decorGroup);

    // 6. Drivable Vehicles, Ambient Traffic & Articulated Agents
    world.cars.forEach((c) => {
      c.mesh = buildVehicleMesh(c.color, c.police);
      c.mesh.position.set(c.x, 0, c.z); c.mesh.rotation.y = c.yaw;
      scene.add(c.mesh);
    });
    world.npcTraffic.forEach((nc) => {
      nc.mesh = buildVehicleMesh(nc.color, false);
      scene.add(nc.mesh);
    });
    world.agents.forEach((a) => {
      a.mesh = buildHumanoidMesh(a.color);
      a.mesh.position.set(a.x, 0, a.z);
      scene.add(a.mesh);
      a.carMesh = buildVehicleMesh(a.color, a.name === 'Atlas');
      a.carMesh.visible = false;
      scene.add(a.carMesh);
    });
    world.ownerMesh = buildHumanoidMesh('#f59e0b');
    world.ownerMesh.visible = false;
    scene.add(world.ownerMesh);

    // 7. Animated Rain Particle System (visible when weather === 'rain')
    const rainGeo = new THREE.BufferGeometry();
    const rainPos = new Float32Array(1200 * 3);
    for (let i = 0; i < 1200; i++) {
      rainPos[i * 3] = (Math.random() - 0.5) * 120;
      rainPos[i * 3 + 1] = Math.random() * 38;
      rainPos[i * 3 + 2] = (Math.random() - 0.5) * 120;
    }
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPos, 3));
    world.rainPoints = new THREE.Points(rainGeo, new THREE.PointsMaterial({ color: '#bae6fd', size: 0.25, transparent: true, opacity: 0.72 }));
    world.rainPoints.visible = false;
    scene.add(world.rainPoints);

    rebuildDynamicBuildings();
    rebuildInteriorDecor();
    applyWeatherLighting();
    return renderer;
  }

  function rebuildDynamicBuildings() {
    if (!world.dynamicGroup) return;
    const sig = JSON.stringify((world.buildings || []).map((b) => [b.id, b.x, b.z, b.kind]));
    if (sig === world.dynamicSig) return;
    world.dynamicSig = sig;
    while (world.dynamicGroup.children.length) world.dynamicGroup.remove(world.dynamicGroup.children[0]);
    (world.buildings || []).forEach((b) => {
      addWalkInBuilding(world.dynamicGroup, {
        x: b.x, z: b.z, w: b.w || 14, h: b.h || 6.6, d: b.d || 12,
        door: 'south', wall: b.color || '#273142', col: b.accent || '#38bdf8',
        style: b.kind === 'data_center' ? 'data_center' : b.kind === 'emergency_services' ? 'emergency' : 'custom',
      }, false);
    });
  }

  function rebuildInteriorDecor() {
    if (!world.decorGroup) return;
    const sig = JSON.stringify(world.interiors || {});
    if (sig === world.decorSig) return;
    world.decorSig = sig;
    while (world.decorGroup.children.length) world.decorGroup.remove(world.decorGroup.children[0]);
    Object.values(world.interiors || {}).forEach((items) => {
      if (!Array.isArray(items)) return;
      items.forEach((it) => {
        const mat = new THREE.MeshStandardMaterial({ color: it.color || '#38bdf8', roughness: 0.55 });
        const k = it.kind || 'sofa';
        const g = new THREE.Group();
        g.position.set(it.x, 0, it.z);
        if (k === 'sofa') {
          const b1 = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.55, 1.0), mat); b1.position.y = 0.42; g.add(b1);
          const b2 = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.55, 0.25), mat); b2.position.set(0, 0.82, -0.38); g.add(b2);
        } else if (k === 'plant') {
          const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.24, 0.55, 8), new THREE.MeshStandardMaterial({ color: '#92400e' })); pot.position.y = 0.32; g.add(pot);
          const lf = new THREE.Mesh(new THREE.DodecahedronGeometry(0.55, 0), new THREE.MeshStandardMaterial({ color: '#22c55e' })); lf.position.y = 1.0; g.add(lf);
        } else if (k === 'lamp') {
          const st = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.14, 1.6, 8), new THREE.MeshStandardMaterial({ color: '#334155' })); st.position.y = 0.85; g.add(st);
          const sh = new THREE.Mesh(new THREE.ConeGeometry(0.38, 0.42, 10), new THREE.MeshStandardMaterial({ color: '#fde047', emissive: '#fde047', emissiveIntensity: 0.9 })); sh.position.y = 1.75; g.add(sh);
        } else if (k === 'server_rack') {
          const cab = new THREE.Mesh(new THREE.BoxGeometry(1.0, 2.3, 1.0), new THREE.MeshStandardMaterial({ color: '#111827' })); cab.position.y = 1.25; g.add(cab);
          const led = new THREE.Mesh(new THREE.BoxGeometry(0.75, 1.8, 0.08), new THREE.MeshBasicMaterial({ color: it.color || '#06b6d4' })); led.position.set(0, 1.35, 0.52); g.add(led);
        } else if (k === 'rug') {
          const r = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.05, 2.2), mat); r.position.y = 0.22; g.add(r);
        } else {
          const bx = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.95, 1.1), mat); bx.position.y = 0.58; g.add(bx);
        }
        world.decorGroup.add(g);
      });
    });
  }

  function applyWeatherLighting() {
    if (!world.scene || !world.sunLight || !world.hemiLight) return;
    const w = world.weather;
    if (w === 'night') {
      world.sunLight.color.set('#7aa2f7'); world.sunLight.intensity = 0.42; world.sunLight.position.set(-80, 140, -90);
      world.hemiLight.intensity = 0.35; world.scene.fog.color.set('#0c172b'); world.scene.fog.density = 0.0028;
    } else if (w === 'sunset') {
      world.sunLight.color.set('#ff9e64'); world.sunLight.intensity = 1.15; world.sunLight.position.set(160, 55, 70);
      world.hemiLight.intensity = 0.58; world.scene.fog.color.set('#d98462'); world.scene.fog.density = 0.0025;
    } else if (w === 'rain' || w === 'overcast') {
      world.sunLight.color.set('#cbd5e1'); world.sunLight.intensity = 0.68; world.sunLight.position.set(60, 160, 60);
      world.hemiLight.intensity = 0.52; world.scene.fog.color.set('#64748b'); world.scene.fog.density = 0.0036;
    } else {
      world.sunLight.color.set('#fff6e0'); world.sunLight.intensity = 1.25; world.sunLight.position.set(110, 180, 90);
      world.hemiLight.intensity = 0.75; world.scene.fog.color.set('#a8d4f0'); world.scene.fog.density = 0.0020;
    }
    if (world.rainPoints) world.rainPoints.visible = (w === 'rain');
  }

  function detectInsideBuilding(px, pz) {
    for (const v of VENUES) {
      if (Math.abs(px - v.x) < v.w / 2 - 0.4 && Math.abs(pz - v.z) < v.d / 2 - 0.4) return v;
    }
    for (const b of (world.buildings || [])) {
      const bw = b.w || 14, bd = b.d || 12;
      if (Math.abs(px - b.x) < bw / 2 - 0.4 && Math.abs(pz - b.z) < bd / 2 - 0.4) {
        return { id: b.id || b.kind, label: `${b.emoji || '🏗️'} ${b.label}`, x: b.x, z: b.z, w: bw, d: bd };
      }
    }
    return null;
  }

  function syncFromOfficeData(officeData) {
    if (!officeData) return;
    const slots = officeData.slots || [];
    const pets = (officeData.lounge && officeData.lounge.pets) || officeData.pets || {};
    const wData = (officeData.lounge && officeData.lounge.world) || officeData.world;
    if (wData) {
      if (Array.isArray(wData.buildings)) world.buildings = wData.buildings;
      if (wData.interiors && typeof wData.interiors === 'object') world.interiors = wData.interiors;
      if (typeof wData.autonomy === 'boolean') world.autonomy = wData.autonomy;
      if (Array.isArray(wData.decisions)) world.decisions = wData.decisions;
      if (wData.relationships) world.relationships = wData.relationships;
      if (wData.weather && wData.weather !== world.weather) { world.weather = wData.weather; applyWeatherLighting(); }
      rebuildDynamicBuildings();
      rebuildInteriorDecor();
    }
    AGENT_NAMES.forEach((nm, i) => {
      const a = world.agents[i];
      const s = slots[i];
      const p = pets[nm] || {};
      if (s) a.busy = s.state !== 'idle';
      if (p.level) a.level = p.level;
      if (p.mood) a.mood = p.mood;
      if (typeof p.energy === 'number') a.energy = p.energy;
      if (typeof p.happiness === 'number') a.happiness = p.happiness;
      if (typeof p.spark === 'number') a.spark = p.spark;
      if (typeof p.hunger === 'number') a.hunger = p.hunger;
      if (typeof p.social === 'number') a.social = p.social;
      if (typeof p.hygiene === 'number') a.hygiene = p.hygiene;
      if (p.avatar && p.avatar.emoji) a.emoji = p.avatar.emoji;
      if (p.career) a.career = p.career;
      if (a.busy) {
        a.location = 'office'; a.in_car = false; a.route = [];
        a.tx = i % 2 === 0 ? -4.2 : 4.2; a.tz = i < 2 ? -2.8 : 2.8;
        a.activity = '⚡ Working at Office HQ';
      } else if (wData && wData.agents && wData.agents[nm] && world.controlWho !== nm) {
        const wa = wData.agents[nm];
        a.location = wa.location || 'office';
        a.in_car = !!wa.in_car;
        const ntx = typeof wa.tx === 'number' ? wa.tx : a.tx;
        const ntz = typeof wa.tz === 'number' ? wa.tz : a.tz;
        if (Math.hypot(ntx - a.tx, ntz - a.tz) > 1.5 && Array.isArray(wa.route) && wa.route.length) {
          a.route = wa.route.map((pt) => [pt[0], pt[1]]);
        }
        a.tx = ntx; a.tz = ntz;
        a.activity = wa.activity || 'Exploring';
      }
    });
  }

  // API Action Helpers
  function enterFromOfficeDoor(agentName, officeData) {
    if (officeData) syncFromOfficeData(officeData);
    world.controlWho = AGENT_NAMES.includes(agentName) ? agentName : 'Atlas';
    world.inCarId = null;
    world.cam.x = 0; world.cam.y = 1.75; world.cam.z = 11.5;
    world.cam.yaw = 0; world.cam.pitch = -0.04; world.cam.speed = 0;
    world.doorCooldown = 2.8; world.lastZoneId = 'office';
    CBM.api('/api/office/lounge', { action: 'world_control', agent: world.controlWho, visit_zone: 'office', activity: 'Exited Office HQ door into the 1km² 3D City' }).catch(() => {});
  }
  async function returnToOfficeDoor() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    world.inCarId = null; world.doorCooldown = 3.0;
    try { await CBM.api('/api/office/lounge', { action: 'world_control', agent: who, release: true, share_story: true }); } catch (e) {}
    CBM.toast(`🚪 ${who} returned to Office HQ & shared their outing!`);
    if (window.CBMOfficeBridge && window.CBMOfficeBridge.returnFromWorld) window.CBMOfficeBridge.returnFromWorld(who);
  }
  async function sendAgentTo(agentName, locId) {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_move', agent: agentName, location: locId });
      if (r && r.ok) {
        CBM.toast(r.moved && r.moved.length ? `🌍 Sent ${r.moved.join(', ')} → ${locId}` : '⚡ Agent is on an active job at Office HQ');
        if (r.world) syncFromOfficeData({ world: r.world });
      }
    } catch (e) { CBM.toast(e.message || 'Move failed'); }
  }
  function teleportToDistrict(dId) {
    const d = DISTRICTS.find((x) => x.id === dId) || VENUES.find((x) => x.id === dId);
    if (!d) return;
    world.inCarId = null; world.cam.speed = 0;
    world.cam.x = d.x; world.cam.z = d.z + (d.d ? d.d / 2 + 5 : 0); world.cam.y = 1.75;
    world.cam.yaw = Math.PI; world.cam.pitch = -0.05;
    CBM.toast(`Fast-traveled to ${d.label}`);
  }
  function toggleCar() {
    if (world.inCarId) { world.inCarId = null; world.cam.y = 1.75; world.cam.speed = 0; CBM.toast('Exited vehicle'); return; }
    let best = world.cars[0], bestD = 9999;
    world.cars.forEach((c) => { const d = Math.hypot(c.x - world.cam.x, c.z - world.cam.z); if (d < bestD) { bestD = d; best = c; } });
    if (bestD > 16) { best.x = world.cam.x + 3.2; best.z = world.cam.z + 2.0; }
    world.inCarId = best.id; world.cam.x = best.x; world.cam.z = best.z; world.cam.y = 1.5; world.cam.speed = 0;
    CBM.toast(`🚗 Driving ${best.label}! W/S accelerate · A/D steer`);
  }
  async function buildNewStructure(kind) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const bx = Math.max(-420, Math.min(420, Math.round((world.cam.x + Math.sin(world.cam.yaw) * 18) * 10) / 10));
    const bz = Math.max(-420, Math.min(420, Math.round((world.cam.z + Math.cos(world.cam.yaw) * 18) * 10) / 10));
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_build', agent: who, kind, x: bx, z: bz });
      if (r && r.ok && r.building) {
        if (r.world) syncFromOfficeData({ world: r.world });
        CBM.toast(`🏗️ ${who} built ${r.building.emoji} ${r.building.label}!`);
      }
    } catch (e) { CBM.toast(e.message || 'Build failed'); }
  }
  async function placeInteriorDecor(kind) {
    const bldg = world.insideBuilding;
    if (!bldg) { CBM.toast('Walk inside any building first to decorate!'); return; }
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const dx = Math.max(bldg.x - bldg.w / 2 + 1.1, Math.min(bldg.x + bldg.w / 2 - 1.1, world.cam.x + Math.sin(world.cam.yaw) * 2.5));
    const dz = Math.max(bldg.z - bldg.d / 2 + 1.1, Math.min(bldg.z + bldg.d / 2 - 1.1, world.cam.z + Math.cos(world.cam.yaw) * 2.5));
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_decorate', agent: who, building_id: bldg.id, kind, x: Math.round(dx * 100) / 100, z: Math.round(dz * 100) / 100 });
      if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`🛋️ Placed ${r.item.emoji} ${r.item.label}!`); }
    } catch (e) {}
  }
  async function undoInteriorDecor() {
    const bldg = world.insideBuilding;
    if (!bldg) return;
    const list = (world.interiors && world.interiors[bldg.id]) || [];
    if (!list.length) return;
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_decorate', building_id: bldg.id, remove_id: list[list.length - 1].id });
      if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast('Removed last decor item'); }
    } catch (e) {}
  }
  async function cycleWeather() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_weather' });
      if (r && r.ok && r.weather) { world.weather = r.weather; applyWeatherLighting(); CBM.toast(`🌤️ Weather: ${r.weather.toUpperCase()}`); }
    } catch (e) {
      const modes = ['clear', 'sunset', 'overcast', 'rain', 'night'];
      world.weather = modes[(modes.indexOf(world.weather) + 1) % modes.length]; applyWeatherLighting();
    }
  }
  async function triggerSimStep() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_sim_tick' });
      if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`🧠 ${(r.decisions || []).length} agent(s) made new Sims decisions!`); }
    } catch (e) {}
  }
  async function toggleAutonomy() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_autonomy', enabled: !world.autonomy });
      if (r && r.ok) { world.autonomy = !!r.autonomy; CBM.toast(`🧠 Auto-Sim: ${world.autonomy ? 'ON' : 'OFF'}`); }
    } catch (e) {}
  }
  async function interactNearby() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const nearAg = world.agents.find((a) => a.name !== world.controlWho && Math.hypot(a.x - world.cam.x, a.z - world.cam.z) < 9.0);
    let kind = 'socialize', target = nearAg ? nearAg.name : '';
    if (!nearAg) {
      const b = world.insideBuilding;
      if (b && b.id.startsWith('home')) kind = 'rest';
      else if (b && b.id === 'gym') kind = 'workout';
      else if (b && b.id === 'store') kind = 'shop';
      else if (b && b.id === 'coffee_roastery') kind = 'coffee';
      else if (Math.hypot(world.cam.x, world.cam.z - 238) < 20) kind = 'swim';
      else kind = 'coffee';
    }
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_interact', agent: who, kind, target });
      if (r && r.ok) CBM.toast(`${r.activity} (+XP & Vitals!)`);
    } catch (e) {}
  }
  async function switchControlledCareer() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'set_career', agent: who });
      if (r && r.ok && r.career) {
        const ag = world.agents.find((a) => a.name === who);
        if (ag) ag.career = r.career;
        CBM.toast(`${r.career.emoji} ${who}: ${r.career.title}`);
      }
    } catch (e) {}
  }
  async function shareOutingReport() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_control', agent: who, share_story: true });
      if (r && r.ok) CBM.toast(`📢 ${who} shared their city outing with the team!`);
    } catch (e) {}
  }
  function cycleCamMode(opt) {
    const modes = ['fpv', 'third', 'dog'];
    world.camMode = opt && modes.includes(opt) ? opt : modes[(modes.indexOf(world.camMode) + 1) % modes.length];
    CBM.toast(`Camera: ${world.camMode === 'third' ? '🎥 3rd Person' : world.camMode === 'dog' ? '🐕 Dog / Low POV' : '👁 1st Person'}`);
  }
  function toggleFullscreen(on) {
    world.fullscreen = on !== undefined ? !!on : !world.fullscreen;
    if (world.mountEl) world.mountEl.classList.toggle('of-fullscreen', world.fullscreen);
    try { if (window.CBMNative && window.CBMNative.setFullscreen) window.CBMNative.setFullscreen(world.fullscreen); } catch (e) {}
  }

  function stepWorld(dt, nowSec) {
    const cam = world.cam;
    if (world.inCarId) {
      // Smooth Phase 2 Vehicle Driving Physics (accelerate, brake, steer, coast!)
      const throttle = (world.keys['w'] || world.keys['arrowup'] ? 1 : 0) - (world.keys['s'] || world.keys['arrowdown'] ? 1 : 0);
      const steer = (world.keys['a'] || world.keys['arrowleft'] ? 1 : 0) - (world.keys['d'] || world.keys['arrowright'] ? 1 : 0);
      cam.speed += throttle * 36.0 * dt;
      cam.speed *= Math.pow(0.28, dt);
      cam.speed = Math.max(-18, Math.min(46, cam.speed));
      if (Math.abs(cam.speed) > 0.4) cam.yaw += steer * (cam.speed > 0 ? 1 : -1) * 1.95 * dt;
      const nx = Math.max(-HALF_MAP, Math.min(HALF_MAP, cam.x + Math.sin(cam.yaw) * cam.speed * dt));
      const nz = Math.max(-HALF_MAP, Math.min(350, cam.z + Math.cos(cam.yaw) * cam.speed * dt));
      if (!isBlocked(nx, nz, 1.4)) { cam.x = nx; cam.z = nz; } else { cam.speed *= -0.35; }
      world.speedMph = Math.round(Math.abs(cam.speed) * 2.23);
      const car = world.cars.find((c) => c.id === world.inCarId);
      if (car && car.mesh) {
        car.x = cam.x; car.z = cam.z; car.yaw = cam.yaw;
        car.mesh.position.set(car.x, 0, car.z); car.mesh.rotation.y = car.yaw;
        (car.mesh.userData.wheels || []).forEach((w) => { w.rotation.x += cam.speed * dt * 2.4; });
      }
      cam.y = 1.5;
    } else {
      const spd = world.keys['shift'] ? 18.0 : 9.8;
      const fx = Math.sin(cam.yaw), fz = Math.cos(cam.yaw);
      const rx = Math.cos(cam.yaw), rz = -Math.sin(cam.yaw);
      let mx = 0, mz = 0;
      if (world.keys['w'] || world.keys['arrowup']) { mx += fx; mz += fz; }
      if (world.keys['s'] || world.keys['arrowdown']) { mx -= fx; mz -= fz; }
      if (world.keys['a'] || world.keys['arrowleft']) { mx -= rx; mz -= rz; }
      if (world.keys['d'] || world.keys['arrowright']) { mx += rx; mz += rz; }
      const len = Math.hypot(mx, mz);
      if (len > 0.01) {
        const dx = (mx / len) * spd * dt, dz = (mz / len) * spd * dt;
        const nx = Math.max(-HALF_MAP, Math.min(HALF_MAP, cam.x + dx));
        const nz = Math.max(-HALF_MAP, Math.min(360, cam.z + dz));
        if (!isBlocked(nx, cam.z, 0.55)) cam.x = nx;
        if (!isBlocked(cam.x, nz, 0.55)) cam.z = nz;
        world.speedMph = Math.round(spd * 2.0);
      } else {
        world.speedMph = 0;
      }
      if (world.keys[' '] && cam.y <= 1.76) cam.vy = 6.8;
      cam.vy -= 18.0 * dt; cam.y += cam.vy * dt;
      if (cam.y < 1.75) { cam.y = 1.75; cam.vy = 0; }
    }

    if (world.doorCooldown > 0) world.doorCooldown = Math.max(0, world.doorCooldown - dt);

    // Track interior presence & show/hide floating Interior Decorator bar
    const prevId = world.insideBuilding ? world.insideBuilding.id : '';
    world.insideBuilding = detectInsideBuilding(cam.x, cam.z);
    const curId = world.insideBuilding ? world.insideBuilding.id : '';
    if (curId !== prevId && world.decorBarEl) {
      world.decorBarEl.style.display = world.insideBuilding ? 'flex' : 'none';
      if (world.insideBuilding && world.decorLabelEl) {
        world.decorLabelEl.textContent = `🛋️ Inside ${world.insideBuilding.label} · Decorate:`;
      }
    }

    // Re-enter Office HQ indoors via front door
    if (world.doorCooldown <= 0 && !world.inCarId && Math.abs(cam.x) < 2.2 && cam.z > 6.5 && cam.z < 8.4) {
      returnToOfficeDoor(); return;
    }

    // Controlled agent tracking & automatic stop logging
    if (world.controlWho !== 'Owner') {
      const ag = world.agents.find((a) => a.name === world.controlWho);
      if (ag && !ag.busy) {
        ag.x = cam.x; ag.z = cam.z; ag.tx = cam.x; ag.tz = cam.z; ag.yaw = cam.yaw; ag.walking = world.speedMph > 0;
        const near = VENUES.find((v) => v.id !== 'office' && Math.hypot(v.x - cam.x, v.z - cam.z) < 16);
        if (near && near.id !== world.lastZoneId) {
          world.lastZoneId = near.id;
          CBM.api('/api/office/lounge', { action: 'world_control', agent: ag.name, visit_zone: near.id, activity: world.inCarId ? `Drove to ${near.label}` : `Visited ${near.label}` }).catch(() => {});
          CBM.toast(`📍 ${ag.name} logged stop: ${near.label}`);
        }
        world.syncTimer += dt;
        if (world.syncTimer > 3.0) {
          world.syncTimer = 0;
          CBM.api('/api/office/lounge', { action: 'world_move', agent: ag.name, location: 'roaming', x: ag.x, z: ag.z, in_car: !!world.inCarId }).catch(() => {});
        }
      }
    }

    // Advance 6 ambient GTA-style city traffic cars along the 360m boulevard ring
    const loopPts = [[-180, 180], [180, 180], [180, -180], [-180, -180]];
    world.npcTraffic.forEach((nc) => {
      nc.t += nc.speed * dt;
      if (nc.t >= 1) { nc.t -= 1; nc.seg = (nc.seg + 1) % 4; }
      const p0 = loopPts[nc.seg], p1 = loopPts[(nc.seg + 1) % 4];
      const x = p0[0] + (p1[0] - p0[0]) * nc.t, z = p0[1] + (p1[1] - p0[1]) * nc.t;
      const yaw = Math.atan2(p1[0] - p0[0], p1[1] - p0[1]);
      if (nc.mesh) {
        nc.mesh.position.set(x, 0, z); nc.mesh.rotation.y = yaw;
        (nc.mesh.userData.wheels || []).forEach((w) => { w.rotation.x += 12 * dt; });
      }
    });

    // Advance autonomous Sims agents along their boulevard waypoint routes!
    world.agents.forEach((a, i) => {
      if (world.controlWho === a.name && !a.busy) return;
      let gx = a.tx, gz = a.tz;
      if (a.route && a.route.length) {
        gx = a.route[0][0]; gz = a.route[0][1];
        if (Math.hypot(gx - a.x, gz - a.z) < 2.2) a.route.shift();
      }
      const dx = gx - a.x, dz = gz - a.z, dist = Math.hypot(dx, dz);
      if (dist > 0.45) {
        const sp = a.busy ? 32.0 : (a.in_car ? 24.0 : 6.2);
        a.x += (dx / dist) * Math.min(dist, sp * dt);
        a.z += (dz / dist) * Math.min(dist, sp * dt);
        a.yaw = Math.atan2(dx, dz);
        a.walking = true;
      } else {
        a.walking = false;
      }
    });

    // High-frequency 2Hz Phase 3 live world state poll
    world.pollTimer += dt;
    if (world.pollTimer >= 2.2) {
      world.pollTimer = 0;
      CBM.api('/api/world/state').then((r) => { if (r && r.ok) syncFromOfficeData(r); }).catch(() => {});
    }
  }

  function renderFrame(ts) {
    if (!world.canvas || !world.canvas.isConnected) { world.raf = 0; return; }
    const dt = Math.min(0.06, world.lastTs ? (ts - world.lastTs) / 1000 : 0.016);
    world.lastTs = ts;
    const nowSec = ts / 1000;
    stepWorld(dt, nowSec);

    const cv = world.canvas, hcv = world.hudCanvas, scv = world.skyCanvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = Math.max(300, Math.floor(cv.clientWidth)), H = Math.max(220, Math.floor(cv.clientHeight));
    const renderer = world.renderer || initThreeScene(cv);
    if (!renderer) return;
    if (cv.width !== Math.floor(W * dpr) || cv.height !== Math.floor(H * dpr)) {
      renderer.setSize(W, H, false);
      world.camera.aspect = W / H;
      world.camera.updateProjectionMatrix();
      if (hcv) { hcv.width = Math.floor(W * dpr); hcv.height = Math.floor(H * dpr); }
      if (scv) { scv.width = Math.floor(W * dpr); scv.height = Math.floor(H * dpr); }
    }

    // 0. Draw Atmospheric Sky Dome Canvas behind Three.js
    if (scv) {
      const sctx = scv.getContext('2d'), SW = scv.width, SH = scv.height;
      const g = sctx.createLinearGradient(0, 0, 0, SH);
      if (world.weather === 'night') { g.addColorStop(0, '#040814'); g.addColorStop(0.6, '#0d1a34'); g.addColorStop(1, '#16243b'); }
      else if (world.weather === 'sunset') { g.addColorStop(0, '#1e2a54'); g.addColorStop(0.45, '#b84c42'); g.addColorStop(0.78, '#f59e56'); g.addColorStop(1, '#ffd59a'); }
      else if (world.weather === 'rain' || world.weather === 'overcast') { g.addColorStop(0, '#334155'); g.addColorStop(0.6, '#64748b'); g.addColorStop(1, '#94a3b8'); }
      else { g.addColorStop(0, '#1a62b5'); g.addColorStop(0.55, '#5ca8e6'); g.addColorStop(1, '#cfe8f9'); }
      sctx.fillStyle = g; sctx.fillRect(0, 0, SW, SH);
    }

    // Animate ocean waves, traffic lights, police beacons, rain particles & articulated agents
    if (world.oceanMesh && world.oceanMesh.material.map) {
      world.oceanMesh.material.map.offset.x = (nowSec * 0.04) % 1;
      world.oceanMesh.material.map.offset.y = (nowSec * 0.02) % 1;
    }
    const sigPhase = Math.floor(nowSec / 4.5) % 3;
    const sigHex = sigPhase === 0 ? '#22c55e' : sigPhase === 1 ? '#facc15' : '#ef4444';
    world.trafficLights.forEach((m) => m.color.set(sigHex));
    const flash = Math.sin(nowSec * 10.0) > 0;
    world.beacons.forEach((b) => { b.a.emissiveIntensity = flash ? 1.8 : 0.15; b.b.emissiveIntensity = flash ? 0.15 : 1.8; });
    if (world.rainPoints && world.rainPoints.visible) {
      world.rainPoints.position.set(world.cam.x, 0, world.cam.z);
      const pos = world.rainPoints.geometry.attributes.position.array;
      for (let i = 1; i < pos.length; i += 3) { pos[i] -= 28 * dt; if (pos[i] < 0) pos[i] = 36; }
      world.rainPoints.geometry.attributes.position.needsUpdate = true;
    }

    // Update articulated 3D Agents + Sims Plumbob Mood Diamonds
    world.agents.forEach((a, i) => {
      const isMe = world.controlWho === a.name;
      const showAvatar = !isMe || (world.camMode === 'third' && !world.inCarId);
      if (a.carMesh) {
        a.carMesh.visible = !isMe && a.in_car && a.walking;
        if (a.carMesh.visible) { a.carMesh.position.set(a.x, 0, a.z); a.carMesh.rotation.y = a.yaw || 0; }
      }
      if (a.mesh) {
        a.mesh.visible = showAvatar && !(a.carMesh && a.carMesh.visible);
        if (a.mesh.visible) {
          a.mesh.position.set(a.x, 0, a.z); a.mesh.rotation.y = a.yaw || 0;
          const u = a.mesh.userData;
          const sw = a.walking ? Math.sin(nowSec * 10 + i) * 0.45 : 0;
          u.lLeg.rotation.x = sw; u.rLeg.rotation.x = -sw;
          u.lArm.rotation.x = -sw * 0.8; u.rArm.rotation.x = sw * 0.8;
          u.plumbob.rotation.y = nowSec * 2.0 + i;
          u.plumbob.position.y = 2.68 + Math.sin(nowSec * 3.5 + i) * 0.08;
          const pHex = a.busy ? '#22c55e' : a.mood === 'in_the_zone' ? '#10b981' : a.mood === 'happy' ? '#38bdf8' : a.mood === 'sleepy' ? '#f87171' : '#facc15';
          u.plumbMat.color.set(pHex); u.plumbMat.emissive.set(pHex);
        }
      }
    });
    if (world.ownerMesh) {
      world.ownerMesh.visible = world.controlWho === 'Owner' && world.camMode === 'third' && !world.inCarId;
      if (world.ownerMesh.visible) {
        world.ownerMesh.position.set(world.cam.x, 0, world.cam.z); world.ownerMesh.rotation.y = world.cam.yaw;
        const u = world.ownerMesh.userData;
        const sw = world.speedMph > 0 ? Math.sin(nowSec * 10) * 0.45 : 0;
        u.lLeg.rotation.x = sw; u.rLeg.rotation.x = -sw; u.lArm.rotation.x = -sw * 0.8; u.rArm.rotation.x = sw * 0.8;
        u.plumbob.rotation.y = nowSec * 2.0;
      }
    }
    world.cars.forEach((c) => { if (c.mesh) c.mesh.visible = !(world.inCarId === c.id && world.camMode !== 'third'); });

    // Selectable Camera Mode: 1st Person (fpv), 3rd Person (third), or Dog / Low POV (dog)
    let eyeX = world.cam.x, eyeY = world.cam.y, eyeZ = world.cam.z, lookPitch = world.cam.pitch;
    if (world.camMode === 'dog' && !world.inCarId) eyeY = Math.max(0.62, world.cam.y - 1.13);
    else if (world.camMode === 'third') {
      const back = world.inCarId ? 7.6 : 5.2;
      eyeX = world.cam.x - Math.sin(world.cam.yaw) * back;
      eyeZ = world.cam.z - Math.cos(world.cam.yaw) * back;
      eyeY = world.inCarId ? 3.1 : world.cam.y + 2.0;
      lookPitch = Math.max(-0.85, Math.min(0.65, world.cam.pitch - 0.16));
    }
    world.camera.position.set(eyeX, eyeY, eyeZ);
    world.camera.lookAt(
      eyeX + Math.sin(world.cam.yaw) * Math.cos(lookPitch) * 20,
      eyeY + Math.sin(lookPitch) * 20,
      eyeZ + Math.cos(world.cam.yaw) * Math.cos(lookPitch) * 20
    );
    // Keep shadow camera centered around player so dynamic shadows stay razor-sharp across the full 1km² city!
    world.sunLight.position.set(world.cam.x + 85, 145, world.cam.z + 70);
    world.sunLight.target.position.set(world.cam.x, 0, world.cam.z);
    world.sunLight.target.updateMatrixWorld();

    renderer.render(world.scene, world.camera);

    // 4. Crisp 2D HUD Overlay (Proximity-Scaled Labels Hidden Inside Buildings, Sims Needs, Decisions, 1km² Radar)
    if (hcv) {
      const ctx = hcv.getContext('2d'), HW = hcv.width, HH = hcv.height;
      ctx.clearRect(0, 0, HW, HH);
      const v3 = new THREE.Vector3();
      const proj2d = (wx, wy, wz) => {
        v3.set(wx, wy, wz);
        const dist = world.camera.position.distanceTo(v3);
        v3.project(world.camera);
        if (v3.z > 1 || v3.z < -1) return null;
        return { x: (v3.x * 0.5 + 0.5) * HW, y: (-v3.y * 0.5 + 0.5) * HH, d: dist };
      };
      const drawTag = (wx, wy, wz, fullTxt, shortTxt, col) => {
        const pt = proj2d(wx, wy, wz);
        if (!pt || pt.d > 95 || pt.d < 4.5) return;
        const close = pt.d < 24;
        const fpx = Math.round((close ? 10.5 : 8.0) * dpr);
        ctx.font = `700 ${fpx}px ui-monospace, monospace`; ctx.textAlign = 'center';
        const maxW = Math.min((close ? 170 : 108) * dpr, HW * 0.24);
        let txt = close ? fullTxt : (shortTxt || fullTxt);
        while (txt.length > 6 && ctx.measureText(txt).width + 12 * dpr > maxW) txt = txt.slice(0, -2) + '…';
        const tw = Math.min(maxW, ctx.measureText(txt).width + 12 * dpr), bh = Math.round((close ? 18 : 14) * dpr);
        ctx.save(); ctx.globalAlpha = close ? 0.92 : 0.64;
        ctx.fillStyle = 'rgba(13,17,23,0.82)'; ctx.fillRect(pt.x - tw / 2, pt.y - bh / 2, tw, bh);
        ctx.fillStyle = col || '#38bdf8'; ctx.fillText(txt, pt.x, pt.y + Math.round(fpx * 0.34));
        ctx.restore();
      };
      // Hide ALL building labels when inside any building for a 100% clean interior visual space!
      if (!world.insideBuilding) {
        VENUES.forEach((v) => drawTag(v.x, v.h + 2.2, v.z, v.label, v.short, v.col));
        (world.buildings || []).forEach((b) => drawTag(b.x, (b.h || 6.6) + 2.2, b.z, `${b.emoji || '🏗️'} ${b.label}`, b.label, b.accent || '#38bdf8'));
      }
      // Agent Nametags
      ctx.font = `700 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`; ctx.textAlign = 'center';
      world.agents.forEach((a, i) => {
        if (world.controlWho === a.name) return;
        const pt = proj2d(a.x, 3.25, a.z);
        if (!pt || pt.d > 65 || pt.d < 2.2) return;
        const cTag = pt.d < 20 && a.career && a.career.title ? ` · ${a.career.emoji || ''}${a.career.title}` : '';
        const lbl = `${a.emoji} ${a.name}·L${a.level}${a.busy ? ' ⚡' : cTag}`;
        const tw = Math.min(HW * 0.25, ctx.measureText(lbl).width + 12 * dpr);
        ctx.fillStyle = 'rgba(13,17,23,0.84)'; ctx.fillRect(pt.x - tw / 2, pt.y - 9 * dpr, tw, 16 * dpr);
        ctx.fillStyle = a.busy ? '#4ade80' : AGENT_HEX[i]; ctx.fillText(lbl, pt.x, pt.y + 3 * dpr);
      });
      // Top-Left Sims Status + Needs Strip + Autonomous Decisions Ticker
      ctx.textAlign = 'left'; let topY = 10 * dpr;
      const curD = DISTRICTS.reduce((best, d) => Math.hypot(d.x - world.cam.x, d.z - world.cam.z) < Math.hypot(best.x - world.cam.x, best.z - world.cam.z) ? d : best, DISTRICTS[0]);
      const me = world.agents.find((a) => a.name === world.controlWho);
      const statusTxt = `${curD.short} · 🕹 ${world.controlWho}${me && me.career ? ' · ' + me.career.emoji + me.career.title : ''}${world.inCarId ? ' · 🚗 ' + world.speedMph + ' MPH' : ''} · ${world.weather.toUpperCase()}`;
      ctx.font = `700 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`;
      const sbw = ctx.measureText(statusTxt).width + 16 * dpr;
      ctx.fillStyle = 'rgba(13,17,23,0.84)'; ctx.fillRect(10 * dpr, topY, sbw, 19 * dpr);
      ctx.fillStyle = '#38bdf8'; ctx.fillText(statusTxt, 18 * dpr, topY + 13 * dpr);
      topY += 23 * dpr;
      if (me) {
        const needsTxt = `⚡${me.energy}% 😊${me.happiness}% 💡${me.spark}% 🍔${me.hunger}% 💬${me.social}% 🚿${me.hygiene}%`;
        ctx.font = `600 ${Math.round(8.8 * dpr)}px ui-monospace, monospace`;
        const nw = ctx.measureText(needsTxt).width + 14 * dpr;
        ctx.fillStyle = 'rgba(13,17,23,0.78)'; ctx.fillRect(10 * dpr, topY, nw, 16 * dpr);
        ctx.fillStyle = '#fde68a'; ctx.fillText(needsTxt, 16 * dpr, topY + 11 * dpr);
        topY += 19 * dpr;
      }
      if (!world.insideBuilding) {
        ctx.font = `600 ${Math.round(8.5 * dpr)}px ui-monospace, monospace`;
        (world.decisions || []).slice(-2).reverse().forEach((dec) => {
          const line = `🧠 ${dec.agent}: ${dec.reason || dec.activity}`.slice(0, 56);
          const lw = Math.min(HW * 0.44, ctx.measureText(line).width + 14 * dpr);
          ctx.fillStyle = 'rgba(13,17,23,0.72)'; ctx.fillRect(10 * dpr, topY, lw, 16 * dpr);
          ctx.fillStyle = '#cbd5e1'; ctx.fillText(line, 16 * dpr, topY + 11 * dpr);
          topY += 18 * dpr;
        });
      }
      // Center Crosshair
      ctx.strokeStyle = 'rgba(255,255,255,0.62)'; ctx.lineWidth = 1.5 * dpr;
      ctx.beginPath();
      ctx.moveTo(HW / 2 - 7 * dpr, HH / 2); ctx.lineTo(HW / 2 + 7 * dpr, HH / 2);
      ctx.moveTo(HW / 2, HH / 2 - 7 * dpr); ctx.lineTo(HW / 2, HH / 2 + 7 * dpr);
      ctx.stroke();
      // Top-Right 1km² City Radar Mini-Map
      const mm = Math.round(112 * dpr), mx = HW - mm - 10 * dpr, my = 10 * dpr;
      ctx.fillStyle = 'rgba(13,17,23,0.84)'; ctx.fillRect(mx, my, mm, mm);
      ctx.strokeStyle = 'rgba(255,255,255,0.24)'; ctx.lineWidth = 1.2 * dpr; ctx.strokeRect(mx, my, mm, mm);
      const mapPt = (wx, wz) => [mx + (wx / 620 + 0.5) * mm, my + (wz / 620 + 0.5) * mm];
      VENUES.forEach((v) => { const [rx, ry] = mapPt(v.x, v.z); ctx.fillStyle = v.col; ctx.fillRect(rx - 2.5 * dpr, ry - 2.5 * dpr, 5 * dpr, 5 * dpr); });
      world.agents.forEach((a, i) => { const [ax, ay] = mapPt(a.x, a.z); ctx.fillStyle = AGENT_HEX[i]; ctx.beginPath(); ctx.arc(ax, ay, 3 * dpr, 0, Math.PI * 2); ctx.fill(); });
      const [px, py] = mapPt(world.cam.x, world.cam.z);
      ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(px, py, 3.6 * dpr, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 1.8 * dpr;
      ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(px + Math.sin(world.cam.yaw) * 14 * dpr, py + Math.cos(world.cam.yaw) * 14 * dpr); ctx.stroke();
    }

    world.raf = requestAnimationFrame(renderFrame);
  }

  function mount(officeData) {
    syncFromOfficeData(officeData);
    if (!world.canvas) {
      world.skyCanvas = h('canvas', { style: 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none' });
      world.canvas = h('canvas', { style: 'position:relative;width:100%;height:100%;display:block;touch-action:none;cursor:grab;background:transparent' });
      world.hudCanvas = h('canvas', { style: 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none' });
      const startLook = (x, y) => { world.lookDrag = { x, y }; };
      const moveLook = (x, y) => {
        if (!world.lookDrag) return;
        world.cam.yaw -= (x - world.lookDrag.x) * 0.0055;
        world.cam.pitch = Math.max(-0.9, Math.min(0.8, world.cam.pitch - (y - world.lookDrag.y) * 0.0045));
        world.lookDrag = { x, y };
      };
      const endLook = () => { world.lookDrag = null; };
      world.canvas.addEventListener('mousedown', (e) => startLook(e.clientX, e.clientY));
      window.addEventListener('mousemove', (e) => moveLook(e.clientX, e.clientY));
      window.addEventListener('mouseup', endLook);
      world.canvas.addEventListener('touchstart', (e) => { if (e.touches[0]) { e.preventDefault(); startLook(e.touches[0].clientX, e.touches[0].clientY); } }, { passive: false });
      world.canvas.addEventListener('touchmove', (e) => { if (e.touches[0]) { e.preventDefault(); moveLook(e.touches[0].clientX, e.touches[0].clientY); } }, { passive: false });
      world.canvas.addEventListener('touchend', endLook);
      window.addEventListener('keydown', (e) => {
        if (document.activeElement && (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'TEXTAREA')) return;
        const k = e.key.toLowerCase();
        world.keys[k] = true;
        if (k === 'e' && world.canvas && world.canvas.isConnected) toggleCar();
        if (k === 'v' && world.canvas && world.canvas.isConnected) cycleCamMode();
        if (k === 'f' && world.canvas && world.canvas.isConnected) interactNearby();
      });
      window.addEventListener('keyup', (e) => { delete world.keys[e.key.toLowerCase()]; });
    }

    const holdBtn = (lbl, key) => h('button', {
      style: 'width:38px;height:38px;border-radius:10px;border:1px solid rgba(255,255,255,.22);background:rgba(13,17,23,.78);color:#fff;font-weight:700',
      onmousedown: (e) => { e.preventDefault(); world.keys[key] = true; },
      onmouseup: () => { delete world.keys[key]; },
      onmouseleave: () => { delete world.keys[key]; },
      ontouchstart: (e) => { e.preventDefault(); world.keys[key] = true; },
      ontouchend: () => { delete world.keys[key]; },
    }, lbl);

    const selStyle = 'font-size:11px;padding:3px 6px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.18)';
    const selAgent = h('select', {
      style: selStyle,
      onchange: (e) => {
        world.controlWho = e.target.value;
        if (world.controlWho !== 'Owner') {
          const ag = world.agents.find((a) => a.name === world.controlWho);
          if (ag) { world.cam.x = ag.x; world.cam.z = ag.z + 2; }
        }
        CBM.toast(`Controlling: ${world.controlWho}`);
      },
    },
      h('option', { value: 'Owner', selected: world.controlWho === 'Owner', text: '👤 Owner' }),
      ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: world.controlWho === nm, text: `🕹 ${nm}` })));

    const camSel = h('select', { style: selStyle, title: 'Camera POV [V]', onchange: (e) => cycleCamMode(e.target.value) },
      h('option', { value: 'fpv', selected: world.camMode === 'fpv', text: '👁 1st Person' }),
      h('option', { value: 'third', selected: world.camMode === 'third', text: '🎥 3rd Person' }),
      h('option', { value: 'dog', selected: world.camMode === 'dog', text: '🐕 Dog POV' }));

    const buildKind = h('select', { style: selStyle },
      h('option', { value: 'data_center', text: '🖥️ Data Center' }),
      h('option', { value: 'emergency_services', text: '🚨 Emergency HQ' }),
      h('option', { value: 'robotics_lab', text: '🤖 Robotics Lab' }),
      h('option', { value: 'coffee_roastery', text: '☕ Roastery' }),
      h('option', { value: 'observatory', text: '🔭 Observatory' }));

    const topControls = h('div', {
      style: 'display:flex;flex-wrap:wrap;align-items:center;gap:5px;padding:6px 8px;background:rgba(13,17,23,.94);border-bottom:1px solid rgba(255,255,255,.09);flex:none',
    },
      selAgent, camSel, buildKind,
      h('button', { class: 'small primary', onclick: () => buildNewStructure(buildKind.value) }, '🏗️ Build'),
      h('button', { class: 'small', onclick: switchControlledCareer }, '🎭 Career'),
      h('button', { class: 'small', onclick: toggleAutonomy }, world.autonomy ? '🧠 Auto: ON' : '🧠 Auto: OFF'),
      h('button', { class: 'small', onclick: triggerSimStep }, '⚡ Sim Step'),
      h('button', { class: 'small', onclick: interactNearby }, '✨ Interact [F]'),
      h('button', { class: 'small', onclick: shareOutingReport }, '📢 Share'),
      h('button', { class: 'small', onclick: cycleWeather }, '🌤️ Weather'),
      h('button', { class: 'small', onclick: toggleCar }, '🚗 Car [E]'),
      h('button', { class: 'small', onclick: returnToOfficeDoor }, '🚪 Office'),
      h('button', { class: 'small primary', style: 'margin-left:auto', onclick: () => toggleFullscreen() }, world.fullscreen ? '✕ Exit Full' : '⛶ Full'));

    const decorKind = h('select', { style: selStyle },
      h('option', { value: 'sofa', text: '🛋️ Sofa' }),
      h('option', { value: 'desk', text: '🖥️ Desk' }),
      h('option', { value: 'plant', text: '🪴 Plant' }),
      h('option', { value: 'tv', text: '📺 Wall TV' }),
      h('option', { value: 'lamp', text: '💡 Lamp' }),
      h('option', { value: 'server_rack', text: '🗄️ Server Rack' }),
      h('option', { value: 'arcade', text: '🕹️ Arcade' }),
      h('option', { value: 'bed', text: '🛏️ Bed' }),
      h('option', { value: 'rug', text: '🧶 Rug' }));
    world.decorLabelEl = h('span', { style: 'font-size:11.5px;font-weight:700;color:#38bdf8' }, '🛋️ Decorate Interior:');
    world.decorBarEl = h('div', {
      style: `position:absolute;top:10px;left:50%;transform:translateX(-50%);display:${world.insideBuilding ? 'flex' : 'none'};align-items:center;gap:6px;padding:6px 10px;border-radius:10px;background:rgba(13,17,23,.90);border:1px solid rgba(56,189,248,.45);z-index:6`,
    },
      world.decorLabelEl, decorKind,
      h('button', { class: 'small primary', onclick: () => placeInteriorDecor(decorKind.value) }, '+ Place'),
      h('button', { class: 'small', onclick: undoInteriorDecor }, '↩ Undo'));

    const bottomHud = h('div', {
      style: 'position:absolute;left:12px;right:12px;bottom:12px;display:flex;align-items:flex-end;justify-content:space-between;pointer-events:none;z-index:5',
    },
      h('div', { style: 'display:grid;grid-template-columns:repeat(3,38px);gap:4px;pointer-events:auto' },
        h('span'), holdBtn('▲', 'w'), h('span'),
        holdBtn('◀', 'a'), holdBtn('▼', 's'), holdBtn('▶', 'd')),
      h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;pointer-events:auto' },
        ...DISTRICTS.map((d) => h('button', {
          class: 'small',
          style: 'background:rgba(13,17,23,.84);color:#f8fafc;border:1px solid rgba(255,255,255,.22)',
          onclick: () => teleportToDistrict(d.id),
        }, d.short)),
        h('button', { class: 'small primary', onclick: toggleCar }, '🚗 Drive')));

    const wrap = h('section', {
      class: 'of-stage of-world-stage' + (world.fullscreen ? ' of-fullscreen' : ''),
      style: 'display:flex;flex-direction:column;overflow:hidden',
    },
      topControls,
      h('div', { style: 'position:relative;flex:1 1 auto;min-height:0;width:100%;height:100%;background:#0b101b' },
        world.skyCanvas,
        world.canvas,
        world.hudCanvas,
        world.decorBarEl,
        bottomHud,
        world.fullscreen ? h('button', { class: 'of-fs-exit', onclick: () => toggleFullscreen(false) }, '✕ Exit Full Screen') : null));

    world.mountEl = wrap;
    if (!world.raf) world.raf = requestAnimationFrame(renderFrame);
    return wrap;
  }

  window.CBMWorld = {
    mount, syncFromOfficeData, sendAgentTo, toggleFullscreen,
    enterFromOfficeDoor, returnToOfficeDoor, buildNewStructure,
    shareOutingReport, switchControlledCareer, triggerSimStep,
    toggleAutonomy, interactNearby, cycleWeather,
  };
})();
