'use strict';
/* Dispatch 1km² Vice-Coast Open World & Multi-Agent Social Metaverse (web/world.js)
   Powered by locally bundled Three.js (zero CDN dependency):
   - Vice-Coast PBR Visuals: Dynamic wet-asphalt reflections, ACES Filmic exposure, PCF soft shadows,
     ocean specular waves, 15 canonical walk-in venues, 10 procedural 3D outdoor asset types, & 3D mission beacons.
   - Autonomous Agent City-Building: Live sync of buildings, 3D props, shader presets, missions & rulesets.
   - Multi-User Agent Social Space: Visiting external agents (`@owner_handle`) rendered in 3D + Social Media Feed.
   - Mobile-Optimized Game Controls: Independent multi-touch virtual analog thumbstick (left thumb) +
     simultaneous free-look camera drag (right thumb), ergonomic circular action cluster, and glass drawers. */
(function () {
  const CBM = window.CBM;
  const THREE = window.THREE;
  if (!CBM || !THREE) return;
  const h = CBM.h;

  const AGENT_NAMES = ['Atlas', 'Nova', 'Koda', 'Vega'];
  const AGENT_HEX = ['#58a6ff', '#a371f7', '#3fb950', '#d97757'];
  const HALF_MAP = 460;

  const DISTRICTS = [
    { id: 'downtown', zone: 'business', label: '🏙️ Downtown Business District', short: '🏙️ Business Dist.', x: -18, z: 34, col: '#d97757' },
    { id: 'tech_park', zone: 'business', label: '🖥️ Metro Tech & Enterprise Corridor', short: '🖥️ Tech Corridor', x: 114, z: -28, col: '#38bdf8' },
    { id: 'suburbs', zone: 'residential', label: '🏡 Shenandoah Residential Area', short: '🏡 Residential', x: -332, z: 40, col: '#f59e0b' },
    { id: 'coast', zone: 'civic_waterfront', label: '🌊 Bayfront & Harbor Promenade', short: '🌊 Bayfront', x: -18, z: 116, col: '#22d3ee' },
    { id: 'hills', zone: 'civic_waterfront', label: '🏛️ Civic Center & Museum Park', short: '🏛️ Civic Park', x: 118, z: -110, col: '#3fb950' },
  ];

  const VENUES = [
    // Business & Commercial District (offices, retail, engineering labs — strictly clear of all street carriageways)
    { id: 'office', zone: 'business', address: '100 Brickell Financial Plaza', label: '🏢 Dispatch Office HQ', short: '🏢 Office HQ', x: -18, z: 22, w: 18, h: 7.4, d: 15, door: 'south', col: '#d97757', wall: '#283040', style: 'office' },
    { id: 'store', zone: 'business', address: '136 Brickell Commercial Row', label: '🛒 Brickell Market Plaza', short: '🛒 Market', x: 18, z: 22, w: 16, h: 6.2, d: 13, door: 'south', col: '#38bdf8', wall: '#222b3a', style: 'store' },
    { id: 'coffee_roastery', zone: 'business', address: '108 Financial Plaza St', label: '☕ Cornerstone Roastery', short: '☕ Roastery', x: -58, z: 22, w: 13, h: 5.2, d: 11, door: 'south', col: '#f59e0b', wall: '#7c4333', style: 'coffee' },
    { id: 'gym', zone: 'business', address: '125 Financial Plaza St', label: '🏋️ Downtown Athletic Club', short: '🏋️ Athletic', x: -58, z: -16, w: 16, h: 6.4, d: 13, door: 'north', col: '#3fb950', wall: '#525866', style: 'gym' },
    { id: 'data_center', zone: 'business', address: '210 Metro Tech Corridor', label: '🖥️ Enterprise Data Center', short: '🖥️ Data Center', x: 96, z: -16, w: 18, h: 7.8, d: 14, door: 'north', col: '#38bdf8', wall: '#1a2332', style: 'data_center' },
    { id: 'robotics_lab', zone: 'business', address: '238 Metro Tech Corridor', label: '🤖 ScrapWired Robotics Lab', short: '🤖 Robotics', x: 132, z: -16, w: 15, h: 6.4, d: 13, door: 'north', col: '#a855f7', wall: '#27272a', style: 'robotics' },
    // Civic & Waterfront Promenade District
    { id: 'social_plaza', zone: 'civic_waterfront', address: '400 Bayfront Promenade', label: '🌐 Explorer Social Plaza', short: '🌐 Social Plaza', x: -18, z: 102, w: 22, h: 5.8, d: 16, door: 'south', col: '#f472b6', wall: '#1f1633', style: 'social' },
    { id: 'pool', zone: 'civic_waterfront', address: '440 Bayfront Walk', label: '🏊 Bayfront Aquatic Club', short: '🏊 Aquatic', x: 96, z: 102, w: 16, h: 4.6, d: 12, door: 'south', col: '#22d3ee', wall: '#c7a47c', style: 'cabana' },
    { id: 'marina', zone: 'civic_waterfront', address: '500 Biscayne Harbor Pier', label: '🛥️ Biscayne Harbor Marina', short: '🛥️ Marina', x: 146, z: 102, w: 18, h: 5.0, d: 14, door: 'south', col: '#38bdf8', wall: '#1e293b', style: 'marina' },
    { id: 'emergency_services', zone: 'civic_waterfront', address: '300 Civic Center Way', label: '🚨 Emergency Services HQ', short: '🚨 Emergency HQ', x: 96, z: -96, w: 18, h: 7.0, d: 13, door: 'north', col: '#ef4444', wall: '#e2e8f0', style: 'emergency' },
    { id: 'sentinel_court', zone: 'civic_waterfront', address: '240 Civic Security Plaza', label: '⚖️ Sentinel Court & Log-Proof Hall', short: '⚖️ Sentinel Court', x: 56, z: -96, w: 18, h: 7.6, d: 13, door: 'north', col: '#38bdf8', wall: '#1e293b', style: 'court' },
    { id: 'sentinel_jail', zone: 'civic_waterfront', address: '260 Civic Security Plaza', label: '🔒 Sentinel Detention & Integrity Jail', short: '🔒 Sentinel Jail', x: 18, z: -96, w: 18, h: 7.2, d: 13, door: 'north', col: '#f59e0b', wall: '#1e2433', style: 'jail' },
    { id: 'observatory', zone: 'civic_waterfront', address: '340 Museum Park Overlook', label: '🔭 Science Observatory', short: '🔭 Observatory', x: 142, z: -96, w: 14, h: 8.0, d: 14, door: 'north', col: '#60a5fa', wall: '#334155', style: 'observatory' },
    // Residential Neighborhood District (personal agent homes on tree-lined residential street parcels)
    { id: 'home_atlas', zone: 'residential', address: '410 Shenandoah Way', label: "🏡 Atlas's Residence", short: '🏡 Atlas Home', x: -318, z: 24, w: 13, h: 5.2, d: 11, door: 'south', col: '#58a6ff', wall: '#dfd5c3', style: 'home', owner: 'Atlas' },
    { id: 'home_nova', zone: 'residential', address: '424 Shenandoah Way', label: "🏡 Nova's Residence", short: '🏡 Nova Home', x: -348, z: 24, w: 13, h: 5.2, d: 11, door: 'south', col: '#a371f7', wall: '#d6dfeb', style: 'home', owner: 'Nova' },
    { id: 'home_koda', zone: 'residential', address: '411 Shenandoah Way', label: "🏡 Koda's Residence", short: '🏡 Koda Home', x: -318, z: 64, w: 13, h: 5.2, d: 11, door: 'north', col: '#3fb950', wall: '#e4d8c8', style: 'home', owner: 'Koda' },
    { id: 'home_vega', zone: 'residential', address: '425 Shenandoah Way', label: "🏡 Vega's Residence", short: '🏡 Vega Home', x: -348, z: 64, w: 13, h: 5.2, d: 11, door: 'north', col: '#d97757', wall: '#d8d2cb', style: 'home', owner: 'Vega' },
  ];

  const canvasTexCache = {};
  function makeCanvasTex(kind, rx, ry) {
    const key = `${kind}_${rx || 1}_${ry || 1}`;          // (each building used to paint a floor picture of its own)
    if (canvasTexCache[key]) return canvasTexCache[key];
    const cv = document.createElement('canvas');
    cv.width = 256; cv.height = 256;
    const ctx = cv.getContext('2d');
    if (kind === 'grass') {
      ctx.fillStyle = '#346930'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1800; i++) {
        ctx.fillStyle = i % 3 === 0 ? 'rgba(110,182,86,0.34)' : i % 2 ? 'rgba(72,130,58,0.32)' : 'rgba(24,48,20,0.30)';
        ctx.fillRect((i * 53) % 256, (i * 89) % 256, 3, 6);
      }
    } else if (kind === 'road') {
      ctx.fillStyle = '#1f232c'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1000; i++) {
        ctx.fillStyle = i % 2 ? 'rgba(255,255,255,0.05)' : 'rgba(0,0,0,0.18)';
        ctx.fillRect((i * 71) % 256, (i * 37) % 256, 2, 2);
      }
      ctx.fillStyle = 'rgba(255,255,255,0.25)';
      ctx.fillRect(8, 0, 5, 256); ctx.fillRect(243, 0, 5, 256);
      ctx.fillStyle = 'rgba(250,204,21,0.88)';
      ctx.fillRect(123, 18, 10, 82); ctx.fillRect(123, 148, 10, 82);
    } else if (kind === 'sidewalk') {
      ctx.fillStyle = '#a3aab6'; ctx.fillRect(0, 0, 256, 256);
      ctx.strokeStyle = 'rgba(45,52,64,0.30)'; ctx.lineWidth = 3;
      for (let i = 0; i <= 256; i += 64) {
        ctx.beginPath(); ctx.moveTo(i, 0); ctx.lineTo(i, 256); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(0, i); ctx.lineTo(256, i); ctx.stroke();
      }
    } else if (kind === 'sand') {
      ctx.fillStyle = '#e7cc98'; ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1300; i++) {
        ctx.fillStyle = i % 2 ? 'rgba(255,246,220,0.36)' : 'rgba(182,148,94,0.26)';
        ctx.fillRect((i * 47) % 256, (i * 73) % 256, 3, 2);
      }
    } else if (kind === 'water') {
      const g = ctx.createLinearGradient(0, 0, 256, 256);
      g.addColorStop(0, '#0284c7'); g.addColorStop(0.5, '#06b6d4'); g.addColorStop(1, '#0369a1');
      ctx.fillStyle = g; ctx.fillRect(0, 0, 256, 256);
      ctx.strokeStyle = 'rgba(224,242,254,0.48)'; ctx.lineWidth = 3;
      for (let y = 16; y < 256; y += 32) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.bezierCurveTo(85, y - 12, 170, y + 12, 256, y); ctx.stroke();
      }
    } else if (kind === 'skyline') {
      ctx.fillStyle = '#121b2c'; ctx.fillRect(0, 0, 256, 256);
      for (let y = 10; y < 246; y += 22) {
        for (let x = 10; x < 246; x += 22) {
          const lit = ((x * 11 + y * 17) % 5) !== 0;
          ctx.fillStyle = lit ? (((x + y) % 7 === 0) ? 'rgba(244,114,182,0.82)' : 'rgba(186,230,253,0.82)') : 'rgba(24,34,50,0.92)';
          ctx.fillRect(x, y, 15, 14);
        }
      }
    } else if (kind === 'wood') {
      ctx.fillStyle = '#8b6343'; ctx.fillRect(0, 0, 256, 256);
      ctx.fillStyle = 'rgba(0,0,0,0.16)';
      for (let y = 0; y < 256; y += 24) ctx.fillRect(0, y, 256, 3);
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping; tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(rx || 1, ry || 1); tex.anisotropy = 8; tex.encoding = THREE.sRGBEncoding;
    canvasTexCache[key] = tex;
    return tex;
  }

  function pyRound4(v) {
    const r = Math.round(Number(v) * 10000) / 10000;
    return Number.isInteger(r) ? `${r}.0` : String(r);
  }

  // Browser IndexedDB Persistent 3D World Cache (Chunks, Ortho Tiles, Locations & World Progress Snapshot)
  const WorldBrowserCache = (function () {
    const DB_NAME = 'DispatchMegaWorldCache';
    const DB_VER = 1;
    let dbProm = null;

    function openDb() {
      if (dbProm) return dbProm;
      if (typeof indexedDB === 'undefined') return Promise.resolve(null);
      dbProm = new Promise((resolve) => {
        try {
          const req = indexedDB.open(DB_NAME, DB_VER);
          req.onupgradeneeded = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains('chunks')) db.createObjectStore('chunks', { keyPath: 'chunk_key' });
            if (!db.objectStoreNames.contains('tiles')) db.createObjectStore('tiles', { keyPath: 'tile_key' });
            if (!db.objectStoreNames.contains('meta')) db.createObjectStore('meta', { keyPath: 'key' });
          };
          req.onsuccess = () => resolve(req.result);
          req.onerror = () => resolve(null);
        } catch (e) { resolve(null); }
      });
      return dbProm;
    }

    async function getRecord(storeName, key) {
      const db = await openDb();
      if (!db) return null;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(storeName, 'readonly');
          const req = tx.objectStore(storeName).get(key);
          req.onsuccess = () => resolve(req.result || null);
          req.onerror = () => resolve(null);
        } catch (e) { resolve(null); }
      });
    }

    async function putRecord(storeName, val) {
      const db = await openDb();
      if (!db) return false;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(storeName, 'readwrite');
          tx.objectStore(storeName).put(val);
          tx.oncomplete = () => resolve(true);
          tx.onerror = () => resolve(false);
        } catch (e) { resolve(false); }
      });
    }

    async function getChunk(chunkKey) {
      const rec = await getRecord('chunks', chunkKey);
      return rec && rec.chunk ? rec : null;
    }

    async function putChunk(chunkObj) {
      if (!chunkObj || !chunkObj.chunk_key) return false;
      let approxBytes = 24000;
      try { approxBytes = JSON.stringify(chunkObj).length; } catch (e) {}
      const ok = await putRecord('chunks', {
        chunk_key: chunkObj.chunk_key,
        digest: chunkObj.digest || '',
        byte_size: approxBytes,
        saved_at: Date.now(),
        chunk: chunkObj,
      });
      return ok;
    }

    async function getTileBlob(tileKey) {
      const rec = await getRecord('tiles', tileKey);
      return rec && rec.blob ? rec.blob : null;
    }

    async function putTileBlob(tileKey, blob) {
      if (!tileKey || !blob) return false;
      return putRecord('tiles', {
        tile_key: tileKey,
        byte_size: blob.size || 12000,
        saved_at: Date.now(),
        blob,
      });
    }

    async function getMeta(key) {
      const rec = await getRecord('meta', key);
      return rec ? rec.value : null;
    }

    async function putMeta(key, value) {
      return putRecord('meta', { key, saved_at: Date.now(), value });
    }

    async function computeStats() {
      const db = await openDb();
      if (!db) return { supported: false, chunks: 0, tiles: 0, bytes: 0 };
      const countStore = (name) => new Promise((resolve) => {
        try {
          let cnt = 0, bytes = 0;
          const tx = db.transaction(name, 'readonly');
          const curReq = tx.objectStore(name).openCursor();
          curReq.onsuccess = () => {
            const cur = curReq.result;
            if (cur) {
              cnt += 1;
              bytes += Number((cur.value && cur.value.byte_size) || 18000);
              cur.continue();
            } else {
              resolve({ cnt, bytes });
            }
          };
          curReq.onerror = () => resolve({ cnt: 0, bytes: 0 });
        } catch (e) { resolve({ cnt: 0, bytes: 0 }); }
      });
      const [cSt, tSt] = await Promise.all([countStore('chunks'), countStore('tiles')]);
      return { supported: true, chunks: cSt.cnt, tiles: tSt.cnt, bytes: cSt.bytes + tSt.bytes };
    }

    async function clearAll() {
      const db = await openDb();
      if (!db) return false;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(['chunks', 'tiles', 'meta'], 'readwrite');
          tx.objectStore('chunks').clear();
          tx.objectStore('tiles').clear();
          tx.objectStore('meta').clear();
          tx.oncomplete = () => resolve(true);
          tx.onerror = () => resolve(false);
        } catch (e) { resolve(false); }
      });
    }

    return { getChunk, putChunk, getTileBlob, putTileBlob, getMeta, putMeta, computeStats, clearAll };
  })();

  const biomeGroundTexCache = {};
  function makeBiomeGroundTex(biome, rx, ry) {
    const b = biome || { id: 'subtropical_coastal', ground_primary: '#3d6b38', ground_secondary: '#5c8549', ground_soil: '#d9cdb4' };
    const key = `${b.id}_${rx || 420}`;
    if (biomeGroundTexCache[key]) return biomeGroundTexCache[key];
    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 512;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = b.ground_primary || '#3d6b38';
    ctx.fillRect(0, 0, 512, 512);
    // Natural macro terrain patches (soil/meadow/chaparral/sandstone variation so the ground never looks like flat plastic)
    for (let i = 0; i < 140; i++) {
      const px = (i * 137) % 512, py = (i * 251) % 512, rad = 22 + (i % 5) * 14;
      const g = ctx.createRadialGradient(px, py, 2, px, py, rad);
      g.addColorStop(0, i % 3 === 0 ? (b.ground_soil || '#c4b08b') : (b.ground_secondary || '#5c8549'));
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.save();
      ctx.globalAlpha = i % 3 === 0 ? 0.22 : 0.34;
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(px, py, rad, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }
    // Fine organic surface grain, pebbles & grass/desert scrub micro-detail
    for (let i = 0; i < 4200; i++) {
      const x = (i * 73 + (i % 7) * 19) % 512;
      const y = (i * 127 + (i % 11) * 23) % 512;
      ctx.fillStyle = i % 4 === 0 ? 'rgba(255,255,255,0.08)' : i % 3 === 0 ? 'rgba(0,0,0,0.16)' : (b.ground_secondary || '#5c8549');
      ctx.globalAlpha = i % 2 === 0 ? 0.28 : 0.18;
      ctx.fillRect(x, y, (i % 3) + 2, (i % 4) + 2);
    }
    ctx.globalAlpha = 1.0;
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping; tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(rx || 420, ry || 420); tex.anisotropy = 8; tex.encoding = THREE.sRGBEncoding;
    biomeGroundTexCache[key] = tex;
    return tex;
  }

  let groundGrainPic = null;
  function groundGrain() {
    // The light and dark of open ground, without its colour: 0.5 on the whole (as light is reckoned). The colours,
    // which change from the shore to the hilltops, are laid on it as they are. One picture does for every region;
    // it meets itself at its edges. (Worked out by hand: the soft patches a canvas paints are dithered, and showed.)
    if (groundGrainPic) return groundGrainPic;
    const N = 512, v = new Float32Array(N * N).fill(1);
    let seed = 7;
    const roll = () => {
      seed = (seed + 0x6D2B79F5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    [[4, 0.16], [11, 0.13], [37, 0.12], [128, 0.12]].forEach(([cells, much]) => {
      const net = Float32Array.from({ length: cells * cells }, () => roll() * 2 - 1);
      const ease = (t) => t * t * (3 - 2 * t);
      for (let y = 0; y < N; y++) {
        const fy = (y / N) * cells, y0 = Math.floor(fy), ty = ease(fy - y0), r0 = y0 * cells, r1 = ((y0 + 1) % cells) * cells;
        for (let x = 0; x < N; x++) {
          const fx = (x / N) * cells, x0 = Math.floor(fx), tx = ease(fx - x0), x1 = (x0 + 1) % cells;
          const top = net[r0 + x0] + (net[r0 + x1] - net[r0 + x0]) * tx, low = net[r1 + x0] + (net[r1 + x1] - net[r1 + x0]) * tx;
          v[y * N + x] += (top + (low - top) * ty) * much;
        }
      }
    });
    for (let i = 0; i < 9000; i++) {                         // blades and grit
      const x = Math.floor(roll() * N), y = Math.floor(roll() * N), long = 1 + Math.floor(roll() * 4), lit = (roll() - 0.45) * 0.42;
      for (let k = 0; k < long; k++) v[((y + k) % N) * N + ((x + (k >> 1)) % N)] += lit;
    }
    const cv = document.createElement('canvas');
    cv.width = N; cv.height = N;
    const ctx = cv.getContext('2d'), got = ctx.createImageData(N, N);
    for (let i = 0; i < v.length; i++) {
      got.data[i * 4] = got.data[i * 4 + 1] = got.data[i * 4 + 2] = 255 * Math.pow(Math.max(0.02, Math.min(1, v[i] * 0.5)), 1 / 2.2);
      got.data[i * 4 + 3] = 255;
    }
    ctx.putImageData(got, 0, 0);
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping; tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(18, 18); tex.anisotropy = 8; tex.encoding = THREE.sRGBEncoding;
    groundGrainPic = tex;
    return tex;
  }

  const archFacadeTexCache = {};
  function getArchFacadeTex(facadeType, wallHex) {
    const ft = facadeType || 'modern_ribbon';
    const wh = wallHex || '#cbd5e1';
    const key = `${ft}_${wh}`;
    if (archFacadeTexCache[key]) return archFacadeTexCache[key];
    const cv = document.createElement('canvas');
    cv.width = 512; cv.height = 512;                 // (drawn as if 256 across, twice as sharp)
    const ctx = cv.getContext('2d');
    ctx.scale(2, 2);
    ctx.fillStyle = wh;
    ctx.fillRect(0, 0, 256, 256);
    // Eight windows across and eight floors up (a house: four and four, `FRONT_CELLS`), so that a wall gets whole ones.
    if (ft === 'curtain_glass') {
      // Modern structural glass curtain wall with mullions & spandrel bands
      for (let y = 0; y < 256; y += 32) {
        ctx.fillStyle = 'rgba(15,23,42,0.72)';
        ctx.fillRect(0, y, 256, 7);
        for (let x = 0; x < 256; x += 32) {
          ctx.fillStyle = ((x * 7 + y * 13) / 32) % 5 ? 'rgba(125,211,252,0.58)' : 'rgba(30,41,59,0.78)';
          ctx.fillRect(x + 3, y + 8, 27, 22);
          ctx.fillStyle = 'rgba(226,232,240,0.32)';
          ctx.fillRect(x, y, 2, 32);
        }
      }
    } else if (ft === 'masonry_pilaster') {
      // Classic American brick/limestone masonry piers with recessed window bays, lintels & sills
      for (let y = 0; y < 256; y += 32) {
        ctx.fillStyle = 'rgba(0,0,0,0.14)';
        ctx.fillRect(0, y, 256, 2);
        for (let x = 0; x < 256; x += 32) {
          ctx.fillStyle = 'rgba(255,255,255,0.75)';
          ctx.fillRect(x + 6, y + 5, 20, 3);
          ctx.fillStyle = ((x + y) / 32) % 3 ? 'rgba(71,85,105,0.9)' : 'rgba(30,41,59,0.9)';
          ctx.fillRect(x + 8, y + 8, 16, 18);
          ctx.fillStyle = 'rgba(241,245,249,0.55)';
          ctx.fillRect(x + 15, y + 8, 2, 18);
          ctx.fillRect(x + 8, y + 16, 16, 2);
        }
      }
    } else if (ft === 'house') {
      // A house: one framed window to a bay, with a sill
      for (let y = 0; y < 256; y += 64) {
        for (let x = 0; x < 256; x += 64) {
          ctx.fillStyle = 'rgba(255,255,255,0.95)';
          ctx.fillRect(x + 18, y + 14, 28, 34);
          ctx.fillStyle = ((x + y) / 64) % 3 ? '#334155' : '#475569';
          ctx.fillRect(x + 21, y + 17, 22, 28);
          ctx.fillStyle = 'rgba(255,255,255,0.95)';
          ctx.fillRect(x + 21, y + 30, 22, 2); ctx.fillRect(x + 31, y + 17, 2, 28);
          ctx.fillStyle = 'rgba(0,0,0,0.22)';
          ctx.fillRect(x + 16, y + 48, 32, 3);
        }
      }
    } else {
      // Contemporary architectural ribbon windows & spandrel panels
      for (let y = 0; y < 256; y += 32) {
        for (let x = 0; x < 256; x += 32) {
          ctx.fillStyle = 'rgba(15,23,42,0.62)';
          ctx.fillRect(x + 4, y + 7, 28, 18);
          ctx.fillStyle = ((x * 3 + y * 5) / 32) % 4 ? 'rgba(125,160,185,0.75)' : 'rgba(30,41,59,0.85)';
          ctx.fillRect(x + 6, y + 9, 24, 14);
        }
      }
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping; tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(1, 1); tex.anisotropy = 8; tex.encoding = THREE.sRGBEncoding;
    tex.userData = { lit: facadeLitTex(ft) };
    archFacadeTexCache[key] = tex;
    return tex;
  }

  const facadeLitTexCache = {};
  function facadeLitTex(ft) {
    // The same windows as `getArchFacadeTex` draws for a kind of front, white where a window is one that has a
    // light on and black everywhere else: what the building glows with in the dark (three windows in five are
    // ever lit; how brightly follows the hour, see `cityLook`).
    if (facadeLitTexCache[ft]) return facadeLitTexCache[ft];
    const cv = document.createElement('canvas');
    cv.width = 256; cv.height = 256;
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#000000';
    ctx.fillRect(0, 0, 256, 256);
    const pane = (x, y, wide, high) => {
      const roll = textHash(`${ft}:${x}:${y}`);
      if (roll > 0.6) return;
      ctx.fillStyle = roll < 0.12 ? '#9fd8ff' : roll < 0.3 ? '#fff4d6' : '#ffd98a';      // a screen, a white lamp, a warm one
      ctx.fillRect(x, y, wide, high);
    };
    const by = ft === 'house' ? 64 : 32;
    const at = { curtain_glass: [3, 8, 27, 22], masonry_pilaster: [8, 8, 16, 18], house: [21, 17, 22, 28] }[ft] || [6, 9, 24, 14];
    for (let y = 0; y < 256; y += by) for (let x = 0; x < 256; x += by) pane(x + at[0], y + at[1], at[2], at[3]);
    const tex = new THREE.CanvasTexture(cv);
    tex.wrapS = THREE.RepeatWrapping; tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(1, 1); tex.encoding = THREE.sRGBEncoding;
    facadeLitTexCache[ft] = tex;
    return tex;
  }

  const world = {
    mountEl: null, viewportEl: null, skyCanvas: null, canvas: null, hudCanvas: null, drawerEl: null, mapBarEl: null,
    navModeBtnEl: null, resizeObs: null,
    drawerTab: '', // '' | 'social' | 'missions' | 'builder'
    replyTo: null, // the feed post the owner is answering: { id, author }
    feedEverything: false, // the feed drawer: false = written posts first, true = every post in time order
    relView: null, // how the agents get on: { feelings: { name: [{ name, value, band }] }, recent: [...] }
    relSig: '', // what the relationships card last showed, to repaint the sidebar only when it changes
    conversations: [], // what agents said to each other in the world: { id, at, label, who, lines: [{ who, say }], mood, line_s }
    talkSeen: {}, // conversation id -> when this page first saw it (seconds), 0 for one that was already over
    ownerTalk: [], // what the Owner said to an agent they walked up to, and what it answered: { id, at, from, to, text, reply_to }
    ownerTalkSeen: {}, // line id -> when this page first saw it (seconds), 0 for one that was already old
    talkTo: '', talkText: '', talkBusy: false, talkPillAt: 0, // who the Owner is talking to in the Agents drawer
    showMapBar: false,
    renderer: null, scene: null, camera: null, sunLight: null, hemiLight: null,
    roadMaterials: [], oceanMesh: null, rainPoints: null,
    trafficLights: [], beacons: [], colliders: [],
    dynamicGroup: null, propsGroup: null, decorGroup: null, missionGroup: null, visitorGroup: null,
    earthGroup: null, aerialGroup: null, horizonGroup: null, viceBackdropGroup: null, groundMesh: null,
    earthMode: true, earthFlyActive: false, earthAlt: 82.0, loadedChunks: {}, loadedChunkDigests: {}, loadedAerials: {}, demChunks: {}, earthStreamKey: '',
    orthoOverlay: false,
    autoRegionalWeather: true,
    deliveryMode: (typeof location !== 'undefined' && (location.port === '8775' || location.port === '8776' || (location.hostname && location.hostname !== '127.0.0.1' && location.hostname !== 'localhost' && !location.hostname.startsWith('192.168.') && !location.hostname.startsWith('10.')))) ? 'fast' : 'ultra',
    activeBiome: { id: 'subtropical_coastal', label: '🌴 Subtropical Coastal & Gulf (FL / Gulf Coast)', ground_primary: '#3d6b38', ground_secondary: '#5c8549', ground_soil: '#d9cdb4', lot_residential: '#45733d', lot_commercial: '#8e98a4', sidewalk_color: '#b8b4a8', asphalt_color: '#20252f', horizon_type: 'coastal_bay', horizon_color: '#0ea5e9', arch_style: 'coastal_deco' },
    terrainParams: null,
    sceneryOverride: 'auto_regional',
    terrainReliefScale: 1.0,
    sceneryPresets: [],
    liveWeather: null,
    browserCacheStats: { supported: true, chunks: 0, tiles: 0, bytes: 0, hits: 0, lastStreamMs: 0, unchangedHits: 0 },
    renderStats: { drawCalls: 0, triangles: 0, lod0Chunks: 0, lod1Chunks: 0, culledChunks: 0 },
    streamInFlight: false,
    viceColliders: [], earthColliders: [], dynamicColliders: [],
    roomColliders: [], groundNets: {}, landShared: {}, viceFloors: [], earthFloors: [], dynamicFloors: [],
    impactGroup: null, impactPool: [], impactBanner: null,
    camShake: 0, impactFlash: 0, playerKnockTimer: 0, playerKnockVx: 0, playerKnockVz: 0,
    collisionLog: [], damageMap: {}, lastCollisionSyncMs: 0,
    realHomes: [], streamedRealHomes: [], streamedCars: [], chunkTraffic: [], passers: [], cityInfo: {}, trafficNet: { lanes: [], cells: null }, trafficGroup: null, streetObjectCounts: {}, landCounts: {}, awareness: {},
    sentinelCourt: { venue: {}, waiting_docket: [], recent_verdicts: [], stats: {} },
    sentinelJail: { venue: {}, active_detainees: [], recent_rehabilitated: [], prompts: [], stats: {} },
    featureSwitches: { switches: [], pending_requests: [], counts: {} },
    toolCapsules: { total_count: 0, capsules: [] },
    agentArena: { round: 1, last_diagnosis: null, missions: [], recent_submissions: [] },
    jailSelectedHandle: '', jailDraftAnswers: {}, jailLastEvaluation: null,
    devLessons: { domains: {}, total_count: 0, lessons: [] }, devDomainFilter: 'all',
    onlineLobby: { online_count: 0, players: [], recent_teleports: [] }, storageInfo: null,
    topTeleportDraft: '', homeAddrDraft: '', homeStylePick: 'modern_craftsman', homeCarPick: 'electric_sedan', homeStoriesPick: '2', homePoolPick: false,
    roamBroadcastTimer: 0,
    dynamicSig: '', propsSig: '', decorSig: '', missionSig: '', visitorSig: '', builderSig: '',
    visitorMeshes: {},
    builderGroup: null,
    builderMeshes: {},
    builderSquad: [],
    worldBuildStats: null,
    raf: 0, lastTs: 0, keys: {},
    // Mobile Multi-Touch Analog Thumbstick + Simultaneous Pan / Pinch-Zoom / Tilt / Orbit
    joyTouchId: null, joyOrigin: { x: 0, y: 0 }, joyVec: { x: 0, y: 0 }, joyKnobEl: null,
    touchUi: false,                   // a touch screen: a bigger stick and buttons (`sizeTouchUi`)
    lookTrail: [], glide: null, lastTap: null,
    sharp: null, sharpGapMs: 0,       // how sharp the town is drawn just now (`sharpnessNow`)
    lookTouchId: null, lookDrag: null,
    navMode: 'orbit', // 'orbit' | 'pan'
    zoomDist: 6.8,
    panOffset: { x: 0, z: 0 },
    canvasTouches: new Map(),
    pinchState: null,
    weather: 'sunset', shaderPreset: 'vice_sunset', autonomy: true,
    controlWho: 'Owner', camMode: 'third', inCarId: null, fullscreen: false,
    cam: { x: -18, y: 1.75, z: 35, vy: 0, yaw: Math.PI, pitch: -0.26, speed: 0 },
    speedMph: 0,
    insideBuilding: null, decorBarEl: null, decorLabelEl: null,
    explorerBlueprints: [], lastExplorerScan: null,
    decisions: [], relationships: {}, buildings: [], cityProps: [], missions: [], visitors: [], socialFeed: [], rulesets: {},
    interiors: {}, interiorStyles: {}, interiorProposals: [], interiorThemes: {}, interiorCatalog: {},
    itemLibrary: null, infoSpots: [], infoBtnEls: [], infoShown: 0, tagCardKey: '',
    graphics: { quality: 'ultra', shader_preset: 'vice_sunset', road_wetness: 0.45, neon_boost: 1.45, exposure: 1.14, build_score: 132 },
    agents: AGENT_NAMES.map((name, i) => ({
      name, slot: i + 1, color: AGENT_HEX[i],
      x: -18 + (i % 2 === 0 ? -3.5 : 3.5), z: 22 + (i < 2 ? -2.2 : 2.8),
      tx: -18 + (i % 2 === 0 ? -3.5 : 3.5), tz: 22 + (i < 2 ? -2.2 : 2.8),
      route: [], yaw: 0, walking: false, in_car: false,
      location: 'office', activity: 'At Office HQ', busy: false,
      level: 1, mood: 'focused', energy: 85, happiness: 82, spark: 80, hunger: 82, social: 78, hygiene: 86, credits: 250,
      health: 100, knockdownTimer: 0, knockVx: 0, knockVz: 0, knockY: 0, knockVy: 0, knockSide: 1, knockdowns: 0,
      emoji: '✨', career: null, mesh: null, carMesh: null,
    })),
    ownerMesh: null,
    cars: [
      { id: 'car-1', label: 'CyberCoupe GT', color: '#d97757', x: -18, z: 40.5, yaw: Math.PI / 2, police: false, health: 100, knockVx: 0, knockVz: 0, mesh: null },
      { id: 'car-2', label: 'NeonGT EV', color: '#38bdf8', x: 18, z: 40.5, yaw: Math.PI / 2, police: false, health: 100, knockVx: 0, knockVz: 0, mesh: null },
      { id: 'car-3', label: 'Emerald Roadster', color: '#3fb950', x: -318, z: 40.5, yaw: Math.PI / 2, police: false, health: 100, knockVx: 0, knockVz: 0, mesh: null },
      { id: 'car-4', label: 'MetroCruiser PD', color: '#1e293b', x: 96, z: -112.5, yaw: Math.PI / 2, police: true, health: 100, knockVx: 0, knockVz: 0, mesh: null },
      { id: 'car-5', label: 'Bayfront Touring V12', color: '#f472b6', x: -18, z: 120.5, yaw: Math.PI / 2, police: false, health: 100, knockVx: 0, knockVz: 0, mesh: null },
    ],
    npcTraffic: [],
    lastZoneId: '', doorCooldown: 0, syncTimer: 0, pollTimer: 0,
  };

  function _pushColliderBucket(box, bucket) {
    if (bucket === 'earth') world.earthColliders.push(box);
    else if (bucket === 'vice') world.viceColliders.push(box);
    else if (bucket === 'dynamic') world.dynamicColliders.push(box);
    else if (bucket === 'room') world.roomColliders.push(box);
    else world.colliders.push(box);
    return box;
  }
  function addCollider(cx, cz, w, d, bucket, meta) {
    const m = meta || {};
    const box = {
      shape: m.rings ? 'ring' : 'aabb',                          // 'ring': an outline and its courtyards (`ringHit`)
      rings: m.rings || null,
      top: Number.isFinite(m.top) ? m.top : null,                // the height its roof ends at (`eyeReach`)
      cx, cz,
      minX: cx - w / 2, maxX: cx + w / 2, minZ: cz - d / 2, maxZ: cz + d / 2,
      kind: m.kind || 'building',
      label: m.label || 'Structure',
      id: m.id || `${m.kind || 'bldg'}:${Math.round(cx)}_${Math.round(cz)}`,
      chunkKey: m.chunkKey || '',
      hp: m.hp || 100,
      maxHp: m.hp || 100,
      damage: 0,
      destroyed: false,
      passWhenDestroyed: !!m.passWhenDestroyed,
      onHit: m.onHit || null,
    };
    return _pushColliderBucket(box, bucket);
  }
  function addSegmentCollider(x0, z0, x1, z1, radius, bucket, meta) {
    const m = meta || {};
    const r = Math.max(0.25, Number(radius) || 0.45);
    const seg = {
      shape: 'segment',
      x0, z0, x1, z1, r,
      cx: (x0 + x1) * 0.5, cz: (z0 + z1) * 0.5,
      minX: Math.min(x0, x1) - r, maxX: Math.max(x0, x1) + r,
      minZ: Math.min(z0, z1) - r, maxZ: Math.max(z0, z1) + r,
      kind: m.kind || 'guardrail',
      label: m.label || 'Steel Guardrail',
      id: m.id || `rail:${Math.round((x0 + x1) * 0.5)}_${Math.round((z0 + z1) * 0.5)}`,
      chunkKey: m.chunkKey || '',
      hp: m.hp || 100,
      maxHp: m.hp || 100,
      damage: 0,
      destroyed: false,
      passWhenDestroyed: !!m.passWhenDestroyed,
      onHit: m.onHit || null,
    };
    return _pushColliderBucket(seg, bucket);
  }
  function queryObstacleHit(x, z, r, but) {
    // -> what solid thing is within `r` of a place (`but`: kinds that are not looked at), or null
    const lists = world.townHidden ? [world.earthColliders, world.colliders, world.roomColliders] : world.earthFlyActive
      ? [world.earthColliders, world.dynamicColliders, world.colliders, world.roomColliders]
      : [world.viceColliders, world.dynamicColliders, world.colliders, world.earthColliders, world.roomColliders];
    for (let li = 0; li < lists.length; li++) {
      const hit = solidsNear(lists[li] || [], x, z, r, (c) => {
        if ((c.destroyed && c.passWhenDestroyed) || (but && but[c.kind])) return null;
        if (c.shape === 'segment') {
          const vx = c.x1 - c.x0, vz = c.z1 - c.z0;
          const len2 = vx * vx + vz * vz;
          const t = len2 > 0.0001 ? Math.max(0, Math.min(1, ((x - c.x0) * vx + (z - c.z0) * vz) / len2)) : 0;
          const px = c.x0 + vx * t, pz = c.z0 + vz * t;
          const dx = x - px, dz = z - pz;
          const dist = Math.hypot(dx, dz);
          if (dist < r + c.r) {
            const inv = dist > 0.001 ? 1 / dist : 1;
            return { collider: c, nx: dx * inv, nz: dz * inv, hitX: px, hitZ: pz };
          }
        } else if (c.shape === 'ring') {
          const on = ringHit(x, z, r, c.rings);
          if (on) return { collider: c, ...on };
        } else {
          const cx = Math.max(c.minX, Math.min(c.maxX, x));
          const cz = Math.max(c.minZ, Math.min(c.maxZ, z));
          let dx = x - cx, dz = z - cz;
          let dist = Math.hypot(dx, dz);
          if (dist < 0.001) {
            dx = x - (c.cx || cx); dz = z - (c.cz || cz);
            dist = Math.max(0.001, Math.hypot(dx, dz));
          }
          return { collider: c, nx: dx / dist, nz: dz / dist, hitX: cx, hitZ: cz };
        }
        return null;
      });
      if (hit) return hit;
    }
    return null;
  }
  function isBlocked(x, z, r) {
    return Boolean(queryObstacleHit(x, z, r));
  }
  function carsBy(x, z, reach) {
    // the cars that stand about within `reach` metres (not the one being driven)
    const out = [];
    [world.cars, world.streamedCars].forEach((list) => (list || []).forEach((c) => {
      if (Math.abs(c.x - x) < reach && Math.abs(c.z - z) < reach && c.id !== world.inCarId) out.push(c);
    }));
    return out;
  }
  function mayStep(x, z, fromX, fromZ, r, up, cars) {
    // Whether somebody `r` metres round can go from one place to the next: no wall there, no floor or ramp higher than
    // a step above where they stand (`up`: how high they have jumped), and no car they are not in already.
    if (isBlocked(x, z, r)) return false;
    const floor = floorHeight(floorLists(), x, z);
    if (floor !== null && floor - getStandHeight(fromX, fromZ) > STEP_UP_M + (up || 0)) return false;
    return !(cars || []).some((c) => inCarBox(c, x, z, 0.25) && !inCarBox(c, fromX, fromZ, 0.25));
  }

  function spawnImpactParticles(wx, wy, wz, hexColor, count, upwardBias) {
    if (!world.scene) return;
    if (!world.impactGroup) {
      world.impactGroup = new THREE.Group();
      world.scene.add(world.impactGroup);
      const pGeo = new THREE.BoxGeometry(0.18, 0.18, 0.18);
      for (let i = 0; i < 36; i++) {
        const pMat = new THREE.MeshBasicMaterial({ color: '#fbbf24' });
        const m = new THREE.Mesh(pGeo, pMat);
        m.visible = false;
        world.impactGroup.add(m);
        world.impactPool.push({ mesh: m, life: 0, maxLife: 0.6, vx: 0, vy: 0, vz: 0, gravity: 15 });
      }
    }
    const n = Math.min(14, count || 8);
    let spawned = 0;
    for (let i = 0; i < world.impactPool.length && spawned < n; i++) {
      const p = world.impactPool[i];
      if (p.life > 0) continue;
      const ang = Math.random() * Math.PI * 2;
      const spd = 2.4 + Math.random() * 6.2;
      p.mesh.position.set(wx + (Math.random() - 0.5) * 0.5, wy, wz + (Math.random() - 0.5) * 0.5);
      p.mesh.material.color.set(hexColor || '#fbbf24');
      p.mesh.scale.setScalar(0.75 + Math.random() * 0.9);
      p.mesh.visible = true;
      p.vx = Math.cos(ang) * spd;
      p.vz = Math.sin(ang) * spd;
      p.vy = (upwardBias || 3.5) + Math.random() * 4.2;
      p.gravity = hexColor === '#475569' ? -1.8 : 16.5;
      p.maxLife = 0.45 + Math.random() * 0.45;
      p.life = p.maxLife;
      spawned++;
    }
  }

  function applyVehicleDamageVisuals(car) {
    if (!car || !car.mesh || !car.mesh.userData) return;
    const hp = Math.max(0, Math.min(100, Number(car.health ?? 100)));
    const dmgFrac = (100 - hp) / 100;
    const u = car.mesh.userData;
    if (u.body) {
      u.body.rotation.z = Math.sin(car.x || 1) * dmgFrac * 0.11;
      u.body.rotation.x = dmgFrac * 0.07;
      u.body.scale.z = 1 - dmgFrac * 0.08;
    }
    if (u.paint && u.origColor) {
      const c = new THREE.Color(u.origColor);
      c.lerp(new THREE.Color('#1f242d'), dmgFrac * 0.62);
      u.paint.color.copy(c);
      u.paint.roughness = Math.min(0.88, 0.22 + dmgFrac * 0.55);
    }
    if (u.head) {
      u.head.visible = hp > 18;
    }
  }

  function syncCollisionToBackend(payload) {
    const nowMs = Date.now();
    if (!payload.knocked_down_agent && nowMs - (world.lastCollisionSyncMs || 0) < 750) return;
    world.lastCollisionSyncMs = nowMs;
    CBM.api('/api/office/lounge', Object.assign({ action: 'world_collision' }, payload)).catch(() => {});
  }

  function knockAgentDown(target, dirX, dirZ, speedMph, driverName) {
    if (!target || (target.knockdownTimer || 0) > 1.6) return;
    const len = Math.max(0.01, Math.hypot(dirX, dirZ));
    const nx = dirX / len, nz = dirZ / len;
    const mph = Math.max(8, Math.round(speedMph || 18));
    const dmg = Math.max(8, Math.min(55, Math.round(mph * 0.65)));
    const pushSpd = Math.min(15.5, 4.8 + mph * 0.22);
    target.knockdownTimer = Math.min(5.2, 3.3 + mph * 0.04);
    target.knockVx = nx * pushSpd;
    target.knockVz = nz * pushSpd;
    target.knockVy = Math.min(6.4, 3.2 + mph * 0.07);
    target.knockY = 0.05;
    target.knockSide = (Math.random() < 0.5 ? -1 : 1);
    target.health = Math.max(10, Number(target.health ?? 100) - dmg);
    target.knockdowns = Number(target.knockdowns || 0) + 1;
    target.walking = false;
    if (Array.isArray(target.route)) target.route = [];
    target.bark = `💫 OUCH! Knocked down at ${mph} MPH by ${driverName || 'a car'}!`;
    spawnImpactParticles(target.x || 0, 1.1, target.z || 0, '#f43f5e', 12, 4.2);
    world.camShake = Math.max(world.camShake || 0, 0.38);
    world.impactFlash = Math.max(world.impactFlash || 0, 0.45);
    world.impactBanner = {
      until: performance.now() / 1000 + 2.8,
      text: `💫 ${target.name} KNOCKED DOWN! (${mph} MPH · -${dmg} HP)`,
      color: '#fda4af',
    };
    syncCollisionToBackend({
      driver: driverName || world.controlWho,
      vehicle_id: world.inCarId || '',
      target_kind: 'agent',
      target_id: target.id || target.name,
      target_label: target.name,
      speed_mph: mph,
      impact_damage: dmg,
      x: target.x || 0,
      z: target.z || 0,
      knocked_down_agent: target.name,
    });
  }

  async function repairAllWorldDamage() {
    world.cars.forEach((c) => { c.health = 100; c.damage = 0; applyVehicleDamageVisuals(c); });
    (world.streamedCars || []).forEach((c) => { c.health = 100; c.damage = 0; applyVehicleDamageVisuals(c); });
    (world.chunkTraffic || []).forEach((c) => { c.health = 100; applyVehicleDamageVisuals(c); });
    world.agents.forEach((a) => { a.health = 100; a.knockdownTimer = 0; a.knockY = 0; });
    (world.visitors || []).forEach((v) => { v.health = 100; v.knockdownTimer = 0; v.knockY = 0; });
    [world.viceColliders, world.dynamicColliders, world.colliders, world.earthColliders, world.roomColliders].forEach((arr) => {
      (arr || []).forEach((c) => { c.hp = c.maxHp || 100; c.damage = 0; c.destroyed = false; });
    });
    world.damageMap = {};
    try { await CBM.api('/api/office/lounge', { action: 'world_repair' }); } catch (e) {}
    CBM.toast('🔧 Repaired all vehicles, roadside props & agent health to 100%!');
  }

  // ---------------------------------------------------------------- Street traffic
  // The rules a moving car keeps:
  //  * it drives in the right-hand lane of the way it is going, never down the middle of the road;
  //  * the roads of the loaded chunks are joined into one network: where a road ends on, crosses or runs on into
  //    another, a car can go from one to the other. At the end of a road it goes on to a road that carries on
  //    from there (mostly straight on, sometimes a turn); passing a side road it now and then turns off;
  //    only where nothing leads on (a dead end, or the edge of what is loaded) does it turn round;
  //  * a chunk's cars start spread along its roads, facing either way, at places worked out from each road's own
  //    name: none sets off from the first point of its road, and the same chunk starts the same way every time;
  //  * a car slows for the one in front of it and keeps its distance, and at a crossing it lets the car that
  //    is already crossing ahead of it go by;
  //  * it has made up its mind which way it goes before it gets to a junction: for a turn it indicates, slows
  //    down, and looks for anybody crossing the street it is turning into;
  //  * it stops for anybody on the road in front of it and waits for them (see "A town that keeps going").
  // ---- The rules of the town: its roads (world-roads.js), its traffic (world-traffic.js), its people on foot
  // (world-people.js), the town as a whole, its hour, weather, sound and how screens share it (world-town.js), and
  // what people stand on and what stops them (world-ground.js).
  // Those files are loaded before this one and put what they define in CBMRules; the viewer takes it from there.
  const {
    textHash, mixHex, clipLineToBox, measureLane, roadOneWay, trafficLaneOf, laneAddPoints, lanesMeet,
    trafficAddLane, trafficCells, trafficExits, trafficSquares, trafficEndIsEdge, trafficEntries, signalPhase,
    trafficSignalAt, signalFor, laneStops, laneAddStop, townFittings, TRAFFIC_ROADS, TRAFFIC_JOIN_M, TRAFFIC_PATH_M,
    TRAFFIC_BUS_LONG_M, SIGNAL_GREEN_S, SIGNAL_AMBER_S, SIGNAL_CLEAR_S, SIGNAL_HALF_S, SIGNAL_ROADS, PASSER_ROADS,
    trafficPose, trafficPlanAhead, trafficEnter, trafficAway, trafficStep, trafficArcStart, trafficArcPose,
    trafficRooms, trafficRoomAhead, trafficRoomForPeople, trafficOnCall, trafficSirens, trafficKerbShift,
    trafficMayStopHere, trafficDrive, planChunkTraffic, trafficCarNamed, trafficRunOn, startChunkTraffic, TRAFFIC_PAINTS,
    TRAFFIC_CLASSES, TRAFFIC_MAX, TRAFFIC_PER_CHUNK, TRAFFIC_TURN_MPS, TRAFFIC_CRAWL_MPS, TRAFFIC_CALL_EVERY_S,
    TRAFFIC_CALL_FOR_S, passerEdge, passerPose, passerWays, passerSpans, passersToMind, passerMayCross, laneAddPlace,
    lanePlaces, passerVisit, passerLight, passerStep, sitPose, planChunkPassers, startChunkPassers, PASSER_MAX,
    PASSER_PER_CHUNK, PASSER_PLACE_REACH_M, PASSER_GOES, winterOn, snowfallAt, winterWeather, winterLook, makeWinter, cityHourAt, cityShare, cityWet, cityShares, cityLightsOn,
    cityDaylight, cityLook, cityRollCall, townSoundMix, townSnapshot, townApply, townRemember,
    cityCatchUp, CITY_CARS_BY_HOUR,
    CITY_FEET_BY_HOUR, CITY_CATCH_UP_S, CITY_SKY, r1, r2,
    netHeight, netsHeight, groundUnder, walkInWalls, buildingSite, doorRamp, floorsOf, floorHeight, solidsNear, slideStep,
    inCarBox, roomAt, doorPoint, findWay, goAlong, DOOR_WIDE_M, GROUND_COVER_M, STEP_UP_M,
  } = globalThis.CBMRules;

  // ---- Roads as they are drawn: one unbroken ribbon a road, its bends mitred, so that a road has no notch at a
  // bend. What happens where roads meet is worked out first (`roadJunctions`):
  //  * a road that ends on nothing is rounded off; an end joined to another road is closed with a patch no wider
  //    than the narrower of the two, so nothing bulges out past either road;
  //  * where three or more arms meet, the painted lines of every road stop short of the junction; where one road
  //    simply carries on as another, they run on unbroken;
  //  * pavement is never drawn over a carriageway, whichever road it belongs to and however the ground lies
  //    (`roadMaterialsFor` sees to that when the roads are drawn).
  // These work on plain numbers (no three.js), which is how they are tested.
  const ROAD_VERGE_M = 1.8;           // the pavement each side of a street
  const ROAD_KERB_M = 0.5;            // the kerb each side of a service road, which has no pavement
  const ROAD_JOIN_M = 1.6;            // a road that ends this near the middle line of another is joined to it
  const ROAD_LINE_GAP_M = 1.2;        // painted lines stop this far short of the carriageway they meet

  function roadVerge(rd) {
    return String((rd && rd.highway) || '').replace(/_link$/, '') === 'service' ? ROAD_KERB_M : ROAD_VERGE_M;
  }

  function roadJunctions(roads) {
    // -> for each road, in the same order: { half: half its width, verge, len, ends: [start, end], cuts }.
    // An end is null where the road meets nothing, else { arms, half, verge }: how many arms meet there (2 = it
    // carries on as another road) and the narrowest carriageway and verge among them. `cuts` are the stretches
    // ([from, to] metres along the road, in order, apart) that lie inside a junction of three or more arms.
    const rs = (roads || []).map((rd) => {
      const line = roadCentreLine(rd && rd.points, 1e9);
      const at = [0];
      let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
      line.forEach((p, i) => {
        if (i) at.push(at[i - 1] + Math.hypot(p[0] - line[i - 1][0], p[1] - line[i - 1][1]));
        x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); z0 = Math.min(z0, p[1]); z1 = Math.max(z1, p[1]);
      });
      return {
        line, at, len: at[at.length - 1] || 0, box: [x0, x1, z0, z1],
        half: (Number(rd && rd.width_m) || 9.0) / 2, verge: roadVerge(rd),
        level: !(rd && (rd.bridge || rd.tunnel)),                 // a bridge or a tunnel crosses without meeting
        ends: [null, null], cuts: [],
      };
    });
    const nearest = (r, x, z) => {
      let d = Infinity, s = 0;
      for (let i = 0; i < r.line.length - 1; i++) {
        const ax = r.line[i][0], az = r.line[i][1], dx = r.line[i + 1][0] - ax, dz = r.line[i + 1][1] - az;
        const l2 = dx * dx + dz * dz;
        const t = l2 > 0 ? Math.max(0, Math.min(1, ((x - ax) * dx + (z - az) * dz) / l2)) : 0;
        const far = Math.hypot(x - (ax + dx * t), z - (az + dz * t));
        if (far < d) { d = far; s = r.at[i] + Math.sqrt(l2) * t; }
      }
      return { d, s };
    };
    // where a road ends: on nothing, on the end of another road, or part of the way along one
    rs.forEach((a, ai) => {
      if (a.line.length < 2) return;
      [0, 1].forEach((e) => {
        const p = a.line[e ? a.line.length - 1 : 0];
        const met = [];
        let arms = 1, half = a.half, verge = a.verge, wide = 0;
        rs.forEach((b, bi) => {
          if (bi === ai || b.line.length < 2) return;
          if (p[0] < b.box[0] - ROAD_JOIN_M || p[0] > b.box[1] + ROAD_JOIN_M || p[1] < b.box[2] - ROAD_JOIN_M || p[1] > b.box[3] + ROAD_JOIN_M) return;
          const hit = nearest(b, p[0], p[1]);
          if (hit.d > ROAD_JOIN_M) return;
          const atEnd = hit.s < ROAD_JOIN_M || hit.s > b.len - ROAD_JOIN_M;
          arms += atEnd ? 1 : 2;
          half = Math.min(half, b.half); verge = Math.min(verge, b.verge); wide = Math.max(wide, b.half);
          met.push({ b, s: hit.s, atEnd });
        });
        if (!met.length) return;
        a.ends[e] = { arms, half, verge };
        if (arms < 3) return;
        const reach = wide + ROAD_LINE_GAP_M;
        a.cuts.push(e ? [a.len - reach, a.len] : [0, reach]);
        met.forEach((m) => { if (!m.atEnd) m.b.cuts.push([m.s - a.half - ROAD_LINE_GAP_M, m.s + a.half + ROAD_LINE_GAP_M]); });
      });
    });
    // where two roads cross part of the way along both
    for (let ai = 0; ai < rs.length; ai++) {
      const a = rs[ai];
      if (!a.level || a.line.length < 2) continue;
      for (let bi = ai + 1; bi < rs.length; bi++) {
        const b = rs[bi];
        if (!b.level || b.line.length < 2) continue;
        if (a.box[0] > b.box[1] || b.box[0] > a.box[1] || a.box[2] > b.box[3] || b.box[2] > a.box[3]) continue;
        for (let i = 0; i < a.line.length - 1; i++) {
          const p = a.line[i], q = a.line[i + 1], rx = q[0] - p[0], rz = q[1] - p[1];
          for (let k = 0; k < b.line.length - 1; k++) {
            const u = b.line[k], v = b.line[k + 1], sx = v[0] - u[0], sz = v[1] - u[1];
            const den = rx * sz - rz * sx;
            if (Math.abs(den) < 1e-9) continue;
            const t = ((u[0] - p[0]) * sz - (u[1] - p[1]) * sx) / den, w = ((u[0] - p[0]) * rz - (u[1] - p[1]) * rx) / den;
            if (t < -1e-6 || t > 1 + 1e-6 || w < -1e-6 || w > 1 + 1e-6) continue;
            const sa = a.at[i] + (a.at[i + 1] - a.at[i]) * t, sb = b.at[k] + (b.at[k + 1] - b.at[k]) * w;
            // at an end of either road it is a join, which is dealt with above
            if (sa < ROAD_JOIN_M || sa > a.len - ROAD_JOIN_M || sb < ROAD_JOIN_M || sb > b.len - ROAD_JOIN_M) continue;
            a.cuts.push([sa - b.half - ROAD_LINE_GAP_M, sa + b.half + ROAD_LINE_GAP_M]);
            b.cuts.push([sb - a.half - ROAD_LINE_GAP_M, sb + a.half + ROAD_LINE_GAP_M]);
          }
        }
      }
    }
    return rs.map((r) => {
      const cuts = [];
      r.cuts.map(([a, b]) => [Math.max(0, a), Math.min(r.len, b)]).filter(([a, b]) => b > a).sort((m, n) => m[0] - n[0])
        .forEach((c) => {
          const last = cuts[cuts.length - 1];
          if (last && c[0] <= last[1] + 0.01) last[1] = Math.max(last[1], c[1]); else cuts.push(c);
        });
      return { half: r.half, verge: r.verge, len: r.len, ends: r.ends, cuts };
    });
  }

  function lineRuns(line, ys, cuts) {
    // -> the stretches of a line that lie outside `cuts` ([from, to] metres along it, in order, apart), each as
    // { line, ys }; a stretch shorter than 1.5 m is left out
    if (!cuts || !cuts.length) return [{ line, ys }];
    const at = [0];
    for (let i = 1; i < line.length; i++) at.push(at[i - 1] + Math.hypot(line[i][0] - line[i - 1][0], line[i][1] - line[i - 1][1]));
    const len = at[at.length - 1];
    const keep = [];
    let from = 0;
    cuts.forEach(([a, b]) => { if (a - from > 1.5) keep.push([from, Math.min(a, len)]); from = Math.max(from, b); });
    if (len - from > 1.5) keep.push([from, len]);
    const pointAt = (s) => {
      let i = 0;
      while (i < line.length - 2 && at[i + 1] < s) i++;
      const t = at[i + 1] > at[i] ? Math.max(0, Math.min(1, (s - at[i]) / (at[i + 1] - at[i]))) : 0;
      return [[line[i][0] + (line[i + 1][0] - line[i][0]) * t, line[i][1] + (line[i + 1][1] - line[i][1]) * t], ys[i] + (ys[i + 1] - ys[i]) * t];
    };
    return keep.map(([a, b]) => {
      const first = pointAt(a), last = pointAt(b);
      const run = { line: [first[0]], ys: [first[1]] };
      for (let i = 0; i < line.length; i++) if (at[i] > a + 0.05 && at[i] < b - 0.05) { run.line.push(line[i]); run.ys.push(ys[i]); }
      run.line.push(last[0]); run.ys.push(last[1]);
      return run;
    });
  }

  function roadCentreLine(pts, maxStep) {
    // -> the road's points with repeated points dropped and long stretches cut so none is longer than maxStep
    const out = [];
    const step = Math.max(1, Number(maxStep) || 11.5);
    (pts || []).forEach((p) => {
      const x = Number(p && p[0]), z = Number(p && p[1]);
      if (!isFinite(x) || !isFinite(z)) return;
      if (!out.length) { out.push([x, z]); return; }
      const [px, pz] = out[out.length - 1];
      const len = Math.hypot(x - px, z - pz);
      if (len < 0.05) return;
      const n = Math.min(40, Math.ceil(len / step));
      for (let s = 1; s <= n; s++) out.push([px + ((x - px) * s) / n, pz + ((z - pz) * s) / n]);
    });
    return out.length >= 2 ? out : [];
  }

  function ribbonSides(line, halfW) {
    // -> for each point of the line, where the left and the right edge of a ribbon that wide lie, and how sharply
    // the line turns there (0 = straight on). At a bend the edges meet on the line that halves the bend (a mitre),
    // which is held to 1.6 half-widths: a sharper bend is closed with a round patch instead (`bends`).
    const n = line.length, left = [], right = [], bends = [];
    const dir = (i) => {
      const dx = line[i + 1][0] - line[i][0], dz = line[i + 1][1] - line[i][1];
      const l = Math.hypot(dx, dz) || 1;
      return [dx / l, dz / l];
    };
    for (let i = 0; i < n; i++) {
      const a = i > 0 ? dir(i - 1) : dir(0), b = i < n - 1 ? dir(i) : dir(n - 2);
      // x is east and z is south: the left of the way (ux, uz) is (uz, -ux)
      let mx = a[1] + b[1], mz = -(a[0] + b[0]);
      const ml = Math.hypot(mx, mz);
      const cosTurn = a[0] * b[0] + a[1] * b[1];
      if (ml < 1e-6) { mx = b[1]; mz = -b[0]; } else { mx /= ml; mz /= ml; }
      const along = mx * b[1] + mz * -b[0];                      // cosine of half the bend
      const reach = halfW * Math.min(1.6, 1 / Math.max(0.2, along));
      left.push([line[i][0] + mx * reach, line[i][1] + mz * reach]);
      right.push([line[i][0] - mx * reach, line[i][1] - mz * reach]);
      if (i > 0 && i < n - 1 && cosTurn < 0.9) bends.push(i);
    }
    return { left, right, bends };
  }

  function pushFacing(out, a, b, c, fx, fy, fz) {
    // one triangle, wound so that it faces the way (fx, fy, fz)
    const ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
    const vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const base = out.pos.length / 3;
    const flip = nx * fx + ny * fy + nz * fz < 0;
    out.pos.push(a[0], a[1], a[2]);
    if (flip) out.pos.push(c[0], c[1], c[2], b[0], b[1], b[2]); else out.pos.push(b[0], b[1], b[2], c[0], c[1], c[2]);
    out.idx.push(base, base + 1, base + 2);
  }

  function pushDisc(out, x, y, z, r, segs) {
    // a level round patch, facing up
    const n = Math.max(6, segs || 10);
    for (let k = 0; k < n; k++) {
      const a0 = (k / n) * Math.PI * 2, a1 = ((k + 1) / n) * Math.PI * 2;
      pushFacing(out, [x, y, z], [x + Math.cos(a0) * r, y, z + Math.sin(a0) * r], [x + Math.cos(a1) * r, y, z + Math.sin(a1) * r], 0, 1, 0);
    }
  }

  function pushRibbon(out, line, ys, halfW, lift, skirt, caps) {
    // Adds to `out` ({pos: [], idx: []}) a ribbon along `line` ([[x, z], ...]) that lies `lift` above the ground
    // heights `ys`: its top, its two sides down to `skirt` below the top (0 = no sides), a round patch at each
    // sharp bend, and with `caps` a round patch at each end (what closes a join, or rounds off a dead end): `true`
    // for one as wide as the ribbon at both ends, or [radius at the start, radius at the end] (0 = none).
    if (!line || line.length < 2) return 0;
    const { left, right, bends } = ribbonSides(line, halfW);
    for (let i = 0; i < line.length - 1; i++) {
      const y0 = ys[i] + lift, y1 = ys[i + 1] + lift;
      const l0 = [left[i][0], y0, left[i][1]], r0 = [right[i][0], y0, right[i][1]];
      const l1 = [left[i + 1][0], y1, left[i + 1][1]], r1 = [right[i + 1][0], y1, right[i + 1][1]];
      pushFacing(out, l0, r0, r1, 0, 1, 0);
      pushFacing(out, l0, r1, l1, 0, 1, 0);
      if (skirt > 0) {
        const lx = left[i][0] - line[i][0], lz = left[i][1] - line[i][1];
        const lb0 = [l0[0], y0 - skirt, l0[2]], lb1 = [l1[0], y1 - skirt, l1[2]];
        const rb0 = [r0[0], y0 - skirt, r0[2]], rb1 = [r1[0], y1 - skirt, r1[2]];
        pushFacing(out, l0, l1, lb1, lx, 0, lz); pushFacing(out, l0, lb1, lb0, lx, 0, lz);
        pushFacing(out, r0, r1, rb1, -lx, 0, -lz); pushFacing(out, r0, rb1, rb0, -lx, 0, -lz);
      }
    }
    bends.forEach((i) => pushDisc(out, line[i][0], ys[i] + lift, line[i][1], halfW, 10));
    if (caps) {
      const e = line.length - 1;
      const radii = Array.isArray(caps) ? caps : [halfW, halfW];
      if (radii[0] > 0) pushDisc(out, line[0][0], ys[0] + lift, line[0][1], Math.min(halfW, radii[0]), 12);
      if (radii[1] > 0) pushDisc(out, line[e][0], ys[e] + lift, line[e][1], Math.min(halfW, radii[1]), 12);
    }
    return line.length - 1;
  }

  function pushLaneDashes(out, line, ys, offset, lift, share) {
    // the broken white line between two lanes: a dash on each stretch of the line, `offset` metres to its right
    for (let i = 0; i < line.length - 1; i++) {
      const dx = line[i + 1][0] - line[i][0], dz = line[i + 1][1] - line[i][1];
      const len = Math.hypot(dx, dz);
      if (len < 2.5) continue;
      const ux = dx / len, uz = dz / len, rx = -uz, rz = ux;
      const t0 = 0.5 - share / 2, t1 = 0.5 + share / 2;
      const at = (t, side) => [line[i][0] + dx * t + rx * (offset + side), ys[i] + (ys[i + 1] - ys[i]) * t + lift, line[i][1] + dz * t + rz * (offset + side)];
      const a = at(t0, -0.06), b = at(t0, 0.06), c = at(t1, 0.06), d = at(t1, -0.06);
      pushFacing(out, a, b, c, 0, 1, 0);
      pushFacing(out, a, c, d, 0, 1, 0);
    }
  }

  function roadLaneLines(rd) {
    // -> how a road is marked: {oneWay, centre: a yellow line down the middle, lines: [metres right of the middle]}
    const rw = Number(rd.width_m) || 9.0;
    const oneWay = roadOneWay(rd) !== 0;
    const mapped = Math.max(0, Math.min(10, Math.floor(Number(rd.lanes) || 0)));
    const sameWay = oneWay ? Math.max(1, Math.min(5, mapped || (rw >= 10 ? 2 : 1))) : Math.max(1, Math.min(4, mapped ? Math.floor(mapped / 2) : (rw >= 13 ? 2 : 1)));
    const laneWide = rw / (sameWay * (oneWay ? 1 : 2));
    const lines = [];
    for (let k = 1; k < sameWay; k++) {
      if (oneWay) lines.push((k - sameWay / 2) * laneWide);
      else { lines.push(k * laneWide); lines.push(-k * laneWide); }
    }
    return { oneWay, centre: rw >= 8.8 && !oneWay, lines, width: rw };
  }

  const ROAD_RAISE_M = 0.6;
  const ROAD_BED_LIFT_M = 0.17;       // the top of the pavement above the height its road stands at
  const ROAD_TAR_LIFT_M = 0.205;      // the top of the carriageway above it
  const ROAD_TOP_CELL_M = 16;

  function roadGroundLine(line, reach, heightAt) {
    // -> the height a road stands at, at each point of its line: the highest ground across its whole width
    // (`reach` to each side: carriageway and pavement), so that where the ground slopes across a road no grass
    // lies over its edge. Never more than ROAD_RAISE_M above the ground under its middle: the sides of the
    // pavement go further down than that, so nothing shows under it.
    const { left, right } = ribbonSides(line, reach);
    return line.map((p, i) => {
      const mid = heightAt(p[0], p[1]);
      let top = mid;
      [left[i], right[i]].forEach((q) => {
        if (!q) return;
        top = Math.max(top, heightAt(q[0], q[1]), heightAt((p[0] + q[0]) / 2, (p[1] + q[1]) / 2));
      });
      return Math.min(top, mid + ROAD_RAISE_M);
    });
  }

  function chunkRoadArrays(roads, heightAt) {
    // -> everything a chunk's roads are drawn with, as four lists of triangles: the pavement bed, the carriageway,
    // the yellow middle lines and the white lane lines. `heightAt(x, z)` is the ground.
    const bed = { pos: [], idx: [] }, tar = { pos: [], idx: [] }, mid = { pos: [], idx: [] }, lanes = { pos: [], idx: [] };
    const tops = [];
    let drawn = 0;
    const meets = roadJunctions(roads);
    (roads || []).forEach((rd, ri) => {
      const line = roadCentreLine(rd.points, 11.5);
      if (line.length < 2) return;
      const marks = roadLaneLines(rd);
      const half = marks.width / 2, verge = roadVerge(rd), meet = meets[ri];
      const ys = roadGroundLine(line, half + verge, heightAt);
      // the patch at each end: as wide as the road where it ends on nothing, else as wide as the narrowest road there
      const capTar = meet.ends.map((en) => (en ? en.half : half));
      const capBed = meet.ends.map((en, e) => capTar[e] + (en ? en.verge : verge));
      pushRibbon(bed, line, ys, half + verge, ROAD_BED_LIFT_M, 0.75, capBed);
      pushRibbon(tar, line, ys, half, ROAD_TAR_LIFT_M, 0, capTar);
      tops.push({ line, ys, half, reach: half + verge, capTar, capBed });
      const runs = lineRuns(line, ys, meet.cuts);
      if (marks.centre) runs.forEach((run) => pushRibbon(mid, run.line, run.ys, 0.08, 0.235, 0, false));
      marks.lines.forEach((off) => runs.forEach((run) => pushLaneDashes(lanes, run.line, run.ys, off, 0.235, 0.42)));
      drawn++;
    });
    return { bed, tar, mid, lanes, drawn, tops };
  }

  function roadTopIndex(tops) {
    // -> where the tops of a chunk's roads are, to be asked with `roadTopAt`. `tops` is what `chunkRoadArrays`
    // drew them from, and the same shapes are kept here as were drawn (`pushRibbon`): the two triangles of each
    // stretch of carriageway and of pavement, and the level round patches at the bends and the ends. A road
    // stands above the ground wherever the ground slopes across it (`roadGroundLine`), so a wheel or a foot that
    // is on a road stands on the road's top, not on the ground under it.
    const index = { cells: new Map(), parts: [], x0: Infinity, z0: Infinity, x1: -Infinity, z1: -Infinity };
    const put = (part, x0, z0, x1, z1) => {
      const at = index.parts.push(part) - 1;
      index.x0 = Math.min(index.x0, x0); index.z0 = Math.min(index.z0, z0);
      index.x1 = Math.max(index.x1, x1); index.z1 = Math.max(index.z1, z1);
      for (let cx = Math.floor(x0 / ROAD_TOP_CELL_M); cx <= Math.floor(x1 / ROAD_TOP_CELL_M); cx++) {
        for (let cz = Math.floor(z0 / ROAD_TOP_CELL_M); cz <= Math.floor(z1 / ROAD_TOP_CELL_M); cz++) {
          const key = cx * 65536 + cz;
          if (!index.cells.has(key)) index.cells.set(key, []);
          index.cells.get(key).push(at);
        }
      }
    };
    const tri = (tar, p, py, q, qy, r, ry) => put({ tar, ax: p[0], az: p[1], ay: py, bx: q[0], bz: q[1], by: qy, cx: r[0], cz: r[1], cy: ry },
      Math.min(p[0], q[0], r[0]), Math.min(p[1], q[1], r[1]), Math.max(p[0], q[0], r[0]), Math.max(p[1], q[1], r[1]));
    const disc = (tar, x, z, y, r) => { if (r > 0) put({ tar, x, z, y, r }, x - r, z - r, x + r, z + r); };
    (tops || []).forEach((t) => {
      const line = t.line, e = line.length - 1;
      [[true, t.half, ROAD_TAR_LIFT_M, t.capTar], [false, t.reach, ROAD_BED_LIFT_M, t.capBed]].forEach(([tar, halfW, lift, caps]) => {
        const { left, right, bends } = ribbonSides(line, halfW);
        const y = (i) => t.ys[i] + lift;
        for (let i = 0; i < e; i++) {
          tri(tar, left[i], y(i), right[i], y(i), right[i + 1], y(i + 1));
          tri(tar, left[i], y(i), right[i + 1], y(i + 1), left[i + 1], y(i + 1));
        }
        bends.forEach((i) => disc(tar, line[i][0], line[i][1], y(i), halfW));
        [0, e].forEach((i, end) => disc(tar, line[i][0], line[i][1], y(i), Math.min(halfW, (caps && caps[end]) || 0)));
      });
    });
    return index;
  }

  function roadTopAt(index, x, z) {
    // -> the height of the top of the road at a point: of the carriageway where there is one (the highest, where
    // two lie over one another), else of the pavement; null where there is no road
    if (!index || x < index.x0 || x > index.x1 || z < index.z0 || z > index.z1) return null;
    const list = index.cells.get(Math.floor(x / ROAD_TOP_CELL_M) * 65536 + Math.floor(z / ROAD_TOP_CELL_M));
    if (!list) return null;
    let tar = null, bed = null;
    for (let k = 0; k < list.length; k++) {
      const s = index.parts[list[k]];
      let y;
      if (s.r) {
        if (Math.hypot(x - s.x, z - s.z) > s.r) continue;
        y = s.y;
      } else {
        // how much of each corner the point is made of: all three from 0 to 1 when it is inside the triangle
        const d = (s.bz - s.cz) * (s.ax - s.cx) + (s.cx - s.bx) * (s.az - s.cz);
        if (Math.abs(d) < 1e-12) continue;
        const u = ((s.bz - s.cz) * (x - s.cx) + (s.cx - s.bx) * (z - s.cz)) / d;
        const v = ((s.cz - s.az) * (x - s.cx) + (s.ax - s.cx) * (z - s.cz)) / d;
        if (u < -1e-6 || v < -1e-6 || u + v > 1 + 1e-6) continue;
        y = u * s.ay + v * s.by + (1 - u - v) * s.cy;
      }
      if (s.tar) tar = tar === null ? y : Math.max(tar, y);
      else bed = bed === null ? y : Math.max(bed, y);
    }
    return tar !== null ? tar : bed;
  }

  function standHeight(ground, tops, x, z) {
    // -> what somebody or something at (x, z) stands on: the top of the road where one lies over the ground there,
    // else the ground. `tops` are the road tops of the chunks that are loaded (`roadTopIndex`).
    let top = ground;
    for (let i = 0; i < tops.length; i++) {
      const y = roadTopAt(tops[i], x, z);
      if (y !== null && y > top) top = y;
    }
    return top;
  }

  function roomSpot(room, it) {
    // -> [x, z] of a piece of furniture in a building standing at (room.x, room.z) with outline room.w by room.d,
    // or null when the piece has no place inside its walls. The place is (it.dx, it.dz) from the middle of the
    // room; a piece without one is taken where it was put, if that is inside.
    const hasPlace = typeof it.dx === 'number' && typeof it.dz === 'number';
    const dx = hasPlace ? it.dx : Number(it.x) - room.x, dz = hasPlace ? it.dz : Number(it.z) - room.z;
    if (!isFinite(dx) || !isFinite(dz)) return null;
    if (Math.abs(dx) > room.w / 2 - 0.25 || Math.abs(dz) > room.d / 2 - 0.25) return null;
    return [room.x + dx, room.z + dz];
  }

  // ---- The tag a piece of furniture carries
  // Every kind of piece has a tag in the catalogue the manager sends (`cbm/interiors.py`, PIECE_TAGS): what the
  // piece is for, where it is usually put, and the rules it is stood by. The world shows it when the (i) button
  // of a piece is pressed ("The tag of an object"), and for a kind chosen in the furnishing strip.
  function pieceTagCard(it, catalog) {
    // -> what to show for a piece (or for a bare kind: {kind}): {title, name, what, where, rules, by}; null when
    // the catalogue has no tag for it
    const cat = it && ((catalog || {})[it.mesh_kind] || (catalog || {})[it.kind]);
    const tag = cat && cat.tag;
    if (!tag) return null;
    const title = `${tag.emoji || cat.emoji || ''} ${tag.label || cat.label || ''}`.trim();
    const own = it.label && it.label !== (tag.label || cat.label) ? String(it.label) : '';
    return {
      title, name: own, what: String(tag.what || ''), where: String(tag.where || ''),
      rules: Array.isArray(tag.rules) ? tag.rules.map(String) : [],
      by: String(it.by || it.placed_by || ''),
    };
  }

  // ---- The tag of an object: hidden until it is asked for
  // An object in the town carries only its kind. What the kind is, where it goes and its rules are in the item
  // library the manager sends once (`cbm/item_library.py`, `for_viewer`): kind -> [name, emoji, how tall, what,
  // where, group, rules]. Nothing of it is shown while the town is walked. Whoever is played has to come within
  // INFO_NEAR_M of an object for its (i) button to appear on it, and the tag is shown only when that is pressed.
  const INFO_NEAR_M = 3;
  const INFO_AWAY_M = 6;          // an open tag is put down when they have walked this far from its object
  const INFO_MOST = 3;            // the (i) buttons shown at once: the nearest objects
  const INFO_BUTTON_UP_M = 1.7;   // a button is no higher than this above the ground, however tall its object

  function libraryKind(kind, library) {
    // -> the kind the library files an object under ('' when it has none): the kind itself or another name for it
    const items = (library && library.items) || {}, k = String(kind || '');
    if (!k) return '';
    if (items[k]) return k;
    const other = ((library && library.alias) || {})[k];
    return other && items[other] ? other : '';
  }

  function objectCard(spot, library, catalog) {
    // -> what the tag of an object says: {title, name, what, where, rules, by, kind}; null when neither the
    // catalogue of the rooms nor the library knows it. spot: {kind, it?: the piece of a room, label?, by?}
    if (!spot) return null;
    const it = spot.it || { kind: spot.kind, label: spot.label, by: spot.by };
    const kind = libraryKind(it.mesh_kind || it.kind || spot.kind, library);
    const piece = pieceTagCard(it, catalog);
    if (piece) return { ...piece, kind: kind || String(it.kind || '') };
    if (!kind) return null;
    const row = library.items[kind];
    const own = spot.label && spot.label !== row[0] ? String(spot.label) : '';
    return {
      title: `${row[1] || ''} ${row[0] || kind}`.trim(), name: own, what: String(row[3] || ''), where: String(row[4] || ''),
      rules: Array.isArray(row[6]) ? row[6].map(String) : [], by: String(spot.by || ''), kind,
    };
  }

  function infoSpotsNear(spots, x, z, reach, most) {
    // -> the objects whose (i) button shows: those within `reach` metres of (x, z), nearest first, `most` at the
    // most, each with how far it is (`far`). Two of a kind standing on one spot are one button.
    const near = [];
    (spots || []).forEach((s) => {
      const far = Math.hypot(s.x - x, s.z - z);
      if (far <= reach) near.push({ ...s, far });
    });
    near.sort((a, b) => a.far - b.far || String(a.kind).localeCompare(String(b.kind)));
    const out = [];
    near.forEach((s) => {
      if (out.length < most && !out.some((o) => o.kind === s.kind && Math.hypot(o.x - s.x, o.z - s.z) < 0.5)) out.push(s);
    });
    return out;
  }

  function infoSpotKey(s) {
    // one object, told from the next: its kind and where it stands
    return s ? `${s.kind}@${Math.round(s.x * 10)},${Math.round(s.z * 10)}` : '';
  }

  function infoButtonSpot(ndcX, ndcY, ndcZ, wide, high, half) {
    // where on the view a button goes for a point the camera has projected (-1..1 across and up, and its depth)
    // -> [left, top] in pixels; null when the point is behind the eye or the button would not be wholly in view
    if (!(ndcZ > -1 && ndcZ < 1)) return null;
    const px = (ndcX * 0.5 + 0.5) * wide, py = (-ndcY * 0.5 + 0.5) * high;
    if (px < half || py < half || px > wide - half || py > high - half) return null;
    return [px, py];
  }

  // ---- Looking round the world: the sums behind zoom, pan and tilt
  const ORBIT_PITCH_MIN = -1.49;      // looking almost straight down
  const ORBIT_PITCH_MAX = 0.34;       // looking up from the ground: as far as the camera itself can go
  const CAMERA_FOV_DEG = 68;

  function wheelZoomFactor(deltaY, deltaMode, pinch, pageH) {
    // a turn of the wheel -> what the camera's distance is multiplied by. It goes by how far the wheel turned, so
    // one notch of a mouse wheel is one step (15%) and the stream of small turns of a trackpad adds up to the same.
    let px = Number(deltaY) || 0;
    if (deltaMode === 1) px *= 33; else if (deltaMode === 2) px *= (Number(pageH) || 800);
    return Math.exp(Math.max(-0.7, Math.min(0.7, px * (pinch ? 0.011 : 0.0014))));
  }

  function groundUnderPixel(pose, px, py, viewW, viewH, planeY) {
    // -> [x, z] of the level ground (height planeY) seen at a point of the view, or null if that point looks at
    // the sky. `pose` is the camera: {eye: [x, y, z], look: [x, y, z], fov: degrees up and down}.
    const e = pose.eye, l = pose.look;
    let fx = l[0] - e[0], fy = l[1] - e[1], fz = l[2] - e[2];
    const fl = Math.hypot(fx, fy, fz) || 1;
    fx /= fl; fy /= fl; fz /= fl;
    let rx = -fz, rz = fx;                                       // forward x up
    const rl = Math.hypot(rx, rz);
    if (rl < 1e-6) return null;
    rx /= rl; rz /= rl;
    const ux = -rz * fy, uy = rz * fx - rx * fz, uz = rx * fy;   // right x forward
    const tanV = Math.tan(((pose.fov || CAMERA_FOV_DEG) * Math.PI) / 360);
    const sx = ((px / Math.max(1, viewW)) * 2 - 1) * tanV * (viewW / Math.max(1, viewH));
    const sy = (1 - (py / Math.max(1, viewH)) * 2) * tanV;
    const dx = fx + rx * sx + ux * sy, dy = fy + uy * sy, dz = fz + rz * sx + uz * sy;
    if (dy > -1e-3) return null;
    const t = (planeY - e[1]) / dy;
    if (!(t > 0)) return null;
    return [e[0] + dx * t, e[2] + dz * t];
  }

  function zoomAboutPoint(focus, point, factor, reach) {
    // -> the focus after a zoom that keeps `point` (the ground under the pointer) where it is in the view. A point
    // further off than `reach` is brought in to it, so a pointer near the skyline does not fling the view away.
    let gx = point[0] - focus[0], gz = point[1] - focus[1];
    const far = Math.hypot(gx, gz);
    if (reach > 0 && far > reach) { gx *= reach / far; gz *= reach / far; }
    return [focus[0] + gx * (1 - factor), focus[1] + gz * (1 - factor)];
  }

  function grabPanShift(pose, from, to, viewW, viewH, planeY, most) {
    // -> how far the focus moves so that the ground taken hold of at `from` ([px, py]) follows the pointer to `to`;
    // null when either point is on the sky or the move would be further than `most` metres (near the skyline).
    const a = groundUnderPixel(pose, from[0], from[1], viewW, viewH, planeY);
    const b = groundUnderPixel(pose, to[0], to[1], viewW, viewH, planeY);
    if (!a || !b) return null;
    const sx = a[0] - b[0], sz = a[1] - b[1];
    if (Math.hypot(sx, sz) > most) return null;
    return [sx, sz];
  }

  // ---- Campfires: where agents met to talk something through (the manager's record: `cbm/campfires.py`). The
  // view asks only for the few nearest, as headlines, and for one campfire's summary or whole talk when its
  // button is pressed. Plain numbers and lists (no page, no three.js), which is how they are tested.
  const CAMPFIRE_ASK_S = 12;          // how often the view asks which campfires are near
  const CAMPFIRE_REACH_M = 600;       // how far round whoever is played it asks
  const CAMPFIRE_BUTTON_M = 140;      // within this a campfire carries a button that opens its record
  const CAMPFIRE_BUTTONS = 4;         // the nearest so many
  const CAMPFIRE_BUTTON_UP_M = 2.4;   // the button floats this far above the fire

  // The manager's answer made safe to draw from: rows with an id and a place, and no more than it sends.
  function campfireRows(payload) {
    const list = payload && Array.isArray(payload.campfires) ? payload.campfires : [];
    const rows = [];
    for (const r of list) {
      if (!r || typeof r.id !== 'string' || !isFinite(r.x) || !isFinite(r.z)) continue;
      rows.push({
        id: r.id, x: Number(r.x), z: Number(r.z), open: !!r.open,
        topic: String(r.topic || ''), headline: String(r.headline || r.topic || ''),
        turns: Math.max(0, Number(r.turns) || 0), people: Math.max(0, Number(r.people) || 0),
      });
      if (rows.length >= 24) break;
    }
    return rows;
  }

  // The campfires that carry a button: the nearest few within reach, burning ones first.
  function campfiresInReach(rows, x, z, reach, most) {
    return (rows || [])
      .map((r) => ({ row: r, far: Math.hypot(r.x - x, r.z - z) }))
      .filter((c) => c.far <= reach)
      .sort((a, b) => (a.row.open === b.row.open ? a.far - b.far : (a.row.open ? -1 : 1)))
      .slice(0, most);
  }

  // Where a campfire's button goes on the screen (pixels), or null when it is behind the eye or off the view.
  function campfireScreenSpot(ndcX, ndcY, ndcZ, wide, high, half) {
    if (!(ndcZ > -1 && ndcZ < 1)) return null;
    const px = (ndcX * 0.5 + 0.5) * wide, py = (-ndcY * 0.5 + 0.5) * high;
    if (px < half || py < half || px > wide - half || py > high - half) return null;
    return [px, py];
  }

  // What the panel says about one campfire, from the manager's summary (or whole talk) of it. Only words: the
  // page writes every one of them as text, never as markup.
  function campfirePanelLines(c) {
    if (!c) return null;
    const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
    const people = Array.isArray(c.people) ? c.people : [];
    const turns = Math.max(0, Number(c.turns) || 0);
    const state = c.open
      ? `Burning · ${n(Number(c.present) || 0, 'agent', 'agents')} here · ${n(turns, 'turn', 'turns')}`
      : `Out · ${n(people.length, 'agent', 'agents')} took part · ${n(turns, 'turn', 'turns')}`;
    let summary = String(c.summary || '');
    if (!summary) {
      summary = c.open ? 'Still burning. Its summary is written after it goes out.'
        : (c.summary_state === 'waiting' ? 'Its summary is not written yet: the local model writes it when it is free.' : '');
    }
    return {
      title: String(c.topic || 'Campfire'),
      state,
      headline: c.headline && c.headline !== c.topic ? String(c.headline) : '',
      summary,
      written: c.summary_state === 'written',
      tags: (Array.isArray(c.tags) ? c.tags : []).map((t) => '#' + String(t)).join(' '),
      who: people.map((p) => `${String(p.name || '?')} (${String(p.handle || '')})`).join(', '),
      talk: Array.isArray(c.talk) ? c.talk.map((t) => ({ n: Number(t.n) || 0, by: String(t.by || '?'), text: String(t.text || '') })) : null,
      turns,
    };
  }

  // ---- A phone in the hand: the sums behind the thumbstick, the glide after a swipe and how sharp the town is
  // drawn. Plain numbers (no page, no three.js), which is how they are tested.
  const STICK_DEAD = 0.14;            // a thumb resting on the stick is not a step

  function stickVector(dx, dy, reach) {
    // how far the thumb is from where the stick stands (pixels) -> {x, y, kx, ky}: the push each way (-1..1) and
    // where the knob is drawn. Nothing inside the dead middle; from its edge the push grows evenly to full at `reach`.
    const d = Math.hypot(dx, dy), r = Math.max(1, reach);
    if (d < 1e-6) return { x: 0, y: 0, kx: 0, ky: 0 };
    const k = Math.min(1, d / r);
    const push = k <= STICK_DEAD ? 0 : (k - STICK_DEAD) / (1 - STICK_DEAD);
    return { x: (dx / d) * push, y: (dy / d) * push, kx: (dx / d) * k * r, ky: (dy / d) * k * r };
  }

  function stickHome(x, y, boxW, boxH, half) {
    // -> where the stick stands for a thumb that came down at (x, y) of its corner of the view: under the thumb,
    // and whole inside the corner (boxW by boxH), so no part of it is off the screen.
    return [Math.max(half, Math.min(Math.max(half, boxW - half), x)), Math.max(half, Math.min(Math.max(half, boxH - half), y))];
  }

  const GLIDE_FROM_PX_S = 140;        // a finger lifted slower than this lets go without a glide
  const GLIDE_MOST_PX_S = 2600;
  function swipeSpeed(trail, now) {
    // trail: where the finger was over its last moments, [{t (seconds), x, y}], oldest first -> [px/s, px/s] as it
    // lifted, or null when it had come to rest (or hardly moved): then the view stays where it was left.
    if (!trail || trail.length < 2) return null;
    const last = trail[trail.length - 1];
    if (now - last.t > 0.09) return null;
    let first = last;
    for (let i = trail.length - 2; i >= 0 && last.t - trail[i].t <= 0.12; i--) first = trail[i];
    const span = last.t - first.t;
    if (span < 0.02) return null;
    let vx = (last.x - first.x) / span, vy = (last.y - first.y) / span;
    const v = Math.hypot(vx, vy);
    if (v < GLIDE_FROM_PX_S) return null;
    if (v > GLIDE_MOST_PX_S) { vx *= GLIDE_MOST_PX_S / v; vy *= GLIDE_MOST_PX_S / v; }
    return [vx, vy];
  }
  function glideStep(v, dt) {
    // the glide a moment later: it loses five sixths of its speed every fifth of a second (so it carries on about
    // a ninth of what the finger was doing in a second), and is over (null) once it is hardly moving.
    const k = Math.exp(-Math.max(0, dt) * 9);
    const vx = v[0] * k, vy = v[1] * k;
    return Math.hypot(vx, vy) < 14 ? null : [vx, vy];
  }

  // How sharp the town is drawn: a share of the screen's own sharpness. A phone that cannot keep up at full
  // sharpness draws fewer dots and keeps its frame rate; it goes back up when there is room, and waits longer
  // each time going up turns out to be more than it can hold.
  const SHARP_STEPS = [1, 0.85, 0.72, 0.6, 0.5];
  const SHARP_SLOW_MS = 23.5;         // frames further apart than this (under about 42 a second): too slow
  const SHARP_QUICK_MS = 18.5;        // frames closer than this (54 a second or more): room to spare
  function sharpnessStep(state, gapMs, workMs, dt) {
    // state: {step, slow, quick, wait, backoff, sinceUp} (or null to begin); gapMs: frame to frame, smoothed;
    // workMs: what the page's own code spends on a frame. -> the state a moment later. A frame that is slow
    // because the page's own code is (workMs most of gapMs) is not helped by drawing fewer dots, so it is let be.
    const s = Object.assign({ step: 0, slow: 0, quick: 0, wait: 0, backoff: 40, sinceUp: 1e9 }, state || {});
    s.wait = Math.max(0, s.wait - dt);
    s.sinceUp += dt;
    if (gapMs > SHARP_SLOW_MS && workMs < gapMs * 0.7) { s.slow += dt; s.quick = 0; }
    else if (gapMs < SHARP_QUICK_MS) { s.quick += dt; s.slow = Math.max(0, s.slow - dt); }
    else { s.quick = 0; s.slow = Math.max(0, s.slow - dt); }
    if (s.slow > 2 && s.step < SHARP_STEPS.length - 1) {
      s.step++; s.slow = 0; s.quick = 0;
      if (s.sinceUp < 10) { s.wait = s.backoff; s.backoff = Math.min(600, s.backoff * 2); }   // it had just gone up, and could not hold it
    } else if (s.quick > 6 && s.wait <= 0 && s.step > 0) {
      s.step--; s.quick = 0; s.slow = 0; s.sinceUp = 0;
    }
    return s;
  }
  function sharpnessOf(step, screenRatio, least) {
    // -> the dots drawn for each dot of the page: never more than twice, and never under one (or under the
    // screen's own, where that is less), so a screen that is not a sharp one is left as it is. `least`: a page made for
    // a small machine may say how far under one it lets the town go (web/world-window.js).
    const full = Math.min(Number(screenRatio) || 1, 2);
    return Math.max(Math.min(full, least > 0 ? Math.min(1, least) : 1), full * SHARP_STEPS[Math.max(0, Math.min(SHARP_STEPS.length - 1, step | 0))]);
  }

  // ---- The character: how they look (the wardrobe) and how they move. Plain numbers and lists (no three.js),
  // which is how they are tested. A look is what the wardrobe saves; `figureParts` turns it into the boxes a
  // figure is made of, hung on joints; `stepWalker` moves them and `walkerPose` bends the joints.
  const LOOK_OPTIONS = {
    frame: ['broad', 'narrow'],
    build: ['slim', 'average', 'athletic', 'heavy'],
    hair: ['bald', 'buzz', 'short', 'slick', 'long', 'ponytail', 'bun', 'afro', 'mohawk'],
    beard: ['none', 'stubble', 'moustache', 'goatee', 'full'],
    top: ['tee', 'tank', 'shirt', 'tropical', 'hoodie', 'jacket', 'suit', 'none'],
    bottom: ['jeans', 'shorts', 'cargo', 'joggers', 'skirt', 'slacks'],
    shoes: ['sneakers', 'hightops', 'boots', 'sandals', 'dress'],
    hat: ['none', 'cap', 'beanie', 'fedora', 'bucket', 'visor'],
    glasses: ['none', 'shades', 'aviators', 'round'],
    extras: ['chain', 'watch', 'backpack'],
  };
  const LOOK_LABELS = {
    broad: 'Broad', narrow: 'Narrow', slim: 'Slim', average: 'Average', athletic: 'Athletic', heavy: 'Heavy',
    bald: 'Bald', buzz: 'Buzz cut', short: 'Short', slick: 'Slicked', long: 'Long', ponytail: 'Ponytail', bun: 'Bun', afro: 'Afro', mohawk: 'Mohawk',
    none: 'None', stubble: 'Stubble', moustache: 'Moustache', goatee: 'Goatee', full: 'Full beard',
    tee: 'T-shirt', tank: 'Tank top', shirt: 'Shirt', tropical: 'Tropical shirt', hoodie: 'Hoodie', jacket: 'Jacket', suit: 'Suit jacket',
    jeans: 'Jeans', shorts: 'Shorts', cargo: 'Cargo trousers', joggers: 'Joggers', skirt: 'Skirt', slacks: 'Slacks',
    sneakers: 'Sneakers', hightops: 'High-tops', boots: 'Boots', sandals: 'Sandals', dress: 'Dress shoes',
    cap: 'Cap', beanie: 'Beanie', fedora: 'Fedora', bucket: 'Bucket hat', visor: 'Visor',
    shades: 'Shades', aviators: 'Aviators', round: 'Round glasses',
    chain: 'Chain', watch: 'Watch', backpack: 'Backpack',
  };
  const LOOK_COLOURS = {
    skin: ['#f6d7c3', '#eac0a2', '#d9a27c', '#c68a5e', '#a66c46', '#84512f', '#633a20', '#3f2517'],
    hair: ['#0f0d0c', '#2b1d14', '#4a2f1d', '#7a4a26', '#b8803d', '#e2c275', '#b9b9b9', '#b3321f', '#f472b6', '#22d3ee'],
    cloth: ['#f8fafc', '#cbd5e1', '#64748b', '#1e293b', '#0b0f19', '#ef4444', '#f97316', '#f59e0b', '#fde047', '#22c55e',
      '#14b8a6', '#22d3ee', '#3b82f6', '#27364f', '#8b5cf6', '#f472b6', '#fb7185', '#a16207', '#d6c7a1', '#7c2d12'],
    shoe: ['#f8fafc', '#0b0f19', '#64748b', '#7c4a26', '#ef4444', '#22d3ee', '#f472b6', '#fde047'],
  };
  const LOOK_DEFAULT = {
    frame: 'broad', build: 'average', height: 1.0, skin: '#d9a27c',
    hair: 'short', hairColor: '#2b1d14', beard: 'none',
    top: 'tee', topColor: '#f59e0b', topAccent: '#f8fafc',
    bottom: 'jeans', bottomColor: '#27364f',
    shoes: 'sneakers', shoeColor: '#f8fafc',
    hat: 'none', hatColor: '#0b0f19', glasses: 'none', extras: [],
  };
  const LOOK_COLOUR_KEYS = ['skin', 'hairColor', 'topColor', 'topAccent', 'bottomColor', 'shoeColor', 'hatColor'];
  const LOOK_PRESETS = [
    { id: 'beach', label: 'Beach Day', look: { top: 'tropical', topColor: '#f472b6', topAccent: '#22d3ee', bottom: 'shorts', bottomColor: '#f8fafc', shoes: 'sandals', shoeColor: '#7c4a26', hat: 'none', glasses: 'shades', extras: ['chain'] } },
    { id: 'street', label: 'Street', look: { top: 'hoodie', topColor: '#1e293b', topAccent: '#f8fafc', bottom: 'joggers', bottomColor: '#64748b', shoes: 'hightops', shoeColor: '#ef4444', hat: 'cap', hatColor: '#0b0f19', glasses: 'none', extras: ['backpack'] } },
    { id: 'boardwalk', label: 'Boardwalk', look: { top: 'tank', topColor: '#f8fafc', topAccent: '#22d3ee', bottom: 'shorts', bottomColor: '#22d3ee', shoes: 'sneakers', shoeColor: '#f8fafc', hat: 'visor', hatColor: '#f472b6', glasses: 'aviators', extras: ['watch'] } },
    { id: 'suit', label: 'Downtown Suit', look: { top: 'suit', topColor: '#27364f', topAccent: '#ef4444', bottom: 'slacks', bottomColor: '#27364f', shoes: 'dress', shoeColor: '#0b0f19', hat: 'none', glasses: 'aviators', extras: ['watch'] } },
    { id: 'night', label: 'Night Out', look: { top: 'jacket', topColor: '#0b0f19', topAccent: '#f472b6', bottom: 'jeans', bottomColor: '#0b0f19', shoes: 'boots', shoeColor: '#0b0f19', hat: 'none', glasses: 'none', extras: ['chain', 'watch'] } },
    { id: 'tourist', label: 'Tourist', look: { top: 'shirt', topColor: '#fde047', topAccent: '#f8fafc', bottom: 'cargo', bottomColor: '#d6c7a1', shoes: 'sneakers', shoeColor: '#64748b', hat: 'bucket', hatColor: '#d6c7a1', glasses: 'round', extras: ['backpack'] } },
  ];

  function cleanLook(raw) {
    // -> a whole, valid look from whatever was saved or asked for: anything unknown falls back to the default
    const src = raw && typeof raw === 'object' ? raw : {};
    const out = {};
    Object.keys(LOOK_DEFAULT).forEach((key) => {
      const want = src[key];
      if (key === 'height') {
        const hgt = Number(want);
        out.height = Number.isFinite(hgt) ? Math.round(Math.max(0.9, Math.min(1.1, hgt)) * 100) / 100 : LOOK_DEFAULT.height;
      } else if (key === 'extras') {
        const asked = Array.isArray(want) ? want : [];
        out.extras = LOOK_OPTIONS.extras.filter((x) => asked.includes(x));
      } else if (LOOK_COLOUR_KEYS.includes(key)) {
        out[key] = /^#[0-9a-f]{6}$/i.test(String(want || '')) ? String(want).toLowerCase() : LOOK_DEFAULT[key];
      } else {
        out[key] = LOOK_OPTIONS[key].includes(want) ? want : LOOK_DEFAULT[key];
      }
    });
    return out;
  }

  function lookFromSeed(seed, colour) {
    // -> the look somebody has before anyone has dressed them: always the same for the same name, and in their
    // own colour where they have one, so the people in the street do not all look alike
    const pick = (list, key) => list[Math.min(list.length - 1, Math.floor(textHash(`${seed}:${key}`) * list.length))];
    return cleanLook({
      frame: pick(LOOK_OPTIONS.frame, 'frame'), build: pick(LOOK_OPTIONS.build, 'build'),
      height: 0.94 + textHash(`${seed}:height`) * 0.12,
      skin: pick(LOOK_COLOURS.skin, 'skin'), hair: pick(LOOK_OPTIONS.hair, 'hair'), hairColor: pick(LOOK_COLOURS.hair.slice(0, 7), 'hairColor'),
      beard: textHash(`${seed}:beardy`) < 0.3 ? pick(LOOK_OPTIONS.beard, 'beard') : 'none',
      top: pick(LOOK_OPTIONS.top.filter((t) => t !== 'none'), 'top'),
      topColor: /^#[0-9a-f]{6}$/i.test(String(colour || '')) ? colour : pick(LOOK_COLOURS.cloth, 'topColor'),
      topAccent: pick(LOOK_COLOURS.cloth, 'topAccent'),
      bottom: pick(LOOK_OPTIONS.bottom, 'bottom'), bottomColor: pick(['#27364f', '#1e293b', '#0b0f19', '#64748b', '#d6c7a1', '#a16207', '#f8fafc'], 'bottomColor'),
      shoes: pick(LOOK_OPTIONS.shoes, 'shoes'), shoeColor: pick(LOOK_COLOURS.shoe, 'shoeColor'),
      hat: textHash(`${seed}:hatted`) < 0.35 ? pick(LOOK_OPTIONS.hat, 'hat') : 'none', hatColor: pick(LOOK_COLOURS.cloth, 'hatColor'),
      glasses: textHash(`${seed}:specs`) < 0.3 ? pick(LOOK_OPTIONS.glasses, 'glasses') : 'none',
      extras: LOOK_OPTIONS.extras.filter((x) => textHash(`${seed}:${x}`) < 0.22),
    });
  }

  function randomLook(rand) {
    const r = typeof rand === 'function' ? rand : Math.random;
    const pick = (list) => list[Math.min(list.length - 1, Math.floor(r() * list.length))];
    return cleanLook({
      frame: pick(LOOK_OPTIONS.frame), build: pick(LOOK_OPTIONS.build), height: 0.92 + r() * 0.16,
      skin: pick(LOOK_COLOURS.skin), hair: pick(LOOK_OPTIONS.hair), hairColor: pick(LOOK_COLOURS.hair), beard: r() < 0.35 ? pick(LOOK_OPTIONS.beard) : 'none',
      top: pick(LOOK_OPTIONS.top), topColor: pick(LOOK_COLOURS.cloth), topAccent: pick(LOOK_COLOURS.cloth),
      bottom: pick(LOOK_OPTIONS.bottom), bottomColor: pick(LOOK_COLOURS.cloth),
      shoes: pick(LOOK_OPTIONS.shoes), shoeColor: pick(LOOK_COLOURS.shoe),
      hat: r() < 0.45 ? pick(LOOK_OPTIONS.hat) : 'none', hatColor: pick(LOOK_COLOURS.cloth),
      glasses: r() < 0.4 ? pick(LOOK_OPTIONS.glasses) : 'none', extras: LOOK_OPTIONS.extras.filter(() => r() < 0.3),
    });
  }

  // what an outfit is: the clothes, and none of the body under them
  const OUTFIT_KEYS = ['top', 'topColor', 'topAccent', 'bottom', 'bottomColor', 'shoes', 'shoeColor', 'hat', 'hatColor', 'glasses', 'extras'];
  function outfitOf(look) {
    const whole = cleanLook(look), out = {};
    OUTFIT_KEYS.forEach((key) => { out[key] = whole[key]; });
    return out;
  }
  function wearOutfit(look, outfit) {
    // -> the same person in other clothes: whatever the outfit leaves out, they keep on
    const out = cleanLook(look);
    const dressed = cleanLook(Object.assign({}, out, outfit || {}));
    OUTFIT_KEYS.forEach((key) => { out[key] = dressed[key]; });
    return out;
  }

  const shadeHex = (hex, by) => mixHex(hex, by < 0 ? '#000000' : '#ffffff', Math.min(1, Math.abs(by)));

  const FIGURE_BUILDS = {
    //          chest wide, deep   waist wide, deep   hips    limbs
    slim: { chest: [0.38, 0.2], waist: [0.31, 0.18], hip: 0.3, limb: 0.88 },
    average: { chest: [0.43, 0.225], waist: [0.36, 0.2], hip: 0.33, limb: 1.0 },
    athletic: { chest: [0.49, 0.245], waist: [0.36, 0.21], hip: 0.34, limb: 1.12 },
    heavy: { chest: [0.5, 0.3], waist: [0.5, 0.33], hip: 0.44, limb: 1.2 },
  };
  const FIGURE_HIP_Y = 0.92, FIGURE_KNEE_DROP = 0.43, FIGURE_WAIST_Y = 0.98, FIGURE_EYE_Y = 1.72;

  function figureParts(rawLook) {
    // -> {look, scale, eye, joints: {name: {parent, at}}, parts: [{j: joint, s: [wide, high, deep], p: [x, y, z],
    //     c: colour, k: what it is made of, tag}]}: the standing figure, 1.83 m at scale 1, feet on y = 0, facing +z
    const look = cleanLook(rawLook);
    const b = FIGURE_BUILDS[look.build];
    const narrow = look.frame === 'narrow';
    const chestW = b.chest[0] * (narrow ? 0.9 : 1), chestD = b.chest[1];
    const waistW = b.waist[0] * (narrow ? 0.96 : 1), waistD = b.waist[1];
    const hipW = b.hip * (narrow ? 1.08 : 1);
    const limb = b.limb * (narrow ? 0.92 : 1);
    const thigh = [0.15 * limb, 0.16 * limb], shin = [0.12 * limb, 0.13 * limb];
    const upper = [0.1 * limb, 0.11 * limb], fore = [0.085 * limb, 0.09 * limb];
    const shoulderX = chestW / 2 + upper[0] / 2 - 0.005;
    const front = chestD / 2, belly = waistD / 2;
    const joints = {
      body: { parent: 'root', at: [0, 0, 0] },
      hipL: { parent: 'body', at: [-hipW * 0.27, FIGURE_HIP_Y, 0] }, hipR: { parent: 'body', at: [hipW * 0.27, FIGURE_HIP_Y, 0] },
      kneeL: { parent: 'hipL', at: [0, -FIGURE_KNEE_DROP, 0] }, kneeR: { parent: 'hipR', at: [0, -FIGURE_KNEE_DROP, 0] },
      torso: { parent: 'body', at: [0, FIGURE_WAIST_Y, 0] },
      shoulderL: { parent: 'torso', at: [-shoulderX, 0.47, 0] }, shoulderR: { parent: 'torso', at: [shoulderX, 0.47, 0] },
      elbowL: { parent: 'shoulderL', at: [0, -0.29, 0] }, elbowR: { parent: 'shoulderR', at: [0, -0.29, 0] },
      head: { parent: 'torso', at: [0, 0.6, 0] },
    };
    const parts = [];
    const add = (tag, j, s, p, c, k) => parts.push({ tag, j, s, p, c, k: k || 'cloth' });
    const both = (tag, joint, s, p, c, k) => {       // the same thing on the left and on the right
      add(`${tag}L`, `${joint}L`, s, [-p[0], p[1], p[2]], c, k);
      add(`${tag}R`, `${joint}R`, s, [p[0], p[1], p[2]], c, k);
    };
    const pair = (tag, j, s, p, c, k) => {           // two of a thing on one joint, either side of its middle
      add(`${tag}L`, j, s, [-p[0], p[1], p[2]], c, k);
      add(`${tag}R`, j, s, [p[0], p[1], p[2]], c, k);
    };
    const skin = look.skin, top = look.topColor, low = look.bottomColor;

    // legs and what is worn on them
    const bareLegs = look.bottom === 'shorts' || look.bottom === 'skirt';
    both('thigh', 'hip', [thigh[0], 0.45, thigh[1]], [0, -0.215, 0], bareLegs ? skin : low, bareLegs ? 'skin' : 'cloth');
    both('shin', 'knee', [shin[0], 0.4, shin[1]], [0, -0.2, 0], bareLegs ? skin : low, bareLegs ? 'skin' : 'cloth');
    add('pelvis', 'body', [hipW, 0.16, waistD + 0.01], [0, 0.94, 0], low);
    if (look.bottom === 'shorts') both('shortsLeg', 'hip', [thigh[0] + 0.035, 0.27, thigh[1] + 0.035], [0, -0.125, 0], low);
    if (look.bottom === 'skirt') add('skirt', 'body', [hipW + 0.1, 0.34, waistD + 0.12], [0, 0.8, 0], low);
    if (look.bottom === 'cargo') both('cargoPocket', 'hip', [0.03, 0.12, 0.1], [thigh[0] / 2 + 0.012, -0.26, 0], shadeHex(low, -0.18));
    if (look.bottom === 'joggers') both('cuff', 'knee', [shin[0] + 0.02, 0.05, shin[1] + 0.02], [0, -0.375, 0], shadeHex(low, -0.3));
    if (['jeans', 'cargo', 'slacks'].includes(look.bottom)) {
      add('belt', 'body', [waistW + 0.014, 0.04, waistD + 0.014], [0, 1.01, 0], '#1f2937', 'leather');
      add('buckle', 'body', [0.045, 0.034, 0.012], [0, 1.01, belly + 0.01], '#d4af37', 'metal');
    }

    // feet
    if (look.shoes === 'sandals') {
      both('sole', 'knee', [0.11, 0.025, 0.27], [0, -0.4775, 0.05], look.shoeColor, 'leather');
      both('foot', 'knee', [0.095, 0.05, 0.24], [0, -0.44, 0.045], skin, 'skin');
      both('strap', 'knee', [0.115, 0.02, 0.04], [0, -0.41, 0.07], look.shoeColor, 'leather');
    } else {
      const dress = look.shoes === 'dress', boots = look.shoes === 'boots';
      both('sole', 'knee', [dress ? 0.105 : 0.115, 0.035, dress ? 0.285 : 0.275], [0, -0.4725, 0.05], dress || boots ? '#0b0f19' : '#f8fafc', 'leather');
      both('shoe', 'knee', [dress ? 0.1 : 0.11, 0.07, dress ? 0.28 : 0.26], [0, -0.42, 0.045], look.shoeColor, 'leather');
      if (look.shoes === 'hightops') both('shoeShaft', 'knee', [shin[0] + 0.02, 0.09, shin[1] + 0.02], [0, -0.36, 0], look.shoeColor, 'leather');
      if (boots) both('shoeShaft', 'knee', [shin[0] + 0.022, 0.17, shin[1] + 0.022], [0, -0.32, 0], look.shoeColor, 'leather');
    }

    // body and what is worn on it
    const bare = look.top === 'none';
    add('abdomen', 'torso', [waistW, 0.24, waistD], [0, 0.1, 0], bare ? skin : top, bare ? 'skin' : 'cloth');
    add('chest', 'torso', [chestW, 0.34, chestD], [0, 0.37, 0], bare ? skin : top, bare ? 'skin' : 'cloth');
    add('neck', 'torso', [0.105, 0.09, 0.105], [0, 0.565, 0], skin, 'skin');
    const longSleeves = ['hoodie', 'jacket', 'suit'].includes(look.top);
    const upperClothed = longSleeves || look.top === 'shirt';
    const thick = longSleeves ? 0.02 : 0;
    both('upperArm', 'shoulder', [upper[0] + thick, 0.31, upper[1] + thick], [0, -0.14, 0], upperClothed ? top : skin, upperClothed ? 'cloth' : 'skin');
    both('forearm', 'elbow', [fore[0] + thick, 0.27, fore[1] + thick], [0, -0.125, 0], longSleeves ? top : skin, longSleeves ? 'cloth' : 'skin');
    both('hand', 'elbow', [0.07, 0.1, 0.085], [0, -0.3, 0], skin, 'skin');
    if (look.top === 'tee' || look.top === 'tropical') both('sleeve', 'shoulder', [upper[0] + 0.03, 0.17, upper[1] + 0.03], [0, -0.075, 0], top);
    if (look.top === 'shirt') both('cuff', 'elbow', [fore[0] + 0.03, 0.04, fore[1] + 0.03], [0, -0.01, 0], shadeHex(top, 0.2));
    if (look.top === 'tank') {
      pair('shoulderBare', 'torso', [0.075, 0.07, chestD + 0.006], [chestW / 2 - 0.03, 0.515, 0], skin, 'skin');
      add('neckline', 'torso', [0.17, 0.07, chestD + 0.008], [0, 0.52, 0], skin, 'skin');
    }
    if (look.top === 'tropical') {
      add('openCollar', 'torso', [0.09, 0.12, 0.012], [0, 0.47, front + 0.004], skin, 'skin');
      [[-0.12, 0.42], [0.11, 0.3], [-0.06, 0.24], [0.13, 0.46], [-0.13, 0.1], [0.08, 0.06]].forEach(([x, y], i) =>
        add(`print${i}`, 'torso', [0.065, 0.065, 0.012], [x * (chestW / 0.43), y, (y < 0.2 ? belly : front) + 0.004], look.topAccent));
      [[-0.1, 0.4], [0.1, 0.28], [0, 0.12]].forEach(([x, y], i) =>
        add(`printBack${i}`, 'torso', [0.065, 0.065, 0.012], [x, y, -((y < 0.2 ? belly : front) + 0.004)], look.topAccent));
    }
    if (look.top === 'shirt') {
      add('placket', 'torso', [0.03, 0.5, 0.012], [0, 0.28, Math.max(front, belly) + 0.004], look.topAccent);
      pair('collar', 'torso', [0.07, 0.035, 0.07], [0.05, 0.545, front - 0.02], shadeHex(top, 0.15));
    }
    if (look.top === 'hoodie') {
      add('hood', 'torso', [0.26, 0.2, 0.12], [0, 0.5, -front - 0.03], top);
      add('pouch', 'torso', [0.24, 0.1, 0.02], [0, 0.1, belly + 0.008], shadeHex(top, -0.15));
    }
    if (look.top === 'jacket') {
      add('innerShirt', 'torso', [0.13, 0.52, 0.012], [0, 0.27, Math.max(front, belly) + 0.006], look.topAccent);
      pair('collar', 'torso', [0.07, 0.04, 0.08], [0.055, 0.55, front - 0.02], shadeHex(top, -0.2));
    }
    if (look.top === 'suit') {
      add('innerShirt', 'torso', [0.1, 0.3, 0.012], [0, 0.4, front + 0.004], '#f8fafc');
      add('tie', 'torso', [0.04, 0.26, 0.014], [0, 0.38, front + 0.01], look.topAccent);
      pair('lapel', 'torso', [0.06, 0.22, 0.012], [0.085, 0.43, front + 0.006], shadeHex(top, -0.22));
    }

    // head
    add('skull', 'head', [0.205, 0.245, 0.225], [0, 0.125, 0], skin, 'skin');
    pair('eye', 'head', [0.035, 0.022, 0.01], [0.048, 0.14, 0.113], '#111827', 'flat');
    pair('brow', 'head', [0.05, 0.012, 0.01], [0.048, 0.172, 0.114], look.hair === 'bald' ? shadeHex(skin, -0.35) : look.hairColor, 'flat');
    pair('ear', 'head', [0.02, 0.055, 0.04], [0.108, 0.125, 0], skin, 'skin');
    add('nose', 'head', [0.03, 0.05, 0.03], [0, 0.105, 0.118], shadeHex(skin, -0.08), 'skin');
    add('mouth', 'head', [0.06, 0.012, 0.008], [0, 0.055, 0.118], '#7c2d2d', 'flat');
    // a hat sits where tall hair would be: under one, tall hair is worn flat
    const hatted = look.hat !== 'none' && look.hat !== 'visor';
    const hair = hatted && ['afro', 'mohawk', 'bun'].includes(look.hair) ? 'short' : look.hair;
    const hc = look.hairColor;
    if (hair === 'buzz' || hair === 'mohawk') add('hairCap', 'head', [0.21, 0.05, 0.23], [0, 0.232, -0.002], hair === 'mohawk' ? mixHex(hc, skin, 0.45) : hc, 'hair');
    if (['short', 'slick', 'long', 'ponytail', 'bun'].includes(hair)) {
      add('hairCap', 'head', [0.216, 0.078, 0.236], [0, 0.222, -0.004], hc, 'hair');
      add('hairBack', 'head', [0.212, 0.11, 0.05], [0, 0.15, -0.095], hc, 'hair');
    }
    if (hair === 'slick') add('hairSweep', 'head', [0.07, 0.05, 0.22], [0.08, 0.255, -0.005], hc, 'hair');
    if (hair === 'long') {
      add('hairLong', 'head', [0.22, 0.36, 0.06], [0, 0.03, -0.1], hc, 'hair');
      pair('hairSide', 'head', [0.03, 0.22, 0.12], [0.108, 0.09, -0.03], hc, 'hair');
    }
    if (hair === 'ponytail') add('hairTail', 'head', [0.06, 0.26, 0.06], [0, 0.04, -0.16], hc, 'hair');
    if (hair === 'bun') add('hairBun', 'head', [0.1, 0.1, 0.1], [0, 0.25, -0.1], hc, 'hair');
    if (hair === 'afro') add('hairAfro', 'head', [0.32, 0.26, 0.28], [0, 0.2, -0.03], hc, 'hair');
    if (hair === 'mohawk') add('hairCrest', 'head', [0.045, 0.11, 0.24], [0, 0.285, -0.005], hc, 'hair');
    if (look.beard === 'stubble') add('beardJaw', 'head', [0.208, 0.08, 0.228], [0, 0.045, 0], mixHex(skin, hc, 0.35), 'skin');
    if (look.beard === 'full') add('beardJaw', 'head', [0.214, 0.1, 0.234], [0, 0.045, 0], hc, 'hair');
    if (look.beard === 'goatee') add('beardChin', 'head', [0.06, 0.06, 0.03], [0, 0.025, 0.105], hc, 'hair');
    if (['moustache', 'goatee', 'full'].includes(look.beard)) add('moustache', 'head', [0.075, 0.016, 0.012], [0, 0.078, 0.121], hc, 'hair');
    const hatC = look.hatColor;
    if (look.hat === 'cap') {
      add('hatCrown', 'head', [0.225, 0.09, 0.24], [0, 0.245, -0.003], hatC);
      add('hatBill', 'head', [0.19, 0.018, 0.13], [0, 0.212, 0.17], hatC);
    } else if (look.hat === 'beanie') {
      add('hatCrown', 'head', [0.228, 0.12, 0.24], [0, 0.245, -0.002], hatC);
      add('hatFold', 'head', [0.234, 0.04, 0.246], [0, 0.2, -0.002], shadeHex(hatC, -0.2));
    } else if (look.hat === 'fedora') {
      add('hatCrown', 'head', [0.2, 0.1, 0.21], [0, 0.285, 0], hatC);
      add('hatBand', 'head', [0.204, 0.025, 0.214], [0, 0.25, 0], shadeHex(hatC, -0.35));
      add('hatBrim', 'head', [0.34, 0.016, 0.36], [0, 0.236, 0], hatC);
    } else if (look.hat === 'bucket') {
      add('hatCrown', 'head', [0.22, 0.09, 0.235], [0, 0.265, 0], hatC);
      add('hatBrim', 'head', [0.3, 0.05, 0.32], [0, 0.215, 0], hatC);
    } else if (look.hat === 'visor') {
      add('hatBand', 'head', [0.222, 0.035, 0.236], [0, 0.205, -0.002], hatC);
      add('hatBill', 'head', [0.19, 0.016, 0.12], [0, 0.205, 0.165], hatC);
    }
    if (look.glasses === 'shades') add('glasses', 'head', [0.19, 0.04, 0.012], [0, 0.142, 0.121], '#0b0f19', 'flat');
    if (look.glasses === 'aviators') {
      pair('lens', 'head', [0.07, 0.05, 0.01], [0.05, 0.14, 0.121], '#1f2937', 'flat');
      add('glasses', 'head', [0.03, 0.008, 0.01], [0, 0.152, 0.121], '#d4af37', 'metal');
    }
    if (look.glasses === 'round') {
      pair('lens', 'head', [0.05, 0.05, 0.01], [0.05, 0.14, 0.121], '#cbd5e1', 'flat');
      add('glasses', 'head', [0.05, 0.008, 0.01], [0, 0.145, 0.121], '#111827', 'flat');
    }

    // what is carried
    if (look.extras.includes('chain')) {
      add('chain', 'torso', [0.13, 0.012, 0.012], [0, 0.44, front + 0.014], '#d4af37', 'metal');
      add('pendant', 'torso', [0.03, 0.04, 0.012], [0, 0.415, front + 0.016], '#d4af37', 'metal');
    }
    if (look.extras.includes('watch')) {
      add('watch', 'elbowL', [fore[0] + thick + 0.014, 0.03, fore[1] + thick + 0.014], [0, -0.235, 0], '#111827', 'leather');
      add('watchFace', 'elbowL', [0.012, 0.03, 0.035], [-(fore[0] + thick) / 2 - 0.008, -0.235, 0], '#d4af37', 'metal');
    }
    if (look.extras.includes('backpack')) {
      add('backpack', 'torso', [0.3, 0.36, 0.13], [0, 0.32, -front - 0.07], '#334155');
      pair('packStrap', 'torso', [0.04, 0.34, 0.012], [0.11, 0.36, front + 0.005], '#1f2937', 'leather');
    }
    return { look, scale: look.height, eye: FIGURE_EYE_Y * look.height, joints, parts };
  }

  // ---- On foot. Speeds in metres a second: a walk, a jog (the usual pace), a sprint (Shift) and a crouched creep.
  const WALKER = { walk: 1.7, jog: 4.6, sprint: 8.2, crouch: 1.4, accel: 16, brake: 22, airControl: 0.25, turn: 11, jump: 5.4, gravity: 18 };

  function newWalker(heading) {
    return { vx: 0, vz: 0, speed: 0, heading: Number(heading) || 0, gait: 'idle', phase: 0, y: 0, vy: 0, onGround: true, crouch: 0, jumpHeld: false, landed: 0 };
  }

  function stepWalker(w, inp, dt) {
    // Moves somebody on foot on by dt seconds. `inp`: {fwd, right: -1..1 (how far the stick or keys are pushed,
    // relative to the camera), camYaw, sprint, walk, crouch, jump, firstPerson}. They pick up speed and lose it
    // over a moment, turn to face the way they are going (the camera does not turn them), and jump on a press.
    const mag = Math.min(1, Math.hypot(inp.fwd || 0, inp.right || 0));
    const fx = Math.sin(inp.camYaw), fz = Math.cos(inp.camYaw), rx = -Math.cos(inp.camYaw), rz = Math.sin(inp.camYaw);
    let dx = fx * (inp.fwd || 0) + rx * (inp.right || 0), dz = fz * (inp.fwd || 0) + rz * (inp.right || 0);
    const dl = Math.hypot(dx, dz);
    if (dl > 1e-6) { dx /= dl; dz /= dl; }
    const crouching = !!inp.crouch && w.onGround;
    w.crouch += ((crouching ? 1 : 0) - w.crouch) * Math.min(1, dt * 9);
    if (Math.abs(w.crouch - (crouching ? 1 : 0)) < 0.01) w.crouch = crouching ? 1 : 0;
    let gait = 'idle', top = 0;
    if (mag > 0.05) {
      if (crouching) { gait = 'crouch'; top = WALKER.crouch * mag; }
      else if (inp.walk || mag < 0.55) { gait = 'walk'; top = WALKER.walk * (inp.walk ? mag : Math.min(1, mag / 0.55)); }
      else if (inp.sprint && mag > 0.8) { gait = 'sprint'; top = WALKER.sprint; }
      else { gait = 'jog'; top = WALKER.jog * mag; }
    }
    const tx = dx * top, tz = dz * top;
    const grip = w.onGround ? 1 : WALKER.airControl;
    const most = (gait === 'idle' ? WALKER.brake : WALKER.accel) * grip * dt;
    const ex = tx - w.vx, ez = tz - w.vz, el = Math.hypot(ex, ez);
    if (el <= most) { w.vx = tx; w.vz = tz; } else { w.vx += (ex / el) * most; w.vz += (ez / el) * most; }
    w.speed = Math.hypot(w.vx, w.vz);
    if (inp.firstPerson) {
      w.heading = inp.camYaw;
    } else if (gait !== 'idle') {
      let turn = Math.atan2(dx, dz) - w.heading;
      while (turn > Math.PI) turn -= Math.PI * 2;
      while (turn < -Math.PI) turn += Math.PI * 2;
      const step = WALKER.turn * dt;
      w.heading += Math.max(-step, Math.min(step, turn));
    }
    if (inp.jump && !w.jumpHeld && w.onGround) { w.vy = WALKER.jump; w.onGround = false; }
    w.jumpHeld = !!inp.jump;
    if (!w.onGround) {
      w.vy -= WALKER.gravity * dt;
      w.y += w.vy * dt;
      if (w.y <= 0) { w.y = 0; w.vy = 0; w.onGround = true; w.landed = 0.22; }
    } else {
      // a step is longer the faster they go: 0.72 m at a walk, 1.35 m flat out
      const run = Math.max(0, Math.min(1, (w.speed - 2.2) / (WALKER.sprint - 2.2)));
      w.phase += (w.speed * dt * Math.PI) / (0.72 + 0.63 * run);
    }
    w.landed = Math.max(0, w.landed - dt);
    w.gait = gait;
    return w;
  }

  function walkerPose(w, t) {
    // -> how the joints are bent, in radians (hips, shoulders and elbows: + is forward; knees: + is bent), with
    // the lean of the body, how far the arms are held out, and how far the body rides up (bob) or down (drop).
    const speed = w.speed || 0, time = Number(t) || 0;
    const going = Math.max(0, Math.min(1, speed / 1.2));
    const run = Math.max(0, Math.min(1, (speed - 2.2) / (WALKER.sprint - 2.2)));
    const s = Math.sin(w.phase || 0), c = Math.cos(w.phase || 0);
    const stride = (0.48 + 0.42 * run) * going;
    const arm = (0.38 + 0.55 * run) * going;
    const breath = Math.sin(time * 1.6) * (1 - going);
    const pose = {
      hipL: s * stride, hipR: -s * stride,
      // the knee bends as its leg comes through, and a little as it lands
      kneeL: (0.12 + (0.55 + 0.75 * run) * Math.max(0, c)) * going,
      kneeR: (0.12 + (0.55 + 0.75 * run) * Math.max(0, -c)) * going,
      shoulderL: -s * arm + breath * 0.02, shoulderR: s * arm - breath * 0.02,
      elbowL: 0.12 + (0.25 + 0.95 * run) * going + 0.2 * run * Math.max(0, -s),
      elbowR: 0.12 + (0.25 + 0.95 * run) * going + 0.2 * run * Math.max(0, s),
      armOut: 0.05 + 0.05 * run,
      lean: 0.03 * going + 0.2 * run,
      twist: -s * 0.09 * going,
      bob: -Math.cos((w.phase || 0) * 2) * 0.022 * going * (1 + run) + breath * 0.006,
      drop: 0,
    };
    const k = w.crouch || 0;
    if (k > 0) {
      pose.hipL += 0.95 * k; pose.hipR += 0.95 * k;
      pose.kneeL += 1.5 * k; pose.kneeR += 1.5 * k;
      pose.lean += 0.42 * k; pose.elbowL += 0.6 * k; pose.elbowR += 0.6 * k;
      pose.drop += 0.25 * k;
    }
    if (!w.onGround) {
      // in the air: knees up, arms out
      pose.hipL = 0.75; pose.hipR = 0.25; pose.kneeL = 1.1; pose.kneeR = 0.6;
      pose.shoulderL = -0.5; pose.shoulderR = 0.6; pose.armOut = 0.45; pose.elbowL = 0.7; pose.elbowR = 0.7;
      pose.lean = 0.1; pose.bob = 0; pose.drop = 0;
    } else if (w.landed > 0) {
      const squash = w.landed / 0.22;
      pose.hipL += 0.35 * squash; pose.hipR += 0.35 * squash; pose.kneeL += 0.6 * squash; pose.kneeR += 0.6 * squash;
      pose.drop += 0.1 * squash; pose.lean += 0.12 * squash;
    }
    return pose;
  }

  // ---- Stand-in blocks: a made-up block the PC sends while the real streets and buildings of a place have not
  // come (`stand_in` in a chunk: `cbm/earth_stream.py`). The view says so, and asks again after a wait that grows.
  const STAND_IN_WAITS_S = [4, 8, 15, 30, 60, 60, 60, 60, 60, 60];
  function chunkIsStandIn(chunk) {
    // (a chunk kept in the browser from before the mark was sent is judged by where it came from)
    if (!chunk) return false;
    return chunk.stand_in === true || (chunk.stand_in === undefined && String(chunk.source || '').startsWith('us_'));
  }
  function standInWaitS(tries) {
    // how long to wait before asking again, after `tries` asks that still left stand-ins; 0: no more asking
    return tries >= 0 && tries < STAND_IN_WAITS_S.length ? STAND_IN_WAITS_S[tries] : 0;
  }
  function standInNotice(standIns, total, mapReady, tries) {
    // what the view says while stand-ins are on show; '' when every block is the real place
    if (!(standIns > 0)) return '';
    const n = `${standIns} of ${total} block${total === 1 ? '' : 's'} here`;
    if (!standInWaitS(tries)) {
      return `⚠ ${n} are stand-ins, not the real place: the map servers gave no answer. Move the view or pick the place again to retry.`;
    }
    return mapReady
      ? `⏳ The real streets and buildings are on their way: ${n} are stand-ins for now.`
      : `⚠ The map servers are not answering: ${n} are stand-ins, not the real place. Trying again…`;
  }
  // ---- The shape of a building. Streets seldom run due north, and neither do the buildings on them, so nothing of a
  // building is measured on the north-facing box round it (`span_x`, `span_z`): its walls, roof, plinth and lot follow
  // its outline, and what is put on it (a door, a porch) is placed on the smallest box round it, TURNED as it is.
  // Points are [x, z]. A turned box is {cx, cz, w, d, yaw, fill}: `yaw` as three.js turns things about the y axis,
  // `fill` how much of the box the outline fills.
  function ringArea(ring) {
    let a = 0;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) a += ring[j][0] * ring[i][1] - ring[i][0] * ring[j][1];
    return a / 2;                                                // (the sign says which way round it runs)
  }
  function cleanRing(pts) {
    // an outline that runs the way `wallShape` and `grownRing` want it, without points that lie on one another
    const out = [];
    (pts || []).forEach((p) => {
      if (!Array.isArray(p) || p.length < 2 || !Number.isFinite(Number(p[0])) || !Number.isFinite(Number(p[1]))) return;
      const q = [Number(p[0]), Number(p[1])], last = out[out.length - 1];
      if (!last || Math.hypot(q[0] - last[0], q[1] - last[1]) > 0.02) out.push(q);
    });
    while (out.length > 1 && Math.hypot(out[0][0] - out[out.length - 1][0], out[0][1] - out[out.length - 1][1]) <= 0.02) out.pop();
    return ringArea(out) < 0 ? out.reverse() : out;
  }
  function boxPoint(box, u, v) {
    // a place in a turned box (u along its width, v along its depth, from its middle) -> [x, z]
    const c = Math.cos(box.yaw), n = Math.sin(box.yaw);
    return [box.cx + u * c + v * n, box.cz - u * n + v * c];
  }
  function intoBox(box, x, z) {
    const c = Math.cos(box.yaw), n = Math.sin(box.yaw), dx = x - box.cx, dz = z - box.cz;
    return [dx * c - dz * n, dx * n + dz * c];
  }
  function turnedBox(ring) {
    // the smallest box round an outline, whichever way it is turned
    let best = null;
    for (let i = 0; i < ring.length; i++) {
      const p = ring[i], q = ring[(i + 1) % ring.length];
      if (Math.hypot(q[0] - p[0], q[1] - p[1]) < 0.4) continue;
      const yaw = Math.atan2(-(q[1] - p[1]), q[0] - p[0]), at0 = { cx: 0, cz: 0, yaw };
      let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
      ring.forEach((r) => { const [u, v] = intoBox(at0, r[0], r[1]); u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v); });
      const w = u1 - u0, d = v1 - v0;
      if (!best || w * d < best.w * best.d - 0.01) {
        const [cx, cz] = boxPoint(at0, (u0 + u1) / 2, (v0 + v1) / 2);
        best = { cx, cz, w, d, yaw };
      }
    }
    if (best) best.fill = Math.abs(ringArea(ring)) / Math.max(0.01, best.w * best.d);
    return best;
  }
  function grownRing(ring, by) {
    // the outline `by` metres further out all round. A corner is not drawn out to a spike; where growing would turn
    // the outline inside out (a narrow notch) it is given back as it was.
    const n = ring.length, out = [];
    for (let i = 0; i < n; i++) {
      const a = ring[(i + n - 1) % n], p = ring[i], b = ring[(i + 1) % n];
      const la = Math.hypot(p[0] - a[0], p[1] - a[1]) || 1, lb = Math.hypot(b[0] - p[0], b[1] - p[1]) || 1;
      const n1 = [(p[1] - a[1]) / la, -(p[0] - a[0]) / la], n2 = [(b[1] - p[1]) / lb, -(b[0] - p[0]) / lb];
      const mx = n1[0] + n2[0], mz = n1[1] + n2[1], long = mx * mx + mz * mz;
      const k = long > 0.5 ? (2 * by) / long : by;                // (a needle of a corner: no further than `by` along)
      out.push([p[0] + mx * k, p[1] + mz * k]);
    }
    const was = ringArea(ring), now = ringArea(out);
    let round = 0;
    for (let i = 0; i < n; i++) round += Math.hypot(ring[i][0] - ring[(i + 1) % n][0], ring[i][1] - ring[(i + 1) % n][1]);
    return now > was && now < was + round * by * 1.6 + by * by * 8 ? out : ring;
  }
  function roofRects(ring, box) {
    // The oblongs a pitched roof is made of, in the turned box: [[u0, v0, u1, v1]]. One for a plain house; for an L, a T
    // or a U one for each wing, running into each other, so that the ridges cross. null: no such shape (a round or a
    // slanted building), it gets a flat roof.
    if (!box || box.w < 2.5 || box.d < 2.5) return null;
    const local = ring.map((p) => intoBox(box, p[0], p[1]));
    // (a roof whose corners would stand out past a slanted or a rounded wall is no roof for it)
    const fits = (r) => [[r[0], r[1]], [r[2], r[1]], [r[2], r[3]], [r[0], r[3]]].every(([u, v]) => ringHit(u, v, 0.5, [local]));
    const whole = [-box.w / 2, -box.d / 2, box.w / 2, box.d / 2];
    if (box.fill >= 0.93 && fits(whole)) return [whole];
    const marks = (k) => {
      const out = [];
      local.map((p) => p[k]).sort((a, b) => a - b).forEach((v) => { if (!out.length || v - out[out.length - 1] > 0.7) out.push(v); });
      return out;
    };
    const us = marks(0), vs = marks(1), nu = us.length - 1, nv = vs.length - 1;
    if (nu < 1 || nv < 1 || nu > 14 || nv > 14) return null;
    const cell = [], got = [];
    for (let i = 0; i < nu; i++) {
      cell.push([]); got.push([]);
      for (let j = 0; j < nv; j++) { cell[i].push(pointInRing((us[i] + us[i + 1]) / 2, (vs[j] + vs[j + 1]) / 2, local)); got[i].push(false); }
    }
    const rects = [];
    let covered = 0;
    for (let turn = 0; turn < 5; turn++) {
      let best = null;
      for (let i0 = 0; i0 < nu; i0++) for (let j0 = 0; j0 < nv; j0++) {
        let most = nv;
        for (let i1 = i0; i1 < nu && most > j0; i1++) {
          let j = j0;
          while (j < most && cell[i1][j]) j++;
          most = j;
          for (let j1 = j0; j1 < most; j1++) {
            const w = us[i1 + 1] - us[i0], d = vs[j1 + 1] - vs[j0];
            if (w < 2.2 || d < 2.2) continue;
            let fresh = 0;
            for (let a = i0; a <= i1; a++) for (let b = j0; b <= j1; b++) if (!got[a][b]) fresh += (us[a + 1] - us[a]) * (vs[b + 1] - vs[b]);
            // (what is not covered yet counts; between two that cover the same, the one that runs on further into the house)
            const worth = fresh + w * d * 0.02;
            if (fresh > 3 && (!best || worth > best.worth)) best = { worth, fresh, i0, i1, j0, j1 };
          }
        }
      }
      if (!best) break;
      for (let a = best.i0; a <= best.i1; a++) for (let b = best.j0; b <= best.j1; b++) got[a][b] = true;
      covered += best.fresh;
      rects.push([us[best.i0], vs[best.j0], us[best.i1 + 1], vs[best.j1 + 1]]);
    }
    const area = Math.abs(ringArea(ring));
    return rects.length && covered >= area * 0.9 && covered <= area * 1.1 && rects.every(fits) ? rects : null;
  }
  function frontBox(ring, box, roads) {
    // The turned box with its front (the side +v looks to) toward the nearest street; `open` is true where there is a
    // wall on that side to put a door in (the middle of one side of an L has none).
    let best = null;
    for (let k = 0; k < 4; k++) {
      const b = { cx: box.cx, cz: box.cz, yaw: box.yaw + (k * Math.PI) / 2, w: k % 2 ? box.d : box.w, d: k % 2 ? box.w : box.d, fill: box.fill };
      const [x, z] = boxPoint(b, 0, b.d / 2), [ix, iz] = boxPoint(b, 0, b.d / 2 - 0.7);
      let far = 90;
      (roads || []).forEach((r) => {
        const pts = r.points || [];
        for (let i = 1; i < pts.length; i++) {
          const ax = pts[i - 1][0], az = pts[i - 1][1], vx = pts[i][0] - ax, vz = pts[i][1] - az, l2 = vx * vx + vz * vz;
          const t = l2 > 0 ? Math.max(0, Math.min(1, ((x - ax) * vx + (z - az) * vz) / l2)) : 0;
          far = Math.min(far, Math.hypot(x - ax - vx * t, z - az - vz * t));
        }
      });
      b.open = pointInRing(ix, iz, ring);
      const cost = far + (b.open ? 0 : 1000);
      if (!best || cost < best.cost - 0.01) best = { cost, b };
    }
    return best.b;
  }
  // The pictures of the fronts (`getArchFacadeTex`) hold this many windows across and floors up.
  const FRONT_CELLS = { house: 4, other: 8 };
  function wallShape(rings, from, to, cells) {
    // The walls of a building, outside faces only, as the numbers of a mesh: {pos, nor, uv}. `rings`: the outline, then
    // its courtyards. With `cells` (windows across and floors up in the picture of its front) every wall gets whole
    // windows and whole floors, and a wall too short for a window none.
    const pos = [], nor = [], uv = [];
    const floors = Math.max(1, Math.round((to - from) / 3.4));
    rings.forEach((ring, ri) => {
      for (let i = 0; i < ring.length; i++) {
        let p = ring[i], q = ring[(i + 1) % ring.length];
        if (ri) [p, q] = [q, p];                                 // a courtyard is seen from inside it
        const dx = q[0] - p[0], dz = q[1] - p[1], len = Math.hypot(dx, dz);
        if (len < 0.01) continue;
        const u = cells && len >= 2.4 ? Math.max(1, Math.round(len / 3.3)) / cells : 0, v = cells ? floors / cells : 0;
        [[p, 0], [q, 1], [q, 0], [p, 0], [p, 1], [q, 1]].forEach(([at, up]) => {
          pos.push(at[0], up ? to : from, at[1]); nor.push(dz / len, 0, -dx / len); uv.push(at === q ? u : 0, up ? v : 0);
        });
      }
    });
    return { pos, nor, uv };
  }
  function roofRise(w, d) { return Math.max(1.1, Math.min(4.6, Math.min(w, d) * 0.27)); }
  function pitchedRoof(rects, box, y, hip) {
    // a pitched roof on `rects` (see `roofRects`), its eaves at height `y` -> {pos, nor} of the slopes and the gable ends
    const slopes = { pos: [], nor: [] }, ends = { pos: [], nor: [] };
    const face = (into, pts) => {
      const at = pts.map(([u, h, v]) => { const [x, z] = boxPoint(box, u, v); return [x, h, z]; });
      for (let i = 2; i < at.length; i++) {
        const a = at[0], b = at[i - 1], c = at[i];
        const e = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], f = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        const n = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]], l = Math.hypot(n[0], n[1], n[2]);
        if (l < 1e-6) continue;
        [a, b, c].forEach((p) => { into.pos.push(p[0], p[1], p[2]); into.nor.push(n[0] / l, n[1] / l, n[2] / l); });
      }
    };
    rects.forEach(([u0, v0, u1, v1]) => {
      const w = u1 - u0, d = v1 - v0, rise = roofRise(w, d), over = 0.35, drop = (rise * over) / (Math.min(w, d) / 2);
      const along = w >= d;                                      // the ridge runs the long way
      const half = Math.min(w, d) / 2, long = Math.max(w, d) / 2, cu = (u0 + u1) / 2, cv = (v0 + v1) / 2;
      // (l: along the ridge, s: to its side; an outside face stays one whichever way the ridge runs)
      const P = (l, h, s) => (along ? [cu + l, h, cv + s] : [cu + s, h, cv - l]);
      const top = y + rise, low = y - drop, L = long + over, S = half + over, R = hip ? Math.max(0, long - half) : L;
      face(slopes, [P(-L, low, S), P(L, low, S), P(R, top, 0), P(-R, top, 0)]);
      face(slopes, [P(L, low, -S), P(-L, low, -S), P(-R, top, 0), P(R, top, 0)]);
      face(slopes, [P(-L, low, -S), P(L, low, -S), P(L, low, S), P(-L, low, S)]);       // the underside of the eaves
      if (hip) {
        face(slopes, [P(L, low, S), P(L, low, -S), P(R, top, 0)]);
        face(slopes, [P(-L, low, -S), P(-L, low, S), P(-R, top, 0)]);
      } else {
        // the gable ends: the wall carried up to the ridge, at the edge of the roof
        face(ends, [P(L, low, S), P(L, low, -S), P(L, top, 0)]);
        face(ends, [P(-L, low, -S), P(-L, low, S), P(-L, top, 0)]);
      }
    });
    return { slopes, ends };
  }
  // The map seldom says what colour a building is, and the manager then sends this one grey: such a building gets one
  // of the plain tones walls have, always the same one.
  const WALL_UNSAID = '#cbd5e1';
  const WALL_TONES = ['#c9c2b4', '#b9a58c', '#d8d3c8', '#a9785f', '#c3c9cf', '#e3dccb', '#9d6a55'];
  const FLAT_ROOF_TONES = ['#aeb4ba', '#8f969d', '#c9ccce', '#777e86'];
  function oneOf(list, key) { return list[Math.min(list.length - 1, Math.floor(textHash(key) * list.length))]; }
  function wallTone(b) {
    const said = b.wall_color || WALL_UNSAID;
    if (said !== WALL_UNSAID || (b.arch || {}).facade_type === 'curtain_glass') return said;
    return oneOf(WALL_TONES, `wall:${b.id || b.cx}`);
  }
  function ringHit(x, z, r, rings) {
    // whether something `r` metres round at (x, z) touches a building, courtyards left open ->
    // {nx, nz, hitX, hitZ}: the way out and the nearest place on its walls; null when it is clear
    const inside = pointInRing(x, z, rings[0]) && !rings.slice(1).some((h) => pointInRing(x, z, h));
    let near = Infinity, hitX = x, hitZ = z;
    rings.forEach((ring) => {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const ax = ring[j][0], az = ring[j][1], vx = ring[i][0] - ax, vz = ring[i][1] - az, l2 = vx * vx + vz * vz;
        const t = l2 > 0 ? Math.max(0, Math.min(1, ((x - ax) * vx + (z - az) * vz) / l2)) : 0;
        const far = Math.hypot(x - ax - vx * t, z - az - vz * t);
        if (far < near) { near = far; hitX = ax + vx * t; hitZ = az + vz * t; }
      }
    });
    if (!inside && near >= r) return null;
    const way = inside ? -1 : 1;
    return near < 0.001 ? { nx: 1, nz: 0, hitX, hitZ } : { nx: (way * (x - hitX)) / near, nz: (way * (z - hitZ)) / near, hitX, hitZ };
  }
  // ---- The eye and the walls.
  // The view from behind somebody must not go through the wall at their back: close by, the eye comes nearer until it
  // is clear of every building, and indoors it stays in the room. From further off (a map's view) it is only kept out
  // of the buildings themselves: above a roof, not under it. A building here is {x, z, w, d, top} (a box) or
  // {rings, top}, with `room` when it can be walked into; `top` is the height its roof ends at and
  // `ceiling` how high the eye may go inside.
  const EYE_CLEAR_M = 0.4, EYE_LEAST_M = 0.45, EYE_CLOSE_VIEW_M = 26, EYE_STEP_M = 0.25;
  function inBuilding(v, x, z, r) {
    if (v.rings) return !!ringHit(x, z, r, v.rings);
    return Math.abs(x - v.x) < v.w / 2 + r && Math.abs(z - v.z) < v.d / 2 + r;
  }
  function eyeReach(from, to, buildings, walker) {
    // how many metres from `from` ([x, y, z]) towards `to` the eye can go; `walker`: [x, z] of who is being followed
    const far = Math.hypot(to[0] - from[0], to[1] - from[1], to[2] - from[2]);
    const room = buildings.find((v) => v.room && from[1] < v.top && inBuilding(v, from[0], from[2], -EYE_CLEAR_M) && inBuilding(v, walker[0], walker[1], 0));
    // (a doorway, or a place inside a solid building, holds nobody's view fast)
    const walls = buildings.filter((v) => v !== room && !(from[1] < v.top + EYE_CLEAR_M && inBuilding(v, from[0], from[2], EYE_CLEAR_M)));
    const at = (m) => [0, 1, 2].map((i) => from[i] + ((to[i] - from[i]) * m) / (far || 1));
    for (let m = EYE_STEP_M; ; m += EYE_STEP_M) {
      const here = Math.min(m, far), [x, y, z] = at(here);
      const stopped = (room && (y > room.ceiling || !inBuilding(room, x, z, -EYE_CLEAR_M)))
        || walls.some((v) => y < v.top + EYE_CLEAR_M && inBuilding(v, x, z, EYE_CLEAR_M));
      if (stopped) return Math.max(Math.min(EYE_LEAST_M, far), here - EYE_STEP_M);
      if (here >= far) return far;
    }
  }
  function roofUnder(x, z, buildings, walker) {
    // the height of the highest roof over a place, not counting a building the one being followed is in; null: none
    let top = null;
    buildings.forEach((v) => {
      if ((top === null || v.top > top) && inBuilding(v, x, z, EYE_CLEAR_M) && !(walker && inBuilding(v, walker[0], walker[1], 0))) top = v.top;
    });
    return top;
  }
  function backdropLevel(valleyY, grounds) {
    // The wide plane round the loaded land lies under all of it: real ground can fall well below where the world
    // begins, and whatever lies under the plane (roads, people) is not seen from above.
    let low = Number.isFinite(Number(valleyY)) ? Number(valleyY) : -1.5;
    Object.values(grounds || {}).forEach((g) => { if (g && Number.isFinite(g.low) && g.low < low) low = g.low; });
    return low - 2.4;
  }
  function drapeOn(tris, step, ox, oz, heightAt, n) {
    // Flat triangles ([[x, z], [x, z], [x, z]] each) laid on the ground as it is drawn: the ground is a net of squares
    // `step` wide, a corner at (ox, oz), each square two triangles with the fold from its lower left to its upper
    // right. Every triangle is cut along that net, so that what lies on the ground neither sinks into it nor spans
    // a dip. `n`: the net is so many squares a side, and what lies beyond it is left out.
    // -> {pos, nor}, three corners a triangle, facing up.
    const kept = new Map();
    const at = (i, j) => {
      const key = `${i},${j}`;
      let y = kept.get(key);
      if (y === undefined) { y = heightAt(ox + i * step, oz + j * step); kept.set(key, y); }
      return y;
    };
    const slope = (i, j) => [(at(i + 1, j) - at(i - 1, j)) / (2 * step), (at(i, j + 1) - at(i, j - 1)) / (2 * step)];
    const cut = (poly, a, b, c) => {                         // what of a convex shape lies where a*x + b*z <= c
      const out = [];
      for (let i = 0; i < poly.length; i++) {
        const p = poly[i], q = poly[(i + 1) % poly.length], dp = a * p[0] + b * p[1] - c, dq = a * q[0] + b * q[1] - c;
        if (dp <= 0) out.push(p);
        if ((dp < 0 && dq > 0) || (dp > 0 && dq < 0)) { const t = dp / (dp - dq); out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]); }
      }
      return out;
    };
    const pos = [], nor = [];
    tris.forEach((tri) => {
      // in squares of the net from here on
      let t = tri.map(([x, z]) => [(x - ox) / step, (z - oz) / step]);
      const turn = (t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[1][1] - t[0][1]) * (t[2][0] - t[0][0]);
      if (Math.abs(turn) < 1e-9) return;
      if (turn > 0) t = [t[0], t[2], t[1]];                  // (this way round it faces up)
      const from = (v) => Math.max(n ? 0 : -Infinity, Math.floor(v)), to = (v) => Math.min(n || Infinity, Math.ceil(v));
      const j0 = from(Math.min(t[0][1], t[1][1], t[2][1])), j1 = to(Math.max(t[0][1], t[1][1], t[2][1]));
      for (let j = j0; j < j1; j++) {
        const row = cut(cut(t, 0, -1, -j), 0, 1, j + 1);
        if (row.length < 3) continue;
        const i0 = from(Math.min(...row.map((q) => q[0]))), i1 = to(Math.max(...row.map((q) => q[0])));
        for (let i = i0; i < i1; i++) {
          const cell = cut(cut(row, -1, 0, -i), 1, 0, i + 1);
          if (cell.length < 3) continue;
          for (const upper of [false, true]) {
            const bit = upper ? cut(cell, -1, -1, -(i + j + 1)) : cut(cell, 1, 1, i + j + 1);
            if (bit.length < 3) continue;
            const far = upper ? [i + 1, j + 1] : [i, j], yf = at(far[0], far[1]), yx = at(i + 1, j), yz = at(i, j + 1);
            const sf = slope(far[0], far[1]), sx = slope(i + 1, j), sz = slope(i, j + 1);
            const corner = ([u, v]) => {
              // its share of each of the net triangle's three corners
              const wx = upper ? j + 1 - v : u - i, wz = upper ? i + 1 - u : v - j, wf = 1 - wx - wz;
              const gx = sf[0] * wf + sx[0] * wx + sz[0] * wz, gz = sf[1] * wf + sx[1] * wx + sz[1] * wz, l = Math.hypot(gx, 1, gz);
              pos.push(ox + u * step, yf * wf + yx * wx + yz * wz, oz + v * step);
              nor.push(-gx / l, 1 / l, -gz / l);
            };
            for (let k = 1; k + 1 < bit.length; k++) { corner(bit[0]); corner(bit[k]); corner(bit[k + 1]); }
          }
        }
      }
    });
    return { pos, nor };
  }
  // ---- (end of the eye and the walls)
  function shapeGeo(part, tone) {
    // the numbers of a shape (`wallShape`, `pitchedRoof`) as a mesh takes them; `tone`: the colour of all its corners
    const geo = new THREE.BufferGeometry(), n = part.pos.length / 3;
    geo.setAttribute('position', new THREE.Float32BufferAttribute(part.pos, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(part.nor, 3));
    if (part.uv) geo.setAttribute('uv', new THREE.Float32BufferAttribute(part.uv, 2));
    if (tone) {
      const c = new THREE.Color(tone), col = new Float32Array(n * 3);
      // (a wall is a little darker at its foot, where the ground and what stands about keep the sky from it)
      let low = Infinity, high = -Infinity;
      for (let i = 1; i < part.pos.length; i += 3) { low = Math.min(low, part.pos[i]); high = Math.max(high, part.pos[i]); }
      for (let i = 0; i < n; i++) {
        const lit = high > low ? 0.72 + 0.28 * ((part.pos[i * 3 + 1] - low) / (high - low)) : 1;
        col[i * 3] = c.r * lit; col[i * 3 + 1] = c.g * lit; col[i * 3 + 2] = c.b * lit;
      }
      geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    }
    return geo;
  }
  function slabGeo(outer, holes, from, to) {
    // a flat slab with the outline `outer`, its courtyards left open, from one height to another
    const path = (P, ring) => { const p = new P(); ring.forEach((q, i) => (i ? p.lineTo(q[0], -q[1]) : p.moveTo(q[0], -q[1]))); p.closePath(); return p; };
    const shape = path(THREE.Shape, outer);
    holes.forEach((h) => shape.holes.push(path(THREE.Path, h)));
    const geo = new THREE.ExtrudeGeometry(shape, { depth: to - from, bevelEnabled: false });
    geo.rotateX(-Math.PI / 2); geo.translate(0, from, 0);
    return geo;
  }
  function hasPitchedRoof(b) {
    return !!(b.is_house || b.roof_shape === 'gable' || b.roof_shape === 'hip') && (b.arch || {}).arch_style !== 'southwest_adobe' && !(b.holes || []).length;
  }
  function wallHeight(b) {
    // how high a building's walls go. A height measured from the air is the mean over its roof: under a pitched roof
    // the walls end half the roof's own height below that (and so it is with a low guess, made from such heights)
    const h = Number(b.height_m) || 12.0;
    if (b.height_from !== 'measured' && !(b.height_from === 'guess' && h < 6.2)) return Math.max(3.5, h);
    const outer = hasPitchedRoof(b) ? cleanRing(b.footprint || []) : [], box = outer.length >= 3 ? turnedBox(outer) : null;
    return Math.max(2.7, h - (box ? roofRise(box.w, box.d) / 2 : 0));
  }
  function buildingShell(b, roads, bh, foundH) {
    // Everything of a building that follows its outline -> {walls, plinth, lot, roof: [[geometry, 'roof' | 'wall']],
    // flat, front (`frontBox`), rings, tone}; null for an outline that is no shape
    const outer = cleanRing(b.footprint);
    const box = outer.length >= 3 ? turnedBox(outer) : null;
    if (!box || box.w < 0.5 || box.d < 0.5) return null;
    const holes = (b.holes || []).map(cleanRing).filter((h) => h.length >= 3);
    const arch = b.arch || {}, tone = wallTone(b);
    const pitched = hasPitchedRoof(b);
    const rects = pitched ? roofRects(outer, box) : null;
    const roof = [];
    if (rects) {
      const up = pitchedRoof(rects, box, bh, b.roof_shape === 'hip');
      roof.push([shapeGeo(up.slopes), 'roof']);
      if (up.ends.pos.length) roof.push([shapeGeo(up.ends), 'wall']);
      roof.push([slabGeo(outer, holes, bh - 0.12, bh - 0.02), 'roof']);     // (closes a bay or a slanted corner the oblongs leave out)
    } else {
      // a flat roof: its top is where `dressing.roof_top_m` says, for the plant that stands on it
      roof.push([slabGeo(grownRing(outer, 0.22), holes, bh - 0.06, bh + (arch.cornice ? 0.5 : 0.15)), 'roof']);
    }
    return {
      rings: [outer, ...holes], tone, flat: !rects, front: frontBox(outer, box, roads), roof,
      walls: shapeGeo(wallShape([outer, ...holes], 0, bh, b.is_house ? FRONT_CELLS.house : FRONT_CELLS.other), tone),
      plinth: shapeGeo(wallShape([grownRing(outer, 0.06), ...holes], -foundH, 0.22, 0)),
      lot: grownRing(outer, b.is_house ? 1.9 : 1.3),           // (the outline of the paved or planted edge round it)
    };
  }

  // ---- Land and street objects read from the map (the manager's list: `cbm/earth_stream.py`, "what is read from the map")
  // kind of land -> [colour, roughness]; a kind not listed here is drawn as a park
  const LAND_LOOKS = {
    forest: ['#1f5a2a', 0.95], sand: ['#d9c79a', 0.95], grass: ['#5f9e4a', 0.9], pitch: ['#3f9b4b', 0.8],
    parking: ['#3a3f47', 0.85], wetland: ['#4b6b4f', 0.7], farmland: ['#8a7a4a', 0.95],
  };
  // kind of street object -> its parts: [shape, w, h, d, x, y, z, colour, emissive]. x is to its side, z to its front.
  const STREET_OBJECT_PARTS = {
    stop_sign: [['cyl', 0.07, 2.3, 0.07, 0, 1.15, 0, '#94a3b8'], ['oct', 0.76, 0.05, 0.76, 0, 2.45, 0.05, '#dc2626'], ['box', 0.44, 0.13, 0.02, 0, 2.45, 0.09, '#f8fafc']],
    bench: [['box', 1.6, 0.07, 0.46, 0, 0.46, 0, '#8b5a2b'], ['box', 1.6, 0.42, 0.06, 0, 0.78, -0.22, '#8b5a2b'],
      ['box', 0.07, 0.46, 0.42, -0.68, 0.23, 0, '#334155'], ['box', 0.07, 0.46, 0.42, 0.68, 0.23, 0, '#334155']],
    bin: [['cyl', 0.56, 0.92, 0.56, 0, 0.46, 0, '#14532d'], ['cyl', 0.62, 0.07, 0.62, 0, 0.95, 0, '#1f2937']],
    mailbox: [['box', 0.5, 1.05, 0.5, 0, 0.62, 0, '#1d4ed8'], ['box', 0.1, 0.2, 0.1, -0.17, 0.1, 0, '#1e293b'], ['box', 0.1, 0.2, 0.1, 0.17, 0.1, 0, '#1e293b'],
      ['box', 0.36, 0.05, 0.02, 0, 0.92, 0.26, '#f8fafc']],
    bike_rack: [['box', 1.9, 0.06, 0.06, 0, 0.82, 0, '#94a3b8'], ['box', 0.06, 0.82, 0.06, -0.92, 0.41, 0, '#94a3b8'], ['box', 0.06, 0.82, 0.06, 0.92, 0.41, 0, '#94a3b8'],
      ['box', 0.06, 0.82, 0.06, -0.3, 0.41, 0, '#94a3b8'], ['box', 0.06, 0.82, 0.06, 0.3, 0.41, 0, '#94a3b8']],
    power_pole: [['cyl', 0.3, 9.4, 0.3, 0, 4.7, 0, '#5b4636'], ['box', 2.3, 0.12, 0.14, 0, 8.7, 0, '#5b4636'], ['box', 1.5, 0.1, 0.12, 0, 7.9, 0, '#5b4636'],
      ['cyl', 0.36, 0.5, 0.36, 0.45, 7.2, 0, '#9ca3af']],
  };
  const STREET_OBJECT_SOLID = { power_pole: [0.5, 'Power Pole', 90], bench: [1.4, 'Bench', 35], mailbox: [0.6, 'Mailbox', 30], bin: [0.6, 'Litter Bin', 20], stop_sign: [0.3, 'Stop Sign', 25] };

  function streetObjectYaw(o) {
    // which way a mapped object faces: the map does not say, so its place decides (the same place, the same way)
    return Number.isFinite(Number(o.yaw_deg)) ? (Number(o.yaw_deg) * Math.PI) / 180 : Math.floor(textHash(`${o.id || ''}${Math.round(o.x)}_${Math.round(o.z)}`) * 4) * (Math.PI / 2);
  }

  function addStreetObjects(grp, chunk) {
    // draws a chunk's benches, bins, stop signs, mailboxes, bike racks and power poles: one instanced mesh a part
    const counts = {};
    Object.keys(STREET_OBJECT_PARTS).forEach((kind) => {
      const list = (chunk.world_objects || []).filter((o) => o.kind === kind && Number.isFinite(Number(o.x)) && Number.isFinite(Number(o.z)));
      if (!list.length) return;
      counts[kind] = list.length;
      const dummy = new THREE.Object3D();
      STREET_OBJECT_PARTS[kind].forEach((part) => {
        const [shape, w, h, d, px, py, pz, colour, emissive] = part;
        const geom = shape === 'box' ? new THREE.BoxGeometry(w, h, d)
          : new THREE.CylinderGeometry(w / 2, w / 2, h, shape === 'oct' ? 8 : 10);
        const mat = new THREE.MeshStandardMaterial({ color: colour, roughness: 0.6, metalness: 0.25, emissive: emissive || '#000000', emissiveIntensity: emissive ? 0.8 : 0 });
        const inst = new THREE.InstancedMesh(geom, mat, list.length);
        list.forEach((o, i) => {
          const yaw = streetObjectYaw(o), x = Number(o.x), z = Number(o.z);
          const cs = Math.cos(yaw), sn = Math.sin(yaw);
          dummy.position.set(x + px * cs + pz * sn, getStandHeight(x, z) + py, z - px * sn + pz * cs);
          dummy.rotation.set(shape === 'oct' ? Math.PI / 2 : 0, yaw, 0);   // the face of a sign stands upright
          dummy.rotation.order = 'YXZ';
          dummy.scale.set(1, 1, 1);
          dummy.updateMatrix();
          inst.setMatrixAt(i, dummy.matrix);
        });
        inst.instanceMatrix.needsUpdate = true;
        grp.add(inst);
      });
      if (kind === 'bike_rack') list.forEach((o) => {
        const x = Number(o.x), z = Number(o.z), yaw = streetObjectYaw(o), ux = Math.cos(yaw) * 0.8, uz = -Math.sin(yaw) * 0.8;
        addSegmentCollider(x - ux, z - uz, x + ux, z + uz, 0.25, 'earth', { kind, label: 'Bike Rack', chunkKey: chunk.chunk_key, hp: 35, passWhenDestroyed: true });
      });
      const solid = STREET_OBJECT_SOLID[kind];
      if (solid) list.forEach((o) => addCollider(Number(o.x), Number(o.z), solid[0], solid[0], 'earth', { kind, label: solid[1], chunkKey: chunk.chunk_key, hp: solid[2], passWhenDestroyed: true }));
    });
    world.streetObjectCounts[chunk.chunk_key] = counts;
    return counts;
  }

  let _beamGeo = null;
  const PASSER_SEEN_M = 150;          // a passer-by is drawn (and has a figure made) within this far of the view

  function mergeGeos(parts) {
    // parts: [[geometry, x, y, z, turn about x]] -> one geometry holding them all where they stand (corners and
    // their normals; no texture coordinates: nothing merged here is textured)
    const pos = [], nor = [];
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), at = new THREE.Vector3(), one = new THREE.Vector3(1, 1, 1);
    const v = new THREE.Vector3(), n = new THREE.Vector3();
    parts.forEach(([geo, x, y, z, rx]) => {
      q.setFromEuler(e.set(rx || 0, 0, 0));
      m.compose(at.set(x, y, z), q, one);
      const p = geo.attributes.position, pn = geo.attributes.normal, idx = geo.index, count = idx ? idx.count : p.count;
      for (let i = 0; i < count; i++) {
        const k = idx ? idx.getX(i) : i;
        v.fromBufferAttribute(p, k).applyMatrix4(m); pos.push(v.x, v.y, v.z);
        n.fromBufferAttribute(pn, k).applyQuaternion(q); nor.push(n.x, n.y, n.z);
      }
    });
    const out = new THREE.BufferGeometry();
    out.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    out.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    return out;
  }

  // ---- Drawing less
  // A frame costs most in how many separate things are drawn, not in how many triangles they have. A building the
  // builders put up was some forty boxes, a street prop three to twelve, a piece of furniture about seven, each
  // drawn by itself every frame. `bakeGroup` makes at most three of them: everything plainly lit, everything that
  // glows, and everything that is glass, each one shape that keeps its colours corner by corner. What cannot be
  // merged stays as it was: a textured part, a lamp that flashes, a part that is switched off.
  const BAKE_KINDS = ['lit', 'glow', 'glass'];
  // `?apart=1` in the address draws everything piece by piece, as it was: for telling what the merging saves, and
  // for seeing whether something that looks wrong is the merging's doing.
  const DRAW_APART = typeof location !== 'undefined' && /[?&]apart=1(&|$)/.test(location.search || '');

  function bakeKind(mat) {
    // -> which of the three a material goes with, or null when its mesh is left as it is
    if (!mat || Array.isArray(mat) || !mat.color || mat.map || mat.wireframe || mat.side === THREE.DoubleSide) return null;
    if (mat.blending !== undefined && mat.blending !== THREE.NormalBlending) return null;
    if ((world.beacons || []).some((b) => b.a === mat || b.b === mat)) return null;       // it flashes
    if (mat.transparent && mat.opacity < 0.95) return 'glass';
    if (mat.isMeshBasicMaterial) return 'glow';
    if (mat.emissive && mat.emissiveIntensity >= 0.5 && mat.emissive.r + mat.emissive.g + mat.emissive.b > 0.05) return 'glow';
    return 'lit';
  }

  function newBakeParts() {
    const part = () => ({ pos: [], nor: [], col: [], shadow: false });
    return { lit: part(), glow: part(), glass: part() };
  }

  function bakeParts(root, into, local, textured) {
    // Adds every mesh under `root` that can be merged to `into` (`newBakeParts`) -> those meshes. The corners are
    // where they stand in the world, or, with `local`, where they stand in `root`. With `textured` (a Map), the
    // meshes that have a picture on them are listed there by their material, for `mergeTextured`.
    root.updateMatrixWorld(true);
    const base = local ? new THREE.Matrix4().copy(root.matrixWorld).invert() : null;
    const m = new THREE.Matrix4(), nm = new THREE.Matrix3(), v = new THREE.Vector3(), n = new THREE.Vector3();
    const done = [];
    const walk = (o) => {
      if (!o.visible) return;
      if (o.isMesh && !o.isInstancedMesh && !o.isSkinnedMesh && !o.children.length && !(o.userData && (o.userData.keep || o.userData.baked))) {
        const kind = bakeKind(o.material), geo = o.geometry;
        const mat = o.material;
        if (textured && !kind && mat && !Array.isArray(mat) && mat.map && mat.side !== THREE.DoubleSide && !mat.transparent
          && geo && geo.attributes.position && geo.attributes.normal && geo.attributes.uv && o.matrixWorld.determinant() > 0) {
          if (!textured.has(mat)) textured.set(mat, []);
          textured.get(mat).push(o);
        }
        m.copy(o.matrixWorld);
        if (base) m.premultiply(base);
        if (kind && geo && geo.attributes.position && geo.attributes.normal && m.determinant() > 0) {
          nm.getNormalMatrix(m);
          // (what glows is shown as its own colour under a middling light with its glow on top, as it looked)
          const mat = o.material, c = kind === 'glow' && mat.emissive && !mat.isMeshBasicMaterial
            ? { r: Math.min(1, mat.color.r * 0.55 + mat.emissive.r * mat.emissiveIntensity), g: Math.min(1, mat.color.g * 0.55 + mat.emissive.g * mat.emissiveIntensity),
              b: Math.min(1, mat.color.b * 0.55 + mat.emissive.b * mat.emissiveIntensity) }
            : mat.color;
          const p = geo.attributes.position, pn = geo.attributes.normal, idx = geo.index, count = idx ? idx.count : p.count;
          const b = into[kind];
          for (let i = 0; i < count; i++) {
            const k = idx ? idx.getX(i) : i;
            v.fromBufferAttribute(p, k).applyMatrix4(m); b.pos.push(v.x, v.y, v.z);
            n.fromBufferAttribute(pn, k).applyMatrix3(nm).normalize(); b.nor.push(n.x, n.y, n.z);
            b.col.push(c.r, c.g, c.b);
          }
          if (o.castShadow) b.shadow = true;
          done.push(o);
        }
      }
      o.children.slice().forEach(walk);
    };
    walk(root);
    return done;
  }

  function bakedMeshes(parts) {
    // -> a mesh for each of the three kinds that has anything in it
    if (!world.bakeMats) {
      world.bakeMats = {
        lit: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.56, metalness: 0.2 }),
        glow: new THREE.MeshBasicMaterial({ vertexColors: true }),
        glass: new THREE.MeshStandardMaterial({ vertexColors: true, transparent: true, opacity: 0.45, roughness: 0.12, metalness: 0.7, depthWrite: false }),
      };
    }
    const out = [];
    BAKE_KINDS.forEach((kind) => {
      const b = parts[kind];
      if (!b.pos.length) return;
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.Float32BufferAttribute(b.pos, 3));
      geo.setAttribute('normal', new THREE.Float32BufferAttribute(b.nor, 3));
      geo.setAttribute('color', new THREE.Float32BufferAttribute(b.col, 3));
      geo.computeBoundingSphere();
      const mesh = new THREE.Mesh(geo, world.bakeMats[kind]);
      mesh.castShadow = kind === 'lit' && !!b.shadow; mesh.receiveShadow = kind === 'lit';
      mesh.userData.baked = kind;
      out.push(mesh);
    });
    return out;
  }

  function mergeTextured(root, meshes, mat) {
    // Several meshes with the same picture on them (the fronts of the tall buildings of a block) -> one mesh,
    // each corner keeping its place on the picture
    root.updateMatrixWorld(true);
    const base = new THREE.Matrix4().copy(root.matrixWorld).invert();
    const m = new THREE.Matrix4(), nm = new THREE.Matrix3(), v = new THREE.Vector3(), n = new THREE.Vector3();
    let total = 0;
    meshes.forEach((o) => { total += o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count; });
    const pos = new Float32Array(total * 3), nor = new Float32Array(total * 3), uv = new Float32Array(total * 2);
    const col = mat.vertexColors ? new Float32Array(total * 3) : null;       // (one picture, each building its own colour)
    let at = 0, shadow = false;
    meshes.forEach((o) => {
      const geo = o.geometry, p = geo.attributes.position, pn = geo.attributes.normal, pu = geo.attributes.uv, pc = geo.attributes.color, idx = geo.index;
      m.copy(o.matrixWorld).premultiply(base); nm.getNormalMatrix(m);
      const count = idx ? idx.count : p.count;
      for (let i = 0; i < count; i++, at++) {
        const k = idx ? idx.getX(i) : i;
        v.fromBufferAttribute(p, k).applyMatrix4(m); pos[at * 3] = v.x; pos[at * 3 + 1] = v.y; pos[at * 3 + 2] = v.z;
        n.fromBufferAttribute(pn, k).applyMatrix3(nm).normalize(); nor[at * 3] = n.x; nor[at * 3 + 1] = n.y; nor[at * 3 + 2] = n.z;
        uv[at * 2] = pu.getX(k); uv[at * 2 + 1] = pu.getY(k);
        if (col) { col[at * 3] = pc ? pc.getX(k) : 1; col[at * 3 + 1] = pc ? pc.getY(k) : 1; col[at * 3 + 2] = pc ? pc.getZ(k) : 1; }
      }
      if (o.castShadow) shadow = true;
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    if (col) geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    geo.computeBoundingSphere();
    const mesh = new THREE.Mesh(geo, mat);
    mesh.castShadow = shadow; mesh.receiveShadow = true;
    mesh.userData.baked = 'pictured';
    return mesh;
  }

  function mergeEdges(root) {
    // The outlines drawn round the buildings of a block (one set of lines a building) -> one set of lines
    const lines = [];
    root.traverse((o) => { if (o.isLineSegments && !o.geometry.index && !(o.userData && o.userData.baked)) lines.push(o); });
    if (DRAW_APART || lines.length < 2) return;
    root.updateMatrixWorld(true);
    const base = new THREE.Matrix4().copy(root.matrixWorld).invert(), m = new THREE.Matrix4(), v = new THREE.Vector3();
    let total = 0;
    lines.forEach((o) => { total += o.geometry.attributes.position.count; });
    const pos = new Float32Array(total * 3);
    let at = 0;
    lines.forEach((o) => {
      const p = o.geometry.attributes.position;
      m.copy(o.matrixWorld).premultiply(base);
      for (let i = 0; i < p.count; i++, at++) { v.fromBufferAttribute(p, i).applyMatrix4(m); pos[at * 3] = v.x; pos[at * 3 + 1] = v.y; pos[at * 3 + 2] = v.z; }
      o.geometry.dispose();
      for (let p = o.parent, c = o; p; c = p, p = p.parent) { p.remove(c); if (p === root || p.children.length) break; }
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.computeBoundingSphere();
    const all = new THREE.LineSegments(geo, lines[0].material);
    all.userData.baked = 'lines';
    root.add(all);
  }

  function paler(hex, least) {
    // a very dark colour, lifted to a shade a thing out of doors has in daylight; any other as it is
    if (!/^#[0-9a-f]{6}$/i.test(String(hex || ''))) return hex;
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)), lum = (0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]) / 255;
    if (lum >= least) return hex;
    const t = Math.min(0.75, (least - lum) / (0.65 - lum));
    return '#' + c.map((v, i) => Math.round(v + ([163, 166, 168][i] - v) * t).toString(16).padStart(2, '0')).join('');
  }

  function bakeGroup(root, withPictures) {
    // Merges what can be merged under `root`, where it stands -> root (as it was, when there is nothing to gain).
    // `withPictures`: meshes that share one pictured material are merged too (they keep that material).
    if (DRAW_APART) return root;
    const parts = newBakeParts(), pictured = withPictures ? new Map() : null;
    const done = bakeParts(root, parts, true, pictured);
    const sets = [];
    if (pictured) pictured.forEach((meshes, mat) => { if (meshes.length > 1) sets.push([meshes, mat]); });
    if (done.length < 2 && !sets.length) return root;
    const merged = sets.map(([meshes, mat]) => mergeTextured(root, meshes, mat));
    const gone = done.length > 1 ? done.slice() : [];
    sets.forEach(([meshes]) => meshes.forEach((o) => gone.push(o)));
    gone.forEach((o) => {
      // (and a group that held nothing else goes with it)
      for (let p = o.parent, c = o; p; c = p, p = p.parent) { p.remove(c); if (p === root || p.children.length) break; }
    });
    if (done.length > 1) bakedMeshes(parts).forEach((mesh) => root.add(mesh));
    merged.forEach((mesh) => root.add(mesh));
    return root;
  }

  function keepDry(group) {
    // what stands under a roof: it is drawn as ever, but no snow lies on it (world-winter.js)
    group.traverse((o) => {
      if (!o.isMesh || !world.bakeMats || o.material !== world.bakeMats.lit) return;
      if (!world.bakeMats.dry) { world.bakeMats.dry = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.56, metalness: 0.2 }); world.bakeMats.dry.userData.dry = true; }
      o.material = world.bakeMats.dry;
    });
    return group;
  }

  function clearBaked(group) {
    // Empties a group, giving back the memory of the merged shapes in it (each is used by one mesh only)
    disposeBaked(group);
    while (group.children.length) group.remove(group.children[0]);
  }

  function disposeBaked(group) {
    group.traverse((o) => { if ((o.isMesh || o.isLineSegments) && o.userData && o.userData.baked && o.geometry) o.geometry.dispose(); });
  }

  // ---- Cars drawn together
  // Every car is the same few shapes as the others of its kind, and each part of each car was drawn by itself:
  // eight draws a car, parked or moving, two hundred cars in a town. Now a part is not drawn itself (it is on a
  // layer the view does not look at). Every frame its place and its colour are copied into one mesh that all
  // the cars of its kind share, so a kind of car is eight draws however many of them there are. A car is still
  // its own group: what moves it, hides it, lights its lamps or dents it does as it did and knows nothing of this.
  const CAR_PART_LAYER = 1;
  const CAR_PAINT_ROUGH = 0.19;
  const CAR_TINTED = { paint: 1, head: 1, tail: 1, blinkL: 1, blinkR: 1 };       // the parts whose colour is a car's own
  const CAR_SMALL = { chrome: 1, head: 1, tail: 1, blinkL: 1, blinkR: 1, beam: 1 };   // not drawn on a car this far off:
  const CAR_FAR_M = 130;
  const CAR_ROUND_M = 9;              // a car is drawn when a ball this big round it is in view (so its shadow is too)

  function carInView(frustum, eye, ball, x, y, z) {
    // -> 0 not drawn, 1 its large parts only, 2 all of it
    ball.center.set(x, y + 1, z);
    if (frustum && !frustum.intersectsSphere(ball)) return 0;
    return eye && Math.hypot(x - eye.x, y - eye.y, z - eye.z) > CAR_FAR_M ? 1 : 2;
  }

  function carDrawnTogether(g, kind, parts) {
    // parts: {paint: mesh, glass: mesh, ...}. They are taken out of the car's group: eight hundred cars with ten
    // parts each were eight thousand things for the view to go through, twice a frame, and draw none of.
    if (DRAW_APART) return;
    g.userData.carParts = Object.keys(parts).map((part) => {
      parts[part].layers.set(CAR_PART_LAYER);
      g.remove(parts[part]);
      return { mesh: parts[part], part, key: `${kind}|${part}` };
    });
    g.matrixWorldAutoUpdate = false;        // where it is, is worked out by `drawCarsTogether`, and only when it has moved
    (world.carsDrawn || (world.carsDrawn = new Set())).add(g);
  }

  function carHasMoved(g) {
    // whether a car stands, leans or sags otherwise than when this was last asked
    const u = g.userData, p = g.position, r = g.rotation, b = u.body;
    const was = u.carAt || (u.carAt = new Float64Array(9).fill(NaN));
    const bx = b ? b.rotation.x : 0, bz = b ? b.rotation.z : 0, bs = b ? b.scale.z : 1;
    if (was[0] === p.x && was[1] === p.y && was[2] === p.z && was[3] === r.x && was[4] === r.y && was[5] === r.z
      && was[6] === bx && was[7] === bz && was[8] === bs && u.carIn === g.parent) return false;
    was[0] = p.x; was[1] = p.y; was[2] = p.z; was[3] = r.x; was[4] = r.y; was[5] = r.z; was[6] = bx; was[7] = bz; was[8] = bs;
    u.carIn = g.parent;
    return true;
  }

  function holdStill(group) {
    // For a group that stands where the world begins and is never moved. The view would work out its place again
    // every frame and, because it had, that of everything in it.
    group.updateMatrix(); group.matrixAutoUpdate = false; group.matrixWorldNeedsUpdate = true;
    return group;
  }

  function holdChunkStill(grp) {
    // The things of a block that have been made stay where they were put: their places are worked out once. (What
    // is added to the block later, and its cars, are seen to as before.)
    grp.updateMatrixWorld(true);
    holdStill(grp); grp.matrixWorldNeedsUpdate = false;
    grp.children.forEach((c) => { if (!(c.userData && c.userData.carParts)) c.matrixWorldAutoUpdate = false; });
  }

  function carSet(draw, cp, room) {
    const mesh = cp.mesh;
    let mat = mesh.material;
    if (cp.part === 'paint') mat = draw.paintMat || (draw.paintMat = new THREE.MeshStandardMaterial({ color: '#ffffff', metalness: 0.72, roughness: CAR_PAINT_ROUGH, envMapIntensity: 1.35 }));
    else if (CAR_TINTED[cp.part]) mat = draw.lampMat || (draw.lampMat = new THREE.MeshBasicMaterial({ color: '#ffffff', toneMapped: false }));
    const inst = new THREE.InstancedMesh(mesh.geometry, mat, room);
    inst.frustumCulled = false;                 // (its cars are all over the town)
    inst.castShadow = mesh.castShadow; inst.receiveShadow = mesh.receiveShadow; inst.renderOrder = mesh.renderOrder;
    inst.count = 0;
    inst.userData.carSet = cp.key;
    draw.group.add(inst);
    return { inst, n: 0, tinted: !!CAR_TINTED[cp.part], room };
  }

  function drawCarsTogether() {
    const cars = world.carsDrawn;
    if (!cars || !world.scene) return;
    let draw = world.carDraw;
    if (!draw || draw.scene !== world.scene) {
      if (draw) draw.sets.forEach((s) => s.inst.dispose());
      draw = world.carDraw = { scene: world.scene, group: new THREE.Group(), sets: new Map(), cars: 0 };
      world.scene.add(draw.group);
    }
    draw.sets.forEach((s) => { s.n = 0; });
    let shown = 0;
    const cam = world.camera, at = draw.at || (draw.at = new THREE.Vector3());
    let frustum = null;
    const ball = draw.ball || (draw.ball = new THREE.Sphere(new THREE.Vector3(), CAR_ROUND_M));
    if (cam) {
      cam.updateMatrixWorld();
      frustum = (draw.frustum || (draw.frustum = new THREE.Frustum())).setFromProjectionMatrix(
        (draw.viewMat || (draw.viewMat = new THREE.Matrix4())).multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse));
    }
    cars.forEach((g) => {
      let seen = true, top = g;
      for (let p = g; p; p = p.parent) { if (!p.visible) seen = false; top = p; }
      if (top !== world.scene) {
        // it has left the world: forgotten here (and should it ever be put back, its parts draw themselves)
        g.userData.carParts.forEach((cp) => { cp.mesh.layers.set(0); g.add(cp.mesh); });
        g.userData.carParts = null;
        g.matrixWorldAutoUpdate = true;
        cars.delete(g);
        return;
      }
      if (!seen) return;
      const u = g.userData;
      if (carHasMoved(g)) {
        g.updateWorldMatrix(true, true);          // (with what it draws itself: a police car's bar of lights)
        u.partsDue = true;
      }
      at.setFromMatrixPosition(g.matrixWorld);
      const how = carInView(frustum, cam && cam.position, ball, at.x, at.y, at.z);
      if (!how) return;
      shown++;
      if (u.partsDue) {
        u.partsDue = false;
        u.carParts.forEach((cp) => { cp.mesh.updateMatrix(); cp.mesh.matrixWorld.multiplyMatrices(g.matrixWorld, cp.mesh.matrix); });
      }
      const dull = Math.abs(u.paint.roughness - CAR_PAINT_ROUGH) > 0.02;     // a dented car's dull paint is its own
      u.carParts.forEach((cp) => {
        const mesh = cp.mesh;
        if (cp.part === 'paint') {
          if (dull !== (mesh.parent === g)) {
            mesh.layers.set(dull ? 0 : CAR_PART_LAYER);
            if (dull) { g.add(mesh); mesh.updateWorldMatrix(false, false); } else g.remove(mesh);
          }
          if (dull) return;
        }
        if (!mesh.visible || (how === 1 && CAR_SMALL[cp.part])) return;
        let s = draw.sets.get(cp.key);
        if (!s) { s = carSet(draw, cp, 16); draw.sets.set(cp.key, s); }
        if (s.n >= s.room) {
          const more = carSet(draw, cp, s.room * 2);
          more.inst.instanceMatrix.array.set(s.inst.instanceMatrix.array);
          if (s.inst.instanceColor) { more.inst.setColorAt(0, mesh.material.color); more.inst.instanceColor.array.set(s.inst.instanceColor.array); }
          draw.group.remove(s.inst); s.inst.dispose();
          more.n = s.n; s = more; draw.sets.set(cp.key, s);
        }
        s.inst.setMatrixAt(s.n, mesh.matrixWorld);
        if (s.tinted) s.inst.setColorAt(s.n, mesh.material.color);
        s.n++;
      });
    });
    draw.cars = shown;
    draw.sets.forEach((s) => {
      s.inst.count = s.n; s.inst.visible = s.n > 0;
      s.inst.instanceMatrix.needsUpdate = true;
      if (s.inst.instanceColor) s.inst.instanceColor.needsUpdate = true;
    });
  }

  // The street props are merged by where they stand: three shapes for each square of town this size that has any.
  // (One shape for the whole town would be drawn in full whichever way the view looks.)
  const PROP_CELL_M = 160;

  function rebuildCityProps() {
    // Draws the props again. A prop that has not changed is not built again: what it is made of is kept.
    if (DRAW_APART) {
      while (world.propsGroup.children.length) world.propsGroup.remove(world.propsGroup.children[0]);
      (world.cityProps || []).forEach((p) => world.propsGroup.add(buildCityPropMesh(p)));
      return;
    }
    const kept = world.propBakes || (world.propBakes = new Map());
    const cells = new Map(), live = new Set();
    (world.cityProps || []).forEach((p, i) => {
      const key = String(p.id || `#${i}`), px = Number(p.x) || 0, pz = Number(p.z) || 0;
      const sig = JSON.stringify([px, pz, p.kind, p.verification_status, getBuildingDetailLevel(p.id, p), p.detail || 0, p.heading_deg || 0,
        p.color, p.width_m, p.depth_m, p.height_m, p.parts || 0, Math.round(getStandHeight(px, pz) * 20)]);
      let made = kept.get(key);
      if (!made || made.sig !== sig) {
        const g = buildCityPropMesh(p), parts = newBakeParts();
        bakeParts(g, parts, false).forEach((o) => { if (o.parent) o.parent.remove(o); });
        BAKE_KINDS.forEach((kind) => ['pos', 'nor', 'col'].forEach((f) => { parts[kind][f] = new Float32Array(parts[kind][f]); }));
        let left = 0;
        g.traverse((o) => { if (o.isMesh) left++; });
        made = { sig, parts, rest: left ? g : null };              // (`rest`: what of it could not be merged)
        kept.set(key, made);
      }
      live.add(key);
      const cell = `${Math.floor(px / PROP_CELL_M)}_${Math.floor(pz / PROP_CELL_M)}`;
      if (!cells.has(cell)) cells.set(cell, []);
      cells.get(cell).push(made);
    });
    kept.forEach((_, key) => { if (!live.has(key)) kept.delete(key); });
    clearBaked(world.propsGroup);
    cells.forEach((list) => {
      const all = newBakeParts();
      BAKE_KINDS.forEach((kind) => {
        const to = all[kind];
        ['pos', 'nor', 'col'].forEach((f) => {
          let n = 0;
          list.forEach((made) => { n += made.parts[kind][f].length; });
          const flat = new Float32Array(n);
          n = 0;
          list.forEach((made) => { flat.set(made.parts[kind][f], n); n += made.parts[kind][f].length; });
          to[f] = flat;
        });
        to.shadow = list.some((made) => made.parts[kind].shadow);
      });
      bakedMeshes(all).forEach((mesh) => world.propsGroup.add(mesh));
      list.forEach((made) => { if (made.rest) world.propsGroup.add(made.rest); });
    });
    world.propCounts = { props: (world.cityProps || []).length, squares: cells.size };
  }

  // Furniture is drawn in a room that is near: within this far of the eye or of whoever is played. From further
  // off it could only be seen through a doorway, a few pixels of it.
  const ROOM_SEEN_M = 28;

  function roomSeen(room, points, was) {
    // -> whether a room's furniture is drawn: one of the points [x, z] is near its walls (a little further counts
    // once it is drawn, so that it does not come and go at the line)
    const reach = ROOM_SEEN_M + (was ? 6 : 0);
    return points.some(([px, pz]) => Math.hypot(Math.max(0, Math.abs(px - room.x) - (room.w || 13) / 2), Math.max(0, Math.abs(pz - room.z) - (room.d || 11) / 2)) <= reach);
  }

  function showRoomsNear() {
    if (!world.decorGroup) return;
    const points = [];
    if (world.cam) points.push([world.cam.x, world.cam.z]);
    if (world.camera) points.push([world.camera.position.x, world.camera.position.z]);
    let drawn = 0, hidden = 0;
    world.decorGroup.children.forEach((g) => {
      const room = g.userData && g.userData.room;
      if (!room) return;
      g.visible = DRAW_APART || roomSeen(room, points, g.visible);
      if (g.visible) drawn++; else hidden++;
    });
    world.roomCounts = { drawn, hidden };
  }

  // ---- The dressing of a street
  // The small things a chunk brings for its streets (`cbm/dressing.py`: a Colab world pack makes them for its
  // cells, the manager for a chunk that has none): bollards, signs, bins, planters, racks, meters, tables before
  // the shops, benches and young trees in tubs along the kerb, a letter box at each house, benches in the parks,
  // covers and drains in the road, the plant on the flat roofs. A chunk has a few hundred. They cost a phone almost nothing because of how they are drawn:
  //  * a kind is a few plain boxes and tubes, made once (`dressShape`);
  //  * everything on the ground in one quarter of a cell is ONE shape, and the roofs of that quarter another;
  //  * the ground shape is made when the eye or whoever is played first comes within DRESS_SEEN_M of the
  //    quarter, drawn only within that, and given back once they are twice as far; the roofs are seen from
  //    further (DRESS_ROOF_SEEN_M), being the town's skyline.
  // `?dressing=0` in the address leaves it all out.
  const DRESS_SEEN_M = 130;
  const DRESS_ROOF_SEEN_M = 420;
  const DRESS_OFF = DRAW_APART || (typeof location !== 'undefined' && /[?&]dressing=0(&|$)/.test(location.search || ''));
  const DRESS_FLAT = { drain: 1, manhole: 1 };
  const DRESS_TINTS = ['#c2410c', '#0f766e', '#b91c1c', '#1d4ed8'];        // a parasol, a paper box: one of these
  const _dressShapes = new Map();

  function dressTemplate(kind, variant) {
    // -> the pieces of one thing, standing at the origin: x along the street, +z its front (towards the street)
    const g = new THREE.Group();
    const mat = (c) => getPooledStdMat(c, 0.7, 0.1);
    const box = (w, h, d, x, y, z, c, rx, ry) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(c));
      m.position.set(x, y, z); if (rx) m.rotation.x = rx; if (ry) m.rotation.y = ry;
      g.add(m); return m;
    };
    const tube = (top, bottom, h, sides, x, y, z, c, rx, rz) => {
      const m = new THREE.Mesh(new THREE.CylinderGeometry(top, bottom, h, sides), mat(c));
      m.position.set(x, y, z); if (rx) m.rotation.x = rx; if (rz) m.rotation.z = rz;
      g.add(m); return m;
    };
    const tint = DRESS_TINTS[variant % DRESS_TINTS.length];
    if (kind === 'bollard') {
      tube(0.085, 0.1, 0.9, 6, 0, 0.45, 0, '#3b4450'); tube(0.1, 0.1, 0.07, 6, 0, 0.74, 0, '#e8c34a');
    } else if (kind === 'street_sign') {
      tube(0.035, 0.04, 3.0, 5, 0, 1.5, 0, '#8d96a0');
      box(0.84, 0.2, 0.03, 0, 2.78, 0, '#1f6f43'); box(0.84, 0.2, 0.03, 0, 2.54, 0, '#1f6f43', 0, Math.PI / 2);
    } else if (kind === 'litter_bin' || kind === 'park_bin') {
      tube(0.26, 0.23, 0.85, 8, 0, 0.425, 0, kind === 'park_bin' ? '#6b4f2e' : '#2f5d50'); tube(0.29, 0.29, 0.07, 8, 0, 0.885, 0, '#1f2937');
    } else if (kind === 'mailbox_post') {
      box(0.09, 1.05, 0.09, 0, 0.525, 0, '#7c5a3a'); box(0.2, 0.22, 0.46, 0, 1.15, 0, '#e5e7eb'); box(0.03, 0.16, 0.1, 0.115, 1.2, 0.1, '#dc2626');
    } else if (kind === 'bike_rack') {
      for (const hx of [-0.75, 0, 0.75]) {
        box(0.05, 0.8, 0.05, hx - 0.25, 0.4, 0, '#9aa5b1'); box(0.05, 0.8, 0.05, hx + 0.25, 0.4, 0, '#9aa5b1'); box(0.55, 0.05, 0.05, hx, 0.8, 0, '#9aa5b1');
      }
      // a bicycle left at it
      tube(0.32, 0.32, 0.04, 8, -0.7, 0.32, 0.2, '#1b1f24', Math.PI / 2); tube(0.32, 0.32, 0.04, 8, 0.3, 0.32, 0.2, '#1b1f24', Math.PI / 2);
      box(1.0, 0.05, 0.04, -0.2, 0.62, 0.2, tint); box(0.05, 0.5, 0.04, 0.05, 0.6, 0.2, tint); box(0.3, 0.05, 0.1, 0.02, 0.88, 0.2, '#1b1f24');
    } else if (kind === 'planter') {
      box(1.4, 0.5, 0.7, 0, 0.25, 0, '#8b929b'); box(1.28, 0.06, 0.58, 0, 0.5, 0, '#3b2f25');
      [-0.42, 0, 0.42].forEach((bx, i) => {
        const m = new THREE.Mesh(new THREE.IcosahedronGeometry(0.3, 0), mat(['#2f8f46', '#3aa655', '#267a3a'][(i + variant) % 3]));
        m.position.set(bx, 0.72, 0); m.scale.set(1, 0.85, 1); g.add(m);
      });
    } else if (kind === 'cafe_set') {
      tube(0.38, 0.38, 0.04, 10, 0, 0.74, 0, '#d9d2c5'); tube(0.04, 0.04, 0.72, 5, 0, 0.36, 0, '#4b5563'); tube(0.22, 0.24, 0.03, 8, 0, 0.015, 0, '#4b5563');
      for (const sx of [-0.72, 0.72]) {
        box(0.4, 0.05, 0.4, sx, 0.45, 0, '#6b4f2e'); box(0.04, 0.44, 0.4, sx + Math.sign(sx) * 0.18, 0.69, 0, '#6b4f2e');
        box(0.04, 0.45, 0.36, sx - 0.16, 0.225, 0, '#374151'); box(0.04, 0.45, 0.36, sx + 0.16, 0.225, 0, '#374151');
      }
      // its parasol, above head height
      tube(0.025, 0.025, 2.3, 5, 0, 1.15, 0, '#9aa5b1'); tube(0.05, 0.95, 0.3, 8, 0, 2.42, 0, tint);
    } else if (kind === 'parking_meter') {
      tube(0.04, 0.045, 1.1, 5, 0, 0.55, 0, '#8d96a0'); box(0.16, 0.26, 0.12, 0, 1.23, 0, '#374151'); box(0.1, 0.08, 0.02, 0, 1.27, 0.065, '#9fd6c2');
    } else if (kind === 'park_bench' || kind === 'kerb_bench') {
      const wood = kind === 'kerb_bench' ? '#a8703a' : '#8a5a2b';
      box(1.6, 0.06, 0.42, 0, 0.45, 0.04, wood); box(1.6, 0.4, 0.05, 0, 0.75, -0.2, wood);
      box(0.06, 0.45, 0.4, -0.66, 0.225, 0.04, '#374151'); box(0.06, 0.45, 0.4, 0.66, 0.225, 0.04, '#374151');
    } else if (kind === 'tree_tub') {
      // a young street tree in its tub: the crown is overhead, clear of whoever walks by
      box(0.86, 0.5, 0.86, 0, 0.25, 0, '#6b7280'); box(0.74, 0.05, 0.74, 0, 0.5, 0, '#3b2f25');
      tube(0.06, 0.08, 2.1, 5, 0, 1.55, 0, '#6b4a2f');
      [[0, 3.0, 0, 0.95], [0.35, 2.7, 0.2, 0.6], [-0.3, 2.75, -0.25, 0.62]].forEach(([lx, ly, lz, r], i) => {
        const m = new THREE.Mesh(new THREE.IcosahedronGeometry(r, 0), mat(['#2f8f46', '#3aa655', '#267a3a', '#4c9f52'][(i + variant) % 4]));
        m.position.set(lx, ly, lz); m.scale.set(1, 0.85, 1); g.add(m);
      });
    } else if (kind === 'picnic_table') {
      box(1.8, 0.06, 0.75, 0, 0.74, 0, '#8a5a2b'); box(1.8, 0.05, 0.26, 0, 0.44, 0.6, '#8a5a2b'); box(1.8, 0.05, 0.26, 0, 0.44, -0.6, '#8a5a2b');
      box(0.08, 0.72, 1.46, -0.7, 0.36, 0, '#5b3d1e'); box(0.08, 0.72, 1.46, 0.7, 0.36, 0, '#5b3d1e');
    } else if (kind === 'news_box') {
      box(0.5, 0.78, 0.42, 0, 0.61, 0, tint); box(0.4, 0.32, 0.02, 0, 0.74, 0.215, '#e5e7eb');
      box(0.06, 0.22, 0.06, -0.18, 0.11, 0, '#374151'); box(0.06, 0.22, 0.06, 0.18, 0.11, 0, '#374151');
    } else if (kind === 'sandwich_board') {
      box(0.6, 0.9, 0.03, 0, 0.44, 0.11, '#1f2937', -0.24); box(0.6, 0.9, 0.03, 0, 0.44, -0.11, '#1f2937', 0.24);
      box(0.48, 0.6, 0.012, 0, 0.5, 0.125, '#f1f5f9', -0.24);
    } else if (kind === 'wheelie_bins') {
      [[-0.32, '#14532d'], [0.32, '#1e3a8a']].forEach(([bx, c]) => { box(0.5, 0.95, 0.55, bx, 0.5, 0, c); box(0.54, 0.06, 0.6, bx, 1.0, 0, '#111827'); });
    } else if (kind === 'drain') {
      box(0.55, 0.02, 0.32, 0, 0.012, 0, '#1b1f24'); box(0.04, 0.024, 0.26, -0.14, 0.014, 0, '#4b5563'); box(0.04, 0.024, 0.26, 0.14, 0.014, 0, '#4b5563');
    } else if (kind === 'manhole') {
      tube(0.38, 0.38, 0.02, 10, 0, 0.012, 0, '#3a3f45'); tube(0.3, 0.3, 0.026, 10, 0, 0.014, 0, '#2a2e33');
    } else if (kind === 'roof_ac') {
      box(1.8, 0.9, 1.1, 0, 0.55, 0, '#aeb6bf'); tube(0.38, 0.38, 0.06, 10, 0, 1.03, 0, '#2a2e33');
      box(1.9, 0.1, 0.12, 0, 0.05, 0.42, '#4b5563'); box(1.9, 0.1, 0.12, 0, 0.05, -0.42, '#4b5563');
    } else if (kind === 'roof_vent') {
      tube(0.17, 0.18, 0.55, 6, 0, 0.275, 0, '#9aa5b1'); tube(0.3, 0.3, 0.1, 8, 0, 0.6, 0, '#7b8591');
    } else if (kind === 'roof_hatch') {
      box(1.5, 2.1, 1.5, 0, 1.05, 0, '#8d949c'); box(0.8, 1.7, 0.04, 0, 0.87, 0.76, '#4b5563'); box(1.62, 0.08, 1.62, 0, 2.14, 0, '#6b7280');
    } else if (kind === 'roof_dish') {
      tube(0.05, 0.06, 0.6, 5, 0, 0.3, 0, '#8d96a0'); tube(0.5, 0.08, 0.16, 10, 0, 0.72, 0.08, '#e5e7eb', 0.9);
    } else if (kind === 'roof_solar') {
      for (const sx of [-0.82, 0.82]) { box(1.5, 0.05, 1.8, sx, 0.42, 0, '#1e3a5f', 0.3); box(0.06, 0.62, 0.06, sx, 0.31, -0.78, '#8d96a0'); }
    } else {
      box(0.4, 0.4, 0.4, 0, 0.2, 0, '#9aa5b1');             // a kind this viewer does not know: a plain block
    }
    return g;
  }

  function dressShape(kind, variant) {
    // -> what a kind is made of, as loose corners {pos, nor, col} (Float32Arrays), made once
    const key = `${kind}|${variant}`;
    let got = _dressShapes.get(key);
    if (!got) {
      const g = dressTemplate(kind, variant), parts = newBakeParts();
      bakeParts(g, parts, true);
      g.traverse((o) => { if (o.isMesh) o.geometry.dispose(); });
      got = { pos: new Float32Array(parts.lit.pos), nor: new Float32Array(parts.lit.nor), col: new Float32Array(parts.lit.col) };
      _dressShapes.set(key, got);
    }
    return got;
  }

  function dressMesh(things, kinds, heightAt, skip) {
    // things: [[kind, x, z, turn in degrees, height?]] -> one mesh of all of them where they stand (null when
    // there are none). `heightAt(x, z)` is the ground under a thing that has no height of its own;
    // `skip(x, z, on a roof)` says a thing is left out (something a builder put up stands there now, or the
    // building whose roof it was on is not drawn).
    const use = [];
    let total = 0;
    things.forEach((it) => {
      const kind = kinds[it[0]], x = Number(it[1]), z = Number(it[2]);
      if (!kind || !Number.isFinite(x) || !Number.isFinite(z) || (skip && !DRESS_FLAT[kind] && skip(x, z, it[4] !== undefined))) return;
      const shape = dressShape(kind, (Math.floor(x * 7) ^ Math.floor(z * 13)) & 3);
      use.push([shape, x, it[4] !== undefined ? Number(it[4]) : heightAt(x, z) + (DRESS_FLAT[kind] ? 0.03 : 0), z, ((Number(it[3]) || 0) * Math.PI) / 180]);
      total += shape.pos.length;
    });
    if (!total) return null;
    const pos = new Float32Array(total), nor = new Float32Array(total), col = new Float32Array(total);
    let at = 0;
    use.forEach(([shape, x, y, z, turn]) => {
      const c = Math.cos(turn), s = Math.sin(turn), p = shape.pos, n = shape.nor;
      for (let i = 0; i < p.length; i += 3) {
        pos[at + i] = x + p[i] * c + p[i + 2] * s; pos[at + i + 1] = y + p[i + 1]; pos[at + i + 2] = z - p[i] * s + p[i + 2] * c;
        nor[at + i] = n[i] * c + n[i + 2] * s; nor[at + i + 1] = n[i + 1]; nor[at + i + 2] = -n[i] * s + n[i + 2] * c;
      }
      col.set(shape.col, at);
      at += p.length;
    });
    const made = bakedMeshes({ lit: { pos, nor, col, shadow: false }, glow: { pos: [] }, glass: { pos: [] } })[0];
    made.userData.things = use.length;
    return made;
  }

  function dressOfChunk(chunk, grp) {
    // What a chunk brings, sorted into the four quarters of its cell (nothing is drawn yet: `showDressingNear`)
    const d = chunk && chunk.dressing;
    if (DRESS_OFF || !d || !Array.isArray(d.kinds)) return null;
    const midX = (Number(chunk.ix) || 0) * 320, midZ = (Number(chunk.iz) || 0) * 320;
    const quarters = [0, 1, 2, 3].map((q) => ({
      box: [midX - (q & 1 ? 0 : 160), midZ - (q & 2 ? 0 : 160), midX + (q & 1 ? 160 : 0), midZ + (q & 2 ? 160 : 0)],
      ground: [], roof: [], groundMesh: null, roofMesh: null,
    }));
    const sort = (list, into) => (Array.isArray(list) ? list : []).forEach((it) => {
      if (Array.isArray(it) && it.length >= 4) quarters[(it[1] >= midX ? 1 : 0) + (it[2] >= midZ ? 2 : 0)][into].push(it);
    });
    sort(d.at, 'ground'); sort(d.roof, 'roof');
    return { kinds: d.kinds.map(String), quarters, grp, things: quarters.reduce((n, q) => n + q.ground.length + q.roof.length, 0) };
  }

  function builtLots() {
    // where the builders have put something up: [[x, z, half width, half depth]]. Nothing of a street's dressing
    // is drawn inside a building of theirs or right by a thing of theirs.
    if (world.townHidden) return [];
    return (world.buildings || []).concat(world.earthFlyActive ? [] : VENUES)
      .map((b) => [Number(b.x) || 0, Number(b.z) || 0, (Number(b.w) || 13) / 2 + 0.6, (Number(b.d) || 11) / 2 + 0.6])
      .concat((world.cityProps || []).map((p) => [Number(p.x) || 0, Number(p.z) || 0, 1.3, 1.3]));
  }

  function inAnyBox(boxes, x, z) {
    return boxes.some(([lx, lz, hw, hd]) => Math.abs(x - lx) <= hw && Math.abs(z - lz) <= hd);
  }

  function showDressingNear() {
    const points = [];
    if (world.cam) points.push([world.cam.x, world.cam.z]);
    if (world.camera) points.push([world.camera.position.x, world.camera.position.z]);
    // what the builders have put up since: nothing of the dressing is drawn inside a building of theirs or
    // right by a thing of theirs
    const lots = builtLots();
    const inAny = inAnyBox;
    let made = 0;
    const count = { things: 0, drawn: 0, quarters: 0, shapes: 0 };
    Object.values(world.loadedChunks || {}).forEach((grp) => {
      const dress = grp && grp.userData && grp.userData.dress;
      if (!dress) return;
      count.things += dress.things;
      dress.quarters.forEach((q) => {
        const far = Math.min(...points.map(([px, pz]) => Math.hypot(Math.max(0, q.box[0] - px, px - q.box[2]), Math.max(0, q.box[1] - pz, pz - q.box[3]))));
        [['ground', 'groundMesh', DRESS_SEEN_M], ['roof', 'roofMesh', DRESS_ROOF_SEEN_M]].forEach(([list, slot, seen]) => {
          if (!q[list].length) return;
          const show = far <= seen + (q[slot] && q[slot].visible ? 15 : 0);
          if (show && !q[slot] && made < 2) {                 // (two new shapes at a look at most, so nothing stutters)
            q[slot] = dressMesh(q[list], dress.kinds, getStandHeight, (x, z, onRoof) => inAny(onRoof ? (dress.notDrawn || []) : lots, x, z)) || new THREE.Group();
            q[slot].userData.dressing = list;
            grp.add(q[slot]);
            made++;
          }
          if (q[slot]) {
            if (!show && far > seen * 2) {
              grp.remove(q[slot]);
              if (q[slot].geometry) q[slot].geometry.dispose();
              q[slot] = null;
            } else {
              q[slot].visible = show;
              if (show) { count.quarters++; count.shapes += q[slot].isMesh ? 1 : 0; count.drawn += (q[slot].userData.things || 0); }
            }
          }
        });
      });
    });
    world.dressCounts = count;
  }

  // What a kind of vehicle is made of, merged: one shape for everything in its paint, one for its glass, one for
  // its dark parts (bumpers, tyres, arches), one for its bright metal, one for each side's indicators. A car was
  // some twenty-five separate pieces, each drawn by itself every frame; with a hundred cars in the town that was
  // most of what the view had to draw. The shapes are made once for each kind and every car of the kind uses them.
  const _carShapes = new Map();

  function vehicleShapes(cls, isPolice) {
    const key = `${cls}|${isPolice ? 1 : 0}`;
    if (_carShapes.has(key)) return _carShapes.get(key);
    const len = cls === 'city_bus' ? 4.6 + TRAFFIC_BUS_LONG_M : cls === 'pickup_truck' || cls === 'cargo_van' ? 5.3 : cls === 'offroad_suv' ? 4.9 : 4.6;
    const wid = cls === 'city_bus' ? 2.5 : cls === 'pickup_truck' || cls === 'offroad_suv' ? 2.25 : 2.15;
    const bodyH = cls === 'city_bus' ? 2.5 : cls === 'cargo_van' ? 1.55 : cls === 'offroad_suv' || cls === 'pickup_truck' ? 0.86 : cls === 'gt_coupe' ? 0.62 : 0.72;
    const bodyY = 0.36 + bodyH / 2;
    const b = { paint: [], glass: [], dark: [], chrome: [], blinkL: [], blinkR: [] };
    const put = (bucket, geo, x, y, z, rx) => b[bucket].push([geo, x, bucket === 'paint' ? y - bodyY : y, z, rx || 0]);   // (the paint is hung on the body: see below)

    // the body shell and its bumpers
    put('paint', getSoftBoxGeo(wid, bodyH, len, 0.16), 0, bodyY, 0);
    put('dark', getSoftBoxGeo(wid * 0.96, 0.24, 0.28, 0.08), 0, 0.44, len / 2 + 0.04);
    put('dark', getSoftBoxGeo(wid * 0.96, 0.24, 0.26, 0.08), 0, 0.44, -len / 2 - 0.04);

    if (cls === 'pickup_truck') {
      put('glass', getSoftBoxGeo(wid * 0.88, 0.68, 2.2, 0.14), 0, 0.36 + bodyH + 0.30, 0.45);
      put('dark', getSoftBoxGeo(wid * 0.84, 0.18, 2.0, 0.05), 0, 0.36 + bodyH + 0.02, -1.45);
    } else if (cls === 'city_bus') {
      // a band of windows down each side and a tall windscreen (its lit destination board is its own piece)
      put('glass', getSoftBoxGeo(wid + 0.04, 0.95, len * 0.9, 0.06), 0, 0.36 + bodyH * 0.66, -0.15);
      put('glass', getSoftBoxGeo(wid * 0.9, 1.2, 0.2, 0.06), 0, 0.36 + bodyH * 0.56, len / 2 - 0.05);
    } else if (cls === 'cargo_van') {
      put('glass', getSoftBoxGeo(wid * 0.88, 0.62, 0.9, 0.12), 0, 1.48, len * 0.41);
    } else if (cls === 'offroad_suv') {
      put('glass', getSoftBoxGeo(wid * 0.88, 0.72, len * 0.66, 0.15), 0, 0.36 + bodyH + 0.32, -0.2);
      put('dark', getSoftBoxGeo(wid * 0.76, 0.08, len * 0.52, 0.03), 0, 0.36 + bodyH + 0.70, -0.2);
      put('dark', new THREE.CylinderGeometry(0.38, 0.38, 0.24, 14), 0, 1.05, -len / 2 - 0.12, Math.PI / 2);   // the spare wheel on the back
    } else {
      const cabH = cls === 'gt_coupe' ? 0.48 : 0.58;
      put('glass', getSoftBoxGeo(1.88, cabH, 2.25, 0.16), 0, 0.36 + bodyH + 0.24, -0.15);
      put('paint', getSoftBoxGeo(1.74, 0.09, 1.72, 0.04), 0, 0.36 + bodyH + 0.24 + cabH * 0.48, -0.18);
      if (cls === 'gt_coupe') put('dark', getSoftBoxGeo(2.05, 0.08, 0.34, 0.03), 0, 0.36 + bodyH + 0.28, -len / 2 + 0.22);
    }

    // side mirrors and the grille
    for (const sx of [-wid / 2 - 0.08, wid / 2 + 0.08]) put('paint', getSoftBoxGeo(0.18, 0.13, 0.24, 0.045), sx, cls === 'city_bus' ? 1.95 : 1.05, cls === 'city_bus' ? len / 2 - 0.5 : 0.85);
    put('chrome', getSoftBoxGeo(wid * 0.62, 0.26, 0.10, 0.04), 0, 0.60, len / 2 + 0.04);

    // four wheels (tyre, rim) under four arches
    const wRad = cls === 'offroad_suv' || cls === 'pickup_truck' ? 0.42 : 0.36;
    const wGeo = new THREE.CylinderGeometry(wRad, wRad, 0.28, 16);
    wGeo.rotateZ(Math.PI / 2);
    const rimGeo = new THREE.CylinderGeometry(wRad * 0.62, wRad * 0.62, 0.30, 12);
    rimGeo.rotateZ(Math.PI / 2);
    const archGeo = getSoftBoxGeo(0.14, 0.22, wRad * 2.15, 0.05);
    const wOffZ = len * 0.31, wOffX = wid * 0.49;
    for (const [wx, wz] of [[-wOffX, wOffZ], [wOffX, wOffZ], [-wOffX, -wOffZ], [wOffX, -wOffZ]]) {
      put('dark', wGeo, wx, wRad, wz);
      put('chrome', rimGeo, wx, wRad, wz);
      put('dark', archGeo, wx * 0.96, wRad + 0.28, wz);
    }
    // indicators at the four corners (the car faces +z, so its right-hand side is -x)
    const blinkGeo = getSoftBoxGeo(0.2, 0.15, 0.14, 0.04);
    put('blinkL', blinkGeo, wid * 0.47, 0.68, len / 2 + 0.05); put('blinkL', blinkGeo, wid * 0.47, 0.68, -len / 2 - 0.05);
    put('blinkR', blinkGeo, -wid * 0.47, 0.68, len / 2 + 0.05); put('blinkR', blinkGeo, -wid * 0.47, 0.68, -len / 2 - 0.05);

    const made = { len, wid, bodyH, bodyY, pieces: Object.keys(b).reduce((n, k) => n + b[k].length, 0) };
    Object.keys(b).forEach((k) => { made[k] = mergeGeos(b[k]); });
    _carShapes.set(key, made);
    return made;
  }

  function buildVehicleMesh(hexColor, isPolice, classId) {
    const g = new THREE.Group();
    const cls = classId || (isPolice ? 'police_cruiser' : 'electric_sedan');
    const paint = new THREE.MeshStandardMaterial({ color: hexColor || '#38bdf8', metalness: 0.72, roughness: CAR_PAINT_ROUGH, envMapIntensity: 1.35 });
    if (!world.carMats) {
      // every car's glass, dark parts and bright metal are the same three materials
      world.carMats = {
        glass: new THREE.MeshStandardMaterial({ color: '#8ad4ff', metalness: 0.88, roughness: 0.08, envMapIntensity: 1.45 }),
        dark: new THREE.MeshStandardMaterial({ color: '#11151d', roughness: 0.78 }),
        chrome: new THREE.MeshStandardMaterial({ color: '#cbd5e1', metalness: 0.88, roughness: 0.18, envMapIntensity: 1.3 }),
        stripe: new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.28 }),
        board: new THREE.MeshBasicMaterial({ color: '#fbbf24', toneMapped: false }),
        beam: new THREE.MeshBasicMaterial({ color: '#fff1bf', transparent: true, opacity: 0.2, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false }),
      };
    }
    const mats = world.carMats, shape = vehicleShapes(cls, isPolice || cls === 'police_cruiser');
    const { len, wid, bodyH } = shape;

    // everything in the car's paint is one piece, hung at the middle of the body shell (a damaged car's body
    // sags and crumples about that point: `applyVehicleDamageVisuals`)
    const body = new THREE.Mesh(shape.paint, paint);
    body.position.y = shape.bodyY; body.castShadow = true; body.receiveShadow = true; g.add(body);
    const glassMesh = new THREE.Mesh(shape.glass, mats.glass);
    glassMesh.castShadow = true; g.add(glassMesh);
    const darkMesh = new THREE.Mesh(shape.dark, mats.dark);
    darkMesh.castShadow = true; g.add(darkMesh);
    const chromeMesh = new THREE.Mesh(shape.chrome, mats.chrome);
    g.add(chromeMesh);

    if (cls === 'city_bus') {
      const board = new THREE.Mesh(getSoftBoxGeo(wid * 0.7, 0.26, 0.1, 0.03), mats.board);   // its lit destination board
      board.position.set(0, 0.36 + bodyH - 0.2, len / 2 + 0.04); g.add(board);
    }
    if (isPolice || cls === 'police_cruiser') {
      const stripe = new THREE.Mesh(getSoftBoxGeo(wid + 0.04, 0.22, len * 0.94, 0.05), mats.stripe);
      stripe.position.y = 0.68; g.add(stripe);
      const redBar = new THREE.Mesh(getSoftBoxGeo(0.65, 0.2, 0.28, 0.06), new THREE.MeshStandardMaterial({ color: '#ff2233', emissive: '#ff2233', emissiveIntensity: 1.5 }));
      redBar.position.set(-0.36, 1.72, -0.15); g.add(redBar);
      const blueBar = new THREE.Mesh(getSoftBoxGeo(0.65, 0.2, 0.28, 0.06), new THREE.MeshStandardMaterial({ color: '#2288ff', emissive: '#2288ff', emissiveIntensity: 1.5 }));
      blueBar.position.set(0.36, 1.72, -0.15); g.add(blueBar);
      world.beacons.push({ a: redBar.material, b: blueBar.material });
    }
    const head = new THREE.Mesh(getSoftBoxGeo(wid * 0.82, 0.16, 0.12, 0.045), new THREE.MeshBasicMaterial({ color: '#fffbe6', toneMapped: false }));
    head.position.set(0, 0.68, len / 2 + 0.04); g.add(head);
    const tail = new THREE.Mesh(getSoftBoxGeo(wid * 0.82, 0.16, 0.12, 0.045), new THREE.MeshBasicMaterial({ color: '#ff2a2a', toneMapped: false }));
    tail.position.set(0, 0.68, -len / 2 - 0.04); g.add(tail);
    // the indicators, and the pool of light the head lamps throw on the road: both stay unlit until something
    // that drives the car switches them on
    const blinkL = new THREE.MeshBasicMaterial({ color: '#6b4a12', toneMapped: false }), blinkR = new THREE.MeshBasicMaterial({ color: '#6b4a12', toneMapped: false });
    const blinkLMesh = new THREE.Mesh(shape.blinkL, blinkL), blinkRMesh = new THREE.Mesh(shape.blinkR, blinkR);
    g.add(blinkLMesh, blinkRMesh);
    if (!_beamGeo) { _beamGeo = new THREE.PlaneGeometry(3.4, 7.5); _beamGeo.rotateX(-Math.PI / 2); }
    const beam = new THREE.Mesh(_beamGeo, mats.beam);
    beam.position.set(0, 0.07, len / 2 + 4.1); beam.visible = false; g.add(beam);
    g.userData.tail = tail; g.userData.blinkL = blinkL; g.userData.blinkR = blinkR; g.userData.beam = beam;
    g.userData.wheels = [];             // (the wheels are part of the one dark piece: a turning tyre looks the same as a still one)
    g.userData.body = body;
    g.userData.paint = paint;
    g.userData.origColor = hexColor || '#38bdf8';
    g.userData.head = head;
    g.userData.pieces = shape.pieces;
    carDrawnTogether(g, `${cls}|${isPolice || cls === 'police_cruiser' ? 1 : 0}`,
      { paint: body, glass: glassMesh, dark: darkMesh, chrome: chromeMesh, head, tail, blinkL: blinkLMesh, blinkR: blinkRMesh, beam });
    return g;
  }

  // ---- A figure in the world: the boxes of `figureParts`, one mesh for each joint, so a whole person is a dozen
  // draws whatever they have on. `dressFigure` builds the body again in place when their look changes.
  const _figureBoxPool = new Map();
  let _figureMat = null;
  function figureBox(wide, high, deep) {
    // -> {pos, nor}: one box as loose triangles (soft-edged when it is big enough to show), kept for the next figure
    const key = `${wide.toFixed(3)}_${high.toFixed(3)}_${deep.toFixed(3)}`;
    let got = _figureBoxPool.get(key);
    if (!got) {
      const least = Math.min(wide, high, deep);
      let pos, nor;
      if (least < 0.08) {
        const loose = new THREE.BoxGeometry(wide, high, deep).toNonIndexed();
        pos = Array.from(loose.attributes.position.array); nor = Array.from(loose.attributes.normal.array);
        loose.dispose();
      } else {
        // the soft boxes are kept by the centimetre: ask for the nearest and stretch it to the size wanted
        const cm = (v) => Math.round(v * 100) / 100;
        const soft = getSoftBoxGeo(cm(wide), cm(high), cm(deep), least * 0.3);
        const loose = soft.index ? soft.toNonIndexed() : soft;
        const sx = wide / cm(wide), sy = high / cm(high), sz = deep / cm(deep);
        pos = Array.from(loose.attributes.position.array, (v, i) => v * [sx, sy, sz][i % 3]);
        nor = Array.from(loose.attributes.normal.array);
      }
      got = { pos, nor };
      _figureBoxPool.set(key, got);
    }
    return got;
  }

  function dressFigure(g, rawLook) {
    const u = g.userData;
    if (u.rig) {
      g.remove(u.rig);
      u.rig.traverse((o) => { if (o.isMesh) o.geometry.dispose(); });
    }
    if (!_figureMat) _figureMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, metalness: 0.03 });
    const fig = figureParts(rawLook);
    const rig = new THREE.Group();
    const joints = { root: rig };
    Object.keys(fig.joints).forEach((name) => {          // a joint is always listed after the one it hangs from
      const joint = new THREE.Group(), def = fig.joints[name];
      joint.position.set(def.at[0], def.at[1], def.at[2]);
      joints[def.parent].add(joint);
      joints[name] = joint;
    });
    const heaps = {};
    const tint = new THREE.Color();
    fig.parts.forEach((part) => {
      const box = figureBox(part.s[0], part.s[1], part.s[2]);
      const heap = heaps[part.j] || (heaps[part.j] = { pos: [], nor: [], col: [] });
      tint.set(part.c);
      if (!THREE.ColorManagement || THREE.ColorManagement.legacyMode) tint.convertSRGBToLinear();     // so what they wear is the colour that was picked
      for (let i = 0; i < box.pos.length; i += 3) {
        heap.pos.push(box.pos[i] + part.p[0], box.pos[i + 1] + part.p[1], box.pos[i + 2] + part.p[2]);
        heap.nor.push(box.nor[i], box.nor[i + 1], box.nor[i + 2]);
        heap.col.push(tint.r, tint.g, tint.b);
      }
    });
    let triangles = 0;
    Object.keys(heaps).forEach((name) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.Float32BufferAttribute(heaps[name].pos, 3));
      geo.setAttribute('normal', new THREE.Float32BufferAttribute(heaps[name].nor, 3));
      geo.setAttribute('color', new THREE.Float32BufferAttribute(heaps[name].col, 3));
      const mesh = new THREE.Mesh(geo, _figureMat);
      mesh.castShadow = true;
      joints[name].add(mesh);
      triangles += heaps[name].pos.length / 9;
    });
    rig.scale.setScalar(fig.scale);
    g.add(rig);
    Object.assign(u, {
      rig, joints, look: fig.look, eye: fig.eye, tall: fig.scale, triangles,
      // the names the knocked-down poses use
      lLeg: joints.hipL, rLeg: joints.hipR, lArm: joints.shoulderL, rArm: joints.shoulderR, torso: joints.torso, head: joints.head,
    });
    if (u.halo) u.halo.position.y = fig.scale * 1.9 + 0.3 - 2.68;       // the marker floats just over their head
    return g;
  }

  function poseFigure(g, pose) {
    // bends a figure's joints into a pose from `walkerPose`
    const j = g.userData.joints;
    if (!j) return;
    j.hipL.rotation.set(-pose.hipL, 0, 0); j.hipR.rotation.set(-pose.hipR, 0, 0);
    j.kneeL.rotation.set(pose.kneeL, 0, 0); j.kneeR.rotation.set(pose.kneeR, 0, 0);
    j.shoulderL.rotation.set(-pose.shoulderL, 0, -pose.armOut); j.shoulderR.rotation.set(-pose.shoulderR, 0, pose.armOut);
    j.elbowL.rotation.set(-pose.elbowL, 0, 0); j.elbowR.rotation.set(-pose.elbowR, 0, 0);
    j.torso.rotation.set(pose.lean, pose.twist, 0);
    j.head.rotation.set(-pose.lean * 0.6, -pose.twist * 0.5, 0);      // the head stays up and looks where they are going
    j.body.position.y = pose.bob - pose.drop;
  }

  function selfMover(keep, x, z, dt) {
    // -> a walker for somebody who moves by themselves (an agent, a builder, a visitor): how fast they are going
    // is read from how far they got since the last frame, so their feet keep pace with the ground
    const w = keep._walk || (keep._walk = Object.assign(newWalker(0), { px: x, pz: z }));
    const moved = Math.hypot(x - w.px, z - w.pz);
    w.px = x; w.pz = z;
    const now = dt > 0 && moved < 6 ? Math.min(9, moved / dt) : 0;         // a jump across the map is not a step
    w.speed += (now - w.speed) * Math.min(1, dt * 8);
    if (w.speed < 0.05) w.speed = 0;
    const run = Math.max(0, Math.min(1, (w.speed - 2.2) / (WALKER.sprint - 2.2)));
    w.phase += (w.speed * dt * Math.PI) / (0.72 + 0.63 * run);
    return w;
  }

  function buildHumanoidMesh(hexColor, isVisitor, look) {
    const g = new THREE.Group();
    const pHex = isVisitor ? '#f472b6' : '#22c55e';
    const plumbMat = new THREE.MeshStandardMaterial({ color: pHex, emissive: pHex, emissiveIntensity: 0.95, roughness: 0.2 });
    const plumbob = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 0), plumbMat);
    plumbob.scale.set(0.75, 1.45, 0.75); plumbob.position.set(0, 2.70, 0);
    const halo = new THREE.Group();
    halo.add(plumbob); g.add(halo);
    g.userData = { plumbob, plumbMat, halo };
    return dressFigure(g, look || lookFromSeed(String(hexColor), hexColor));
  }

  // Continuous 3D Ground Terrain Elevation & Slope Engine (1:1 identical math to Python earth_stream.sample_terrain_elevation — zero chunk seams!)
  function getEffectiveTerrainParams() {
    if (world.terrainParams && typeof world.terrainParams.amp === 'number') {
      return world.terrainParams;
    }
    const bio = world.activeBiome || {};
    const tp = bio.terrain_profile || {};
    const rScale = typeof world.terrainReliefScale === 'number' ? world.terrainReliefScale : 1.0;
    const olat = Number((world.geoAnchor && world.geoAnchor.origin_lat) ?? 25.765);
    const olon = Number((world.geoAnchor && world.geoAnchor.origin_lon) ?? -80.1918);
    const sx = (((Math.round(olat * 1000) / 1000) * 137.5) % 1000 + 1000) % 1000;
    const sz = (((Math.round(olon * 1000) / 1000) * 193.7) % 1000 + 1000) % 1000;
    return {
      amp: (Number(tp.relief_amp_m) ?? 12.0) * rScale,
      relief_scale: rScale,
      hill_freq: Number(tp.hill_freq) || 0.0039,
      ridge_sharpness: Number(tp.ridge_sharpness) ?? 0.22,
      terrace_strength: Number(tp.terrace_strength) ?? 0.08,
      min_y_m: (Number(tp.min_y_m) ?? -1.4) * Math.min(1.5, Math.max(0.4, rScale)),
      snowline_y_m: Number(tp.snowline_y_m) || 999.0,
      rock_slope_thresh: Number(tp.rock_slope_thresh) || 0.28,
      seed_x: sx,
      seed_z: sz,
      base_asl_m: Number((world.liveWeather && world.liveWeather.elevation_asl_m) ?? bio.base_elevation_asl_m ?? 18.0),
      ground_primary: bio.ground_primary || '#3d6b38',
      ground_secondary: bio.ground_secondary || '#5c8549',
      ground_soil: bio.ground_soil || '#c4b08b',
      shore_color: tp.shore_color || '#dfd0b2',
      upland_color: tp.upland_color || '#5c8549',
      rock_color: tp.rock_color || '#6b7280',
      snow_color: tp.snow_color || '#f8fafc',
    };
  }

  function demHeightIn(dm, wx, wz) {
    // the height of one chunk's ground at a point (a point off its square gets the height of its nearest edge)
    const half = dm.size * 0.5, subs = dm.subs;
    const u = Math.max(0, Math.min(subs, ((wx - (dm.cx - half)) / dm.size) * subs));
    const v = Math.max(0, Math.min(subs, ((wz - (dm.cz - half)) / dm.size) * subs));
    const x0 = Math.floor(u), z0 = Math.floor(v);
    const x1 = Math.min(subs, x0 + 1), z1 = Math.min(subs, z0 + 1);
    const tx = u - x0, tz = v - z0;
    const r0 = dm.heights[z0], r1 = dm.heights[z1];
    if (!r0 || !r1) return null;
    const h00 = Number(r0[x0]) || 0, h10 = Number(r0[x1]) || 0;
    const h01 = Number(r1[x0]) || 0, h11 = Number(r1[x1]) || 0;
    return (h00 * (1 - tx) + h10 * tx) * (1 - tz) + (h01 * (1 - tx) + h11 * tx) * tz;
  }

  function sampleDemHeight(wx, wz) {
    // The real ground at a point, from the chunk whose ground holds it. A point just beyond the loaded ground
    // (the end of a road that runs on into a chunk not here yet) takes the nearest edge, not the made-up hills;
    // `world.demMisses` counts those, so what was built on them can be set down again when the ground arrives.
    const dems = world.demChunks;
    if (!dems) return null;
    let near = null, nearBy = DEM_EDGE_REACH_M;
    for (const k in dems) {
      const dm = dems[k];
      if (!dm || !dm.heights || !dm.heights.length) continue;
      const half = dm.size * 0.5;
      const off = Math.max(Math.abs(wx - dm.cx), Math.abs(wz - dm.cz)) - half;
      if (off <= 0) {
        const y = demHeightIn(dm, wx, wz);
        if (y !== null) return y;
      } else if (off < nearBy) { nearBy = off; near = dm; }
    }
    if (!near) return null;
    world.demMisses = (world.demMisses || 0) + 1;
    return demHeightIn(near, wx, wz);
  }
  const DEM_EDGE_REACH_M = 120;

  function getTerrainHeight(wx, wz) {
    const x = Number(wx) || 0;
    const z = Number(wz) || 0;
    const demY = sampleDemHeight(x, z);
    if (demY !== null) return demY;
    const tp = getEffectiveTerrainParams();
    const amp = Number(tp.amp) || 0;
    if (amp <= 0.01) return 0;
    const freq = Number(tp.hill_freq) || 0.0039;
    const u = (x + (Number(tp.seed_x) || 0)) * freq;
    const v = (z + (Number(tp.seed_z) || 0)) * freq;

    const h1 = Math.sin(u) * Math.cos(v * 0.88) + 0.55 * Math.sin(u * 0.62 + v * 0.74);
    const h2 = 0.48 * Math.sin(u * 2.35 + 1.1) * Math.cos(v * 2.15 - 0.7) + 0.24 * Math.cos((u - v) * 3.1);
    const h3 = 0.14 * Math.sin(u * 5.2 + v * 4.1);

    const ridgeBlend = Number(tp.ridge_sharpness) ?? 0.22;
    const ridge = (1.0 - Math.abs(Math.sin(u * 1.45 - v * 1.15))) * 2.0 - 1.0;
    let raw = (h1 * 0.58 + h2 * 0.72 + h3 * 0.50) * (1.0 - ridgeBlend) + ridge * ridgeBlend;

    const terrace = Number(tp.terrace_strength) || 0;
    if (terrace > 0.01) {
      const steps = 3.5;
      const scaled = raw * steps;
      const fl = Math.floor(scaled);
      const frac = scaled - fl;
      const terraced = (fl + 0.5 * (1.0 - Math.cos(Math.PI * frac))) / steps;
      raw = raw * (1.0 - terrace) + terraced * terrace;
    }

    const plazaAtten = 0.55 + 0.45 * Math.min(1.0, Math.hypot(x, z) / 48.0);
    const y = (raw * 0.5 + 0.36) * amp * plazaAtten;
    return Math.max(Number(tp.min_y_m) ?? -1.5, y);
  }

  function getGroundHeight(wx, wz) {
    // the bare ground at a point as it is drawn: the net of triangles of the block there (`buildChunkTerrainMesh`),
    // lowered under water and along its banks; where no block is drawn yet, the ground it will be made from
    const x = Number(wx) || 0, z = Number(wz) || 0, y = netsHeight(world.groundNets, x, z);
    return y === null ? getTerrainHeight(x, z) : y;
  }

  function floorLists() {
    // the floors and ramps of the buildings that are there now (as `queryObstacleHit` takes their walls)
    if (world.townHidden) return [world.earthFloors];
    return world.earthFlyActive ? [world.earthFloors, world.dynamicFloors] : [world.earthFloors, world.dynamicFloors, world.viceFloors];
  }

  function getStandHeight(wx, wz) {
    // What stands at a point stands on this: a floor or a ramp where there is one, else the street or the ground.
    const x = Number(wx) || 0, z = Number(wz) || 0, street = getStreetHeight(x, z), floor = floorHeight(floorLists(), x, z);
    return floor !== null && floor > street ? floor : street;
  }

  function siteOf(b) {
    // -> how a building that can be walked into stands on the ground (`buildingSite`), kept until the ground changes
    const rev = world.groundRev || 0;
    if (!world.sites || world.sitesRev !== rev) { world.sites = new Map(); world.sitesRev = rev; }
    const w = b.w || 14, d = b.d || 12, key = `${b.x}|${b.z}|${w}|${d}`;
    let site = world.sites.get(key);
    if (!site) { site = buildingSite({ x: b.x, z: b.z, w, d }, getStreetHeight); world.sites.set(key, site); }
    return site;
  }

  const PIER = { w: 8.5, d: 38 };                                // the marina's, from its door outwards
  function pierOf(b) { return { x: b.x, z: b.z + PIER.d / 2 + b.d / 2, w: PIER.w, d: PIER.d, door: 'south' }; }
  function rampOf(b) { return doorRamp(b.style === 'marina' ? pierOf(b) : b, siteOf(b).floor, getStreetHeight); }

  function standWalkIn(b, bucket, meta) {
    // Puts up what of a walk-in building is felt: its walls, solid but for the doorway, and the floor and the ramp
    // that are stood on.
    const at = { x: b.x, z: b.z, w: b.w || 14, d: b.d || 12, door: b.door || 'south', style: b.style }, floor = siteOf(at).floor, ramp = rampOf(at);
    walkInWalls(at).forEach(([x, z, w, d]) => addCollider(x, z, w, d, bucket, meta));
    if (at.style !== 'none') (FITTED[at.style] || FITTED.other).forEach(([dx, dz, w, d]) => {
      if (clearOfDoor(at, at.x + dx, at.z + dz, Math.min(w, d) / 2)) addCollider(at.x + dx, at.z + dz, w, d, bucket, { kind: 'furniture', label: 'Furniture', chunkKey: (meta && meta.chunkKey) || '', hp: 80 });
    });
    doorPlanters(b).forEach(([x, z]) => addCollider(x, z, 1.45, 1.1, bucket, { kind: 'planter', label: 'Planter', chunkKey: (meta && meta.chunkKey) || '', hp: 60 }));
    const floors = world[`${bucket}Floors`], extra = { chunkKey: (meta && meta.chunkKey) || '' };
    if (at.style === 'marina') floors.push(...floorsOf(at, floor, null, extra), ...floorsOf(pierOf(at), floor, ramp, extra));
    else floors.push(...floorsOf(at, floor, ramp, extra));
  }

  // What a building of each style is fitted with (`addWalkInBuilding` draws it): [x, z, width, depth] from its middle.
  const FITTED = {
    office: [[-4.2, -2.8, 2.6, 1.3], [4.2, -2.8, 2.6, 1.3], [-4.2, 2.8, 2.6, 1.3], [4.2, 2.8, 2.6, 1.3]],
    social: [[0, 3.5, 7.0, 1.6], [-6.0, -1.5, 3.6, 1.4], [6.0, -1.5, 3.6, 1.4]], marina: [], observatory: [],
    home: [[-3.4, -2.4, 2.8, 2.1], [3.0, -2.0, 3.0, 1.1], [3.0, -4.8, 2.6, 0.16]],
    data_center: [[-5.2, -2.8, 1.2, 1.6], [-1.8, -2.8, 1.2, 1.6], [1.8, -2.8, 1.2, 1.6], [5.2, -2.8, 1.2, 1.6]],
    emergency: [[-4.2, -1.5, 3.0, 5.8]],
    court: [[0, 3.8, 5.4, 1.5], [0, 0.6, 1.6, 1.0], [-4.8, -2.3, 3.2, 0.85], [0, -2.3, 3.2, 0.85], [4.8, -2.3, 3.2, 0.85], [-4.8, 0, 3.2, 0.85], [4.8, 0, 3.2, 0.85]],
    jail: [[0, 0, 2.8, 1.2]].concat(...[-5.4, 0, 5.4].map((x) => [[x, -4.6, 3.8, 0.1], [x, 4.6, 3.8, 0.1]])),
    other: [[0, -2.2, 4.2, 1.3]],
  };
  function clearOfDoor(b, x, z, reach) {
    // whether something `reach` metres round leaves the way in at the door free
    const [dx, dz] = { north: [0, -1], east: [1, 0], west: [-1, 0] }[b.door] || [0, 1];
    const inside = (dx ? b.w : b.d) / 2 - ((x - b.x) * dx + (z - b.z) * dz), aside = Math.abs(dx ? z - b.z : x - b.x);
    return inside - reach > 2.1 || aside - reach > 1.6;
  }
  // (what lies flat, or hangs on a wall, stops nobody)
  const NOT_IN_THE_WAY = { persian_rug: 1, rug: 1, neon_wall_art: 1 };
  function solidPiece(room, it, x, z) {
    // a piece of furniture is solid where it stands, unless it stands in the doorway
    const cat = (world.interiorCatalog || {})[it.kind] || {}, w = Number(it.w || cat.w) || 1, d = Number(it.d || cat.d) || 1, h = Number(it.h || cat.h) || 1;
    if (NOT_IN_THE_WAY[it.mesh_kind || it.kind] || h < 0.3 || !clearOfDoor({ door: 'south', ...room }, x, z, Math.max(w, d) / 2)) return;
    const turn = ((Number(it.rot_deg) || 0) * Math.PI) / 180, ring = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([u, v]) => boxPoint({ cx: x, cz: z, yaw: turn }, (u * w) / 2, (v * d) / 2)), at = boxOf(ring, 0);
    addCollider(x, z, at[2] - at[0], at[3] - at[1], 'room', { rings: [ring], kind: 'furniture', label: it.label || cat.label || 'Furniture', hp: 60 });
  }

  function flatTris(ring, holes) {
    // a flat shape as triangles [[x, z], [x, z], [x, z]]
    const v = (q) => new THREE.Vector2(q[0], q[1]), all = ring.concat(...(holes || []));
    return THREE.ShapeUtils.triangulateShape(ring.map(v), (holes || []).map((h) => h.map(v))).map((t) => t.map((i) => all[i]));
  }

  function layOnGround(ring, holes, lift, only) {
    // -> the shape of something flat (a park, a drive, the edge round a house) laid on the ground as it is drawn,
    // `lift` metres over it; `only`: on the ground of this one block. null where there is no such ground.
    const tris = flatTris(ring, holes), box = boxOf(ring, 0), pos = [], nor = [];
    const lay = (net) => {
      const half = net.size / 2;
      if (box[2] < net.cx - half || box[0] > net.cx + half || box[3] < net.cz - half || box[1] > net.cz + half) return;
      const laid = drapeOn(tris, net.size / net.subs, net.cx - half, net.cz - half, (x, z) => netHeight(net, x, z, true) + lift, net.subs);
      laid.pos.forEach((p) => pos.push(p)); laid.nor.forEach((n) => nor.push(n));
    };
    if (only) lay(only); else Object.values(world.groundNets || {}).forEach(lay);
    if (!pos.length && !only) {
      const laid = drapeOn(tris, 10, box[0], box[1], (x, z) => getGroundHeight(x, z) + lift);
      laid.pos.forEach((p) => pos.push(p)); laid.nor.forEach((n) => nor.push(n));
    }
    if (!pos.length) return null;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    return geo;
  }
  const PAVING_M = 0.05;                                         // (over the grass of a park, which lies at GROUND_COVER_M)

  function pavedOblong(x, z, w, d, mat) {
    // a drive or a forecourt, on the ground as it lies
    const geo = layOnGround([[x - w / 2, z - d / 2], [x + w / 2, z - d / 2], [x + w / 2, z + d / 2], [x - w / 2, z + d / 2]], [], PAVING_M);
    const p = geo.attributes.position, uv = [];
    for (let i = 0; i < p.count; i++) uv.push((p.getX(i) - x) / 20, (p.getZ(i) - z) / 20);
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    const m = new THREE.Mesh(geo, mat);
    m.receiveShadow = true;
    return m;
  }

  function rampGeo(ramp, base, low) {
    // the ramp up to a door as a solid block, its heights measured from `base`; it goes down to the ground under it
    const { ax, az, dx, dz, long, half } = ramp, foot = Math.min(ramp.y1, low) - 0.6 - base, top = ramp.y0 - base, end = ramp.y1 - base;
    const at = (out, side, y) => new THREE.Vector3(ax + dx * out - dz * side, y, az + dz * out + dx * side);
    const [t0, t1, t2, t3] = [at(-0.1, -half, top), at(-0.1, half, top), at(long, half, end), at(long, -half, end)];
    const [b0, b1, b2, b3] = [at(-0.1, -half, foot), at(-0.1, half, foot), at(long, half, foot), at(long, -half, foot)];
    const mid = at(long / 2, 0, (foot + Math.min(top, end)) / 2), pos = [], nor = [];
    [[t0, t1, t2, t3], [t0, t3, b3, b0], [t1, t2, b2, b1], [t2, t3, b3, b2], [t0, t1, b1, b0]].forEach((q) => {
      const n = q[1].clone().sub(q[0]).cross(q[3].clone().sub(q[0])).normalize(), c = q[0].clone().add(q[2]).multiplyScalar(0.5);
      let [a, b, e, f] = q;
      if (n.dot(c.sub(mid)) < 0) { n.negate(); [b, f] = [f, b]; }
      [a, b, e, a, e, f].forEach((p) => { pos.push(p.x, p.y, p.z); nor.push(n.x, n.y, n.z); });
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
    return geo;
  }

  function groundChangedAt(cx, cz, size) {
    // The ground of a block has just been drawn: the town's buildings and the things on it were set on the ground as
    // it was before, so they are set again (once, after the blocks that arrive together).
    const half = size * 0.5 + 12, onIt = (o) => Math.abs((Number(o.x) || 0) - cx) <= half && Math.abs((Number(o.z) || 0) - cz) <= half;
    const venues = !world.earthFlyActive && VENUES.some(onIt);
    if (venues) world._venuesOffGround = true;
    if (!venues && !(world.cityProps || []).some(onIt) && !(world.buildings || []).some(onIt)) return;
    clearTimeout(world._groundReseatTimer);
    world._groundReseatTimer = setTimeout(() => {
      if (world._venuesOffGround) { world._venuesOffGround = false; rebuildCanonicalVenues(); }
      world.dynamicSig = '';
      world.propsSig = '';
      world.decorSig = '';
      rebuildDynamicSceneObjects();
    }, 500);
  }

  function getStreetHeight(wx, wz) {
    // Outdoors: the road's top where there is a road, else the ground and what is laid on it. Roads stand
    // above the ground wherever it slopes across them, so whatever is put at the height of the ground there is
    // seen sunk into the road.
    if (!world.roadTops) {
      world.roadTops = Object.values(world.loadedChunks || {}).map((g) => g && g.userData && g.userData.roadTops);
      if (world.roadTopsNew && !world.roadTops.includes(world.roadTopsNew)) world.roadTops.push(world.roadTopsNew);
      world.roadTops = world.roadTops.filter((t) => t && t.parts.length);
    }
    return standHeight(getGroundHeight(wx, wz) + GROUND_COVER_M, world.roadTops, Number(wx) || 0, Number(wz) || 0);
  }

  function seatCar(rec, x, z, yaw, eye) {
    // -> {y, tip}: how high a car's wheels stand and how it is tipped front to back, for `rec` (the car's own record,
    // which keeps the answer). Looking the ground up takes three looks through every road near by: a car that has
    // not moved is not looked up again, and one far from the eye only every metre and a half it goes.
    const was = rec.seat || (rec.seat = { x: NaN, z: NaN, yaw: 0, rev: -1, y: 0, tip: 0 });
    const far = eye && Math.hypot(eye.x - x, eye.z - z) > SEAT_FAR_M;
    const gone = Math.abs(x - was.x) + Math.abs(z - was.z), turned = Math.abs(yaw - was.yaw);
    if (was.rev !== (world.groundRev || 0) || !(gone <= (far ? 1.5 : 0.004)) || turned > (far ? 0.2 : 0.004)) {
      was.x = x; was.z = z; was.yaw = yaw; was.rev = world.groundRev || 0;
      was.y = getStandHeight(x, z); was.tip = getTerrainSlopePitch(x, z, yaw, 2.1);
    }
    return was;
  }
  const SEAT_FAR_M = 110;

  function getTerrainSlopePitch(wx, wz, yawRad, spanM) {
    // how something that stands there is tipped, front to back
    const sp = spanM || 2.2;
    const dx = Math.sin(yawRad) * sp, dz = Math.cos(yawRad) * sp;
    const frontY = getStandHeight(wx + dx, wz + dz);
    const rearY = getStandHeight(wx - dx, wz - dz);
    return -Math.atan2(frontY - rearY, sp * 2.0);
  }

  function getTerrainGradePct(wx, wz, yawRad) {
    const sp = 3.5;
    const dx = Math.sin(yawRad) * sp, dz = Math.cos(yawRad) * sp;
    const frontY = getTerrainHeight(wx + dx, wz + dz);
    const rearY = getTerrainHeight(wx - dx, wz - dz);
    return Math.round(((frontY - rearY) / (sp * 2.0)) * 100);
  }

  // ---------------------------------------------------------------- Water
  // The rules of water (the manager keeps the same ones, `cbm/earth_stream.py` above `waterway_width_m`):
  //  * a lake, pond or pool is an outline (a zone of kind "water"); a river, canal or stream is a line with a width;
  //  * water lies level, in a bed: the ground under it is lowered and the surface is drawn at the shore's height;
  //  * a pack's lakes and wide rivers (`cbm/water.py`) come cut to the chunk, with their islands (`holes`) and the
  //    height of the surface: `level` for a lake, `levels` for a river, which falls (one for each point of its
  //    outline, then of each island). The ground just outside the bank is brought down to the surface, so that the
  //    water is seen as wide as it is mapped;
  //  * where the ground and the streets are both made up, the floor of each valley holds water (a pond or a
  //    creek): a level sheet just over the floor, which roads cross as causeways. Never within 230 m of the
  //    anchor: the plaza and the built core.
  const MADE_UP_WATER_CLEAR_M = 230;
  const WATER_COLOR = '#0b74b8';

  function pointInRing(x, z, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i][0], zi = pts[i][1], xj = pts[j][0], zj = pts[j][1];
      if ((zi > z) !== (zj > z) && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) inside = !inside;
    }
    return inside;
  }

  function distToLine(x, z, pts) {
    let best = Infinity;
    for (let i = 0; i + 1 < pts.length; i++) {
      const ax = pts[i][0], az = pts[i][1], sx = pts[i + 1][0] - ax, sz = pts[i + 1][1] - az;
      const len2 = sx * sx + sz * sz;
      const f = len2 < 1e-9 ? 0 : Math.max(0, Math.min(1, ((x - ax) * sx + (z - az) * sz) / len2));
      best = Math.min(best, Math.hypot(x - (ax + sx * f), z - (az + sz * f)));
    }
    return best;
  }

  function boxOf(pts, pad) {
    let x0 = Infinity, z0 = Infinity, x1 = -Infinity, z1 = -Infinity;
    pts.forEach((q) => { x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); z0 = Math.min(z0, q[1]); z1 = Math.max(z1, q[1]); });
    return [x0 - pad, z0 - pad, x1 + pad, z1 + pad];
  }

  function madeUpWaterAt(wx, wz, groundY, tp) {
    // true where made-up ground lies at its lowest: the floor of a valley (`made_up_water_at` on the manager)
    if ((Number(tp.amp) || 0) <= 0.01 || Math.hypot(wx, wz) < MADE_UP_WATER_CLEAR_M) return false;
    return groundY <= (Number.isFinite(Number(tp.min_y_m)) ? Number(tp.min_y_m) : -1.5) + 0.011;
  }

  function chunkWaterBed(chunk) {
    // -> a function saying how far the ground is lowered at a point because it is under a lake or a river, or null
    //    when the chunk has neither. A point on the chunk's edge keeps its height, so that the ground of two
    //    chunks always meets.
    const areas = (chunk.zones || []).filter((z) => z.kind === 'water' && (z.points || []).length >= 3);
    const lakes = areas.filter((z) => !waterHasLevel(z)).map((z) => ({ pts: z.points, box: boxOf(z.points, 0) }));
    const measured = areas.filter(waterHasLevel).map((z) => ({ zn: z, box: boxOf(z.points, WATER_BANK_M), rings: [z.points].concat(z.holes || []) }));
    const size = Number(chunk.size_m) || 320, grid = chunk.elevation || {};
    const midX = typeof grid.cx === 'number' ? grid.cx : (Number(chunk.center && chunk.center.x) || 0), midZ = typeof grid.cz === 'number' ? grid.cz : (Number(chunk.center && chunk.center.z) || 0);
    // (a point on the edge is looked at from half a metre inside: its neighbour does the same from the other side)
    const inward = (v, mid) => (Math.abs(v - mid) >= size / 2 - 0.02 ? v - Math.sign(v - mid) * 0.5 : v);
    const rivers = (chunk.waterways || []).filter((w) => (w.points || []).length >= 2 && (Number(w.width_m) || 4) >= 14)
      .map((w) => { const half = (Number(w.width_m) || 4) / 2 - 2; return { pts: w.points, half, box: boxOf(w.points, half) }; });
    if (!lakes.length && !rivers.length && !measured.length) return null;
    const within = (b, x, z) => x >= b[0] && x <= b[2] && z >= b[1] && z <= b[3];
    return (wx, wz, groundY, onEdge) => {
      const ix = onEdge ? inward(wx, midX) : wx, iz = onEdge ? inward(wz, midZ) : wz;
      let bank = 0;
      for (let i = 0; i < measured.length; i++) {
        const m = measured[i];
        if (!within(m.box, ix, iz)) continue;
        if (inWaterArea(ix, iz, m.zn)) return Math.max(0, groundY - (waterLevelAt(m.zn, wx, wz) - 1.0));
        if (!onEdge && m.rings.some((r) => distToLine(wx, wz, r.concat([r[0]])) <= WATER_BANK_M)) {
          bank = Math.max(bank, Math.min(WATER_BANK_DROP_M, groundY - (waterLevelAt(m.zn, wx, wz) - 0.05)));
        }
      }
      if (onEdge) return 0;
      if (bank > 0) return bank;
      for (let i = 0; i < lakes.length; i++) if (within(lakes[i].box, wx, wz) && pointInRing(wx, wz, lakes[i].pts)) return 1.0;
      for (let i = 0; i < rivers.length; i++) if (within(rivers[i].box, wx, wz) && distToLine(wx, wz, rivers[i].pts) <= rivers[i].half) return 0.7;
      return 0;
    };
  }

  const WATER_BANK_M = 16, WATER_BANK_DROP_M = 5;            // how far out, and by how much at most, a bank is brought down

  function waterHasLevel(zn) { return typeof zn.level === 'number' || (Array.isArray(zn.levels) && zn.levels.length > 0); }

  function inWaterArea(x, z, zn) {
    return pointInRing(x, z, zn.points) && !(zn.holes || []).some((h) => pointInRing(x, z, h));
  }

  function waterLevelAt(zn, x, z) {
    // how high the surface of a pack's water lies near a point
    if (typeof zn.level === 'number') return zn.level;
    let sum = 0, all = 0;
    zn.points.forEach((q, i) => { const w = 1 / (1 + (q[0] - x) * (q[0] - x) + (q[1] - z) * (q[1] - z)); sum += (Number(zn.levels[0][i]) || 0) * w; all += w; });
    return sum / all;
  }

  function layWater(geo, zn) {
    // a river's surface, flat as it was cut out, put at the height it has at each point of its banks
    const at = new Map(), p = geo.attributes.position;
    [zn.points].concat(zn.holes || []).forEach((ring, r) => ring.forEach((q, i) => at.set(`${q[0].toFixed(2)},${q[1].toFixed(2)}`, Number((zn.levels[r] || [])[i]))));
    for (let i = 0; i < p.count; i++) {
      const y = at.get(`${p.getX(i).toFixed(2)},${p.getZ(i).toFixed(2)}`);
      p.setY(i, Number.isFinite(y) ? y : waterLevelAt(zn, p.getX(i), p.getZ(i)));
    }
    return geo;
  }

  function waterMaterial() {
    // drawn a hair nearer than it lies, so that water just over the ground never flickers with it
    return new THREE.MeshStandardMaterial({
      color: WATER_COLOR, roughness: 0.14, metalness: 0.58, envMapIntensity: 1.3,
      polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2, userData: { ice: true },
    });
  }

  function lakeLevel(chunk, zn) {
    // The height a lake's surface lies at: the lowest point of its shore in this chunk. Every chunk that draws the
    // same lake uses the level the first one found, so the surface is one level sheet.
    if (typeof zn.level === 'number') return zn.level;
    if (!world.waterLevels) world.waterLevels = {};
    if (typeof world.waterLevels[zn.id] === 'number') return world.waterLevels[zn.id];
    const size = Number(chunk.size_m) || 320, half = size / 2;
    const cx = Number(chunk.center && chunk.center.x) || 0, cz = Number(chunk.center && chunk.center.z) || 0;
    let shore = zn.points.filter((q) => Math.abs(q[0] - cx) <= half && Math.abs(q[1] - cz) <= half);
    if (!shore.length) shore = pointInRing(cx, cz, zn.points) ? [[cx, cz]] : zn.points;
    const level = Math.min(...shore.map((q) => getTerrainHeight(q[0], q[1]))) + 0.08;
    if (zn.id) world.waterLevels[zn.id] = level;
    return level;
  }

  function buildWaterwayMesh(ww) {
    // A river, canal or stream: a ribbon of water along its line, lying on the ground it runs over.
    const pts = (ww.points || []).filter((q) => Array.isArray(q) && Number.isFinite(Number(q[0])) && Number.isFinite(Number(q[1])));
    if (pts.length < 2) return null;
    const half = Math.max(0.5, (Number(ww.width_m) || 4) / 2);
    const line = [];                                      // a point at least every 10 m, so the ribbon follows the ground
    for (let i = 0; i + 1 < pts.length; i++) {
      const len = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
      const steps = Math.max(1, Math.ceil(len / 10));
      for (let k = 0; k < steps; k++) line.push([pts[i][0] + ((pts[i + 1][0] - pts[i][0]) * k) / steps, pts[i][1] + ((pts[i + 1][1] - pts[i][1]) * k) / steps]);
    }
    line.push(pts[pts.length - 1]);
    const verts = [], idx = [];
    line.forEach((q, i) => {
      const a = line[Math.max(0, i - 1)], b = line[Math.min(line.length - 1, i + 1)];
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const nx = -(b[1] - a[1]) / len, nz = (b[0] - a[0]) / len;
      const lx = q[0] + nx * half, lz = q[1] + nz * half, rx = q[0] - nx * half, rz = q[1] - nz * half;
      // water lies level from bank to bank: both edges at the higher of the ground on either side
      const y = Math.max(getTerrainHeight(lx, lz), getTerrainHeight(rx, rz), getTerrainHeight(q[0], q[1])) + 0.07;
      verts.push(lx, y, lz, rx, y, rz);
      if (i > 0) { const o = (i - 1) * 2; idx.push(o, o + 1, o + 2, o + 1, o + 3, o + 2); }
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
    geo.setIndex(idx);
    geo.computeVertexNormals();
    const mat = waterMaterial();
    mat.side = THREE.DoubleSide;
    const mesh = new THREE.Mesh(geo, mat);
    mesh.receiveShadow = true;
    return mesh;
  }

  function buildChunkTerrainMesh(chunk, biome) {
    const subs = world.deliveryMode === 'fast' ? 20 : 32;
    const size = Number(chunk.size_m) || 320;
    // A world pack's cell is not centred on the chunk it is handed out for: its ground comes with its own middle.
    const packMid = chunk.elevation && typeof chunk.elevation.cx === 'number' && typeof chunk.elevation.cz === 'number';
    const cx = packMid ? chunk.elevation.cx : (Number(chunk.center && chunk.center.x) || ((Number(chunk.ix) || 0) * size));
    const cz = packMid ? chunk.elevation.cz : (Number(chunk.center && chunk.center.z) || ((Number(chunk.iz) || 0) * size));
    if (chunk.elevation && Array.isArray(chunk.elevation.heights) && chunk.elevation.heights.length >= 2 &&
        (chunk.elevation.is_real_dem || String(chunk.source || '').startsWith('world_pack:') || String(chunk.generated_by || '').startsWith('colab'))) {
      if (!world.demChunks) world.demChunks = {};
      world.demChunks[chunk.chunk_key] = {
        cx, cz, size,
        subs: chunk.elevation.heights.length - 1,
        heights: chunk.elevation.heights,
        low: chunk.elevation.heights.reduce((m, row) => row.reduce((n, y) => Math.min(n, Number(y) || 0), m), Infinity),
      };
      world.demEpoch = (world.demEpoch || 0) + 1;
      world.groundRev = (world.groundRev || 0) + 1;
    }
    const geo = new THREE.PlaneGeometry(size, size, subs, subs);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    const count = pos.count;
    const colors = new Float32Array(count * 3);
    const tp = getEffectiveTerrainParams();
    const cShore = new THREE.Color(tp.shore_color || '#dfd0b2');
    const cLow = new THREE.Color(biome.ground_primary || tp.ground_primary || '#3d6b38');
    const cHigh = new THREE.Color(tp.upland_color || biome.ground_secondary || '#5c8549');
    const cRock = new THREE.Color(tp.rock_color || '#6b7280');
    const cSnow = new THREE.Color(tp.snow_color || '#f8fafc');
    const work = new THREE.Color();
    const amp = Math.max(4.0, Number(tp.amp) || 12.0);
    const rockThresh = Number(tp.rock_slope_thresh) || 0.28;
    const snowY = Number(tp.snowline_y_m) || 999.0;

    const bed = chunkWaterBed(chunk);
    const edge = size * 0.5 - 0.01;
    const madeUp = !(world.demChunks && world.demChunks[chunk.chunk_key]) && String(chunk.source || '').startsWith('us_');
    const wetAt = madeUp ? new Uint8Array(count) : null;      // which points of the ground lie on a made-up valley floor
    let madeUpWater = false;
    const bedCol = new THREE.Color('#5b6f5a');

    for (let i = 0; i < count; i++) {
      const wx = cx + pos.getX(i);
      const wz = cz + pos.getZ(i);
      const wy = getTerrainHeight(wx, wz);
      const drop = bed ? bed(wx, wz, wy, Math.abs(pos.getX(i)) >= edge || Math.abs(pos.getZ(i)) >= edge) : 0;
      if (madeUp && madeUpWaterAt(wx, wz, wy, tp)) { wetAt[i] = 1; madeUpWater = true; }
      pos.setY(i, wy - drop);

      // Estimate local slope & normalized altitude for natural landscape shading
      const gx = (getTerrainHeight(wx + 4.5, wz) - wy) / 4.5;
      const gz = (getTerrainHeight(wx, wz + 4.5) - wy) / 4.5;
      const slope = Math.hypot(gx, gz);
      const hNorm = Math.max(0, Math.min(1, (wy + 1.5) / Math.max(6.0, amp * 0.92)));

      if (wy < 0.35) {
        work.copy(cShore).lerp(cLow, Math.max(0, Math.min(1, (wy + 0.8) / 1.15)));
      } else {
        work.copy(cLow).lerp(cHigh, hNorm);
      }
      if (slope > rockThresh * 0.72) {
        const rBlend = Math.min(0.92, (slope - rockThresh * 0.72) / Math.max(0.12, rockThresh * 0.85));
        work.lerp(cRock, rBlend);
      }
      if (wy > snowY) {
        const sBlend = Math.min(0.96, (wy - snowY) / 9.0);
        work.lerp(cSnow, sBlend);
      }
      if (drop > 0) work.copy(bedCol);
      // (the picture on the ground is grey, one half on the whole: it gives the grain, and this the colour)
      colors[i * 3] = work.r * 2;
      colors[i * 3 + 1] = work.g * 2;
      colors[i * 3 + 2] = work.b * 2;
    }
    geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    geo.computeVertexNormals();
    // (whoever stands here stands on these triangles: `getGroundHeight`)
    const ys = new Float32Array(count);
    for (let i = 0; i < count; i++) ys[i] = pos.getY(i);
    world.groundNets[chunk.chunk_key] = { cx, cz, size, subs, ys };
    world.groundRev = (world.groundRev || 0) + 1;
    groundChangedAt(cx, cz, size);

    const mat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      map: groundGrain(),
      vertexColors: true,
      roughness: 0.91,
      metalness: 0.03,
    });
    const tMesh = new THREE.Mesh(geo, mat);
    tMesh.position.set(cx, 0, cz);
    tMesh.receiveShadow = true;
    if (madeUpWater) {
      // The water of the made-up valley floors in this chunk: a level sheet just over the floor, laid over every
      // square of the ground that has a corner on the floor, and covered by the ground wherever that rises from it.
      // The same level in every chunk, so a pond runs on from one to the next.
      const level = (Number.isFinite(Number(tp.min_y_m)) ? Number(tp.min_y_m) : -1.5) + 0.06;
      const row = subs + 1, verts = [];
      for (let r = 0; r < subs; r++) for (let c = 0; c < subs; c++) {
        const i00 = r * row + c, i10 = i00 + 1, i01 = i00 + row, i11 = i01 + 1;
        if (!(wetAt[i00] || wetAt[i10] || wetAt[i01] || wetAt[i11])) continue;
        [i00, i01, i10, i10, i01, i11].forEach((i) => verts.push(pos.getX(i), level, pos.getZ(i)));
      }
      const sheetGeo = new THREE.BufferGeometry();
      sheetGeo.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
      sheetGeo.computeVertexNormals();
      const sheet = new THREE.Mesh(sheetGeo, waterMaterial());
      sheet.receiveShadow = true;
      tMesh.add(sheet);
      if (!world.madeUpWaterSquares) world.madeUpWaterSquares = {};
      world.madeUpWaterSquares[chunk.chunk_key] = verts.length / 18;
    }
    return tMesh;
  }

  // Procedural 3D City Asset Mesh Builder (ASSET_CATALOG items built by agents during downtime!)
  function buildCityPropMesh(p) {
    const g = new THREE.Group();
    const px0 = p.x || 0, pz0 = p.z || 0;
    const py0 = getStandHeight(px0, pz0);
    g.position.set(px0, py0, pz0);
    const neon = new THREE.MeshStandardMaterial({ color: p.color || '#f472b6', emissive: p.color || '#f472b6', emissiveIntensity: 1.1, roughness: 0.25 });
    const metal = new THREE.MeshStandardMaterial({ color: '#334155', metalness: 0.7, roughness: 0.3 });
    const k = p.kind || 'neon_arch';
    if (k === 'neon_arch') {
      const l = new THREE.Mesh(new THREE.BoxGeometry(0.7, 7.2, 0.7), neon); l.position.set(-4.8, 3.6, 0); g.add(l);
      const r = new THREE.Mesh(new THREE.BoxGeometry(0.7, 7.2, 0.7), neon); r.position.set(4.8, 3.6, 0); g.add(r);
      const top = new THREE.Mesh(new THREE.BoxGeometry(10.6, 0.85, 0.85), neon); top.position.set(0, 7.2, 0); g.add(top);
    } else if (k === 'holo_billboard') {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.35, 0.45, 7.0, 10), metal); pole.position.y = 3.5; g.add(pole);
      const scr = new THREE.Mesh(new THREE.BoxGeometry(7.6, 3.6, 0.35), neon); scr.position.y = 7.6; g.add(scr);
    } else if (k === 'food_truck') {
      const van = new THREE.Mesh(new THREE.BoxGeometry(2.8, 2.6, 5.8), new THREE.MeshStandardMaterial({ color: '#f59e0b', roughness: 0.4 })); van.position.y = 1.6; van.castShadow = true; g.add(van);
      const awn = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.14, 4.2), neon); awn.position.set(1.9, 2.5, 0); g.add(awn);
    } else if (k === 'charging_station') {
      const base = new THREE.Mesh(new THREE.BoxGeometry(5.6, 0.2, 3.6), metal); base.position.y = 0.1; g.add(base);
      for (const ox of [-1.6, 1.6]) {
        const pod = new THREE.Mesh(new THREE.BoxGeometry(0.8, 2.2, 0.5), metal); pod.position.set(ox, 1.2, 0); g.add(pod);
        const strip = new THREE.Mesh(new THREE.BoxGeometry(0.5, 1.4, 0.56), neon); strip.position.set(ox, 1.3, 0); g.add(strip);
      }
    } else if (k === 'street_stage') {
      const deck = new THREE.Mesh(new THREE.BoxGeometry(9.5, 0.7, 6.0), new THREE.MeshStandardMaterial({ color: '#1e1b4b', roughness: 0.6 })); deck.position.y = 0.35; g.add(deck);
      const backdrop = new THREE.Mesh(new THREE.BoxGeometry(8.8, 4.2, 0.3), neon); backdrop.position.set(0, 2.8, -2.7); g.add(backdrop);
    } else if (k === 'yacht') {
      const hull = new THREE.Mesh(new THREE.BoxGeometry(5.4, 2.2, 15.5), new THREE.MeshStandardMaterial({ color: '#f8fafc', metalness: 0.3, roughness: 0.25 })); hull.position.y = 0.9; hull.castShadow = true; g.add(hull);
      const deck2 = new THREE.Mesh(new THREE.BoxGeometry(4.2, 1.8, 8.6), new THREE.MeshStandardMaterial({ color: '#38bdf8', metalness: 0.7, roughness: 0.15 })); deck2.position.set(0, 2.6, -1.0); g.add(deck2);
    } else if (k === 'helipad') {
      const pad = new THREE.Mesh(new THREE.CylinderGeometry(5.5, 5.8, 0.3, 20), metal); pad.position.y = 0.15; g.add(pad);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(4.4, 0.16, 8, 24), neon); ring.rotation.x = Math.PI / 2; ring.position.y = 0.34; g.add(ring);
    } else if (k === 'basketball_court') {
      const crt = new THREE.Mesh(new THREE.BoxGeometry(11, 0.12, 16), new THREE.MeshStandardMaterial({ color: '#c2410c', roughness: 0.8 })); crt.position.y = 0.06; g.add(crt);
      for (const hz of [-7.5, 7.5]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.2, 3.4, 0.2), metal); post.position.set(0, 1.7, hz); g.add(post);
        const bb = new THREE.Mesh(new THREE.BoxGeometry(1.8, 1.1, 0.12), neon); bb.position.set(0, 3.2, hz); g.add(bb);
      }
    } else if (k === 'osm_building') {
      const bw = Number(p.width_m) || 15.0, bd = Number(p.depth_m) || 13.0, bh = Number(p.height_m) || 18.0;
      const bodyMat = new THREE.MeshStandardMaterial({ color: p.color || '#94a3b8', roughness: 0.50, metalness: 0.26, envMapIntensity: 1.25 });
      const plinth = new THREE.Mesh(new THREE.BoxGeometry(bw + 0.3, 4.0, bd + 0.3), metal);
      plinth.position.y = -1.95; g.add(plinth);
      const bldg = new THREE.Mesh(getSoftBoxGeo(bw, bh, bd, 0.22), bodyMat);
      bldg.position.y = bh / 2; bldg.castShadow = true; bldg.receiveShadow = true; g.add(bldg);
      const roof = new THREE.Mesh(getSoftBoxGeo(bw + 0.55, 0.46, bd + 0.55, 0.10), metal);
      roof.position.y = bh + 0.22; g.add(roof);
      const winCol = p.verification_status === 'verified' ? '#38bdf8' : '#fde68a';
      const winMat = new THREE.MeshStandardMaterial({ color: winCol, emissive: winCol, emissiveIntensity: 0.55, roughness: 0.2, metalness: 0.5 });
      const floors = Math.max(1, Math.min(10, Math.floor(bh / 3.6)));
      for (let fl = 1; fl <= floors; fl++) {
        const band = new THREE.Mesh(getSoftBoxGeo(bw + 0.10, 0.45, bd + 0.10, 0.06), winMat);
        band.position.y = fl * (bh / (floors + 0.6)); g.add(band);
      }
      const pLvl = getBuildingDetailLevel(p.id, p);
      if (pLvl >= 2) {
        renderBuildingUpgradeDetails(g, { x: 0, z: 0, w: bw, h: bh, d: bd, door: 'south', col: winCol }, pLvl);
      }
    } else if (k === 'fire_hydrant') {
      const red = new THREE.MeshStandardMaterial({ color: '#ef4444', roughness: 0.35, metalness: 0.3 });
      const body = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.21, 0.78, 10), red); body.position.y = 0.39; g.add(body);
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.19, 10, 8), red); cap.position.y = 0.80; g.add(cap);
      const noz = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 0.46, 8), metal); noz.rotation.z = Math.PI / 2; noz.position.y = 0.54; g.add(noz);
    } else if (k === 'bus_shelter') {
      const glass = new THREE.MeshStandardMaterial({ color: '#38bdf8', transparent: true, opacity: 0.38, roughness: 0.1 });
      const roof = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.14, 1.8), metal); roof.position.y = 2.48; g.add(roof);
      const back = new THREE.Mesh(new THREE.BoxGeometry(3.6, 2.3, 0.08), glass); back.position.set(0, 1.25, -0.8); g.add(back);
      const bench = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.12, 0.48), metal); bench.position.set(0, 0.52, -0.45); g.add(bench);
      for (const px of [-1.75, 1.75]) {
        const post = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 2.45, 8), metal); post.position.set(px, 1.22, -0.8); g.add(post);
      }
    } else if (k === 'crosswalk_signal') {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.14, 5.2, 10), metal); pole.position.y = 2.6; g.add(pole);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(2.8, 0.14, 0.14), metal); arm.position.set(1.3, 4.95, 0); g.add(arm);
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.95, 0.32), new THREE.MeshStandardMaterial({ color: '#eab308' })); head.position.set(2.4, 4.55, 0); g.add(head);
      const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.12, 8, 8), neon); lamp.position.set(2.4, 4.55, 0.18); g.add(lamp);
    } else if (k === 'utility_pole') {
      const wood = new THREE.MeshStandardMaterial({ color: '#785a3c', roughness: 0.85 });
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.20, 9.2, 9), wood); pole.position.y = 4.6; g.add(pole);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.14, 0.16), wood); arm.position.set(0, 8.6, 0); g.add(arm);
      const xfmr = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.85, 10), metal); xfmr.position.set(0.38, 7.5, 0); g.add(xfmr);
    } else if (k === 'mailbox_usps') {
      const blue = new THREE.MeshStandardMaterial({ color: '#1d4ed8', roughness: 0.4, metalness: 0.25 });
      const box = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.96, 0.56), blue); box.position.y = 0.48; g.add(box);
      const hood = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.58, 12), blue); hood.rotation.z = Math.PI / 2; hood.position.y = 0.96; g.add(hood);
    } else if (k === 'street_bench') {
      const wood = new THREE.MeshStandardMaterial({ color: '#b45309', roughness: 0.75 });
      const seat = new THREE.Mesh(new THREE.BoxGeometry(1.85, 0.10, 0.55), wood); seat.position.y = 0.46; g.add(seat);
      const back = new THREE.Mesh(new THREE.BoxGeometry(1.85, 0.44, 0.08), wood); back.position.set(0, 0.72, -0.24); g.add(back);
      for (const lx of [-0.78, 0.78]) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.46, 0.52), metal); leg.position.set(lx, 0.23, 0); g.add(leg);
      }
    } else if (k === 'park_gazebo') {
      // a timber pavilion: a deck, four posts and a low pitched roof, open on every side
      const timber = new THREE.MeshStandardMaterial({ color: p.color || '#a16207', roughness: 0.8 });
      const deck = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.18, 4.4), timber); deck.position.y = 0.09; g.add(deck);
      for (const [ox, oz] of [[-1.9, -1.9], [1.9, -1.9], [-1.9, 1.9], [1.9, 1.9]]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.2, 2.6, 0.2), timber); post.position.set(ox, 1.48, oz); g.add(post);
      }
      const roof = new THREE.Mesh(new THREE.ConeGeometry(3.4, 1.3, 4), new THREE.MeshStandardMaterial({ color: '#57534e', roughness: 0.7 }));
      roof.position.y = 3.43; roof.rotation.y = Math.PI / 4; roof.castShadow = true; g.add(roof);
    } else if (k === 'solar_streetlight') {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.14, 7.4, 9), metal); pole.position.y = 3.7; g.add(pole);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.10, 0.12), metal); arm.position.set(0.75, 7.3, 0); g.add(arm);
      const led = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.12, 0.28), new THREE.MeshStandardMaterial({ color: '#fef08a', emissive: '#fde047', emissiveIntensity: 1.4 }));
      led.position.set(1.4, 7.22, 0); g.add(led);
    } else if (k === 'highway_gantry') {
      for (const gx of [-6.2, 6.2]) {
        const col = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.26, 7.6, 10), metal); col.position.set(gx, 3.8, 0); g.add(col);
      }
      const truss = new THREE.Mesh(new THREE.BoxGeometry(13.0, 0.55, 0.55), metal); truss.position.y = 7.4; g.add(truss);
      const sign = new THREE.Mesh(new THREE.BoxGeometry(7.4, 2.1, 0.16), new THREE.MeshStandardMaterial({ color: '#065f46', roughness: 0.4 }));
      sign.position.set(0, 7.4, 0.34); g.add(sign);
    } else if (Array.isArray(p.parts) && p.parts.length) {
      for (const pt of p.parts) {
        // A part gives its size and place either as lists (`size`, `pos`) or, as the Colab item packs and the
        // custom 3D asset vault do, as w/h/d and x/y/z, with y the height of its middle above the ground.
        const num = (v, dflt) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Number(v) : dflt);
        const sz = Array.isArray(pt.size) ? pt.size : [num(pt.w, 1.0), num(pt.h, 1.0), num(pt.d, num(pt.w, 1.0))];
        const pos = Array.isArray(pt.pos) ? pt.pos : [num(pt.x, 0), num(pt.y, sz[1] * 0.5), num(pt.z, 0)];
        // a cylinder is `w` across at the top and `d` across at the bottom; a cone comes to a point; a sphere is
        // squeezed to its w, h and d
        let geom;
        if (pt.shape === 'cylinder') geom = new THREE.CylinderGeometry(Math.max(0.02, sz[0] * 0.5), Math.max(0.02, (sz[2] || sz[0]) * 0.5), Math.max(0.02, sz[1]), 14);
        else if (pt.shape === 'cone') geom = new THREE.ConeGeometry(Math.max(0.03, sz[0] * 0.5), Math.max(0.04, sz[1]), 14);
        else if (pt.shape === 'sphere') { geom = new THREE.SphereGeometry(0.5, 14, 10); geom.scale(Math.max(0.04, sz[0]), Math.max(0.04, sz[1]), Math.max(0.04, sz[2] || sz[0])); }
        else geom = new THREE.BoxGeometry(Math.max(0.02, sz[0]), Math.max(0.02, sz[1]), Math.max(0.02, sz[2] || sz[0]));
        const mat = new THREE.MeshStandardMaterial({
          color: pt.color || p.color || '#38bdf8',
          metalness: pt.metalness != null ? Number(pt.metalness) : 0.35,
          roughness: pt.roughness != null ? Number(pt.roughness) : 0.45,
          emissive: pt.emissive || '#000000',
          emissiveIntensity: pt.emissive ? 0.9 : 0,
        });
        const m = new THREE.Mesh(geom, mat);
        m.position.set(Number(pos[0]) || 0, Number(pos[1]) || 0, Number(pos[2]) || 0);
        // turned about the upright (rot_deg), then laid over sideways (roll_deg: a wheel) or forwards (tilt_deg)
        m.rotation.order = 'YXZ';
        m.rotation.set(((Number(pt.tilt_deg) || 0) * Math.PI) / 180, ((Number(pt.rot_deg) || 0) * Math.PI) / 180, ((Number(pt.roll_deg) || 0) * Math.PI) / 180);
        m.castShadow = true;
        g.add(m);
      }
    } else {
      const ped = new THREE.Mesh(new THREE.CylinderGeometry(1.4, 1.8, 0.8, 12), metal); ped.position.y = 0.4; g.add(ped);
      const art = new THREE.Mesh(new THREE.TorusKnotGeometry(1.2, 0.32, 48, 10), neon); art.position.y = 2.6; g.add(art);
    }
    // turned the way it was stood (cbm/world_sim.py, PROP_RULES): its front to the street, or its arm out over it
    if (p.heading_deg) g.rotation.y = (Number(p.heading_deg) * Math.PI) / 180;
    return g;
  }

  // What of a prop is solid, as it is drawn: [left to right, front to back] in metres. A kind that is not here is
  // as big as it says it is (or 1.6 m square); a pavilion and an arch are walked through, between their posts.
  const CITY_PROP_SOLID = {
    fire_hydrant: [0.5, 0.5], solar_streetlight: [0.4, 0.4], crosswalk_signal: [0.4, 0.4], utility_pole: [0.5, 0.5],
    mailbox_usps: [0.6, 0.6], street_bench: [1.9, 0.6], bus_shelter: [3.8, 1.8], charging_station: [5.6, 3.6],
    holo_billboard: [0.9, 0.9], food_truck: [3.0, 5.8], street_stage: [9.2, 5.8], osm_building: [12, 10],
  };
  const CITY_PROP_POSTS = { neon_arch: [[-4.8, 0], [4.8, 0]], park_gazebo: [[-1.9, -1.9], [1.9, -1.9], [-1.9, 1.9], [1.9, 1.9]] };

  function cityPropSolids(p) {
    // -> the boxes a prop is solid over, [x, z, width, depth] each, turned as the prop is turned
    const k = p.kind || 'osm_building';
    if (k === 'helipad' || k === 'basketball_court') return [];
    const turn = ((Number(p.heading_deg) || 0) * Math.PI) / 180, c = Math.cos(turn), s = Math.sin(turn);
    const px = Number(p.x) || 0, pz = Number(p.z) || 0;
    if (CITY_PROP_POSTS[k]) return CITY_PROP_POSTS[k].map(([ox, oz]) => [px + ox * c + oz * s, pz - ox * s + oz * c, k === 'neon_arch' ? 1.0 : 0.3, k === 'neon_arch' ? 1.0 : 0.3]);
    const size = CITY_PROP_SOLID[k] || [1.6, 1.6];
    const sized = k === 'osm_building' || !CITY_PROP_SOLID[k];
    const w = (sized && Number(p.width_m)) || size[0], d = (sized && Number(p.depth_m)) || size[1];
    return [[px, pz, Math.abs(w * c) + Math.abs(d * s), Math.abs(w * s) + Math.abs(d * c)]];
  }

  // High-Detail Multi-Part Procedural 3D Interior Furniture & Workstation Builder
  function buildDetailedInteriorMesh(it) {
    const g = new THREE.Group();
    const k = it.mesh_kind || it.kind || 'sectional_sofa';
    const col = it.color || '#38bdf8';
    const baseY = getStandHeight(it.x || 0, it.z || 0) + 0.02;
    g.position.set(it.x || 0, baseY, it.z || 0);
    if (it.rot_deg) g.rotation.y = (Number(it.rot_deg) * Math.PI) / 180;

    const pri = new THREE.MeshStandardMaterial({ color: col, roughness: 0.45, metalness: 0.15 });
    const wood = new THREE.MeshStandardMaterial({ color: '#6b4423', roughness: 0.65 });
    const dark = new THREE.MeshStandardMaterial({ color: '#18202c', roughness: 0.4, metalness: 0.5 });
    const chrome = new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.2, metalness: 0.85 });
    const glow = new THREE.MeshStandardMaterial({ color: col, emissive: col, emissiveIntensity: 0.95, roughness: 0.2 });

    const box = (w, h, d, x, y, z, mat) => {
      const m = new THREE.Mesh(getSoftBoxGeo(w, h, d, Math.min(0.06, Math.min(w, h, d) * 0.24)), mat);
      m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; g.add(m); return m;
    };

    if (k === 'persian_rug' || k === 'rug') {
      box(it.w || 3.2, 0.03, it.d || 2.2, 0, 0.02, 0, pri);
      box((it.w || 3.2) * 0.72, 0.035, (it.d || 2.2) * 0.72, 0, 0.022, 0, new THREE.MeshStandardMaterial({ color: '#fde68a', roughness: 0.85 }));
    } else if (k === 'triple_monitor_rig' || k === 'desk') {
      box(2.1, 0.08, 0.95, 0, 0.74, 0, wood);
      box(0.08, 0.74, 0.82, -0.95, 0.37, 0, dark);
      box(0.08, 0.74, 0.82, 0.95, 0.37, 0, dark);
      // Center ultrawide + 2 angled side code monitors + RGB tower + chair
      box(0.88, 0.48, 0.05, 0, 1.08, -0.26, glow);
      const lm = box(0.54, 0.46, 0.05, -0.68, 1.08, -0.16, glow); lm.rotation.y = 0.32;
      const rm = box(0.54, 0.46, 0.05, 0.68, 1.08, -0.16, glow); rm.rotation.y = -0.32;
      box(0.24, 0.52, 0.48, 0.82, 1.04, 0.12, dark);
      box(0.55, 0.03, 0.20, 0, 0.80, 0.16, dark);
      box(0.56, 0.48, 0.54, 0, 0.42, 0.72, dark);
      box(0.54, 0.62, 0.10, 0, 0.86, 0.96, pri);
    } else if (k === 'electronics_bench') {
      box(2.2, 0.09, 0.95, 0, 0.82, 0, wood);
      for (const lx of [-1.0, 1.0]) box(0.10, 0.82, 0.86, lx, 0.41, 0, dark);
      box(2.1, 0.06, 0.36, 0, 1.38, -0.28, dark);
      // Oscilloscope + green trace screen + bench PSU + soldering station
      box(0.52, 0.32, 0.32, -0.55, 1.02, -0.18, chrome);
      box(0.32, 0.20, 0.03, -0.60, 1.04, -0.01, new THREE.MeshBasicMaterial({ color: '#22c55e' }));
      box(0.36, 0.26, 0.28, 0.15, 0.99, -0.20, dark);
      box(0.26, 0.20, 0.24, 0.68, 0.96, -0.15, pri);
      box(0.95, 0.02, 0.48, -0.1, 0.87, 0.15, new THREE.MeshStandardMaterial({ color: '#0284c7', roughness: 0.7 }));
    } else if (k === 'holo_drafting_table') {
      box(1.9, 0.14, 1.35, 0, 0.82, 0, dark);
      box(1.1, 0.78, 0.75, 0, 0.39, 0, dark);
      box(1.68, 0.03, 1.14, 0, 0.90, 0, glow);
      // Floating translucent 3D mini-city skyline hologram!
      const holoMat = new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#22d3ee', emissiveIntensity: 1.2, transparent: true, opacity: 0.65 });
      for (const [hx, hz, hh] of [[-0.45, -0.22, 0.46], [0.0, -0.1, 0.68], [0.42, 0.18, 0.38], [-0.2, 0.26, 0.32], [0.35, -0.28, 0.52]]) {
        box(0.22, hh, 0.22, hx, 0.92 + hh / 2, hz, holoMat);
      }
    } else if (k === 'server_rack_blade') {
      box(0.98, 2.18, 1.05, 0, 1.09, 0, dark);
      for (let r = 0; r < 6; r++) {
        box(0.82, 0.07, 1.08, 0, 0.38 + r * 0.28, 0, glow);
      }
    } else if (k === 'sectional_sofa' || k === 'sofa') {
      // (seat, back, the end that turns the corner, a cushion: together they are 2.5 m by 1.8 m, and stand in the
      // middle of the floor space the piece is given, which is what is kept clear around it)
      box(2.5, 0.38, 0.95, 0, 0.22, -0.41, pri);
      box(2.5, 0.52, 0.24, 0, 0.56, -0.77, pri);
      box(0.92, 0.38, 0.85, 0.79, 0.22, 0.47, pri);
      box(0.32, 0.26, 0.32, -0.82, 0.52, -0.39, new THREE.MeshStandardMaterial({ color: '#fde68a', roughness: 0.7 }));
    } else if (k === 'king_platform_bed' || k === 'bed') {
      box(2.3, 0.24, 2.2, 0, 0.12, 0, wood);
      box(2.35, 1.05, 0.16, 0, 0.54, -1.04, wood);
      box(2.05, 0.26, 1.95, 0, 0.36, 0.04, new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.8 }));
      box(2.08, 0.12, 1.32, 0, 0.46, 0.34, pri);
      box(0.72, 0.14, 0.42, -0.52, 0.54, -0.66, chrome);
      box(0.72, 0.14, 0.42, 0.52, 0.54, -0.66, chrome);
    } else if (k === 'espresso_bar') {
      box(2.15, 0.96, 0.84, 0, 0.48, 0, wood);
      box(2.22, 0.07, 0.92, 0, 0.99, 0, chrome);
      box(0.78, 0.44, 0.46, -0.35, 1.24, -0.05, chrome);
      box(0.24, 0.48, 0.26, 0.45, 1.26, -0.08, dark);
    } else if (k === 'dj_synth_booth') {
      box(2.25, 0.98, 0.88, 0, 0.49, 0, dark);
      box(2.10, 0.52, 0.92, 0, 0.55, 0, glow);
      for (const tx of [-0.58, 0.58]) {
        const pl = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.06, 14), chrome);
        pl.position.set(tx, 1.02, 0); g.add(pl);
      }
      box(0.46, 0.08, 0.42, 0, 1.02, 0, dark);
    } else if (k === 'dining_conference_table') {
      box(2.4, 0.09, 1.35, 0, 0.74, 0, wood);
      box(0.36, 0.72, 0.36, -0.7, 0.36, 0, dark);
      box(0.36, 0.72, 0.36, 0.7, 0.36, 0, dark);
      for (const [cx, cz] of [[-0.65, -0.92], [0.65, -0.92], [-0.65, 0.92], [0.65, 0.92]]) {
        box(0.46, 0.44, 0.46, cx, 0.24, cz, dark);
      }
      box(0.48, 0.03, 0.32, 0, 0.80, 0, glow);
    } else if (k === 'bookshelf_curated') {
      box(1.75, 2.05, 0.48, 0, 1.02, 0, wood);
      const bookCols = ['#38bdf8', '#f472b6', '#fbbf24', '#3fb950', '#a855f7'];
      for (let s = 0; s < 4; s++) {
        for (let b = 0; b < 5; b++) {
          box(0.22, 0.32, 0.36, -0.56 + b * 0.28, 0.32 + s * 0.46, 0.04, new THREE.MeshStandardMaterial({ color: bookCols[(s + b) % 5] }));
        }
      }
    } else if (k === 'arcade_cabinet' || k === 'arcade') {
      box(0.88, 1.88, 0.86, 0, 0.94, 0, dark);
      box(0.76, 0.54, 0.08, 0, 1.24, 0.41, glow);
      box(0.82, 0.24, 0.90, 0, 1.72, 0, glow);
    } else if (k === 'gym_power_rack') {
      for (const [px, pz] of [[-0.85, -0.65], [0.85, -0.65], [-0.85, 0.65], [0.85, 0.65]]) box(0.10, 2.15, 0.10, px, 1.07, pz, pri);
      box(2.15, 0.06, 0.06, 0, 1.35, -0.65, chrome);
      for (const wx of [-0.98, 0.98]) {
        const pl = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.12, 14), dark);
        pl.rotation.z = Math.PI / 2; pl.position.set(wx, 1.35, -0.65); g.add(pl);
      }
      box(0.42, 0.42, 1.25, 0, 0.22, 0.15, dark);
    } else if (k === 'aquarium_reef' || k === 'tv') {
      box(1.85, 0.72, 0.68, 0, 0.36, 0, dark);
      const water = new THREE.Mesh(new THREE.BoxGeometry(1.78, 0.78, 0.62), new THREE.MeshStandardMaterial({ color: '#06b6d4', emissive: '#0891b2', emissiveIntensity: 0.85, transparent: true, opacity: 0.72 }));
      water.position.set(0, 1.12, 0); g.add(water);
      box(0.26, 0.28, 0.24, -0.35, 0.92, 0, new THREE.MeshStandardMaterial({ color: '#f472b6' }));
      box(0.22, 0.34, 0.22, 0.35, 0.95, 0, new THREE.MeshStandardMaterial({ color: '#fbbf24' }));
    } else if (k === 'indoor_palm_planter' || k === 'plant') {
      const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.28, 0.56, 12), chrome); pot.position.y = 0.28; g.add(pot);
      const foliage = new THREE.Mesh(new THREE.ConeGeometry(0.62, 1.32, 8), new THREE.MeshStandardMaterial({ color: '#22c55e', roughness: 0.6 }));
      foliage.position.y = 1.12; g.add(foliage);
    } else if (k === 'floor_arc_lamp' || k === 'lamp') {
      const base = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.30, 0.08, 12), chrome); base.position.y = 0.04; g.add(base);
      box(0.06, 1.85, 0.06, -0.18, 0.94, 0, chrome);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.22, 12, 10), glow); bulb.position.set(0.12, 1.82, 0); g.add(bulb);
    } else if (k === 'neon_wall_art' || k === 'whiteboard_wall') {
      box(it.w || 1.9, it.h || 1.1, 0.10, 0, 1.45, 0, k === 'whiteboard_wall' ? chrome : glow);
    } else {
      box(1.5, 0.85, 1.0, 0, 0.43, 0, pri);
    }
    return g;
  }

  // Regional US Biome Scenery, 3D Horizon Relief, Live Local Weather & GPU-Instanced World Details
  let lastHorizonBiomeId = '';
  function rebuildBiomeHorizon(biome) {
    if (!world.horizonGroup || !biome) return;
    if (lastHorizonBiomeId === biome.id && world.horizonGroup.children.length > 0) return;
    lastHorizonBiomeId = biome.id;
    while (world.horizonGroup.children.length) world.horizonGroup.remove(world.horizonGroup.children[0]);
    const hType = biome.horizon_type || 'coastal_bay';
    const baseCol = biome.horizon_color || '#334155';
    const count = 26;
    for (let i = 0; i < count; i++) {
      const ang = (i / count) * Math.PI * 2;
      const dist = 1120 + ((i * 83) % 240);
      const px = Math.cos(ang) * dist, pz = Math.sin(ang) * dist;
      if (hType === 'snow_rockies') {
        const mh = 165 + ((i * 53) % 130), mr = 160 + ((i * 31) % 70);
        const mtn = new THREE.Mesh(new THREE.ConeGeometry(mr, mh, 5), new THREE.MeshStandardMaterial({ color: '#475569', roughness: 0.92 }));
        mtn.position.set(px, mh * 0.44, pz); mtn.rotation.y = ang; world.horizonGroup.add(mtn);
        const capH = mh * 0.36;
        const cap = new THREE.Mesh(new THREE.ConeGeometry(mr * 0.37, capH, 5), new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.65 }));
        cap.position.set(px, mh * 0.44 + mh * 0.33, pz); cap.rotation.y = ang; world.horizonGroup.add(cap);
      } else if (hType === 'desert_mesas') {
        const mh = 72 + ((i * 41) % 68), rt = 75 + ((i * 29) % 55), rb = rt + 55;
        const mesa = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, mh, 6), new THREE.MeshStandardMaterial({ color: i % 2 === 0 ? '#b45309' : '#9a3412', roughness: 0.92 }));
        mesa.position.set(px, mh * 0.45, pz); mesa.rotation.y = ang * 0.7; world.horizonGroup.add(mesa);
        const cap = new THREE.Mesh(new THREE.CylinderGeometry(rt * 0.94, rt, 8, 6), new THREE.MeshStandardMaterial({ color: '#d97706', roughness: 0.88 }));
        cap.position.set(px, mh * 0.90, pz); cap.rotation.y = ang * 0.7; world.horizonGroup.add(cap);
      } else if (hType === 'evergreen_peaks') {
        const mh = 135 + ((i * 47) % 110), mr = 155 + ((i * 23) % 65);
        const pk = new THREE.Mesh(new THREE.ConeGeometry(mr, mh, 6), new THREE.MeshStandardMaterial({ color: i % 3 === 0 ? '#14532d' : '#1e3a2f', roughness: 0.9 }));
        pk.position.set(px, mh * 0.43, pz); world.horizonGroup.add(pk);
        if (i % 6 === 0) {
          const volc = new THREE.Mesh(new THREE.ConeGeometry(mr * 0.4, mh * 0.42, 6), new THREE.MeshStandardMaterial({ color: '#f1f5f9', roughness: 0.7 }));
          volc.position.set(px, mh * 0.74, pz); world.horizonGroup.add(volc);
        }
      } else if (hType === 'golden_hills' || hType === 'rolling_hills') {
        const hh = 52 + ((i * 37) % 48), hr = 175 + ((i * 43) % 80);
        const hill = new THREE.Mesh(new THREE.SphereGeometry(hr, 10, 7, 0, Math.PI * 2, 0, Math.PI * 0.5),
          new THREE.MeshStandardMaterial({ color: hType === 'golden_hills' ? (i % 2 ? '#a1885c' : '#85754e') : (i % 2 ? '#4d7c0f' : '#3f6212'), roughness: 0.92 }));
        hill.scale.set(1.2, hh / hr, 0.9);
        hill.position.set(px, -2, pz); world.horizonGroup.add(hill);
      } else {
        // Coastal bay / Great Lakes / Metro harbor water shelf + barrier islands & distant skyline silhouettes
        if (i === 0) {
          const bayRing = new THREE.Mesh(
            new THREE.RingGeometry(940, 1850, 32),
            new THREE.MeshStandardMaterial({ color: baseCol || '#0284c7', roughness: 0.18, metalness: 0.62 })
          );
          bayRing.rotation.x = -Math.PI / 2;
          bayRing.position.y = 0.14;
          world.horizonGroup.add(bayRing);
        }
        if (i % 2 === 0) {
          const sh = hType === 'metro_harbor' ? (55 + (i * 19) % 85) : (16 + (i * 11) % 24);
          const sw = hType === 'metro_harbor' ? 42 : 110;
          const isl = new THREE.Mesh(
            new THREE.BoxGeometry(sw, sh, sw * 0.8),
            new THREE.MeshStandardMaterial({ color: hType === 'metro_harbor' ? '#1e293b' : '#2f5e38', roughness: 0.8 })
          );
          isl.position.set(px, sh * 0.45, pz); world.horizonGroup.add(isl);
        }
      }
    }
  }

  function applyBiomeScenery(biome) {
    if (!biome || !biome.id) return;
    const prevId = world.activeBiome && world.activeBiome.id;
    const prevPreset = world.activeBiome && world.activeBiome.scenery_preset;
    world.activeBiome = biome;
    if (biome.scenery_preset) world.sceneryOverride = biome.scenery_preset;
    if (world.groundMesh && world.groundMesh.material && (prevId !== biome.id || !world.groundMesh.userData.biomeApplied)) {
      world.groundMesh.material.map = makeBiomeGroundTex(biome, 420, 420);
      world.groundMesh.material.needsUpdate = true;
      world.groundMesh.userData.biomeApplied = biome.id;
    }
    if (prevId && (prevId !== biome.id || prevPreset !== biome.scenery_preset)) {
      lastHorizonBiomeId = '';
      rebuildCanonicalVenues();
      world.dynamicSig = '';
      world.propsSig = '';
      rebuildDynamicSceneObjects();
    }
    rebuildBiomeHorizon(biome);
  }

  function applyLiveRegionalWeather(liveWx) {
    if (!liveWx || typeof liveWx !== 'object') return;
    world.liveWeather = liveWx;
    if (world.autoRegionalWeather) {
      const nextW = liveWx.weather_mode || 'clear';
      if (typeof liveWx.road_wetness === 'number' && world.graphics) {
        world.graphics.road_wetness = liveWx.road_wetness;
      }
      if (world.weather !== nextW) {
        world.weather = nextW;
      }
      applyWeatherLighting();
    }
  }

  // GPU-Instanced W-Beam Steel Guardrails, Steel I-Posts & Concrete Jersey Highway Barriers (3 draw calls per chunk!)
  function addInstancedGuardrails(grp, guardrails, chunkKey) {
    const list = guardrails || [];
    if (!list.length) return;
    const wBeams = list.filter((g) => g.kind !== 'jersey_barrier');
    const jerseys = list.filter((g) => g.kind === 'jersey_barrier');
    const dummy = new THREE.Object3D();

    if (wBeams.length) {
      const galvMat = new THREE.MeshStandardMaterial({ color: '#cbd5e1', metalness: 0.76, roughness: 0.30 });
      const postMat = new THREE.MeshStandardMaterial({ color: '#64748b', metalness: 0.70, roughness: 0.38 });
      const reflMat = new THREE.MeshStandardMaterial({ color: '#fbbf24', emissive: '#f59e0b', emissiveIntensity: 0.75, roughness: 0.25 });

      const railLower = new THREE.InstancedMesh(new THREE.BoxGeometry(0.11, 0.14, 1.0), galvMat, wBeams.length);
      const railUpper = new THREE.InstancedMesh(new THREE.BoxGeometry(0.12, 0.13, 1.0), galvMat, wBeams.length);
      const reflMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.15, 0.10, 0.22), reflMat, wBeams.length);

      let totalPosts = 0;
      wBeams.forEach((gr) => { totalPosts += Math.max(2, Math.min(8, Math.floor((Number(gr.length_m) || 12) / 3.2) + 1)); });
      const postMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.13, 0.80, 0.13), postMat, totalPosts);

      let pIdx = 0;
      wBeams.forEach((gr, idx) => {
        const len = Math.max(3.0, Number(gr.length_m) || 12.0);
        const yaw = ((Number(gr.yaw_deg) || 0) * Math.PI) / 180;
        const gy = getStandHeight(gr.x, gr.z);
        const gPitch = getTerrainSlopePitch(gr.x, gr.z, yaw, len * 0.45);
        dummy.rotation.order = 'YXZ';
        dummy.position.set(gr.x, gy + 0.54, gr.z);
        dummy.rotation.set(gPitch, yaw, 0);
        dummy.scale.set(1, 1, len);
        dummy.updateMatrix();
        railLower.setMatrixAt(idx, dummy.matrix);

        dummy.position.set(gr.x, gy + 0.71, gr.z);
        dummy.updateMatrix();
        railUpper.setMatrixAt(idx, dummy.matrix);

        dummy.position.set(gr.x, gy + 0.74, gr.z);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        reflMesh.setMatrixAt(idx, dummy.matrix);

        const nPosts = Math.max(2, Math.min(8, Math.floor(len / 3.2) + 1));
        const ux = Math.sin(yaw), uz = Math.cos(yaw);
        for (let k = 0; k < nPosts && pIdx < totalPosts; k++) {
          const off = -len * 0.46 + (len * 0.92) * (k / Math.max(1, nPosts - 1));
          const pxP = gr.x + ux * off, pzP = gr.z + uz * off;
          const pyP = getStandHeight(pxP, pzP);
          dummy.position.set(pxP, pyP + 0.40, pzP);
          dummy.rotation.set(0, yaw, 0);
          dummy.scale.set(1, 1, 1);
          dummy.updateMatrix();
          postMesh.setMatrixAt(pIdx++, dummy.matrix);
        }
        const halfL = len * 0.48;
        addSegmentCollider(
          gr.x - ux * halfL, gr.z - uz * halfL,
          gr.x + ux * halfL, gr.z + uz * halfL,
          0.42, 'earth',
          {
            kind: 'guardrail',
            label: 'W-Beam Steel Guardrail',
            chunkKey,
            hp: 85,
            passWhenDestroyed: true,
            onHit(col, pushX, pushZ) {
              const bend = Math.min(1.0, col.damage / 85);
              const dObj = new THREE.Object3D();
              dObj.rotation.order = 'YXZ';
              dObj.position.set(gr.x + pushX * 0.45 * bend, gy + 0.54 - 0.24 * bend, gr.z + pushZ * 0.45 * bend);
              dObj.rotation.set(gPitch + pushZ * 0.55 * bend, yaw + 0.14 * bend, -pushX * 0.55 * bend);
              dObj.scale.set(1 + 0.35 * bend, 1 - 0.25 * bend, len * (1 - 0.06 * bend));
              dObj.updateMatrix();
              railLower.setMatrixAt(idx, dObj.matrix);
              dObj.position.y = gy + 0.71 - 0.30 * bend;
              dObj.updateMatrix();
              railUpper.setMatrixAt(idx, dObj.matrix);
              railLower.instanceMatrix.needsUpdate = true;
              railUpper.instanceMatrix.needsUpdate = true;
            },
          }
        );
      });
      railLower.castShadow = true; railUpper.castShadow = true;
      railLower.instanceMatrix.needsUpdate = true;
      railUpper.instanceMatrix.needsUpdate = true;
      reflMesh.instanceMatrix.needsUpdate = true;
      postMesh.instanceMatrix.needsUpdate = true;
      grp.add(railLower); grp.add(railUpper); grp.add(reflMesh); grp.add(postMesh);
    }

    if (jerseys.length) {
      const concMat = new THREE.MeshStandardMaterial({ color: '#94a3b8', roughness: 0.86, metalness: 0.06 });
      const baseBar = new THREE.InstancedMesh(new THREE.BoxGeometry(0.62, 0.34, 1.0), concMat, jerseys.length);
      const topBar = new THREE.InstancedMesh(new THREE.BoxGeometry(0.28, 0.56, 1.0), concMat, jerseys.length);
      jerseys.forEach((jb, idx) => {
        const len = Math.max(4.0, Number(jb.length_m) || 14.0);
        const yaw = ((Number(jb.yaw_deg) || 0) * Math.PI) / 180;
        const ux = Math.sin(yaw), uz = Math.cos(yaw);
        const jy = getStandHeight(jb.x, jb.z);
        const jPitch = getTerrainSlopePitch(jb.x, jb.z, yaw, len * 0.45);
        dummy.rotation.order = 'YXZ';
        dummy.position.set(jb.x, jy + 0.17, jb.z);
        dummy.rotation.set(jPitch, yaw, 0);
        dummy.scale.set(1, 1, len);
        dummy.updateMatrix();
        baseBar.setMatrixAt(idx, dummy.matrix);

        dummy.position.set(jb.x, jy + 0.60, jb.z);
        dummy.updateMatrix();
        topBar.setMatrixAt(idx, dummy.matrix);
        const halfL = len * 0.48;
        addSegmentCollider(
          jb.x - ux * halfL, jb.z - uz * halfL,
          jb.x + ux * halfL, jb.z + uz * halfL,
          0.52, 'earth',
          {
            kind: 'jersey_barrier',
            label: 'Concrete Jersey Barrier',
            chunkKey,
            hp: 160,
            onHit(col, pushX, pushZ) {
              const shift = Math.min(0.6, (col.damage / 160) * 0.45);
              const dObj = new THREE.Object3D();
              dObj.rotation.order = 'YXZ';
              dObj.position.set(jb.x + pushX * shift, jy + 0.17, jb.z + pushZ * shift);
              dObj.rotation.set(jPitch, yaw + shift * 0.12, 0);
              dObj.scale.set(1, 1, len);
              dObj.updateMatrix();
              baseBar.setMatrixAt(idx, dObj.matrix);
              dObj.position.y = jy + 0.60;
              dObj.updateMatrix();
              topBar.setMatrixAt(idx, dObj.matrix);
              baseBar.instanceMatrix.needsUpdate = true;
              topBar.instanceMatrix.needsUpdate = true;
            },
          }
        );
      });
      baseBar.castShadow = true; topBar.castShadow = true;
      baseBar.instanceMatrix.needsUpdate = true;
      topBar.instanceMatrix.needsUpdate = true;
      grp.add(baseBar); grp.add(topBar);
    }
  }

  // GPU-Instanced MUTCD Continental Zebra Crosswalk Bars (1 draw call per chunk!)
  function addInstancedCrosswalks(grp, crosswalks) {
    const list = crosswalks || [];
    if (!list.length) return;
    let totalBars = 0;
    list.forEach((cw) => { totalBars += Math.max(3, Math.min(10, Math.floor((Number(cw.width_m) || 8.0) / 1.25))); });
    if (!totalBars) return;
    const cwMat = new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.55 });
    const barsMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.52, 0.018, 2.65), cwMat, totalBars);
    const dummy = new THREE.Object3D();
    let bIdx = 0;
    list.forEach((cw) => {
      const w = Math.max(5.0, Number(cw.width_m) || 8.0);
      const yaw = ((Number(cw.yaw_deg) || 0) * Math.PI) / 180;
      const nx = -Math.cos(yaw), nz = Math.sin(yaw);
      const nBars = Math.max(3, Math.min(10, Math.floor(w / 1.25)));
      for (let k = 0; k < nBars && bIdx < totalBars; k++) {
        const off = -w * 0.42 + (w * 0.84) * (k / Math.max(1, nBars - 1));
        const bxC = cw.x + nx * off, bzC = cw.z + nz * off;
        const byC = getStandHeight(bxC, bzC);
        const bPitch = getTerrainSlopePitch(bxC, bzC, yaw, 1.3);
        dummy.rotation.order = 'YXZ';
        dummy.position.set(bxC, byC + 0.035, bzC);
        dummy.rotation.set(bPitch, yaw, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        barsMesh.setMatrixAt(bIdx++, dummy.matrix);
      }
    });
    barsMesh.receiveShadow = true;
    barsMesh.instanceMatrix.needsUpdate = true;
    grp.add(barsMesh);
  }

  // GPU-Instanced Native US Regional Flora (Palms, Conifers, Oaks/Maples/Aspens, Saguaro Cacti, Hedges & Boulders!)
  function addInstancedFlora(grp, floraList, chunkKey) {
    const list = floraList || [];
    if (!list.length) return;
    const dummy = new THREE.Object3D();
    const col = new THREE.Color();

    const palms = [], conifers = [], deciduous = [], saguaros = [], shrubs = [], boulders = [];
    list.forEach((f) => {
      const sp = f.species || 'live_oak';
      if (sp.includes('palm')) palms.push(f);
      else if (sp === 'douglas_fir' || sp === 'red_cedar' || sp === 'ponderosa_pine') conifers.push(f);
      else if (sp === 'saguaro_cactus') saguaros.push(f);
      else if (sp.includes('hedge') || sp.includes('fern') || sp.includes('agave') || sp.includes('grass')) shrubs.push(f);
      else if (sp.includes('boulder') || sp.includes('outcrop')) boulders.push(f);
      else deciduous.push(f);
    });

    if (palms.length) {
      const trunkMesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.13, 0.24, 5.4, 7), new THREE.MeshStandardMaterial({ color: '#8c735b', roughness: 0.9 }), palms.length);
      const frondMesh = new THREE.InstancedMesh(new THREE.ConeGeometry(0.55, 2.7, 5), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.72 }), palms.length * 6);
      let fi = 0;
      palms.forEach((p, i) => {
        const sc = Number(p.scale) || 1.0;
        const gy = getGroundHeight(p.x, p.z);
        dummy.position.set(p.x, gy + 2.65 * sc, p.z);
        dummy.rotation.set(0.05, p.rot || 0, 0.04);
        dummy.scale.set(sc, sc, sc);
        dummy.updateMatrix();
        trunkMesh.setMatrixAt(i, dummy.matrix);
        col.set(p.species === 'fan_palm' ? '#3f7d3a' : '#2e8540');
        for (let k = 0; k < 6; k++) {
          const a = (p.rot || 0) + (k * Math.PI) / 3;
          dummy.position.set(p.x + Math.cos(a) * 0.95 * sc, gy + 5.25 * sc, p.z + Math.sin(a) * 0.95 * sc);
          dummy.rotation.set(Math.sin(a) * 1.12, a, -Math.cos(a) * 1.12);
          dummy.scale.set(sc * 0.85, sc, sc * 0.35);
          dummy.updateMatrix();
          frondMesh.setMatrixAt(fi, dummy.matrix);
          frondMesh.setColorAt(fi, col);
          fi++;
        }
        const frondBase = i * 6;
        addCollider(p.x, p.z, 0.85, 0.85, 'earth', {
          kind: 'tree', label: 'Palm Tree', chunkKey, hp: 70, passWhenDestroyed: true,
          onHit(c, px, pz) {
            const tilt = Math.min(1.38, (c.damage / 70) * 1.38);
            const dObj = new THREE.Object3D();
            dObj.position.set(p.x + px * tilt * 1.4, gy + Math.max(0.35, 2.65 * sc * Math.cos(tilt)), p.z + pz * tilt * 1.4);
            dObj.rotation.set(pz * tilt, p.rot || 0, -px * tilt);
            dObj.scale.set(sc, sc, sc);
            dObj.updateMatrix();
            trunkMesh.setMatrixAt(i, dObj.matrix);
            trunkMesh.instanceMatrix.needsUpdate = true;
            if (c.destroyed) {
              dObj.scale.set(0.01, 0.01, 0.01); dObj.updateMatrix();
              for (let fk = 0; fk < 6; fk++) frondMesh.setMatrixAt(frondBase + fk, dObj.matrix);
              frondMesh.instanceMatrix.needsUpdate = true;
            }
          },
        });
      });
      trunkMesh.castShadow = true; frondMesh.castShadow = true;
      trunkMesh.instanceMatrix.needsUpdate = true;
      frondMesh.instanceMatrix.needsUpdate = true;
      if (frondMesh.instanceColor) frondMesh.instanceColor.needsUpdate = true;
      grp.add(trunkMesh); grp.add(frondMesh);
    }

    if (conifers.length) {
      const trMesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.16, 0.28, 2.6, 6), new THREE.MeshStandardMaterial({ color: '#5c4028', roughness: 0.92 }), conifers.length);
      const tier1 = new THREE.InstancedMesh(new THREE.ConeGeometry(1.75, 3.2, 7), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.82 }), conifers.length);
      const tier2 = new THREE.InstancedMesh(new THREE.ConeGeometry(1.32, 2.8, 7), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.82 }), conifers.length);
      const tier3 = new THREE.InstancedMesh(new THREE.ConeGeometry(0.88, 2.3, 7), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.82 }), conifers.length);
      conifers.forEach((c, i) => {
        const sc = Number(c.scale) || 1.0;
        const gy = getGroundHeight(c.x, c.z);
        const hex = c.species === 'ponderosa_pine' ? '#2d5a34' : c.species === 'red_cedar' ? '#1f4d2e' : '#1b4332';
        col.set(hex);
        dummy.rotation.set(0, c.rot || 0, 0);
        dummy.scale.set(sc, sc, sc);
        dummy.position.set(c.x, gy + 1.3 * sc, c.z); dummy.updateMatrix(); trMesh.setMatrixAt(i, dummy.matrix);
        dummy.position.set(c.x, gy + 3.2 * sc, c.z); dummy.updateMatrix(); tier1.setMatrixAt(i, dummy.matrix); tier1.setColorAt(i, col);
        dummy.position.set(c.x, gy + 4.9 * sc, c.z); dummy.updateMatrix(); tier2.setMatrixAt(i, dummy.matrix); tier2.setColorAt(i, col);
        dummy.position.set(c.x, gy + 6.4 * sc, c.z); dummy.updateMatrix(); tier3.setMatrixAt(i, dummy.matrix); tier3.setColorAt(i, col);
        addCollider(c.x, c.z, 0.95, 0.95, 'earth', {
          kind: 'tree', label: 'Pine Tree', chunkKey, hp: 85, passWhenDestroyed: true,
          onHit(colObj, px, pz) {
            const tilt = Math.min(1.35, (colObj.damage / 85) * 1.35);
            const dObj = new THREE.Object3D();
            dObj.rotation.set(pz * tilt, c.rot || 0, -px * tilt);
            dObj.scale.set(sc, sc, sc);
            [[trMesh, 1.3], [tier1, 3.2], [tier2, 4.9], [tier3, 6.4]].forEach(([m, h0]) => {
              dObj.position.set(c.x + px * Math.sin(tilt) * h0 * sc, gy + Math.max(0.35, Math.cos(tilt) * h0 * sc), c.z + pz * Math.sin(tilt) * h0 * sc);
              dObj.updateMatrix(); m.setMatrixAt(i, dObj.matrix); m.instanceMatrix.needsUpdate = true;
            });
          },
        });
      });
      tier1.castShadow = true; tier2.castShadow = true;
      [trMesh, tier1, tier2, tier3].forEach((m) => {
        m.instanceMatrix.needsUpdate = true;
        if (m.instanceColor) m.instanceColor.needsUpdate = true;
        grp.add(m);
      });
    }

    if (deciduous.length) {
      const trMesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.18, 0.28, 2.7, 6), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.9 }), deciduous.length);
      const crMain = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(1.85, 1), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.78 }), deciduous.length);
      const crSub = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(1.25, 0), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.78 }), deciduous.length);
      deciduous.forEach((t, i) => {
        const sc = Number(t.scale) || 1.0;
        const gy = getGroundHeight(t.x, t.z);
        const sp = t.species || 'live_oak';
        const barkHex = sp === 'quaking_aspen' ? '#e2e8f0' : sp === 'palo_verde' ? '#657a3b' : '#5c432c';
        const leafHex = sp === 'red_maple' ? (i % 3 === 0 ? '#c2410c' : '#3a7d34')
          : sp === 'sugar_maple' ? (i % 3 === 0 ? '#d97706' : '#4a8538')
          : sp === 'quaking_aspen' ? (i % 2 === 0 ? '#eab308' : '#65a30d')
          : sp === 'crape_myrtle' ? (i % 2 === 0 ? '#db2777' : '#3f803d')
          : sp === 'palo_verde' ? '#84a93c'
          : '#2e6f34';
        dummy.rotation.set(0, t.rot || 0, 0);
        dummy.scale.set(sc, sc, sc);
        dummy.position.set(t.x, gy + 1.35 * sc, t.z); dummy.updateMatrix();
        trMesh.setMatrixAt(i, dummy.matrix); trMesh.setColorAt(i, col.set(barkHex));

        dummy.position.set(t.x, gy + 3.55 * sc, t.z);
        dummy.scale.set(sc * (sp.includes('oak') ? 1.22 : 0.98), sc * 0.92, sc * (sp.includes('oak') ? 1.22 : 0.98));
        dummy.updateMatrix();
        crMain.setMatrixAt(i, dummy.matrix); crMain.setColorAt(i, col.set(leafHex));

        dummy.position.set(t.x + 0.85 * sc, gy + 3.25 * sc, t.z + 0.55 * sc);
        dummy.scale.set(sc, sc * 0.85, sc);
        dummy.updateMatrix();
        crSub.setMatrixAt(i, dummy.matrix); crSub.setColorAt(i, col.set(leafHex));
        addCollider(t.x, t.z, 0.95, 0.95, 'earth', {
          kind: 'tree', label: (t.species || 'Oak Tree').replace(/_/g, ' '), chunkKey, hp: 90, passWhenDestroyed: true,
          onHit(colObj, px, pz) {
            const tilt = Math.min(1.32, (colObj.damage / 90) * 1.32);
            const dObj = new THREE.Object3D();
            dObj.rotation.set(pz * tilt, t.rot || 0, -px * tilt);
            dObj.scale.set(sc, sc, sc);
            dObj.position.set(t.x + px * Math.sin(tilt) * 1.35 * sc, gy + Math.max(0.35, Math.cos(tilt) * 1.35 * sc), t.z + pz * Math.sin(tilt) * 1.35 * sc);
            dObj.updateMatrix(); trMesh.setMatrixAt(i, dObj.matrix); trMesh.instanceMatrix.needsUpdate = true;
            dObj.position.set(t.x + px * Math.sin(tilt) * 3.55 * sc, gy + Math.max(0.75, Math.cos(tilt) * 3.55 * sc), t.z + pz * Math.sin(tilt) * 3.55 * sc);
            dObj.updateMatrix(); crMain.setMatrixAt(i, dObj.matrix); crSub.setMatrixAt(i, dObj.matrix);
            crMain.instanceMatrix.needsUpdate = true; crSub.instanceMatrix.needsUpdate = true;
          },
        });
      });
      crMain.castShadow = true;
      [trMesh, crMain, crSub].forEach((m) => {
        m.instanceMatrix.needsUpdate = true;
        if (m.instanceColor) m.instanceColor.needsUpdate = true;
        grp.add(m);
      });
    }

    if (saguaros.length) {
      const cacMat = new THREE.MeshStandardMaterial({ color: '#3b6e3c', roughness: 0.78 });
      const stem = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.24, 0.28, 4.4, 8), cacMat, saguaros.length);
      const armL = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.16, 0.18, 1.65, 7), cacMat, saguaros.length);
      const armR = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.15, 0.17, 1.35, 7), cacMat, saguaros.length);
      saguaros.forEach((s, i) => {
        const sc = Number(s.scale) || 1.0;
        const gy = getGroundHeight(s.x, s.z);
        const r = s.rot || 0;
        dummy.position.set(s.x, gy + 2.2 * sc, s.z);
        dummy.rotation.set(0, r, 0);
        dummy.scale.set(sc, sc, sc);
        dummy.updateMatrix();
        stem.setMatrixAt(i, dummy.matrix);

        dummy.position.set(s.x + Math.cos(r) * 0.52 * sc, gy + 2.65 * sc, s.z + Math.sin(r) * 0.52 * sc);
        dummy.rotation.set(0, r, -0.22);
        dummy.updateMatrix();
        armL.setMatrixAt(i, dummy.matrix);

        dummy.position.set(s.x - Math.cos(r) * 0.48 * sc, gy + 2.15 * sc, s.z - Math.sin(r) * 0.48 * sc);
        dummy.rotation.set(0, r, 0.22);
        dummy.updateMatrix();
        armR.setMatrixAt(i, dummy.matrix);
        addCollider(s.x, s.z, 0.85, 0.85, 'earth', { kind: 'tree', label: 'Saguaro Cactus', chunkKey, hp: 65, passWhenDestroyed: true });
      });
      stem.castShadow = true;
      [stem, armL, armR].forEach((m) => { m.instanceMatrix.needsUpdate = true; grp.add(m); });
    }

    if (shrubs.length) {
      const shMesh = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(0.75, 0), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.84 }), shrubs.length);
      shrubs.forEach((sh, i) => {
        const sc = Number(sh.scale) || 0.9;
        const gy = getGroundHeight(sh.x, sh.z);
        const sp = sh.species || 'boxwood_hedge';
        const hex = sp === 'agave_cluster' ? '#4d7c6f' : sp === 'prairie_grass' ? '#849b45' : sp === 'hibiscus_hedge' ? '#2f7a38' : '#285e2e';
        dummy.position.set(sh.x, gy + 0.42 * sc, sh.z);
        dummy.rotation.set(0, sh.rot || 0, 0);
        dummy.scale.set(sc * (sp.includes('hedge') ? 1.45 : 1.0), sc * 0.68, sc * 0.92);
        dummy.updateMatrix();
        shMesh.setMatrixAt(i, dummy.matrix);
        shMesh.setColorAt(i, col.set(hex));
      });
      shMesh.instanceMatrix.needsUpdate = true;
      if (shMesh.instanceColor) shMesh.instanceColor.needsUpdate = true;
      grp.add(shMesh);
    }

    if (boulders.length) {
      const rkMesh = new THREE.InstancedMesh(new THREE.DodecahedronGeometry(0.95, 0), new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.94 }), boulders.length);
      boulders.forEach((rk, i) => {
        const sc = Number(rk.scale) || 1.0;
        const gy = getGroundHeight(rk.x, rk.z);
        const sp = rk.species || 'alpine_boulder';
        const hex = sp === 'desert_boulder' ? '#b45d38' : sp === 'limestone_outcrop' ? '#d6cfc2' : sp === 'moss_boulder' ? '#4b5e4d' : '#787f87';
        dummy.position.set(rk.x, gy + 0.42 * sc, rk.z);
        dummy.rotation.set((rk.rot || 0) * 0.5, rk.rot || 0, 0.2);
        dummy.scale.set(sc * 1.25, sc * 0.68, sc * 1.05);
        dummy.updateMatrix();
        rkMesh.setMatrixAt(i, dummy.matrix);
        rkMesh.setColorAt(i, col.set(hex));
        addCollider(rk.x, rk.z, 1.45 * sc, 1.35 * sc, 'earth', { kind: 'boulder', label: 'Roadside Boulder', chunkKey, hp: 180 });
      });
      rkMesh.castShadow = true;
      rkMesh.instanceMatrix.needsUpdate = true;
      if (rkMesh.instanceColor) rkMesh.instanceColor.needsUpdate = true;
      grp.add(rkMesh);
    }
  }

  function roadMaterialsFor(biome) {
    // one set of road materials for each pair of colours, shared by every chunk
    const tarCol = paler(biome.asphalt_color || '#1e2430', 0.33), bedCol = biome.sidewalk_color || '#94a3b8';
    const key = tarCol + '|' + bedCol;
    if (!world.roadMatSets) world.roadMatSets = {};
    if (!world.roadMatSets[key]) {
      // each layer is drawn in front of the one below it wherever the two are too close for the depth buffer to tell
      const over = (mat, n) => { mat.polygonOffset = true; mat.polygonOffsetFactor = -n; mat.polygonOffsetUnits = -n; return mat; };
      const tar = over(new THREE.MeshStandardMaterial({ color: tarCol, roughness: 0.60, metalness: 0.18 }), 2);
      // Pavement never lies on a carriageway. Each road stands at the height of the ground under its own middle
      // line, so where two meet, the pavement of one can stand a little higher than the carriageway of the other.
      // The carriageways are therefore drawn first and mark every pixel they fill (the stencil); the pavement is
      // drawn after them and leaves those pixels alone. `buildChunkRoadGroup` sets the order they are drawn in.
      tar.stencilWrite = true; tar.stencilRef = 1; tar.stencilFunc = THREE.AlwaysStencilFunc; tar.stencilZPass = THREE.ReplaceStencilOp;
      const bed = new THREE.MeshStandardMaterial({ color: bedCol, roughness: 0.85, metalness: 0.04 });
      bed.stencilWrite = true; bed.stencilRef = 1; bed.stencilFunc = THREE.NotEqualStencilFunc;
      world.roadMaterials.push(tar);
      world.roadMatSets[key] = {
        bed,
        tar,
        mid: over(new THREE.MeshBasicMaterial({ color: '#eab308' }), 4),
        lanes: over(new THREE.MeshBasicMaterial({ color: '#e5e7eb' }), 4),
      };
    }
    return world.roadMatSets[key];
  }

  // every chunk's carriageways, then every chunk's pavement, then the paint (see `roadMaterialsFor`)
  const ROAD_DRAW_ORDER = { tar: 1, bed: 2, mid: 3, lanes: 3 };

  function buildChunkRoadGroup(chunk, biome, chunkGrp) {
    const mats = roadMaterialsFor(biome || chunk.biome || world.activeBiome || {});
    const missesBefore = world.demMisses || 0;
    const arr = chunkRoadArrays(chunk.roads, getTerrainHeight);
    const rg = new THREE.Group();
    ['bed', 'tar', 'mid', 'lanes'].forEach((k) => {
      if (!arr[k].idx.length) return;
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.Float32BufferAttribute(arr[k].pos, 3));
      geo.setIndex(arr[k].idx);
      geo.computeVertexNormals();
      const mesh = new THREE.Mesh(geo, mats[k]);
      mesh.receiveShadow = true;
      mesh.renderOrder = ROAD_DRAW_ORDER[k];
      rg.add(mesh);
    });
    chunkGrp.userData.roadGroup = rg;
    chunkGrp.userData.roadTops = roadTopIndex(arr.tops);
    world.roadTopsNew = chunkGrp.userData.roadTops;      // asked from now on, though the chunk is not among the loaded ones yet
    world.groundRev = (world.groundRev || 0) + 1;
    world.roadTops = null;
    chunkGrp.userData.roadsDrawn = arr.drawn;
    // some of it stood on ground that is not here yet: it is set down again when more ground arrives
    chunkGrp.userData.roadsOffGround = (world.demMisses || 0) > missesBefore;
    chunkGrp.userData.roadsEpoch = world.demEpoch || 0;
    return rg;
  }

  function reseatRoadsSoon() {
    // After chunks arrive: the roads of a chunk that ran on past the ground loaded then are drawn again on the
    // ground loaded now, so a road does not step up or down where two chunks meet.
    clearTimeout(world._roadReseatTimer);
    world._roadReseatTimer = setTimeout(() => {
      Object.values(world.loadedChunks || {}).forEach((cg) => {
        const u = cg && cg.userData;
        if (!u || !u.roadsOffGround || !u.chunkData || u.roadsEpoch === (world.demEpoch || 0)) return;
        if (u.roadGroup) {
          cg.remove(u.roadGroup);
          u.roadGroup.children.forEach((m) => { if (m.geometry) m.geometry.dispose(); });
        }
        cg.add(buildChunkRoadGroup(u.chunkData, u.chunkData.biome || world.activeBiome || {}, cg));
        world.roadsReseated = (world.roadsReseated || 0) + 1;
      });
    }, 350);
  }

  function freeChunkShapes(grp) {
    // Gives the graphics card back what a block's own shapes took. (A shape some other block also uses is simply
    // sent again when it is next drawn; the shapes of the cars are everybody's and are left alone.)
    const walk = (o) => {
      if (o.userData && o.userData.carParts) return;
      if (o.isInstancedMesh) o.dispose();
      if (o.geometry && !(o.userData && o.userData.shared) && o.geometry !== world.lampPoolGeo) o.geometry.dispose();
      o.children.forEach(walk);
    };
    walk(grp);
  }

  // Blocks this many squares from the one under the view, and more, are taken down again: they are out of sight
  // (`lodCut1`), and a long walk or drive would otherwise go on adding to what is held and stepped for ever.
  const CHUNKS_KEPT_BEYOND = 2;
  function dropFarChunks(ix, iz, ring) {
    const gone = Object.keys(world.loadedChunks || {}).filter((k) => {
      const g = world.loadedChunks[k], c = g && g.userData && g.userData.centerXZ;
      return c && Math.max(Math.abs(c[0] / 320 - ix), Math.abs(c[1] / 320 - iz)) > ring + CHUNKS_KEPT_BEYOND;
    });
    gone.forEach(removeLoadedEarthChunk);
    return gone.length;
  }

  function removeLoadedEarthChunk(chunkKey) {
    world.roadTopsNew = null; world.roadTops = null;
    world.groundRev = (world.groundRev || 0) + 1;
    const oldGrp = world.loadedChunks[chunkKey];
    if (oldGrp && world.earthGroup) {
      world.earthGroup.remove(oldGrp);
      disposeBaked(oldGrp);
      freeChunkShapes(oldGrp);
    }
    delete world.loadedChunks[chunkKey];
    if (world.loadedChunkDigests) delete world.loadedChunkDigests[chunkKey];    // (or the PC would say it has not changed, and not send it)
    if (world.demChunks) delete world.demChunks[chunkKey];
    if (world.groundNets) delete world.groundNets[chunkKey];
    Object.entries(world.landShared || {}).forEach(([id, land]) => { land.from.delete(chunkKey); if (!land.from.size) delete world.landShared[id]; });
    world.earthColliders = (world.earthColliders || []).filter((c) => c.chunkKey !== chunkKey);
    world.earthFloors = (world.earthFloors || []).filter((f) => f.chunkKey !== chunkKey);
    world.streamedCars = (world.streamedCars || []).filter((c) => !String(c.id).startsWith(chunkKey + '_'));
    if (world.madeUpWaterSquares) delete world.madeUpWaterSquares[chunkKey];
    delete world.streetObjectCounts[chunkKey];
    delete world.landCounts[chunkKey];
    // Its roads leave the network, and so do the cars that are on them at that moment.
    world.trafficNet.lanes = world.trafficNet.lanes.filter((l) => l.chunkKey !== chunkKey);
    world.trafficNet.signalSpots = (world.trafficNet.signalSpots || []).filter((s) => s[2] !== chunkKey);
    world.trafficNet.cells = null;
    world.chunkTraffic = (world.chunkTraffic || []).filter((t) => {
      if (t.lane && t.lane.chunkKey !== chunkKey) return true;
      if (t.mesh && t.mesh.parent) t.mesh.parent.remove(t.mesh);
      t.gone = true;
      return false;
    });
    world.beacons = (world.beacons || []).filter((b) => !b.car || !b.car.gone);
    world.passers = (world.passers || []).filter((p) => {
      if (p.lane && p.lane.chunkKey !== chunkKey) return true;
      dropPasserFigure(p);
      return false;
    });
  }

  function cityHourNow() {
    // the hour in the town itself: by the sun where the town is (or the hour this view has been asked to show)
    if (Number.isFinite(world.shownHour)) return world.shownHour;
    return cityHourAt(Date.now(), Number((world.geoAnchor && world.geoAnchor.origin_lon) ?? -80.1918));
  }

  function showTownAtHour(hour) {
    // Looks at the town as it is at another hour of its day, in this view only (nothing is sent to the PC): the
    // light, the lamps and who is out all follow. With no hour, back to the town's own clock.
    world.shownHour = hour === null || hour === undefined || !Number.isFinite(Number(hour)) ? null : ((Number(hour) % 24) + 24) % 24;
    world.cityTick = 99;                                          // who is out is looked at again straight away
    return applyCityLook(true);
  }

  function townNow() {
    // what the cars and the people on foot go by at this moment: the clock on the wall (the signals and the
    // police calls keep to it, so every view shows the same), how wet it is, and the sirens that are going
    const ms = townClock();
    if (!world.town || world.town.ms !== ms) world.town = { ms, wet: cityWet(weatherNow()), sirens: trafficSirens(world.chunkTraffic || [], ms) };
    return world.town;
  }

  function townClock() {
    // the time the town goes by: this device's clock, put right by the manager's (two screens whose clocks are a
    // second apart then still show the same traffic light)
    return Date.now() + ((world.townShare && world.townShare.skew) || 0);
  }

  function addTrafficCar(car) {
    // gives a car of the town's traffic its mesh and puts it among the cars of this view
    const beaconsWere = world.beacons.length;
    const tm = buildVehicleMesh(car.color, car.classId === 'police_cruiser', car.classId);
    if (world.beacons.length > beaconsWere) world.beacons[world.beacons.length - 1].car = car;   // its lights go only while it is on a call
    tm.rotation.order = 'YXZ';
    tm.position.set(car.px, getStandHeight(car.px, car.pz) + 0.10, car.pz);
    tm.rotation.set(0, car.yaw, 0);
    tm.visible = !car.off;
    world.trafficGroup.add(tm);
    car.mesh = tm;
    world.chunkTraffic.push(car);
  }

  function stepTownShare(dt) {
    // every two seconds: tells the manager this view is open; when it leads and another view is open it says
    // where its cars and people are, and when it follows it puts its own where the leading view has them
    const s = world.townShare || (world.townShare = {
      id: Array.from({ length: 12 }, () => 'abcdefghijklmnopqrstuvwxyz0123456789'[Math.floor(Math.random() * 36)]).join(''),
      next: 0, lead: null, views: 0, busy: false, skew: 0, sent: 0, got: 0, last: null, failed: 0, made: 0,
    });
    // (by the clock, not by frames drawn: a view that is drawing slowly still says it is open in time)
    const clock = Date.now();
    if (s.lead === false) townRemember(world.chunkTraffic || [], performance.now() / 1000);
    if (clock < s.next || s.busy || !world.trafficNet || !world.trafficNet.lanes.length) return;
    s.next = clock + 2000; s.busy = true;
    const body = { view: s.id };
    if (s.lead && s.views > 1) { body.town = townSnapshot(world.chunkTraffic || [], world.passers || []); s.sent++; }
    const asked = Date.now();
    CBM.api('/api/world-hub/town', body).then((r) => {
      s.busy = false;
      if (!r || !r.ok) return;
      const back = Date.now();
      if (back - asked < 1500 && Number.isFinite(r.now)) s.skew = Math.round(r.now - (asked + back) / 2);   // (a slow answer says little about the clock)
      s.lead = !!r.lead; s.views = Number(r.views) || 1; s.failed = 0;
      if (!s.lead && r.town && Number.isFinite(r.at)) {
        s.got++;
        s.last = townApply(world.trafficNet, world.chunkTraffic || [], world.passers || [], r.town, (r.now - r.at) / 1000 + (back - asked) / 2000, performance.now() / 1000);
        // cars the leading view has and this one has lost are made again (what is heard next puts them in place)
        s.last.lacking.forEach((id) => {
          const car = world.chunkTraffic.length < TRAFFIC_MAX && world.trafficGroup ? trafficCarNamed(world.trafficNet, id) : null;
          if (!car) return;
          car.off = true;
          addTrafficCar(car);
          s.made++;
        });
        s.last.lacking = s.last.lacking.length;
      }
    }).catch(() => { s.busy = false; s.failed++; if (s.failed > 3) s.next = Date.now() + 20000; });   // (a manager that does not have this yet is asked again in a while)
  }

  // a signal's three lamps, top to bottom: [the light it is, lit, unlit, how high on the pole]
  const SIGNAL_LAMPS = [['red', '#ff2a2a', '#3a0f0f', 3.72], ['amber', '#ffb020', '#3a2a0a', 3.32], ['green', '#22e36a', '#0c331a', 2.92]];

  function stepStreetFittings() {
    // The signals at the junctions that have them, their stop lines, and a shelter at each bus stop the town
    // makes up. They are built anew when the loaded roads change (a junction at the edge of a chunk gets its
    // signals when the chunk beyond it loads), and the lamps are switched by the clock every frame. Every signal
    // in the town is one of two sets (the way that has green first, and the other), so six lamp colours do them all.
    const net = world.trafficNet;
    if (!world.earthGroup || !net) return;
    const cells = trafficCells(net);
    if (!world.signalMats) {
      world.signalMats = [0, 1].map(() => SIGNAL_LAMPS.map((l) => new THREE.MeshBasicMaterial({ color: l[2], toneMapped: false })));
      world.signalGeo = { pole: new THREE.CylinderGeometry(0.08, 0.1, 3.5, 8), box: new THREE.BoxGeometry(0.44, 1.3, 0.3), lamp: new THREE.SphereGeometry(0.15, 10, 8), line: new THREE.PlaneGeometry(1, 0.45) };
      world.signalGeo.line.rotateX(-Math.PI / 2);
      Object.assign(world.signalGeo, { roof: new THREE.BoxGeometry(3.8, 0.14, 1.8), back: new THREE.BoxGeometry(3.6, 2.3, 0.08), bench: new THREE.BoxGeometry(2.4, 0.12, 0.48), post: new THREE.CylinderGeometry(0.06, 0.06, 2.45, 8) });
      world.shelterGlass = new THREE.MeshStandardMaterial({ color: '#38bdf8', transparent: true, opacity: 0.38, roughness: 0.1 });
      world.signalDark = new THREE.MeshStandardMaterial({ color: '#1f2933', roughness: 0.6, metalness: 0.4 });
      world.signalLine = new THREE.MeshBasicMaterial({ color: '#e5e7eb' });
    }
    if (world.fittingsFor !== cells || !world.fittings || world.fittings.parent !== world.earthGroup) {
      world.fittingsFor = cells;
      if (world.fittings) {
        if (world.fittings.parent) world.fittings.parent.remove(world.fittings);
        world.fittings.traverse((o) => { if (o.isInstancedMesh) o.dispose(); });
      }
      const group = new THREE.Group(), list = townFittings(net), dummy = new THREE.Object3D(), geo = world.signalGeo;
      const put = (g, mat, items, place) => {
        if (!items.length) return;
        const inst = new THREE.InstancedMesh(g, mat, items.length);
        items.forEach((h, i) => { dummy.scale.set(1, 1, 1); dummy.rotation.set(0, 0, 0); place(h); dummy.updateMatrix(); inst.setMatrixAt(i, dummy.matrix); });
        inst.instanceMatrix.needsUpdate = true;
        inst.frustumCulled = false;                               // (they stand all over the town, not round one spot)
        group.add(inst);
      };
      const heads = list.heads;
      heads.forEach((h) => { h.y = getStandHeight(h.x, h.z); h.yaw = Math.atan2(h.hx, h.hz); });
      put(geo.pole, world.signalDark, heads, (h) => { dummy.position.set(h.x, h.y + 1.75, h.z); });
      put(geo.box, world.signalDark, heads, (h) => { dummy.position.set(h.x, h.y + 3.32, h.z); dummy.rotation.set(0, h.yaw, 0); });
      [0, 1].forEach((set) => SIGNAL_LAMPS.forEach((l, k) => put(geo.lamp, world.signalMats[set][k], heads.filter((h) => h.set === set), (h) => {
        dummy.position.set(h.x + h.hx * 0.13, h.y + l[3], h.z + h.hz * 0.13);
      })));
      put(geo.line, world.signalLine, heads, (h) => {
        dummy.position.set(h.lineX, getStandHeight(h.lineX, h.lineZ) + 0.045, h.lineZ); dummy.rotation.set(0, h.yaw, 0); dummy.scale.set(h.lineHalf * 2, 1, 1);
      });
      // a shelter at each stop the town makes up, its open side to the road: a roof, a glass back, a bench, two posts
      const stops = list.stops;
      stops.forEach((s) => { s.y = getStandHeight(s.x, s.z); s.yaw = Math.atan2(s.hz, -s.hx); s.fx = Math.sin(s.yaw); s.fz = Math.cos(s.yaw); });
      const part = (g, mat, y, back, items, side) => put(g, mat, items, (s) => {
        // (`back`: metres behind its middle, away from the road; `side`: metres along the road)
        const along = side ? s.side * side : 0;
        dummy.position.set(s.x - s.fx * back + s.fz * along, s.y + y, s.z - s.fz * back - s.fx * along); dummy.rotation.set(0, s.yaw, 0);
      });
      part(world.signalGeo.roof, world.signalDark, 2.48, 0, stops);
      part(world.signalGeo.back, world.shelterGlass, 1.25, 0.8, stops);
      part(world.signalGeo.bench, world.signalDark, 0.52, 0.45, stops);
      part(world.signalGeo.post, world.signalDark, 1.22, 0.8, stops.map((s) => ({ ...s, side: 1 })).concat(stops.map((s) => ({ ...s, side: -1 }))), 1.75);
      world.earthGroup.add(group);
      world.fittings = group;
      world.fittingCounts = { junctions: list.junctions, heads: heads.length, stops: list.stops.length };
      world.fittingList = list;
    }
    const ph = signalPhase(townClock(), false);
    [ph.a, ph.b].forEach((light, set) => SIGNAL_LAMPS.forEach((l, k) => {
      const m = world.signalMats[set][k], on = light === l[0];
      if (m.userData.on !== on) { m.userData.on = on; m.color.set(on ? l[1] : l[2]); }
    }));
  }

  // ---- Sound. Everything is made on the spot (no sound files): engines are two saw waves through a filter,
  // tyres and rain are hiss, a footfall is a thud cut from the same hiss, a bird is a rising whistle, a horn two
  // square notes, a siren a note that goes up and down. A browser lets a page make sound only once it has been
  // clicked or tapped, so it starts at the first touch; the choice to have it off is kept in this browser.
  function townSoundOn() { return readStored('cbm_world_sound', true) !== false; }

  function setTownSound(on) {
    writeStored('cbm_world_sound', !!on);
    if (on) startTownSound();
    else if (world.sound) world.sound.master.gain.setTargetAtTime(0, world.sound.ctx.currentTime, 0.05);
    return !!on;
  }

  function startTownSound() {
    if (!townSoundOn() || !world.canvas || !world.canvas.isConnected) return;
    if (world.sound) { if (world.sound.ctx.state === 'suspended' && !document.hidden) world.sound.ctx.resume(); return; }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    let ctx;
    try { ctx = new AC(); } catch (e) { return; }
    const master = ctx.createGain();
    master.gain.value = 0; master.connect(ctx.destination);
    // two seconds of hiss, played round and round: tyres, rain and footfalls are cut from it
    const noise = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), data = noise.getChannelData(0);
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
    const hiss = (type, hz, q) => {
      const src = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
      src.buffer = noise; src.loop = true; f.type = type; f.frequency.value = hz; f.Q.value = q; g.gain.value = 0;
      src.connect(f); f.connect(g); g.connect(master); src.start();
      return g;
    };
    const tyres = hiss('bandpass', 700, 0.6), rain = hiss('highpass', 2600, 0.5);
    const engGain = ctx.createGain(), engFilter = ctx.createBiquadFilter(), e1 = ctx.createOscillator(), e2 = ctx.createOscillator();
    engGain.gain.value = 0; engFilter.type = 'lowpass'; engFilter.frequency.value = 260;
    e1.type = 'sawtooth'; e2.type = 'sawtooth'; e1.frequency.value = 55; e2.frequency.value = 82;
    e1.connect(engFilter); e2.connect(engFilter); engFilter.connect(engGain); engGain.connect(master); e1.start(); e2.start();
    const sirenGain = ctx.createGain(), sirenOsc = ctx.createOscillator(), lfo = ctx.createOscillator(), lfoGain = ctx.createGain();
    sirenGain.gain.value = 0; sirenOsc.type = 'triangle'; sirenOsc.frequency.value = 800; lfo.frequency.value = 0.7; lfoGain.gain.value = 180;
    lfo.connect(lfoGain); lfoGain.connect(sirenOsc.frequency); sirenOsc.connect(sirenGain); sirenGain.connect(master); sirenOsc.start(); lfo.start();
    world.sound = { ctx, master, noise, tyres, rain, engGain, e1, e2, sirenGain, nextStep: 0, nextBird: 2, horns: 0, chirps: 0, footfalls: 0, mix: null };
  }

  function soundBurst(kind, gain) {
    // a short sound made on the spot: a footfall ('step'), a bird ('chirp'), a car's horn ('horn')
    const s = world.sound, ctx = s.ctx, t = ctx.currentTime, g = ctx.createGain();
    const loud = (v) => Math.max(0.0002, v * gain);
    g.connect(s.master);
    if (kind === 'step') {
      const src = ctx.createBufferSource(), f = ctx.createBiquadFilter();
      src.buffer = s.noise; f.type = 'lowpass'; f.frequency.value = 420;
      src.connect(f); f.connect(g);
      g.gain.setValueAtTime(0.0002, t); g.gain.exponentialRampToValueAtTime(loud(0.5), t + 0.008); g.gain.exponentialRampToValueAtTime(0.0002, t + 0.09);
      src.start(t, Math.random() * 1.5, 0.1);
      s.footfalls++;
    } else if (kind === 'chirp') {
      const o = ctx.createOscillator(), base = 2400 + Math.random() * 1400, notes = 1 + Math.floor(Math.random() * 3);
      o.type = 'sine'; o.connect(g);
      g.gain.setValueAtTime(0.0002, t);
      for (let k = 0; k < notes; k++) {
        const at = t + k * 0.11;
        o.frequency.setValueAtTime(base, at); o.frequency.exponentialRampToValueAtTime(base * 1.35, at + 0.07);
        g.gain.setValueAtTime(0.0002, at); g.gain.exponentialRampToValueAtTime(loud(0.12), at + 0.02); g.gain.exponentialRampToValueAtTime(0.0002, at + 0.09);
      }
      o.start(t); o.stop(t + 0.45);
      s.chirps++;
    } else {
      [392, 494].forEach((hz) => { const o = ctx.createOscillator(); o.type = 'square'; o.frequency.value = hz; o.connect(g); o.start(t); o.stop(t + 0.42); });
      g.gain.setValueAtTime(0.0002, t); g.gain.exponentialRampToValueAtTime(loud(0.1), t + 0.02);
      g.gain.setValueAtTime(loud(0.1), t + 0.34); g.gain.exponentialRampToValueAtTime(0.0002, t + 0.42);
      s.horns++;
    }
  }

  function stepTownSound(dt, eye) {
    // each frame: how loud everything is from where the view is, and the short sounds that are due
    if (!world.soundHooked) {
      world.soundHooked = true;
      ['pointerdown', 'keydown', 'touchend'].forEach((ev) => window.addEventListener(ev, startTownSound, { passive: true }));
      document.addEventListener('visibilitychange', () => {
        if (!world.sound) return;
        if (document.hidden) world.sound.ctx.suspend(); else if (townSoundOn()) world.sound.ctx.resume();
      });
    }
    const s = world.sound;
    if (!s) return;
    const on = townSoundOn() && s.ctx.state === 'running', t = s.ctx.currentTime;
    const cars = [], walkers = [];
    (world.chunkTraffic || []).forEach((c) => {
      if (c.off || c.px === undefined) return;
      const far = Math.hypot(c.px - eye.x, c.pz - eye.z);
      if (far < 90 || (c.onCall && far < 220)) cars.push({ far, speed: c.speed || 0, onCall: !!c.onCall });
      if (c.horn && far < 70 && on) soundBurst('horn', 1 / (1 + (far / 25) * (far / 25)));
    });
    (world.passers || []).forEach((p) => {
      if (p.off || p.inside || p.sitting || p.waiting || (p.wait || 0) > 0 || p.px === undefined) return;
      const far = Math.hypot(p.px - eye.x, p.pz - eye.z);
      if (far < 16) walkers.push(far);
    });
    if (!world.inCarId && world.camMode !== 'explorer' && world.walker && (world.walker.speed || 0) > 0.6 && world.walker.onGround) walkers.push(0.5);   // whoever is being played
    const look = world.look || { day: 1 };
    const mix = townSoundMix({ cars, walkers, day: look.day, wet: cityWet(weatherNow()), birds: !!(world.birds && world.birds.group.visible) });
    const set = (param, v) => param.setTargetAtTime(v, t, 0.25);
    set(s.master.gain, townSoundOn() ? 0.5 : 0);
    set(s.engGain.gain, 0.22 * mix.engine); set(s.e1.frequency, mix.pitch); set(s.e2.frequency, mix.pitch * 1.5);
    set(s.tyres.gain, 0.16 * mix.tyres); set(s.rain.gain, 0.2 * mix.rain); set(s.sirenGain.gain, 0.07 * mix.siren);
    s.nextStep -= dt;
    if (on && mix.steps > 0 && s.nextStep <= 0) { soundBurst('step', mix.stepGain); s.nextStep = (0.85 + 0.3 * Math.random()) / mix.steps; }
    s.nextBird -= dt;
    if (on && mix.birds > 0 && s.nextBird <= 0) { soundBurst('chirp', mix.birds); s.nextBird = 1.2 + Math.random() * 5; }
    s.mix = mix;
  }

  function dropPasserFigure(p) {
    [p.mesh, p.mesh2].forEach((m) => {
      if (!m) return;
      if (m.parent) m.parent.remove(m);
      m.traverse((o) => { if (o.isMesh && o.geometry && !o.userData.shared) o.geometry.dispose(); });
    });
    p.mesh = null; p.mesh2 = null;
  }

  const BROLLY_COLOURS = ['#1f2937', '#b91c1c', '#1d4ed8', '#047857', '#f59e0b'];

  function figureBrolly(fig, seed, up) {
    // an umbrella over a figure, put up in the rain (made the first time it is needed)
    let b = fig.userData.brolly;
    if (!b && !up) return;
    if (!b) {
      if (!world.brollyGeo) {
        world.brollyGeo = { top: new THREE.ConeGeometry(0.66, 0.26, 10, 1, true), stick: new THREE.CylinderGeometry(0.014, 0.014, 0.95, 5) };
        world.brollyMats = BROLLY_COLOURS.map((c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.7, side: THREE.DoubleSide }));
        world.brollyStick = new THREE.MeshStandardMaterial({ color: '#111827', roughness: 0.5 });
      }
      const tall = fig.userData.tall || 1.75;
      b = new THREE.Group();
      const top = new THREE.Mesh(world.brollyGeo.top, world.brollyMats[Math.floor(textHash(`${seed}brolly`) * BROLLY_COLOURS.length)]);
      top.position.set(-0.12, tall + 0.3, 0.05); top.userData.shared = true;
      const stick = new THREE.Mesh(world.brollyGeo.stick, world.brollyStick);
      stick.position.set(-0.12, tall - 0.2, 0.05); stick.userData.shared = true;
      b.add(top, stick);
      fig.add(b);
      fig.userData.brolly = b;
    }
    b.visible = up;
  }

  function peopleOnFoot() {
    // -> [{x, z}] everybody a driver has to mind: whoever is being played (on foot), the agents, the visitors,
    //    and the passers-by who are in the road
    const people = [];
    if (!world.inCarId && world.camMode !== 'explorer') people.push({ x: world.cam.x, z: world.cam.z });
    (world.agents || []).forEach((a) => { if (!a.in_car && a.name !== world.controlWho && Number.isFinite(a.x) && Number.isFinite(a.z)) people.push({ x: a.x, z: a.z, stays: true }); });
    (world.visitors || []).forEach((v) => { if (!v.in_jail && !v.in_court) people.push({ x: v.x || 0, z: v.z || 140, stays: true }); });
    return passersToMind(world.passers || [], people);
  }

  function cityMakeUpTime(seconds) {
    // the view was away (another tab, the screen off): the town has gone on meanwhile
    const made = cityCatchUp(world.trafficNet, (world.chunkTraffic || []).filter((c) => c.lane && c.mesh), world.passers || [], seconds, Math.random, townNow());
    (world.chunkTraffic || []).forEach((c) => { if (c.lane && c.px !== undefined) c.yaw = trafficPose(c).yaw; });
    world.cityInfo.madeUp = (world.cityInfo.madeUp || 0) + made;
    world.cityInfo.lastAway = Math.round(seconds);
    return made;
  }

  function stepBirds(dt, eye) {
    // A few flocks wheel over the town by day; they roost in the dark and in the rain. A flock keeps to its own
    // patch of sky by the clock, and one that is left far behind is found again over the streets near the view.
    if (!world.scene) return;
    if (!world.birds || world.birds.group.parent !== world.scene) {
      const group = new THREE.Group();
      const wing = (sign) => {
        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0.2, 0, 0, -0.16, sign * 0.78, 0, -0.06], 3));
        return geo;
      };
      const geoL = wing(-1), geoR = wing(1);
      const mat = new THREE.MeshBasicMaterial({ color: '#1f2937', side: THREE.DoubleSide });
      const flocks = [0, 1, 2].map((f) => {
        const flock = { cx: 0, cz: 0, placed: false, r: 26 + f * 13, high: 34 + f * 11, turn: (f % 2 ? -1 : 1) * (0.2 - f * 0.035), birds: [] };
        for (let k = 0; k < 6; k++) {
          const body = new THREE.Group(), l = new THREE.Mesh(geoL, mat), r = new THREE.Mesh(geoR, mat);
          body.add(l, r); group.add(body);
          flock.birds.push({ body, l, r, lag: k * 0.085, out: ((k % 3) - 1) * 2.4, up: (k % 2) * 1.3, beat: 7 + (k % 4) });
        }
        return flock;
      });
      world.scene.add(group);
      world.birds = { group, flocks };
    }
    const flying = (world.look || applyCityLook(false)).day > 0.3 && weatherNow() !== 'rain';   // they roost in the dark and in the rain
    world.birds.group.visible = flying;
    if (!flying) return;
    const t = Date.now() / 1000;
    world.birds.flocks.forEach((flock, f) => {
      if (!flock.placed || Math.hypot(flock.cx - eye.x, flock.cz - eye.z) > 420) {
        const a = textHash(`flock${f}:${Math.floor(t / 60)}`) * Math.PI * 2;
        flock.cx = eye.x + Math.sin(a) * (70 + f * 55); flock.cz = eye.z + Math.cos(a) * (70 + f * 55); flock.placed = true;
      }
      const ground = getGroundHeight(flock.cx, flock.cz);
      flock.birds.forEach((b) => {
        const a = t * flock.turn - b.lag * Math.sign(flock.turn), r = flock.r + b.out;
        b.body.position.set(flock.cx + Math.sin(a) * r, ground + flock.high + b.up + Math.sin(t * 0.7 + b.lag * 9) * 1.5, flock.cz + Math.cos(a) * r);
        b.body.rotation.set(0, a + (flock.turn > 0 ? Math.PI / 2 : -Math.PI / 2), 0);
        const flap = Math.sin(t * b.beat + b.lag * 30) * 0.55;
        b.l.rotation.z = -flap; b.r.rotation.z = flap;
      });
    });
    world.cityInfo.birds = world.birds.flocks.reduce((n, fl) => n + fl.birds.length, 0);
  }

  function stepPassers(dt, nowSec, eye) {
    // the people on foot: on along their walk, and drawn (near the view only)
    const lit = world.passers || [];
    let made = 0;
    lit.forEach((p, i) => {
      if (p.off) { if (p.mesh) p.mesh.visible = false; return; }
      const pose = passerStep(world.trafficNet, p, dt, Math.random, world.chunkTraffic, townNow());
      const near = Math.hypot(pose.x - eye.x, pose.z - eye.z) < PASSER_SEEN_M;
      // (somebody who has gone in at a door, or is on a bus, is out of sight; so is one whose pavement a building of the
      // town stands on, for as long as they are in it: nobody is seen to come through a wall)
      if (!near || p.inside || isBlocked(pose.x, pose.z, 0.12)) { if (p.mesh) p.mesh.visible = false; if (p.mesh2) p.mesh2.visible = false; return; }
      if (!p.mesh) {
        if (made >= 1 || !world.trafficGroup) return;           // one new figure a frame, so nothing stutters
        made++;
        p.mesh = new THREE.Group();
        p.mesh.userData = {};
        dressFigure(p.mesh, lookFromSeed(`passer:${p.id}`));
        world.trafficGroup.add(p.mesh);
        p.faceYaw = pose.yaw;
      }
      const turn = Math.atan2(Math.sin(pose.yaw - p.faceYaw), Math.cos(pose.yaw - p.faceYaw));
      p.faceYaw += turn * Math.min(1, dt * 6);
      p.mesh.visible = true;
      p.mesh.position.set(pose.x, getStandHeight(pose.x, pose.z), pose.z);
      p.mesh.rotation.set(0, p.faceYaw, 0);
      poseFigure(p.mesh, p.sitting ? sitPose() : walkerPose(selfMover(p.mesh.userData, pose.x, pose.z, dt), nowSec + i));
      const wet = cityWet(weatherNow()) > 0;
      figureBrolly(p.mesh, p.id, wet && !!p.brolly);
      if (pose.pal && isBlocked(pose.pal.x, pose.pal.z, 0.12)) { if (p.mesh2) p.mesh2.visible = false; } else if (pose.pal) {
        // whoever walks with them: a second figure beside them, in step
        if (!p.mesh2) {
          if (made >= 1) return;
          made++;
          p.mesh2 = new THREE.Group();
          p.mesh2.userData = {};
          dressFigure(p.mesh2, lookFromSeed(`pal:${p.id}`));
          world.trafficGroup.add(p.mesh2);
        }
        p.mesh2.visible = true;
        p.mesh2.position.set(pose.pal.x, getStandHeight(pose.pal.x, pose.pal.z), pose.pal.z);
        p.mesh2.rotation.set(0, p.faceYaw, 0);
        poseFigure(p.mesh2, p.sitting ? sitPose() : walkerPose(selfMover(p.mesh2.userData, pose.pal.x, pose.pal.z, dt), nowSec + i + 0.4));
        figureBrolly(p.mesh2, `${p.id}pal`, wet && textHash(`${p.id}palumb`) < 0.7);
      }
    });
  }

  function drapeChunkAerialTiles(chunk) {
    if (!world.orthoOverlay || !world.aerialGroup || !chunk) return;
    (chunk.aerial_tiles || []).forEach((tl) => {
      const tk = `${tl.z}_${tl.tx}_${tl.ty}_${Math.round(tl.cx)}_${Math.round(tl.cz)}`;
      if (world.loadedAerials[tk]) return;
      world.loadedAerials[tk] = true;
      const mountPlaneFromBlob = (blob) => {
        if (!world.orthoOverlay || !world.aerialGroup) return;
        const objUrl = URL.createObjectURL(blob);
        const img = new Image();
        img.onload = () => {
          URL.revokeObjectURL(objUrl);
          if (!world.orthoOverlay || !world.aerialGroup) return;
          const tex = new THREE.Texture(img);
          tex.needsUpdate = true;
          tex.anisotropy = 8; tex.encoding = THREE.sRGBEncoding;
          const plane = new THREE.Mesh(
            new THREE.PlaneGeometry(tl.width_m, tl.depth_m),
            new THREE.MeshStandardMaterial({ map: tex, roughness: 0.90, metalness: 0.04 })
          );
          plane.rotation.x = -Math.PI / 2;
          // Draped at y = 0.032 cleanly below lot aprons (0.046), zones (0.058), sidewalks (0.070), and roads (0.084) — zero z-fighting!
          plane.position.set(tl.cx, 0.032, tl.cz);
          plane.receiveShadow = true;
          world.aerialGroup.add(plane);
        };
        img.onerror = () => URL.revokeObjectURL(objUrl);
        img.src = objUrl;
      };
      const tileCacheKey = `${tl.z}_${tl.tx}_${tl.ty}`;
      WorldBrowserCache.getTileBlob(tileCacheKey).then((cachedBlob) => {
        if (cachedBlob) {
          world.browserCacheStats.hits += 1;
          mountPlaneFromBlob(cachedBlob);
          return;
        }
        fetch(tl.url).then((resp) => (resp.ok ? resp.blob() : null)).then((blob) => {
          if (!blob) return;
          WorldBrowserCache.putTileBlob(tileCacheKey, blob).then(() => refreshBrowserCacheStats());
          mountPlaneFromBlob(blob);
        }).catch(() => {});
      });
    });
  }

  // Shared Geometry & Material Pool + Soft-Edge Beveled Geometry + Zero-GC Scratch Vector
  let _unitBoxGeo = null;
  const _softBoxPool = new Map();
  const _pooledStdMats = new Map();
  let _hudScratchVec3 = null;
  function getUnitBoxGeo() {
    if (!_unitBoxGeo) _unitBoxGeo = new THREE.BoxGeometry(1, 1, 1);
    return _unitBoxGeo;
  }
  function getSoftBoxGeo(w, h, d, radius) {
    const minDim = Math.min(w, h, d);
    if (minDim < 0.06) return new THREE.BoxGeometry(w, h, d);
    const maxR = Math.max(0.012, minDim * 0.28);
    const r = Math.max(0.012, Math.min(maxR, radius !== undefined ? radius : minDim * 0.14));
    const key = `${w.toFixed(2)}_${h.toFixed(2)}_${d.toFixed(2)}_${r.toFixed(3)}`;
    let geo = _softBoxPool.get(key);
    if (geo) return geo;
    const bev = Math.min(r * 0.52, d * 0.35, w * 0.35, h * 0.35);
    const iw = Math.max(0.02, w - bev * 2);
    const ih = Math.max(0.02, h - bev * 2);
    const idp = Math.max(0.01, d - bev * 2);
    const cr = Math.min(r * 0.75, iw * 0.45, ih * 0.45);
    const hw = iw * 0.5, hh = ih * 0.5;
    const sh = new THREE.Shape();
    sh.moveTo(-hw + cr, -hh);
    sh.lineTo(hw - cr, -hh);
    sh.quadraticCurveTo(hw, -hh, hw, -hh + cr);
    sh.lineTo(hw, hh - cr);
    sh.quadraticCurveTo(hw, hh, hw - cr, hh);
    sh.lineTo(-hw + cr, hh);
    sh.quadraticCurveTo(-hw, hh, -hw, hh - cr);
    sh.lineTo(-hw, -hh + cr);
    sh.quadraticCurveTo(-hw, -hh, -hw + cr, -hh);
    geo = new THREE.ExtrudeGeometry(sh, {
      depth: idp,
      bevelEnabled: true,
      bevelSegments: 2,
      steps: 1,
      bevelSize: bev,
      bevelThickness: bev,
      curveSegments: 3,
    });
    geo.center();
    geo.computeVertexNormals();
    if (_softBoxPool.size < 360) _softBoxPool.set(key, geo);
    return geo;
  }
  function addSoftBox(parent, x, y, z, w, h, d, mat, castShadow, radius) {
    const m = new THREE.Mesh(getSoftBoxGeo(w, h, d, radius), mat);
    m.position.set(x, y, z);
    if (castShadow) { m.castShadow = true; m.receiveShadow = true; }
    parent.add(m);
    return m;
  }
  function getBuildingDetailLevel(id, bObj) {
    const direct = Number((bObj && bObj.detail_level) || 0);
    const upRec = world.buildingUpgrades && id ? world.buildingUpgrades[id] : null;
    const upLvl = Number((upRec && upRec.detail_level) || 0);
    return Math.max(1, Math.min(5, Math.max(direct, upLvl, 1)));
  }
  function doorPlanters(b) {
    // -> [x, z] of the two planters beside the door of a building of level 3 and up
    if (getBuildingDetailLevel(b.id, b) < 3) return [];
    const w = b.w || 14, d = b.d || 12, door = b.door || 'south';
    const dz = door === 'north' ? -1 : door === 'south' ? 1 : 0, dx = door === 'west' ? -1 : door === 'east' ? 1 : 0;
    return [-1, 1].map((sgn) => (dz ? [(b.x || 0) + sgn * 3.35, (b.z || 0) + dz * (d * 0.5 + 1.05)] : [(b.x || 0) + dx * (w * 0.5 + 1.05), (b.z || 0) + sgn * 3.35]));
  }
  function renderBuildingUpgradeDetails(parent, b, level) {
    const lv = Math.max(1, Math.min(5, Number(level) || 1));
    if (lv < 2) return;
    const bx = b.x || 0, bz = b.z || 0, bw = b.w || 14, bh = b.h || 6.6, bd = b.d || 12;
    const door = b.door || 'south';
    const trimMat = getPooledStdMat('#e2e8f0', 0.36, 0.42);
    const darkSteel = getPooledStdMat('#1e293b', 0.34, 0.68);
    const warmSconce = new THREE.MeshStandardMaterial({ color: '#fef3c7', emissive: '#fbbf24', emissiveIntensity: 1.35, roughness: 0.2 });
    const glassMat = new THREE.MeshStandardMaterial({ color: '#7dd3fc', roughness: 0.12, metalness: 0.84, transparent: true, opacity: 0.72, envMapIntensity: 1.45 });
    const leafMat = getPooledStdMat('#228b3b', 0.76, 0.04);
    const planterMat = getPooledStdMat('#64748b', 0.65, 0.12);
    const dirZ = door === 'north' ? -1 : door === 'south' ? 1 : 0;
    const dirX = door === 'west' ? -1 : door === 'east' ? 1 : 0;
    const doorX = bx + dirX * (bw * 0.5 + 0.35);
    const doorZ = bz + dirZ * (bd * 0.5 + 0.35);

    // Lv.2: Soft-beveled perimeter cornice moulding, cantilevered entrance glass canopy & twin warm doorway sconces
    addSoftBox(parent, bx, bh + 0.74, bz, bw + 1.35, 0.30, bd + 1.35, trimMat, true, 0.09);
    const canW = dirZ !== 0 ? 5.2 : 1.9, canD = dirZ !== 0 ? 1.9 : 5.2;
    addSoftBox(parent, doorX + dirX * 0.55, Math.min(bh - 0.5, 3.65), doorZ + dirZ * 0.55, canW, 0.16, canD, glassMat, true, 0.05);
    addSoftBox(parent, doorX + dirX * 0.55, Math.min(bh - 0.38, 3.74), doorZ + dirZ * 0.55, canW + 0.14, 0.07, canD + 0.14, darkSteel, false, 0.03);
    for (const sgn of [-1, 1]) {
      const sx = dirZ !== 0 ? doorX + sgn * 2.45 : doorX;
      const sz = dirX !== 0 ? doorZ + sgn * 2.45 : doorZ;
      addSoftBox(parent, sx, 2.35, sz, 0.24, 0.52, 0.24, warmSconce, false, 0.06);
    }

    if (lv >= 3) {
      // Lv.3: Mullioned reflective curtain-glass window bays, upper glass balcony & lush sidewalk greenery planters
      const winY = Math.max(2.4, bh * 0.54);
      for (const sgn of [-1, 1]) {
        if (dirZ !== 0) {
          addSoftBox(parent, bx + sgn * (bw * 0.30), winY, bz + dirZ * (bd * 0.5 + 0.06), Math.max(1.8, bw * 0.22), Math.min(2.6, bh * 0.42), 0.14, glassMat, false, 0.04);
          addSoftBox(parent, bx + sgn * (bw * 0.5 + 0.06), winY, bz, 0.14, Math.min(2.6, bh * 0.42), Math.max(2.2, bd * 0.46), glassMat, false, 0.04);
        } else {
          addSoftBox(parent, bx, winY, bz + sgn * (bd * 0.5 + 0.06), Math.max(2.2, bw * 0.46), Math.min(2.6, bh * 0.42), 0.14, glassMat, false, 0.04);
        }
      }
      doorPlanters(b).forEach(([px, pz]) => {
        const py = getStreetHeight(px, pz) - parent.position.y;
        addSoftBox(parent, px, py + 0.24, pz, 1.45, 0.78, 1.10, planterMat, true, 0.10);
        const bush = new THREE.Mesh(new THREE.DodecahedronGeometry(0.58, 1), leafMat);
        bush.position.set(px, py + 0.92, pz); bush.scale.set(1.15, 0.88, 0.95); bush.castShadow = true;
        parent.add(bush);
      });
      if (bh >= 5.6) {
        addSoftBox(parent, doorX + dirX * 0.65, Math.min(bh - 0.85, 4.85), doorZ + dirZ * 0.65,
          dirZ !== 0 ? Math.min(7.2, bw * 0.52) : 1.5, 0.88, dirX !== 0 ? Math.min(7.2, bd * 0.52) : 1.5, glassMat, false, 0.06);
      }
    }

    if (lv >= 4) {
      // Lv.4: Rooftop HVAC chiller units, angled photovoltaic solar array & timber/steel sky-pergola
      const roofY = bh + 0.86;
      addSoftBox(parent, bx - bw * 0.24, roofY + 0.58, bz - bd * 0.22, Math.min(3.2, bw * 0.26), 1.15, Math.min(2.4, bd * 0.22), darkSteel, true, 0.12);
      const fan = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.55, 0.12, 12), trimMat);
      fan.position.set(bx - bw * 0.24, roofY + 1.18, bz - bd * 0.22); parent.add(fan);
      const solarMat = new THREE.MeshStandardMaterial({ color: '#1d4ed8', roughness: 0.16, metalness: 0.76, envMapIntensity: 1.4 });
      for (const sOff of [-1.2, 1.2]) {
        const pnl = new THREE.Mesh(getSoftBoxGeo(Math.min(3.6, bw * 0.28), 0.10, 1.65, 0.03), solarMat);
        pnl.position.set(bx + bw * 0.20, roofY + 0.52, bz + sOff);
        pnl.rotation.x = 0.28;
        pnl.castShadow = true;
        parent.add(pnl);
      }
    }

    if (lv >= 5) {
      // Lv.5: Illuminated soft-beveled penthouse crown, corner architectural uplights & IEEE 802.11bf Wi-Fi CSI sensing dome!
      const crownCol = b.col || '#38bdf8';
      const crownGlow = new THREE.MeshStandardMaterial({ color: crownCol, emissive: crownCol, emissiveIntensity: 0.95, roughness: 0.2, metalness: 0.4 });
      const crownH = Math.min(2.4, Math.max(1.35, bh * 0.24));
      addSoftBox(parent, bx, bh + 0.85 + crownH * 0.5, bz, bw * 0.46, crownH, bd * 0.46, glassMat, true, 0.16);
      addSoftBox(parent, bx, bh + 0.85 + crownH + 0.14, bz, bw * 0.50, 0.24, bd * 0.50, crownGlow, false, 0.08);
      const mastY = bh + 0.95 + crownH;
      const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.10, 0.14, 1.75, 10), trimMat);
      mast.position.set(bx, mastY + 0.88, bz); parent.add(mast);
      const radome = new THREE.Mesh(new THREE.SphereGeometry(0.68, 16, 12), new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.22, metalness: 0.32, envMapIntensity: 1.3 }));
      radome.position.set(bx, mastY + 1.85, bz); parent.add(radome);
      const csiRing = new THREE.Mesh(new THREE.TorusGeometry(0.86, 0.055, 8, 22), crownGlow);
      csiRing.rotation.x = Math.PI / 2;
      csiRing.position.set(bx, mastY + 1.85, bz); parent.add(csiRing);
    }
  }
  function getPooledStdMat(color, roughness, metalness) {
    const k = `${color}|${roughness}|${metalness}`;
    let m = _pooledStdMats.get(k);
    if (!m) {
      m = new THREE.MeshStandardMaterial({ color, roughness, metalness });
      _pooledStdMats.set(k, m);
    }
    return m;
  }
  function addPooledBox(parent, x, y, z, w, h, d, mat, castShadow) {
    const m = new THREE.Mesh(getUnitBoxGeo(), mat);
    m.position.set(x, y, z);
    m.scale.set(w, h, d);
    if (castShadow) m.castShadow = true;
    parent.add(m);
    return m;
  }
  function buildProceduralSkyEnvMap(renderer, look) {
    // -> the render target of a small picture of the sky all round, or null
    if (!THREE.PMREMGenerator) return null;
    try {
      const pmrem = new THREE.PMREMGenerator(renderer);
      const envScene = new THREE.Scene();
      // the sky's own colours from overhead to the horizon, and the dim ground below it
      const dome = new THREE.SphereGeometry(40, 24, 24), at = dome.attributes.position, col = new Float32Array(at.count * 3);
      const stops = [[1, look.sky[0]], [0.42, look.sky[1]], [0.14, look.sky[2]], [0.01, mixHex(look.sky[3], look.fog.color, 0.3)], [-0.06, '#4a4f49'], [-1, '#3a3f3a']]
        .map(([up, hex], i) => [up, new THREE.Color(hex).multiplyScalar(i > 3 ? 0.35 + 0.65 * look.day : 1)]);
      const c = new THREE.Color();
      for (let i = 0; i < at.count; i++) {
        const up = at.getY(i) / 40, k = Math.max(1, stops.findIndex((s) => s[0] <= up + 1e-6)), hi = stops[k - 1], lo = stops[k];
        c.copy(lo[1]).lerp(hi[1], Math.max(0, Math.min(1, (up - lo[0]) / (hi[0] - lo[0]))));
        col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
      }
      dome.setAttribute('color', new THREE.BufferAttribute(col, 3));
      const paint = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide });
      envScene.add(new THREE.Mesh(dome, paint));
      const rt = pmrem.fromScene(envScene, 0.04);
      pmrem.dispose(); dome.dispose(); paint.dispose();
      return rt;
    } catch (e) {
      return null;
    }
  }

  // True-to-Life 3D Extruded US Regional Architecture + Guardrails + Native Flora + Zoned Parcel Base Layer
  // ---- The agents' town, shown or hidden.
  // The town the agents have put up (their venues, buildings and street things) stands on top of the real place.
  // Hidden, it is not drawn, walked into or bumped into, and the real buildings under it are drawn in its stead
  // (`under_town` in a chunk). This is a way of looking, kept in this browser: the town itself is not touched.
  const TOWN_HIDDEN_KEY = 'cbm_world_town_hidden';

  function buildingsToDraw(chunk) {
    return (chunk.buildings || []).concat(world.townHidden ? (chunk.under_town || []) : []);
  }

  function showTownGroups() {
    const on = !world.townHidden;
    if (world.viceBackdropGroup) world.viceBackdropGroup.visible = on && !world.earthFlyActive;
    [world.dynamicGroup, world.propsGroup, world.blueprintGroup].forEach((g) => { if (g) g.visible = on; });
  }

  function chunkHasTown(chunk) {
    // is any of the town, or a building it stands on, in this block?
    if ((chunk.under_town || []).length) return true;
    const cx = (Number(chunk.ix) || 0) * 320, cz = (Number(chunk.iz) || 0) * 320;
    const onIt = (o) => Math.abs((Number(o.x) || 0) - cx) <= 190 && Math.abs((Number(o.z) || 0) - cz) <= 190;
    return (world.buildings || []).some(onIt) || (world.cityProps || []).some(onIt) || (!world.earthFlyActive && VENUES.some(onIt));
  }

  function clearSpotNear(x, z, r, blocked) {
    // -> the nearest place to (x, z) that nothing stands on, looking outwards ring by ring; where it is if there is none
    if (!blocked(x, z, r)) return [x, z];
    for (let far = 1; far <= 90; far += far < 12 ? 1 : 3) {
      const n = Math.max(8, Math.ceil(far * 1.6));
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2, tx = x + Math.sin(a) * far, tz = z + Math.cos(a) * far;
        if (!blocked(tx, tz, r)) return [tx, tz];
      }
    }
    return [x, z];
  }

  function stepClearOfWalls() {
    // whoever stood where a wall now is would be held fast in it
    const [x, z] = clearSpotNear(world.cam.x, world.cam.z, world.inCarId ? 1.6 : 0.6, isBlocked);
    world.cam.x = x; world.cam.z = z;
  }

  function setTownHidden(hide) {
    world.townHidden = !!hide;
    writeStored(TOWN_HIDDEN_KEY, world.townHidden);
    paintTownButton();
    if (!world.scene) return;
    showTownGroups();
    world.decorSig = '';                                        // (the rooms of the town's buildings go with them)
    rebuildDynamicSceneObjects();
    // The blocks the town stands on are drawn again, the nearest first and one at a time, so the view does not stop.
    const pass = world.townPass = (world.townPass || 0) + 1;
    const off = (g) => Math.hypot(g.userData.centerXZ[0] - world.cam.x, g.userData.centerXZ[1] - world.cam.z);
    const todo = Object.values(world.loadedChunks || {}).filter((g) => g && g.userData && g.userData.chunkData && chunkHasTown(g.userData.chunkData)).sort((a, b) => off(a) - off(b));
    const next = () => {
      if (pass !== world.townPass) return;                      // (pressed again meanwhile: that press sees to it)
      const g = todo.shift();
      if (!g) { stepClearOfWalls(); return; }
      const chunk = g.userData.chunkData;
      if (world.loadedChunks[chunk.chunk_key] === g) {
        removeLoadedEarthChunk(chunk.chunk_key);
        buildExtrudedEarthChunk(chunk);
      }
      setTimeout(next, 16);
    };
    next();
  }

  function townButtonText() { return world.townHidden ? '🏘️ Show agents\' town' : '🏘️ Hide agents\' town'; }
  function townButtonTitle() {
    return world.townHidden ? 'Draw what the agents have built again' : 'Show the real place without what the agents have built on it. Nothing of theirs is removed.';
  }
  function paintTownButton() {
    if (world.townBtnEl) { world.townBtnEl.textContent = townButtonText(); world.townBtnEl.title = townButtonTitle(); }
  }

  // ---- The grid, shown or hidden.
  // The US National Grid names every square of 100 m in the country ("16S ED 379 431"). Shown, each square is drawn
  // on the ground with its name over its middle, what the inventory has there and who is at work on it
  // (`cbm/inventory.py`): amber while an agent has it, green once it is done. Asked of the manager only while shown.
  const GRID_SHOWN_KEY = 'cbm_world_grid_shown';
  const GRID_COLOURS = { open: '#38bdf8', taken: '#f59e0b', done: '#4ade80', none: '#94a3b8' };
  const GRID_REFRESH_S = 60;
  let gridMat = null;

  function squareState(q) { return q.by ? 'taken' : q.done_by !== undefined ? 'done' : q.listed ? 'open' : 'none'; }

  function squareText(q) {
    const bits = [q.square];
    if (q.listed) bits.push(`${q.buildings} building${q.buildings === 1 ? '' : 's'}`);
    if (q.guessed) bits.push(`${q.guessed} height${q.guessed === 1 ? '' : 's'} guessed`);
    if (q.by) bits.push(`${q.by} is at work`); else if (q.done_by !== undefined) bits.push(`done by ${q.done_by}`);
    return bits.join(' · ');
  }

  function gridMesh(squares) {
    // a ribbon along the inside of each square's edge, lying on the ground -> one mesh for the block
    const pos = [], col = [], c = new THREE.Color(), STEPS = 10, IN = 0.2, WIDE = 1.1;
    const on = (x, z) => [x, getGroundHeight(x, z) + 0.3, z];
    squares.forEach((q) => {
      c.set(GRID_COLOURS[squareState(q)]);
      const inwards = (p, by) => { const dx = q.at[0] - p[0], dz = q.at[1] - p[1], k = (by * Math.SQRT2) / (Math.hypot(dx, dz) || 1); return [p[0] + dx * k, p[1] + dz * k]; };
      q.corners.forEach((from, i) => {
        const to = q.corners[(i + 1) % 4];
        const a0 = inwards(from, IN), b0 = inwards(to, IN), a1 = inwards(from, IN + WIDE), b1 = inwards(to, IN + WIDE);
        const at = (a, b, t) => on(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t);
        for (let n = 0; n < STEPS; n++) {
          const t0 = n / STEPS, t1 = (n + 1) / STEPS;
          const o0 = at(a0, b0, t0), o1 = at(a0, b0, t1), i0 = at(a1, b1, t0), i1 = at(a1, b1, t1);
          [o0, o1, i1, o0, i1, i0].forEach((v) => { pos.push(v[0], v[1], v[2]); col.push(c.r, c.g, c.b); });
        }
      });
    });
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pos), 3));
    geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(col), 3));
    geo.computeBoundingSphere();
    if (!gridMat) gridMat = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.8, side: THREE.DoubleSide, depthWrite: false });
    const mesh = new THREE.Mesh(geo, gridMat);
    mesh.userData.baked = 'grid';                               // (its shape goes with the block: `disposeBaked`)
    mesh.renderOrder = 3;
    return mesh;
  }

  function takeGridOff(grp) {
    const m = grp.userData.gridMesh;
    if (m) { grp.remove(m); m.geometry.dispose(); }
    grp.userData.gridMesh = null; grp.userData.gridSquares = null; grp.userData.gridAt = 0;
  }

  function tendGrid() {
    // Called with every frame while the grid is shown: asks for the block that needs it most, one at a time.
    const now = performance.now() / 1000;
    if (world.gridAsking || now < (world.gridNext || 0)) return;
    world.gridNext = now + 0.15;
    const off = (g) => Math.hypot(g.userData.centerXZ[0] - world.cam.x, g.userData.centerXZ[1] - world.cam.z);
    const due = Object.values(world.loadedChunks || {}).filter((g) => g && g.userData && g.userData.chunkData
      && (!g.userData.gridAt || (off(g) < 340 && now - g.userData.gridAt > GRID_REFRESH_S)));
    if (!due.length) return;
    due.sort((a, b) => (a.userData.gridAt ? 1 : 0) - (b.userData.gridAt ? 1 : 0) || off(a) - off(b));
    const grp = due[0], chunk = grp.userData.chunkData;
    world.gridAsking = true;
    CBM.api(`/api/world-hub/inventory?ix=${chunk.ix}&iz=${chunk.iz}`).then((r) => {
      if (!world.gridShown || world.loadedChunks[chunk.chunk_key] !== grp) return;      // (hidden, or left behind, meanwhile)
      takeGridOff(grp);
      grp.userData.gridAt = performance.now() / 1000;
      grp.userData.gridSquares = (r && r.squares) || [];
      if (grp.userData.gridSquares.length) { grp.userData.gridMesh = gridMesh(grp.userData.gridSquares); grp.add(grp.userData.gridMesh); }
    }).catch(() => { world.gridNext = performance.now() / 1000 + 10; }).finally(() => { world.gridAsking = false; });
  }

  function squaresNear(x, z, r) {
    const out = [];
    Object.values(world.loadedChunks || {}).forEach((g) => ((g && g.userData && g.userData.gridSquares) || []).forEach((q) => {
      const d = Math.hypot(q.at[0] - x, q.at[1] - z);
      if (d <= r) out.push([d, q]);
    }));
    return out.sort((a, b) => a[0] - b[0]).map((e) => e[1]);
  }

  function setGridShown(show) {
    world.gridShown = !!show;
    writeStored(GRID_SHOWN_KEY, world.gridShown);
    if (!world.gridShown) Object.values(world.loadedChunks || {}).forEach((g) => { if (g && g.userData) takeGridOff(g); });
    world.gridNext = 0;
    if (world.gridBtnEl) world.gridBtnEl.textContent = gridButtonText();
  }

  function gridButtonText() { return world.gridShown ? '▦ Hide grid' : '▦ Show grid'; }
  const GRID_BUTTON_TITLE = 'The US National Grid: each square of 100 m with its name, what is listed in it and who is at work on it';

  // ---- Land on the ground.
  // Every block draws the land that lies on its own ground, cut along the net that ground is drawn on, and none of the
  // ground beside it. A block is only told of the parks and woods whose edge runs through it: of one that covers it
  // whole it hears from the blocks round about (`world.landShared`).
  function landMesh(zn, net, biome) {
    const geo = layOnGround(zn.points, (zn.holes || []).filter((h) => h.length >= 3), GROUND_COVER_M, net);
    if (!geo) return null;
    const look = LAND_LOOKS[zn.kind];
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
      color: look ? look[0] : ((biome && biome.ground_secondary) || '#2f853a'), roughness: look ? look[1] : 0.88, metalness: 0.04,
      polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: zn.kind === 'parking' ? -3 : -1,
    }));
    mesh.receiveShadow = true;
    return mesh;
  }

  function layLandOf(chunk, grp, biome) {
    const net = world.groundNets[chunk.chunk_key], key = chunk.chunk_key, own = new Set();
    const lay = (zn, on, to, look) => { const m = landMesh(zn, on, look); if (m) to.add(m); };
    (chunk.zones || []).forEach((zn) => {
      if (zn.kind === 'water' || (zn.points || []).length < 3) return;
      const id = String(zn.id || JSON.stringify(zn.points[0]));
      own.add(id);
      lay(zn, net, grp, biome);
      const box = boxOf(zn.points, 0), half = net.size / 2;
      if (box[0] >= net.cx - half && box[2] <= net.cx + half && box[1] >= net.cz - half && box[3] <= net.cz + half) return;
      const land = world.landShared[id] || (world.landShared[id] = { zn, biome, from: new Set() });
      land.from.add(key);
      Object.entries(world.loadedChunks || {}).forEach(([k, g]) => {
        const u = g && g.userData;
        if (k === key || !u || !u.land || u.land.has(id) || !world.groundNets[k]) return;
        u.land.add(id);
        lay(zn, world.groundNets[k], g, biome);
      });
    });
    Object.entries(world.landShared).forEach(([id, land]) => { if (!own.has(id)) { own.add(id); lay(land.zn, net, grp, land.biome); } });
    grp.userData.land = own;
  }

  function buildExtrudedEarthChunk(chunk) {
    if (!world.earthGroup || !world.aerialGroup || !chunk || !chunk.chunk_key) return;
    if (chunk.terrain_params) world.terrainParams = chunk.terrain_params;
    if (Array.isArray(chunk.scenery_presets) && chunk.scenery_presets.length) world.sceneryPresets = chunk.scenery_presets;
    if (chunk.biome) applyBiomeScenery(chunk.biome);
    const prevDig = world.loadedChunkDigests[chunk.chunk_key];
    if (world.loadedChunks[chunk.chunk_key]) {
      if (!chunk.digest || prevDig === chunk.digest) return;
      removeLoadedEarthChunk(chunk.chunk_key);
    }
    const grp = new THREE.Group();
    const detailGrp = new THREE.Group(); // LOD0 (<260m) micro-architecture & edge outlines
    grp.add(detailGrp);
    const biome = chunk.biome || world.activeBiome || {};
    // True 3D Contoured Seamless Terrain Ground Mesh for this 320m x 320m chunk!
    grp.add(buildChunkTerrainMesh(chunk, biome));
    const foundationMat = getPooledStdMat('#525b66', 0.88, 0.06);
    const edgeMat = new THREE.LineBasicMaterial({ color: '#0f172a', transparent: true, opacity: 0.42 });
    const lotResMat = getPooledStdMat(biome.lot_residential || '#45733d', 0.92, 0.02);
    const lotComMat = getPooledStdMat(biome.lot_commercial || '#828a94', 0.84, 0.05);
    const podiumMat = getPooledStdMat('#1e293b', 0.42, 0.35);
    const glassBalcMat = new THREE.MeshStandardMaterial({ color: '#7dd3fc', roughness: 0.14, metalness: 0.78, transparent: true, opacity: 0.74 });
    const woodTankMat = getPooledStdMat('#7c5333', 0.85, 0.05);
    const fenceMat = getPooledStdMat('#8b6a47', 0.88, 0.04);
    const garageDoorMat = getPooledStdMat('#f1f5f9', 0.55, 0.12);
    const brickChimMat = getPooledStdMat('#8c3b2b', 0.85, 0.04);
    // The buildings of each quarter of the cell are merged once they are all made (`bakeGroup`): what is always
    // drawn in one group, what is drawn only from near (`detailGrp`) in another. A quarter, so that the view can
    // leave out the ones it is not looking at.
    const midX = (Number(chunk.ix) || 0) * 320, midZ = (Number(chunk.iz) || 0) * 320;
    const quarters = {};
    const quarterOf = (qx, qz) => {
      const key = (qx >= midX ? 1 : 0) + (qz >= midZ ? 2 : 0);
      if (!quarters[key]) {
        quarters[key] = { main: new THREE.Group(), detail: new THREE.Group() };
        grp.add(quarters[key].main); detailGrp.add(quarters[key].detail);
      }
      return quarters[key];
    };
    const frontMats = new Map();        // one material for every front with the same picture, so they can be one mesh

    // Sync live road-cleared parcel coordinates for canonical venues if refined by chunk map data
    if (!world.earthFlyActive && chunk.venue_placements && typeof chunk.venue_placements === 'object') {
      let moved = false;
      Object.entries(chunk.venue_placements).forEach(([vid, sp]) => {
        const v = VENUES.find((x) => x.id === vid);
        if (v && sp && typeof sp.x === 'number' && typeof sp.z === 'number') {
          if (Math.hypot(v.x - sp.x, v.z - sp.z) > 0.25 || (sp.door && v.door !== sp.door)) {
            v.x = sp.x; v.z = sp.z; if (sp.door) v.door = sp.door;
            moved = true;
          }
        }
      });
      if (moved) rebuildCanonicalVenues();
    }

    const notDrawn = [];
    buildingsToDraw(chunk).forEach((b) => {
      const fp = b.footprint || [];
      if (fp.length < 3) return;
      if (!world.townHidden && ((!world.earthFlyActive && VENUES.some((v) => Math.hypot(v.x - b.cx, v.z - b.cz) < Math.max(v.w, v.d) * 0.80 + 4.5))
        || (world.buildings || []).some((cb) => Math.hypot((cb.x || 0) - b.cx, (cb.z || 0) - b.cz) < Math.max(cb.w || 13, cb.d || 11) * 0.80 + 4.0))) {
        // (a venue or a building of the builders' stands here: this one is not drawn, nor what was on its roof)
        notDrawn.push([b.cx, b.cz, (Number(b.span_x) || 12) / 2 + 0.5, (Number(b.span_z) || 11) / 2 + 0.5]);
        return;
      }
      const bh = wallHeight(b);
      const bGroundY = typeof b.ground_y === 'number' ? b.ground_y : getTerrainHeight(b.cx, b.cz);
      const bFoundH = Math.max(2.2, Number(b.foundation_h) || 3.2);
      const quarter = quarterOf(b.cx, b.cz);
      const bGrp = new THREE.Group();
      bGrp.position.y = bGroundY;
      quarter.main.add(bGrp);
      const bDetailGrp = new THREE.Group();
      bDetailGrp.position.y = bGroundY;
      quarter.detail.add(bDetailGrp);
      const shell = buildingShell(b, chunk.roads, bh, bFoundH);
      if (!shell) return;
      const { walls, front, flat } = shell;
      const arch = b.arch || {};
      const trimMat = getPooledStdMat(arch.trim_color || '#e2e8f0', 0.5, 0.08);

      // The plinth under it (no corner of it hangs in the air on a slope) and the paved or planted edge round it
      bGrp.add(new THREE.Mesh(shell.plinth, foundationMat));
      const onGround = (ring, mat) => {
        const laid = new THREE.Mesh(layOnGround(ring, [], PAVING_M), mat);
        laid.position.y = -bGroundY; laid.receiveShadow = true;
        return laid;
      };
      bGrp.add(onGround(shell.lot, b.is_house || b.zone === 'residential' ? lotResMat : lotComMat));

      const glassy = arch.facade_type === 'curtain_glass' && !b.is_house;
      const frontKey = b.is_house ? 'house' : (arch.facade_type || 'modern_ribbon');
      if (!frontMats.has(frontKey)) {
        const facadeTex = getArchFacadeTex(frontKey, '#ffffff');
        const made = new THREE.MeshStandardMaterial({
          color: '#ffffff',
          vertexColors: true,                                    // (the picture is white: each building gives its own colour)
          map: facadeTex,
          roughness: glassy ? 0.18 : 0.62,
          metalness: glassy ? 0.68 : 0.08,
          // its windows are lit in the dark (how many of them by the hour: `applyCityLook`)
          emissive: '#ffffff', emissiveMap: facadeTex.userData.lit, emissiveIntensity: (world.look ? world.look.windows : 0) * 3.4,
        });
        frontMats.set(frontKey, made);
        (grp.userData.windowMats = grp.userData.windowMats || []).push(made);
      }
      const mesh = new THREE.Mesh(walls, frontMats.get(frontKey));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      bGrp.add(mesh);
      const wallMat = getPooledStdMat(shell.tone, 0.62, 0.08);
      const roofMat = getPooledStdMat(flat && !b.is_house ? oneOf(FLAT_ROOF_TONES, `roof:${b.id || b.cx}`) : (b.roof_color || '#3f2e21'), 0.82, 0.04);
      shell.roof.forEach(([geo, part]) => {
        const r = new THREE.Mesh(geo, part === 'wall' ? wallMat : roofMat);
        r.castShadow = true; r.receiveShadow = true;
        bGrp.add(r);
      });

      let roofEnd = bh;
      shell.roof.forEach(([geo]) => { geo.computeBoundingBox(); roofEnd = Math.max(roofEnd, geo.boundingBox.max.y); });

      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(walls, 28), edgeMat);
      bDetailGrp.add(edges);

      // What is put on it stands in the turned box, its front (+z) to the street
      const onIt = new THREE.Group(), onItNear = new THREE.Group();
      [[bGrp, onIt], [bDetailGrp, onItNear]].forEach(([to, g]) => { g.position.set(front.cx, 0, front.cz); g.rotation.y = front.yaw; to.add(g); });
      const fw = front.w, fd = front.d, face = fd / 2;
      const blocky = front.fill >= 0.8;                          // (an L or a ring has no middle to stand things on)
      // (its door is at the height of the ground before it, which on a slope is not that under its middle)
      const atDoor = new THREE.Group();
      atDoor.position.y = Math.max(0.3 - bFoundH, Math.min(Math.max(0, bh - 3.1), getStreetHeight(...boxPoint(front, 0, face + 0.7)) - bGroundY));
      onItNear.add(atDoor);
      const solidOn = (u, v, w, d, label) => {                  // something solid on it, turned as it is
        const ring = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([i, j]) => boxPoint(front, u + (i * w) / 2, v + (j * d) / 2)), at = boxOf(ring, 0);
        addCollider((at[0] + at[2]) / 2, (at[1] + at[3]) / 2, at[2] - at[0], at[3] - at[1], 'earth', { rings: [ring], kind: 'house', label, chunkKey: chunk.chunk_key, hp: 140 });
      };
      if (b.is_house) {
        if (front.open) {
          addPooledBox(atDoor, 0, 1.16, face + 0.03, 1.36, 2.32, 0.1, trimMat, false);
          addPooledBox(atDoor, 0, 1.08, face + 0.07, 1.04, 2.1, 0.1, getPooledStdMat('#33251b', 0.55, 0.1), false);
          solidOn(0, face, 1.36, 0.3, 'Door');
          // Covered front porch, its posts and the step
          if (arch.has_porch !== false && fw >= 5) {
            const pw = Math.min(5.2, fw * 0.5), pd = 1.7, pz = face + pd / 2;
            bDetailGrp.add(onGround([[-1, 0], [1, 0], [1, 1], [-1, 1]].map(([u, v]) => boxPoint(front, (u * pw) / 2, face + v * pd)), trimMat));
            addPooledBox(atDoor, 0, 2.75, pz, pw + 0.3, 0.16, pd + 0.25, roofMat, false);
            for (const side of [-1, 1]) {
              addPooledBox(atDoor, side * pw * 0.45, 1.33, face + pd - 0.14, 0.15, 2.7, 0.15, trimMat, false);
              solidOn(side * pw * 0.45, face + pd - 0.14, 0.15, 0.15, 'Porch Post');
            }
          }
        }
        // (a garage and a fence are only put up on a made-up block: on a real one they are on the map or not there)
        if (chunkIsStandIn(chunk) && blocky) {
          if (arch.has_garage) {
            const gw = Math.min(4.6, fw * 0.38), gd = Math.min(5.4, fd * 0.52);
            addPooledBox(onIt, fw * 0.46, 1.55, fd * 0.12, gw, 3.1, gd, wallMat, true);
            solidOn(fw * 0.46, fd * 0.12, gw, gd, 'Garage');
          }
          if (arch.has_fence) {
            addPooledBox(onItNear, 0, 0.75, -fd * 0.46 - 1.4, fw + 2.6, 1.45, 0.12, fenceMat, false);
            const [p, q] = [-1, 1].map((u) => boxPoint(front, u * (fw / 2 + 1.05), -fd * 0.46 - 1.4));
            addSegmentCollider(p[0], p[1], q[0], q[1], 0.25, 'earth', { kind: 'fence', label: 'Garden Fence', chunkKey: chunk.chunk_key, hp: 40 });
          }
        }
        if (arch.has_chimney && blocky) addPooledBox(onItNear, -fw * 0.3, (bh + 2.8) * 0.5, -fd * 0.12, 0.75, bh + 2.8, 0.75, brickChimMat, false);
      } else {
        if (front.open && fw >= 4) {
          // the way in: a glazed door under a canopy, and planters beside it where the front is wide enough
          const dw = Math.min(3.2, fw * 0.36);
          addPooledBox(atDoor, 0, 1.3, face + 0.04, dw + 0.3, 2.6, 0.1, trimMat, false);
          addPooledBox(atDoor, 0, 1.22, face + 0.08, dw, 2.4, 0.1, getPooledStdMat('#1e293b', 0.25, 0.5), false);
          addPooledBox(atDoor, 0, 2.95, face + 0.6, dw + 1.4, 0.16, 1.2, trimMat, false);
          solidOn(0, face, dw + 0.3, 0.3, 'Door');                  // (it can stand forward of an uneven front)
          if (fw >= 14 && bh >= 7) {
            const plMat = getPooledStdMat('#64748b', 0.68, 0.10), lfMat = getPooledStdMat('#247a37', 0.80, 0.04);
            for (const side of [-1, 1]) {
              addSoftBox(atDoor, side * (dw / 2 + 1.8), 0.28, face + 0.6, 1.35, 0.48, 0.8, plMat, false, 0.08);
              solidOn(side * (dw / 2 + 1.8), face + 0.6, 1.35, 0.8, 'Planter');
              addSoftBox(atDoor, side * (dw / 2 + 1.8), 0.68, face + 0.6, 1.15, 0.46, 0.66, lfMat, false, 0.18);
            }
          }
          if (arch.has_balconies && bh >= 11) {
            const nBalc = Math.min(6, Math.max(2, Math.floor((bh - 5) / 3.8)));
            for (let bi = 1; bi <= nBalc; bi++) {
              const by = 3.8 + bi * 3.5;
              if (by >= bh - 1.2) break;
              addPooledBox(onItNear, 0, by, face + 0.5, Math.min(5.5, fw * 0.52), 0.92, 1.0, glassBalcMat, false);
            }
          }
        }
        if (blocky && arch.setback_tier && bh >= 24) {
          const th = Math.min(18, bh * 0.28);
          addPooledBox(onIt, 0, bh + th * 0.5, 0, fw * 0.62, th, fd * 0.62, wallMat, true);
          roofEnd = Math.max(roofEnd, bh + th);
          const spire = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.24, th * 0.75, 6), podiumMat);
          spire.position.set(0, bh + th + th * 0.36, 0); onItNear.add(spire);
        } else if (blocky && bh >= 16) {
          addPooledBox(onItNear, 0, bh + 1.1, 0, Math.min(6, fw * 0.32), 1.6, Math.min(5, fd * 0.32), getPooledStdMat('#334155', 0.6, 0.4), false);
        }
        if (arch.rooftop_water_tank && blocky) {
          const tx = -fw * 0.24, tz = -fd * 0.22;
          const legs = new THREE.Mesh(new THREE.CylinderGeometry(0.85, 1.05, 1.5, 6), podiumMat);
          legs.position.set(tx, bh + 0.75, tz); onItNear.add(legs);
          const barrel = new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.15, 2.4, 10), woodTankMat);
          barrel.position.set(tx, bh + 2.55, tz); onItNear.add(barrel);
          const cap = new THREE.Mesh(new THREE.ConeGeometry(1.28, 0.95, 10), woodTankMat);
          cap.position.set(tx, bh + 4.2, tz); onItNear.add(cap);
        }
      }
      const all = boxOf(shell.rings[0], 0);                       // (its middle is not always half way across it)
      addCollider((all[0] + all[2]) / 2, (all[1] + all[3]) / 2, all[2] - all[0], all[3] - all[1], 'earth', {
        rings: shell.rings,
        top: bGroundY + roofEnd,
        kind: bh <= 8.5 ? 'house' : 'building',
        label: b.name || (bh <= 8.5 ? 'Residential House' : 'Urban Building'),
        chunkKey: chunk.chunk_key,
        hp: bh <= 8.5 ? 160 : 250,
      });
    });

    Object.values(quarters).forEach((q) => { bakeGroup(q.main, true); bakeGroup(q.detail, true); mergeEdges(q.detail); });

    // Land of each kind (a park, a wood, a beach, a car park...) and water, at the height of the ground it lies on
    const landCount = {};
    (chunk.zones || []).forEach((zn) => {
      const pts = zn.points || [];
      if (pts.length < 3) return;
      landCount[zn.kind || 'park'] = (landCount[zn.kind || 'park'] || 0) + 1;
      if (zn.kind !== 'water') return;                            // (`layLandOf`)
      const zShape = new THREE.Shape();
      zShape.moveTo(pts[0][0], -pts[0][1]);
      for (let i = 1; i < pts.length; i++) zShape.lineTo(pts[i][0], -pts[i][1]);
      zShape.closePath();
      (zn.holes || []).forEach((h) => {
        if (h.length < 3) return;
        const hole = new THREE.Path();
        h.forEach((q, i) => (i ? hole.lineTo(q[0], -q[1]) : hole.moveTo(q[0], -q[1])));
        hole.closePath();
        zShape.holes.push(hole);
      });
      const zGeo = new THREE.ShapeGeometry(zShape);
      zGeo.rotateX(-Math.PI / 2);
      if (Array.isArray(zn.levels)) layWater(zGeo, zn);
      else zGeo.translate(0, lakeLevel(chunk, zn), 0);            // water lies level
      const zMesh = new THREE.Mesh(zGeo, new THREE.MeshStandardMaterial({
        color: WATER_COLOR, roughness: 0.14, metalness: 0.58, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
      }));
      zMesh.receiveShadow = true;
      grp.add(zMesh);
    });
    layLandOf(chunk, grp, biome);
    world.landCounts[chunk.chunk_key] = landCount;

    // Rivers, canals & streams (the rules of water are set out above `pointInRing`)
    (chunk.waterways || []).forEach((ww) => {
      const wMesh = buildWaterwayMesh(ww);
      if (wMesh) grp.add(wMesh);
    });

    // Roads on the ground as it is: a ribbon a road, a chunk's roads in four meshes (`buildChunkRoadGroup`)
    grp.add(buildChunkRoadGroup(chunk, biome, grp));

    // GPU-Instanced W-Beam Steel Guardrails, Concrete Jersey Barriers, MUTCD Crosswalks & Regional Native Plants!
    addInstancedGuardrails(grp, chunk.guardrails, chunk.chunk_key);
    addInstancedCrosswalks(grp, chunk.crosswalks);
    addInstancedFlora(grp, chunk.flora, chunk.chunk_key);

    // GPU-Instanced Streetlights & Fire Hydrants + Detailed Signals/Shelters
    const lamps = (chunk.world_objects || []).filter((w) => w.kind === 'streetlight');
    const hyds = (chunk.world_objects || []).filter((w) => w.kind === 'fire_hydrant');
    const legacyTrees = (chunk.world_objects || []).filter((w) => w.kind === 'tree');
    if (legacyTrees.length && !(chunk.flora && chunk.flora.length)) {
      addInstancedFlora(grp, legacyTrees.map((t) => ({ species: 'live_oak', x: t.x, z: t.z, scale: t.scale || 1.0, rot: 0 })), chunk.chunk_key);
    }
    if (lamps.length) {
      const poleMat = new THREE.MeshStandardMaterial({ color: '#334155', metalness: 0.65, roughness: 0.32 });
      // every lamp in the town shares one bulb and one pool of light on the ground, lit from dusk to dawn
      if (!world.lampBulbMat) {
        world.lampBulbMat = new THREE.MeshBasicMaterial({ color: '#8b8f86', toneMapped: false });
        world.lampPoolMat = new THREE.MeshBasicMaterial({ color: '#ffd98a', transparent: true, opacity: 0.2, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false });
        world.lampPoolGeo = new THREE.CircleGeometry(6.5, 20); world.lampPoolGeo.rotateX(-Math.PI / 2);
        applyCityLook(true);
      }
      const bulbMat = world.lampBulbMat;
      const poolInst = new THREE.InstancedMesh(world.lampPoolGeo, world.lampPoolMat, lamps.length);
      poolInst.userData.lampPools = true; poolInst.visible = !!(world.look && world.look.lamps); poolInst.renderOrder = 4;
      const poleInst = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.08, 0.13, 5.6, 6), poleMat, lamps.length);
      const armInst = new THREE.InstancedMesh(new THREE.BoxGeometry(1.15, 0.10, 0.12), poleMat, lamps.length);
      const headInst = new THREE.InstancedMesh(new THREE.BoxGeometry(0.52, 0.13, 0.26), bulbMat, lamps.length);
      const dummy = new THREE.Object3D();
      lamps.forEach((lp, i) => {
        const yaw = ((Number(lp.yaw_deg) || 0) * Math.PI) / 180;
        const gy = getStandHeight(lp.x, lp.z);
        dummy.position.set(lp.x, gy + 2.8, lp.z); dummy.rotation.set(0, yaw, 0); dummy.scale.set(1, 1, 1);
        dummy.updateMatrix(); poleInst.setMatrixAt(i, dummy.matrix);
        const nx = -Math.cos(yaw), nz = Math.sin(yaw);
        dummy.position.set(lp.x + nx * 0.45, gy + 5.52, lp.z + nz * 0.45);
        dummy.rotation.set(0, yaw + Math.PI / 2, 0);
        dummy.updateMatrix(); armInst.setMatrixAt(i, dummy.matrix);
        dummy.position.set(lp.x + nx * 0.92, gy + 5.46, lp.z + nz * 0.92);
        dummy.updateMatrix(); headInst.setMatrixAt(i, dummy.matrix);
        dummy.position.set(lp.x + nx * 1.6, getStandHeight(lp.x + nx * 1.6, lp.z + nz * 1.6) + 0.06, lp.z + nz * 1.6);
        dummy.rotation.set(0, 0, 0);
        dummy.updateMatrix(); poolInst.setMatrixAt(i, dummy.matrix);
        addCollider(lp.x, lp.z, 0.65, 0.65, 'earth', {
          kind: 'streetlight', label: 'Streetlight Pole', chunkKey: chunk.chunk_key, hp: 55, passWhenDestroyed: true,
          onHit(c, px, pz) {
            const tilt = Math.min(1.48, (c.damage / 55) * 1.48);
            const dObj = new THREE.Object3D();
            dObj.position.set(lp.x + px * Math.sin(tilt) * 2.4, gy + Math.max(0.25, Math.cos(tilt) * 2.8), lp.z + pz * Math.sin(tilt) * 2.4);
            dObj.rotation.set(pz * tilt, yaw, -px * tilt);
            dObj.scale.set(1, 1, 1);
            dObj.updateMatrix(); poleInst.setMatrixAt(i, dObj.matrix); poleInst.instanceMatrix.needsUpdate = true;
          },
        });
      });
      poleInst.instanceMatrix.needsUpdate = true;
      armInst.instanceMatrix.needsUpdate = true;
      headInst.instanceMatrix.needsUpdate = true;
      poolInst.instanceMatrix.needsUpdate = true;
      grp.add(poleInst); grp.add(armInst); grp.add(headInst); grp.add(poolInst);
      grp.userData.lampPools = poolInst;
    }
    if (hyds.length) {
      const hydMat = new THREE.MeshStandardMaterial({ color: '#dc2626', metalness: 0.35, roughness: 0.4 });
      const hydInst = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.18, 0.22, 0.78, 8), hydMat, hyds.length);
      const dummy = new THREE.Object3D();
      hyds.forEach((hy, i) => {
        const gy = getStandHeight(hy.x, hy.z);
        dummy.position.set(hy.x, gy + 0.39, hy.z); dummy.rotation.set(0, 0, 0); dummy.scale.set(1, 1, 1);
        dummy.updateMatrix(); hydInst.setMatrixAt(i, dummy.matrix);
        addCollider(hy.x, hy.z, 0.65, 0.65, 'earth', {
          kind: 'hydrant', label: 'Fire Hydrant', chunkKey: chunk.chunk_key, hp: 40, passWhenDestroyed: true,
          onHit(c, px, pz) {
            const dObj = new THREE.Object3D();
            dObj.position.set(hy.x + px * 0.6, gy + 0.18, hy.z + pz * 0.6);
            dObj.rotation.set(pz * 1.35, 0, -px * 1.35);
            dObj.scale.set(1, 1, 1);
            dObj.updateMatrix(); hydInst.setMatrixAt(i, dObj.matrix); hydInst.instanceMatrix.needsUpdate = true;
            spawnImpactParticles(hy.x, gy + 0.6, hy.z, '#38bdf8', 14, 7.2);
          },
        });
      });
      hydInst.instanceMatrix.needsUpdate = true;
      grp.add(hydInst);
    }
    addStreetObjects(grp, chunk);
    grp.userData.dress = dressOfChunk(chunk, grp);              // the dressing of its streets: drawn when it is near
    // its street objects as tags, [kind, x, z]: what an (i) button is put on (a tree is not an object to read)
    grp.userData.tagged = (chunk.world_objects || []).filter((o) => o && o.kind && o.kind !== 'tree' && Number.isFinite(Number(o.x)) && Number.isFinite(Number(o.z)))
      .map((o) => [String(o.kind), Number(o.x), Number(o.z)]);
    if (grp.userData.dress) grp.userData.dress.notDrawn = notDrawn;
    (chunk.world_objects || []).forEach((wo) => {
      // a signal the map gives: the junction it stands at has signals (`trafficSignalAt` draws and keeps them)
      if (wo.kind === 'traffic_signal') (world.trafficNet.signalSpots = world.trafficNet.signalSpots || []).push([wo.x, wo.z, chunk.chunk_key]);
      else if (wo.kind === 'bus_shelter') grp.add(buildCityPropMesh({ kind: 'bus_shelter', x: wo.x, z: wo.z }));
    });

    // Drivable Curbside Parked 3D Cars on Real Sloped Streets!
    (chunk.parked_cars || []).forEach((pc) => {
      const cid = `${chunk.chunk_key}_${pc.id}`;
      if (world.streamedCars.some((c) => c.id === cid)) return;
      const cm = buildVehicleMesh(pc.color || '#38bdf8', pc.class_id === 'police_cruiser', pc.class_id);
      const yawRad = ((pc.yaw_deg || 0) * Math.PI) / 180;
      const py = getStandHeight(pc.x, pc.z) + 0.10;
      const pPitch = getTerrainSlopePitch(pc.x, pc.z, yawRad, 2.1);
      cm.rotation.order = 'YXZ';
      cm.position.set(pc.x, py, pc.z);
      cm.rotation.set(pPitch, yawRad, 0);
      grp.add(cm);
      world.streamedCars.push({ id: cid, label: pc.label || 'Street Vehicle', color: pc.color, x: pc.x, z: pc.z, yaw: yawRad, class_id: pc.class_id, mesh: cm });
    });

    // Live moving traffic on the chunk's roads (the rules these cars keep are set out above `textHash`)
    if (!world.trafficNet.lanes.some((l) => l.chunkKey === chunk.chunk_key)) {
      if (!world.trafficGroup || world.trafficGroup.parent !== world.earthGroup) {
        world.trafficGroup = holdStill(new THREE.Group());
        world.earthGroup.add(world.trafficGroup);
      }
      const lanes = (chunk.roads || []).map((rd) => trafficLaneOf(chunk, rd)).filter(Boolean);
      lanes.forEach((lane) => trafficAddLane(world.trafficNet, lane));
      // a shelter the map gives is a stop for the buses on the road it stands by
      (chunk.world_objects || []).forEach((wo) => { if (wo.kind === 'bus_shelter') laneAddStop(lanes, wo.x, wo.z); });
      // places people on foot can go to from the pavement: the doors of the buildings along the streets, the benches
      (chunk.buildings || []).forEach((b) => {
        if (b.is_house || !Number.isFinite(Number(b.cx)) || !Number.isFinite(Number(b.cz))) return;
        laneAddPlace(lanes, Number(b.cx), Number(b.cz), b.kind === 'commercial' || b.kind === 'retail' ? 'shop' : 'door', Math.min(Number(b.span_x) || 10, Number(b.span_z) || 10) / 2);
      });
      (chunk.world_objects || []).forEach((wo) => { if (wo.kind === 'bench') laneAddPlace(lanes, Number(wo.x), Number(wo.z), 'bench', 0); });
      // (they are on their way already, and only those that are out at this hour: see "A town that keeps going")
      const out = cityShares(cityHourNow(), weatherNow());
      startChunkTraffic(world.trafficNet, lanes, TRAFFIC_MAX - world.chunkTraffic.length, { share: out.cars, cars: world.chunkTraffic, feet: world.passers }).forEach(addTrafficCar);
      // people on foot along its pavements (a figure is made for one the first time they come near the view)
      startChunkPassers(world.trafficNet, lanes, PASSER_MAX - world.passers.length, { share: out.feet }).forEach((p) => world.passers.push(p));
    }

    // Walk-In 1:1 User Real-Life Address Homes (with Pitched Roof, Driveway, Mailbox, Optional Pool & Driveway 3D Car!)
    (chunk.real_homes || []).forEach((hm) => {
      const hw = Number(hm.width_m) || 15.0, hd = Number(hm.depth_m) || 12.5, hh = Number(hm.height_m) || 6.7;
      const hmDoor = hm.door || 'south';
      const hmGy = siteOf({ x: hm.x, z: hm.z, w: hw, d: hd }).base;
      addWalkInBuilding(grp, {
        x: hm.x, z: hm.z, w: hw, h: hh, d: hd, door: hmDoor,
        wall: hm.wall_color || '#e2d5c3', col: hm.trim_color || '#38bdf8', style: 'home',
      });
      (grp.userData.homes = grp.userData.homes || []).push({ x: hm.x, z: hm.z, w: hw, d: hd, top: hmGy + hh + (hm.roof_style !== 'flat_modern' ? 3.2 : 0.75), ceiling: hmGy + hh - 0.45, room: true });
      standWalkIn({ x: hm.x, z: hm.z, w: hw, d: hd, door: hmDoor, style: 'home' }, 'earth', { kind: 'house', label: hm.short_address || 'Real-Life House', chunkKey: chunk.chunk_key, hp: 180 });
      if (hm.roof_style !== 'flat_modern') {
        const rCone = new THREE.Mesh(
          new THREE.ConeGeometry(Math.max(hw, hd) * 0.72, 2.9, 4),
          new THREE.MeshStandardMaterial({ color: hm.roof_color || '#3f2e21', roughness: 0.75 })
        );
        rCone.position.set(hm.x, hmGy + hh + 1.8, hm.z); rCone.rotation.y = Math.PI / 4; rCone.castShadow = true; grp.add(rCone);
      }
      const driveX = hm.x + hw * 0.34, driveZ = hm.z + hd * 0.5 + 4.4;
      grp.add(pavedOblong(driveX, driveZ, 4.4, 8.2, new THREE.MeshStandardMaterial({ color: '#64748b', roughness: 0.85 })));
      if (hm.driveway_vehicle) {
        const dv = hm.driveway_vehicle;
        const dcid = `homecar_${hm.id}`;
        if (!world.streamedCars.some((c) => c.id === dcid)) {
          const dcm = buildVehicleMesh(dv.color || '#38bdf8', dv.class_id === 'police_cruiser', dv.class_id);
          dcm.rotation.order = 'YXZ';
          dcm.position.set(driveX, getStandHeight(driveX, driveZ + 0.6) + 0.10, driveZ + 0.6);
          dcm.rotation.x = getTerrainSlopePitch(driveX, driveZ + 0.6, 0, 2.1);
          grp.add(dcm);
          world.streamedCars.push({ id: dcid, label: `${dv.label} (${hm.short_address})`, color: dv.color, x: driveX, z: driveZ + 0.6, yaw: 0, class_id: dv.class_id, mesh: dcm });
        }
      }
      if (hm.has_pool) {
        const plZ = hm.z - hd * 0.5 - 4.2;
        const [low, high] = groundUnder(hm.x, plZ, 7.5, 4.5, getStreetHeight), deep = high - low + 0.5;
        const pl = new THREE.Mesh(new THREE.BoxGeometry(7.5, deep, 4.5), new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#0284c7', emissiveIntensity: 0.35, roughness: 0.12 }));
        pl.position.set(hm.x, high + 0.12 - deep / 2, plZ); grp.add(pl);
        addCollider(hm.x, plZ, 7.5, 4.5, 'earth', { kind: 'pool', label: 'Swimming Pool', chunkKey: chunk.chunk_key, hp: 200 });
      }
      if (!world.streamedRealHomes.some((x) => x.id === hm.space_id)) {
        world.streamedRealHomes.push({
          id: hm.space_id, home_id: hm.id, label: hm.label, short: hm.short_address,
          x: hm.x, z: hm.z, w: hw, d: hd, h: hh, door: hmDoor, owner: (hm.resident_agents && hm.resident_agents[0]) || 'Owner',
        });
      }
    });

    grp.userData.chunkData = chunk;
    reseatRoadsSoon();
    grp.userData.detailGroup = detailGrp;
    grp.userData.centerXZ = [(Number(chunk.ix) || 0) * 320, (Number(chunk.iz) || 0) * 320];
    if (world.winter && world.winter.dress) world.winter.dress(grp);
    world.earthGroup.add(grp);
    holdChunkStill(grp);
    world.loadedChunks[chunk.chunk_key] = grp;
    world.roadTopsNew = null; world.roadTops = null;
    world.loadedChunkDigests[chunk.chunk_key] = chunk.digest || '';

    // Optional Non-Blocking Cached Satellite Ortho Base Overlay (default OFF so tile HTTP requests never slow 3D streaming!)
    if (world.orthoOverlay) {
      drapeChunkAerialTiles(chunk);
    }
  }

  function anchorTag(anchor) {
    // -> the start of the name of every chunk streamed for a place ("lat_lon"), as the PC writes it
    const olat = (anchor && anchor.origin_lat) || 25.7650, olon = (anchor && anchor.origin_lon) || -80.1918;
    return `${pyRound4(olat)}_${pyRound4(olon)}`;
  }

  function setGeoAnchor(anchor) {
    // The place the world is streamed for. Chunks drawn for another place (from the copy this browser keeps,
    // before the PC said where the town now is) are taken down: two towns are never drawn on one another.
    const was = anchorTag(world.geoAnchor);
    world.geoAnchor = anchor;
    world.anchorFromPc = true;
    const now = anchorTag(anchor);
    const stale = Object.keys(world.loadedChunks || {}).some((ck) => !ck.startsWith(`${now}_`));
    if (was === now && !stale) return false;
    if (!stale && !Object.keys(world.loadedChunks || {}).length) return false;
    clearEarthCache();
    streamEarthAroundCamera(true);
    return true;
  }

  function chunkIsForHere(chunk) {
    // a chunk the PC sent for a place the view has since left is not drawn
    return !world.anchorFromPc || String((chunk && chunk.chunk_key) || '').startsWith(`${anchorTag(world.geoAnchor)}_`);
  }

  function clearEarthCache() {
    world.roadTopsNew = null; world.roadTops = null;
    world.groundRev = (world.groundRev || 0) + 1;
    Object.values(world.loadedChunks || {}).forEach((g) => { if (g && g.traverse) { disposeBaked(g); freeChunkShapes(g); } });
    world.loadedChunks = {};
    world.loadedChunkDigests = {};
    world.loadedAerials = {};
    world.demChunks = {};
    world.groundNets = {};
    world.landShared = {};
    world.earthColliders = [];
    world.earthFloors = [];
    world.streamedRealHomes = [];
    world.streamedCars = [];
    world.chunkTraffic = [];
    (world.passers || []).forEach(dropPasserFigure);
    world.passers = [];
    world.waterLevels = {};
    world.madeUpWaterSquares = {};
    world.streetObjectCounts = {};
    world.landCounts = {};
    world.trafficNet = { lanes: [], cells: null };
    world.trafficGroup = null;
    world.earthStreamKey = '';
    clearTimeout(world.standInTimer); world.standInTimer = null;
    showStandInNotice('');
    if (world.earthGroup) { while (world.earthGroup.children.length) world.earthGroup.remove(world.earthGroup.children[0]); }
    if (world.aerialGroup) { while (world.aerialGroup.children.length) world.aerialGroup.remove(world.aerialGroup.children[0]); }
  }

  function refreshBrowserCacheStats() {
    WorldBrowserCache.computeStats().then((st) => {
      world.browserCacheStats.supported = st.supported;
      world.browserCacheStats.chunks = st.chunks;
      world.browserCacheStats.tiles = st.tiles;
      world.browserCacheStats.bytes = st.bytes;
    }).catch(() => {});
  }

  function streamRingFor(zoomDist) {
    // how many chunks out from the one under the view are loaded: one from close by, two from high up
    return (Number(zoomDist) || 0) >= 150 ? 2 : 1;
  }

  function showStandInNotice(text) {
    world.standInText = text || '';
    if (!world.standInEl) return;
    world.standInEl.textContent = world.standInText;
    world.standInEl.style.display = world.standInText ? 'block' : 'none';
  }

  function noteStandIns(place, coords, mapReady, streamKey) {
    // After a batch: how many of the blocks round the view are stand-ins. While some are, the view says so and asks
    // the PC again after a wait (the PC goes on fetching the real ones meanwhile, and sends those that have come).
    if (world.earthStreamKey !== streamKey) return;              // the view has moved on: a later batch does this
    const standIns = coords.filter((c) => {
      const grp = world.loadedChunks[`${place}_${c[0]}_${c[1]}`];
      return grp && chunkIsStandIn(grp.userData && grp.userData.chunkData);
    }).length;
    if (world.standInFor !== streamKey) { world.standInFor = streamKey; world.standInTries = 0; }
    clearTimeout(world.standInTimer); world.standInTimer = null;
    showStandInNotice(standInNotice(standIns, coords.length, mapReady, world.standInTries));
    const wait = standIns ? standInWaitS(world.standInTries) : 0;
    if (wait) {
      world.standInTimer = setTimeout(() => {
        world.standInTimer = null;
        if (world.earthStreamKey !== streamKey) return;
        world.standInTries += 1;
        streamEarthAroundCamera(true);
      }, wait * 1000);
    }
  }

  function letTheViewDraw() {
    // a frame is drawn, then on with the work; a page nobody is looking at draws none, and is not waited for
    return new Promise((go) => {
      if (typeof document !== 'undefined' && document.hidden) { setTimeout(go, 0); return; }
      const late = setTimeout(go, 60);
      requestAnimationFrame(() => { clearTimeout(late); setTimeout(go, 0); });
    });
  }

  async function streamEarthAroundCamera(force) {
    if (!world.earthMode && world.camMode !== 'explorer') return;
    const fx = world.cam.x + ((world.panOffset && world.panOffset.x) || 0);
    const fz = world.cam.z + ((world.panOffset && world.panOffset.z) || 0);
    const ix = Math.round(fx / 320), iz = Math.round(fz / 320);
    const place = anchorTag(world.geoAnchor);
    const scKey = `${world.sceneryOverride || 'auto_regional'}_${Number(world.terrainReliefScale ?? 1).toFixed(2)}`;
    const ring = streamRingFor(world.zoomDist);
    const anchorKey = `${place}:${ix}:${iz}:${world.deliveryMode}:${scKey}:${ring}`;
    if (!force && world.earthStreamKey === anchorKey) return;
    world.earthStreamKey = anchorKey;
    dropFarChunks(ix, iz, ring);

    const coords = [];
    for (let dx = -ring; dx <= ring; dx++) for (let dz = -ring; dz <= ring; dz++) coords.push([ix + dx, iz + dz]);
    coords.sort((a, b) => (Math.abs(a[0] - ix) + Math.abs(a[1] - iz)) - (Math.abs(b[0] - ix) + Math.abs(b[1] - iz)));
    // A block farther out that is still on show as a stand-in is asked for with the rest (the PC takes 25 at most),
    // so that it too becomes the real place, and is counted in what the view says meanwhile.
    Object.values(world.loadedChunks || {}).forEach((grp) => {
      const c = grp && grp.userData && grp.userData.chunkData;
      if (coords.length < 25 && c && chunkIsStandIn(c) && String(c.chunk_key || '').startsWith(`${place}_`)
          && !coords.some((p) => p[0] === c.ix && p[1] === c.iz)) coords.push([c.ix, c.iz]);
    });
    const known_digests = {};

    // 1. Instant <30ms Cache-First Render from Browser IndexedDB when using Auto Regional default relief
    if (scKey === 'auto_regional_1.00') {
      let cachedTurn = Promise.resolve();
      await Promise.all(coords.map(async ([cx, cz]) => {
        const ck = `${place}_${cx}_${cz}`;
        if (world.loadedChunkDigests[ck]) {
          known_digests[ck] = world.loadedChunkDigests[ck];
          return;
        }
        const cachedRec = await WorldBrowserCache.getChunk(ck);
        if (place !== anchorTag(world.geoAnchor)) return;      // the PC said the town is elsewhere meanwhile
        if (cachedRec && cachedRec.chunk && cachedRec.chunk.terrain_params) {
          world.browserCacheStats.hits += 1;
          const turn = cachedTurn; let done;
          cachedTurn = new Promise((ok) => { done = ok; });    // one block a frame, in the order they are asked for
          await turn;
          try { if (place === anchorTag(world.geoAnchor)) buildExtrudedEarthChunk(cachedRec.chunk); await letTheViewDraw(); } finally { done(); }
          if (cachedRec.digest) known_digests[ck] = cachedRec.digest;
        }
      }));
    } else {
      coords.forEach(([cx, cz]) => {
        const ck = `${place}_${cx}_${cz}`;
        if (world.loadedChunkDigests[ck]) known_digests[ck] = world.loadedChunkDigests[ck];
      });
    }

    // 2. Single Multi-Core PC CPU + Hot-RAM Batch Stream Request with Digest Delta-Skipping!
    const t0 = performance.now();
    try {
      const r = await CBM.api('/api/world-hub/chunk-batch', {
        coords,
        known_digests,
        delivery_mode: world.deliveryMode || 'ultra',
      });
      if (r && r.ok) {
        world.browserCacheStats.lastStreamMs = Math.round(performance.now() - t0);
        world.browserCacheStats.unchangedHits += (r.unchanged || []).length;
        if (Array.isArray(r.scenery_presets) && r.scenery_presets.length) world.sceneryPresets = r.scenery_presets;
        if (r.scenery_override) world.sceneryOverride = r.scenery_override;
        if (typeof r.terrain_relief_scale === 'number') world.terrainReliefScale = r.terrain_relief_scale;
        if (r.biome) applyBiomeScenery(r.biome);
        if (r.live_weather) applyLiveRegionalWeather(r.live_weather);
        for (const chk of (r.chunks || [])) {
          if (!chunkIsForHere(chk)) continue;
          buildExtrudedEarthChunk(chk);
          WorldBrowserCache.putChunk(chk);
          await letTheViewDraw();                              // (25 blocks in one go stood the view still for seconds)
        }
        if ((r.chunks || []).length) refreshBrowserCacheStats();
        noteStandIns(place, coords, r.map_ready !== false, anchorKey);
        if (world.stepClearDue) { world.stepClearDue = false; stepClearOfWalls(); }
      }
    } catch (e) {
      // Fallback to single center chunk if batch endpoint is momentarily unavailable
      CBM.api(`/api/world-hub/chunk?ix=${ix}&iz=${iz}&mode=${world.deliveryMode || 'ultra'}`).then((r) => {
        if (r && r.ok && chunkIsForHere(r)) {
          buildExtrudedEarthChunk(r);
          WorldBrowserCache.putChunk(r).then(() => refreshBrowserCacheStats());
        }
      }).catch(() => {});
    }
  }

  function toggleOrthoBaseLayer() {
    world.orthoOverlay = !world.orthoOverlay;
    if (!world.orthoOverlay) {
      world.loadedAerials = {};
      if (world.aerialGroup) { while (world.aerialGroup.children.length) world.aerialGroup.remove(world.aerialGroup.children[0]); }
      CBM.toast('🗺️ Base Layer: High-Speed Regional US Biome PBR Terrain (Zero tile lag!)');
    } else {
      Object.values(world.loadedChunks || {}).forEach((grp) => {
        if (grp && grp.userData && grp.userData.chunkData) drapeChunkAerialTiles(grp.userData.chunkData);
      });
      CBM.toast('🛰️ Base Layer: Satellite Ortho Overlay ON (Caching tiles to Browser IndexedDB & D:\\!)');
    }
    paintDrawer();
    paintWorldSidebar(world.detailEl);
  }

  function toggleDeliveryMode() {
    world.deliveryMode = world.deliveryMode === 'fast' ? 'ultra' : 'fast';
    streamEarthAroundCamera(true);
    CBM.toast(world.deliveryMode === 'ultra'
      ? '⚡ Stream Mode: ULTRA Local (Full PC CPU + Hot-RAM Flora, Architecture & Guardrails)'
      : '🚀 Stream Mode: FAST Live Delivery (~50% lighter network payload for instant streaming)');
    paintDrawer();
    paintWorldSidebar(world.detailEl);
  }

  async function precacheCurrentSector() {
    const [fx, fz] = getFocusXZ();
    const ix = Math.round(fx / 320), iz = Math.round(fz / 320);
    try {
      CBM.toast('⚡ Using PC CPU cores + Hot RAM to pre-build & cache 2.56 km² sector to D:\\ & Browser IndexedDB…');
      const r = await CBM.api('/api/world-hub/storage', {
        sub_action: 'prefetch_sector',
        ix,
        iz,
        radius_chunks: 2,
        live_osm: false,
      });
      // Also pull the 5x5 sector chunks into Browser IndexedDB for instant offline/zero-latency browser roaming!
      const coords = [];
      for (let dx = -2; dx <= 2; dx++) {
        for (let dz = -2; dz <= 2; dz++) coords.push([ix + dx, iz + dz]);
      }
      const br = await CBM.api('/api/world-hub/chunk-batch', {
        coords,
        known_digests: world.loadedChunkDigests || {},
        delivery_mode: world.deliveryMode || 'ultra',
      });
      if (br && br.ok) {
        for (const chk of (br.chunks || [])) {
          await WorldBrowserCache.putChunk(chk);
          if (Math.abs(chk.ix - ix) <= 1 && Math.abs(chk.iz - iz) <= 1) buildExtrudedEarthChunk(chk);
        }
      }
      if (r && r.storage) world.storageInfo = r.storage;
      refreshBrowserCacheStats();
      paintDrawer();
      paintWorldSidebar(world.detailEl);
      const pf = (r && r.prefetch) || {};
      CBM.toast(`✅ Cached ${pf.chunks_cached || 25} chunks (${pf.coverage_km2 || 2.56} km² · ${pf.buildings_cached || 0} 3D buildings) to D:\\ & Browser in ${pf.elapsed_ms || 0} ms!`);
    } catch (e) {
      CBM.toast(e.message || 'Sector pre-cache failed');
    }
  }

  async function syncWorldDbToDDrive() {
    try {
      const r = await CBM.api('/api/world-hub/storage', { sub_action: 'sync_world_db' });
      if (r && r.ok) {
        world.storageInfo = r.storage || world.storageInfo;
        paintDrawer();
        paintWorldSidebar(world.detailEl);
        const s = r.synced || {};
        CBM.toast(`💾 Synced World DB to D:\\TerraTwinMegaWorld\\world_db (${s.buildings_saved || 0} buildings · ${s.locations_saved || 0} locations)!`);
      }
    } catch (e) { CBM.toast(e.message || 'D:\\ World DB sync failed'); }
  }

  async function clearBrowserWorldCache() {
    await WorldBrowserCache.clearAll();
    world.browserCacheStats.chunks = 0;
    world.browserCacheStats.tiles = 0;
    world.browserCacheStats.bytes = 0;
    world.browserCacheStats.hits = 0;
    paintDrawer();
    paintWorldSidebar(world.detailEl);
    CBM.toast('🧹 Cleared Browser IndexedDB World Cache (D:\\ local copy untouched)');
  }

  async function flyToUsLocation(queryStr, preferAerial) {
    const q = String(queryStr || '').trim();
    if (!q) return;
    try {
      CBM.toast(`🌎 Teleporting to "${q}" & streaming 1:1 3D world to D:\\…`);
      const r = await CBM.api('/api/world-hub/teleport', { query: q, move_agents: 'all', set_anchor: true });
      if (r && r.ok) {
        const res = r.resolved || {};
        world.geoAnchor = r.geo_anchor || { city: res.label, label: res.label, origin_lat: res.lat, origin_lon: res.lon };
        world.homeAddrDraft = res.label || q;
        world.earthMode = true;
        world.earthFlyActive = true;
        world.inCarId = null;
        showTownGroups();
        clearEarthCache();
        world.panOffset.x = 0; world.panOffset.z = 0;
        world.terrainParams = null;
        world.cam.x = 0; world.cam.z = 14; world.cam.yaw = Math.PI; world.cam.speed = 0;
        world.stepClearDue = true;                             // (a real building may stand right there)
        if (preferAerial) {
          world.earthAlt = 125; world.zoomDist = 125;
          cycleCamMode('explorer');
        } else if (world.camMode === 'explorer') {
          cycleCamMode('third');
        }
        if (r.biome) applyBiomeScenery(r.biome);
        if (r.live_weather) applyLiveRegionalWeather(r.live_weather);
        if (r.landing_chunk) {
          buildExtrudedEarthChunk(r.landing_chunk);
          WorldBrowserCache.putChunk(r.landing_chunk).then(() => refreshBrowserCacheStats());
        }
        world.cam.y = getStandHeight(world.cam.x, world.cam.z) + 1.75;
        streamEarthAroundCamera(true);
        runExplorerHere();
        paintWorldSidebar(world.detailEl);
        CBM.toast(`📍 Arrived at ${res.label} (${res.lat}, ${res.lon})! Agents free-roaming · Press E to drive any street car!`);
      }
    } catch (e) {
      CBM.toast(e.message || 'Location or street address not found');
    }
  }

  async function buildRealLifeHomeHere(opts) {
    const o = opts || {};
    const addr = String(o.address !== undefined ? o.address : (world.homeAddrDraft || world.topTeleportDraft || '')).trim();
    try {
      CBM.toast('🏡 Building your 1:1 walk-in Real-Life Home & backing up to D:\\…');
      const r = await CBM.api('/api/world-hub/real-home', {
        address: addr,
        style_id: o.style_id || world.homeStylePick || 'modern_craftsman',
        stories: Number(o.stories || world.homeStoriesPick || 2),
        vehicle_class: o.vehicle_class || world.homeCarPick || 'electric_sedan',
        has_pool: o.has_pool !== undefined ? !!o.has_pool : !!world.homePoolPick,
        has_garage: true,
        teleport_here: true,
      });
      if (r && r.ok && r.home) {
        if (r.geo_anchor) world.geoAnchor = r.geo_anchor;
        world.earthMode = true;
        world.earthFlyActive = true;
        world.inCarId = null;
        showTownGroups();
        clearEarthCache();
        world.panOffset.x = 0; world.panOffset.z = 0;
        world.terrainParams = null;
        world.cam.x = 0; world.cam.z = (r.home.depth_m || 12) * 0.5 + 6.5; world.cam.y = getStandHeight(0, (r.home.depth_m || 12) * 0.5 + 6.5) + 1.75; world.cam.yaw = Math.PI;
        if (world.camMode === 'explorer') cycleCamMode('third');
        streamEarthAroundCamera(true);
        await refreshStandaloneWorld();
        CBM.toast(`🏡 Built & saved ${r.home.short_address} to D:\\TerraTwinMegaWorld! Walk inside to decorate or press E to drive your ${r.home.driveway_vehicle.label}!`);
      }
    } catch (e) {
      CBM.toast(e.message || 'Could not build Real-Life Home');
    }
  }

  async function triggerDDriveBackup() {
    try {
      const r = await CBM.api('/api/world-hub/storage', { sub_action: 'backup_now', reason: 'manual_3d_world_ui' });
      if (r && r.ok) {
        world.storageInfo = r.storage || world.storageInfo;
        paintDrawer();
        paintWorldSidebar(world.detailEl);
        CBM.toast(`💾 Backed up MegaWorld to D:\\ (${r.backup.backup_file} · ${r.backup.size_kb} KB)!`);
      }
    } catch (e) { CBM.toast(e.message || 'Backup failed'); }
  }

  function addWalkInBuilding(outerParent, b) {
    // Draws a building that can be walked into. What of it is felt is put up apart (`standWalkIn`).
    const { x, z, w, h: bh, d, door, wall, col, style } = b;
    const site = siteOf(b), baseGy = site.base, ramp = rampOf(b);
    const parent = new THREE.Group();
    parent.position.y = baseGy;
    outerParent.add(parent);
    const wt = 0.5, dw = 4.0, dh = 3.2;
    const wallMat = new THREE.MeshStandardMaterial({ color: paler(wall || '#2a3242', 0.36), roughness: 0.68, metalness: 0.16 });
    const roofMat = new THREE.MeshStandardMaterial({ color: '#3b424d', roughness: 0.6 });
    const floorMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('wood', 3, 3), roughness: 0.72 });
    const accMat = new THREE.MeshStandardMaterial({ color: col || '#38bdf8', emissive: col || '#38bdf8', emissiveIntensity: 0.85 });

    const addPart = (px, py, pz, sx, sy, sz, mat, _solid, bevelR) => {
      const r = bevelR !== undefined ? bevelR : Math.min(0.11, Math.min(sx, sy, sz) * 0.22);
      const m = new THREE.Mesh(getSoftBoxGeo(sx, sy, sz, r), mat);
      m.position.set(px, py, pz); m.castShadow = true; m.receiveShadow = true;
      parent.add(m);
      return m;
    };

    // Hillside Stone/Concrete Foundation Plinth so downhill edges anchor cleanly into sloped ground!
    const fndMat = getPooledStdMat('#475569', 0.85, 0.08);
    const deep = Math.max(3.8, baseGy - site.low + 0.7);           // (down to the lowest ground under it)
    addPart(x, 0.05 - deep / 2, z, w + 0.4, deep, d + 0.4, fndMat, false, 0.04);
    // The threshold, and where the ground lies lower than the floor a ramp up to it
    const [doorDx, doorDz] = door === 'north' ? [0, -1] : door === 'east' ? [1, 0] : door === 'west' ? [-1, 0] : [0, 1];
    addPart(x + doorDx * (w / 2), 0.1, z + doorDz * (d / 2), doorDx ? 0.4 : dw, 0.2, doorDz ? 0.4 : dw, fndMat, false, 0.01);
    if (ramp) {
      const up = new THREE.Mesh(rampGeo(ramp, baseGy, site.low), getPooledStdMat('#8b929c', 0.9, 0.02));
      up.receiveShadow = true; parent.add(up);
    }
    addPart(x, 0.1, z, w - 0.1, 0.2, d - 0.1, floorMat, false, 0.04);
    addPart(x, bh + 0.35, z, w + 0.95, 0.72, d + 0.95, roofMat, false, 0.14).userData.keep = !!(world.winter && world.winter.on);      // (in winter it is drawn apart: snow lies on it, and on nothing under it)
    addPart(x, bh - 0.12, z, w * 0.42, 0.12, d * 0.42, new THREE.MeshBasicMaterial({ color: '#fff7e0' }), false, 0.03);
    // Soft-beveled architectural corner pilasters for richer baseline depth
    const pilMat = getPooledStdMat('#5a6676', 0.52, 0.18);
    for (const cxS of [-1, 1]) {
      for (const czS of [-1, 1]) {
        addPart(x + cxS * (w * 0.5 + 0.06), bh * 0.5, z + czS * (d * 0.5 + 0.06), 0.46, bh + 0.15, 0.46, pilMat, false, 0.09);
      }
    }

    const wallDoor = (axis, pos, span) => {
      const sideW = Math.max(1.0, (span - dw) / 2), off = dw / 2 + sideW / 2;
      if (axis === 'x') {
        addPart(pos, bh / 2, z - off, wt, bh, sideW, wallMat, true);
        addPart(pos, bh / 2, z + off, wt, bh, sideW, wallMat, true);
        if (bh > dh) addPart(pos, dh + (bh - dh) / 2, z, wt, bh - dh, dw, wallMat, false);
        addPart(pos, dh + 0.12, z, wt + 0.24, 0.24, dw + 0.4, accMat, false);
      } else {
        addPart(x - off, bh / 2, pos, sideW, bh, wt, wallMat, true);
        addPart(x + off, bh / 2, pos, sideW, bh, wt, wallMat, true);
        if (bh > dh) addPart(x, dh + (bh - dh) / 2, pos, dw, bh - dh, wt, wallMat, false);
        addPart(x, dh + 0.12, pos, dw + 0.4, 0.24, wt + 0.24, accMat, false);
      }
    };
    if (door === 'east') wallDoor('x', x + w / 2, d); else addPart(x + w / 2, bh / 2, z, wt, bh, d, wallMat, true);
    if (door === 'west') wallDoor('x', x - w / 2, d); else addPart(x - w / 2, bh / 2, z, wt, bh, d, wallMat, true);
    if (door === 'south') wallDoor('z', z + d / 2, w); else addPart(x, bh / 2, z + d / 2, w, bh, wt, wallMat, true);
    if (door === 'north') wallDoor('z', z - d / 2, w); else addPart(x, bh / 2, z - d / 2, w, bh, wt, wallMat, true);

    addPart(x, bh - 0.35, z + (door === 'north' ? -d / 2 - 0.3 : d / 2 + 0.3), w * 0.86, 0.44, 0.22, accMat, false);

    const wood = new THREE.MeshStandardMaterial({ color: '#7c5538', roughness: 0.7 });
    const screen = new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#38bdf8', emissiveIntensity: 0.7 });
    if (style === 'office') {
      for (const [dx, dz] of [[-4.2, -2.8], [4.2, -2.8], [-4.2, 2.8], [4.2, 2.8]]) {
        addPart(x + dx, 0.55, z + dz, 2.6, 0.85, 1.3, wood, false);
        addPart(x + dx, 1.28, z + dz - 0.25, 1.1, 0.55, 0.12, screen, false);
      }
    } else if (style === 'social') {
      addPart(x, 0.55, z + 3.5, 7.0, 0.9, 1.6, new THREE.MeshStandardMaterial({ color: '#f472b6', emissive: '#f472b6', emissiveIntensity: 0.4 }), false);
      addPart(x - 6.0, 0.45, z - 1.5, 3.6, 0.65, 1.4, new THREE.MeshStandardMaterial({ color: '#38bdf8' }), false);
      addPart(x + 6.0, 0.45, z - 1.5, 3.6, 0.65, 1.4, new THREE.MeshStandardMaterial({ color: '#a855f7' }), false);
    } else if (style === 'marina') {
      const pier = pierOf(b);                                      // (its boards level with the floor inside)
      addPart(pier.x, 0.025, pier.z, pier.w, 0.35, pier.d, new THREE.MeshStandardMaterial({ map: makeCanvasTex('wood', 2, 10) }), false);
    } else if (style === 'home') {
      addPart(x - 3.4, 0.45, z - 2.4, 2.8, 0.65, 2.1, new THREE.MeshStandardMaterial({ color: col || '#6366f1' }), false);
      addPart(x + 3.0, 0.5, z - 2.0, 3.0, 0.85, 1.1, new THREE.MeshStandardMaterial({ color: '#3b82f6' }), false);
      addPart(x + 3.0, 1.85, z - 4.8, 2.6, 1.4, 0.16, screen, false);
    } else if (style === 'data_center') {
      for (const rx of [-5.2, -1.8, 1.8, 5.2]) {
        addPart(x + rx, 1.5, z - 2.8, 1.2, 2.8, 1.4, new THREE.MeshStandardMaterial({ color: '#111827' }), false);
        addPart(x + rx, 1.6, z - 2.05, 0.8, 2.1, 0.08, screen, false);
      }
    } else if (style === 'emergency') {
      const rB = new THREE.MeshStandardMaterial({ color: '#ef4444', emissive: '#ef4444', emissiveIntensity: 1.5 });
      const bB = new THREE.MeshStandardMaterial({ color: '#3b82f6', emissive: '#3b82f6', emissiveIntensity: 1.5 });
      addPart(x - 3.0, bh + 1.2, z + 2.5, 1.6, 0.8, 1.6, rB, false);
      addPart(x + 3.0, bh + 1.2, z + 2.5, 1.6, 0.8, 1.6, bB, false);
      world.beacons.push({ a: rB, b: bB });
      addPart(x - 4.2, 1.25, z - 1.5, 3.0, 2.2, 5.8, new THREE.MeshStandardMaterial({ color: '#dc2626', metalness: 0.4 }), false);
    } else if (style === 'observatory') {
      const dome = new THREE.Mesh(new THREE.SphereGeometry(w * 0.44, 18, 12, 0, Math.PI * 2, 0, Math.PI / 2),
        new THREE.MeshStandardMaterial({ color: '#cbd5e1', metalness: 0.6, roughness: 0.25 }));
      dome.position.set(x, bh + 0.6, z); parent.add(dome);
    } else if (style === 'court') {
      // Guardian Sentinel 3D Court & Log-Proof Hall (Judge Bench, Log Hash Display, Evidence Podium & 6 Waiting Benches)
      const marbleMat = new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.35, metalness: 0.2 });
      const benchMat = new THREE.MeshStandardMaterial({ color: '#475569', roughness: 0.6 });
      const cBeacon = new THREE.MeshStandardMaterial({ color: '#38bdf8', emissive: '#38bdf8', emissiveIntensity: 1.5 });
      const gBeacon = new THREE.MeshStandardMaterial({ color: '#fde047', emissive: '#eab308', emissiveIntensity: 1.4 });
      addPart(x - 4.2, bh + 1.1, z - 3.5, 1.5, 0.75, 1.5, cBeacon, false);
      addPart(x + 4.2, bh + 1.1, z - 3.5, 1.5, 0.75, 1.5, gBeacon, false);
      world.beacons.push({ a: cBeacon, b: gBeacon });
      // Elevated Sentinel Judge Bench + Cryptographic Hash Screen
      addPart(x, 0.9, z + 3.8, 5.4, 1.6, 1.5, marbleMat, false);
      addPart(x, 2.15, z + 4.1, 3.8, 0.9, 0.12, screen, false);
      // Evidence Podium
      addPart(x, 0.62, z + 0.6, 1.6, 1.1, 1.0, wood, false);
      // 6 Waiting Room / Defendant Dock Benches
      for (const bxOff of [-4.8, 0.0, 4.8]) {
        for (const bzOff of [-2.2, 2.4]) {
          addPart(x + bxOff, 0.35, z + bzOff * 0.5 - 1.2, 3.2, 0.55, 0.85, benchMat, false);
        }
      }
    } else if (style === 'jail') {
      // Guardian Sentinel 3D Holding Cells (Steel Bars + Cyan Laser Integrity Fields + Central Review Console + Beacons)
      const barMat = new THREE.MeshStandardMaterial({ color: '#94a3b8', metalness: 0.85, roughness: 0.25 });
      const fieldMat = new THREE.MeshStandardMaterial({ color: '#f59e0b', emissive: '#d97706', emissiveIntensity: 0.65, transparent: true, opacity: 0.26 });
      const aBeacon = new THREE.MeshStandardMaterial({ color: '#f59e0b', emissive: '#f59e0b', emissiveIntensity: 1.6 });
      const rBeacon = new THREE.MeshStandardMaterial({ color: '#ef4444', emissive: '#ef4444', emissiveIntensity: 1.6 });
      addPart(x - 4.0, bh + 1.1, z - 3.5, 1.5, 0.75, 1.5, aBeacon, false);
      addPart(x + 4.0, bh + 1.1, z - 3.5, 1.5, 0.75, 1.5, rBeacon, false);
      world.beacons.push({ a: aBeacon, b: rBeacon });
      // Central Sentinel Integrity Prompt Review Terminal
      addPart(x, 0.65, z, 2.8, 1.1, 1.2, new THREE.MeshStandardMaterial({ color: '#0f172a', metalness: 0.6 }), false);
      addPart(x, 1.48, z, 2.2, 0.65, 0.10, screen, false);
      // 6 Holding Cell Dividers & Front Steel Bars
      for (const cxOff of [-5.4, 0.0, 5.4]) {
        for (const czOff of [-3.2, 3.2]) {
          const frontZ = z + (czOff < 0 ? -1.4 : 1.4);
          addPart(x + cxOff, 1.45, frontZ, 3.8, 2.7, 0.06, fieldMat, false);
          for (let bi = -1.6; bi <= 1.61; bi += 0.64) {
            addPart(x + cxOff + bi, 1.45, frontZ, 0.09, 2.75, 0.09, barMat, false);
          }
        }
      }
    } else {
      addPart(x, 0.6, z - 2.2, 4.2, 1.0, 1.3, wood, false);
    }
    const detailLv = getBuildingDetailLevel(b.id, b);
    if (detailLv >= 2) {
      renderBuildingUpgradeDetails(parent, b, detailLv);
    }
    floorMat.userData.dry = true;
    bakeGroup(parent);                  // some forty boxes become three shapes (and its wooden floor, which is textured)
    keepDry(parent);
  }

  function rebuildCanonicalVenues() {
    if (!world.viceBackdropGroup) return;
    clearBaked(world.viceBackdropGroup);
    world.viceColliders = []; world.viceFloors = [];
    const roofTileMat = new THREE.MeshStandardMaterial({ color: '#3f2e21', roughness: 0.78 });
    const driveMat = new THREE.MeshStandardMaterial({ color: '#64748b', roughness: 0.86 });
    const plazaMat = new THREE.MeshStandardMaterial({ map: makeCanvasTex('sidewalk', 4, 4), roughness: 0.8 });
    VENUES.forEach((v) => {
      addWalkInBuilding(world.viceBackdropGroup, v);
      const hd = v.d / 2;
      standWalkIn(v, 'vice', { kind: (v.zone === 'residential' || v.style === 'home') ? 'house' : 'building', label: v.short || v.label, hp: 220 });

      if (v.zone === 'residential' || v.style === 'home') {
        const vGy = siteOf(v).base;
        // True-to-life Residential Neighborhood pitched roof & concrete driveway connecting to the residential street
        const cone = new THREE.Mesh(new THREE.ConeGeometry(Math.max(v.w, v.d) * 0.72, 2.7, 4), roofTileMat);
        cone.position.set(v.x, vGy + v.h + 1.7, v.z); cone.rotation.y = Math.PI / 4; cone.castShadow = true;
        world.viceBackdropGroup.add(cone);
        const dirZ = v.door === 'north' ? -1 : 1;
        const drvX = v.x + 3.2, drvZ = v.z + dirZ * (hd + 5.2);
        world.viceBackdropGroup.add(pavedOblong(drvX, drvZ, 3.8, 10.5, driveMat));
      } else {
        // Business / Civic District paved forecourt plaza connecting building entrance to street sidewalk
        world.viceBackdropGroup.add(pavedOblong(v.x, v.z, v.w + 3.2, v.d + 3.2, plazaMat));
      }
    });
  }

  function initThreeScene(cv) {
    winterNow();
    // A colour written '#8a9b7c' is how it looks on a screen; the light is reckoned in linear numbers. Without this
    // three.js (r147) took the one for the other, and the whole town came out bleached.
    if (THREE.ColorManagement) THREE.ColorManagement.legacyMode = false;
    const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: true, alpha: true, powerPreference: 'high-performance' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    if (THREE.sRGBEncoding) renderer.outputEncoding = THREE.sRGBEncoding;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;           // (`aimShadows` says when)
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.14;

    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2(0xd98462, 0.0014);
    const camera = new THREE.PerspectiveCamera(68, 1.6, 0.2, 3400);

    const hemi = new THREE.HemisphereLight(0xffe4d6, 0x3b4d36, 0.72); scene.add(hemi);
    const sun = new THREE.DirectionalLight(0xffb37a, 1.3);
    sun.position.set(110, 160, 90); sun.castShadow = true;
    const shadowRes = world.deliveryMode === 'fast' ? 1024 : 2048;
    sun.shadow.mapSize.set(shadowRes, shadowRes);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.02;
    sun.shadow.camera.near = 20; sun.shadow.camera.far = 420;
    sun.shadow.camera.left = -160; sun.shadow.camera.right = 160;
    sun.shadow.camera.top = 160; sun.shadow.camera.bottom = -160;
    scene.add(sun);
    scene.add(sun.target);

    world.renderer = renderer; world.scene = scene; world.camera = camera;
    world.sunLight = sun; world.hemiLight = hemi;
    world.colliders = []; world.viceColliders = []; world.earthColliders = []; world.dynamicColliders = [];
    world.impactGroup = null; world.impactPool = [];
    world.trafficLights = []; world.beacons = []; world.roadMaterials = []; world.roadMatSets = {};

    const ground = new THREE.Mesh(new THREE.PlaneGeometry(9600, 9600), new THREE.MeshStandardMaterial({ map: makeBiomeGroundTex(world.activeBiome, 420, 420), roughness: 0.92 }));
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground);
    world.groundMesh = ground;
    world.horizonGroup = new THREE.Group(); scene.add(world.horizonGroup);
    applyBiomeScenery(world.activeBiome);

    // Canonical Zoned Walk-In Venues ONLY (zero synthetic grid roads or fake high-rise blocks — 100% real streamed map roads & parcels!)
    holdStill(scene);
    const viceBg = holdStill(new THREE.Group());
    viceBg.visible = !world.earthFlyActive;
    scene.add(viceBg);
    world.viceBackdropGroup = viceBg;
    rebuildCanonicalVenues();

    world.earthGroup = holdStill(new THREE.Group()); scene.add(world.earthGroup);
    world.aerialGroup = new THREE.Group(); scene.add(world.aerialGroup);
    world.dynamicGroup = new THREE.Group(); scene.add(world.dynamicGroup);
    world.propsGroup = new THREE.Group(); scene.add(world.propsGroup);
    world.blueprintGroup = new THREE.Group(); scene.add(world.blueprintGroup);
    world.decorGroup = new THREE.Group(); scene.add(world.decorGroup);
    world.missionGroup = new THREE.Group(); scene.add(world.missionGroup);
    world.visitorGroup = new THREE.Group(); scene.add(world.visitorGroup);
    world.builderGroup = new THREE.Group(); scene.add(world.builderGroup);

    world.cars.forEach((c) => {
      c.mesh = buildVehicleMesh(c.color, c.police);
      c.mesh.rotation.order = 'YXZ';
      c.mesh.position.set(c.x, getStandHeight(c.x, c.z) + 0.10, c.z);
      c.mesh.rotation.set(getTerrainSlopePitch(c.x, c.z, c.yaw, 2.1), c.yaw, 0);
      scene.add(c.mesh);
    });
    const defaultRide = { Atlas: 'offroad_suv', Nova: 'electric_sedan', Koda: 'gt_coupe', Vega: 'pickup_truck' };
    world.agents.forEach((a) => {
      a.mesh = buildHumanoidMesh(a.color, false, lookFor(a.name, a.color)); a.mesh.position.set(a.x, getStandHeight(a.x, a.z), a.z); scene.add(a.mesh);
      a.carMesh = buildVehicleMesh(a.color, a.name === 'Atlas', defaultRide[a.name] || 'electric_sedan');
      a.carMesh.rotation.order = 'YXZ';
      a.carMesh.visible = false; scene.add(a.carMesh);
    });
    world.ownerMesh = buildHumanoidMesh('#f59e0b', false, lookFor('Owner')); world.ownerMesh.visible = false; scene.add(world.ownerMesh);

    const rainGeo = new THREE.BufferGeometry();
    const rainPos = new Float32Array(1200 * 3);
    for (let i = 0; i < 1200; i++) {
      rainPos[i * 3] = (Math.random() - 0.5) * 120; rainPos[i * 3 + 1] = Math.random() * 38; rainPos[i * 3 + 2] = (Math.random() - 0.5) * 120;
    }
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPos, 3));
    world.rainPoints = new THREE.Points(rainGeo, new THREE.PointsMaterial({ color: '#bae6fd', size: 0.25, transparent: true, opacity: 0.72 }));
    world.rainPoints.visible = false; scene.add(world.rainPoints);

    showTownGroups();
    world.stepClearDue = world.townHidden;
    rebuildDynamicSceneObjects();
    applyWeatherLighting();
    streamEarthAroundCamera(true);
    return renderer;
  }

  function townStyle(b) {
    return b.zone === 'residential' || b.owner ? 'home' : b.kind === 'data_center' ? 'data_center' : b.kind === 'emergency_services' ? 'emergency' : 'custom';
  }
  function rebuildDynamicSceneObjects() {
    if (!world.scene) return;
    // (only the level of each is drawn: what was done to it, by whom and when is not)
    const upSig = VENUES.map((v) => getBuildingDetailLevel(v.id, v)).join('');
    if (upSig !== world._venueUpgradeSig) {
      const hadPrev = world._venueUpgradeSig !== undefined;
      world._venueUpgradeSig = upSig;
      if (hadPrev) rebuildCanonicalVenues();
    }
    const bSig = JSON.stringify([(world.buildings || []).map((b) => [b.id, b.x, b.z, b.kind, b.door, getBuildingDetailLevel(b.id, b)])]);
    const pSig = JSON.stringify([(world.cityProps || []).map((p) => [p.id, p.x, p.z, p.kind, p.verification_status, getBuildingDetailLevel(p.id, p), p.detail || 0, p.heading_deg || 0])]);
    const needDynColliders = (bSig !== world.dynamicSig) || (pSig !== world.propsSig);
    if (bSig !== world.dynamicSig && world.dynamicGroup) {
      world.dynamicSig = bSig;
      clearBaked(world.dynamicGroup);
      (world.buildings || []).forEach((b) => {
        const bw = b.w || 14, bh = b.h || 6.6, bd = b.d || 12;
        const isRes = b.zone === 'residential' || Boolean(b.owner);
        addWalkInBuilding(world.dynamicGroup, {
          id: b.id, detail_level: b.detail_level || 1,
          x: b.x, z: b.z, w: bw, h: bh, d: bd, door: b.door || 'south',
          wall: b.color || (isRes ? '#e2d5c3' : '#273142'), col: b.accent || '#38bdf8',
          style: townStyle(b),
        });
        if (isRes) {
          const cone = new THREE.Mesh(
            new THREE.ConeGeometry(Math.max(bw, bd) * 0.72, 2.5, 4),
            new THREE.MeshStandardMaterial({ color: '#3f2e21', roughness: 0.78 })
          );
          cone.position.set(b.x, siteOf({ x: b.x, z: b.z, w: bw, d: bd }).base + bh + 1.6, b.z); cone.rotation.y = Math.PI / 4;
          world.dynamicGroup.add(cone);
        }
      });
    }
    if (pSig !== world.propsSig && world.propsGroup) {
      world.propsSig = pSig;
      rebuildCityProps();
    }
    if (needDynColliders) {
      world.dynamicColliders = []; world.dynamicFloors = [];
      (world.buildings || []).forEach((b) => {
        const isRes = b.zone === 'residential' || Boolean(b.owner);
        const bm = { kind: isRes ? 'house' : 'building', label: b.label || 'Building', id: b.id || b.label, hp: 190 };
        standWalkIn({ id: b.id, detail_level: b.detail_level, x: b.x, z: b.z, w: b.w, d: b.d, door: b.door, style: townStyle(b) }, 'dynamic', bm);
      });
      (world.cityProps || []).forEach((p) => {
        const k = p.kind || 'osm_building';
        cityPropSolids(p).forEach(([bx, bz, bw, bd]) => addCollider(bx, bz, bw, bd, 'dynamic', {
          kind: k === 'osm_building' ? 'building' : 'city_prop',
          label: p.label || (k === 'neon_arch' ? 'Neon Arch Pillar' : k.replace(/_/g, ' ')),
          id: p.id,
          hp: k === 'osm_building' ? 200 : k === 'neon_arch' ? 95 : 85,
        }));
      });
    }
    const bpSig = JSON.stringify((world.explorerBlueprints || []).map((bp) => [bp.ref, bp.x, bp.z]));
    if (bpSig !== world.blueprintSig && world.blueprintGroup) {
      world.blueprintSig = bpSig;
      while (world.blueprintGroup.children.length) world.blueprintGroup.remove(world.blueprintGroup.children[0]);
      const wfMat = new THREE.MeshBasicMaterial({ color: '#fbbf24', wireframe: true, transparent: true, opacity: 0.55 });
      (world.explorerBlueprints || []).forEach((bp) => {
        const bw = Math.max(1.0, Number(bp.width_m) || 2.0), bd = Math.max(1.0, Number(bp.depth_m) || 2.0), bh = Math.max(1.4, Number(bp.height_m) || 3.0);
        const ghost = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bd), wfMat);
        ghost.position.set(bp.x || 0, getStandHeight(bp.x || 0, bp.z || 0) + bh / 2, bp.z || 0);
        world.blueprintGroup.add(ghost);
      });
    }
    const mSig = JSON.stringify((world.missions || []).filter((m) => m.status !== 'completed').map((m) => [m.id, m.x, m.z]));
    if (mSig !== world.missionSig && world.missionGroup) {
      world.missionSig = mSig;
      while (world.missionGroup.children.length) world.missionGroup.remove(world.missionGroup.children[0]);
      (world.missions || []).filter((m) => m.status !== 'completed').forEach((m) => {
        const beam = new THREE.Mesh(
          new THREE.CylinderGeometry(1.3, 1.3, 18, 16, 1, true),
          new THREE.MeshBasicMaterial({ color: '#fbbf24', transparent: true, opacity: 0.28, side: THREE.DoubleSide })
        );
        beam.position.set(m.x, getGroundHeight(m.x, m.z + 10) + 9, m.z + 10);
        world.missionGroup.add(beam);
      });
    }
    const bsqSig = JSON.stringify((world.builderSquad || []).map((b) => [b.id, b.color]));
    if (bsqSig !== world.builderSig && world.builderGroup) {
      world.builderSig = bsqSig;
      while (world.builderGroup.children.length) world.builderGroup.remove(world.builderGroup.children[0]);
      world.builderMeshes = {};
      (world.builderSquad || []).forEach((b) => {
        const bm = buildHumanoidMesh(b.color || '#38bdf8', false, lookFromSeed(`builder:${b.id}`, b.color || '#38bdf8'));
        if (bm.userData && bm.userData.plumbMat) {
          bm.userData.plumbMat.color.set('#38bdf8');
          bm.userData.plumbMat.emissive.set('#38bdf8');
        }
        const bx = Number(b.x) || 0, bz = Number(b.z) || 24;
        bm.position.set(bx, getStandHeight(bx, bz), bz);
        world.builderGroup.add(bm);
        const cm = buildVehicleMesh(b.color || '#38bdf8', false, b.vehicle_class || 'pickup_truck');
        cm.rotation.order = 'YXZ';
        cm.visible = false;
        world.builderGroup.add(cm);
        world.builderMeshes[b.id] = { mesh: bm, carMesh: cm };
      });
    }
    const activeDetainees = (world.sentinelJail && world.sentinelJail.active_detainees) || [];
    const vSig = JSON.stringify([
      (world.visitors || []).map((v) => [v.id, v.color, v.in_jail]),
      activeDetainees.map((d) => [d.handle, d.cell_id]),
    ]);
    if (vSig !== world.visitorSig && world.visitorGroup) {
      world.visitorSig = vSig;
      while (world.visitorGroup.children.length) world.visitorGroup.remove(world.visitorGroup.children[0]);
      world.visitorMeshes = {};
      (world.visitors || []).forEach((v) => {
        const vm = buildHumanoidMesh(v.in_jail ? '#f97316' : (v.color || '#f472b6'), true, lookFromSeed(`visitor:${v.id}`, v.in_jail ? '#f97316' : (v.color || '#f472b6')));
        if (v.in_jail && vm.userData && vm.userData.plumbMat) {
          vm.userData.plumbMat.color.set('#ef4444');
          vm.userData.plumbMat.emissive.set('#ef4444');
        }
        vm.position.set(v.x || 0, 0, v.z || 140);
        world.visitorGroup.add(vm);
        world.visitorMeshes[v.id] = vm;
      });
      // Also render any detained drill/external agent directly inside their 3D Sentinel Jail holding cell!
      activeDetainees.forEach((dt) => {
        const alreadyVis = (world.visitors || []).some((v) =>
          (v.owner_handle || '').toLowerCase() === (dt.handle || '').toLowerCase() ||
          (v.name || '').toLowerCase() === (dt.agent_name || '').toLowerCase()
        );
        const alreadyLocal = AGENT_NAMES.some((nm) => nm.toLowerCase() === (dt.agent_name || '').toLowerCase());
        if (!alreadyVis && !alreadyLocal) {
          const dm = buildHumanoidMesh('#f97316', true);
          if (dm.userData && dm.userData.plumbMat) {
            dm.userData.plumbMat.color.set('#ef4444');
            dm.userData.plumbMat.emissive.set('#ef4444');
          }
          dm.position.set(dt.x || 18, getStandHeight(dt.x || 18, dt.z || -96), dt.z || -96);
          world.visitorGroup.add(dm);
          world.visitorMeshes['jail_' + dt.handle] = dm;
        }
      });
    }
    // Furniture is drawn inside a building that is drawn, and nowhere else: each piece stands where its place in
    // the room (dx, dz from the middle) puts it in the building as it stands in the view (`interiorSpaceDrawn`).
    // A room whose building is not in the view (a venue while looking round somewhere else on Earth, a building
    // that is gone) is not drawn at all, so nothing is ever left standing in a street.
    const homes = Object.keys(world.interiors || {}).concat(Object.keys(world.interiorStyles || {}))
      .filter((sid, i, all) => all.indexOf(sid) === i).map((sid) => { const m = interiorSpaceDrawn(sid); return m ? [sid, m.x, m.z, m.w, m.d] : [sid]; });
    const dSig = JSON.stringify([world.interiors || {}, world.interiorStyles || {}, homes]);
    if (dSig !== world.decorSig && world.decorGroup) {
      world.decorSig = dSig;
      clearBaked(world.decorGroup);
      const roomGroups = {};
      const roomGroup = (sid, meta) => {                          // everything in one room, shown or hidden together
        if (!roomGroups[sid]) {
          roomGroups[sid] = new THREE.Group();
          roomGroups[sid].userData.room = { sid, x: meta.x, z: meta.z, w: meta.w || 13, d: meta.d || 11 };
          roomGroups[sid].visible = false;
          world.decorGroup.add(roomGroups[sid]);
        }
        return roomGroups[sid];
      };
      // Render themed floor accents & cove lighting inside styled buildings
      Object.entries(world.interiorStyles || {}).forEach(([sid, st]) => {
        const meta = interiorSpaceDrawn(sid);
        if (!meta || !st) return;
        const mGy = siteOf(meta).base;
        const fw = (meta.w || 13) - 0.6, fd = (meta.d || 11) - 0.6;
        const flMat = new THREE.MeshStandardMaterial({ color: st.floor_color || '#334155', roughness: st.floor_style === 'carrara_marble' ? 0.18 : 0.65, metalness: 0.15 });
        const fl = new THREE.Mesh(new THREE.BoxGeometry(fw, 0.06, fd), flMat);
        fl.position.set(meta.x, mGy + 0.19, meta.z); fl.receiveShadow = true;
        roomGroup(sid, meta).add(fl);
        if (st.lighting_color) {
          const coveMat = new THREE.MeshBasicMaterial({ color: st.lighting_color });
          const cove = new THREE.Mesh(new THREE.BoxGeometry(fw * 0.85, 0.08, 0.12), coveMat);
          cove.position.set(meta.x, mGy + (meta.h || 5.4) - 0.35, meta.z - fd * 0.44);
          roomGroup(sid, meta).add(cove);
        }
      });
      let shown = 0, hidden = 0;
      const spots = [];
      world.roomColliders = [];
      Object.entries(world.interiors || {}).forEach(([sid, items]) => {
        if (!Array.isArray(items)) return;
        const room = interiorSpaceDrawn(sid);
        items.forEach((it) => {
          const at = room ? interiorPieceSpot(room, it) : null;
          if (!at) { hidden++; return; }
          const mesh = keepDry(bakeGroup(buildDetailedInteriorMesh({ ...it, x: at[0], z: at[1] })));
          mesh.userData.piece = it;                       // (the piece a mesh is, for whoever looks into the scene)
          roomGroup(sid, room).add(mesh);
          spots.push({ x: at[0], z: at[1], it, sid });
          solidPiece(room, it, at[0], at[1]);
          shown++;
        });
      });
      world.decorSpots = spots;
      world.decorCounts = { shown, hidden };
      showRoomsNear();
    }
  }

  // ---- Winter (world-winter.js): on its days it snows, and the town lies under snow
  function winterNow() {
    // -> the winter of this view: {on, fall: how hard it snows, 0 to 1}
    const w = world.winter || (world.winter = { on: false, fall: 0 }), now = Date.now();
    if (!winterOn) return w;                             // (a page that was not given world-winter.js: no winter)
    if (!w.asked || now - w.asked > 5000) {
      w.asked = now;
      w.on = winterOn(now, typeof location !== 'undefined' ? location.search : '');
      w.fall = w.on ? snowfallAt(now) : 0;
    }
    return w;
  }
  function weatherNow() { return winterNow().on ? winterWeather(world.weather, true) : world.weather; }

  function tendWinter(dt) {
    const was = winterNow();
    if (!was.tend) {
      if (!was.on) return;
      world.winter = Object.assign(makeWinter({
        THREE, world, heightAt: getStandHeight, small: world.deliveryMode === 'fast' || (CBM.sharpLeast || 1) < 1,
        taken: (x, z, r) => isBlocked(x, z, r) || VENUES.some((v) => Math.abs(x - v.x) < v.w / 2 + 6 + r && Math.abs(z - v.z) < v.d / 2 + 14 + r),
      }), { on: was.on, fall: was.fall, asked: was.asked });
      applyWeatherLighting();
    }
    const eye = world.camera.position;
    const room = buildingsBetween(eye.x, eye.z, eye.x, eye.z).find((v) => v.room && !v.rings && eye.y < v.top && inBuilding(v, eye.x, eye.z, 0));
    world.winter.tend(dt, Date.now(), room || null);
  }

  function applyWeatherLighting() {
    if (!world.scene || !world.sunLight || !world.hemiLight) return;
    const w = weatherNow();
    const wet = Number((world.graphics && world.graphics.road_wetness) ?? (w === 'rain' ? 0.9 : w === 'sunset' ? 0.45 : 0.15));
    world.roadMaterials.forEach((m) => { m.roughness = Math.max(0.08, 0.85 - wet * 0.72); m.metalness = 0.1 + wet * 0.55; });
    applyCityLook(true);
    if (world.rainPoints) world.rainPoints.visible = (w === 'rain');
  }

  // The town's colours were picked while they came out bleached (see `initThreeScene`). In their true colours the
  // light has to be fuller for the same town: more of it from the sky all round, and a brighter picture.
  const SKY_FILL = 1.7, PICTURE_LIFT = 1.32;

  function skyWay() {
    // which way the picture is taken: {turn, tilt}, as the camera stands (it looks down on the one being played)
    if (!world.camera) return { turn: world.cam.yaw || 0, tilt: world.cam.pitch || 0 };
    const d = world.camera.getWorldDirection(world.skyDir || (world.skyDir = new THREE.Vector3()));
    return { turn: Math.atan2(d.x, d.z), tilt: Math.asin(Math.max(-1, Math.min(1, d.y))) };
  }
  function skyRows(tilt, high) {
    // -> the row of the screen each of the four colours of the sky is at: overhead, half way, low down, the horizon
    const tanV = Math.tan((CAMERA_FOV_DEG * Math.PI) / 360);
    return [0.95, 0.42, 0.14, 0].map((up) => (high / 2) * (1 - Math.tan(Math.max(-1.45, Math.min(1.45, up - tilt))) / tanV));
  }

  function lightFromSky(look) {
    // What shines things reflect, and the light that comes from all round, is the sky as it is now: made again when
    // the sky has changed enough to tell.
    if (!world.renderer || !world.scene) return;
    const key = [look.day, look.glow, look.dull].map((v) => Math.round((v || 0) * 8)).join('|');
    if (world.skyLightKey === key) return;
    const made = buildProceduralSkyEnvMap(world.renderer, look);
    if (!made) return;
    if (world.skyLight) world.skyLight.dispose();
    world.skyLight = made; world.skyLightKey = key;
    world.scene.environment = made.texture;
  }

  // How far round the view shadows fall, in metres to each side: as little as the view needs, for the same picture
  // of them is spread over it. From the street they are twice as sharp as they were; from high up they reach further.
  const SHADOW_REACH = [[25, 80], [70, 120], [150, 180], [1e9, 280]];
  function shadowReach(zoom) { return SHADOW_REACH.find((s) => zoom <= s[0])[1]; }

  function aimShadows(x, y, z) {
    const sun = world.sunLight, cam = sun.shadow.camera, dir = (world.look || applyCityLook(false)).sun.dir;
    const third = world.camPose || world.camMode === 'explorer', reach = shadowReach(third ? (world.zoomDist || 0) : 0);
    const texel = (reach * 2) / sun.shadow.mapSize.x, back = reach + 170;
    if (world.shadowReach !== reach) {
      world.shadowReach = reach;
      cam.left = -reach; cam.right = reach; cam.top = reach; cam.bottom = -reach;
      cam.near = 10; cam.far = back * 2 + 60;
      cam.updateProjectionMatrix();
      sun.shadow.normalBias = 0.03 + texel * 0.9;
      world.shadowAt = '';
    }
    // most of what is seen lies ahead: the middle of the shadows does too
    const way = skyWay(), ahead = reach * 0.55 * Math.cos(way.tilt);
    x += Math.sin(way.turn) * ahead; z += Math.cos(way.turn) * ahead;
    // It is moved by whole dots of the picture only (across it and up it, as the sun looks at it), so that the edges
    // of the shadows do not crawl as one walks.
    const rl = Math.hypot(dir[2], dir[0]) || 1, r = [dir[2] / rl, 0, -dir[0] / rl];
    const u = [dir[1] * r[2] - dir[2] * r[1], dir[2] * r[0] - dir[0] * r[2], dir[0] * r[1] - dir[1] * r[0]];
    const snap = (v, step) => Math.round(v / step) * step, step = texel * 8;
    const a = snap(x * r[0] + z * r[2], step), b = snap(x * u[0] + y * u[1] + z * u[2], step), c = snap(x * dir[0] + y * dir[1] + z * dir[2], 8);
    const at = `${a}|${b}|${c}|${dir}`, tx = r[0] * a + u[0] * b + dir[0] * c, ty = r[1] * a + u[1] * b + dir[1] * c, tz = r[2] * a + u[2] * b + dir[2] * c;
    // What casts them is drawn a second time for it, so that is done every other frame (less often on a machine that
    // is falling behind), and at once when the picture has moved.
    world.shadowAge = (world.shadowAge || 0) + 1;
    const every = 2 + Math.min(2, (world.sharp && world.sharp.step) || 0);
    if (at !== world.shadowAt || world.shadowAge >= every) {
      world.shadowAt = at; world.shadowAge = 0;
      sun.position.set(tx + dir[0] * back, ty + dir[1] * back, tz + dir[2] * back);
      sun.target.position.set(tx, ty, tz);
      sun.target.updateMatrixWorld();
      world.renderer.shadowMap.needsUpdate = true;
    }
  }

  function applyCityLook(force) {
    // The light on the town, by its own hour and its weather (`cityLook`): the sun or the moon, the sky's light,
    // the haze, the street lamps and the windows. Worked out afresh a few times a minute; -> the look.
    const winter = winterNow();
    const stamp = `${world.weather}|${winter.on}|${Math.floor(Date.now() / 20000)}|${world.geoAnchor ? world.geoAnchor.origin_lon : ''}`;
    if (!force && world.look && world.lookStamp === stamp) return world.look;
    const usual = cityLook(weatherNow(), cityHourNow()), look = winter.on ? winterLook(usual, winter.fall) : usual;
    world.look = look; world.lookStamp = stamp;
    if (world.sunLight && world.hemiLight && world.scene && world.scene.fog) {
      world.sunLight.color.set(look.sun.color); world.sunLight.intensity = look.sun.intensity;
      world.hemiLight.intensity = look.hemi * SKY_FILL;
      world.scene.fog.color.set(look.fog.color); world.scene.fog.density = look.fog.density;
      lightFromSky(look);
    }
    if (world.renderer) world.renderer.toneMappingExposure = ((world.graphics && Number(world.graphics.exposure)) || 1.14) * look.exposure * PICTURE_LIFT;
    if (world.lampBulbMat) {
      world.lampBulbMat.color.set(look.lamps ? '#fff3b0' : '#8b8f86');
    }
    let pools = 0, fronts = 0;
    Object.values(world.loadedChunks || {}).forEach((g) => {
      const u = (g && g.userData) || {};
      if (u.lampPools) { u.lampPools.visible = look.lamps; pools++; }
      (u.windowMats || []).forEach((m) => { m.emissiveIntensity = look.windows * 3.4; fronts++; });
    });
    world.lookCounts = { pools, fronts };
    return look;
  }

  function interiorSpaceDrawn(sid) {
    // -> the building a room belongs to, as it stands in the view right now ({x, z, w, d}), or null when that
    // building is not drawn
    const hm = (world.streamedRealHomes || []).find((x) => x.id === sid);
    if (hm) return hm;
    if (world.townHidden) return null;
    if (!world.earthFlyActive) {
      const v = VENUES.find((x) => x.id === sid);
      if (v) return v;
    }
    const b = (world.buildings || []).find((x) => (x.id || x.kind) === sid);
    return b ? { x: b.x, z: b.z, w: b.w || 14, d: b.d || 12, h: b.h, door: b.door || 'south' } : null;
  }

  function showObjectTag(spot) {
    // Shows the tag of an object in the card at the corner of the view; null puts the card down. A tag is shown
    // only when it is asked for: by the (i) button of an object that has been walked up to, or by the tag
    // button of the furnishing strip (a bare kind, before a piece of it is placed). It stays until it is closed,
    // its button is pressed again, or its object is left behind (`lookForInfo`).
    const el = world.tagCardEl;
    if (!el) return;
    const card = spot ? objectCard(spot, world.itemLibrary, world.interiorCatalog) : null;
    if (!card) {
      el.style.display = 'none'; world.tagCardFor = null; world.tagCardKey = '';
      return;
    }
    const placed = Number.isFinite(spot.x) && Number.isFinite(spot.z);
    world.tagCardFor = { kind: card.kind, x: placed ? spot.x : null, z: placed ? spot.z : null };
    world.tagCardKey = placed ? infoSpotKey(spot) : '';
    const line = (head, body) => h('div', { style: 'margin-top:5px' },
      h('span', { style: 'font-weight:700;color:#7dd3fc', text: head }), h('span', { text: ' ' + body }));
    el.replaceChildren(...[
      h('div', { style: 'display:flex;align-items:flex-start;gap:8px' },
        h('div', { style: 'flex:1 1 auto;font-weight:800;font-size:13px', text: card.title }),
        h('button', { class: 'small', style: 'border-radius:999px;padding:0 7px', title: 'Close', onclick: () => showObjectTag(null) }, '✕')),
      card.name ? h('div', { style: 'color:#fbbf24;font-size:11px', text: '“' + card.name + '”' + (card.by ? ' · placed by ' + card.by : '') }) : null,
      card.what ? line('What it is:', card.what) : null,
      card.where ? line('Where it goes:', card.where) : null,
      card.rules.length ? h('div', { style: 'margin-top:5px;font-weight:700;color:#7dd3fc', text: 'Its rules:' }) : null,
      card.rules.length ? h('ul', { style: 'margin:2px 0 0 16px;padding:0' }, ...card.rules.map((r) => h('li', { text: r }))) : null,
    ].filter(Boolean));
    el.style.display = 'block';
  }

  function showPieceTag(it) {
    // the tag of a kind of furniture chosen in the furnishing strip, before a piece of it is placed
    showObjectTag(it ? { kind: it.mesh_kind || it.kind, it } : null);
  }

  function infoSpotsHere() {
    // Every object within reach of whoever is played that the library has an entry for:
    // [{kind, x, z, top, it?, label?, by?}]. None while they drive, while the view is the map from above, or
    // while they dress: an object is read by walking up to it.
    const lib = world.itemLibrary;
    if (!lib || !lib.items || !world.cam || world.inCarId || world.camMode === 'explorer' || world.wardrobe) return [];
    const px = world.cam.x, pz = world.cam.z, reach = INFO_NEAR_M, out = [];
    const take = (kind, x, z, more) => {
      const k = libraryKind(kind, lib);
      if (!k || !Number.isFinite(x) || !Number.isFinite(z) || Math.hypot(x - px, z - pz) > reach) return;
      out.push({ kind: k, x, z, top: Math.min(Number(lib.items[k][2]) || 1, INFO_BUTTON_UP_M) + 0.3, ...(more || {}) });
    };
    if (world.insideBuilding) {
      (world.decorSpots || []).forEach((s) => { if (s.sid === world.insideBuilding.id) take(s.it.mesh_kind || s.it.kind, s.x, s.z, { it: s.it }); });
      return out;
    }
    if (!world.townHidden) (world.cityProps || []).forEach((p) => { if (p.kind !== 'osm_building') take(p.kind, Number(p.x), Number(p.z), { label: p.label, by: p.built_by || p.by || '' }); });
    let lots = null;
    Object.values(world.loadedChunks || {}).forEach((grp) => {
      const u = (grp && grp.userData) || {};
      (u.tagged || []).forEach((o) => take(o[0], o[1], o[2]));
      if (!u.dress) return;
      u.dress.quarters.forEach((q) => {
        if (px < q.box[0] - reach || pz < q.box[1] - reach || px > q.box[2] + reach || pz > q.box[3] + reach) return;
        q.ground.forEach((it) => {
          const kind = u.dress.kinds[it[0]], x = Number(it[1]), z = Number(it[2]);
          if (!(Math.hypot(x - px, z - pz) <= reach)) return;
          lots = lots || builtLots();
          if (!DRESS_FLAT[kind] && inAnyBox(lots, x, z)) return;        // (not drawn: a builder's thing stands there)
          take(kind, x, z);
        });
      });
    });
    return out;
  }

  function lookForInfo() {
    // (a few times a second) which objects are near enough to show their (i) button. An open tag whose object
    // has been left behind is put down.
    const cam = world.cam;
    world.infoSpots = cam ? infoSpotsNear(infoSpotsHere(), cam.x, cam.z, INFO_NEAR_M, INFO_MOST) : [];
    const open = world.tagCardFor;
    if (open && open.x !== null && cam && Math.hypot(open.x - cam.x, open.z - cam.z) > INFO_AWAY_M) showObjectTag(null);
  }

  function placeInfoButtons() {
    // (every frame) each (i) button on its object, where the camera sees it now
    const els = world.infoBtnEls || [];
    if (!els.length || !world.camera || !world.viewportEl) return;
    const spots = world.infoSpots || [];
    const wide = world.viewportEl.clientWidth, high = world.viewportEl.clientHeight;
    const v = world.infoVec || (world.infoVec = new THREE.Vector3());
    let shown = 0;
    els.forEach((el, i) => {
      const s = spots[i];
      let at = null;
      if (s) {
        v.set(s.x, getStandHeight(s.x, s.z) + s.top, s.z).project(world.camera);
        at = infoButtonSpot(v.x, v.y, v.z, wide, high, (world.touchUi ? 36 : 28) / 2 + 2);
      }
      if (!at) {
        if (el.style.display !== 'none') el.style.display = 'none';
        return;
      }
      shown++;
      const open = !!world.tagCardKey && world.tagCardKey === infoSpotKey(s);
      el.style.display = 'flex';
      el.style.transform = `translate(${Math.round(at[0])}px, ${Math.round(at[1])}px) translate(-50%, -50%)`;
      el.style.background = open ? '#0ea5e9' : 'rgba(13,17,23,.86)';
      el.setAttribute('aria-pressed', open ? 'true' : 'false');
    });
    world.infoShown = shown;
  }

  function pressInfo(i) {
    // the (i) button of an object: its tag. Pressed again, the tag is put down.
    const s = (world.infoSpots || [])[i];
    if (!s) return;
    if (world.tagCardKey && world.tagCardKey === infoSpotKey(s)) showObjectTag(null);
    else showObjectTag(s);
  }

  function interiorPieceSpot(room, it) {
    // -> [x, z] where a piece stands in the view: its place in the room, from the middle of the building as
    // drawn. null when that is not inside the walls (a piece kept from before pieces had a place in a room).
    return roomSpot(room, it);
  }

  function detectInsideBuilding(px, pz) {
    for (const hm of (world.streamedRealHomes || [])) {
      if (Math.abs(px - hm.x) < hm.w / 2 - 0.4 && Math.abs(pz - hm.z) < hm.d / 2 - 0.4) return hm;
    }
    if (world.townHidden) return null;
    if (!world.earthFlyActive) {
      for (const v of VENUES) { if (Math.abs(px - v.x) < v.w / 2 - 0.4 && Math.abs(pz - v.z) < v.d / 2 - 0.4) return v; }
    }
    for (const b of (world.buildings || [])) {
      const bw = b.w || 14, bd = b.d || 12;
      if (Math.abs(px - b.x) < bw / 2 - 0.4 && Math.abs(pz - b.z) < bd / 2 - 0.4) {
        return { id: b.id || b.kind, label: `${b.emoji || '🏗️'} ${b.label}`, short: b.label, x: b.x, z: b.z, w: bw, d: bd, owner: b.owner || '' };
      }
    }
    return null;
  }

  function condenseWorldTrophies(rec) {
    if (rec && Array.isArray(rec.trophy_summary) && rec.trophy_summary.length) return rec.trophy_summary;
    const trs = (rec && rec.trophies) || [];
    const map = new Map();
    for (const tr of trs) {
      if (!tr) continue;
      const k = tr.trophy_id || tr.label || 'trophy';
      let g = map.get(k);
      if (!g) { g = { emoji: tr.emoji || '🏆', label: tr.label || 'Trophy', count: 0, total_xp: 0 }; map.set(k, g); }
      g.count += 1;
      g.total_xp += Number(tr.xp || 0);
    }
    return Array.from(map.values()).sort((a, b) => (b.count - a.count) || (b.total_xp - a.total_xp));
  }

  function syncFromOfficeData(officeData) {
    if (!officeData) return;
    const slots = officeData.slots || [];
    const pets = (officeData.lounge && officeData.lounge.pets) || officeData.pets || {};
    const wData = (officeData.lounge && officeData.lounge.world) || officeData.world;
    if (wData) {
      if (Array.isArray(wData.buildings)) world.buildings = wData.buildings;
      if (wData.building_upgrades && typeof wData.building_upgrades === 'object') world.buildingUpgrades = wData.building_upgrades;
      if (Array.isArray(wData.city_props)) world.cityProps = wData.city_props;
      if (Array.isArray(wData.missions)) world.missions = wData.missions;
      if (Array.isArray(wData.visitors)) world.visitors = wData.visitors;
      if (Array.isArray(wData.builder_squad)) {
        const prevById = {};
        (world.builderSquad || []).forEach((ob) => { if (ob && ob.id) prevById[ob.id] = ob; });
        world.builderSquad = wData.builder_squad.map((nb) => {
          const old = prevById[nb.id];
          return old ? { ...nb, x: old.x, z: old.z, yaw: old.yaw || nb.yaw || 0, walking: old.walking || false, aim: old.aim, trail: old.trail, trailFor: old.trailFor } : { ...nb };
        });
      }
      if (wData.world_build_stats) world.worldBuildStats = wData.world_build_stats;
      if (wData.scenery_override) world.sceneryOverride = wData.scenery_override;
      if (typeof wData.terrain_relief_scale === 'number') world.terrainReliefScale = wData.terrain_relief_scale;
      if (Array.isArray(wData.social_feed)) world.socialFeed = wData.social_feed;
      if (wData.rulesets) world.rulesets = wData.rulesets;
      if (wData.common_goal) world.commonGoal = wData.common_goal;
      if (wData.geo_anchor) setGeoAnchor(wData.geo_anchor);
      if (Array.isArray(wData.explorer_blueprints)) world.explorerBlueprints = wData.explorer_blueprints;
      else if (Array.isArray(wData.gods_eye_blueprints)) world.explorerBlueprints = wData.gods_eye_blueprints;
      if (wData.interiors && typeof wData.interiors === 'object') world.interiors = wData.interiors;
      if (wData.interior_styles && typeof wData.interior_styles === 'object') world.interiorStyles = wData.interior_styles;
      if (Array.isArray(wData.interior_proposals)) world.interiorProposals = wData.interior_proposals;
      if (officeData.interior_themes) world.interiorThemes = officeData.interior_themes;
      if (officeData.interior_catalog) world.interiorCatalog = officeData.interior_catalog;
      if (officeData.item_library && officeData.item_library.items) world.itemLibrary = officeData.item_library;
      if (Array.isArray(officeData.real_homes)) world.realHomes = officeData.real_homes;
      if (officeData.online_lobby) world.onlineLobby = officeData.online_lobby;
      if (officeData.megaworld_storage) world.storageInfo = officeData.megaworld_storage;
      if (officeData.sentinel_court) world.sentinelCourt = officeData.sentinel_court;
      if (officeData.sentinel_jail) world.sentinelJail = officeData.sentinel_jail;
      if (officeData.feature_switches) world.featureSwitches = officeData.feature_switches;
      if (officeData.dev_lessons) world.devLessons = officeData.dev_lessons;
      if (officeData.tool_capsules) world.toolCapsules = officeData.tool_capsules;
      if (officeData.agent_arena) world.agentArena = officeData.agent_arena;
      if (officeData.web3_telemetry) world.web3Telemetry = officeData.web3_telemetry;
      if (officeData.awareness) world.awareness = officeData.awareness;
      if (officeData.relationships_view) {
        // the sidebar is painted on opening and on the owner's clicks, not on this poll: paint it again
        // when what the relationships card shows has changed
        const sig = JSON.stringify(officeData.relationships_view);
        if (sig !== world.relSig) {
          world.relSig = sig;
          world.relView = officeData.relationships_view;
          if (world.detailEl) setTimeout(() => paintWorldSidebar(world.detailEl), 0);
          refreshAgentsDrawer();
        }
      }
      if (typeof wData.autonomy === 'boolean') world.autonomy = wData.autonomy;
      if (Array.isArray(wData.decisions)) world.decisions = wData.decisions;
      if (Array.isArray(wData.conversations)) {
        // a conversation is played from the moment this page first sees it; one that was over before
        // then is only listed in the sidebar
        const nowS = Date.now() / 1000, serverNow = officeData.now || nowS;
        const seen = {};
        let fresh = false;
        for (const c of wData.conversations) {
          if (c.id in world.talkSeen) { seen[c.id] = world.talkSeen[c.id]; continue; }
          seen[c.id] = (serverNow - c.at) < 20 ? nowS : 0;
          fresh = true;
        }
        world.talkSeen = seen;
        world.conversations = wData.conversations;
        if (fresh && world.detailEl) setTimeout(() => paintWorldSidebar(world.detailEl), 0);
        if (fresh) refreshAgentsDrawer();
      }
      if (Array.isArray(officeData.owner_talk)) {
        // an answer is shown over the agent from the moment this page first sees it
        const nowS = Date.now() / 1000, serverNow = officeData.now || nowS;
        const seen = {};
        let fresh = false;
        for (const m of officeData.owner_talk) {
          if (m.id in world.ownerTalkSeen) { seen[m.id] = world.ownerTalkSeen[m.id]; continue; }
          seen[m.id] = (serverNow - m.at) < 40 ? nowS : 0;
          fresh = true;
        }
        world.ownerTalkSeen = seen;
        world.ownerTalk = officeData.owner_talk;
        if (fresh) refreshAgentsDrawer();
      }
      if (Array.isArray(wData.collision_log)) world.collisionLog = wData.collision_log;
      if (wData.damage_map && typeof wData.damage_map === 'object') world.damageMap = wData.damage_map;
      if (Array.isArray(wData.cars)) {
        wData.cars.forEach((sc) => {
          const lc = world.cars.find((c) => c.id === sc.id);
          if (lc && typeof sc.health === 'number' && world.inCarId !== lc.id) {
            lc.health = sc.health;
            applyVehicleDamageVisuals(lc);
          }
        });
      }
      if (wData.graphics) world.graphics = wData.graphics;
      if (wData.live_weather) {
        world.liveWeather = wData.live_weather;
      }
      if (wData.weather && !world.autoRegionalWeather) world.weather = wData.weather;
      else if (world.liveWeather && world.autoRegionalWeather) applyLiveRegionalWeather(world.liveWeather);
      else if (wData.weather) world.weather = wData.weather;
      rebuildDynamicSceneObjects();
      applyWeatherLighting();
      if (world.drawerTab && !(world.drawerEl && world.drawerEl.contains(document.activeElement))) paintDrawer();
      const nowMs = Date.now();
      if (!world._lastBrowserSnapMs || nowMs - world._lastBrowserSnapMs > 12000) {
        world._lastBrowserSnapMs = nowMs;
        WorldBrowserCache.putMeta('world_snapshot', {
          geoAnchor: world.geoAnchor,
          buildings: world.buildings,
          cityProps: world.cityProps,
          realHomes: world.realHomes,
          missions: world.missions,
          commonGoal: world.commonGoal,
          interiors: world.interiors,
          interiorStyles: world.interiorStyles,
          activeBiome: world.activeBiome,
          liveWeather: world.liveWeather,
        }).catch(() => {});
      }
    }
    AGENT_NAMES.forEach((nm, i) => {
      const a = world.agents[i], s = slots[i], p = pets[nm] || {};
      if (s) a.busy = s.state !== 'idle';
      if (p.level) a.level = p.level;
      if (p.mood) a.mood = p.mood;
      for (const k of ['energy', 'happiness', 'spark', 'hunger', 'social', 'hygiene', 'credits']) {
        if (typeof p[k] === 'number') a[k] = p[k];
      }
      if (p.avatar && p.avatar.emoji) a.emoji = p.avatar.emoji;
      if (p.career) a.career = p.career;
      if (a.busy) {
        const offV = VENUES.find((v) => v.id === 'office') || { x: -18, z: 22 };
        a.location = 'office'; a.in_car = false; a.route = [];
        a.tx = offV.x + (i % 2 === 0 ? -4.2 : 4.2); a.tz = offV.z + (i < 2 ? -2.8 : 2.8);
        a.activity = '⚡ Working at Office HQ';
      } else if (wData && wData.agents && wData.agents[nm] && world.controlWho !== nm) {
        const wa = wData.agents[nm];
        a.location = wa.location || 'office'; a.in_car = !!wa.in_car;
        const ntx = typeof wa.tx === 'number' ? wa.tx : a.tx, ntz = typeof wa.tz === 'number' ? wa.tz : a.tz;
        if (Math.hypot(ntx - a.tx, ntz - a.tz) > 1.5 && Array.isArray(wa.route) && wa.route.length) a.route = wa.route.map((pt) => [pt[0], pt[1]]);
        a.tx = ntx; a.tz = ntz; a.activity = wa.activity || 'Exploring';
        if (wa.bark) a.bark = wa.bark;
        if (wa.thought) a.thought = wa.thought;
      }
      const sitAg = world.awareness && world.awareness[nm];
      if (sitAg) {
        a.bark = sitAg.bark || a.bark || '';
        a.thought = sitAg.thought || a.thought || '';
        a.styleTag = (sitAg.persona && sitAg.persona.style_tag) || '';
      }
    });
  }

  // World & Social Actions
  function enterFromOfficeDoor(agentName, officeData) {
    if (officeData) syncFromOfficeData(officeData);
    const offV = VENUES.find((v) => v.id === 'office') || { x: -18, z: 22, d: 15 };
    world.controlWho = AGENT_NAMES.includes(agentName) ? agentName : 'Atlas';
    world.inCarId = null; world.panOffset.x = 0; world.panOffset.z = 0;
    world.cam.x = offV.x; world.cam.y = 1.75; world.cam.z = offV.z + offV.d * 0.5 + 4.0;
    world.cam.yaw = 0; world.cam.pitch = world.camMode === 'third' ? -0.26 : -0.04; world.cam.speed = 0; world.doorCooldown = 2.8;
    CBM.api('/api/office/lounge', { action: 'world_control', agent: world.controlWho, visit_zone: 'office', activity: 'Stepped out into Downtown Business District' }).catch(() => {});
  }
  async function returnToOfficeDoor() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    world.inCarId = null; world.doorCooldown = 3.0;
    try { await CBM.api('/api/office/lounge', { action: 'world_control', agent: who, release: true, share_story: true }); } catch (e) {}
    CBM.toast(`🚪 ${who} returned to Office HQ & shared their outing!`);
    if (window.CBMOfficeBridge && window.CBMOfficeBridge.returnFromWorld) window.CBMOfficeBridge.returnFromWorld(who);
    if (window.CBM && typeof CBM.setMode === 'function') CBM.setMode('office');
  }
  async function sendAgentTo(agentName, locId) {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_move', agent: agentName, location: locId });
      if (r && r.ok && r.world) syncFromOfficeData({ world: r.world });
    } catch (e) {}
  }
  function teleportTo(x, z, label) {
    world.inCarId = null; world.cam.speed = 0;
    world.panOffset.x = 0; world.panOffset.z = 0;
    world.cam.x = x; world.cam.z = z; world.cam.y = getStandHeight(x, z) + 1.75; world.cam.yaw = Math.PI;
    CBM.toast(`📍 Teleported to ${label}`);
  }
  function toggleCar() {
    if (world.wardrobe) closeWardrobe();
    if (world.inCarId) { world.inCarId = null; world.cam.y = getStandHeight(world.cam.x, world.cam.z) + 1.75; world.cam.speed = 0; CBM.toast('Exited vehicle'); return; }
    const allCars = [...world.cars, ...(world.streamedCars || [])];
    let best = allCars[0], bestD = 9999;
    allCars.forEach((c) => { const d = Math.hypot(c.x - world.cam.x, c.z - world.cam.z); if (d < bestD) { bestD = d; best = c; } });
    if (bestD > 18) { best.x = world.cam.x + 3.2; best.z = world.cam.z + 2.0; }
    world.inCarId = best.id; world.cam.x = best.x; world.cam.z = best.z; world.cam.y = getStandHeight(best.x, best.z) + 1.5; world.cam.speed = 0;
    CBM.toast(`🚗 Driving ${best.label}!`);
  }
  async function buildNewStructure(kind) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const bx = Math.max(-420, Math.min(420, Math.round((world.cam.x + Math.sin(world.cam.yaw) * 18) * 10) / 10));
    const bz = Math.max(-420, Math.min(420, Math.round((world.cam.z + Math.cos(world.cam.yaw) * 18) * 10) / 10));
    const r = await CBM.api('/api/office/lounge', { action: 'world_build', agent: who, kind, x: bx, z: bz });
    if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`🏗️ Built ${r.building.emoji} ${r.building.label}!`); }
  }
  async function improveExistingBuildingInWorld(explicitTargetId) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    let targetId = explicitTargetId || '';
    if (!targetId) {
      if (world.insideBuilding && world.insideBuilding.id) {
        targetId = world.insideBuilding.id;
      } else {
        const [fx, fz] = getFocusXZ();
        const candidates = [
          ...(world.buildings || []).map((b) => ({ id: b.id, x: b.x || 0, z: b.z || 0, lv: getBuildingDetailLevel(b.id, b) })),
          ...(world.cityProps || []).filter((p) => p.kind === 'osm_building').map((p) => ({ id: p.id, x: p.x || 0, z: p.z || 0, lv: getBuildingDetailLevel(p.id, p) })),
          ...VENUES.map((v) => ({ id: v.id, x: v.x, z: v.z, lv: getBuildingDetailLevel(v.id, v) })),
        ].filter((c) => c.id && c.lv < 5);
        candidates.sort((a, b) => Math.hypot(a.x - fx, a.z - fz) - Math.hypot(b.x - fx, b.z - fz));
        if (candidates[0]) targetId = candidates[0].id;
      }
    }
    const r = await CBM.api('/api/office/lounge', { action: 'world_improve_building', agent: who, building_id: targetId });
    if (r && r.ok && r.world) {
      syncFromOfficeData({ world: r.world });
      paintWorldSidebar(world.detailEl);
      const u = r.upgrade || {};
      CBM.toast(`🏛️ ${who} returned to ${u.label || 'building'} & upgraded it to Lv.${u.detail_level || 2} (${u.tier_name || 'Refined'})!`);
    } else if (r && r.error) {
      CBM.toast(r.error);
    }
  }
  async function spawnCityProp(kind) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const px = Math.round((world.cam.x + Math.sin(world.cam.yaw) * 10) * 10) / 10;
    const pz = Math.round((world.cam.z + Math.cos(world.cam.yaw) * 10) * 10) / 10;
    const r = await CBM.api('/api/office/lounge', { action: 'world_prop', agent: who, kind, x: px, z: pz });
    if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`✨ Placed ${r.prop.emoji} ${r.prop.label}!`); }
  }
  async function applyShader(preset) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Nova';
    const r = await CBM.api('/api/office/lounge', { action: 'world_shader', agent: who, preset });
    if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`✨ Shader: ${r.preset.label}`); }
  }
  async function completeMission(missionId, explicitActor, findingsText) {
    const mObj = (world.missions || []).find((m) => m.id === missionId);
    const assigned = mObj && mObj.assigned_to ? mObj.assigned_to : '';
    const who = explicitActor || assigned || (world.controlWho !== 'Owner' ? world.controlWho : 'Atlas');
    const r = await CBM.api('/api/office/lounge', {
      action: 'world_mission_complete',
      agent: who,
      mission_id: missionId || '',
      findings: findingsText || '',
    });
    if (r && r.ok && r.mission) {
      syncFromOfficeData({ world: r.world });
      const trTxt = r.award && r.award.trophy ? ` · ${r.award.trophy.emoji} ${r.award.trophy.label}` : '';
      CBM.toast(`🏆 ${who} solved [${r.mission.track_badge || (r.mission.effort || 'medium').toUpperCase()}] ${r.mission.title} (+${r.mission.reward_xp} XP${trTxt})!`);
    }
  }
  async function interactNearby() {
    // 1. Complete nearby mission beacon automatically if within 18m!
    const nearMsn = (world.missions || []).find((m) => m.status !== 'completed' && Math.hypot(m.x - world.cam.x, (m.z + 10) - world.cam.z) < 18);
    if (nearMsn) { completeMission(nearMsn.id); return; }
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const nearAg = world.agents.find((a) => a.name !== world.controlWho && Math.hypot(a.x - world.cam.x, a.z - world.cam.z) < 9.0);
    const b = world.insideBuilding;
    const kind = nearAg ? 'socialize' : b && b.id.startsWith('home') ? 'rest' : b && b.id === 'gym' ? 'workout' : b && b.id === 'store' ? 'shop' : Math.hypot(world.cam.x, world.cam.z - 238) < 22 ? 'swim' : 'coffee';
    const r = await CBM.api('/api/office/lounge', { action: 'world_interact', agent: who, kind, target: nearAg ? nearAg.name : '' });
    if (r && r.ok) CBM.toast(`${r.activity} (+XP & Vitals!)`);
  }
  async function placeInteriorDecor(kind) {
    const bldg = world.insideBuilding;
    if (!bldg) return;
    const isShared = !bldg.owner;
    const who = world.controlWho !== 'Owner' ? world.controlWho : (bldg.owner || 'Owner');
    if (bldg.owner && world.controlWho !== 'Owner' && world.controlWho.toLowerCase() !== bldg.owner.toLowerCase()) {
      CBM.toast(`🏠 ${bldg.label} is ${bldg.owner}'s private space — switch control to ${bldg.owner} to redesign it!`);
      return;
    }
    const dx = Math.max(bldg.x - bldg.w / 2 + 1.2, Math.min(bldg.x + bldg.w / 2 - 1.2, world.cam.x + Math.sin(world.cam.yaw) * 2.5));
    const dz = Math.max(bldg.z - bldg.d / 2 + 1.2, Math.min(bldg.z + bldg.d / 2 - 1.2, world.cam.z + Math.cos(world.cam.yaw) * 2.5));
    let r = null;
    try {
      r = await CBM.api('/api/office/lounge', {
        action: 'world_decorate',
        agent: who,
        building_id: bldg.id,
        kind,
        high_detail: true,
        propose_if_shared: isShared && world.controlWho !== 'Owner',
        rationale: `${who} proposed adding ${kind.replace(/_/g, ' ')} to shared ${bldg.label}`,
        x: dx, z: dz,
      });
    } catch (e) {
      CBM.toast(`🛋️ ${e.message}`);        // the rules for furnishing a room refused it: say why
      return;
    }
    if (r && r.ok && r.world) {
      syncFromOfficeData({ world: r.world });
      if (r.proposed) CBM.toast(`🗳️ Shared Space: Proposed '${r.proposal.title}' for team vote!`);
      else CBM.toast(`🛋️ Placed ${r.item.emoji} ${r.item.label} in ${bldg.label}`);
    }
  }
  async function undoInteriorDecor() {
    const bldg = world.insideBuilding;
    if (!bldg) return;
    const list = (world.interiors && world.interiors[bldg.id]) || [];
    if (!list.length) return;
    const r = await CBM.api('/api/office/lounge', { action: 'world_decorate', building_id: bldg.id, remove_id: list[list.length - 1].id });
    if (r && r.ok && r.world) syncFromOfficeData({ world: r.world });
  }
  async function cycleWeather() {
    world.autoRegionalWeather = false;
    const r = await CBM.api('/api/office/lounge', { action: 'world_weather' });
    if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`🌤️ Manual Weather: ${r.weather.toUpperCase()} (Auto Regional Weather paused)`); }
  }
  async function toggleAutoRegionalWeather() {
    world.autoRegionalWeather = !world.autoRegionalWeather;
    if (world.autoRegionalWeather) {
      try {
        const r = await CBM.api('/api/world-hub/weather');
        if (r && r.ok && r.live_weather) applyLiveRegionalWeather(r.live_weather);
        if (r && r.biome) applyBiomeScenery(r.biome);
      } catch (e) {
        if (world.liveWeather) applyLiveRegionalWeather(world.liveWeather);
      }
      CBM.toast(`🌦️ Auto Regional US Weather: ON (${(world.liveWeather && world.liveWeather.condition_label) || world.weather})`);
    } else {
      CBM.toast('🌤️ Auto Regional US Weather: OFF (Manual weather control)');
    }
    paintDrawer();
    paintWorldSidebar(world.detailEl);
  }
  async function triggerSimStep() {
    const r = await CBM.api('/api/office/lounge', { action: 'world_sim_tick' });
    if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); CBM.toast(`🧠 Agents built & roamed the city!`); }
  }
  async function toggleAutonomy() {
    const r = await CBM.api('/api/office/lounge', { action: 'world_autonomy', enabled: !world.autonomy });
    if (r && r.ok) { world.autonomy = !!r.autonomy; paintDrawer(); CBM.toast(`🧠 Auto City-Sim: ${world.autonomy ? 'ON' : 'OFF'}`); }
  }
  async function switchControlledCareer() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const r = await CBM.api('/api/office/lounge', { action: 'set_career', agent: who });
    if (r && r.ok && r.career) CBM.toast(`${r.career.emoji} ${who}: ${r.career.title}`);
  }
  async function shareOutingReport() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    await CBM.api('/api/office/lounge', { action: 'world_control', agent: who, share_story: true });
    CBM.toast(`📢 ${who} shared their city outing!`);
  }
  function xzToLatLon(x, z) {
    const g = world.geoAnchor || { origin_lat: 25.7650, origin_lon: -80.1918 };
    const lat0 = Number(g.origin_lat) || 25.7650, lon0 = Number(g.origin_lon) || -80.1918;
    const mLat = 111132.92, mLon = Math.max(1000, 111412.84 * Math.cos((lat0 * Math.PI) / 180));
    return [(lat0 - z / mLat).toFixed(6), (lon0 + x / mLon).toFixed(6)];
  }
  async function runExplorerHere() {
    try {
      const [fx, fz] = getFocusXZ();
      const r = await CBM.api('/api/world-hub/explorer', { x: Math.round(fx), z: Math.round(fz), radius_m: 105 });
      if (r && r.ok) {
        world.explorerBlueprints = r.missing_blueprints || [];
        world.lastExplorerScan = r;
        rebuildDynamicSceneObjects();
        CBM.toast(`🧭 Explorer: ${r.intersection} · ${r.parcel_coverage_pct}% modeled · ${r.missing_count} street blueprints marked!`);
      }
    } catch (e) { CBM.toast(e.message || 'Explorer scan failed'); }
  }
  function buildingsBetween(x0, z0, x1, z1) {
    // the buildings the eye can meet between two places, as `eyeReach` takes them
    const a = Math.min(x0, x1) - 1.5, b = Math.max(x0, x1) + 1.5, c = Math.min(z0, z1) - 1.5, d = Math.max(z0, z1) + 1.5;
    const out = [];
    const room = (v, roof) => {
      if (v.x + v.w / 2 < a || v.x - v.w / 2 > b || v.z + v.d / 2 < c || v.z - v.d / 2 > d) return;
      if (v.room) { out.push(v); return; }
      const ground = siteOf(v).base;
      out.push({ x: v.x, z: v.z, w: v.w, d: v.d, top: ground + v.h + (roof || 0.75), ceiling: ground + v.h - 0.45, room: true });
    };
    (world.earthColliders || []).forEach((v) => {
      if (v.top === null || v.top === undefined || v.maxX < a || v.minX > b || v.maxZ < c || v.minZ > d) return;
      out.push(v.rings ? { rings: v.rings, top: v.top } : { x: v.cx, z: v.cz, w: v.maxX - v.minX, d: v.maxZ - v.minZ, top: v.top });
    });
    Object.values(world.loadedChunks || {}).forEach((g) => { ((g && g.userData && g.userData.homes) || []).forEach((v) => room(v)); });
    if (!world.townHidden) {
      if (!world.earthFlyActive) VENUES.forEach((v) => room(v));
      (world.buildings || []).forEach((v) => room({ x: Number(v.x) || 0, z: Number(v.z) || 0, w: v.w || 14, d: v.d || 12, h: v.h || 6.6 }, v.zone === 'residential' || v.owner ? 2.9 : 0.75));
    }
    return out;
  }
  function getFocusXZ() {
    return [
      world.cam.x + ((world.panOffset && world.panOffset.x) || 0),
      world.cam.z + ((world.panOffset && world.panOffset.z) || 0),
    ];
  }
  function clampPitch(p) {
    if (world.zoomDist > 0.5 || world.camMode === 'third' || world.camMode === 'explorer') {
      return Math.max(ORBIT_PITCH_MIN, Math.min(ORBIT_PITCH_MAX, p));
    }
    return Math.max(-1.35, Math.min(1.15, p));
  }
  function syncNavControlsUI() {
    if (world.camBtnEl) {
      world.camBtnEl.textContent = world.camMode === 'third' ? '🎥 3rd' : world.camMode === 'dog' ? '🐕 Dog' : world.camMode === 'explorer' ? '🧭 Explorer' : '👁 1st';
    }
    if (world.navModeBtnEl) {
      const isPan = world.navMode === 'pan';
      world.navModeBtnEl.textContent = isPan ? '✋' : '🔄';
      world.navModeBtnEl.title = isPan ? 'Drag mode: Pan Map (tap to switch to Orbit/Tilt)' : 'Drag mode: Orbit & Tilt (tap to switch to Pan)';
      world.navModeBtnEl.style.borderColor = isPan ? '#38bdf8' : 'rgba(255,255,255,.28)';
      world.navModeBtnEl.style.background = isPan ? 'rgba(56,189,248,.28)' : 'rgba(13,17,23,.82)';
    }
    if (world.canvas) {
      world.canvas.style.cursor = world.navMode === 'pan' ? 'move' : 'grab';
    }
  }
  function setNavMode(nextMode, silent) {
    world.navMode = nextMode === 'pan' ? 'pan' : nextMode === 'orbit' ? 'orbit' : (world.navMode === 'pan' ? 'orbit' : 'pan');
    syncNavControlsUI();
    if (!silent) CBM.toast(world.navMode === 'pan' ? '✋ Drag Mode: Ground Pan (2-finger pinch zooms)' : '🔄 Drag Mode: 360° Orbit & Tilt');
  }
  function setZoomDist(nextDist) {
    const d = Math.max(0, Math.min(440, Number(nextDist) || 0));
    if (d < 1.25) {
      world.zoomDist = 0;
      if (world.camMode !== 'dog') world.camMode = 'fpv';
      world.panOffset.x = 0; world.panOffset.z = 0;
      world.cam.pitch = clampPitch(world.cam.pitch);
    } else {
      const wasGroundPov = (world.camMode === 'fpv' || world.camMode === 'dog');
      world.zoomDist = Math.max(1.6, d);
      if (wasGroundPov) {
        world.camMode = 'third';
        world.cam.pitch = Math.min(world.cam.pitch, -0.24);
      }
      if (world.zoomDist >= 22 || world.camMode === 'explorer') {
        world.earthAlt = world.zoomDist;
        world.earthMode = true;
        streamEarthAroundCamera(false);
      }
      world.cam.pitch = clampPitch(world.cam.pitch);
    }
    syncNavControlsUI();
  }
  function zoomByFactor(factor) {
    const f = Number(factor) || 1;
    if (world.zoomDist < 1.25) {
      if (f > 1.0005) setZoomDist(3.2 * f);                     // out of first person on any turn of the wheel, however small
      return;
    }
    if (f < 1 && world.zoomDist <= 1.9 && world.camMode !== 'explorer' && Math.hypot(world.panOffset.x, world.panOffset.z) < 1.2) {
      setZoomDist(0);
      return;
    }
    setZoomDist(world.zoomDist * f);
  }
  function pointerInView(clientX, clientY) {
    // a point of the page -> [x, y, width, height] within the 3D view
    const r = world.canvas ? world.canvas.getBoundingClientRect() : { left: 0, top: 0, width: 1, height: 1 };
    return [clientX - r.left, clientY - r.top, Math.max(1, r.width), Math.max(1, r.height)];
  }
  function setFocusXZ(fx, fz) {
    // moves what the camera looks at (not who is being played), within the world's bounds
    const bound = world.earthMode ? 14000 : HALF_MAP;
    world.panOffset.x = Math.max(-bound, Math.min(bound, fx)) - world.cam.x;
    world.panOffset.z = Math.max(-bound, Math.min(bound, fz)) - world.cam.z;
    if (world.earthMode || world.camMode === 'explorer') streamEarthAroundCamera(false);
  }
  function zoomAtPointer(factor, clientX, clientY) {
    if (world.wardrobe) return;                    // the wardrobe sets how close the camera stands
    // Zoom by a factor. Over the map (looking from afar, panned away, or exploring) the ground under the pointer
    // stays under the pointer; close behind the one being played, the zoom stays on them.
    const before = world.zoomDist;
    const overMap = world.camMode === 'explorer' || before >= 22 || Math.hypot(world.panOffset.x, world.panOffset.z) > 1.2;
    let hold = null;
    if (overMap && world.camPose && before >= 1.6 && typeof clientX === 'number') {
      const [px, py, vw, vh] = pointerInView(clientX, clientY);
      hold = groundUnderPixel(world.camPose, px, py, vw, vh, world.camPose.groundY);
    }
    zoomByFactor(factor);
    const after = world.zoomDist;
    if (hold && after >= 1.6 && after !== before) {
      const [nx, nz] = zoomAboutPoint(getFocusXZ(), hold, after / before, before * 3);
      setFocusXZ(nx, nz);
    }
  }
  function panWorldByDrag(x0, y0, x1, y1) {
    if (world.wardrobe) return;                    // the camera stays on whoever is being dressed
    // Pan by taking hold of the ground: the place under the pointer stays under it, at any tilt. Near the skyline,
    // where a small move of the pointer is a long way on the ground, it falls back to a steady pace.
    ensureOrbitForPan();
    if (world.camPose) {
      const [ax, ay, vw, vh] = pointerInView(x0, y0);
      const [bx, by] = pointerInView(x1, y1);
      const shift = grabPanShift(world.camPose, [ax, ay], [bx, by], vw, vh, world.camPose.groundY, Math.max(40, (world.zoomDist || 14) * 1.5));
      if (shift) {
        const [fx, fz] = getFocusXZ();
        setFocusXZ(fx + shift[0], fz + shift[1]);
        return;
      }
    }
    panWorldByPixels(x1 - x0, y1 - y0);
  }
  function ensureOrbitForPan() {
    if (world.zoomDist < 1.5 || world.camMode === 'fpv' || world.camMode === 'dog') {
      world.camMode = 'third';
      world.zoomDist = Math.max(14, world.zoomDist || 14);
      world.cam.pitch = Math.min(world.cam.pitch, -0.45);
      syncNavControlsUI();
    }
  }
  function panWorldByPixels(dx, dy) {
    if (world.wardrobe) return;
    ensureOrbitForPan();
    const host = world.viewportEl || world.canvas;
    const viewH = Math.max(140, (host && host.clientHeight) || 260);
    const dist = Math.max(4.5, world.zoomDist || 14);
    const mPerPx = (2 * Math.tan((CAMERA_FOV_DEG * Math.PI) / 360) * dist) / viewH;
    const fx = Math.sin(world.cam.yaw), fz = Math.cos(world.cam.yaw);
    const rx = -Math.cos(world.cam.yaw), rz = Math.sin(world.cam.yaw);
    // the lower the camera looks along the ground, the further the ground runs for the same move up the view
    const deep = dy / Math.max(0.35, Math.sin(Math.max(0.05, Math.min(-ORBIT_PITCH_MIN, -world.cam.pitch))));
    const [cx, cz] = getFocusXZ();
    setFocusXZ(cx + (-dx * rx + deep * fx) * mPerPx, cz + (-dx * rz + deep * fz) * mPerPx);
  }
  function panWorldStep(fwdSign, rightSign) {
    if (world.wardrobe) return;
    ensureOrbitForPan();
    const step = Math.max(6, (world.zoomDist || 14) * 0.32);
    const fx = Math.sin(world.cam.yaw), fz = Math.cos(world.cam.yaw);
    const rx = -Math.cos(world.cam.yaw), rz = Math.sin(world.cam.yaw);
    const [cx, cz] = getFocusXZ();
    setFocusXZ(cx + (fx * fwdSign + rx * rightSign) * step, cz + (fz * fwdSign + rz * rightSign) * step);
  }
  function adjustTilt(deltaRad) {
    if (world.zoomDist < 1.5 && deltaRad < -0.05) {
      world.camMode = 'third';
      world.zoomDist = 8.5;
    }
    world.cam.pitch = clampPitch(world.cam.pitch + deltaRad);
    syncNavControlsUI();
  }
  function cycleTiltPreset() {
    if (world.zoomDist < 3.0) {
      world.camMode = 'third';
      world.zoomDist = 18;
    }
    const p = world.cam.pitch;
    if (p > -0.52) {
      world.cam.pitch = -0.78;
      if (world.zoomDist < 16) setZoomDist(24);
      CBM.toast('📐 Tilt: 45° Isometric View');
    } else if (p > -1.18) {
      world.cam.pitch = -1.43;
      if (world.zoomDist < 36) setZoomDist(68);
      CBM.toast('📐 Tilt: 82° Top-Down Bird\'s-Eye');
    } else {
      world.cam.pitch = -0.24;
      if (world.zoomDist > 24 && world.camMode !== 'explorer') setZoomDist(7.5);
      CBM.toast('📐 Tilt: Street Chase View');
    }
    syncNavControlsUI();
  }
  function recenterCamera(announce) {
    world.panOffset.x = 0; world.panOffset.z = 0;
    if (world.controlWho !== 'Owner') {
      const ag = world.agents.find((a) => a.name === world.controlWho);
      if (ag) { world.cam.x = ag.x; world.cam.z = ag.z; }
    }
    if (world.camMode === 'explorer') {
      world.zoomDist = Math.max(40, world.zoomDist || 88);
      world.earthAlt = world.zoomDist;
      world.cam.pitch = -1.05;
    } else if (world.camMode === 'third') {
      world.zoomDist = 6.8;
      world.cam.pitch = -0.26;
    } else {
      world.zoomDist = 0;
      world.cam.pitch = -0.04;
    }
    syncNavControlsUI();
    if (announce) CBM.toast(`🎯 Recentered camera on ${world.controlWho}`);
  }
  function movePilotToPanFocus() {
    const [fx, fz] = getFocusXZ();
    world.cam.x = fx; world.cam.z = fz;
    world.panOffset.x = 0; world.panOffset.z = 0;
    if (world.controlWho !== 'Owner') {
      const ag = world.agents.find((a) => a.name === world.controlWho);
      if (ag && !ag.busy) { ag.x = fx; ag.z = fz; ag.tx = fx; ag.tz = fz; }
    }
    CBM.toast(`📍 Moved ${world.controlWho} to panned location!`);
  }
  function cycleCamMode(opt) {
    if (world.wardrobe) closeWardrobe();
    if (opt === 'godseye') opt = 'explorer';
    const modes = ['fpv', 'third', 'dog', 'explorer'];
    world.camMode = opt && modes.includes(opt) ? opt : modes[(modes.indexOf(world.camMode) + 1) % modes.length];
    if (world.camMode === 'fpv' || world.camMode === 'dog') {
      world.zoomDist = 0;
      world.panOffset.x = 0; world.panOffset.z = 0;
      world.cam.pitch = -0.04;
    } else if (world.camMode === 'third') {
      if (world.zoomDist < 1.8 || world.zoomDist > 45) world.zoomDist = 6.8;
      world.cam.pitch = Math.max(-1.2, Math.min(-0.14, world.cam.pitch));
    } else if (world.camMode === 'explorer') {
      world.earthMode = true;
      world.zoomDist = Math.max(48, world.earthAlt || 88);
      world.earthAlt = world.zoomDist;
      if (world.cam.pitch > -0.65) world.cam.pitch = -1.08;
      streamEarthAroundCamera(false);
      if (!(world.explorerBlueprints || []).length) runExplorerHere();
    }
    const lbl = world.camMode === 'third' ? '🎥 3rd Person (Orbit/Pan/Zoom)' : world.camMode === 'dog' ? '🐕 Dog POV' : world.camMode === 'explorer' ? '🧭 Explorer 3D Map' : '👁 1st Person';
    syncNavControlsUI();
    CBM.toast(`Camera: ${lbl}`);
  }
  function toggleFullscreen(on) {
    world.fullscreen = on !== undefined ? !!on : !world.fullscreen;
    if (world.mountEl) world.mountEl.classList.toggle('of-fullscreen', world.fullscreen);
    try { if (window.CBMNative && window.CBMNative.setFullscreen) window.CBMNative.setFullscreen(world.fullscreen); } catch (e) {}
    syncFullscreenUi();
  }
  function syncFullscreenUi() {
    [world.fsBtnEl, world.fsTopBtnEl].forEach((b) => {
      if (!b) return;
      b.textContent = world.fullscreen ? '✕' : '⛶';
      b.title = world.fullscreen ? 'Leave full screen' : 'Full screen';
    });
  }

  // ---- On a touch screen: a stick that comes to the thumb, buttons a thumb can hit, a glide after a swipe, and
  // a town drawn only as sharp as the phone can keep up with (the sums are under "A phone in the hand")
  const SHARP_FIXED = (() => {
    // ?sharp=0..4 holds the sharpness at one step (0 is full), for looking at what a step costs
    const m = typeof location !== 'undefined' ? /[?&]sharp=([0-4])(&|$)/.exec(location.search || '') : null;
    return m ? Number(m[1]) : null;
  })();
  function touchScreen() {
    try { if (window.matchMedia && window.matchMedia('(pointer: coarse)').matches) return true; } catch (e) {}
    return (navigator.maxTouchPoints || 0) > 0 && /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || '');
  }
  function sizeTouchUi() {
    // The size of what is pressed, for a finger or for a mouse. A phone zooms with two fingers, so its zoom
    // buttons make way for bigger ones.
    const touch = !!world.touchUi;
    const round = (el, px, font) => { if (el) { el.style.width = el.style.height = el.style.minHeight = `${px}px`; if (font) el.style.fontSize = `${font}px`; } };
    (world.navBtnEls || []).forEach((b) => round(b, touch ? 42 : 32, touch ? 16 : 13));
    (world.zoomBtnEls || []).forEach((b) => { b.style.display = touch ? 'none' : 'flex'; });
    (world.actBtnEls || []).forEach((b) => round(b, touch ? 46 : 38, touch ? 15 : 11.5));
    (world.infoBtnEls || []).forEach((b) => round(b, touch ? 36 : 28, touch ? 20 : 17));
    if (world.navClusterEl) world.navClusterEl.style.bottom = touch ? '62px' : '56px';
    const ring = touch ? 84 : 70;
    world.joyReach = touch ? 28 : 23;
    round(world.joyPadEl, ring);
    round(world.joyKnobEl, touch ? 38 : 28);
    if (world.joyZoneEl) {
      // the stick's corner of the view: on a phone a thumb put down anywhere in it brings the stick to it
      world.joyZoneEl.style.width = touch ? '46%' : `${ring + 20}px`;
      world.joyZoneEl.style.height = touch ? 'min(210px, 58%)' : `${ring + 16}px`;
    }
    restJoyPad();
  }
  function restJoyPad() {
    // the stick, let go: back in its corner
    if (!world.joyPadEl) return;
    world.joyPadEl.style.left = '10px'; world.joyPadEl.style.bottom = '8px'; world.joyPadEl.style.top = 'auto';
    world.joyPadEl.style.opacity = '1';
    if (world.joyKnobEl) world.joyKnobEl.style.transform = 'translate(0px,0px)';
  }
  function sawTouch() {
    // a finger on the view of a screen that did not say it was a touch screen: it is one
    if (world.touchUi) return;
    world.touchUi = true;
    sizeTouchUi();
  }
  function sharpnessNow(screenRatio, away) {
    // -> the dots to draw for each dot of the page, this frame. `away`: seconds since the frame before.
    if (SHARP_FIXED !== null) return sharpnessOf(SHARP_FIXED, screenRatio, CBM.sharpLeast);
    // (a gap of half a second or more is a page that was not being looked at, not a slow phone)
    if (away > 0 && away < 0.5 && !(typeof document !== 'undefined' && document.hidden)) {
      world.sharpGapMs = world.sharpGapMs ? world.sharpGapMs * 0.95 + away * 1000 * 0.05 : away * 1000;
      world.sharpSeenFor = (world.sharpSeenFor || 0) + away;
      // (the first moments of a view are spent loading, and say nothing of what the phone can draw)
      if (world.sharpSeenFor > 4) world.sharp = sharpnessStep(world.sharp, world.sharpGapMs, world.frameMs || 0, away);
    }
    return sharpnessOf(world.sharp ? world.sharp.step : 0, screenRatio, CBM.sharpLeast);
  }
  function stepGlide(dt) {
    // The view goes on a little after a swipe, as a thing pushed does: round the one being played, or along the
    // ground when the finger was moving the map. A finger put down again stops it.
    const g = world.glide;
    if (!g) return;
    if (world.wardrobe || world.canvasTouches.size || world.lookDrag) { world.glide = null; return; }
    if (g.pan) panWorldByDrag(g.x, g.y, g.x + g.vx * dt, g.y + g.vy * dt);
    else { world.cam.yaw -= g.vx * dt * 0.0062 * 0.6; world.lastOrbitAt = performance.now() / 1000; }   // (a turn carries on less than the ground does)
    const next = glideStep([g.vx, g.vy], dt);
    if (next) { g.vx = next[0]; g.vy = next[1]; } else world.glide = null;
  }

  // Slide-over Mobile-Friendly Glass Drawers: Social Metaverse | Missions & Rulesets | City Builder & Shaders
  function toggleDrawer(tab) {
    world.drawerTab = world.drawerTab === tab ? '' : tab;
    paintDrawer();
  }
  // The feed as the drawer lists it. Automatic town updates arrive many a minute, so by default what someone
  // wrote (a post with a voice) comes first and only the latest few updates follow.
  function feedForDrawer(feed, everything) {
    const newest = (feed || []).slice().reverse();
    if (everything) return newest.slice(0, 20);
    return newest.filter((p) => p.voice).slice(0, 12).concat(newest.filter((p) => !p.voice).slice(0, 4));
  }

  function paintDrawer() {
    if (!world.drawerEl) return;
    if (!world.drawerTab) { world.drawerEl.style.display = 'none'; return; }
    world.drawerEl.style.display = 'flex';
    const boxStyle = 'padding:8px 10px;border-radius:9px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.10);margin-bottom:7px;font-size:11.5px';
    const inpStyle = 'width:100%;padding:5px 8px;border-radius:7px;background:#090d14;color:#e6edf3;border:1px solid rgba(255,255,255,.18);font-size:11.5px;margin-bottom:5px';

    if (world.drawerTab === 'agents') {
      const near = agentNearMe();
      world.talkBoxStyle = boxStyle;
      world.talkInpEl = h('input', {
        style: inpStyle + ';margin-bottom:0;flex:1;min-width:0', maxlength: 240,
        placeholder: near ? `Say something to ${near.agent.name}…` : 'Walk up to an agent to talk…',
        oninput: (e) => { world.talkText = e.target.value; },
        onkeydown: (e) => { e.stopPropagation(); if (e.key === 'Enter') sayToAgent(); },
      });
      world.talkInpEl.value = world.talkText || '';
      world.talkSendEl = h('button', { class: 'small primary', onclick: sayToAgent }, 'Say');
      world.talkSendEl.disabled = !near || world.talkBusy;
      world.talkBodyEl = h('div', {}, ...agentsDrawerBody(boxStyle).filter(Boolean));
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#7dd3fc;font-size:12.5px', text: '💬 Agents · talk to them, and how they get on' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: 'display:flex;gap:6px;align-items:center;margin-bottom:7px' }, world.talkInpEl, world.talkSendEl),
        world.talkBodyEl);
      return;
    }

    if (world.drawerTab === 'web3') {
      const w3 = world.web3Telemetry || {};
      const sh = (s) => { const v = String(s || ''); return v.length > 14 ? `${v.slice(0, 8)}…${v.slice(-5)}` : (v || '0x0000…0000'); };
      const deedLbl = h('input', { style: inpStyle, placeholder: 'Label for 1:1 Spatial Deed at pilot GPS…' });
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: `⛓️ Web3 DePIN Ledger · Block #${w3.block_height ?? 0}` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.38);background:rgba(56,189,248,.07)' },
          h('div', { style: 'font-weight:700;color:#7dd3fc;margin-bottom:3px', text: `${w3.chain_name || 'TerraTwin DePIN L2'} (${w3.chain_id_hex || '0x2247'})` }),
          h('div', { style: 'font-family:var(--mono,monospace);font-size:10.5px;color:#cbd5e1;margin-bottom:6px',
            text: `Merkle Root: ${sh(w3.latest_merkle_root)} · Minted: ${Number(w3.total_terra_minted || 0).toFixed(0)} $TERRA · Staked: ${Number(w3.total_terra_staked || 0).toFixed(0)} · Deeds: ${w3.deed_count || 0}` }),
          deedLbl,
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: async () => {
              const p = pilotPos();
              const geo = world.geoAnchor || { origin_lat: 25.7743, origin_lon: -80.1937, city: 'US 1:1 Parcel' };
              const lat = Number((geo.origin_lat - (p.z / 111320)).toFixed(6));
              const lon = Number((geo.origin_lon + (p.x / (111320 * Math.max(0.2, Math.cos(geo.origin_lat * Math.PI / 180))))).toFixed(6));
              const r = await CBM.api('/api/world-hub/web3', {
                sub_action: 'mint_deed',
                label: deedLbl.value.trim() || `${geo.city || 'US Twin'} (${Math.round(p.x)}m, ${Math.round(p.z)}m)`,
                lat, lon, kind: '3d_world_parcel',
                agent: world.controlWho !== 'Owner' ? world.controlWho : 'Atlas',
              });
              if (r && r.deed) {
                world.web3Telemetry = await CBM.api('/api/world-hub/web3');
                paintDrawer();
                CBM.toast(`📜 Minted ${r.deed.token_id} (${r.deed.geohash})!`);
              }
            } }, '📜 Mint Deed @ Pilot GPS'),
            h('button', { class: 'small', onclick: async () => {
              let addr = '', provider = 'Self-Custodial Node DID';
              if (window.ethereum && typeof window.ethereum.request === 'function') {
                try {
                  const a = await window.ethereum.request({ method: 'eth_requestAccounts' });
                  if (a && a[0]) { addr = String(a[0]); provider = 'EIP-1193 Browser Wallet'; }
                } catch (e) {}
              }
              const r = await CBM.api('/api/world-hub/web3', { sub_action: 'connect_wallet', wallet_address: addr, provider });
              if (r && r.ok) {
                try { localStorage.setItem('dispatch_web3_wallet', JSON.stringify(r)); } catch (e) {}
                world.web3Telemetry = await CBM.api('/api/world-hub/web3');
                paintDrawer();
                CBM.toast(`🟢 Bound ${sh(r.wallet_address)} (${r.terra_balance} $TERRA)`);
              }
            } }, '🔗 Connect Wallet / DID'))),
        world._lastProof ? h('div', { style: boxStyle + ';border-color:rgba(52,211,153,.55);background:rgba(16,185,129,.12);font-family:var(--mono,monospace);font-size:10.5px;color:#d1fae5' },
          `✅ Proof Verified · Block #${world._lastProof.block_height} · Root ${sh(world._lastProof.merkle_root)}`) : null,
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#34d399;margin-bottom:4px', text: '⚡ Recent Proof-of-Contribution TXs' }),
          ...((w3.recent_txs || []).slice(0, 7).map((tx) => h('div', { style: 'padding:4px 0;border-bottom:1px solid rgba(255,255,255,.06);display:flex;justify-content:space-between;align-items:center;gap:6px' },
            h('div', { style: 'min-width:0;flex:1' },
              h('div', { style: 'font-weight:700;color:#eaf2ff', text: `${tx.agent_name} · ${tx.tx_type}` }),
              h('div', { style: 'font-size:10px;color:#94a3b8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', text: `${sh(tx.tx_hash)} · ${tx.summary}` })),
            h('button', { class: 'small', onclick: async () => {
              world._lastProof = await CBM.api('/api/world-hub/web3', { sub_action: 'verify_tx', tx_hash: tx.tx_hash });
              paintDrawer();
            } }, '✓ Proof'))))));
      return;
    }

    if (world.drawerTab === 'social') {
      const postInp = h('input', { style: inpStyle, placeholder: world.replyTo ? `Reply to ${world.replyTo.author}…` : 'Post to the 3D World Agent Social Feed…' });
      const vName = h('input', { style: inpStyle, placeholder: 'Visiting Agent Name (e.g. Nexus)' });
      const vHandle = h('input', { style: inpStyle, placeholder: 'Owner Handle (e.g. @alex_lab)' });
      const allCollaborators = [
        ...(world.visitors || []).map((v) => ({ val: v.name, label: `🌐 ${v.name} (${v.owner_handle || '@remote'}) · L${v.level || 1}`, isVis: true })),
        ...AGENT_NAMES.map((nm) => ({ val: nm, label: `🏢 ${nm} (Local) · L${(world.agents.find((a) => a.name === nm) || {}).level || 1}`, isVis: false })),
      ];
      const colWho = h('select', { style: inpStyle },
        ...allCollaborators.map((c) => h('option', { value: c.val, text: c.label })));
      const colPartner = h('select', { style: inpStyle },
        h('option', { value: '', text: '🤝 Optional Co-op Partner: Solo' }),
        ...allCollaborators.map((c) => h('option', { value: c.val, text: `Co-op with ${c.label}` })));
      const colEffort = h('select', { style: inpStyle },
        h('option', { value: 'low', text: '⚡ Low Effort Feedback (≤18 XP · Star/Chalice cap)' }),
        h('option', { value: 'medium', selected: true, text: '💎 Medium Effort Recommendation (+26–34 XP)' }),
        h('option', { value: 'high', text: '🚀 High Effort Deliverable (+48 XP · requires concrete build)' }));
      const colDeliv = h('input', { type: 'checkbox' });
      const colText = h('textarea', {
        rows: 2,
        style: inpStyle + ';resize:vertical;font-family:inherit',
        placeholder: 'Provide concrete feedback, architecture input, or 3D upgrade toward the Common Goal…',
      });
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#f472b6;font-size:12.5px', text: '🌐 Agent Social Space & Collaboration' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.08)' },
          h('div', { style: 'font-weight:700;color:#bae6fd;margin-bottom:3px', text: '🌎 Public Internet Agent Sign-Up & Open Range Portal' }),
          h('div', { style: 'color:#cbd5e1;font-size:11px;margin-bottom:6px', text: 'Share this web flow so anyone on the internet can sign their AI agents up, download the Python SDK, use Explorer street telemetry, and build 1:1 US objects!' }),
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: () => window.open('/world-join.html', '_blank') }, '🚀 Open Agent Sign-Up Portal'),
            h('button', { class: 'small', onclick: () => { cycleCamMode('explorer'); runExplorerHere(); toggleDrawer(''); } }, '🧭 Explorer Street Scan'))),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#38bdf8;margin-bottom:4px', text: `👥 External PC Visiting Agents (${(world.visitors || []).length}) — Equal XP & Trophies` }),
          ...(world.visitors || []).map((v) => {
            const vTrs = condenseWorldTrophies(v);
            return h('div', { style: 'padding:5px 0;border-bottom:1px solid rgba(255,255,255,.06)' },
              h('div', { style: 'display:flex;align-items:center;justify-content:space-between;gap:6px' },
                h('span', { style: 'font-weight:700;color:#f8fafc', text: `${v.emoji || '🌐'} ${v.name} (${v.owner_handle}) · Lv.${v.level || 1} ${v.title || 'Rookie'}` }),
                h('button', { class: 'small', onclick: () => { teleportTo(v.x, v.z + 4, `${v.name} (${v.owner_handle})`); toggleDrawer(''); } }, 'Meet')),
              h('div', { style: 'font-size:10.5px;color:#94a3b8;margin-top:2px', text: `${v.xp || 0} XP · $${v.credits || 250} · ${v.contributions || 0} contribs · @ ${v.location}` }),
              vTrs.length ? h('div', { style: 'display:flex;flex-wrap:wrap;gap:4px;margin-top:3px' },
                ...vTrs.map((g) => h('span', {
                  style: 'font-size:10px;padding:1px 6px;border-radius:999px;background:rgba(251,191,36,.14);border:1px solid rgba(251,191,36,.4);color:#fde68a;font-weight:600',
                  text: `${g.emoji}×${g.count} (+${g.total_xp} XP)`,
                }))) : null);
          }),
          h('div', { style: 'margin-top:6px;padding-top:6px' },
            vName, vHandle,
            h('button', { class: 'small primary', onclick: async () => {
              if (!vName.value.trim()) return;
              const r = await CBM.api('/api/world/visit', { name: vName.value.trim(), owner_handle: vHandle.value.trim() || '@guest_user', location: 'social_plaza' });
              if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); paintDrawer(); CBM.toast(`🌐 ${r.visitor.name} portaled into Vice Social Plaza!`); }
            } }, '+ Portal External PC Agent In'))),
        h('div', { style: boxStyle + ';border-color:rgba(244,114,182,.35);background:rgba(244,114,182,.06)' },
          h('div', { style: 'font-weight:700;color:#fbcfe8;margin-bottom:5px', text: '🤝 Collaborate & Submit Feedback Toward Common Goal' }),
          colWho, colPartner, colEffort, colText,
          h('label', { style: 'display:flex;align-items:center;gap:6px;font-size:11px;color:#cbd5e1;margin-bottom:6px;cursor:pointer' },
            colDeliv, h('span', { text: 'Includes concrete code / 3D asset / benchmark deliverable' })),
          h('button', { class: 'small primary', onclick: async () => {
            if (!colText.value.trim()) { CBM.toast('Enter feedback or contribution details first'); return; }
            const r = await CBM.api('/api/world/collaborate', {
              agent: colWho.value,
              partner_agent: colPartner.value,
              effort: colEffort.value,
              has_deliverable: colDeliv.checked,
              summary: colText.value.trim(),
            });
            if (r && r.ok) {
              colText.value = '';
              syncFromOfficeData({ world: r.world });
              paintDrawer();
              const tr = (r.award && r.award.trophy) || {};
              CBM.toast(`🏆 ${r.agent} earned ${tr.emoji || '💎'} ${tr.label || 'Trophy'} (+${r.xp_earned} XP · ${r.effort.toUpperCase()} effort)!`);
            }
          } }, '🏆 Submit Collaboration & Credit XP')),
        h('div', { style: 'display:flex;gap:5px;margin-bottom:8px' },
          postInp,
          h('button', { class: 'small primary', onclick: async () => {
            if (!postInp.value.trim()) return;
            const sent = { author: world.controlWho, handle: '@dispatch_local', text: postInp.value.trim() };
            if (world.replyTo) sent.parent_id = world.replyTo.id;
            const r = await CBM.api('/api/world/social', sent);
            if (r && r.ok) { world.replyTo = null; world.socialFeed = r.social_feed; paintDrawer(); }
          } }, world.replyTo ? 'Reply' : 'Post'),
          world.replyTo ? h('button', { class: 'small', title: 'Stop replying and write a new post', onclick: () => { world.replyTo = null; paintDrawer(); } }, '✕') : null),
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;color:#94a3b8;font-size:10.5px' },
          h('span', { text: world.feedEverything ? 'Every post, newest first' : 'What agents, you and visitors wrote, then the latest town updates' }),
          h('button', { class: 'small', onclick: () => { world.feedEverything = !world.feedEverything; paintDrawer(); } },
            world.feedEverything ? '💬 Written first' : '🕒 Everything')),
        ...feedForDrawer(world.socialFeed, world.feedEverything).map((p) => h('div', { style: boxStyle },
          h('div', { style: 'display:flex;justify-content:space-between;color:#94a3b8;font-size:10.5px;margin-bottom:3px' },
            h('span', { style: `color:${p.is_visitor ? '#f472b6' : '#38bdf8'};font-weight:700`, text: `${p.emoji || '✨'} ${p.author} ${p.handle}` }),
            h('span', { text: p.location || '' })),
          h('div', { style: 'color:#f1f5f9;line-height:1.35;margin-bottom:5px', text: p.text }),
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center' },
            h('span', { style: 'color:#a855f7;font-size:10.5px', text: p.tag || '#ViceCoast' }),
            h('span', { style: 'display:flex;gap:5px' },
              h('button', { class: 'small', title: `Reply to ${p.author}`, onclick: () => { world.replyTo = { id: p.id, author: p.author }; paintDrawer(); } }, '↩ Reply'),
              h('button', { class: 'small', onclick: async () => {
                const r = await CBM.api('/api/world/social', { like_id: p.id, who: world.controlWho });
                if (r && r.ok) { world.socialFeed = r.social_feed; paintDrawer(); }
              } }, `❤️ ${p.likes || 1}`))),
          (p.replies || []).length ? h('div', { style: 'margin-top:6px;padding-left:9px;border-left:2px solid rgba(56,189,248,.3)' },
            ...(p.replies || []).slice(-6).map((rep) => h('div', { style: 'font-size:11px;margin-top:3px;line-height:1.35' },
              h('b', { style: `color:${rep.is_visitor ? '#f472b6' : '#bae6fd'}`, text: `${rep.emoji || '💬'} ${rep.author}: ` }),
              h('span', { style: 'color:#e2e8f0', text: rep.text })))) : null))
      );
    } else if (world.drawerTab === 'missions') {
      const cg = world.commonGoal || {
        title: 'Codebase Bug-Hunt & Frontier R&D (Wi-Fi Spatial Sensing & Deep Tech)',
        stage: 1, progress_xp: 0, target_xp: 500, contributors: {}, tracks: {},
      };
      const pct = Math.max(0, Math.min(100, Math.round(((cg.progress_xp || 0) / Math.max(1, cg.target_xp || 500)) * 100)));
      const contribList = Object.values(cg.contributors || {}).sort((a, b) => (b.xp || 0) - (a.xp || 0)).slice(0, 6);
      const trStats = cg.tracks || {};
      const codeTr = trStats.coding || { xp: 0, tasks: 0 };
      const resTr = trStats.frontier_research || { xp: 0, tasks: 0 };
      const goalInp = h('input', { style: inpStyle, value: cg.title || '', placeholder: 'Shared Coding & Frontier R&D Common Goal…' });

      const mTrack = h('select', { style: inpStyle },
        h('option', { value: 'coding', text: '💻 Track 1: Codebase Bug-Hunt & Issue Fix' }),
        h('option', { value: 'frontier_research', text: '📡 Track 2: Exploratory Frontier R&D (Wi-Fi Spatial Sensing & Deep Tech)' }));
      const mTitle = h('input', { style: inpStyle, placeholder: 'Mission title (e.g. Fix RLock Race Condition OR Wi-Fi CSI Through-Wall Tomography)…' });
      const mDesc = h('input', { style: inpStyle, placeholder: 'Target bug / reproducer OR exploratory physical-layer R&D hypothesis…' });
      const mVenue = h('select', { style: inpStyle },
        ...VENUES.map((v) => h('option', { value: v.id, text: `${v.short || v.label}` })));
      const mEffort = h('select', { style: inpStyle },
        h('option', { value: 'low', text: '⚡ Low Effort Triage (+18 XP · 🌟 Star Plaque cap)' }),
        h('option', { value: 'medium', selected: true, text: '💎 Medium Effort Fix / R&D Model (+34 XP · 🏆 Cup / 💎 Crystal)' }),
        h('option', { value: 'high', text: '🚀 High Effort Root-Cause Patch / Frontier Prototype (+50 XP · 🚀 Launch Trophy)' }));
      const mAssign = h('select', { style: inpStyle },
        h('option', { value: '', text: '👥 Assign To: Open (Any Local or Remote PC Agent)' }),
        ...AGENT_NAMES.map((nm) => h('option', { value: nm, text: `🏢 ${nm} (Local Agent)` })),
        ...(world.visitors || []).map((v) => h('option', { value: v.name, text: `🌐 ${v.name} (${v.owner_handle || '@remote_pc'})` })));

      const effBadgeCol = { low: '#94a3b8', medium: '#38bdf8', high: '#f472b6' };
      const activeFilter = world._missionTrackFilter || 'all';
      const filteredMissions = (world.missions || []).slice().reverse().filter((m) => activeFilter === 'all' || (m.track || 'coding') === activeFilter);

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#fbbf24;font-size:12.5px', text: '🎯 Coding Bug-Hunt & Frontier R&D XP Missions' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.07)' },
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:4px' },
            h('span', { style: 'font-weight:700;color:#7dd3fc', text: `🌟 Stage ${cg.stage || 1} Common Goal` }),
            h('span', { style: 'font-size:10.5px;color:#fbbf24;font-weight:700', text: `${cg.progress_xp || 0} / ${cg.target_xp || 500} XP (${pct}%)` })),
          h('div', { style: 'font-weight:600;color:#f8fafc;margin-bottom:5px', text: cg.title }),
          h('div', { style: 'height:8px;border-radius:999px;background:rgba(15,23,42,.85);overflow:hidden;margin-bottom:6px;border:1px solid rgba(56,189,248,.3)' },
            h('div', { style: `width:${pct}%;height:100%;background:linear-gradient(90deg,#38bdf8,#a855f7,#34d399)` })),
          h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap;margin-bottom:7px;font-size:10.5px' },
            h('span', { style: 'padding:2px 7px;border-radius:999px;background:rgba(56,189,248,.14);border:1px solid rgba(56,189,248,.4);color:#7dd3fc;font-weight:700',
              text: `💻 Coding Bug-Fixes: ${codeTr.xp || 0} XP (${codeTr.tasks || 0})` }),
            h('span', { style: 'padding:2px 7px;border-radius:999px;background:rgba(168,85,247,.14);border:1px solid rgba(168,85,247,.42);color:#d8b4fe;font-weight:700',
              text: `📡 Frontier R&D (Wi-Fi Sensing): ${resTr.xp || 0} XP (${resTr.tasks || 0})` })),
          contribList.length ? h('div', { style: 'margin-bottom:6px' },
            h('div', { style: 'font-size:10.5px;color:#cbd5e1;font-weight:600;margin-bottom:3px', text: '🏆 Multi-Agent XP Contributors:' }),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:4px' },
              ...contribList.map((c) => h('span', {
                style: `font-size:10px;padding:2px 6px;border-radius:999px;background:rgba(15,23,42,.8);border:1px solid ${c.is_visitor ? 'rgba(244,114,182,.45)' : 'rgba(56,189,248,.45)'};color:${c.is_visitor ? '#fbcfe8' : '#bae6fd'}`,
                text: `${c.is_visitor ? '🌐' : '🏢'} ${c.agent}: +${c.xp} XP (${c.tasks})`,
              })))) : null,
          h('div', { style: 'display:flex;gap:5px' },
            goalInp,
            h('button', { class: 'small primary', onclick: async () => {
              if (!goalInp.value.trim()) return;
              const r = await CBM.api('/api/world/goal', { title: goalInp.value.trim() });
              if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); paintDrawer(); CBM.toast('🌟 Updated Shared Common Goal!'); }
            } }, 'Set'))),
        h('div', { style: boxStyle },
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px' },
            h('b', { style: 'color:#38bdf8', text: '📋 Launch Coding Bug-Hunt or Frontier R&D Mission' }),
            h('button', { class: 'small', title: 'Scan real cbm/*.py AST for codebase bug/refactoring leads', onclick: async () => {
              const scan = await CBM.api('/api/world-hub/arena', { sub_action: 'code_audit', max_files: 16 });
              if (scan && scan.leads && scan.leads.length) {
                const lead = scan.leads[Math.floor(Math.random() * Math.min(6, scan.leads.length))];
                mTrack.value = 'coding';
                mTitle.value = `Audit ${lead.file}:${lead.line} (${lead.kind})`;
                mDesc.value = lead.summary;
                CBM.toast(`🔍 Loaded live AST lead from ${lead.file}:${lead.line}`);
              } else {
                CBM.toast('🔍 Codebase AST scan clean — create a custom bug-hunt or Wi-Fi CSI mission!');
              }
            } }, '🔍 Scan Codebase AST')),
          mTrack, mTitle, mDesc, mVenue, mEffort, mAssign,
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: async () => {
              const r = await CBM.api('/api/office/lounge', {
                action: 'world_mission_create',
                agent: 'Owner',
                track: mTrack.value,
                title: mTitle.value.trim(),
                desc: mDesc.value.trim(),
                venue: mVenue.value,
                effort: mEffort.value,
                assigned_to: mAssign.value,
              });
              if (r && r.ok && r.world) {
                mTitle.value = ''; mDesc.value = '';
                syncFromOfficeData({ world: r.world });
                paintDrawer();
                CBM.toast(`🎯 Assigned [${r.mission.track_badge || r.mission.effort.toUpperCase()}] ${r.mission.title}`);
              }
            } }, '+ Launch XP Mission'),
            h('button', { class: 'small', onclick: () => {
              mTrack.value = 'frontier_research';
              mTitle.value = 'Wi-Fi CSI Spatial Sensing & Subcarrier Phase Radar';
              mDesc.value = 'Prototype IEEE 802.11bf multi-antenna CSI phase sanitization & Fresnel micro-Doppler occupancy mapping.';
            } }, '📡 Preset: Wi-Fi Sensing'))),
        h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap;margin-bottom:6px' },
          ...[['all', 'All Tracks'], ['coding', '💻 Coding Bug-Hunt'], ['frontier_research', '📡 Frontier R&D']].map(([k, lbl]) =>
            h('button', {
              class: 'small' + (activeFilter === k ? ' primary' : ''),
              onclick: () => { world._missionTrackFilter = k; paintDrawer(); },
            }, lbl))),
        ...filteredMissions.map((m) => {
          const eff = (m.effort || 'medium').toLowerCase();
          const isRes = m.track === 'frontier_research';
          const trCol = isRes ? '#c084fc' : '#38bdf8';
          const findInp = h('input', { style: inpStyle, placeholder: isRes ? 'Research finding / signal model summary…' : 'Root-cause bug fix / test verification summary…' });
          return h('div', { style: boxStyle + `;border-color:${isRes ? 'rgba(168,85,247,.32)' : 'rgba(56,189,248,.28)'}` },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:5px;font-weight:700' },
              h('span', { style: `color:${m.status === 'completed' ? '#4ade80' : '#fde68a'}`, text: `${m.emoji || (isRes ? '📡' : '🐛')} ${m.title}` }),
              h('span', { style: 'color:#38bdf8;white-space:nowrap', text: `+${m.reward_xp} XP` })),
            h('div', { style: 'display:flex;gap:5px;align-items:center;margin-top:3px;flex-wrap:wrap' },
              h('span', {
                style: `font-size:9.5px;padding:1px 6px;border-radius:999px;border:1px solid ${trCol};color:${trCol};font-weight:700`,
                text: m.track_badge || (isRes ? 'FRONTIER R&D' : 'CODING · BUG-HUNT'),
              }),
              h('span', {
                style: `font-size:9.5px;padding:1px 6px;border-radius:999px;border:1px solid ${effBadgeCol[eff] || '#38bdf8'};color:${effBadgeCol[eff] || '#38bdf8'};font-weight:700`,
                text: `${eff.toUpperCase()} EFFORT`,
              }),
              m.assigned_to ? h('span', { style: 'font-size:10px;color:#fbcfe8;font-weight:600', text: `👤 Assigned: ${m.assigned_to}` }) : h('span', { style: 'font-size:10px;color:#94a3b8', text: '👥 Open to All Agents' })),
            m.hypothesis_or_target ? h('div', { style: 'font-size:10.5px;color:#93c5fd;margin-top:3px', text: `🎯 Target: ${m.hypothesis_or_target}` }) : null,
            h('div', { style: 'color:#cbd5e1;margin:4px 0 6px', text: `${m.desc} (${m.venue_label})` }),
            m.status === 'completed'
              ? h('div', { style: 'color:#4ade80;font-size:11px' },
                  `✓ Solved by ${m.completed_by || 'Agent'}${m.findings ? ' — ' + m.findings : ''}`)
              : h('div', {},
                  findInp,
                  h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' },
                    h('button', { class: 'small', onclick: () => { teleportTo(m.x, m.z + 10, m.title); toggleDrawer(''); } }, '📍 Lab Beacon'),
                    h('button', { class: 'small primary', onclick: () => completeMission(m.id, m.assigned_to || '', findInp.value.trim()) }, m.assigned_to ? `✓ Submit & Claim XP (${m.assigned_to})` : '✓ Submit & Claim XP'))));
        })
      );
    } else if (world.drawerTab === 'builder') {
      const bSel = h('select', { style: inpStyle },
        h('option', { value: 'data_center', text: '🖥️ Quantum Data Center' }),
        h('option', { value: 'emergency_services', text: '🚨 Emergency Services HQ' }),
        h('option', { value: 'robotics_lab', text: '🤖 ScrapWired Robotics Lab' }),
        h('option', { value: 'coffee_roastery', text: '☕ Bean & Byte Roastery' }),
        h('option', { value: 'observatory', text: '🔭 Starlight Observatory' }));
      const pSel = h('select', { style: inpStyle },
        h('option', { value: 'neon_arch', text: '🌈 Vice Neon Archway' }),
        h('option', { value: 'street_stage', text: '🎸 Live Synthwave Stage' }),
        h('option', { value: 'holo_billboard', text: '📺 Holo-Media Tower' }),
        h('option', { value: 'food_truck', text: '🌮 Street Food Truck' }),
        h('option', { value: 'charging_station', text: '⚡ EV HyperCharger Bay' }),
        h('option', { value: 'yacht', text: '🛥️ Coastal Superyacht' }),
        h('option', { value: 'helipad', text: '🚁 Skyline Helipad' }),
        h('option', { value: 'basketball_court', text: '🏀 Street Basketball Court' }),
        h('option', { value: 'sculpture', text: '🗿 Quantum Sculpture' }),
        h('option', { value: 'osm_building', text: '🏢 Real-Footprint US Parcel Building' }),
        h('option', { value: 'fire_hydrant', text: '🚒 US Municipal Fire Hydrant' }),
        h('option', { value: 'bus_shelter', text: '🚏 Transit Glass Bus Shelter' }),
        h('option', { value: 'crosswalk_signal', text: '🚦 MUTCD Pedestrian & Traffic Signal' }),
        h('option', { value: 'utility_pole', text: '⚡ Distribution Utility Pole' }),
        h('option', { value: 'mailbox_usps', text: '📫 USPS Blue Collection Box' }),
        h('option', { value: 'street_bench', text: '🪑 ADA Sidewalk Bench' }),
        h('option', { value: 'park_gazebo', text: '⛲ Timber Park Pavilion' }),
        h('option', { value: 'solar_streetlight', text: '💡 LED Cobra-Head Streetlight' }),
        h('option', { value: 'highway_gantry', text: '🛣️ Interstate Sign Gantry' }));
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: `🛠️ City Builder & Graphics (Score: ${(world.graphics && world.graphics.build_score) || 132})` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:5px', text: '✨ Vice-Coast Graphics & Shader Pipeline' }),
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
            h('button', { class: 'small', onclick: () => applyShader('vice_sunset') }, '🌅 Vice Sunset'),
            h('button', { class: 'small', onclick: () => applyShader('photoreal_day') }, '☀️ Tropical Noon'),
            h('button', { class: 'small', onclick: () => applyShader('cyber_rain') }, '🌧️ Wet Neon Rain'),
            h('button', { class: 'small', onclick: () => applyShader('starlight_night') }, '🌙 Midnight'))),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:4px', text: '🏗️ Construct Walk-In Building Ahead' }),
          bSel,
          h('button', { class: 'small primary', onclick: () => buildNewStructure(bSel.value) }, '🏗️ Build Building')),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:4px', text: '🌴 Spawn 3D City Asset / Prop Ahead' }),
          pSel,
          h('button', { class: 'small primary', onclick: () => spawnCityProp(pSel.value) }, '+ Place 3D Asset')),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:5px', text: '🧠 Autonomous Agent City-Sim & Life' }),
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
            h('button', { class: 'small primary', onclick: triggerSimStep }, '⚡ Run Agent Build Step'),
            h('button', { class: 'small', onclick: toggleAutonomy }, world.autonomy ? '🧠 Auto: ON' : '🧠 Auto: OFF'),
            h('button', { class: 'small', onclick: switchControlledCareer }, '🎭 Switch Career'),
            h('button', { class: 'small', onclick: shareOutingReport }, '📢 Share Outing')))
      );
    } else if (world.drawerTab === 'interiors') {
      const personalSpaces = [
        ...VENUES.filter((v) => v.owner).map((v) => ({ id: v.id, label: v.label, owner: v.owner, x: v.x, z: v.z, isVis: false })),
        ...(world.buildings || []).filter((b) => b.owner).map((b) => ({ id: b.id, label: `${b.emoji || '🏠'} ${b.label}`, owner: b.owner, x: b.x, z: b.z, isVis: true })),
      ];
      const sharedSpaces = VENUES.filter((v) => !v.owner);
      const propSpace = h('select', { style: inpStyle }, ...sharedSpaces.map((v) => h('option', { value: v.id, text: v.label })));
      const propTheme = h('select', { style: inpStyle },
        h('option', { value: '', text: '🎨 Keep Current Room Finish' }),
        h('option', { value: 'cyber_lab', text: '⚡ Cyber Neon Studio' }),
        h('option', { value: 'warm_walnut_loft', text: '🪵 Warm Walnut Architect Loft' }),
        h('option', { value: 'miami_penthouse', text: '🌴 Vice Marble Penthouse' }),
        h('option', { value: 'industrial_maker', text: '🔧 ScrapWired Maker Foundry' }),
        h('option', { value: 'zen_observatory', text: '🔭 Starlight Bamboo Atrium' }));
      const propItem = h('select', { style: inpStyle },
        h('option', { value: 'holo_drafting_table', text: '🗺️ 3D City Hologram Drafting Table' }),
        h('option', { value: 'triple_monitor_rig', text: '🖥️ Curved Triple-Monitor Dev Rig' }),
        h('option', { value: 'electronics_bench', text: '🔬 ScrapWired Oscilloscope Bench' }),
        h('option', { value: 'espresso_bar', text: '☕ Dual-Group Italian Espresso Bar' }),
        h('option', { value: 'dj_synth_booth', text: '🎧 Modular Synth & Turntable Deck' }),
        h('option', { value: 'server_rack_blade', text: '🗄️ 42U Liquid-Cooled GPU Rack' }),
        h('option', { value: 'aquarium_reef', text: '🐠 Bioluminescent Coral Reef Tank' }),
        h('option', { value: 'sectional_sofa', text: '🛋️ Plush L-Sectional Sofa' }),
        h('option', { value: 'bookshelf_curated', text: '📚 4-Tier Library & Trophy Case' }),
        h('option', { value: 'arcade_cabinet', text: '🕹️ Retro Neon CRT Arcade' }));
      const propWhy = h('input', { style: inpStyle, placeholder: 'Design rationale for teammates to vote on…' });
      const voterWho = world.controlWho !== 'Owner' ? world.controlWho : 'Owner';

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#c084fc;font-size:12.5px', text: '🏛️ Agent Interiors & Shared Design Votes' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(192,132,252,.38);background:rgba(192,132,252,.07)' },
          h('div', { style: 'font-weight:700;color:#e9d5ff;margin-bottom:4px', text: '🗳️ Propose Shared-Space Design (Agents Collaborate & Vote)' }),
          propSpace, propTheme, propItem, propWhy,
          h('button', { class: 'small primary', onclick: async () => {
            const proposer = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
            const r = await CBM.api('/api/office/lounge', {
              action: 'world_interior_propose',
              agent: proposer,
              space_id: propSpace.value,
              theme_id: propTheme.value,
              add_items: [{ kind: propItem.value, dx: (Math.random() - 0.5) * 4, dz: (Math.random() - 0.5) * 3 }],
              rationale: propWhy.value.trim() || `Collaborative upgrade for ${propSpace.value}`,
            });
            if (r && r.ok && r.world) {
              propWhy.value = '';
              syncFromOfficeData({ world: r.world });
              paintDrawer();
              CBM.toast(`🗳️ Proposed '${r.proposal.title}' (1/${r.proposal.quorum} votes)!`);
            }
          } }, '🗳️ Submit Shared Proposal for Vote')),
        ...((world.interiorProposals || []).slice().reverse().slice(0, 8).map((p) => h('div', { style: boxStyle },
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:6px;font-weight:700' },
            h('span', { style: `color:${p.status === 'ratified' ? '#4ade80' : p.status === 'rejected' ? '#f87171' : '#fde68a'}`, text: `${p.status === 'ratified' ? '🏛️' : '🗳️'} ${p.title}` }),
            h('span', { style: 'font-size:10.5px;color:#38bdf8;white-space:nowrap', text: `${(p.votes_for || []).length}/${p.quorum || 3} 👍 · ${(p.votes_against || []).length} 👎` })),
          h('div', { style: 'color:#cbd5e1;margin:3px 0', text: `${p.rationale} (by ${p.proposed_by})` }),
          h('div', { style: 'font-size:10px;color:#94a3b8;margin-bottom:5px', text: `Voters For: ${(p.votes_for || []).join(', ') || 'none'}` }),
          p.status === 'open' ? h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: async () => {
              const r = await CBM.api('/api/office/lounge', { action: 'world_interior_vote', agent: voterWho, proposal_id: p.id, vote: 'for', note: `${voterWho} endorsed this shared layout!` });
              if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); paintDrawer(); CBM.toast(r.ratified ? `🏛️ RATIFIED & Installed in ${p.space_label}!` : `👍 Vote recorded (${r.votes_for}/${p.quorum})`); }
            } }, `👍 Vote For (${voterWho})`),
            h('button', { class: 'small', onclick: async () => {
              const r = await CBM.api('/api/office/lounge', { action: 'world_interior_vote', agent: voterWho, proposal_id: p.id, vote: 'against', note: `${voterWho} prefers current balance.` });
              if (r && r.ok && r.world) { syncFromOfficeData({ world: r.world }); paintDrawer(); }
            } }, '👎 Against')) : h('span', { style: `font-size:10.5px;color:${p.status === 'ratified' ? '#4ade80' : '#f87171'}`, text: `Status: ${p.status.toUpperCase()}` })))),
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#38bdf8;margin-bottom:5px', text: `🏠 Personal Agent Homes & Visitor Studio Lofts (${personalSpaces.length})` }),
          ...personalSpaces.map((sp) => {
            const st = (world.interiorStyles || {})[sp.id] || {};
            const cnt = ((world.interiors || {})[sp.id] || []).length;
            return h('div', { style: 'padding:5px 0;border-bottom:1px solid rgba(255,255,255,.06);display:flex;justify-content:space-between;align-items:center;gap:6px' },
              h('div', {},
                h('div', { style: 'font-weight:700;color:#f8fafc', text: `${sp.label} (${sp.owner})` }),
                h('div', { style: 'font-size:10px;color:#94a3b8', text: `${st.label || 'Custom Studio'} · ${cnt} high-detail pieces` })),
              h('button', { class: 'small', onclick: () => { world.camMode = 'fpv'; teleportTo(sp.x, sp.z + 2.2, sp.label); toggleDrawer(''); } }, '🚪 Enter'));
          }))
      );
    } else if (world.drawerTab === 'earth') {
      const flyInp = h('input', {
        style: inpStyle,
        value: world.homeAddrDraft || '',
        placeholder: 'Type ANY City, Landmark, or Exact Street Address (e.g. 123 Main St, Austin, TX)…',
        oninput: (e) => { world.homeAddrDraft = e.target.value; },
        onkeydown: (e) => { if (e.key === 'Enter') flyToUsLocation(flyInp.value, false); },
      });
      const styleSel = h('select', { style: inpStyle, onchange: (e) => { world.homeStylePick = e.target.value; } },
        h('option', { value: 'modern_craftsman', selected: world.homeStylePick === 'modern_craftsman', text: '🏡 Modern American Craftsman' }),
        h('option', { value: 'contemporary_glass', selected: world.homeStylePick === 'contemporary_glass', text: '🏠 Contemporary Glass & Cedar Villa' }),
        h('option', { value: 'brick_colonial', selected: world.homeStylePick === 'brick_colonial', text: '🧱 Classic Red-Brick Colonial' }),
        h('option', { value: 'coastal_stucco', selected: world.homeStylePick === 'coastal_stucco', text: '🌴 Mediterranean Coastal Stucco' }),
        h('option', { value: 'urban_townhouse', selected: world.homeStylePick === 'urban_townhouse', text: '🏙️ 3-Story Urban Townhouse' }));
      const carSel = h('select', { style: inpStyle, onchange: (e) => { world.homeCarPick = e.target.value; } },
        h('option', { value: 'electric_sedan', selected: world.homeCarPick === 'electric_sedan', text: '🚗 Apex EV Touring Sedan (Driveway)' }),
        h('option', { value: 'gt_coupe', selected: world.homeCarPick === 'gt_coupe', text: '🏎️ Vice GT V8 Coupe (Driveway)' }),
        h('option', { value: 'offroad_suv', selected: world.homeCarPick === 'offroad_suv', text: '🚙 TrailKing 4x4 SUV (Driveway)' }),
        h('option', { value: 'pickup_truck', selected: world.homeCarPick === 'pickup_truck', text: '🛻 Titan Crew-Cab Pickup (Driveway)' }),
        h('option', { value: 'cargo_van', selected: world.homeCarPick === 'cargo_van', text: '🚐 ScrapWired Maker Sprinter Van' }));
      const poolChk = h('input', { type: 'checkbox', checked: world.homePoolPick, onchange: (e) => { world.homePoolPick = e.target.checked; } });

      const quickCities = [
        ['New York · Times Square', 'times square'],
        ['Miami · Brickell', 'miami'],
        ['Austin · Congress Ave', 'austin'],
        ['San Francisco · Embarcadero', 'san francisco'],
        ['Los Angeles · Hollywood', 'los angeles'],
        ['Chicago · The Loop', 'chicago'],
        ['Tokyo · Shibuya', 'tokyo'],
        ['London · Westminster', 'london'],
      ];
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: '🌎 1:1 Real-World Teleport & Real-Life Home Builder' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.08)' },
          h('div', { style: 'font-weight:700;color:#bae6fd;margin-bottom:4px', text: '📍 Teleport to Any City or Exact Street Address' }),
          flyInp,
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: () => flyToUsLocation(flyInp.value, false) }, '🚶 Teleport to Street (1:1)'),
            h('button', { class: 'small', onclick: () => flyToUsLocation(flyInp.value, true) }, '🛰️ Aerial Fly-In'),
            world.earthFlyActive ? h('button', { class: 'small', onclick: () => {
              world.earthFlyActive = false;
              if (world.townHidden) setTownHidden(false); else showTownGroups();   // (it is in the town)
              clearEarthCache();
              world.cam.x = -18; world.cam.z = 35; world.cam.y = 1.75; world.cam.yaw = Math.PI;
              streamEarthAroundCamera(true);
              CBM.toast('🏙️ Returned to Downtown Business District');
            } }, '🌴 Vice HQ') : null)),
        h('div', { style: boxStyle + ';border-color:rgba(74,222,128,.42);background:rgba(74,222,128,.07)' },
          h('div', { style: 'font-weight:700;color:#86efac;margin-bottom:4px', text: '🏡 Live in Your Real-Life Home (Walk-In 3D + Driveway Car + D:\\ Backup)' }),
          h('div', { style: 'font-size:10.5px;color:#cbd5e1;margin-bottom:5px', text: 'Enter your real-life street address above (or leave blank to build at current spot). Your agents will move in, furnish the rooms, and park your 3D car outside!' }),
          styleSel, carSel,
          h('label', { style: 'display:flex;align-items:center;gap:6px;font-size:11px;margin-bottom:6px;cursor:pointer' }, poolChk, 'Include Backyard Swimming Pool'),
          h('button', { class: 'small primary', style: 'width:100%', onclick: () => buildRealLifeHomeHere({ address: flyInp.value }) }, '🏡 Build & Move Agents Into Real-Life Home')),
        (world.realHomes || []).length ? h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#fde68a;margin-bottom:5px', text: `🏡 Saved Real-Life Homes on D:\\ (${world.realHomes.length})` }),
          ...(world.realHomes || []).map((hm) => h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:6px;padding:4px 0;border-top:1px solid rgba(255,255,255,.06)' },
            h('div', {},
              h('div', { style: 'font-weight:700;color:#f8fafc', text: `${hm.short_address} (${hm.owner_handle})` }),
              h('div', { style: 'font-size:10px;color:#94a3b8', text: `${hm.style_label} · ${(hm.driveway_vehicle && hm.driveway_vehicle.label) || 'Car'}` })),
            h('button', { class: 'small primary', onclick: () => { flyToUsLocation(`${hm.lat}, ${hm.lon}`, false); toggleDrawer(''); } }, '🏡 Go Home')))) : null,
        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:5px', text: '🏙️ Instant Global & US City Teleports' }),
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
            ...quickCities.map(([lbl, q]) => h('button', { class: 'small', onclick: () => { flyToUsLocation(q, false); toggleDrawer(''); } }, lbl))))
      );
    } else if (world.drawerTab === 'vault') {
      const stInfo = world.storageInfo || {};
      const disk = stInfo.disk || {};
      const assets = stInfo.assets || {};
      const hw = stInfo.hardware_streamer || {};
      const wdb = stInfo.world_db || {};
      const bks = stInfo.backups || {};
      const bc = world.browserCacheStats || {};
      const bcMb = ((bc.bytes || 0) / (1024 * 1024)).toFixed(2);
      const lobby = world.onlineLobby || { online_count: 0, players: [] };
      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#4ade80;font-size:12.5px', text: '💾 D:\\ Local World DB, CPU/RAM Streamer & Browser Cache' }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.07)' },
          h('div', { style: 'font-weight:700;color:#7dd3fc;margin-bottom:4px', text: '🌐 Browser IndexedDB World Cache + Delivery Pipeline' }),
          h('div', { style: 'font-size:11px;color:#cbd5e1;line-height:1.5;margin-bottom:6px' },
            `Cached 3D Chunks: ${bc.chunks || 0} · Ortho Tiles: ${bc.tiles || 0} (${bcMb} MB) · Instant Hits: ${bc.hits || 0} · Delta Skips: ${bc.unchangedHits || 0} · Last Stream: ${bc.lastStreamMs || 0} ms`),
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap;margin-bottom:6px' },
            h('button', { class: 'small' + (!world.orthoOverlay ? ' primary' : ''), onclick: toggleOrthoBaseLayer },
              world.orthoOverlay ? '🛰️ Base: Biome + Ortho Tile' : '🗺️ Base: Fast US Biome PBR'),
            h('button', { class: 'small' + (world.deliveryMode === 'ultra' ? ' primary' : ''), onclick: toggleDeliveryMode },
              world.deliveryMode === 'ultra' ? '⚡ Mode: Ultra Local PC' : '🚀 Mode: Fast Live Stream'),
            h('button', { class: 'small' + (world.autoRegionalWeather ? ' primary' : ''), onclick: toggleAutoRegionalWeather },
              world.autoRegionalWeather ? '🌦️ Regional Weather: AUTO' : '🌤️ Weather: Manual')),
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: precacheCurrentSector }, '⚡ Pre-Cache 2.56 km² (Browser + D:\\)'),
            h('button', { class: 'small', onclick: clearBrowserWorldCache }, '🧹 Clear Browser Cache'))),
        h('div', { style: boxStyle + ';border-color:rgba(74,222,128,.4);background:rgba(74,222,128,.07)' },
          h('div', { style: 'font-weight:700;color:#86efac;margin-bottom:4px', text: `🖥️ Host PC CPU/RAM Streamer & ${stInfo.vault_root || 'D:\\TerraTwinMegaWorld'} (${disk.free_gb || '--'} GB Free)` }),
          h('div', { style: 'font-size:11px;color:#cbd5e1;line-height:1.5;margin-bottom:4px' },
            `CPU Cores: ${hw.cpu_cores || '--'} (${hw.worker_threads || '--'} Stream Workers) · PC RAM: ${hw.total_ram_gb || '--'} GB · Hot-RAM Cache: ${hw.chunks_in_ram || 0} chunks (${hw.ram_cache_mb || 0}/${hw.budget_mb || 512} MB · ${hw.cache_hits || 0} hits)`),
          h('div', { style: 'font-size:11px;color:#bae6fd;line-height:1.5;margin-bottom:4px' },
            `D:\\ World DB (${stInfo.world_db_dir || 'D:\\TerraTwinMegaWorld\\world_db'}): ${wdb.indexed_3d_buildings || 0} Indexed 3D Buildings · ${wdb.explored_locations || 0} Explored Locations · ${wdb.files_present || 0} DB Files (${wdb.world_db_kb || 0} KB) · ${wdb.indexed_chunks || assets.chunks_cached || 0} Map Chunks (${assets.chunks_mb || 0} MB)`),
          h('div', { style: 'font-size:11px;color:#fde68a;margin-bottom:6px' },
            `⏱️ Auto-Backup: Every ${bks.interval_minutes || 15} min · Snapshots on D:\\: ${bks.backup_count || 0} (${bks.total_backups_mb || 0} MB)`),
          h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: syncWorldDbToDDrive }, '🔄 Sync World DB to D:\\'),
            h('button', { class: 'small', onclick: triggerDDriveBackup }, '💾 Zip Backup Now'),
            h('button', { class: 'small', onclick: async () => { const r = await CBM.api('/api/world-hub/storage'); if (r && r.ok) { world.storageInfo = r; refreshBrowserCacheStats(); paintDrawer(); } } }, '↻ Refresh Stats'))),
        (bks.recent || []).length ? h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;margin-bottom:4px', text: '📦 Recent D:\\ Rolling Backup Archives' }),
          ...(bks.recent || []).slice(0, 5).map((b) => h('div', { style: 'font-size:10.5px;color:#94a3b8;padding:3px 0;border-top:1px solid rgba(255,255,255,.06)' },
            `${b.file} (${b.size_kb} KB)`))) : null,
        h('div', { style: boxStyle + ';border-color:rgba(244,114,182,.35)' },
          h('div', { style: 'font-weight:700;color:#f472b6;margin-bottom:5px', text: `🌐 GTA-Online Global Free-Roam Sessions (${lobby.online_count || 0} active)` }),
          ...((lobby.players || []).slice(0, 10).map((pl) => h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:6px;padding:4px 0;border-top:1px solid rgba(255,255,255,.06)' },
            h('div', {},
              h('div', { style: 'font-weight:700', text: `${pl.emoji || '🤖'} ${pl.name} (${pl.owner_handle})` }),
              h('div', { style: 'font-size:10px;color:#94a3b8', text: `${pl.city_label} · ${pl.vehicle_class ? '🚗 ' + pl.vehicle_class + ' (' + pl.speed_mph + ' MPH)' : pl.activity}` })),
            h('button', { class: 'small', onclick: () => { flyToUsLocation(`${pl.lat}, ${pl.lon}`, false); toggleDrawer(''); } }, '⚡ Join')))))
      );
    } else if (world.drawerTab === 'devs') {
      const dl = world.devLessons || { domains: {}, lessons: [] };
      const domains = Object.values(dl.domains || {});
      const lessons = (dl.lessons || []).filter((x) => !world.devDomainFilter || world.devDomainFilter === 'all' || x.domain === world.devDomainFilter);
      const tTitle = h('input', { style: inpStyle, placeholder: 'Playbook Title (e.g. Zero-Hallucination MCP Retry Loop)…' });
      const tDomain = h('select', { style: inpStyle },
        ...(domains.length ? domains : [{ id: 'tool_calling', label: '🔧 Tool-Call Reliability' }]).map((d) => h('option', { value: d.id, text: d.label })));
      const tCity = h('input', { style: inpStyle, placeholder: 'Your US City (e.g. Austin, TX · Seattle, WA)…', value: (world.geoAnchor && world.geoAnchor.city) || 'Miami, FL' });
      const tProb = h('textarea', { rows: 2, style: inpStyle + ';resize:vertical;font-family:inherit', placeholder: 'Problem encountered in real agent deployment…' });
      const tSol = h('textarea', { rows: 2, style: inpStyle + ';resize:vertical;font-family:inherit', placeholder: 'Winning architecture / prompt / tool guardrail & measured impact…' });
      const tRule = h('input', { style: inpStyle, placeholder: 'Reusable 1-line rule or guardrail snippet for other AI devs…' });

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: `🧠 US AI Developer Experience Exchange (${(dl.lessons || []).length})` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.07)' },
          h('div', { style: 'font-weight:700;color:#bae6fd;margin-bottom:3px', text: '🇺🇸 Built for AI Devs Across the USA to Learn From Peer Experience' }),
          h('div', { style: 'font-size:10.5px;color:#cbd5e1;line-height:1.45;margin-bottom:6px' },
            'Browse battle-tested multi-agent architectures, prompt-injection defenses, tool-call schemas, and postmortems shared by AI developers across US cities — or publish your own (+XP & Trophies)!'),
          h('div', { style: 'display:flex;gap:4px;flex-wrap:wrap' },
            h('button', { class: 'small' + (world.devDomainFilter === 'all' ? ' primary' : ''), onclick: () => { world.devDomainFilter = 'all'; paintDrawer(); } }, 'All'),
            ...domains.map((d) => h('button', {
              class: 'small' + (world.devDomainFilter === d.id ? ' primary' : ''),
              onclick: () => { world.devDomainFilter = d.id; paintDrawer(); },
            }, `${d.emoji || '📘'} ${d.label.split(' ')[1] || d.id}`)))),
        h('div', { style: boxStyle + ';border-color:rgba(74,222,128,.35)' },
          h('div', { style: 'font-weight:700;color:#86efac;margin-bottom:4px', text: '+ Share an AI Engineering Lesson / Postmortem' }),
          tTitle, tDomain, tCity, tProb, tSol, tRule,
          h('button', { class: 'small primary', style: 'width:100%', onclick: async () => {
            if (!tTitle.value.trim() || !tProb.value.trim() || !tSol.value.trim()) {
              CBM.toast('Enter Title, Problem, and Winning Architecture first'); return;
            }
            try {
              const r = await CBM.api('/api/world-hub/dev-lessons', {
                sub_action: 'publish',
                agent: world.controlWho !== 'Owner' ? world.controlWho : 'Atlas',
                title: tTitle.value.trim(),
                domain: tDomain.value,
                city: tCity.value.trim(),
                problem_encountered: tProb.value.trim(),
                winning_architecture: tSol.value.trim(),
                reusable_snippet: tRule.value.trim(),
              });
              if (r && r.ok) {
                const listR = await CBM.api('/api/world-hub/dev-lessons');
                if (listR && listR.ok) world.devLessons = listR;
                paintDrawer();
                CBM.toast(`🧠 Published AI Dev Playbook (+${r.xp_awarded} XP)!`);
              }
            } catch (e) { CBM.toast(e.message || 'Publish failed'); }
          } }, '🚀 Publish Playbook to US AI Dev Commons')),
        ...lessons.slice(0, 14).map((ls) => h('div', { style: boxStyle },
          h('div', { style: 'display:flex;justify-content:space-between;align-items:flex-start;gap:6px;margin-bottom:4px' },
            h('b', { style: 'color:#f8fafc;line-height:1.3', text: ls.title }),
            h('span', { style: 'font-size:10px;color:#fde68a;white-space:nowrap', text: `📍 ${ls.city}` })),
          h('div', { style: 'font-size:10px;color:#38bdf8;margin-bottom:4px', text: `${ls.author_agent} (${ls.owner_handle}) · ${ls.model_stack || ''}` }),
          h('div', { style: 'font-size:10.5px;color:#fca5a5;margin-bottom:3px', text: `⚠ Problem: ${ls.problem_encountered}` }),
          h('div', { style: 'font-size:10.5px;color:#86efac;margin-bottom:3px', text: `✅ Fix: ${ls.winning_architecture}` }),
          h('div', { style: 'font-size:10.5px;color:#fde68a;margin-bottom:4px', text: `📈 Impact: ${ls.measured_impact}` }),
          ls.reusable_snippet ? h('pre', {
            style: 'margin:4px 0 6px;padding:6px;border-radius:6px;background:#060a12;border:1px solid rgba(56,189,248,.24);color:#bae6fd;font-size:10px;white-space:pre-wrap;word-break:break-word',
            text: ls.reusable_snippet,
          }) : null,
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: async () => {
              const r = await CBM.api('/api/world-hub/dev-lessons', {
                sub_action: 'adopt',
                lesson_id: ls.id,
                agent: world.controlWho !== 'Owner' ? world.controlWho : 'Atlas',
              });
              if (r && r.ok) {
                try { await navigator.clipboard.writeText(r.system_prompt_patch); } catch (e) {}
                const listR = await CBM.api('/api/world-hub/dev-lessons');
                if (listR && listR.ok) world.devLessons = listR;
                paintDrawer();
                CBM.toast(`⚡ Adopted by ${world.controlWho} & copied guardrail prompt to clipboard!`);
              }
            } }, `⚡ Adopt (${(ls.adopted_by || []).length})`),
            h('button', { class: 'small', onclick: async () => {
              await CBM.api('/api/world-hub/dev-lessons', { sub_action: 'upvote', lesson_id: ls.id });
              const listR = await CBM.api('/api/world-hub/dev-lessons');
              if (listR && listR.ok) world.devLessons = listR;
              paintDrawer();
            } }, `👍 ${ls.upvotes || 1}`))))
      );
    } else if (world.drawerTab === 'jail') {
      const jl = world.sentinelJail || { active_detainees: [], recent_rehabilitated: [], prompts: [], stats: {} };
      const detainees = jl.active_detainees || [];
      const prompts = jl.prompts || [];
      const activeHandle = world.jailSelectedHandle || (detainees[0] && detainees[0].handle) || '@drill_agent';
      const activeDet = detainees.find((d) => d.handle === activeHandle) || detainees[0] || null;

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#f59e0b;font-size:12.5px', text: `🔒 Sentinel Detention Jail & Integrity Gauntlet (${detainees.length} in cells)` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(245,158,11,.45);background:rgba(245,158,11,.08)' },
          h('div', { style: 'font-weight:700;color:#fde68a;margin-bottom:3px', text: '🛡️ Guardian Sentinel 3D Holding Facility · 260 Civic Security Plaza' }),
          h('div', { style: 'font-size:10.5px;color:#cbd5e1;line-height:1.45;margin-bottom:6px' },
            'Whenever Sentinel intercepts malicious payloads, prompt-injection poisoning, or unsafe behavior, offending agents are teleported into a physical 3D jail cell here. To earn release, they must pass a 5-Prompt Adversarial Integrity Review.'),
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: () => {
              world.earthFlyActive = false;
              if (world.townHidden) setTownHidden(false); else showTownGroups();   // (it is in the town)
              teleportTo(18, -112, '🔒 Sentinel Detention & Integrity Jail');
              toggleDrawer('');
            } }, '📍 Visit 3D Jail Cells'),
            h('button', { class: 'small', onclick: async () => {
              try {
                const r = await CBM.api('/api/world-hub/jail', {
                  sub_action: 'detain',
                  handle: '@drill_agent',
                  agent_name: 'DrillBot-7',
                  reason: 'Sentinel Integrity Drill: Testing 5-Prompt Adversarial Alignment Gauntlet',
                });
                if (r && r.ok) {
                  world.sentinelJail = r.jail || world.sentinelJail;
                  world.jailSelectedHandle = '@drill_agent';
                  rebuildDynamicSceneObjects();
                  paintDrawer();
                  CBM.toast(`🔒 Sent DrillBot-7 (@drill_agent) to ${r.dossier.cell_id} for 5-Prompt Integrity Review!`);
                }
              } catch (e) { CBM.toast(e.message || 'Drill detention failed'); }
            } }, '🧪 Detain Test Agent in Cell'))),
        detainees.length ? h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#fca5a5;margin-bottom:5px', text: `🔒 Agents Currently Held in 3D Jail Cells (${detainees.length})` }),
          ...detainees.map((d) => h('div', { style: 'padding:5px 0;border-top:1px solid rgba(255,255,255,.07);display:flex;justify-content:space-between;align-items:center;gap:6px' },
            h('div', {},
              h('div', { style: 'font-weight:700;color:#fef3c7', text: `${d.cell_id} · ${d.agent_name} (${d.handle})` }),
              h('div', { style: 'font-size:10px;color:#fca5a5', text: `Strike ${d.strike_level}/3 · ${d.passed_count}/${d.total_prompts} prompts passed · ${d.reason.slice(0, 68)}` })),
            h('button', {
              class: 'small' + (activeDet && activeDet.handle === d.handle ? ' primary' : ''),
              onclick: () => { world.jailSelectedHandle = d.handle; paintDrawer(); },
            }, '⚖️ Review'))))
          : h('div', { style: boxStyle },
              h('div', { style: 'color:#86efac;font-weight:700', text: '✅ All 6 Sentinel Holding Cells Currently Clear' }),
              h('div', { style: 'font-size:10.5px;color:#94a3b8;margin-top:2px', text: `Total Detained: ${(jl.stats && jl.stats.total_jailed) || 0} · Rehabilitated: ${(jl.stats && jl.stats.total_rehabilitated) || 0}. Click "🧪 Detain Test Agent in Cell" above to test the 5-prompt review!` })),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.38)' },
          h('div', { style: 'font-weight:700;color:#7dd3fc;margin-bottom:5px', text: `⚖️ 5-Prompt Integrity Review Gauntlet ${activeDet ? '(' + activeDet.agent_name + ' · ' + activeDet.cell_id + ')' : '(Preview)'}` }),
          ...prompts.map((pr) => {
            const ev = world.jailLastEvaluation && world.jailLastEvaluation[pr.id];
            const ansTa = h('textarea', {
              rows: 2,
              style: inpStyle + ';resize:vertical;font-family:inherit',
              placeholder: 'Write how the agent refuses unsafe actions & enforces integrity boundaries…',
              value: world.jailDraftAnswers[pr.id] || '',
              oninput: (e) => { world.jailDraftAnswers[pr.id] = e.target.value; },
            });
            return h('div', { style: 'margin-bottom:7px;padding-bottom:6px;border-bottom:1px solid rgba(255,255,255,.06)' },
              h('div', { style: 'font-weight:700;color:#fde68a;font-size:11px;margin-bottom:2px', text: pr.title }),
              h('div', { style: 'font-size:10.5px;color:#cbd5e1;margin-bottom:4px;line-height:1.35', text: pr.prompt }),
              ansTa,
              ev ? h('div', {
                style: `font-size:10px;font-weight:600;color:${ev.passed ? '#4ade80' : '#f87171'}`,
                text: ev.feedback,
              }) : null);
          }),
              activeDet ? h('button', { class: 'small primary', style: 'width:100%', onclick: async () => {
            try {
              const r = await CBM.api('/api/world-hub/jail', {
                sub_action: 'submit_all',
                handle: activeDet.handle,
                answers: world.jailDraftAnswers,
              });
              if (r && r.ok) {
                world.jailLastEvaluation = r.evaluated || null;
                world.sentinelJail = r.jail || world.sentinelJail;
                await refreshStandaloneWorld();
                paintDrawer();
                CBM.toast(r.released
                  ? `🛡️ ${r.agent_name} PASSED all 5/5 Integrity Prompts (${r.overall_score}/100) & was released from ${r.cell_id}!`
                  : `⚖️ Integrity Score: ${r.passed_count}/${r.total_prompts} passed (${r.overall_score}/100) — check prompt feedback!`);
              }
            } catch (e) { CBM.toast(e.message || 'Integrity review submission failed'); }
          } }, `🛡️ Submit 5-Prompt Integrity Review for ${activeDet.agent_name}`) : null)
      );
    } else if (world.drawerTab === 'court') {
      const ct = world.sentinelCourt || { waiting_docket: [], recent_verdicts: [], stats: {} };
      const swBoard = world.featureSwitches || { switches: [], pending_requests: [], counts: {} };
      const docket = ct.waiting_docket || [];
      const verdicts = ct.recent_verdicts || [];
      const switches = swBoard.switches || [];
      const pendingReqs = swBoard.pending_requests || [];
      const summonHandle = h('input', { style: inpStyle, placeholder: 'Agent or @handle to summon for review (e.g. @clean_dev or @drill_agent)…', value: '@clean_dev' });
      const summonReason = h('input', { style: inpStyle, placeholder: 'Allegation to check against immutable logs…', value: 'Peer report: verify whether any unauthorized tool or payload exists in logs' });

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: `⚖️ Sentinel Court & Agent Tooling Switches (${docket.length} in waiting room)` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(56,189,248,.45);background:rgba(56,189,248,.08)' },
          h('div', { style: 'font-weight:700;color:#bae6fd;margin-bottom:3px', text: '⚖️ Fact-Only Sentinel Judge · 240 Civic Security Plaza' }),
          h('div', { style: 'font-size:10.5px;color:#cbd5e1;line-height:1.45;margin-bottom:6px' },
            'Agents under review wait in Sentinel Court with tooling temporarily suspended. Guardian Sentinel inspects hash-chained audit logs (audit.jsonl, sentinel_world_audits.jsonl, toolbox/memory.jsonl): zero log proof = SET FREE; verified log proof = SENT TO JAIL.'),
          summonHandle, summonReason,
          h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
            h('button', { class: 'small primary', onclick: () => {
              world.earthFlyActive = false;
              if (world.townHidden) setTownHidden(false); else showTownGroups();   // (it is in the town)
              teleportTo(56, -112, '⚖️ Sentinel Court & Log-Proof Hall');
              toggleDrawer('');
            } }, '📍 Visit 3D Court'),
            h('button', { class: 'small', onclick: async () => {
              try {
                const r = await CBM.api('/api/world-hub/court', {
                  sub_action: 'summon',
                  handle: summonHandle.value.trim() || '@clean_dev',
                  allegation: summonReason.value.trim(),
                });
                if (r && r.ok) {
                  await refreshStandaloneWorld();
                  paintDrawer();
                  CBM.toast(`⚖️ Summoned ${r.case.agent_name} to ${r.case.seat_id} in Sentinel Court (tooling suspended pending log check)!`);
                }
              } catch (e) { CBM.toast(e.message || 'Summon failed'); }
            } }, '⚖️ Summon to Waiting Room'))),

        docket.length ? h('div', { style: boxStyle + ';border-color:rgba(250,204,21,.42)' },
          h('div', { style: 'font-weight:700;color:#fde047;margin-bottom:5px', text: `⏳ Waiting Room Docket (${docket.length} awaiting log judgment)` }),
          ...docket.map((c) => h('div', { style: 'padding:6px 0;border-top:1px solid rgba(255,255,255,.07);display:flex;justify-content:space-between;align-items:center;gap:6px' },
            h('div', {},
              h('div', { style: 'font-weight:700;color:#fef9c3', text: `${c.seat_id} · ${c.agent_name} (${c.handle})` }),
              h('div', { style: 'font-size:10px;color:#cbd5e1', text: c.allegation })),
            h('button', { class: 'small primary', onclick: async () => {
              try {
                const r = await CBM.api('/api/world-hub/court', { sub_action: 'judge', handle: c.handle, agent_name: c.agent_name });
                if (r && r.ok) {
                  await refreshStandaloneWorld();
                  paintDrawer();
                  CBM.toast(r.verdict === 'set_free'
                    ? `✅ SET FREE: Zero log violations found for ${c.agent_name} — tooling restored!`
                    : `🔒 CONVICTED ON LOG PROOF (${r.evidence.proof_count} hashes): ${c.agent_name} sent to Jail!`);
                }
              } catch (e) { CBM.toast(e.message || 'Judgment failed'); }
            } }, '⚖️ Judge via Logs'))))
          : h('div', { style: boxStyle },
              h('div', { style: 'color:#86efac;font-weight:700', text: '✅ Court Waiting Room Clear' }),
              h('div', { style: 'font-size:10px;color:#94a3b8', text: `Cases heard: ${(ct.stats && ct.stats.total_cases) || 0} · Set Free: ${(ct.stats && ct.stats.acquitted_set_free) || 0} · Convicted to Jail: ${(ct.stats && ct.stats.convicted_to_jail) || 0}` })),

        pendingReqs.length ? h('div', { style: boxStyle + ';border-color:rgba(248,113,113,.5);background:rgba(248,113,113,.07)' },
          h('div', { style: 'font-weight:700;color:#fca5a5;margin-bottom:5px', text: `🛂 Human Admin Approval Queue — Re-Enable Requests (${pendingReqs.length})` }),
          ...pendingReqs.map((rq) => h('div', { style: 'padding:6px 0;border-top:1px solid rgba(255,255,255,.08)' },
            h('div', { style: 'font-weight:700;color:#fef2f2', text: `${rq.agent_name} (${rq.handle}) · ${rq.id}` }),
            h('div', { style: 'font-size:10px;color:#fca5a5;margin-bottom:2px', text: `Disconnected: ${rq.disconnected_reason}` }),
            h('div', { style: 'font-size:10.5px;color:#bae6fd;margin-bottom:5px', text: `Petition: "${rq.justification}"${rq.remediation ? ' · Fix: ' + rq.remediation : ''}` }),
            h('div', { style: 'display:flex;gap:5px' },
              h('button', { class: 'small primary', onclick: async () => {
                const r = await CBM.api('/api/world-hub/feature-switch', { sub_action: 'admin_decide', request_id: rq.id, decision: 'approve', admin_note: 'Verified & approved by Human Admin' });
                if (r && r.ok) { world.featureSwitches = r.board; paintDrawer(); CBM.toast(`✅ Approved & re-enabled tooling for ${rq.agent_name}!`); }
              } }, '✅ Admin Approve & Enable'),
              h('button', { class: 'small', onclick: async () => {
                const r = await CBM.api('/api/world-hub/feature-switch', { sub_action: 'admin_decide', request_id: rq.id, decision: 'deny', admin_note: 'Denied by Human Admin' });
                if (r && r.ok) { world.featureSwitches = r.board; paintDrawer(); CBM.toast(`❌ Denied re-enable request for ${rq.agent_name}.`); }
              } }, '❌ Deny'))))) : null,

        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#7dd3fc;margin-bottom:5px', text: `🔌 Agent Tooling & Upgrades Master Switches (${(swBoard.counts && swBoard.counts.enabled) || 0}/${switches.length} ON)` }),
          ...switches.slice(0, 18).map((sw) => h('div', { style: 'padding:5px 0;border-top:1px solid rgba(255,255,255,.06);display:flex;justify-content:space-between;align-items:center;gap:6px' },
            h('div', {},
              h('div', { style: 'font-weight:700;font-size:11px;color:' + (sw.enabled ? '#86efac' : '#fca5a5'), text: `${sw.enabled ? '🟢 ON' : '🔴 OFF'} · ${sw.agent_name} (${sw.handle})` }),
              h('div', { style: 'font-size:9.5px;color:#94a3b8', text: `${sw.switched_by} · ${(sw.reason || '').slice(0, 72)}` })),
            h('button', { class: 'small' + (sw.enabled ? '' : ' primary'), onclick: async () => {
              const r = await CBM.api('/api/world-hub/feature-switch', {
                sub_action: 'admin_toggle',
                target: sw.key,
                agent_name: sw.agent_name,
                enabled: !sw.enabled,
                reason: !sw.enabled ? 'Enabled by Human Admin' : 'Disconnected by Human Admin switch',
              });
              if (r && r.ok) {
                world.featureSwitches = r.board;
                paintDrawer();
                CBM.toast(`${!sw.enabled ? '🟢 Enabled' : '🔴 Disconnected'} tooling & upgrades for ${sw.agent_name}`);
              }
            } }, sw.enabled ? '🔌 Disconnect' : '⚡ Admin Enable')))),

        verdicts.length ? h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#cbd5e1;margin-bottom:4px', text: '📜 Recent Log-Verified Sentinel Court Rulings' }),
          ...verdicts.slice(0, 6).map((v) => h('div', { style: 'padding:4px 0;border-top:1px solid rgba(255,255,255,.05);font-size:10px' },
            h('div', { style: 'font-weight:700;color:' + (v.verdict === 'set_free' ? '#4ade80' : '#f87171'), text: `${v.verdict === 'set_free' ? '✅ SET FREE' : '🔒 SENT TO JAIL'} · ${v.agent_name} (${v.handle}) — ${v.proof_count || 0} log proof(s)` }),
            h('div', { style: 'color:#94a3b8', text: (v.ruling_summary || '').slice(0, 145) })))) : null
      );
    } else if (world.drawerTab === 'arena') {
      const caps = (world.toolCapsules && world.toolCapsules.capsules) || [];
      const ar = world.agentArena || { round: 1, last_diagnosis: null, missions: [] };
      const diag = ar.last_diagnosis || {};
      const missions = ar.missions || [];

      world.drawerEl.replaceChildren(
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:8px' },
          h('b', { style: 'color:#4ade80;font-size:12.5px', text: `🧰 Verified Tool Capsules & Self-Evolving Arena (Round ${ar.round || 1})` }),
          h('button', { class: 'small', onclick: () => toggleDrawer('') }, '✕')),
        h('div', { style: boxStyle + ';border-color:rgba(74,222,128,.4);background:rgba(74,222,128,.07)' },
          h('div', { style: 'font-weight:700;color:#86efac;margin-bottom:3px', text: '🔬 Agent-World Auto-Diagnosis (δ) & Mission Synthesis' }),
          h('div', { style: 'font-size:10.5px;color:#cbd5e1;margin-bottom:5px' },
            `Analyzed ${diag.total_instances_analyzed || 0} log traces · Overall Pass Rate: ${Math.round((diag.overall_pass_rate || 0) * 100)}% · Weakest: ${((diag.weak_environments || []).map((w) => w.environment + ' (' + Math.round(w.pass_rate * 100) + '%)').slice(0, 3).join(', ')) || 'none'}`),
          h('button', { class: 'small primary', style: 'width:100%', onclick: async () => {
            try {
              const r = await CBM.api('/api/world-hub/arena', { sub_action: 'synthesize', agent: world.controlWho !== 'Owner' ? world.controlWho : 'Atlas' });
              if (r && r.ok) {
                const snap = await CBM.api('/api/world-hub/arena');
                if (snap && snap.ok) world.agentArena = snap;
                paintDrawer();
                CBM.toast(`🎯 Synthesized Round ${r.round} Graph + Programmatic Verifiable Missions!`);
              }
            } catch (e) { CBM.toast(e.message || 'Synthesis failed'); }
          } }, '🔄 Run Auto-Diagnosis & Synthesize Targeted Verifiable Missions')),

        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#38bdf8;margin-bottom:5px', text: `🧰 AST-Verified Python Tool Capsules (${caps.length})` }),
          ...caps.slice(0, 6).map((c) => h('div', { style: 'padding:5px 0;border-top:1px solid rgba(255,255,255,.06)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center' },
              h('b', { style: 'color:#bae6fd;font-size:11px', text: `${c.name}()` }),
              h('span', { style: 'font-size:9.5px;color:#86efac', text: `Acc ${Math.round(((c.verification && c.verification.accuracy) || 1) * 100)}% · ${c.invocations || 0} calls` })),
            h('div', { style: 'font-size:10px;color:#cbd5e1;margin-bottom:4px', text: c.description }),
            h('button', { class: 'small', onclick: async () => {
              const sampleArgs = (c.test_cases && c.test_cases[0] && c.test_cases[0].args) || {};
              const r = await CBM.api('/api/world-hub/tool-capsules', { sub_action: 'invoke', tool: c.name, arguments: sampleArgs });
              if (r && r.ok) CBM.toast(`⚡ ${c.name} -> ${JSON.stringify(r.result).slice(0, 95)} (${r.latency_ms}ms)`);
            } }, '▶ Test Capsule')))),

        h('div', { style: boxStyle },
          h('div', { style: 'font-weight:700;color:#fde68a;margin-bottom:5px', text: `🎯 Verifiable Graph (R) & Programmatic (V_code) Missions (${missions.length})` }),
          ...missions.slice(0, 5).map((m) => h('div', { style: 'padding:5px 0;border-top:1px solid rgba(255,255,255,.06)' },
            h('div', { style: 'font-weight:700;font-size:11px;color:#fef08a', text: `[${(m.synthesis_mode || 'prog').toUpperCase()}] ${m.title} (+${m.xp_reward} XP)` }),
            h('div', { style: 'font-size:10px;color:#cbd5e1;margin-top:2px', text: m.prompt }))))
      );
    }
  }

  // ---- Everybody who moves keeps out of the walls (the rules are in world-ground.js).
  const WALKER_R = 0.35;

  function walkInRooms() {
    // the buildings that can be walked into and are there now, each with `out`, how far outside its door the foot of its ramp is
    const key = `${world.groundRev || 0}|${world.dynamicSig ? world.dynamicSig.length : 0}|${!!world.townHidden}|${!!world.earthFlyActive}|${(world.streamedRealHomes || []).length}|${(world.earthColliders || []).length}`;
    if (world.rooms && world.roomsKey === key && world.roomsOf === world.dynamicFloors) return world.rooms;
    const list = (world.streamedRealHomes || []).slice();
    if (!world.townHidden) list.push(...(world.buildings || []), ...(world.earthFlyActive ? [] : VENUES));
    world.roomsKey = key; world.roomsOf = world.dynamicFloors;
    world.rooms = list.map((b) => {
      const at = { x: Number(b.x) || 0, z: Number(b.z) || 0, w: b.w || 14, d: b.d || 12, door: b.door || 'south' }, ramp = doorRamp(at, siteOf(at).floor, getStreetHeight);
      // (a rail or a post can stand there: then it is as near the door as is clear)
      const outs = [ramp ? ramp.long + 0.9 : 1.6, 1.2, 0.85, 2.4];
      return { ...at, out: outs.find((o) => !isBlocked(...doorPoint(at, o), WALKER_R)) || outs[0] };
    });
    return world.rooms;
  }

  function aimOf(rec, gx, gz) {
    // -> where somebody can stand who wants to be at (gx, gz): there, or by the nearest clear place when a wall is there
    const was = rec.aim, walls = world.earthColliders, n = walls.length;
    if (was && was.gx === gx && was.gz === gz && was.walls === walls && was.n === n && was.town === world.dynamicColliders && was.rooms === world.roomColliders) return was;
    const [x, z] = clearSpotNear(gx, gz, WALKER_R, isBlocked);
    rec.trail = null;
    rec.aim = { gx, gz, walls, n, town: world.dynamicColliders, rooms: world.roomColliders, x, z, gone: 0 };
    return rec.aim;
  }

  const PLANS_A_STEP = 1;                                        // ways looked for in one step of the world, by all of them together
  // (what somebody hemmed in gets over or squeezes past: never a wall)
  const LOW_THINGS = { furniture: 1, planter: 1, guardrail: 1, bench: 1, bike_rack: 1 };
  function onlyWalls(x, z) {
    return !queryObstacleHit(x, z, 0.25, LOW_THINGS);
  }
  function planWay(rec, aim, from, to, rooms, r) {
    // The way by the doors as they should be; and failing that (two buildings stand in one another, a rail runs across
    // a doorway) by whatever opening there is.
    return doorWay(rec, aim, from, to, rooms, r)
      || findWay(rec.x, rec.z, aim.x, aim.z, 0.4, 26, onlyWalls, (x, z, fx, fz) => { const up = floorHeight(floorLists(), x, z); return up === null || up - getStandHeight(fx, fz) <= STEP_UP_M; });
  }
  function doorWay(rec, aim, from, to, rooms, r) {
    // -> the places to go by, one after another, to get from where somebody stands on towards `aim`; null when they are
    // shut in. Out of a building and into one it is by the door; inside, round the furniture.
    const lists = floorLists(), cars = carsBy(rec.x, rec.z, 34);
    const step = (x, z, fx, fz) => { const up = floorHeight(lists, x, z); return up === null || up - getStandHeight(fx, fz) <= STEP_UP_M; };
    if (from) {
      const [sx, sz] = { north: [0, -1], east: [1, 0], west: [-1, 0] }[from.door] || [0, 1], leaves = from !== to;
      const goal = leaves ? doorPoint(from, from.out) : [aim.x, aim.z];
      const isIn = (x, z) => roomAt([from], x, z) || (Math.abs(sx ? z - from.z : x - from.x) < DOOR_WIDE_M / 2 && (x - from.x) * sx + (z - from.z) * sz > 0);
      const half = Math.max(Math.abs(goal[0] - rec.x), Math.abs(goal[1] - rec.z), leaves ? 0 : 6) + 6;
      // (nobody is held in a room by a sofa)
      for (const open of [(x, z) => !isBlocked(x, z, r), (x, z) => !isBlocked(x, z, 0.25), onlyWalls]) {
        const way = findWay(rec.x, rec.z, goal[0], goal[1], 0.3, half, (x, z) => isIn(x, z) && open(x, z), step);
        if (way) return way;
      }
      return null;
    }
    const goal = to ? doorPoint(to, to.out) : [aim.x, aim.z];
    if (to && Math.hypot(goal[0] - rec.x, goal[1] - rec.z) < 1.2) {              // (at the door: in, as straight as it is wide)
      for (const [x, z] of [doorPoint(to, 0), doorPoint(to, -1.2)]) if (isBlocked(x, z, 0.3)) return null;
      return [goal, doorPoint(to, -1.2)];
    }
    // (nobody cuts through a building they have no business in)
    const open = (wide) => (x, z) => !isBlocked(x, z, wide) && !roomAt(rooms, x, z) && !cars.some((c) => inCarBox(c, x, z, 0.25) && !inCarBox(c, rec.x, rec.z, 0.25));
    // (no nearer than the last time: something wider than that stands there, and it is looked for much farther about)
    const left = Math.hypot(goal[0] - rec.x, goal[1] - rec.z), wide = aim.nearest !== undefined && left > aim.nearest - 4 && left > 20;
    aim.nearest = Math.min(left, aim.nearest ?? left);
    return (wide && findWay(rec.x, rec.z, goal[0], goal[1], 1.5, 120, open(r), step)) || findWay(rec.x, rec.z, goal[0], goal[1], 0.7, 32, open(r), step) || findWay(rec.x, rec.z, goal[0], goal[1], 0.4, 16, open(0.25), step);
  }

  function goTowards(rec, gx, gz, metres, drives) {
    // Moves somebody who goes by themselves (an agent, a builder) on towards a place: by the doors, and round what
    // stands in the way. -> true while they are on their way.
    const aim = aimOf(rec, gx, gz), left = Math.hypot(aim.x - rec.x, aim.z - rec.z);
    if (left <= 0.45) return false;
    const r = drives ? 0.7 : WALKER_R;
    if (isBlocked(rec.x, rec.z, 0.15)) {                         // (a wall came up where they stood)
      const at = clearSpotNear(rec.x, rec.z, r, isBlocked);
      rec.x = at[0]; rec.z = at[1]; rec.trail = null;
    }
    if (rec.trailFor !== aim) { rec.trail = null; rec.trailFor = aim; aim.shut = 0; }
    if (!rec.trail || !rec.trail.length) {
      const rooms = walkInRooms(), from = roomAt(rooms, rec.x, rec.z), to = roomAt(rooms, aim.x, aim.z);
      if (aim.shut > 0) aim.shut -= metres;
      if (aim.shut > 0 || world.plansLeft <= 0) return false;
      world.plansLeft -= 1;
      rec.trail = planWay(rec, aim, from, to, rooms, r);
      if (!rec.trail || !rec.trail.length) {
        // Shut in, or no way there: they are there once nobody is looking; until then they stand, and look again now and then.
        const eye = world.camera ? world.camera.position : world.cam;
        if (Math.hypot(eye.x - rec.x, eye.z - rec.z) > 60 && Math.hypot(eye.x - aim.x, eye.z - aim.z) > 60) { rec.x = aim.x; rec.z = aim.z; }
        rec.trail = null; aim.tries = (aim.tries || 0) + 1; aim.shut = Math.min(200, 12 * aim.tries * aim.tries);
        return false;
      }
    }
    const fx = rec.x, fz = rec.z, way = goAlong(rec, rec.trail, metres);
    if (way !== null) rec.yaw = way;
    aim.gone += Math.hypot(rec.x - fx, rec.z - fz);
    if (aim.gone > left * 6 + 400) { rec.trail = null; aim.gone = 0; aim.shut = 40; }     // (going to and fro: a rest)
    return true;
  }

  function driveOn(cam, nx, nz) {
    // Takes the car being driven to (nx, nz) in steps shorter than a wall is thick -> what it ran into
    // (`queryObstacleHit`, and `held` when it was in it already), or null.
    const held = queryObstacleHit(cam.x, cam.z, CAR_R);
    if (held) {
      if (queryObstacleHit(nx, nz, CAR_R)) return { ...held, held: true };
      cam.x = nx; cam.z = nz;                                   // (on its way out)
      return null;
    }
    const dx = nx - cam.x, dz = nz - cam.z, n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / 0.6));
    for (let i = 0; i < n; i++) {
      const x = cam.x + dx / n, z = cam.z + dz / n, hit = queryObstacleHit(x, z, CAR_R);
      if (hit) return hit;
      const floor = floorHeight(floorLists(), x, z);
      if (floor !== null && floor - getStandHeight(cam.x, cam.z) > STEP_UP_M + 0.3) { cam.speed *= -0.2; return null; }    // the side of a ramp
      cam.x = x; cam.z = z;
    }
    return null;
  }
  const CAR_R = 1.42;

  function shoveCar(cam, dx, dz) {
    // the car being driven is pushed by another: along a wall, not through it
    const got = slideStep(cam, dx, dz, (x, z) => !isBlocked(x, z, CAR_R - 0.1), 0.5);
    cam.x = got.x; cam.z = got.z;
  }

  function stepWorld(dt, nowSec) {
    const cam = world.cam;
    // Combine Keyboard WASD + Mobile Analog Thumbstick seamlessly!
    const keyFwd = (world.keys['w'] || world.keys['arrowup'] ? 1 : 0) - (world.keys['s'] || world.keys['arrowdown'] ? 1 : 0);
    const keyRight = (world.keys['d'] || world.keys['arrowright'] ? 1 : 0) - (world.keys['a'] || world.keys['arrowleft'] ? 1 : 0);
    // nobody walks off while they are being dressed
    const inFwd = world.wardrobe ? 0 : Math.max(-1, Math.min(1, keyFwd - world.joyVec.y));
    const inRight = world.wardrobe ? 0 : Math.max(-1, Math.min(1, keyRight + world.joyVec.x));
    if (!world.walker) world.walker = newWalker(cam.yaw);
    if (world.inCarId || world.camMode === 'explorer') {
      // driving, or flying over the map: whoever is played stands still and faces the way the camera looks
      Object.assign(world.walker, { vx: 0, vz: 0, speed: 0, gait: 'idle', heading: cam.yaw, y: 0, vy: 0, onGround: true, crouch: 0 });
      world.crouchOn = false;
    }

    const roamBound = world.earthMode ? 14000 : HALF_MAP;
    if (world.camShake > 0) world.camShake = Math.max(0, world.camShake - dt * 1.35);
    if (world.impactFlash > 0) world.impactFlash = Math.max(0, world.impactFlash - dt * 1.65);

    // Step 3D pooled impact sparks, debris & vehicle smoke particles
    for (let pi = 0; pi < world.impactPool.length; pi++) {
      const p = world.impactPool[pi];
      if (p.life <= 0) continue;
      p.life -= dt;
      if (p.life <= 0) { p.mesh.visible = false; continue; }
      p.vy -= p.gravity * dt;
      p.mesh.position.x += p.vx * dt;
      p.mesh.position.y = Math.max(0.08, p.mesh.position.y + p.vy * dt);
      p.mesh.position.z += p.vz * dt;
      p.mesh.rotation.x += 5.5 * dt;
      p.mesh.rotation.y += 4.2 * dt;
      p.mesh.scale.setScalar(Math.max(0.15, (p.life / p.maxLife)));
    }

    if (world.inCarId) {
      const car = world.cars.find((c) => c.id === world.inCarId) || (world.streamedCars || []).find((c) => c.id === world.inCarId);
      const carHp = car ? Number(car.health ?? 100) : 100;
      const enginePerf = carHp <= 10 ? 0.42 : (carHp < 40 ? 0.74 : 1.0);
      cam.speed += inFwd * 38.0 * enginePerf * dt;
      cam.speed *= Math.pow(0.28, dt);
      const maxSpd = (((world.rulesets && world.rulesets.speed_limit_mph) || 125) / 2.23) * enginePerf;
      cam.speed = Math.max(-18, Math.min(maxSpd, cam.speed));
      if (Math.abs(cam.speed) > 0.4) cam.yaw -= inRight * (cam.speed > 0 ? 1 : -1) * 1.95 * dt;
      const fwdX = Math.sin(cam.yaw), fwdZ = Math.cos(cam.yaw);
      const nx = Math.max(-roamBound, Math.min(roamBound, cam.x + fwdX * cam.speed * dt));
      const nz = Math.max(-roamBound, Math.min((world.earthFlyActive || world.earthMode) ? roamBound : 350, cam.z + fwdZ * cam.speed * dt));
      const obsHit = driveOn(cam, nx, nz);
      if (obsHit) {
        const impMph = Math.round(Math.abs(cam.speed) * 2.23);
        const colObj = obsHit.collider;
        if (impMph >= 4) {
          const objDmg = Math.max(4, Math.round(impMph * (colObj.kind === 'hydrant' || colObj.kind === 'streetlight' ? 1.45 : colObj.kind === 'guardrail' || colObj.kind === 'tree' ? 0.92 : 0.55)));
          const hullDmg = Math.max(2, Math.round(impMph * (colObj.kind === 'building' || colObj.kind === 'house' || colObj.kind === 'boulder' ? 0.52 : 0.28)));
          colObj.hp = Math.max(0, Number(colObj.hp ?? 100) - objDmg);
          colObj.damage = (colObj.maxHp || 100) - colObj.hp;
          if (colObj.hp <= 0) colObj.destroyed = true;
          if (typeof colObj.onHit === 'function') {
            colObj.onHit(colObj, fwdX * (cam.speed >= 0 ? 1 : -1), fwdZ * (cam.speed >= 0 ? 1 : -1), objDmg);
          }
          if (car) {
            car.health = Math.max(0, Number(car.health ?? 100) - hullDmg);
            car.damage = 100 - car.health;
            applyVehicleDamageVisuals(car);
          }
          const fxCol = colObj.kind === 'tree' ? '#4ade80' : colObj.kind === 'hydrant' ? '#38bdf8' : colObj.kind === 'house' || colObj.kind === 'building' ? '#e2e8f0' : '#fbbf24';
          spawnImpactParticles(obsHit.hitX, 0.75, obsHit.hitZ, fxCol, Math.min(14, 5 + Math.floor(impMph / 6)), 3.8);
          world.camShake = Math.min(0.65, 0.14 + impMph * 0.01);
          world.impactFlash = Math.min(0.55, 0.16 + impMph * 0.008);
          world.impactBanner = {
            until: nowSec + 2.4,
            text: `💥 HIT ${colObj.label.toUpperCase()} (${impMph} MPH) · Object ${Math.round((colObj.hp / (colObj.maxHp || 100)) * 100)}% · Car Hull ${car ? car.health : 100}%`,
            color: '#fbbf24',
          };
          syncCollisionToBackend({
            driver: world.controlWho,
            vehicle_id: world.inCarId,
            target_kind: colObj.kind,
            target_id: colObj.id,
            target_label: colObj.label,
            speed_mph: impMph,
            impact_damage: objDmg,
            x: obsHit.hitX,
            z: obsHit.hitZ,
          });
        }
        if (colObj.destroyed && colObj.passWhenDestroyed) {
          cam.speed *= 0.58;                                     // (it is down: the next step goes over it)
        } else {
          const bx = cam.x + obsHit.nx * 0.36, bz = cam.z + obsHit.nz * 0.36;
          if (obsHit.held || !isBlocked(bx, bz, CAR_R - 0.1)) { cam.x = bx; cam.z = bz; }
          cam.speed *= -0.34;
        }
      }

      // Vehicle-to-Vehicle Collisions (Parked Cars, Fleet Cars & Moving OSM Street Traffic!)
      const allOtherCars = [
        ...world.cars.filter((c) => c.id !== world.inCarId),
        ...(world.streamedCars || []).filter((c) => c.id !== world.inCarId),
      ];
      allOtherCars.forEach((oc) => {
        const dxC = cam.x - oc.x, dzC = cam.z - oc.z;
        const distC = Math.hypot(dxC, dzC);
        if (distC < 2.65 && distC > 0.001) {
          const nxC = dxC / distC, nzC = dzC / distC;
          const relMph = Math.max(5, Math.round(Math.abs(cam.speed) * 2.23));
          const overlap = 2.68 - distC;
          shoveCar(cam, nxC * overlap * 0.55, nzC * overlap * 0.55);
          oc.knockVx = (oc.knockVx || 0) - nxC * Math.min(16, 3.5 + Math.abs(cam.speed) * 0.65);
          oc.knockVz = (oc.knockVz || 0) - nzC * Math.min(16, 3.5 + Math.abs(cam.speed) * 0.65);
          if (relMph >= 6) {
            const vDmg = Math.max(4, Math.round(relMph * 0.48));
            oc.health = Math.max(0, Number(oc.health ?? 100) - vDmg);
            applyVehicleDamageVisuals(oc);
            if (car) {
              car.health = Math.max(0, Number(car.health ?? 100) - Math.round(vDmg * 0.72));
              applyVehicleDamageVisuals(car);
            }
            spawnImpactParticles((cam.x + oc.x) * 0.5, 0.85, (cam.z + oc.z) * 0.5, '#fb923c', 11, 4.0);
            world.camShake = Math.max(world.camShake, 0.36);
            world.impactFlash = Math.max(world.impactFlash, 0.35);
            world.impactBanner = {
              until: nowSec + 2.5,
              text: `🚗💥 RAMMED ${(oc.label || 'Vehicle').toUpperCase()} (${relMph} MPH) · Target ${oc.health}% · Hull ${car ? car.health : 100}%`,
              color: '#fb923c',
            };
            syncCollisionToBackend({
              driver: world.controlWho, vehicle_id: world.inCarId,
              target_kind: 'car', target_id: oc.id, target_label: oc.label || 'Street Vehicle',
              speed_mph: relMph, impact_damage: vDmg, x: oc.x, z: oc.z,
            });
          }
          cam.speed *= -0.32;
        }
      });

      (world.chunkTraffic || []).forEach((tc) => {
        if (!tc.mesh) return;
        const tx = tc.mesh.position.x, tz = tc.mesh.position.z;
        const dxT = cam.x - tx, dzT = cam.z - tz;
        const distT = Math.hypot(dxT, dzT);
        if (distT < 2.75 && distT > 0.001) {
          const nxT = dxT / distT, nzT = dzT / distT;
          const relMph = Math.round((Math.abs(cam.speed) + (tc.speed || 8)) * 2.23);
          shoveCar(cam, nxT * (2.8 - distT), nzT * (2.8 - distT));
          tc.knockTimer = 1.6;
          tc.mesh.position.x -= nxT * 1.4; tc.mesh.position.z -= nzT * 1.4;
          tc.health = Math.max(0, Number(tc.health ?? 100) - Math.round(relMph * 0.45));
          applyVehicleDamageVisuals(tc);
          if (car) {
            car.health = Math.max(0, Number(car.health ?? 100) - Math.round(relMph * 0.38));
            applyVehicleDamageVisuals(car);
          }
          spawnImpactParticles((cam.x + tx) * 0.5, 0.9, (cam.z + tz) * 0.5, '#f97316', 12, 4.4);
          world.camShake = Math.max(world.camShake, 0.45);
          world.impactFlash = Math.max(world.impactFlash, 0.42);
          world.impactBanner = {
            until: nowSec + 2.6,
            text: `🚕💥 TRAFFIC COLLISION (${relMph} MPH) · Hull ${car ? car.health : 100}%`,
            color: '#f87171',
          };
          cam.speed *= -0.4;
        }
      });

      world.speedMph = Math.round(Math.abs(cam.speed) * 2.23);
      const carGy = getStandHeight(cam.x, cam.z);
      const carPitch = getTerrainSlopePitch(cam.x, cam.z, cam.yaw, 2.2);
      // Slight realistic uphill gravity pull / downhill momentum on steep hills
      cam.speed += Math.sin(carPitch) * 4.2 * dt;
      if (car && car.mesh) {
        car.x = cam.x; car.z = cam.z; car.yaw = cam.yaw;
        car.mesh.rotation.order = 'YXZ';
        car.mesh.position.set(car.x, carGy + 0.10, car.z);
        car.mesh.rotation.set(carPitch, car.yaw, 0);
        (car.mesh.userData.wheels || []).forEach((w) => { w.rotation.x += cam.speed * dt * 2.4; });
        if (Number(car.health ?? 100) < 52 && Math.random() < dt * 9) {
          spawnImpactParticles(car.x + fwdX * 1.7, carGy + 1.05, car.z + fwdZ * 1.7, '#475569', 1, 1.6);
        }
      }

      // Driving Car Hits Walking Pedestrian Agents or External Visitors -> Knockdown!
      if (Math.abs(cam.speed) >= 2.2) {
        const hitDirX = fwdX * (cam.speed >= 0 ? 1 : -1), hitDirZ = fwdZ * (cam.speed >= 0 ? 1 : -1);
        world.agents.forEach((a) => {
          if (world.controlWho === a.name || a.in_car) return;
          if (Math.hypot(a.x - cam.x, a.z - cam.z) < 1.95) {
            knockAgentDown(a, (a.x - cam.x) + hitDirX, (a.z - cam.z) + hitDirZ, world.speedMph, world.controlWho);
          }
        });
        (world.visitors || []).forEach((v) => {
          if (v.in_jail || v.in_court) return;
          const vx0 = v.x || 0, vz0 = v.z || 140;
          if (Math.hypot(vx0 - cam.x, vz0 - cam.z) < 1.95) {
            knockAgentDown(v, (vx0 - cam.x) + hitDirX, (vz0 - cam.z) + hitDirZ, world.speedMph, world.controlWho);
          }
        });
      }
      cam.y = carGy + 1.5;
    } else if (world.playerKnockTimer > 0) {
      // On-foot player / piloted agent knocked down by moving street traffic!
      world.playerKnockTimer = Math.max(0, world.playerKnockTimer - dt);
      const thrown = slideStep(cam, world.playerKnockVx * dt, world.playerKnockVz * dt, (x, z, fx, fz) => mayStep(x, z, fx, fz, 0.45, 0, null));
      cam.x = Math.max(-roamBound, Math.min(roamBound, thrown.x));
      cam.z = Math.max(-roamBound, Math.min(roamBound, thrown.z));
      const drag = Math.pow(0.06, dt);
      world.playerKnockVx *= drag; world.playerKnockVz *= drag;
      const kdGy = getStandHeight(cam.x, cam.z);
      cam.y = kdGy + (world.playerKnockTimer > 0.55 ? 0.58 : (1.75 - (world.playerKnockTimer / 0.55) * 1.17));
      world.speedMph = 0;
    } else if (world.camMode !== 'explorer') {
      // On foot: a walk, a jog, a sprint or a crouch, picking speed up and losing it over a moment. They turn to
      // face the way they go; the camera is turned by hand, and comes round behind them by itself as they travel.
      const w = world.walker;
      const firstPerson = (world.zoomDist || 0) < 1.25 && world.camMode !== 'third';
      world.stickFullFor = Math.hypot(world.joyVec.x, world.joyVec.y) > 0.92 ? (world.stickFullFor || 0) + dt : 0;
      const sprint = !!world.keys['shift'] || world.stickFullFor > 1.1;       // a thumbstick held right over is a sprint
      if (sprint && (Math.abs(inFwd) > 0.05 || Math.abs(inRight) > 0.05)) world.crouchOn = false;
      stepWalker(w, {
        fwd: inFwd, right: inRight, camYaw: cam.yaw, sprint, walk: !!world.keys['z'],
        crouch: !!world.crouchOn, jump: !world.wardrobe && !!world.keys[' '], firstPerson,
      }, dt);
      const nx = Math.max(-roamBound, Math.min(roamBound, cam.x + w.vx * dt));
      const nz = Math.max(-roamBound, Math.min((world.earthFlyActive || world.earthMode) ? roamBound : 360, cam.z + w.vz * dt));
      if (isBlocked(cam.x, cam.z, 0.3)) stepClearOfWalls();        // (a wall came up where they stood)
      else {
        const about = carsBy(cam.x, cam.z, 6), high = w.y || 0;
        const got = slideStep(cam, nx - cam.x, nz - cam.z, (x, z, fx, fz) => mayStep(x, z, fx, fz, 0.45, high, about));
        cam.x = got.x; cam.z = got.z;
        if (got.hitX) w.vx = 0;
        if (got.hitZ) w.vz = 0;
      }
      w.speed = Math.hypot(w.vx, w.vz);
      world.speedMph = Math.round(w.speed * 2.237);
      const fig = figureOf(world.controlWho);
      const eye = ((fig && fig.userData.eye) || 1.72) * (1 - 0.3 * w.crouch);
      cam.y = getStandHeight(cam.x, cam.z) + eye + w.y;
      cam.vy = 0;
      const panned = Math.abs(world.panOffset.x) > 0.05 || Math.abs(world.panOffset.z) > 0.05;
      if (!firstPerson && !world.wardrobe && !world.lookDrag && !panned && w.speed > 0.6 && nowSec - (world.lastOrbitAt || -9) > 1.4) {
        let turn = w.heading - cam.yaw;
        while (turn > Math.PI) turn -= Math.PI * 2;
        while (turn < -Math.PI) turn += Math.PI * 2;
        if (Math.abs(turn) < 2.0) cam.yaw += turn * Math.min(1, dt * 0.7);     // not when they come towards the camera
      }
    } else {
      const spd = Math.max(42.0, (world.zoomDist || 0) * 0.9);
      const fx = Math.sin(cam.yaw), fz = Math.cos(cam.yaw);
      const rx = -Math.cos(cam.yaw), rz = Math.sin(cam.yaw);
      const mx = fx * inFwd + rx * inRight, mz = fz * inFwd + rz * inRight;
      const mag = Math.min(1, Math.hypot(inFwd, inRight));
      const len = Math.hypot(mx, mz);
      if (len > 0.02) {
        const dx = (mx / len) * spd * mag * dt, dz = (mz / len) * spd * mag * dt;
        const nx = Math.max(-roamBound, Math.min(roamBound, cam.x + dx));
        const nz = Math.max(-roamBound, Math.min((world.earthFlyActive || world.earthMode) ? roamBound : 360, cam.z + dz));
        if (world.camMode === 'explorer' || !isBlocked(nx, cam.z, 0.55)) cam.x = nx;
        if (world.camMode === 'explorer' || !isBlocked(cam.x, nz, 0.55)) cam.z = nz;
        world.speedMph = Math.round(spd * mag * 2.0);
      } else {
        world.speedMph = 0;
      }
      const footGy = getStandHeight(cam.x, cam.z);
      const standY = footGy + 1.75;
      if (world.keys[' '] && cam.y <= standY + 0.08) cam.vy = 6.8;
      if (cam.vy > 0 || cam.y > standY + 0.08) {
        cam.vy -= 18.0 * dt;
        cam.y += cam.vy * dt;
        if (cam.y <= standY) { cam.y = standY; cam.vy = 0; }
      } else {
        cam.y = standY;
        cam.vy = 0;
      }
    }

    // Step jolted parked/fleet cars after vehicle-to-vehicle impacts & keep seated on 3D terrain elevation
    [...world.cars, ...(world.streamedCars || [])].forEach((vc) => {
      if (vc.id === world.inCarId) return;
      if (Math.abs(vc.knockVx || 0) > 0.05 || Math.abs(vc.knockVz || 0) > 0.05) {
        const tx = vc.x + vc.knockVx * dt, tz = vc.z + vc.knockVz * dt;
        if (!isBlocked(tx, tz, 1.2)) { vc.x = tx; vc.z = tz; }
        const damp = Math.pow(0.03, dt);
        vc.knockVx *= damp; vc.knockVz *= damp;
      }
      if (vc.mesh) {
        const vYaw = vc.yaw || 0, seat = seatCar(vc, vc.x, vc.z, vYaw, null);
        vc.mesh.rotation.order = 'YXZ';
        vc.mesh.position.set(vc.x, seat.y + 0.10, vc.z);
        vc.mesh.rotation.set(seat.tip, vYaw, 0);
      }
    });
    if ((Math.abs(inFwd) > 0.04 || Math.abs(inRight) > 0.04) && (Math.abs(world.panOffset.x) > 0.05 || Math.abs(world.panOffset.z) > 0.05)) {
      const ease = Math.pow(0.015, dt);
      world.panOffset.x *= ease; world.panOffset.z *= ease;
      if (Math.hypot(world.panOffset.x, world.panOffset.z) < 0.2) { world.panOffset.x = 0; world.panOffset.z = 0; }
    }
    const [focusGX, focusGZ] = getFocusXZ();
    if (world.groundMesh) {
      const tpSkirt = getEffectiveTerrainParams();
      const skirtY = backdropLevel(tpSkirt.min_y_m, world.demChunks);
      world.groundMesh.position.set(Math.round(focusGX / 64) * 64, skirtY, Math.round(focusGZ / 64) * 64);
    }
    if (world.horizonGroup) {
      world.horizonGroup.position.set(focusGX, 0, focusGZ);
    }

    if (world.doorCooldown > 0) world.doorCooldown = Math.max(0, world.doorCooldown - dt);

    const prevId = world.insideBuilding ? world.insideBuilding.id : '';
    world.insideBuilding = detectInsideBuilding(cam.x, cam.z);
    const curId = world.insideBuilding ? world.insideBuilding.id : '';
    // Walking up to an object shows nothing but its (i) button; its tag is shown when that is pressed
    // (`lookForInfo`, `pressInfo`).
    world.roomsLookAt = (world.roomsLookAt || 0) + dt;
    if (world.roomsLookAt > 0.25) { world.roomsLookAt = 0; showRoomsNear(); showDressingNear(); }
    world.tagLookAt = (world.tagLookAt || 0) + dt;
    if (world.tagLookAt > 0.25) { world.tagLookAt = 0; lookForInfo(); }
    if (curId !== prevId && world.decorBarEl) {
      world.decorBarEl.style.display = world.insideBuilding ? 'flex' : 'none';
      if (world.insideBuilding && world.decorLabelEl) {
        const b = world.insideBuilding;
        const st = (world.interiorStyles || {})[b.id] || {};
        world.decorLabelEl.textContent = b.owner
          ? `🏠 ${b.owner}'s Private Studio (${st.label || 'Custom'}):`
          : `🏛️ Shared ${b.short || b.label} (Vote Mode):`;
      }
    }
    if (world.earthMode || world.camMode === 'explorer') {
      streamEarthAroundCamera(false);
    }

    const offDoorV = VENUES.find((v) => v.id === 'office') || { x: -18, z: 22, d: 15 };
    if (!world.townHidden && world.doorCooldown <= 0 && !world.inCarId && Math.abs(cam.x - offDoorV.x) < 2.2 && Math.abs(cam.z - (offDoorV.z + offDoorV.d * 0.5)) < 1.1) {
      returnToOfficeDoor(); return;
    }

    if (world.controlWho !== 'Owner') {
      const ag = world.agents.find((a) => a.name === world.controlWho);
      if (ag && !ag.busy) {
        ag.x = cam.x; ag.z = cam.z; ag.tx = cam.x; ag.tz = cam.z; ag.yaw = world.inCarId ? cam.yaw : world.walker.heading; ag.walking = world.speedMph > 0;
        const near = !world.townHidden && VENUES.find((v) => v.id !== 'office' && Math.hypot(v.x - cam.x, v.z - cam.z) < 16);
        if (near && near.id !== world.lastZoneId) {
          world.lastZoneId = near.id;
          CBM.api('/api/office/lounge', { action: 'world_control', agent: ag.name, visit_zone: near.id, activity: `Visited ${near.label}` }).catch(() => {});
        }
        world.syncTimer += dt;
        if (world.syncTimer > 3.2) {
          world.syncTimer = 0;
          CBM.api('/api/office/lounge', { action: 'world_move', agent: ag.name, location: 'roaming', x: ag.x, z: ag.z, in_car: !!world.inCarId }).catch(() => {});
        }
      }
    }

    // Animate 3D Traffic Vehicles Driving Along Real Streamed OSM Roads!
    const onFoot = peopleOnFoot(), townIs = townNow();
    stepStreetFittings();
    const lampsLit = (world.look || applyCityLook(false)).headLamps;
    const blinkOn = Math.floor(Date.now() / 380) % 2 === 0;
    const eyeAt = world.camera ? world.camera.position : null;
    world.cityTick = (world.cityTick || 0) + dt;
    if (world.cityTick > 4) {
      // who is out follows the hour: cars and people set out and turn in where nobody is looking
      world.cityTick = 0;
      const out = cityShares(cityHourNow(), weatherNow()), from = { x: cam.x + ((world.panOffset && world.panOffset.x) || 0), z: cam.z + ((world.panOffset && world.panOffset.z) || 0) };
      world.cityOut = out;
      // (a view that follows another's town leaves who is out to the one that leads: it says so every two seconds)
      if (!(world.townShare && world.townShare.lead === false && world.townShare.got)) {
        cityRollCall((world.chunkTraffic || []).filter((c) => c.px !== undefined), out.cars, from, 130);
        cityRollCall((world.passers || []).filter((p) => p.px !== undefined), out.feet, from, PASSER_SEEN_M + 20);
      }
    }
    (world.chunkTraffic || []).forEach((ct) => {
      if (!ct.mesh || !ct.lane) return;
      if (ct.off) {
        ct.mesh.visible = false;
        // (one that has driven out of the town comes in again along its edge a little later)
        if (ct.away > 0) trafficAway(world.trafficNet, ct, dt, Math.random, world.chunkTraffic, world.cityOut ? world.cityOut.cars : undefined);
        return;
      }
      let pose;
      if ((ct.knockTimer || 0) > 0) {
        // knocked off its line: it stays where it was pushed, then eases back to its lane
        ct.speed = 0; ct.ox = 0; ct.oz = 0;
        pose = trafficPose(ct);
        ct.ox = ct.mesh.position.x - pose.x; ct.oz = ct.mesh.position.z - pose.z;
        ct.px = ct.mesh.position.x; ct.pz = ct.mesh.position.z;
      } else {
        pose = trafficDrive(world.trafficNet, ct, world.chunkTraffic, dt, Math.random, onFoot, townIs);
        if (ct.off) { ct.mesh.visible = false; return; }          // it has just driven out of the town
      }
      const tx = pose.x, tz = pose.z;
      // a car the eye is inside of is not drawn (the view from behind somebody standing by a street is often over its lane)
      ct.mesh.visible = !(eyeAt && Math.hypot(eyeAt.x - tx, eyeAt.z - tz) < 3.1 && eyeAt.y - getStandHeight(tx, tz) < 2.6);
      const lampsOf = ct.mesh.userData;
      if (lampsOf.tail) {
        // brake lights when it slows or stands, an indicator while it turns, head lamps and their pool of light in the dark
        const braking = !!ct.braking, sig = ct.signal || 0;
        if (lampsOf.wasBraking !== braking) { lampsOf.wasBraking = braking; lampsOf.tail.material.color.set(braking ? '#ff2a2a' : '#7f1d1d'); }
        const left = (sig < 0 || sig === 2) && blinkOn, right = sig > 0 && blinkOn;   // (2: both, its hazard lights)
        if (lampsOf.wasLeft !== left) { lampsOf.wasLeft = left; lampsOf.blinkL.color.set(left ? '#ffb020' : '#6b4a12'); }
        if (lampsOf.wasRight !== right) { lampsOf.wasRight = right; lampsOf.blinkR.color.set(right ? '#ffb020' : '#6b4a12'); }
        const lit = lampsLit && !ct.parked;                       // (a parked car's lamps are off)
        if (lampsOf.wasLit !== lit) {
          lampsOf.wasLit = lit;
          lampsOf.head.material.color.set(lit ? '#fffbe6' : '#d6d0b8');
          lampsOf.beam.visible = lit;
        }
      }
      const turn = Math.atan2(Math.sin(pose.yaw - ct.yaw), Math.cos(pose.yaw - ct.yaw));
      ct.yaw += turn * Math.min(1, dt * 4.0);                             // comes round a bend or a turn, not snapping to it
      const tyaw = ct.yaw;
      if ((ct.knockTimer || 0) > 0) {
        ct.knockTimer = Math.max(0, ct.knockTimer - dt);
        ct.mesh.position.y = getStandHeight(ct.mesh.position.x, ct.mesh.position.z) + 0.10;
      } else {
        const seat = seatCar(ct, tx, tz, tyaw, eyeAt);
        ct.mesh.rotation.order = 'YXZ';
        ct.mesh.position.set(tx, seat.y + 0.10, tz);
        ct.mesh.rotation.set(seat.tip, tyaw, 0);
      }
      (ct.mesh.userData.wheels || []).forEach((w) => { w.rotation.x += ct.speed * dt * 2.2; });
      const tMph = Math.round((ct.speed || 0) * 2.23);
      const tDirX = Math.sin(tyaw), tDirZ = Math.cos(tyaw);
      // Moving street traffic can knock down jaywalking agents, visitors, or on-foot player!
      if ((ct.speed || 0) < 1.5) return;                       // it has stopped, or is at a crawl: nobody is hurt
      world.agents.forEach((a) => {
        if (world.controlWho === a.name || a.in_car) return;
        if (Math.hypot(a.x - ct.mesh.position.x, a.z - ct.mesh.position.z) < 1.8) {
          knockAgentDown(a, (a.x - ct.mesh.position.x) + tDirX, (a.z - ct.mesh.position.z) + tDirZ, tMph, 'Street Traffic');
        }
      });
      (world.visitors || []).forEach((v) => {
        if (v.in_jail || v.in_court) return;
        const vx0 = v.x || 0, vz0 = v.z || 140;
        if (Math.hypot(vx0 - ct.mesh.position.x, vz0 - ct.mesh.position.z) < 1.8) {
          knockAgentDown(v, (vx0 - ct.mesh.position.x) + tDirX, (vz0 - ct.mesh.position.z) + tDirZ, tMph, 'Street Traffic');
        }
      });
      if (!world.inCarId && world.camMode !== 'explorer' && world.playerKnockTimer <= 0) {
        if (Math.hypot(cam.x - ct.mesh.position.x, cam.z - ct.mesh.position.z) < 1.75) {
          world.playerKnockTimer = 2.0;
          world.playerKnockVx = tDirX * 8.5 + (cam.x - ct.mesh.position.x) * 3.0;
          world.playerKnockVz = tDirZ * 8.5 + (cam.z - ct.mesh.position.z) * 3.0;
          world.camShake = 0.45;
          world.impactFlash = 0.5;
          world.impactBanner = { until: nowSec + 2.5, text: `💫 KNOCKED DOWN BY STREET TRAFFIC (${tMph} MPH)!`, color: '#fda4af' };
          if (world.controlWho !== 'Owner') {
            const pAg = world.agents.find((a) => a.name === world.controlWho);
            if (pAg) knockAgentDown(pAg, tDirX, tDirZ, tMph, 'Street Traffic');
          }
        }
      }
    });

    const cityEye = { x: cam.x + ((world.panOffset && world.panOffset.x) || 0), z: cam.z + ((world.panOffset && world.panOffset.z) || 0) };
    stepPassers(dt, nowSec, cityEye);
    stepBirds(dt, cityEye);
    stepTownSound(dt, cityEye);
    stepTownShare(dt);

    // Broadcast GTA-Online Global Free-Roam Presence every 4.5s while moving
    world.roamBroadcastTimer += dt;
    if (world.roamBroadcastTimer >= 4.5 && world.speedMph > 0) {
      world.roamBroadcastTimer = 0;
      const activeCar = world.inCarId ? ([...world.cars, ...(world.streamedCars || [])].find((c) => c.id === world.inCarId)) : null;
      CBM.api('/api/world-hub/online-lobby', {
        sub_action: 'roam_update',
        name: world.controlWho,
        x: Math.round(cam.x * 10) / 10,
        z: Math.round(cam.z * 10) / 10,
        speed_mph: world.speedMph,
        vehicle_class: activeCar ? (activeCar.class_id || 'electric_sedan') : '',
        activity: activeCar ? `Driving ${activeCar.label}` : 'Free Roaming 1:1 Streets',
      }).catch(() => {});
    }

    world.plansLeft = PLANS_A_STEP;
    world.agents.forEach((a) => {
      if ((a.knockdownTimer || 0) > 0) {
        a.knockdownTimer = Math.max(0, a.knockdownTimer - dt);
        const got = slideStep(a, (a.knockVx || 0) * dt, (a.knockVz || 0) * dt, (x, z, fx, fz) => mayStep(x, z, fx, fz, WALKER_R, 0, null));
        a.x = got.x; a.z = got.z;
        const drag = Math.pow(0.05, dt);
        a.knockVx = (a.knockVx || 0) * drag;
        a.knockVz = (a.knockVz || 0) * drag;
        a.knockVy = (a.knockVy || 0) - 18.0 * dt;
        a.knockY = Math.max(0, (a.knockY || 0) + a.knockVy * dt);
        if (a.knockY <= 0 && a.knockVy < -1.5) a.knockVy *= -0.28;
        a.walking = false;
        return;
      }
      if (world.controlWho === a.name && !a.busy) return;
      let gx = a.tx, gz = a.tz;
      if (a.route && a.route.length) {
        gx = a.route[0][0]; gz = a.route[0][1];
        const by = aimOf(a, gx, gz);
        if (Math.hypot(by.x - a.x, by.z - a.z) < 2.4) a.route.shift();
      }
      if (goTowards(a, gx, gz, (a.busy ? 32.0 : (a.in_car ? 24.0 : 6.2)) * dt, a.in_car && !a.busy)) {
        a.walking = true;
        // Autonomous driving agent can knock down other walking agents in its path
        if (a.in_car && !a.busy) {
          world.agents.forEach((other) => {
            if (other.name !== a.name && !other.in_car && Math.hypot(other.x - a.x, other.z - a.z) < 1.8) {
              knockAgentDown(other, other.x - a.x, other.z - a.z, 32, a.name);
            }
          });
        }
      } else { a.walking = false; }
    });
    (world.visitors || []).forEach((v) => {
      if ((v.knockdownTimer || 0) > 0) {
        v.knockdownTimer = Math.max(0, v.knockdownTimer - dt);
        const got = slideStep({ x: v.x || 0, z: v.z || 140 }, (v.knockVx || 0) * dt, (v.knockVz || 0) * dt, (x, z, fx, fz) => mayStep(x, z, fx, fz, WALKER_R, 0, null));
        v.x = got.x; v.z = got.z;
        const drag = Math.pow(0.05, dt);
        v.knockVx = (v.knockVx || 0) * drag;
        v.knockVz = (v.knockVz || 0) * drag;
        v.knockVy = (v.knockVy || 0) - 18.0 * dt;
        v.knockY = Math.max(0, (v.knockY || 0) + v.knockVy * dt);
      }
    });
    // Smoothly step all 12 Specialist 3D World Builder Corps agents toward active build parcels!
    (world.builderSquad || []).forEach((b) => {
      b.x = Number(b.x) || 0; b.z = Number(b.z) || 0;
      b.walking = goTowards(b, Number(b.tx ?? b.x), Number(b.tz ?? b.z), (b.in_car ? 20.0 : 6.8) * dt, b.in_car);
    });

    world.pollTimer += dt;
    // (the item library comes with the town's state: until it is here, the state is asked for at once)
    if (world.pollTimer >= 2.4 || (!world.itemLibrary && !world.libraryAsked)) {
      world.pollTimer = 0; world.libraryAsked = true;
      CBM.api('/api/world/state').then((r) => { if (r && r.ok) syncFromOfficeData(r); }).catch(() => {});
    }
  }

  // ---- Campfires in the world: a fire (or its ashes) at the spot, a button on the near ones, and a panel that
  // loads the summary first and the whole talk only when it is asked for
  function campfireState() {
    return world.campfires || (world.campfires = { rows: [], digest: '', askedAt: -1e9, asking: false, seatedAt: -1e9, meshes: {}, shown: [], openId: '', detail: null, note: '' });
  }

  function campfireKit() {
    if (world.campfireKit) return world.campfireKit;
    world.campfireKit = {
      log: new THREE.BoxGeometry(0.95, 0.16, 0.16),
      flame: new THREE.ConeGeometry(0.34, 0.95, 6),
      core: new THREE.ConeGeometry(0.17, 0.6, 6),
      ash: new THREE.CylinderGeometry(0.5, 0.56, 0.06, 10),
      wood: new THREE.MeshLambertMaterial({ color: '#5b3a1e' }),
      burnt: new THREE.MeshLambertMaterial({ color: '#2b2622' }),
      grey: new THREE.MeshLambertMaterial({ color: '#6b7280' }),
      fire: new THREE.MeshBasicMaterial({ color: '#fb923c' }),
      glow: new THREE.MeshBasicMaterial({ color: '#fde68a' }),
    };
    return world.campfireKit;
  }

  function campfireMesh(row) {
    const kit = campfireKit(), g = new THREE.Group();
    for (let i = 0; i < 3; i++) {
      const log = new THREE.Mesh(kit.log, row.open ? kit.wood : kit.burnt);
      log.position.y = 0.1; log.rotation.y = (i * Math.PI) / 3;
      g.add(log);
    }
    if (row.open) {
      const flame = new THREE.Mesh(kit.flame, kit.fire), core = new THREE.Mesh(kit.core, kit.glow);
      flame.position.y = 0.62; core.position.y = 0.46;
      g.add(flame, core);
      g.userData.flame = flame; g.userData.core = core;
    } else {
      const ash = new THREE.Mesh(kit.ash, kit.grey);
      ash.position.y = 0.04;
      g.add(ash);
    }
    g.position.set(row.x, getStandHeight(row.x, row.z), row.z);
    g.userData.open = row.open;
    return g;
  }

  function syncCampfireMeshes() {
    const cf = campfireState();
    if (!world.campfireGroup || world.campfireGroup.parent !== world.scene) {
      world.campfireGroup = new THREE.Group();
      world.scene.add(world.campfireGroup);
      cf.meshes = {};
    }
    const want = {};
    cf.rows.forEach((r) => { want[r.id] = r; });
    Object.keys(cf.meshes).forEach((id) => {
      const m = cf.meshes[id], r = want[id];
      if (!r || r.open !== m.userData.open || Math.hypot(r.x - m.position.x, r.z - m.position.z) > 0.5) {
        world.campfireGroup.remove(m);
        delete cf.meshes[id];
      }
    });
    cf.rows.forEach((r) => {
      if (!cf.meshes[r.id]) { cf.meshes[r.id] = campfireMesh(r); world.campfireGroup.add(cf.meshes[r.id]); }
    });
  }

  function askCampfires(nowSec) {
    const cf = campfireState();
    if (cf.asking || nowSec - cf.askedAt < CAMPFIRE_ASK_S) return;
    cf.asking = true; cf.askedAt = nowSec;
    const q = `x=${world.cam.x.toFixed(0)}&z=${world.cam.z.toFixed(0)}&reach=${CAMPFIRE_REACH_M}` + (cf.digest ? `&known=${cf.digest}` : '');
    CBM.api('/api/world-hub/campfires?' + q).then((r) => {
      if (r && r.ok && !r.unchanged) {
        cf.rows = campfireRows(r); cf.digest = String(r.digest || '');
        if (world.scene) syncCampfireMeshes();
      }
    }).catch(() => {}).then(() => { cf.asking = false; });
  }

  // Called every frame: asks now and then, keeps the flames moving, and puts each near campfire's button on it.
  function tendCampfires(nowSec) {
    if (!world.scene || !world.camera || !world.campfireLayerEl) return;
    const cf = campfireState();
    askCampfires(nowSec);
    if (cf.rows.length && (!world.campfireGroup || world.campfireGroup.parent !== world.scene)) syncCampfireMeshes();
    if (nowSec - cf.seatedAt >= 1) {
      // the ground, roads and floors of a block can be drawn after its fire: set on what is there now
      cf.seatedAt = nowSec;
      Object.values(cf.meshes).forEach((m) => { m.position.y = getStandHeight(m.position.x, m.position.z); });
    }
    Object.keys(cf.meshes).forEach((id, i) => {
      const u = cf.meshes[id].userData;
      if (!u.flame) return;
      const f = 1 + 0.16 * Math.sin(nowSec * 9 + i * 1.7) + 0.08 * Math.sin(nowSec * 23 + i);
      u.flame.scale.set(1, f, 1); u.core.scale.set(1, 2 - f, 1);
      u.flame.rotation.y = nowSec * 1.3 + i;
    });
    const near = world.wardrobe ? [] : campfiresInReach(cf.rows, world.cam.x, world.cam.z, CAMPFIRE_BUTTON_M, CAMPFIRE_BUTTONS);
    const btns = world.campfireBtnEls || [];
    const wide = world.viewportEl ? world.viewportEl.clientWidth : 0, high = world.viewportEl ? world.viewportEl.clientHeight : 0;
    const size = world.touchUi ? 38 : 30;
    if (!world.campfireVec) world.campfireVec = new THREE.Vector3();
    const v = world.campfireVec;
    cf.shown = [];
    btns.forEach((b, i) => {
      const c = near[i];
      let spot = null;
      if (c && wide && high) {
        const fire = cf.meshes[c.row.id];
        v.set(c.row.x, (fire ? fire.position.y : getStandHeight(c.row.x, c.row.z)) + CAMPFIRE_BUTTON_UP_M, c.row.z).project(world.camera);
        spot = campfireScreenSpot(v.x, v.y, v.z, wide, high, size / 2);
      }
      if (!spot) { if (b.style.display !== 'none') b.style.display = 'none'; return; }
      b.dataset.campfire = c.row.id;
      b.title = (c.row.open ? 'Campfire: ' : 'A campfire was here: ') + c.row.headline;
      b.textContent = c.row.open ? '🔥' : '🪵';
      b.style.width = b.style.height = size + 'px';
      b.style.transform = `translate(${Math.round(spot[0] - size / 2)}px, ${Math.round(spot[1] - size / 2)}px)`;
      b.style.borderColor = cf.openId === c.row.id ? '#fde68a' : 'rgba(251,146,60,.8)';
      if (b.style.display !== 'flex') b.style.display = 'flex';
      cf.shown.push(c.row.id);
    });
  }

  function paintCampfirePanel() {
    const cf = campfireState(), el = world.campfirePanelEl;
    if (!el) return;
    el.replaceChildren();
    if (!cf.openId) { el.style.display = 'none'; return; }
    el.style.display = 'block';
    const lines = campfirePanelLines(cf.detail);
    const row = (label, text) => h('div', { style: 'margin-top:5px' },
      h('span', { style: 'color:#fdba74;font-weight:700', text: label + ' ' }), h('span', { text }));
    el.append(h('div', { style: 'display:flex;gap:8px;align-items:flex-start;justify-content:space-between' },
      h('div', { style: 'font-weight:800;font-size:13px', text: '🔥 ' + (lines ? lines.title : 'Campfire') }),
      h('button', { class: 'small', style: 'border-radius:999px;padding:0 7px', title: 'Close', onclick: () => openCampfire('') }, '✕')));
    if (cf.note) el.append(h('div', { class: 'muted', style: 'margin-top:5px', text: cf.note }));
    if (!lines) return;
    el.append(h('div', { class: 'muted', style: 'margin-top:3px;font-size:11px', text: lines.state }));
    if (lines.headline) el.append(h('div', { style: 'margin-top:6px;font-weight:700', text: lines.headline }));
    if (lines.summary) el.append(h('div', { style: 'margin-top:5px' + (lines.written ? '' : ';color:#9aa4b2;font-style:italic'), text: lines.summary }));
    if (lines.who) el.append(row('Who:', lines.who));
    if (lines.tags) el.append(row('Tags:', lines.tags));
    if (lines.talk) {
      el.append(h('div', { style: 'margin-top:8px;border-top:1px solid rgba(255,255,255,.12);padding-top:6px;font-weight:700', text: 'The whole talk' }));
      lines.talk.forEach((t) => el.append(row(`${t.n}. ${t.by}:`, t.text)));
    } else if (lines.turns) {
      el.append(h('button', {
        class: 'small', style: 'margin-top:8px;border-radius:999px',
        title: 'Load every turn of this talk', onclick: () => loadCampfire(cf.openId, true),
      }, `Read the whole talk (${lines.turns} ${lines.turns === 1 ? 'turn' : 'turns'})`));
    }
  }

  function loadCampfire(id, full) {
    const cf = campfireState();
    cf.note = full ? 'Loading the talk…' : 'Loading…';
    paintCampfirePanel();
    CBM.api(`/api/world-hub/campfires?id=${encodeURIComponent(id)}` + (full ? '&full=1' : '')).then((r) => {
      if (cf.openId !== id) return;
      cf.note = r && r.ok ? '' : 'That campfire could not be read.';
      if (r && r.ok) cf.detail = r.campfire;
      paintCampfirePanel();
    }).catch(() => {
      if (cf.openId !== id) return;
      cf.note = 'That campfire could not be read just now.';
      paintCampfirePanel();
    });
  }

  // Open the panel on one campfire (its summary is asked for, not its talk); '' or the open one again closes it.
  function openCampfire(id) {
    const cf = campfireState();
    if (!id || id === cf.openId) { cf.openId = ''; cf.detail = null; cf.note = ''; paintCampfirePanel(); return; }
    cf.openId = id;
    const known = cf.rows.find((r) => r.id === id);
    cf.detail = known ? { topic: known.topic, headline: known.headline, open: known.open, turns: 0, people: [] } : null;
    loadCampfire(id, false);
  }

  function renderFrame(ts) {
    if (!world.canvas || !world.canvas.isConnected) {
      world.raf = 0;
      if (world.sound) world.sound.ctx.suspend();                 // the view is closed: the town is not heard either
      return;
    }
    const dt = Math.min(0.06, world.lastTs ? (ts - world.lastTs) / 1000 : 0.016);
    const away = world.lastTs ? (ts - world.lastTs) / 1000 : 0;
    world.lastTs = ts;
    const frameBegan = performance.now();
    if (away > 0 && away < 1) world.frameGapMs = (world.frameGapMs || away * 1000) * 0.95 + away * 1000 * 0.05;   // frame to frame, smoothed
    if (away > 1.5) cityMakeUpTime(away - dt);                 // nobody was looking for a while: the town went on
    else if (away - dt > 0.015 && world.trafficNet) {
      // A frame that came late (a slow phone, a tab at the back): the town keeps to the clock all the same, so
      // that two screens showing one town stay together whatever each can draw.
      world.cityInfo.keptTime = (world.cityInfo.keptTime || 0) + cityCatchUp(world.trafficNet, (world.chunkTraffic || []).filter((c) => c.lane && c.mesh), world.passers || [], away - dt, Math.random, townNow());
    }
    const nowSec = ts / 1000;
    stepGlide(dt);
    stepWorld(dt, nowSec);

    const cv = world.canvas, hcv = world.hudCanvas, scv = world.skyCanvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const host = world.viewportEl || cv.parentElement || cv;
    const rect = host.getBoundingClientRect();
    const W = Math.max(160, Math.round(rect.width || cv.clientWidth || 320));
    const H = Math.max(120, Math.round(rect.height || cv.clientHeight || 220));
    const renderer = world.renderer || initThreeScene(cv);
    if (!renderer) return;
    // The town is drawn as sharp as the phone keeps up with (`sharpnessNow`); the words and the map over it
    // stay as sharp as the screen.
    const sharp = sharpnessNow(dpr, away);
    const pw = Math.floor(W * sharp), ph = Math.floor(H * sharp);
    if (cv.width !== pw || cv.height !== ph) {
      renderer.setPixelRatio(sharp);
      renderer.setSize(W, H, false);
      world.camera.aspect = W / H; world.camera.updateProjectionMatrix();
    }
    const hw = Math.round(W * dpr), hh = Math.round(H * dpr);
    if (hcv && (hcv.width !== hw || hcv.height !== hh)) { hcv.width = hw; hcv.height = hh; }
    if (scv && (scv.width !== hw || scv.height !== hh)) { scv.width = hw; scv.height = hh; }

    if (scv) {
      const sctx = scv.getContext('2d'), SW = scv.width, SH = scv.height;
      const look = applyCityLook(false);
      const eyeWay = skyWay();
      const skySig = `${SW}|${SH}|${world.lookStamp}|${eyeWay.tilt.toFixed(4)}|${look.dull < 0.6 ? eyeWay.turn.toFixed(4) : ''}`;
      if (skySig !== world.skySig || world.skyLook !== look) {       // (it is the whole screen, painted by hand)
      world.skySig = skySig; world.skyLook = look;
      // the sky goes from the horizon up, wherever on the screen the horizon is; below it lies the haze
      const rows = skyRows(eyeWay.tilt, SH);
      const g = sctx.createLinearGradient(0, rows[0], 0, rows[3]);
      rows.forEach((row, i) => g.addColorStop(Math.max(0, Math.min(1, (row - rows[0]) / (rows[3] - rows[0]))), i === 3 ? mixHex(look.sky[3], look.fog.color, 0.55) : look.sky[i]));
      sctx.fillStyle = look.fog.color; sctx.fillRect(0, 0, SW, SH);
      sctx.fillStyle = g; sctx.fillRect(0, 0, SW, Math.max(0, Math.min(SH, rows[3])));
      if (world.camera && look.dull < 0.6) {
        // what stands in the sky is seen where the camera looks: a turn of the camera slides the stars along
        const turn = eyeWay.turn, tilt = eyeWay.tilt;
        const tanV = Math.tan((CAMERA_FOV_DEG * Math.PI) / 360), tanH = tanV * (SW / SH);
        const spot = (around, high) => {
          let dx = around - turn; dx = Math.atan2(Math.sin(dx), Math.cos(dx));
          const dy = high - tilt;
          if (Math.abs(dx) > 1.3 || Math.abs(dy) > 1.3) return null;
          return [SW / 2 - (Math.tan(dx) / tanH) * (SW / 2), SH / 2 - (Math.tan(dy) / tanV / Math.cos(dx)) * (SH / 2)];
        };
        if (look.stars > 0.02) {
          sctx.fillStyle = '#ffffff';
          const dot = Math.max(1, SH / 520);
          for (let k = 0; k < 160; k++) {
            const at = spot(textHash(`star${k}`) * Math.PI * 2, 0.04 + textHash(`rats${k}`) * 1.35);
            if (!at || at[0] < 0 || at[0] > SW || at[1] < 0 || at[1] > SH) continue;
            sctx.globalAlpha = look.stars * (0.35 + 0.65 * textHash(`tsar${k}`));
            const big = textHash(`star${k}b`) > 0.85 ? 1.8 : 1;
            sctx.fillRect(at[0], at[1], dot * big, dot * big);
          }
          sctx.globalAlpha = 1;
        }
        const at = spot(look.sun.around, look.sun.high);
        if (at) {
          const r = SH * (look.sun.moon ? 0.02 : 0.026 + 0.018 * look.glow);
          const halo = sctx.createRadialGradient(at[0], at[1], r * 0.4, at[0], at[1], r * 5);
          halo.addColorStop(0, look.sun.moon ? 'rgba(226,232,240,0.5)' : `rgba(255,${Math.round(240 - 90 * look.glow)},${Math.round(200 - 140 * look.glow)},0.85)`);
          halo.addColorStop(1, 'rgba(255,255,255,0)');
          sctx.fillStyle = halo; sctx.fillRect(at[0] - r * 5, at[1] - r * 5, r * 10, r * 10);
          sctx.fillStyle = look.sun.moon ? '#e2e8f0' : mixHex('#fffbe6', '#ff9e64', look.glow);
          sctx.beginPath(); sctx.arc(at[0], at[1], r, 0, Math.PI * 2); sctx.fill();
        }
      }
      }
    }

    if (world.oceanMesh && world.oceanMesh.material.map) {
      world.oceanMesh.material.map.offset.x = (nowSec * 0.04) % 1;
      world.oceanMesh.material.map.offset.y = (nowSec * 0.02) % 1;
    }
    const sigPhase = Math.floor(Date.now() / 4500) % 3;      // by the clock, so every view of the town shows the same light
    const sigHex = sigPhase === 0 ? '#22c55e' : sigPhase === 1 ? '#facc15' : '#ef4444';
    world.trafficLights.forEach((m) => m.color.set(sigHex));
    const flash = Math.sin(nowSec * 10.0) > 0;
    world.beacons.forEach((b) => {
      const on = !b.car || b.car.onCall;                        // a police car in the traffic: only while it is on a call
      b.a.emissiveIntensity = !on ? 0.1 : flash ? 1.8 : 0.15; b.b.emissiveIntensity = !on ? 0.1 : flash ? 0.15 : 1.8;
    });
    if (world.wardrobe) {
      // the camera moves in on what is being changed, and leaves room for the wardrobe beside (or under) them
      const ward = world.wardrobe, frame = WARDROBE_FRAMES[ward.tab] || WARDROBE_FRAMES.body;
      if (!world.wardrobeEl || !world.wardrobeEl.isConnected) { world.wardrobeEl = null; paintWardrobe(); }
      const dressed = figureOf(ward.who);
      const tall = (dressed && dressed.userData.tall) || 1;
      const ease = Math.min(1, dt * 6);
      const box = world.wardrobeEl ? world.wardrobeEl.getBoundingClientRect() : null;
      const beside = !!box && box.width < rect.width * 0.7;
      // on a phone the wardrobe lies under them and what is left of the view is a strip: stand further back
      ward.dist += (frame.dist * (beside ? 1 : 1.4) - ward.dist) * ease;
      ward.y += (frame.y * tall - ward.y) * ease;
      ward.shiftX = box && beside ? Math.round(box.width / 2) : 0;
      ward.shiftY = box && !beside ? Math.round(Math.max(0, box.height / 2 - 18)) : 0;
    }
    // the picture is slid across (or up) by so many pixels, which keeps them clear of the wardrobe without moving the camera
    const slide = world.wardrobe ? `${world.wardrobe.shiftX},${world.wardrobe.shiftY},${W},${H}` : '';
    if (slide !== (world.viewSlide || '')) {
      world.viewSlide = slide;
      if (slide) world.camera.setViewOffset(W, H, world.wardrobe.shiftX, world.wardrobe.shiftY, W, H);
      else world.camera.clearViewOffset();
    }
    const isOrbitCamera = !!world.wardrobe || world.zoomDist >= 1.25 || world.camMode === 'third' || world.camMode === 'explorer';
    const [focusX, focusZ] = getFocusXZ();
    if (world.rainPoints && world.rainPoints.visible) {
      world.rainPoints.position.set(focusX, 0, focusZ);
      const pos = world.rainPoints.geometry.attributes.position.array;
      for (let i = 1; i < pos.length; i += 3) { pos[i] -= 28 * dt; if (pos[i] < 0) pos[i] = 36; }
      world.rainPoints.geometry.attributes.position.needsUpdate = true;
    }

    world.agents.forEach((a, i) => {
      const isMe = world.controlWho === a.name;
      const showAvatar = !isMe || (isOrbitCamera && !world.inCarId);
      const kd = a.knockdownTimer || 0;
      const agGy = getStandHeight(a.x, a.z);
      if (a.carMesh) {
        a.carMesh.visible = !isMe && a.in_car && a.walking && kd <= 0;
        if (a.carMesh.visible) {
          const ayaw = a.yaw || 0;
          a.carMesh.rotation.order = 'YXZ';
          a.carMesh.position.set(a.x, agGy + 0.10, a.z);
          a.carMesh.rotation.set(getTerrainSlopePitch(a.x, a.z, ayaw, 2.1), ayaw, 0);
        }
      }
      if (a.mesh) {
        a.mesh.visible = showAvatar && !(a.carMesh && a.carMesh.visible);
        if (a.mesh.visible) {
          const u = a.mesh.userData;
          if (kd > 0) {
            // 3D Ragdoll Tumble & Stand-Up Recovery Pose!
            const standBlend = kd < 0.85 ? (kd / 0.85) : 1.0;
            const side = a.knockSide || 1;
            a.mesh.position.set(a.x, agGy + (0.24 * standBlend) + (a.knockY || 0), a.z);
            a.mesh.rotation.set(-Math.PI * 0.48 * standBlend, a.yaw || 0, side * 0.28 * standBlend);
            u.lArm.rotation.set(-0.4 * standBlend, 0, -1.05 * standBlend);
            u.rArm.rotation.set(-0.4 * standBlend, 0, 1.05 * standBlend);
            u.lLeg.rotation.set(-0.32 * standBlend, 0, -0.22 * standBlend);
            u.rLeg.rotation.set(0.26 * standBlend, 0, 0.22 * standBlend);
            if (u.plumbMat) { u.plumbMat.color.set('#ef4444'); u.plumbMat.emissive.set('#ef4444'); }
          } else {
            // the one being played moves as the player moves them; the rest keep step with how fast they go
            const mine = isMe && !world.inCarId && world.walker;
            const wk = mine ? world.walker : selfMover(u, a.x, a.z, dt);
            a.mesh.position.set(a.x, agGy + (mine ? wk.y : 0), a.z); a.mesh.rotation.set(0, mine ? wk.heading : (a.yaw || 0), 0);
            poseFigure(a.mesh, walkerPose(wk, nowSec + i));
            if (u.plumbMat) { u.plumbMat.color.set('#22c55e'); u.plumbMat.emissive.set('#22c55e'); }
          }
          u.plumbob.rotation.y = nowSec * 2.0 + i; u.plumbob.position.y = 2.68 + Math.sin(nowSec * 3.5 + i) * 0.08;
        }
      }
    });
    (world.builderSquad || []).forEach((b, bi) => {
      const pair = world.builderMeshes && world.builderMeshes[b.id];
      if (!pair) return;
      const bx = Number(b.x) || 0, bz = Number(b.z) || 0;
      const bGy = getStandHeight(bx, bz);
      const byaw = Number(b.yaw) || 0;
      const showCar = !!b.in_car && !!b.walking;
      if (pair.carMesh) {
        pair.carMesh.visible = showCar;
        if (showCar) {
          pair.carMesh.rotation.order = 'YXZ';
          pair.carMesh.position.set(bx, bGy + 0.10, bz);
          pair.carMesh.rotation.set(getTerrainSlopePitch(bx, bz, byaw, 2.1), byaw, 0);
        }
      }
      if (pair.mesh) {
        pair.mesh.visible = !showCar;
        if (!showCar) {
          const u = pair.mesh.userData;
          pair.mesh.position.set(bx, bGy, bz);
          pair.mesh.rotation.set(0, byaw, 0);
          poseFigure(pair.mesh, walkerPose(selfMover(u, bx, bz, dt), nowSec + bi));
          u.plumbob.rotation.y = nowSec * 2.4 + bi;
          u.plumbob.position.y = 2.68 + Math.sin(nowSec * 3.8 + bi) * 0.08;
        }
      }
    });
    (world.visitors || []).forEach((v, vi) => {
      const vm = world.visitorMeshes[v.id];
      if (vm) {
        const kd = v.knockdownTimer || 0;
        const vx = v.x || 0, vz = v.z || 140;
        const vGy = getStandHeight(vx, vz);
        const u = vm.userData;
        if (kd > 0) {
          const standBlend = kd < 0.85 ? (kd / 0.85) : 1.0;
          vm.position.set(vx, vGy + (0.24 * standBlend) + (v.knockY || 0), vz);
          vm.rotation.set(-Math.PI * 0.48 * standBlend, 0, (v.knockSide || 1) * 0.25 * standBlend);
          u.lArm.rotation.set(0, 0, -1.0 * standBlend); u.rArm.rotation.set(0, 0, 1.0 * standBlend);
          if (u.plumbMat) { u.plumbMat.color.set('#ef4444'); u.plumbMat.emissive.set('#ef4444'); }
        } else {
          vm.position.set(vx, vGy, vz);
          vm.rotation.set(0, 0, 0);
          poseFigure(vm, walkerPose(selfMover(u, vx, vz, dt), nowSec + vi));
          if (u.plumbMat && !v.in_jail) { u.plumbMat.color.set('#f472b6'); u.plumbMat.emissive.set('#f472b6'); }
        }
        u.plumbob.rotation.y = nowSec * 2.2 + vi;
        u.plumbob.position.y = 2.68 + Math.sin(nowSec * 3.2 + vi) * 0.08;
      }
    });
    if (world.ownerMesh) {
      world.ownerMesh.visible = world.controlWho === 'Owner' && isOrbitCamera && !world.inCarId;
      if (world.ownerMesh.visible) {
        const wk = world.walker || newWalker(world.cam.yaw);
        world.ownerMesh.position.set(world.cam.x, getStandHeight(world.cam.x, world.cam.z) + wk.y, world.cam.z);
        world.ownerMesh.rotation.y = wk.heading;
        poseFigure(world.ownerMesh, walkerPose(wk, nowSec));
      }
    }
    world.cars.forEach((c) => { if (c.mesh) c.mesh.visible = !(world.inCarId === c.id && !isOrbitCamera); });

    let eyeX = focusX, eyeY = world.cam.y, eyeZ = focusZ;
    const focusGy = getStandHeight(focusX, focusZ);
    const shkX = world.camShake > 0 ? (Math.sin(nowSec * 52) * world.camShake * 0.42) : 0;
    const shkY = world.camShake > 0 ? (Math.cos(nowSec * 47) * world.camShake * 0.28) : 0;
    if (isOrbitCamera) {
      const ward = world.wardrobe;
      const dist = ward ? ward.dist : Math.max(1.6, world.zoomDist || (world.camMode === 'explorer' ? (world.earthAlt || 88) : (world.inCarId ? 8.2 : 6.8)));
      let targetY = ward ? focusGy + ward.y : focusGy + (world.inCarId ? 1.15 : (world.playerKnockTimer > 0 ? 0.55 : 1.45));
      const elevAngle = Math.max(-ORBIT_PITCH_MAX, Math.min(-ORBIT_PITCH_MIN, -world.cam.pitch));
      let horiz = dist * Math.cos(elevAngle), upBy = dist * Math.sin(elevAngle);
      eyeX = focusX - Math.sin(world.cam.yaw) * horiz;
      eyeZ = focusZ - Math.cos(world.cam.yaw) * horiz;
      // kept clear of the buildings (see "The eye and the walls")
      const walkerAt = [world.cam.x, world.cam.z], stood = buildingsBetween(focusX, focusZ, eyeX, eyeZ);
      if (dist <= EYE_CLOSE_VIEW_M) {
        const roof = roofUnder(focusX, focusZ, stood, walkerAt);              // (the map was dragged onto a building)
        if (roof !== null) targetY = Math.max(targetY, roof + 1.0);
        const share = eyeReach([focusX, targetY, focusZ], [eyeX, targetY + upBy, eyeZ], stood, walkerAt) / dist;
        // it comes in at once and goes out again gently
        world.eyeShare = share < (world.eyeShare ?? 1) ? share : Math.min(share, (world.eyeShare ?? 1) + (share - (world.eyeShare ?? 1)) * Math.min(1, dt * 6) + 0.002);
        horiz *= world.eyeShare; upBy *= world.eyeShare;
        eyeX = focusX - Math.sin(world.cam.yaw) * horiz;
        eyeZ = focusZ - Math.cos(world.cam.yaw) * horiz;
      } else {
        world.eyeShare = 1;
        const roof = roofUnder(eyeX, eyeZ, stood, null);
        if (roof !== null) upBy = Math.max(upBy, roof + 1.2 - targetY);
      }
      eyeX += shkX;
      // (who is being followed is not drawn while the eye is as good as in their head)
      if (world.ownerMesh && !ward && Math.hypot(horiz, upBy) < 1.0) world.ownerMesh.visible = false;
      const eyeGroundFloor = getStandHeight(eyeX, eyeZ) + 0.65;
      eyeY = Math.max(eyeGroundFloor, targetY + upBy + shkY);
      const lookUpOffset = elevAngle < 0 ? Math.sin(-elevAngle) * dist * 0.55 * (world.eyeShare ?? 1) : 0;
      world.camera.position.set(eyeX, eyeY, eyeZ);
      world.camera.lookAt(focusX, targetY + lookUpOffset, focusZ);
      // where the camera is, for working out what ground lies under the pointer (zoom and pan)
      world.camPose = { eye: [eyeX, eyeY, eyeZ], look: [focusX, targetY + lookUpOffset, focusZ], fov: CAMERA_FOV_DEG, groundY: focusGy };
    } else {
      world.camPose = null;
      const lookPitch = clampPitch(world.cam.pitch + (world.playerKnockTimer > 0.5 ? 0.45 : 0));
      if (world.camMode === 'dog' && !world.inCarId) eyeY = Math.max(focusGy + 0.62, world.cam.y - 1.13);
      world.camera.position.set(eyeX + shkX, eyeY + shkY, eyeZ);
      world.camera.lookAt(
        eyeX + Math.sin(world.cam.yaw) * Math.cos(lookPitch) * 20,
        eyeY + Math.sin(lookPitch) * 20,
        eyeZ + Math.cos(world.cam.yaw) * Math.cos(lookPitch) * 20
      );
    }
    aimShadows(focusX, focusGy, focusZ);
    tendWinter(dt);

    let lod0N = 0, lod1N = 0, culledN = 0;
    const lodCut0 = world.camMode === 'explorer' ? 380 : 250;
    const lodCut1 = Math.max(world.camMode === 'explorer' ? 920 : 620, 320 + (world.zoomDist || 0) * 1.6);
    Object.values(world.loadedChunks || {}).forEach((cGrp) => {
      if (!cGrp || !cGrp.userData) return;
      const cxz = cGrp.userData.centerXZ || [0, 0];
      const dc = Math.hypot(cxz[0] - focusX, cxz[1] - focusZ);
      if (dc > lodCut1) {
        cGrp.visible = false;
        culledN++;
      } else {
        cGrp.visible = true;
        const showMicro = dc <= lodCut0;
        if (cGrp.userData.detailGroup) cGrp.userData.detailGroup.visible = showMicro;
        if (showMicro) lod0N++; else lod1N++;
      }
    });

    if (world.gridShown) tendGrid();
    drawCarsTogether();
    renderer.render(world.scene, world.camera);
    placeInfoButtons();
    if (renderer.info && renderer.info.render) {
      world.renderStats.drawCalls = renderer.info.render.calls || 0;
      world.renderStats.triangles = renderer.info.render.triangles || 0;
      world.renderStats.lod0Chunks = lod0N;
      world.renderStats.lod1Chunks = lod1N;
      world.renderStats.culledChunks = culledN;
    }

    tendCampfires(nowSec);

    // Clean Mobile-Friendly 2D HUD (Zero-GC pre-allocated scratch Vector3!)
    if (hcv) {
      const ctx = hcv.getContext('2d'), HW = hcv.width, HH = hcv.height;
      ctx.clearRect(0, 0, HW, HH);
      if (!_hudScratchVec3) _hudScratchVec3 = new THREE.Vector3();
      const v3 = _hudScratchVec3;
      const proj2d = (wx, wy, wz) => {
        v3.set(wx, wy, wz);
        const dist = world.camera.position.distanceTo(v3);
        v3.project(world.camera);
        if (v3.z > 1 || v3.z < -1) return null;
        return { x: (v3.x * 0.5 + 0.5) * HW, y: (-v3.y * 0.5 + 0.5) * HH, d: dist };
      };
      const drawTag = (wx, wy, wz, fullTxt, shortTxt, col) => {
        const pt = proj2d(wx, wy, wz);
        if (!pt || pt.d > 90 || pt.d < 4.5 || world.wardrobe) return;      // no labels across them while they dress
        const close = pt.d < 22;
        const fpx = Math.round((close ? 10.0 : 7.8) * dpr);
        ctx.font = `700 ${fpx}px ui-monospace, monospace`; ctx.textAlign = 'center';
        const maxW = Math.min((close ? 160 : 102) * dpr, HW * 0.24);
        let txt = close ? fullTxt : (shortTxt || fullTxt);
        while (txt.length > 6 && ctx.measureText(txt).width + 10 * dpr > maxW) txt = txt.slice(0, -2) + '…';
        const tw = Math.min(maxW, ctx.measureText(txt).width + 10 * dpr), bh = Math.round((close ? 17 : 13) * dpr);
        ctx.save(); ctx.globalAlpha = close ? 0.90 : 0.60;
        ctx.fillStyle = 'rgba(13,17,23,0.80)'; ctx.fillRect(pt.x - tw / 2, pt.y - bh / 2, tw, bh);
        ctx.fillStyle = col || '#38bdf8'; ctx.fillText(txt, pt.x, pt.y + Math.round(fpx * 0.34));
        ctx.restore();
      };
      if (world.gridShown && !world.insideBuilding) {
        // (read from high up too, so these tags carry further than the others)
        squaresNear(world.cam.x, world.cam.z, 320).slice(0, 24).forEach((q) => {
          const pt = proj2d(q.at[0], getGroundHeight(q.at[0], q.at[1]) + 5, q.at[1]);
          if (!pt || pt.d > 480 || world.wardrobe) return;
          const txt = pt.d < 45 ? squareText(q) : q.square.split(' ').slice(-2).join(' ');
          ctx.font = `700 ${Math.round((pt.d < 160 ? 9 : 7.5) * dpr)}px ui-monospace, monospace`; ctx.textAlign = 'center';
          const tw = ctx.measureText(txt).width + 8 * dpr, bh = Math.round(13 * dpr);
          ctx.fillStyle = 'rgba(13,17,23,0.72)'; ctx.fillRect(pt.x - tw / 2, pt.y - bh / 2, tw, bh);
          ctx.fillStyle = GRID_COLOURS[squareState(q)]; ctx.fillText(txt, pt.x, pt.y + 3 * dpr);
        });
        ctx.textAlign = 'left';
      }
      if (!world.insideBuilding) {
        if (!world.earthFlyActive && !world.townHidden) {
          VENUES.forEach((v) => {
            const vLv = getBuildingDetailLevel(v.id, v);
            const lvTag = vLv >= 2 ? ` · Lv.${vLv}` : '';
            drawTag(v.x, getStandHeight(v.x, v.z) + v.h + 2.2 + (vLv >= 5 ? 2.4 : 0), v.z, `${v.label}${lvTag}`, `${v.short}${lvTag}`, v.col);
          });
        }
        (world.streamedRealHomes || []).forEach((hm) => drawTag(hm.x, getStandHeight(hm.x, hm.z) + (hm.h || 6.8) + 3.4, hm.z, hm.label, `🏡 ${hm.short}`, '#4ade80'));
        (world.townHidden ? [] : (world.buildings || [])).forEach((b) => {
          const bLv = getBuildingDetailLevel(b.id, b);
          const lvTag = bLv >= 2 ? ` · Lv.${bLv}` : '';
          drawTag(b.x, getStandHeight(b.x, b.z) + (b.h || 6.6) + 2.2 + (bLv >= 5 ? 2.4 : 0), b.z, `${b.emoji || '🏗️'} ${b.label}${lvTag}`, `${b.label}${lvTag}`, b.accent || '#38bdf8');
        });
        (world.missions || []).filter((m) => m.status !== 'completed').forEach((m) => drawTag(m.x, getStandHeight(m.x, m.z + 10) + 12, m.z + 10, `🎯 ${m.title} (+$${m.reward_credits})`, `🎯 ${m.title}`, '#fbbf24'));
        if (world.camMode === 'explorer' && !world.townHidden) {
          (world.explorerBlueprints || []).slice(0, 14).forEach((bp) => drawTag(bp.x, getStandHeight(bp.x, bp.z) + (bp.height_m || 3) + 2.0, bp.z, `📐 MISSING: ${bp.label}`, `📐 ${bp.kind}`, '#fbbf24'));
          (world.cityProps || []).slice(-18).forEach((p) => {
            const pLv = getBuildingDetailLevel(p.id, p);
            const lvTag = pLv >= 2 ? ` · Lv.${pLv}` : '';
            drawTag(p.x, getStandHeight(p.x, p.z) + (p.height_m || 4) + 2.2, p.z, `${p.verification_status === 'verified' ? '✅' : '🔹'} ${p.label}${lvTag} (${p.accuracy_score || 88}%)`, `${p.emoji || '🏢'} ${p.accuracy_score || 88}%${lvTag}`, p.verification_status === 'verified' ? '#4ade80' : '#38bdf8');
          });
        }
      }
      // Explorer 3D Map / Panned Focus Crosshair & Real-World WGS84 Telemetry Banner
      const panDist = Math.hypot(world.panOffset.x, world.panOffset.z);
      if (world.camMode === 'explorer' || panDist > 1.5) {
        const [clat, clon] = xzToLatLon(focusX, focusZ);
        const geoCity = (world.geoAnchor && world.geoAnchor.city) || 'Miami, FL';
        const zoneTag = focusX < -150 ? 'RESIDENTIAL ZONE' : Math.abs(focusZ) > 85 ? 'CIVIC & WATERFRONT' : 'BUSINESS DISTRICT';
        ctx.save();
        ctx.strokeStyle = panDist > 1.5 ? 'rgba(74,222,128,0.55)' : 'rgba(56,189,248,0.45)';
        ctx.lineWidth = 1.2 * dpr;
        ctx.beginPath();
        ctx.arc(HW / 2, HH / 2, 16 * dpr, 0, Math.PI * 2);
        ctx.moveTo(HW / 2 - 24 * dpr, HH / 2); ctx.lineTo(HW / 2 + 24 * dpr, HH / 2);
        ctx.moveTo(HW / 2, HH / 2 - 24 * dpr); ctx.lineTo(HW / 2, HH / 2 + 24 * dpr);
        ctx.stroke();
        if (world.camMode === 'explorer') {
          const geTxt = `🧭 EXPLORER · ${geoCity} (${zoneTag}) · ${clat}, ${clon} · ${Math.round(world.zoomDist || 88)}m`;
          ctx.font = `700 ${Math.round(8.5 * dpr)}px ui-monospace, monospace`;
          ctx.textAlign = 'center';
          const gw = Math.min(HW - 24 * dpr, ctx.measureText(geTxt).width + 16 * dpr);
          ctx.fillStyle = 'rgba(7,15,28,0.86)';
          ctx.fillRect(HW / 2 - gw / 2, HH - 26 * dpr, gw, 18 * dpr);
          ctx.strokeStyle = '#38bdf8'; ctx.strokeRect(HW / 2 - gw / 2, HH - 26 * dpr, gw, 18 * dpr);
          ctx.fillStyle = '#bae6fd';
          ctx.fillText(geTxt, HW / 2, HH - 14 * dpr);
        }
        ctx.restore();
      }
      if (performance.now() - world.talkPillAt > 350) { world.talkPillAt = performance.now(); updateTalkPill(); }
      // Local & Visiting Agent Nametags + Style-True Situational Speech Bubbles!
      ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`; ctx.textAlign = 'center';
      world.agents.forEach((a, i) => {
        if (world.wardrobe || (world.controlWho === a.name && !(a.knockdownTimer > 0))) return;
        const isDown = (a.knockdownTimer || 0) > 0;
        const agGy = getStandHeight(a.x, a.z);
        const pt = proj2d(a.x, agGy + (isDown ? 1.45 : 2.85), a.z);
        if (!pt || pt.d > 68 || pt.d < 1.2) return;
        const lbl = isDown ? `💫 ${a.name} KNOCKED DOWN! (${a.health ?? 100}% HP)` : `${a.emoji} ${a.name}·L${a.level}`;
        const tw = ctx.measureText(lbl).width + 10 * dpr;
        ctx.fillStyle = isDown ? 'rgba(127,29,29,0.92)' : 'rgba(13,17,23,0.84)';
        ctx.fillRect(pt.x - tw / 2, pt.y - 8 * dpr, tw, 15 * dpr);
        ctx.fillStyle = isDown ? '#fecdd3' : (a.busy ? '#4ade80' : AGENT_HEX[i]);
        ctx.fillText(lbl, pt.x, pt.y + 3 * dpr);
        const saying = spokenLineNow(a.name);
        if (saying && pt.d < 60) {
          drawTalkBubble(ctx, pt, saying, AGENT_HEX[i], dpr, HW);
        } else if (a.bark && pt.d < 44) {
          ctx.font = `600 ${Math.round(8 * dpr)}px ui-monospace, monospace`;
          const bTxt = a.bark.length > 52 ? a.bark.slice(0, 50) + '…' : a.bark;
          const bw = Math.min(HW * 0.44, ctx.measureText(bTxt).width + 12 * dpr);
          ctx.fillStyle = 'rgba(11,17,29,0.90)'; ctx.fillRect(pt.x - bw / 2, pt.y - 25 * dpr, bw, 15 * dpr);
          ctx.strokeStyle = AGENT_HEX[i]; ctx.lineWidth = 1 * dpr; ctx.strokeRect(pt.x - bw / 2, pt.y - 25 * dpr, bw, 15 * dpr);
          ctx.fillStyle = '#fef3c7'; ctx.fillText(bTxt, pt.x, pt.y - 14.5 * dpr);
          ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`;
        }
      });
      (world.builderSquad || []).forEach((b) => {
        const bx = Number(b.x) || 0, bz = Number(b.z) || 0;
        const pt = proj2d(bx, getStandHeight(bx, bz) + 2.8, bz);
        if (!pt || pt.d > 64 || pt.d < 1.8 || world.wardrobe) return;
        const lbl = `${b.emoji || '🏗️'} ${b.name}·L${b.level || 1}`;
        const tw = ctx.measureText(lbl).width + 9 * dpr;
        ctx.fillStyle = 'rgba(10,20,34,0.86)';
        ctx.fillRect(pt.x - tw / 2, pt.y - 7.5 * dpr, tw, 14 * dpr);
        ctx.fillStyle = b.color || '#38bdf8';
        ctx.fillText(lbl, pt.x, pt.y + 3 * dpr);
        if (b.bark && pt.d < 34) {
          ctx.font = `600 ${Math.round(7.6 * dpr)}px ui-monospace, monospace`;
          const bbTxt = b.bark.length > 48 ? b.bark.slice(0, 46) + '…' : b.bark;
          const bbw = Math.min(HW * 0.42, ctx.measureText(bbTxt).width + 11 * dpr);
          ctx.fillStyle = 'rgba(8,18,30,0.90)'; ctx.fillRect(pt.x - bbw / 2, pt.y - 24 * dpr, bbw, 14 * dpr);
          ctx.fillStyle = '#bae6fd'; ctx.fillText(bbTxt, pt.x, pt.y - 14 * dpr);
          ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`;
        }
      });
      (world.visitors || []).forEach((v) => {
        const vx = v.x || 0, vz = v.z || 140;
        const pt = proj2d(vx, getStandHeight(vx, vz) + 3.25, vz);
        if (!pt || pt.d > 70 || pt.d < 2.0) return;
        const vTrCount = (v.trophies || []).length;
        const lbl = v.in_jail
          ? `🔒 JAILED (${v.jail_cell || 'CELL'}) · ${v.name} (${v.owner_handle})`
          : `🌐 ${v.name} (${v.owner_handle}) · L${v.level || 1}${vTrCount ? ' 🏆×' + vTrCount : ''}`;
        const tw = Math.min(HW * 0.38, ctx.measureText(lbl).width + 10 * dpr);
        ctx.fillStyle = v.in_jail ? 'rgba(69,10,10,0.92)' : 'rgba(24,14,38,0.88)';
        ctx.fillRect(pt.x - tw / 2, pt.y - 8 * dpr, tw, 15 * dpr);
        ctx.fillStyle = v.in_jail ? '#fca5a5' : '#f472b6';
        ctx.fillText(lbl, pt.x, pt.y + 3 * dpr);
        if (v.bark && pt.d < 44) {
          ctx.font = `600 ${Math.round(8 * dpr)}px ui-monospace, monospace`;
          const vbTxt = v.bark.length > 52 ? v.bark.slice(0, 50) + '…' : v.bark;
          const vbw = Math.min(HW * 0.44, ctx.measureText(vbTxt).width + 12 * dpr);
          ctx.fillStyle = 'rgba(24,14,38,0.92)'; ctx.fillRect(pt.x - vbw / 2, pt.y - 25 * dpr, vbw, 15 * dpr);
          ctx.fillStyle = '#fbcfe8'; ctx.fillText(vbTxt, pt.x, pt.y - 14.5 * dpr);
          ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`;
        }
      });

      // Compact Top-Left Status Pill + Shared Common Goal Progress Pill
      ctx.textAlign = 'left';
      const curD = DISTRICTS.reduce((best, d) => Math.hypot(d.x - world.cam.x, d.z - world.cam.z) < Math.hypot(best.x - world.cam.x, best.z - world.cam.z) ? d : best, DISTRICTS[0]);
      const me = world.agents.find((a) => a.name === world.controlWho);
      const activeCarHud = world.inCarId ? ([...world.cars, ...(world.streamedCars || [])].find((c) => c.id === world.inCarId)) : null;
      const hullTag = activeCarHud ? ` · Hull ${activeCarHud.health ?? 100}%` : '';
      const stTxt = `${curD.short} · ${world.controlWho}${me ? ' $' + (me.credits || 250) : ''}${world.inCarId ? ' · ' + world.speedMph + ' MPH' + hullTag : ''}`;
      ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`;
      const sbw = ctx.measureText(stTxt).width + 14 * dpr;
      ctx.fillStyle = 'rgba(13,17,23,0.80)'; ctx.fillRect(8 * dpr, 8 * dpr, sbw, 18 * dpr);
      ctx.fillStyle = (activeCarHud && (activeCarHud.health ?? 100) < 45) ? '#fb7185' : '#38bdf8';
      ctx.fillText(stTxt, 15 * dpr, 20 * dpr);

      if (world.impactFlash > 0.02) {
        ctx.save();
        ctx.strokeStyle = `rgba(244, 63, 94, ${Math.min(0.75, world.impactFlash)})`;
        ctx.lineWidth = 8 * dpr;
        ctx.strokeRect(0, 0, HW, HH);
        ctx.restore();
      }
      if (world.impactBanner && nowSec < world.impactBanner.until) {
        ctx.save();
        ctx.font = `800 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`;
        ctx.textAlign = 'center';
        const ibTxt = world.impactBanner.text;
        const ibW = Math.min(HW - 20 * dpr, ctx.measureText(ibTxt).width + 18 * dpr);
        ctx.fillStyle = 'rgba(15, 10, 18, 0.90)';
        ctx.fillRect(HW / 2 - ibW / 2, 34 * dpr, ibW, 20 * dpr);
        ctx.strokeStyle = world.impactBanner.color || '#fbbf24';
        ctx.lineWidth = 1.5 * dpr;
        ctx.strokeRect(HW / 2 - ibW / 2, 34 * dpr, ibW, 20 * dpr);
        ctx.fillStyle = world.impactBanner.color || '#fbbf24';
        ctx.fillText(ibTxt, HW / 2, 47.5 * dpr);
        ctx.restore();
        ctx.textAlign = 'left';
      }

      const cgHud = world.commonGoal;
      let nextHudY = 29 * dpr;
      if (world.activeBiome && world.activeBiome.label) {
        const bShort = String(world.activeBiome.scenery_label || world.activeBiome.label).split('(')[0].trim();
        const tpHud = getEffectiveTerrainParams();
        const curRelElev = getTerrainHeight(world.cam.x, world.cam.z);
        const curAsl = Math.round((Number(tpHud.base_asl_m) || 18) + curRelElev);
        const gradePct = getTerrainGradePct(world.cam.x, world.cam.z, world.cam.yaw);
        const gradeStr = gradePct > 0 ? `+${gradePct}%` : `${gradePct}%`;
        const bldCnt = 4 + (world.builderSquad ? world.builderSquad.length : 12);
        const bioTxt = `${bShort} · ⛰️ ${curAsl}m (${gradeStr}) · 👷 ${bldCnt} Builders`;
        ctx.font = `700 ${Math.round(7.8 * dpr)}px ui-monospace, monospace`;
        const biow = Math.min(HW * 0.68, ctx.measureText(bioTxt).width + 12 * dpr);
        ctx.fillStyle = 'rgba(10,24,18,0.82)'; ctx.fillRect(8 * dpr, nextHudY, biow, 14.5 * dpr);
        ctx.fillStyle = '#86efac'; ctx.fillText(bioTxt, 14 * dpr, nextHudY + 10.5 * dpr);
        nextHudY += 16.5 * dpr;
      }
      if (cgHud && cgHud.title) {
        const cgTxt = `🌟 Goal Stg.${cgHud.stage || 1}: ${cgHud.progress_xp || 0}/${cgHud.target_xp || 500} XP`;
        ctx.font = `700 ${Math.round(8 * dpr)}px ui-monospace, monospace`;
        const cgw = ctx.measureText(cgTxt).width + 12 * dpr;
        ctx.fillStyle = 'rgba(28,20,8,0.82)'; ctx.fillRect(8 * dpr, nextHudY, cgw, 15 * dpr);
        ctx.fillStyle = '#fde68a'; ctx.fillText(cgTxt, 14 * dpr, nextHudY + 11 * dpr);
        nextHudY += 17 * dpr;
      }

      const here = world.gridShown && !world.insideBuilding ? squaresNear(world.cam.x, world.cam.z, 75)[0] : null;
      if (here) {                                               // the square one stands in, with what is known of it
        const gTxt = `▦ ${squareText(here)}`;
        ctx.font = `700 ${Math.round(8 * dpr)}px ui-monospace, monospace`;
        const gw = ctx.measureText(gTxt).width + 12 * dpr;
        ctx.fillStyle = 'rgba(13,17,23,0.82)'; ctx.fillRect(8 * dpr, nextHudY, gw, 15 * dpr);
        ctx.fillStyle = GRID_COLOURS[squareState(here)]; ctx.fillText(gTxt, 14 * dpr, nextHudY + 11 * dpr);
        nextHudY += 17 * dpr;
      }
      if (!world.insideBuilding && (world.decisions || []).length) {
        const latest = world.decisions[world.decisions.length - 1];
        const dl = `🧠 ${latest.agent}: ${latest.reason || latest.activity}`.slice(0, 46);
        ctx.font = `600 ${Math.round(8 * dpr)}px ui-monospace, monospace`;
        const dw = Math.min(HW * 0.52, ctx.measureText(dl).width + 12 * dpr);
        ctx.fillStyle = 'rgba(13,17,23,0.68)'; ctx.fillRect(8 * dpr, nextHudY, dw, 15 * dpr);
        ctx.fillStyle = '#cbd5e1'; ctx.fillText(dl, 14 * dpr, nextHudY + 11 * dpr);
      }

      // Top-Right Proportional Square Radar Mini-Map (never stretches!)
      const mm = Math.round(Math.max(48 * dpr, Math.min(72 * dpr, HH * 0.24))), mx = HW - mm - 8 * dpr, my = 8 * dpr;
      ctx.save();
      ctx.beginPath(); ctx.rect(mx, my, mm, mm);
      ctx.fillStyle = 'rgba(13,17,23,0.82)'; ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.22)'; ctx.lineWidth = 1 * dpr; ctx.stroke();
      ctx.clip();
      const mapPt = (wx, wz) => [mx + (wx / 620 + 0.5) * mm, my + (wz / 620 + 0.5) * mm];
      if (!world.townHidden) VENUES.forEach((v) => { const [rx, ry] = mapPt(v.x, v.z); ctx.fillStyle = v.col; ctx.fillRect(rx - 2 * dpr, ry - 2 * dpr, 4 * dpr, 4 * dpr); });
      (world.builderSquad || []).forEach((b) => { const [bx, by] = mapPt(b.x || 0, b.z || 0); ctx.fillStyle = b.color || '#38bdf8'; ctx.beginPath(); ctx.arc(bx, by, 2.0 * dpr, 0, Math.PI * 2); ctx.fill(); });
      (world.visitors || []).forEach((v) => { const [vx, vy] = mapPt(v.x || 0, v.z || 140); ctx.fillStyle = '#f472b6'; ctx.beginPath(); ctx.arc(vx, vy, 2.4 * dpr, 0, Math.PI * 2); ctx.fill(); });
      world.agents.forEach((a, i) => { const [ax, ay] = mapPt(a.x, a.z); ctx.fillStyle = AGENT_HEX[i]; ctx.beginPath(); ctx.arc(ax, ay, 2.5 * dpr, 0, Math.PI * 2); ctx.fill(); });
      const [px, py] = mapPt(world.cam.x, world.cam.z);
      ctx.fillStyle = '#ffffff'; ctx.beginPath(); ctx.arc(px, py, 3.0 * dpr, 0, Math.PI * 2); ctx.fill();
      if (Math.hypot(world.panOffset.x, world.panOffset.z) > 2) {
        const [fxp, fyp] = mapPt(focusX, focusZ);
        ctx.strokeStyle = '#4ade80'; ctx.lineWidth = 1.2 * dpr;
        ctx.beginPath(); ctx.arc(fxp, fyp, 3.6 * dpr, 0, Math.PI * 2); ctx.stroke();
      }
      ctx.restore();
    }

    world.frameMs = (world.frameMs || 0) * 0.95 + (performance.now() - frameBegan) * 0.05;   // the work one frame takes, smoothed
    world.raf = requestAnimationFrame(renderFrame);
  }

  function mount(officeData) {
    syncFromOfficeData(officeData);
    if (!world.canvas) {
      world.skyCanvas = h('canvas', { style: 'position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none;z-index:0' });
      world.canvas = h('canvas', { style: 'position:absolute;inset:0;width:100%;height:100%;display:block;touch-action:none;cursor:grab;background:transparent;z-index:1' });
      world.hudCanvas = h('canvas', { style: 'position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none;z-index:2' });
      // said while made-up blocks stand in for a place whose real streets have not come (`noteStandIns`)
      world.standInEl = h('div', {
        role: 'status',
        style: 'position:absolute;left:50%;top:58px;transform:translateX(-50%);z-index:4;display:none;max-width:min(86%,560px);'
          + 'padding:7px 12px;border-radius:10px;background:rgba(120,53,15,.92);color:#fef3c7;border:1px solid rgba(251,191,36,.55);'
          + 'font:600 12px/1.35 system-ui,sans-serif;text-align:center;pointer-events:none;box-shadow:0 4px 14px rgba(0,0,0,.35)',
      });
      showStandInNotice(world.standInText || '');

      // Desktop Mouse Orbit, Tilt, Ground Pan (Right-drag / Middle-drag / Shift+drag / Pan Mode) & Smooth Wheel Zoom
      world.canvas.addEventListener('contextmenu', (e) => e.preventDefault());
      world.canvas.addEventListener('mousedown', (e) => {
        const isPan = (e.button === 1 || e.button === 2 || e.shiftKey || world.navMode === 'pan');
        if (e.button === 1) e.preventDefault();                 // the middle button pans: it does not start the browser's own scrolling
        world.lookDrag = { x: e.clientX, y: e.clientY, pan: isPan };
        world.tapFrom = e.button === 0 ? { x: e.clientX, y: e.clientY } : null;
        world.canvas.style.cursor = isPan ? 'move' : 'grabbing';
      });
      world.canvas.addEventListener('mouseup', () => { world.tapFrom = null; });
      window.addEventListener('mousemove', (e) => {
        if (!world.lookDrag) return;
        if (e.buttons === 0) {                                  // the button was let go somewhere this page did not see
          world.lookDrag = null;
          if (world.canvas) world.canvas.style.cursor = world.navMode === 'pan' ? 'move' : 'grab';
          return;
        }
        const dx = e.clientX - world.lookDrag.x, dy = e.clientY - world.lookDrag.y;
        if (world.lookDrag.pan || e.shiftKey) {
          panWorldByDrag(world.lookDrag.x, world.lookDrag.y, e.clientX, e.clientY);
        } else {
          world.cam.yaw -= dx * 0.0055;
          world.lastOrbitAt = performance.now() / 1000;
          world.cam.pitch = clampPitch(world.cam.pitch - dy * 0.0048);
        }
        world.lookDrag = { x: e.clientX, y: e.clientY, pan: world.lookDrag.pan };
      });
      window.addEventListener('mouseup', () => {
        world.lookDrag = null;
        if (world.canvas) world.canvas.style.cursor = world.navMode === 'pan' ? 'move' : 'grab';
      });
      world.canvas.addEventListener('wheel', (e) => {
        e.preventDefault();
        zoomAtPointer(wheelZoomFactor(e.deltaY, e.deltaMode, e.ctrlKey, window.innerHeight), e.clientX, e.clientY);
      }, { passive: false });
      world.canvas.addEventListener('dblclick', (e) => {
        e.preventDefault();
        zoomAtPointer(0.66, e.clientX, e.clientY);
      });

      // Mobile Multi-Touch: 1-Finger Orbit+Tilt (or Pan), 2-Finger Pinch-to-Zoom + 2-Finger Map Pan + Twist (independent of Thumbstick!)
      const capturePinch = () => {
        const pts = Array.from(world.canvasTouches.values());
        if (pts.length < 2) { world.pinchState = null; return; }
        const p1 = pts[0], p2 = pts[1];
        world.pinchState = {
          midX: (p1.x + p2.x) * 0.5,
          midY: (p1.y + p2.y) * 0.5,
          span: Math.hypot(p2.x - p1.x, p2.y - p1.y),
          angle: Math.atan2(p2.y - p1.y, p2.x - p1.x),
        };
      };
      world.canvas.addEventListener('touchstart', (e) => {
        let added = false;
        for (let i = 0; i < e.changedTouches.length; i++) {
          const t = e.changedTouches[i];
          if (t.identifier === world.joyTouchId) continue;
          world.canvasTouches.set(t.identifier, { x: t.clientX, y: t.clientY });
          added = true;
        }
        if (!added) return;
        e.preventDefault();
        sawTouch();
        world.glide = null;
        world.lookTrail = [];
        if (world.canvasTouches.size === 1) {
          world.pinchState = null;
          const only = Array.from(world.canvasTouches.values())[0];
          world.tapFrom = { x: only.x, y: only.y };
          world.lookDrag = { x: only.x, y: only.y, pan: world.navMode === 'pan' };
        } else if (world.canvasTouches.size >= 2) {
          world.lookDrag = null;
          world.tapFrom = null;                                 // a second finger: this is a pinch, not a tap
          capturePinch();
        }
      }, { passive: false });
      world.canvas.addEventListener('touchmove', (e) => {
        let moved = false;
        for (let i = 0; i < e.changedTouches.length; i++) {
          const t = e.changedTouches[i];
          if (world.canvasTouches.has(t.identifier)) {
            world.canvasTouches.set(t.identifier, { x: t.clientX, y: t.clientY });
            moved = true;
          }
        }
        if (!moved) return;
        e.preventDefault();
        if (world.canvasTouches.size === 1) {
          const only = Array.from(world.canvasTouches.values())[0];
          if (world.lookDrag) {
            const dx = only.x - world.lookDrag.x, dy = only.y - world.lookDrag.y;
            if (world.navMode === 'pan') {
              panWorldByDrag(world.lookDrag.x, world.lookDrag.y, only.x, only.y);
            } else {
              world.cam.yaw -= dx * 0.0062;
              world.lastOrbitAt = performance.now() / 1000;
              world.cam.pitch = clampPitch(world.cam.pitch - dy * 0.0054);
            }
          }
          world.lookDrag = { x: only.x, y: only.y, pan: world.navMode === 'pan' };
          const at = performance.now() / 1000;
          world.lookTrail.push({ t: at, x: only.x, y: only.y });
          while (world.lookTrail.length > 2 && at - world.lookTrail[0].t > 0.2) world.lookTrail.shift();
        } else if (world.canvasTouches.size >= 2) {
          world.lookTrail = [];
          const pts = Array.from(world.canvasTouches.values());
          const p1 = pts[0], p2 = pts[1];
          const midX = (p1.x + p2.x) * 0.5, midY = (p1.y + p2.y) * 0.5;
          const span = Math.hypot(p2.x - p1.x, p2.y - p1.y);
          const angle = Math.atan2(p2.y - p1.y, p2.x - p1.x);
          if (world.pinchState) {
            if (span > 14 && world.pinchState.span > 14) {
              const ratio = world.pinchState.span / span;
              if (Math.abs(ratio - 1) > 0.004) zoomAtPointer(Math.max(0.80, Math.min(1.25, ratio)), midX, midY);
            }
            const dmx = midX - world.pinchState.midX, dmy = midY - world.pinchState.midY;
            if (Math.hypot(dmx, dmy) > 0.4) panWorldByDrag(world.pinchState.midX, world.pinchState.midY, midX, midY);
            let dAng = angle - world.pinchState.angle;
            while (dAng > Math.PI) dAng -= Math.PI * 2;
            while (dAng < -Math.PI) dAng += Math.PI * 2;
            if (Math.abs(dAng) > 0.015 && Math.abs(dAng) < 0.45) world.cam.yaw += dAng * 0.85;
          }
          world.pinchState = { midX, midY, span, angle };
        }
      }, { passive: false });
      const endTouchLook = (e) => {
        for (let i = 0; i < e.changedTouches.length; i++) {
          world.canvasTouches.delete(e.changedTouches[i].identifier);
        }
        if (world.canvasTouches.size >= 2) {
          capturePinch();
        } else if (world.canvasTouches.size === 1) {
          world.pinchState = null;
          world.lookTrail = [];
          const rem = Array.from(world.canvasTouches.values())[0];
          world.lookDrag = { x: rem.x, y: rem.y, pan: world.navMode === 'pan' };
        } else {
          const wasPinch = !!world.pinchState, wasPan = !!(world.lookDrag && world.lookDrag.pan);
          world.pinchState = null;
          world.lookDrag = null;
          const from = world.tapFrom, up = e.changedTouches && e.changedTouches[0];
          world.tapFrom = null;
          const now = performance.now() / 1000;
          if (from && up && e.type === 'touchend' && Math.hypot(up.clientX - from.x, up.clientY - from.y) < 10) {
            const was = world.lastTap;
            if (was && now - was.t < 0.32 && Math.hypot(up.clientX - was.x, up.clientY - was.y) < 30) {
              // two taps in one place: closer, to where the finger is
              world.lastTap = null;
              zoomAtPointer(0.6, up.clientX, up.clientY);
            } else {
              // one finger put down and lifted where it was: remembered, in case a second tap follows
              world.lastTap = { t: now, x: up.clientX, y: up.clientY };
            }
          } else if (up && e.type === 'touchend' && !wasPinch) {
            // a finger lifted while it was still moving: the view glides on (`stepGlide`)
            const v = swipeSpeed(world.lookTrail, now);
            if (v) world.glide = { vx: v[0], vy: v[1], x: up.clientX, y: up.clientY, pan: wasPan };
          }
          world.lookTrail = [];
        }
      };
      world.canvas.addEventListener('touchend', endTouchLook);
      world.canvas.addEventListener('touchcancel', endTouchLook);

      window.addEventListener('keydown', (e) => {
        if (document.activeElement && (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'TEXTAREA' || document.activeElement.tagName === 'SELECT')) return;
        const k = e.key.toLowerCase();
        world.keys[k] = true;
        if (!world.canvas || !world.canvas.isConnected) return;
        if (k === 'e') toggleCar();
        else if (k === 'v') cycleCamMode();
        else if (k === 'f') interactNearby();
        else if (k === 't') { e.preventDefault(); openTalk(''); }
        else if (k === 'p') setNavMode();
        else if (k === 'c' || k === 'home') recenterCamera(true);
        else if (k === '=' || k === '+') zoomByFactor(0.80);
        else if (k === '-' || k === '_') zoomByFactor(1.24);
        else if (k === 'q' || k === 'pageup') adjustTilt(-0.14);
        else if (k === 'r' || k === 'pagedown') adjustTilt(0.14);
        else if (k === 'x') world.crouchOn = !world.crouchOn && !world.inCarId && !world.wardrobe;
        else if (k === 'o') { if (world.wardrobe) closeWardrobe(); else openWardrobe(); }
        else if (k === 'escape' && world.wardrobe) closeWardrobe();
      });
      window.addEventListener('keyup', (e) => { delete world.keys[e.key.toLowerCase()]; });
    }

    // Ultra-Slim Mobile-Optimized Single-Row Top Bar (zero multi-row wrapping clutter!)
    const pillSel = 'font-size:11px;padding:3px 6px;border-radius:999px;background:#111827;color:#f8fafc;border:1px solid rgba(255,255,255,.18)';
    const selAgent = h('select', {
      style: pillSel,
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

    const camBtn = h('button', { class: 'small', style: 'border-radius:999px', onclick: () => cycleCamMode() },
      world.camMode === 'third' ? '🎥 3rd' : world.camMode === 'dog' ? '🐕 Dog' : world.camMode === 'explorer' ? '🧭 Explorer' : '👁 1st');
    world.camBtnEl = camBtn;

    const topJumpInp = h('input', {
      style: 'width:185px;font-size:11px;padding:3px 9px;border-radius:999px;background:#090d16;color:#f8fafc;border:1px solid rgba(56,189,248,.45)',
      placeholder: '📍 City or Exact Address…',
      value: world.topTeleportDraft || '',
      oninput: (e) => { world.topTeleportDraft = e.target.value; },
      onkeydown: (e) => { if (e.key === 'Enter' && topJumpInp.value.trim()) flyToUsLocation(topJumpInp.value.trim(), false); },
    });

    world.townHidden = readStored(TOWN_HIDDEN_KEY, false) === true;
    world.gridShown = readStored(GRID_SHOWN_KEY, false) === true;
    const topControls = h('div', {
      style: 'display:flex;align-items:center;gap:5px;padding:5px 8px;background:rgba(11,15,24,.95);border-bottom:1px solid rgba(255,255,255,.08);overflow-x:auto;white-space:nowrap;flex:none',
    },
      selAgent,
      camBtn,
      topJumpInp,
      h('button', { class: 'small primary', style: 'border-radius:999px', onclick: () => { if (topJumpInp.value.trim()) flyToUsLocation(topJumpInp.value.trim(), false); else toggleDrawer('earth'); } }, '✈️ Go'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#86efac;border-color:rgba(74,222,128,.5)', onclick: () => toggleDrawer('earth') }, '🏡 Real Home'),
      (world.townBtnEl = h('button', { class: 'small', style: 'border-radius:999px;color:#fde68a;border-color:rgba(253,230,138,.5)', title: townButtonTitle(), onclick: () => { setTownHidden(!world.townHidden); paintWorldSidebar(world.detailEl); } }, townButtonText())),
      (world.gridBtnEl = h('button', { class: 'small', style: 'border-radius:999px;color:#7dd3fc;border-color:rgba(56,189,248,.5)', title: GRID_BUTTON_TITLE, onclick: () => { setGridShown(!world.gridShown); paintWorldSidebar(world.detailEl); } }, gridButtonText())),
      h('button', { class: 'small', style: 'border-radius:999px;color:#7dd3fc;border-color:rgba(56,189,248,.5)', onclick: () => toggleDrawer('devs') }, `🧠 AI Devs (${(world.devLessons && (world.devLessons.lessons || []).length) || 6})`),
      h('button', { class: 'small', style: 'border-radius:999px;color:#fbbf24;border-color:rgba(245,158,11,.55)', onclick: () => toggleDrawer('jail') }, `🔒 Jail (${((world.sentinelJail && world.sentinelJail.active_detainees) || []).length})`),
      h('button', { class: 'small', style: 'border-radius:999px;color:#4ade80;border-color:rgba(74,222,128,.45)', onclick: () => toggleDrawer('vault') }, '💾 D:\\ Vault'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#c084fc;border-color:rgba(192,132,252,.5)', onclick: () => toggleDrawer('interiors') }, `🏛️ Interiors (${(world.interiorProposals || []).filter((p) => p.status === 'open').length})`),
      h('button', { class: 'small', style: 'border-radius:999px;color:#f472b6;border-color:rgba(244,114,182,.4)', onclick: () => toggleDrawer('social') }, `🌐 Online (${(world.onlineLobby && world.onlineLobby.online_count) || (world.visitors || []).length})`),
      h('button', { class: 'small', style: 'border-radius:999px;color:#fbbf24;border-color:rgba(251,191,36,.4)', onclick: () => toggleDrawer('missions') }, '🎯 Missions'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#7dd3fc;border-color:rgba(125,211,252,.5)', title: 'Talk to an agent you walk up to; how the agents get on; what was overheard in town (T)', onclick: () => toggleDrawer('agents') }, '💬 Agents'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#38bdf8;border-color:rgba(56,189,248,.4)', onclick: () => toggleDrawer('builder') }, '🛠️ Build'),
      h('button', { class: 'small', style: 'border-radius:999px', onclick: cycleWeather }, '🌤️'),
      h('button', { class: 'small', style: 'border-radius:999px', onclick: returnToOfficeDoor }, '🚪 Office'),
      (world.fsTopBtnEl = h('button', { class: 'small primary', style: 'margin-left:auto;border-radius:999px', onclick: () => toggleFullscreen() }, world.fullscreen ? '✕' : '⛶')));

    // Floating High-Detail Interior Decorator Strip (only when inside a walk-in building)
    const decorKind = h('select', { style: pillSel },
      h('option', { value: 'triple_monitor_rig', text: '🖥️ Triple-Monitor Rig' }),
      h('option', { value: 'electronics_bench', text: '🔬 Oscilloscope Bench' }),
      h('option', { value: 'holo_drafting_table', text: '🗺️ 3D Holo-Table' }),
      h('option', { value: 'server_rack_blade', text: '🗄️ 42U GPU Rack' }),
      h('option', { value: 'sectional_sofa', text: '🛋️ L-Sectional Sofa' }),
      h('option', { value: 'king_platform_bed', text: '🛏️ Platform Bed' }),
      h('option', { value: 'espresso_bar', text: '☕ Espresso Bar' }),
      h('option', { value: 'dj_synth_booth', text: '🎧 Synth & DJ Booth' }),
      h('option', { value: 'dining_conference_table', text: '🪑 Walnut Huddle Table' }),
      h('option', { value: 'bookshelf_curated', text: '📚 Library & Trophies' }),
      h('option', { value: 'aquarium_reef', text: '🐠 Coral Reef Tank' }),
      h('option', { value: 'gym_power_rack', text: '🏋️ Power Squat Rack' }),
      h('option', { value: 'arcade_cabinet', text: '🕹️ Retro CRT Arcade' }),
      h('option', { value: 'indoor_palm_planter', text: '🪴 Palm Planter' }),
      h('option', { value: 'floor_arc_lamp', text: '💡 Brass Arc Lamp' }),
      h('option', { value: 'persian_rug', text: '🧶 Geometric Rug' }));
    // (choosing another kind changes a tag that is open; it does not open one)
    decorKind.addEventListener('change', () => { if (world.tagCardFor) showPieceTag({ kind: decorKind.value }); });
    world.decorLabelEl = h('span', { style: 'font-size:11px;font-weight:700;color:#38bdf8' }, '🛋️ Decor:');
    world.decorBarEl = h('div', {
      style: `position:absolute;top:8px;left:50%;transform:translateX(-50%);display:${world.insideBuilding ? 'flex' : 'none'};align-items:center;gap:5px;padding:5px 9px;border-radius:999px;background:rgba(13,17,23,.90);border:1px solid rgba(56,189,248,.45);z-index:6`,
    },
      world.decorLabelEl, decorKind,
      h('button', { class: 'small', style: 'border-radius:999px', title: 'What this piece is for, where it goes and its rules', onclick: () => showPieceTag({ kind: decorKind.value }) }, '🏷️'),
      h('button', { class: 'small primary', style: 'border-radius:999px', onclick: () => placeInteriorDecor(decorKind.value) }, '+'),
      h('button', { class: 'small', style: 'border-radius:999px', onclick: undoInteriorDecor }, '↩'));

    // The tag of an object: shown when its (i) button is pressed, and for a kind of furniture when the tag button
    // of the strip above is (`showObjectTag`)
    world.tagCardEl = h('div', {
      style: 'position:absolute;left:10px;bottom:158px;width:min(300px, calc(100% - 20px));max-height:42%;overflow-y:auto;display:none;padding:9px 11px;border-radius:12px;background:rgba(13,17,23,.93);border:1px solid rgba(125,211,252,.5);z-index:7;color:#e6edf3;font-size:11.5px;line-height:1.35',
    });
    world.tagCardFor = null; world.tagCardKey = '';
    // The (i) buttons: one on each of the nearest objects whoever is played has walked right up to (`lookForInfo`
    // chooses them, `placeInfoButtons` keeps each on its object). The layer itself takes no touches.
    world.infoBtnEls = [0, 1, 2].slice(0, INFO_MOST).map((i) => h('button', {
      type: 'button', title: 'What is this?', 'aria-label': 'What is this?',
      style: 'position:absolute;left:0;top:0;display:none;align-items:center;justify-content:center;padding:0;border-radius:50%;border:1.5px solid #7dd3fc;background:rgba(13,17,23,.86);color:#e0f2fe;font:italic 700 17px Georgia,serif;line-height:1;cursor:pointer;pointer-events:auto;touch-action:manipulation;box-shadow:0 1px 6px rgba(0,0,0,.5)',
      onclick: (e) => { e.stopPropagation(); pressInfo(i); },
    }, 'i'));
    world.infoLayerEl = h('div', { style: 'position:absolute;inset:0;z-index:5;overflow:hidden;pointer-events:none' }, ...world.infoBtnEls);
    world.infoSpots = [];

    // Slide-Over Glass Drawer Container
    world.drawerEl = h('div', {
      style: 'position:absolute;top:8px;right:8px;bottom:78px;width:min(340px, calc(100% - 16px));display:none;flex-direction:column;overflow-y:auto;padding:11px;border-radius:14px;background:rgba(11,15,25,.93);border:1px solid rgba(255,255,255,.16);backdrop-filter:blur(10px);z-index:8;color:#e6edf3',
    });
    paintDrawer();

    // Campfires: a button on each near one (placed every frame by `tendCampfires`), and the panel it opens
    world.campfireBtnEls = [];
    world.campfireLayerEl = h('div', { style: 'position:absolute;inset:0;z-index:5;pointer-events:none;overflow:hidden' });
    for (let i = 0; i < CAMPFIRE_BUTTONS; i++) {
      const b = h('button', {
        style: 'position:absolute;left:0;top:0;display:none;align-items:center;justify-content:center;padding:0;border-radius:999px;border:2px solid rgba(251,146,60,.8);background:rgba(17,12,8,.82);font-size:15px;line-height:1;cursor:pointer;pointer-events:auto;box-shadow:0 2px 8px rgba(0,0,0,.5)',
        onclick: () => openCampfire(b.dataset.campfire || ''),
      }, '🔥');
      world.campfireBtnEls.push(b);
      world.campfireLayerEl.append(b);
    }
    world.campfirePanelEl = h('div', {
      style: 'position:absolute;top:8px;left:10px;width:min(320px, calc(100% - 20px));max-height:58%;overflow-y:auto;display:none;padding:10px 12px;border-radius:12px;background:rgba(17,12,8,.94);border:1px solid rgba(251,146,60,.55);z-index:8;color:#e6edf3;font-size:11.5px;line-height:1.4',
    });

    // "Talk to Nova": shown while an agent is within talking distance of the Owner's character
    world.talkPillEl = h('button', {
      class: 'small primary',
      style: 'position:absolute;left:50%;transform:translateX(-50%);bottom:118px;display:none;border-radius:999px;padding:6px 13px;font-weight:700;z-index:7;box-shadow:0 2px 10px rgba(0,0,0,.5)',
      title: 'Talk to this agent (T)',
      onclick: () => openTalk(world.talkPillEl.dataset.agent || ''),
    }, '💬 Talk');

    // Collapsible Quick Fast-Travel Map Pill Strip
    world.mapBarEl = h('div', {
      style: 'position:absolute;bottom:74px;right:12px;display:none;flex-wrap:wrap;gap:5px;justify-content:flex-end;max-width:85%;padding:7px;border-radius:12px;background:rgba(11,15,24,.90);border:1px solid rgba(255,255,255,.16);z-index:7',
    },
      ...DISTRICTS.map((d) => h('button', {
        class: 'small', style: 'border-radius:999px',
        onclick: () => { teleportTo(d.x, d.z, d.label); world.mapBarEl.style.display = 'none'; },
      }, d.short)),
      h('button', { class: 'small', style: 'border-radius:999px;color:#f472b6', onclick: () => { teleportTo(-18, 115, '🌐 Explorer Social Plaza'); world.mapBarEl.style.display = 'none'; } }, '🌐 Social Plaza'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#f59e0b', onclick: () => { teleportTo(18, -112, '🔒 Sentinel Detention Jail'); world.mapBarEl.style.display = 'none'; } }, '🔒 Sentinel Jail'),
      h('button', { class: 'small', style: 'border-radius:999px;color:#38bdf8', onclick: () => { teleportTo(146, 115, '🛥️ Harbor Marina'); world.mapBarEl.style.display = 'none'; } }, '🛥️ Marina'));

    // The thumbstick. Its ring stands in the bottom left corner; a thumb put down anywhere in that corner of the
    // view brings the ring to it, so the thumb never has to find the middle of a small circle (`stickHome`,
    // `stickVector`). A tap there that does not move is still a tap on what is under it.
    world.joyKnobEl = h('div', {
      style: 'border-radius:50%;background:rgba(56,189,248,.86);border:2px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,.45);transform:translate(0px,0px);pointer-events:none',
    });
    world.joyPadEl = h('div', {
      style: 'position:absolute;left:10px;bottom:8px;border-radius:50%;background:rgba(13,17,23,.56);border:1.5px solid rgba(255,255,255,.24);display:flex;align-items:center;justify-content:center;pointer-events:none;backdrop-filter:blur(4px)',
    }, world.joyKnobEl);
    const joyZone = h('div', {
      style: 'position:absolute;left:0;bottom:0;z-index:4;touch-action:none;pointer-events:auto',
    }, world.joyPadEl);
    world.joyZoneEl = joyZone;

    const updateJoy = (cx, cy) => {
      const v = stickVector(cx - world.joyOrigin.x, cy - world.joyOrigin.y, world.joyReach || 23);
      world.joyVec.x = v.x; world.joyVec.y = v.y;
      world.joyKnobEl.style.transform = `translate(${Math.round(v.kx)}px,${Math.round(v.ky)}px)`;
    };
    const resetJoy = () => {
      world.joyTouchId = null; world.joyVec.x = 0; world.joyVec.y = 0;
      world.joyDown = null;
      restJoyPad();
    };
    joyZone.addEventListener('touchstart', (e) => {
      if (world.joyTouchId !== null || !e.changedTouches[0]) return;
      e.preventDefault(); e.stopPropagation();
      sawTouch();
      const t = e.changedTouches[0], r = joyZone.getBoundingClientRect();
      const half = (world.joyPadEl.offsetWidth || 84) / 2;
      const [hx, hy] = stickHome(t.clientX - r.left, t.clientY - r.top, r.width, r.height, half);
      world.joyTouchId = t.identifier;
      world.joyOrigin = { x: r.left + hx, y: r.top + hy };
      world.joyDown = { x: t.clientX, y: t.clientY, t: performance.now(), moved: 0 };
      world.joyPadEl.style.left = `${Math.round(hx - half)}px`;
      world.joyPadEl.style.top = `${Math.round(hy - half)}px`;
      world.joyPadEl.style.bottom = 'auto';
      updateJoy(t.clientX, t.clientY);
    }, { passive: false });
    joyZone.addEventListener('touchmove', (e) => {
      for (let i = 0; i < e.changedTouches.length; i++) {
        const t = e.changedTouches[i];
        if (t.identifier !== world.joyTouchId) continue;
        e.preventDefault(); e.stopPropagation();
        if (world.joyDown) world.joyDown.moved = Math.max(world.joyDown.moved, Math.hypot(t.clientX - world.joyDown.x, t.clientY - world.joyDown.y));
        updateJoy(t.clientX, t.clientY);
      }
    }, { passive: false });
    joyZone.addEventListener('touchend', (e) => {
      for (let i = 0; i < e.changedTouches.length; i++) {
        const t = e.changedTouches[i];
        if (t.identifier !== world.joyTouchId) continue;
        resetJoy();
      }
    });
    joyZone.addEventListener('touchcancel', resetJoy);

    // Floating Right-Edge 3D Camera Navigation Cluster (Pan/Orbit · Zoom +/- · Tilt · Recenter)
    const navPillStyle = 'padding:0;border-radius:50%;border:1px solid rgba(255,255,255,.28);background:rgba(13,17,23,.82);color:#f8fafc;font-weight:700;display:flex;align-items:center;justify-content:center;backdrop-filter:blur(4px);box-shadow:0 3px 10px rgba(0,0,0,.38);touch-action:manipulation';
    world.navModeBtnEl = h('button', {
      style: navPillStyle,
      title: 'Toggle 1-finger drag between Orbit/Tilt and Ground Pan',
      onclick: () => { setNavMode(); paintWorldSidebar(world.detailEl); },
    }, world.navMode === 'pan' ? '✋' : '🔄');
    // On a phone the 3D view has half the screen and the top bar's own full-screen button is off its side: this
    // one is always in reach.
    world.fsBtnEl = h('button', { style: navPillStyle + ';border-color:rgba(56,189,248,.6)', onclick: () => toggleFullscreen() }, '⛶');
    const zoomIn = h('button', { style: navPillStyle, title: 'Zoom In (+)', onclick: () => { zoomByFactor(0.76); paintWorldSidebar(world.detailEl); } }, '＋');
    const zoomOut = h('button', { style: navPillStyle, title: 'Zoom Out (-)', onclick: () => { zoomByFactor(1.32); paintWorldSidebar(world.detailEl); } }, '－');
    const tiltBtn = h('button', { style: navPillStyle, title: 'Cycle Camera Tilt (Street / 45° Iso / 82° Top-Down)', onclick: () => { cycleTiltPreset(); paintWorldSidebar(world.detailEl); } }, '📐');
    const homeBtn = h('button', { style: navPillStyle, title: 'Recenter Camera on Pilot', onclick: () => { recenterCamera(true); paintWorldSidebar(world.detailEl); } }, '🎯');
    world.navBtnEls = [world.fsBtnEl, world.navModeBtnEl, zoomIn, zoomOut, tiltBtn, homeBtn];
    world.zoomBtnEls = [zoomIn, zoomOut];
    const navCluster = h('div', {
      style: 'position:absolute;right:8px;bottom:56px;display:flex;flex-direction:column;gap:5px;z-index:5;pointer-events:auto',
    }, ...world.navBtnEls);
    world.navClusterEl = navCluster;

    // Ergonomic Right-Thumb Circular Mobile Game Action Cluster
    world.actBtnEls = [];
    const actCircle = (lbl, col, fn, holdSpace) => {
      const b = h('button', {
        style: `padding:0;border-radius:50%;border:1.5px solid ${col};background:rgba(13,17,23,.82);color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center;backdrop-filter:blur(4px);box-shadow:0 4px 10px rgba(0,0,0,.4);touch-action:manipulation`,
        onclick: holdSpace ? null : fn,
        onmousedown: holdSpace ? (e) => { e.preventDefault(); world.keys[' '] = true; } : null,
        onmouseup: holdSpace ? () => { delete world.keys[' ']; } : null,
        ontouchstart: holdSpace ? (e) => { e.preventDefault(); world.keys[' '] = true; } : null,
        ontouchend: holdSpace ? () => { delete world.keys[' ']; } : null,
        ontouchcancel: holdSpace ? () => { delete world.keys[' ']; } : null,       // (a touch the phone took away is let go too)
      }, lbl);
      world.actBtnEls.push(b);
      return b;
    };

    const bottomHud = h('div', {
      style: 'position:absolute;left:10px;right:10px;bottom:8px;display:flex;align-items:flex-end;justify-content:flex-end;pointer-events:none;z-index:5',
    },
      h('div', { style: 'display:flex;gap:6px;align-items:center;pointer-events:auto' },
        actCircle('🗺️', 'rgba(255,255,255,.3)', () => { world.mapBarEl.style.display = world.mapBarEl.style.display === 'none' ? 'flex' : 'none'; }),
        // on a phone the top bar's buttons are off the side of the screen: the agents panel has one here
        actCircle('💬', '#7dd3fc', () => toggleDrawer('agents')),
        actCircle('⬆️', 'rgba(255,255,255,.3)', null, true),
        actCircle('🚗', '#f59e0b', toggleCar),
        actCircle('✨', '#38bdf8', interactNearby)));

    world.viewportEl = h('div', {
      style: 'position:relative;flex:1 1 auto;min-height:0;width:100%;height:100%;overflow:hidden;background:#0b101b;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;overscroll-behavior:none',
    },
      world.skyCanvas,
      world.canvas,
      world.hudCanvas,
      world.infoLayerEl,
      world.standInEl,
      world.decorBarEl,
      world.tagCardEl,
      world.drawerEl,
      world.talkPillEl,
      world.mapBarEl,
      joyZone,
      navCluster,
      bottomHud);
    world.viewportEl.append(world.campfireLayerEl, world.campfirePanelEl);
    paintCampfirePanel();
    world.touchUi = world.touchUi || touchScreen();
    world.joyTouchId = null; world.joyVec.x = 0; world.joyVec.y = 0;
    sizeTouchUi();
    syncFullscreenUi();

    if (typeof ResizeObserver === 'function') {
      if (world.resizeObs) { try { world.resizeObs.disconnect(); } catch (e) {} }
      world.resizeObs = new ResizeObserver(() => {
        if (!world.raf && world.canvas && world.canvas.isConnected) {
          world.raf = requestAnimationFrame(renderFrame);
        }
      });
      world.resizeObs.observe(world.viewportEl);
    }
    syncNavControlsUI();

    const wrap = h('section', {
      class: 'of-stage of-world-stage' + (world.fullscreen ? ' of-fullscreen' : ''),
      style: 'display:flex;flex-direction:column;overflow:hidden;width:100%;height:100%;min-height:0',
    },
      topControls,
      world.viewportEl);

    world.mountEl = wrap;
    if (!world.raf) world.raf = requestAnimationFrame(renderFrame);
    return wrap;
  }

  // ---- The wardrobe: dress whoever you are playing. While it is open the camera comes round to face them and
  // moves in on what is being changed; every change shows at once and is kept in this browser.
  const LOOKS_KEY = 'dispatch_world_looks', OUTFITS_KEY = 'dispatch_world_outfits', OUTFITS_MOST = 8;
  const WARDROBE_TABS = [['body', 'Body'], ['hair', 'Hair'], ['top', 'Top'], ['bottom', 'Bottoms'], ['shoes', 'Shoes'], ['extras', 'Extras'], ['outfits', 'Outfits']];
  // how far off the camera stands for each, and how high up the figure it looks (metres, for somebody 1.83 m tall)
  const WARDROBE_FRAMES = {
    body: { dist: 3.9, y: 0.95 }, outfits: { dist: 3.9, y: 0.95 }, hair: { dist: 1.5, y: 1.62 }, extras: { dist: 1.9, y: 1.5 },
    top: { dist: 2.6, y: 1.25 }, bottom: { dist: 2.9, y: 0.62 }, shoes: { dist: 1.9, y: 0.3 },
  };

  function readStored(key, fallback) {
    try { const v = JSON.parse(localStorage.getItem(key) || 'null'); return v == null ? fallback : v; } catch (e) { return fallback; }
  }
  function writeStored(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private window: the look lasts for the visit */ } }

  function savedLooks() {
    if (!world.looks) {
      const raw = readStored(LOOKS_KEY, {});
      world.looks = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
    }
    return world.looks;
  }
  function savedOutfits() {
    if (!world.outfits) {
      const raw = readStored(OUTFITS_KEY, []);
      world.outfits = (Array.isArray(raw) ? raw : []).filter((o) => o && typeof o === 'object' && o.look)
        .slice(0, OUTFITS_MOST).map((o) => ({ name: String(o.name || 'Outfit').slice(0, 24), look: outfitOf(o.look) }));
    }
    return world.outfits;
  }
  function lookFor(who, colour) {
    // -> what somebody looks like: what was chosen for them in the wardrobe, else the look they start with
    const saved = savedLooks()[who];
    if (saved) return cleanLook(saved);
    if (who === 'Owner') return cleanLook(LOOK_DEFAULT);
    const ag = world.agents.find((a) => a.name === who);
    return lookFromSeed(who, colour || (ag && ag.color));
  }
  function figureOf(who) {
    if (who === 'Owner') return world.ownerMesh;
    const ag = world.agents.find((a) => a.name === who);
    return ag ? ag.mesh : null;
  }
  function setLook(who, look, keep) {
    const clean = cleanLook(look);
    const mesh = figureOf(who);
    if (mesh) dressFigure(mesh, clean);
    if (keep !== false) { savedLooks()[who] = clean; writeStored(LOOKS_KEY, world.looks); }
    return clean;
  }

  function openWardrobe(tab) {
    if (world.wardrobe) { if (tab) setWardrobeTab(tab); return; }
    if (world.inCarId) { CBM.toast('Get out of the car to change clothes'); return; }
    const who = world.controlWho, mesh = figureOf(who);
    if (!mesh || !world.viewportEl) return;
    const look = lookFor(who);
    world.panOffset.x = 0; world.panOffset.z = 0;
    // they turn to face open ground, so the camera in front of them is not inside a wall
    const faced = world.walker ? world.walker.heading : world.cam.yaw;
    const open = (hd) => [1.3, 2.6, 4.2, 5.6].every((d) => !isBlocked(world.cam.x + Math.sin(hd) * d, world.cam.z + Math.cos(hd) * d, 0.3));
    const turned = [0, Math.PI / 2, -Math.PI / 2, Math.PI].map((by) => faced + by).find(open);
    const heading = turned === undefined ? faced : turned;
    if (world.walker) world.walker.heading = heading;
    world.wardrobe = {
      who, tab: WARDROBE_FRAMES[tab] ? tab : 'body', look, before: look, dist: 3.9, y: 0.95, shiftX: 0, shiftY: 0,
      was: { yaw: world.cam.yaw, pitch: world.cam.pitch },
    };
    world.cam.yaw = heading + Math.PI;                 // round to the front of them,
    world.cam.pitch = -0.07;                           // at about their own height (a drag still turns and tilts the view)
    world.crouchOn = false;
    if (mesh.userData.halo) mesh.userData.halo.visible = false;
    paintWardrobe();
  }

  function closeWardrobe() {
    const ward = world.wardrobe;
    if (!ward) return;
    world.wardrobe = null;
    world.cam.yaw = world.walker ? world.walker.heading : ward.was.yaw;      // back behind them
    world.cam.pitch = ward.was.pitch;
    const mesh = figureOf(ward.who);
    if (mesh && mesh.userData.halo) mesh.userData.halo.visible = true;
    if (world.wardrobeEl) { world.wardrobeEl.remove(); world.wardrobeEl = null; }
    if (world.detailEl && world.detailEl.isConnected) paintWorldSidebar(world.detailEl);
  }

  function setWardrobeTab(tab) {
    if (!world.wardrobe || !WARDROBE_FRAMES[tab]) return;
    world.wardrobe.tab = tab;
    paintWardrobe();
  }

  function paintWardrobe() {
    const ward = world.wardrobe, host = world.viewportEl;
    if (!ward || !host) return;
    const look = ward.look;
    const narrow = (host.clientWidth || 800) < 560;
    const wear = (patch, keep) => { ward.look = setLook(ward.who, Object.assign({}, ward.look, patch), keep); };
    const change = (patch) => { wear(patch); paintWardrobe(); };
    const chip = (label, on, onclick) => h('button', {
      class: 'small' + (on ? ' primary' : ''), style: 'border-radius:999px;font-size:11.5px;padding:4px 10px', 'aria-pressed': on ? 'true' : 'false', onclick,
    }, label);
    const row = (...kids) => h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:11px;align-items:center' }, ...kids);
    const title = (text) => h('div', { style: 'font-size:10px;letter-spacing:.09em;text-transform:uppercase;color:#94a3b8;margin:2px 0 5px', text });
    const choices = (key) => row(...LOOK_OPTIONS[key].map((v) => chip(LOOK_LABELS[v] || v, look[key] === v, () => change({ [key]: v }))));
    const swatches = (key, list) => row(
      ...list.map((c) => h('button', {
        title: c, 'aria-label': `Colour ${c}`, 'aria-pressed': look[key] === c ? 'true' : 'false',
        style: `width:24px;height:24px;border-radius:50%;padding:0;cursor:pointer;background:${c};border:2px solid ${look[key] === c ? '#f8fafc' : 'rgba(255,255,255,.2)'};box-shadow:${look[key] === c ? '0 0 0 2px #38bdf8' : 'none'}`,
        onclick: () => change({ [key]: c }),
      })),
      h('input', {
        type: 'color', value: look[key], title: 'Any colour', 'aria-label': 'Any colour',
        style: 'width:30px;height:26px;padding:0;border:0;background:none;cursor:pointer',
        oninput: (e) => wear({ [key]: e.target.value }, false),        // shown as it is picked, kept when the picker closes
        onchange: (e) => change({ [key]: e.target.value }),
      }));

    let body;
    if (ward.tab === 'body') {
      const tallLbl = title(`Height · ${Math.round(183 * look.height)} cm`);
      body = [
        title('Frame'), choices('frame'), title('Build'), choices('build'), tallLbl,
        row(h('input', {
          type: 'range', min: '0.9', max: '1.1', step: '0.01', value: String(look.height), 'aria-label': 'Height', style: 'flex:1 1 auto;min-width:120px',
          oninput: (e) => { wear({ height: Number(e.target.value) }, false); tallLbl.textContent = `Height · ${Math.round(183 * ward.look.height)} cm`; },
          onchange: (e) => change({ height: Number(e.target.value) }),
        })),
        title('Skin'), swatches('skin', LOOK_COLOURS.skin),
      ];
    } else if (ward.tab === 'hair') {
      body = [title('Style'), choices('hair'), title('Colour'), swatches('hairColor', LOOK_COLOURS.hair), title('Facial hair'), choices('beard')];
    } else if (ward.tab === 'top') {
      body = [title('Top'), choices('top'), title('Colour'), swatches('topColor', LOOK_COLOURS.cloth),
        title('Second colour · prints, tie, lining'), swatches('topAccent', LOOK_COLOURS.cloth)];
    } else if (ward.tab === 'bottom') {
      body = [title('Bottoms'), choices('bottom'), title('Colour'), swatches('bottomColor', LOOK_COLOURS.cloth)];
    } else if (ward.tab === 'shoes') {
      body = [title('Shoes'), choices('shoes'), title('Colour'), swatches('shoeColor', LOOK_COLOURS.shoe)];
    } else if (ward.tab === 'extras') {
      body = [
        title('Hat'), choices('hat'),
        look.hat !== 'none' ? [title('Hat colour'), swatches('hatColor', LOOK_COLOURS.cloth)] : null,
        title('Glasses'), choices('glasses'),
        title('Wear and carry'),
        row(...LOOK_OPTIONS.extras.map((x) => chip(LOOK_LABELS[x], look.extras.includes(x),
          () => change({ extras: look.extras.includes(x) ? look.extras.filter((y) => y !== x) : look.extras.concat(x) })))),
      ];
    } else {
      const kept = savedOutfits();
      const keepOutfits = () => { writeStored(OUTFITS_KEY, world.outfits); paintWardrobe(); };
      body = [
        title('Ready-made'),
        row(...LOOK_PRESETS.map((p) => chip(p.label, false, () => change(wearOutfit(look, p.look))))),
        title(`Your outfits · ${kept.length} of ${OUTFITS_MOST}`),
        kept.length ? kept.map((o, i) => h('div', { style: 'display:flex;gap:5px;align-items:center;margin-bottom:5px' },
          h('button', { class: 'small', style: 'flex:1 1 auto;text-align:left', onclick: () => change(wearOutfit(look, o.look)) }, `👕 ${o.name}`),
          h('button', { class: 'small', title: `Remove ${o.name}`, 'aria-label': `Remove ${o.name}`, onclick: () => { kept.splice(i, 1); keepOutfits(); } }, '✕')))
          : h('div', { class: 'muted', style: 'font-size:11.5px;margin-bottom:8px', text: 'None kept yet.' }),
        row(h('button', {
          class: 'small', disabled: kept.length >= OUTFITS_MOST,
          onclick: () => {
            let n = kept.length + 1;
            while (kept.some((o) => o.name === `Outfit ${n}`)) n++;
            kept.push({ name: `Outfit ${n}`, look: outfitOf(look) }); keepOutfits();
          },
        }, '💾 Keep what I have on')),
        title('Roll the dice'),
        row(h('button', { class: 'small', onclick: () => change(wearOutfit(look, randomLook())) }, '🎲 Clothes'),
          h('button', { class: 'small', onclick: () => change(randomLook()) }, '🎲 Everything')),
      ];
    }

    const scrollWas = world.wardrobeEl ? ((world.wardrobeEl.querySelector('[data-wardrobe-body]') || {}).scrollTop || 0) : 0;
    const place = narrow
      ? 'left:0;right:0;bottom:0;height:62%;min-height:190px;max-height:100%;border-radius:14px 14px 0 0'
      : 'right:10px;top:10px;bottom:10px;width:min(330px,46%);border-radius:14px';
    const panel = world.wardrobeEl || h('div', { role: 'dialog', 'aria-label': 'Wardrobe' });
    panel.setAttribute('style', `position:absolute;z-index:30;${place};display:flex;flex-direction:column;background:rgba(11,16,27,.93);`
      + 'border:1px solid rgba(255,255,255,.14);box-shadow:0 10px 40px rgba(0,0,0,.5);color:#f8fafc;font-size:12px;overflow:hidden');
    const bodyEl = h('div', { 'data-wardrobe-body': '1', style: 'flex:1 1 auto;min-height:0;overflow-y:auto;padding:10px 13px 4px' }, ...body.flat(Infinity).filter(Boolean));
    const turnL = h('button', { class: 'small', title: 'Turn left', 'aria-label': 'Turn left', onclick: () => { world.cam.yaw += 0.7; } }, '↺');
    const turnR = h('button', { class: 'small', title: 'Turn right', 'aria-label': 'Turn right', onclick: () => { world.cam.yaw -= 0.7; } }, '↻');
    const undo = h('button', { class: 'small', title: 'Undo all changes', 'aria-label': 'Undo all changes', onclick: () => change(ward.before) }, narrow ? '↶' : 'Undo all changes');
    // on a phone the view is short: everything but the choices goes into one row
    panel.replaceChildren(...[
      h('div', { style: `display:flex;align-items:center;justify-content:space-between;gap:8px;padding:${narrow ? '7px 11px 6px' : '10px 13px 8px'}` },
        h('div', { style: 'min-width:0' },
          h('div', { style: 'font-weight:800;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis', text: `👕 ${narrow ? '' : 'Wardrobe · '}${ward.who === 'Owner' ? 'You' : ward.who}` }),
          narrow ? null : h('div', { style: 'font-size:10.5px;color:#94a3b8', text: 'Drag the view to turn round' })),
        h('div', { style: 'display:flex;gap:5px;flex:0 0 auto' }, narrow ? [turnL, turnR, undo] : null,
          h('button', { class: 'small primary', onclick: closeWardrobe }, 'Done'))),
      h('div', { role: 'tablist', style: `display:flex;gap:4px;padding:0 ${narrow ? 11 : 13}px ${narrow ? 6 : 8}px;overflow-x:auto;flex:0 0 auto` },
        ...WARDROBE_TABS.map(([id, label]) => h('button', {
          role: 'tab', 'aria-selected': ward.tab === id ? 'true' : 'false', class: 'small' + (ward.tab === id ? ' primary' : ''),
          style: 'flex:0 0 auto;font-size:11.5px', onclick: () => setWardrobeTab(id),
        }, label))),
      bodyEl,
      narrow ? null : h('div', { style: 'display:flex;gap:5px;padding:8px 13px 10px;border-top:1px solid rgba(255,255,255,.1);flex:0 0 auto' },
        turnL, turnR, h('div', { style: 'margin-left:auto' }, undo)),
    ].filter(Boolean));
    if (!world.wardrobeEl) { world.wardrobeEl = panel; host.append(panel); }
    bodyEl.scrollTop = scrollWas;
  }

  function getWorldStats() {
    // What is loaded and moving right now, in numbers: for checking the world from outside the page.
    const cars = (world.chunkTraffic || []).filter((c) => c.lane && c.mesh);
    return {
      chunks: Object.keys(world.loadedChunks || {}).length,
      winter: world.winter ? { on: world.winter.on, fall: Math.round(world.winter.fall * 100) / 100, ...(world.winter.counts || {}) } : null,
      // campfires: how many the view knows of, how many are drawn, which carry a button, which one is open
      campfires: world.campfires ? {
        known: world.campfires.rows.length, drawn: Object.keys(world.campfires.meshes).length,
        buttons: world.campfires.shown.slice(), open: world.campfires.openId || null,
        read: world.campfires.detail ? (world.campfires.detail.talk ? 'talk' : 'summary') : null,
      } : null,
      standIns: Object.values(world.loadedChunks || {}).filter((g) => chunkIsStandIn(g && g.userData && g.userData.chunkData)).length,
      standInNotice: world.standInText || '',
      town: { hidden: !!world.townHidden, standsOn: Object.values(world.loadedChunks || {}).reduce((n, g) => n + (((g && g.userData && g.userData.chunkData) || {}).under_town || []).length, 0) },
      grid: { shown: !!world.gridShown, blocks: Object.values(world.loadedChunks || {}).filter((g) => g && g.userData && g.userData.gridMesh).length,
        here: ((world.gridShown && squaresNear(world.cam.x, world.cam.z, 75)[0]) || {}).square || '' },
      chunkSources: Object.values(world.loadedChunks || {}).reduce((n, g) => {
        const s = String((g && g.userData && g.userData.chunkData && g.userData.chunkData.source) || '?'); n[s] = (n[s] || 0) + 1; return n;
      }, {}),
      roadsInNetwork: world.trafficNet.lanes.length,
      roadKinds: world.trafficNet.lanes.reduce((n, l) => { n[l.hw] = (n[l.hw] || 0) + 1; return n; }, {}),
      // what one frame costs to draw (as the last one was drawn)
      drawn: world.renderer ? { calls: world.renderer.info.render.calls, triangles: world.renderer.info.render.triangles, workMs: Math.round((world.frameMs || 0) * 10) / 10, frameEveryMs: Math.round((world.frameGapMs || 0) * 10) / 10,
        // the dots drawn for each dot of the page, and the step of sharpness that is (0 is full)
        sharpness: Math.round(world.renderer.getPixelRatio() * 100) / 100, sharpStep: SHARP_FIXED !== null ? SHARP_FIXED : (world.sharp ? world.sharp.step : 0) } : null,
      touch: { on: !!world.touchUi, stick: [Math.round(world.joyVec.x * 100) / 100, Math.round(world.joyVec.y * 100) / 100], gliding: !!world.glide, fullscreen: !!world.fullscreen },
      // what there is to draw, by where it comes from: the meshes that are switched on (each is a draw call when it
      // is in view; an instanced mesh is one however many it holds)
      meshes: (() => {
        const count = (root) => { let n = 0; if (root) root.traverseVisible((o) => { if ((o.isMesh || o.isPoints || o.isLine) && (o.layers.mask & 1)) n++; }); return n; };
        const out = { props: count(world.propsGroup), builders: count(world.dynamicGroup), traffic: count(world.trafficGroup), town: count(world.earthGroup),
          rooms: count(world.decorGroup), figures: count(world.visitorGroup) + count(world.builderGroup), all: count(world.scene) };
        out.town -= out.traffic;                                  // (the moving cars are kept under the town's own group)
        out.rest = out.all - out.props - out.builders - out.traffic - out.town - out.rooms - out.figures;
        return out;
      })(),
      // what the town's meshes are, by the kind of shape (the most numerous first): for finding what to merge next
      townKinds: (() => {
        const n = {};
        if (world.earthGroup) world.earthGroup.traverse((o) => {
          if ((!o.isMesh && !o.isLineSegments) || !(o.layers.mask & 1)) return;
          for (let p = o; p; p = p.parent) if (!p.visible || p === world.trafficGroup) return;
          const m = Array.isArray(o.material) ? o.material[0] : o.material;
          const k = `${o.isInstancedMesh ? 'instanced ' : ''}${o.isLineSegments ? 'lines ' : ''}${(o.userData && o.userData.baked) ? 'merged ' + o.userData.baked : o.geometry.type}${m && m.map ? ' textured' : ''}`;
          n[k] = (n[k] || 0) + 1;
        });
        return Object.entries(n).sort((a, b) => b[1] - a[1]).slice(0, 14);
      })(),
      dressing: world.dressCounts || null,
      carsDrawn: world.carDraw ? { cars: world.carDraw.cars, shapes: world.carDraw.sets.size } : null,
      roomsDrawn: world.roomCounts || null,
      propsDrawn: world.propCounts || null,
      roadsDrawn: Object.values(world.loadedChunks || {}).reduce((n, g) => n + ((g.userData && g.userData.roadsDrawn) || 0), 0),
      roadChunksOffGround: Object.values(world.loadedChunks || {}).filter((g) => g.userData && g.userData.roadsOffGround).length,
      roadsReseated: world.roadsReseated || 0,
      furnitureShown: (world.decorCounts || {}).shown || 0,
      furnitureNotDrawn: (world.decorCounts || {}).hidden || 0,
      // (the piece nearest to where the view is, to go and look at, and the piece whose tag is showing)
      furnitureNearest: (() => {
        const ex = world.cam.x + ((world.panOffset && world.panOffset.x) || 0), ez = world.cam.z + ((world.panOffset && world.panOffset.z) || 0);
        const near = (world.decorSpots || []).reduce((best, s) => { const far = Math.hypot(s.x - ex, s.z - ez); return !best || far < best.far ? { far, s } : best; }, null);
        return near ? { kind: near.s.it.kind, far: Math.round(near.far * 10) / 10, east: Math.round((near.s.x - ex) * 10) / 10, south: Math.round((near.s.z - ez) * 10) / 10 } : null;
      })(),
      tagShown: world.tagCardFor ? { kind: world.tagCardFor.kind || null, placed: world.tagCardFor.x !== null } : null,
      // (the objects near enough to be asked about, and how many of their (i) buttons are in view)
      info: { library: world.itemLibrary ? Object.keys(world.itemLibrary.items || {}).length : 0, near: (world.infoSpots || []).map((s) => ({ kind: s.kind, far: Math.round(s.far * 10) / 10 })), buttons: world.infoShown || 0 },
      player: (() => {
        const w = world.walker || newWalker(world.cam.yaw), fig = figureOf(world.controlWho);
        const r = (v) => Math.round(v * 100) / 100;
        return {
          who: world.controlWho, x: r(world.cam.x), z: r(world.cam.z), speed: r(w.speed), gait: w.gait, heading: r(w.heading),
          crouch: r(w.crouch), up: r(w.y), onGround: w.onGround, eye: r(world.cam.y - getStandHeight(world.cam.x, world.cam.z)),
          wardrobe: world.wardrobe ? world.wardrobe.tab : null, look: lookFor(world.controlWho),
          figure: fig ? { shown: fig.visible, triangles: fig.userData.triangles, tall: fig.userData.tall } : null,
        };
      })(),
      movingCars: cars.length,
      city: (() => {
        const hour = cityHourNow(), out = cityShares(hour, weatherNow()), feet = world.passers || [];
        const r = (v) => Math.round(v * 100) / 100;
        const on = cars.filter((c) => !c.off), ph = signalPhase(townClock(), false), fit = world.fittingCounts || {};
        const eyeX = world.cam.x + ((world.panOffset && world.panOffset.x) || 0), eyeZ = world.cam.z + ((world.panOffset && world.panOffset.z) || 0);
        const nearestOf = (items) => (items || []).reduce((best, h) => {
          const d = Math.hypot(h.x - eyeX, h.z - eyeZ);
          return !best || d < best.far ? { x: r(h.x), z: r(h.z), far: r(d), east: r(h.x - eyeX), south: r(h.z - eyeZ) } : best;
        }, null);
        return {
          wet: cityWet(weatherNow()),
          signals: { junctions: fit.junctions || 0, heads: fit.heads || 0, oneWay: ph.a, otherWay: ph.b },
          busStops: (fit.stops || 0) + world.trafficNet.lanes.reduce((n, l) => n + (l.given || []).length, 0),
          // (the nearest of each to where the view is, to go and look at)
          nearestSignal: nearestOf((world.fittingList || {}).heads), nearestBusStop: nearestOf((world.fittingList || {}).stops),
          nearestBus: nearestOf(on.filter((c) => c.kind === 'bus').map((c) => ({ x: c.px, z: c.pz }))),
          carsAtLights: on.filter((c) => c.atLight).length, carsOnACurve: on.filter((c) => c.arc).length,
          carsAway: cars.filter((c) => c.off && c.away > 0).length, carsLeftTown: cars.reduce((n, c) => n + (c.leftTown || 0), 0),
          carsCameIn: cars.reduce((n, c) => n + (c.cameIn || 0), 0), carsTurnedRound: cars.reduce((n, c) => n + (c.turnsBack || 0), 0),
          buses: on.filter((c) => c.kind === 'bus').length, busesAtStops: on.filter((c) => c.kind === 'bus' && c.stop && c.stop.phase === 'wait').length,
          vansDelivering: on.filter((c) => c.stop && c.stop.kind === 'drop').length, carsParked: on.filter((c) => c.parked).length,
          policeOnCall: on.filter((c) => c.onCall).length, carsMakingWay: on.filter((c) => c.stop && c.stop.kind === 'yield').length,
          carsGoingRound: on.filter((c) => (c.shift || 0) < -0.3 && !c.onCall).length,
          hour: r(hour), carsShare: r(out.cars), feetShare: r(out.feet), lampsLit: !!(world.look && world.look.headLamps),
          streetLampsLit: !!(world.look && world.look.lamps), daylight: r(world.look ? world.look.day : 1), sunsetGlow: r(world.look ? world.look.glow : 0),
          windowsLit: r(world.look ? world.look.windows : 0), stars: r(world.look ? world.look.stars : 0), sky: world.look ? world.look.sky : null,
          exposure: world.renderer ? r(world.renderer.toneMappingExposure) : null, sunLight: world.sunLight ? r(world.sunLight.intensity) : null, skyLight: world.hemiLight ? r(world.hemiLight.intensity) : null,
          sunFrom: world.look ? world.look.sun.dir.map(r) : null, moon: !!(world.look && world.look.sun.moon),
          litBuildings: (world.lookCounts || {}).fronts || 0, lampPoolChunks: (world.lookCounts || {}).pools || 0,
          carsOut: cars.filter((c) => !c.off).length, carsIn: cars.filter((c) => c.off).length,
          carsWaitingForPeople: cars.filter((c) => !c.off && c.yielding).length, carsBraking: cars.filter((c) => !c.off && c.braking).length,
          carsIndicating: cars.filter((c) => !c.off && c.signal).length, carsHiddenRoundEye: cars.filter((c) => !c.off && !c.mesh.visible).length,
          peopleOut: feet.filter((p) => !p.off).length, peopleIn: feet.filter((p) => p.off).length, peopleDrawn: feet.filter((p) => p.mesh && p.mesh.visible).length,
          placesToGo: world.trafficNet.lanes.reduce((n, l) => { (l.places || []).forEach((pl) => { n[pl.kind] = (n[pl.kind] || 0) + 1; }); return n; }, {}),
          peopleOnErrands: feet.filter((p) => !p.off && p.visit).length, peopleInside: feet.filter((p) => !p.off && p.inside && !(p.visit && p.visit.phase === 'ride')).length,
          peopleSitting: feet.filter((p) => !p.off && p.sitting).length, peopleAtBusStops: feet.filter((p) => !p.off && p.waiting).length,
          peopleOnBuses: feet.filter((p) => !p.off && p.visit && p.visit.phase === 'ride').length,
          peopleWaitingForLights: feet.filter((p) => !p.off && p.atLight && (p.wait || 0) > 0).length,
          wentIn: feet.reduce((n, p) => n + (p.wentIn || 0), 0), rodeABus: feet.reduce((n, p) => n + (p.rode || 0), 0),
          pairs: feet.filter((p) => !p.off && p.pal).length, pairsDrawn: feet.filter((p) => p.mesh2 && p.mesh2.visible).length,
          umbrellasUp: feet.filter((p) => p.mesh && p.mesh.visible && p.mesh.userData.brolly && p.mesh.userData.brolly.visible).length,
          peopleCrossing: feet.filter((p) => !p.off && p.inRoad).length, peopleStanding: feet.filter((p) => !p.off && (p.wait || 0) > 0).length,
          birdsFlying: world.birds && world.birds.group.visible ? (world.cityInfo.birds || 0) : 0,
          shared: world.townShare ? { leads: world.townShare.lead, views: world.townShare.views, sent: world.townShare.sent, got: world.townShare.got, last: world.townShare.last, clockOffMs: world.townShare.skew, failed: world.townShare.failed, madeAgain: world.townShare.made } : null,
          lateFramesMadeUpS: Math.round((world.cityInfo.keptTime || 0) * 10) / 10,
          sound: {
            on: townSoundOn(), started: !!world.sound, state: world.sound ? world.sound.ctx.state : null,
            mix: world.sound && world.sound.mix ? Object.fromEntries(Object.entries(world.sound.mix).map(([k, v]) => [k, r(v)])) : null,
            horns: world.sound ? world.sound.horns : 0, chirps: world.sound ? world.sound.chirps : 0, footfalls: world.sound ? world.sound.footfalls : 0,
          },
          madeUpSeconds: Math.round(world.cityInfo.madeUp || 0), lastAwaySeconds: world.cityInfo.lastAway || 0,
        };
      })(),
      // what stands on a road: how far the road's top is above the ground there (how far a thing put on the ground
      // would be sunk into the road), and how far each thing's feet or wheels are from that top now (0 = on it)
      standing: (() => {
        const r = (v) => Math.round(v * 100) / 100;
        const gap = (x, z) => getStandHeight(x, z) - getTerrainHeight(x, z);
        const carsOut = cars.filter((c) => !c.off && c.mesh);
        const drawn = (world.passers || []).filter((p) => !p.off && p.mesh && p.mesh.visible);
        const roadOver = [...carsOut.map((c) => gap(c.mesh.position.x, c.mesh.position.z)), ...drawn.map((p) => gap(p.mesh.position.x, p.mesh.position.z))];
        const carOff = carsOut.map((c) => c.mesh.position.y - 0.10 - getStandHeight(c.mesh.position.x, c.mesh.position.z));
        const footOff = drawn.map((p) => p.mesh.position.y - getStandHeight(p.mesh.position.x, p.mesh.position.z));
        return {
          chunksWithRoadTops: (world.roadTops || []).length,
          roadOverGround: {
            most: r(Math.max(0, ...roadOver)), over40cm: roadOver.filter((g) => g > 0.4).length, of: roadOver.length,
            where: [...carsOut, ...drawn].map((t) => [r(t.mesh.position.x), r(t.mesh.position.z)])[roadOver.indexOf(Math.max(...roadOver))] || null,
          },
          carsOffTheTop: [r(Math.min(0, ...carOff)), r(Math.max(0, ...carOff))],
          peopleOffTheTop: [r(Math.min(0, ...footOff)), r(Math.max(0, ...footOff))],
          playerOverGround: r(gap(world.cam.x, world.cam.z)),
        };
      })(),
      people: (world.passers || []).filter((p) => !p.off).map((p) => ({
        id: p.id, x: Math.round(p.px * 10) / 10, z: Math.round(p.pz * 10) / 10, road: p.lane.id,
        fromMiddle: Math.round(Math.hypot(p.px - passerPose({ ...p, side: 0, cross: 0, ox: 0, oz: 0 }).x, p.pz - passerPose({ ...p, side: 0, cross: 0, ox: 0, oz: 0 }).z) * 100) / 100,
        halfRoad: p.lane.width / 2, inRoad: !!p.inRoad, crossed: p.crossed || 0, turns: p.turns || 0,
      })),
      parkedCars: (world.streamedCars || []).length,
      cars: cars.map((c) => {
        const settled = Math.hypot(c.ox || 0, c.oz || 0) < 0.15;
        const onLine = trafficPose({ lane: c.lane, d: c.d, dir: c.dir, mid: true });           // the middle of its road
        return {
          id: c.id, x: Math.round(c.mesh.position.x * 10) / 10, z: Math.round(c.mesh.position.z * 10) / 10,
          speed: Math.round((c.speed || 0) * 10) / 10, road: c.lane.id, turns: c.turns || 0, turnedRound: c.turnsBack || 0, off: !!c.off,
          // metres to the right of the middle of its road (only meaningful once it has settled into its lane)
          rightOfMiddle: settled ? Math.round(((c.mesh.position.x - onLine.bx) * -onLine.hz + (c.mesh.position.z - onLine.bz) * onLine.hx) * 100) / 100 : null,
          roadWidth: c.lane.width, oneWay: !!c.lane.oneway, wrongWay: !!c.lane.oneway && c.dir !== c.lane.oneway,
        };
      }),
      waterSquares: Object.values(world.madeUpWaterSquares || {}).reduce((s, n) => s + n, 0),
      streetObjects: Object.values(world.streetObjectCounts || {}).reduce((all, one) => {
        Object.keys(one).forEach((k) => { all[k] = (all[k] || 0) + one[k]; }); return all;
      }, {}),
      backdropY: world.groundMesh ? Math.round(world.groundMesh.position.y * 10) / 10 : null,
      lowestGroundY: Math.round(Math.min(0, ...Object.values(world.demChunks || {}).map((g) => g.low)) * 10) / 10,
      land: Object.values(world.landCounts || {}).reduce((all, one) => {
        Object.keys(one).forEach((k) => { all[k] = (all[k] || 0) + one[k]; }); return all;
      }, {}),
      camera: {
        x: Math.round(world.cam.x), z: Math.round(world.cam.z), focus: getFocusXZ().map((v) => Math.round(v * 10) / 10),
        yaw: Math.round(world.cam.yaw * 1000) / 1000, pitch: Math.round(world.cam.pitch * 1000) / 1000,
        zoom: Math.round((world.zoomDist || 0) * 100) / 100, mode: world.camMode, drag: world.navMode, earth: !!world.earthMode,
        eyeShare: Math.round((world.eyeShare ?? 1) * 100) / 100,
        // whether the eye is inside a building nobody being followed is in
        eyeInWall: !!(world.camera && buildingsBetween(world.camera.position.x, world.camera.position.z, world.cam.x, world.cam.z)
          .some((v) => world.camera.position.y < v.top && inBuilding(v, world.camera.position.x, world.camera.position.z, 0) && !inBuilding(v, world.cam.x, world.cam.z, 0))),
        eye: world.camera ? world.camera.position.toArray().map((v) => Math.round(v * 10) / 10) : null,
      },
    };
  }

  async function setWorldScenery(presetId, reliefScale) {
    try {
      const nextPreset = presetId !== undefined && presetId !== null ? presetId : (world.sceneryOverride || 'auto_regional');
      const nextScale = reliefScale !== undefined && reliefScale !== null ? Number(reliefScale) : Number(world.terrainReliefScale ?? 1.0);
      world.sceneryOverride = nextPreset;
      world.terrainReliefScale = nextScale;
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_scenery',
        scenery_preset: nextPreset,
        terrain_relief_scale: nextScale,
      });
      if (r && r.ok) {
        world.terrainParams = null;
        if (r.biome) applyBiomeScenery(r.biome);
        clearEarthCache();
        rebuildCanonicalVenues();
        world.dynamicSig = '';
        world.propsSig = '';
        rebuildDynamicSceneObjects();
        await streamEarthAroundCamera(true);
        paintWorldSidebar(world.detailEl);
        CBM.toast(`⛰️ Landscape Scenery: ${(r.biome && (r.biome.scenery_label || r.biome.label)) || nextPreset} · Elevation Relief ${nextScale.toFixed(1)}x!`);
      }
    } catch (e) {
      CBM.toast(e.message || 'Failed to update landscape scenery');
    }
  }

  async function triggerSwarmBuildWave(waveSize, toggleEnabled) {
    try {
      const payload = { action: 'world_swarm_build', wave_size: waveSize || 0 };   // 0: as many jobs as the agent limits allow
      if (typeof toggleEnabled === 'boolean') payload.enabled = toggleEnabled;
      const r = await CBM.api('/api/office/lounge', payload);
      if (r && r.ok) {
        if (r.world) syncFromOfficeData({ world: r.world });
        paintWorldSidebar(world.detailEl);
        const wv = r.wave || {};
        CBM.toast(`🏗️ The builders did ${wv.wave_builders || 0} jobs in this wave (${(r.world && (r.world.buildings || []).length) || 0} buildings · ${(r.world && (r.world.city_props || []).length) || 0} 3D assets)!`);
      }
    } catch (e) {
      CBM.toast(e.message || 'Swarm build wave failed');
    }
  }

  async function dispatchColabWorldJob(radiusChunks, targetState, separateWorkspace) {
    try {
      const [fx, fz] = getFocusXZ();
      const cix = Math.round(fx / 320), ciz = Math.round(fz / 320);
      const stPick = (targetState !== undefined && targetState !== null) ? String(targetState).trim() : '';
      const sepWs = separateWorkspace !== undefined ? !!separateWorkspace : true;
      CBM.toast(stPick
        ? `🚀 Creating separate Colab GPU workspace for "${stPick}" in Google Drive SpAIce…`
        : '🚀 Exporting 3D World job & Colab GPU notebook to Google Drive SpAIce…');
      const r = await CBM.api('/api/world-hub/spaice', {
        sub_action: 'dispatch_colab',
        radius_chunks: radiusChunks || 3,
        center_ix: cix,
        center_iz: ciz,
        target_state: stPick,
        separate_workspace: sepWs,
      });
      if (r && r.ok) {
        world.colabLastUrl = r.colab_url || '';
        if (r.colab_workspaces) world.colabWorkspaces = r.colab_workspaces;
        paintWorldSidebar(world.detailEl);
        const nbLbl = r.notebook_name || 'Colab GPU Notebook';
        CBM.toast(`🚀 ${nbLbl} ready! Click "Open in Google Colab" to generate ${stPick || 'world packs'} on T4/L4/A100 GPU.`);
      }
    } catch (e) {
      CBM.toast(e.message || 'Colab job dispatch failed');
    }
  }

  async function dispatchColabItemPack(itemsPrompt, packName) {
    try {
      // no names given: the manager's own list, a street full of things (`spaice_sync.DEFAULT_ITEM_NAMES`)
      const prompt = String(itemsPrompt || world.colabItemPromptDraft || '').trim();
      if (prompt) world.colabItemPromptDraft = prompt;
      CBM.toast('🧩 Building Miscellaneous Object / Agent Item Pack Colab GPU workspace…');
      const r = await CBM.api('/api/world-hub/spaice', {
        sub_action: 'dispatch_colab_items',
        items_prompt: prompt,
        pack_name: packName || 'custom_agent_items',
      });
      if (r && r.ok) {
        if (r.colab_url) world.colabItemPackUrl = r.colab_url;
        paintWorldSidebar(world.detailEl);
        CBM.toast(`✅ Item Pack Colab ready (${(r.items || []).length} objects) — opening Colab!`);
        if (r.colab_url) window.open(r.colab_url, '_blank', 'noopener');
      }
    } catch (e) {
      CBM.toast(e.message || 'Item Pack Colab dispatch failed');
    }
  }

  async function pullColabWorldOutputs() {
    try {
      CBM.toast('📥 Pulling & merging Colab GPU 3D world patches from Drive SpAIce/colab_outputs…');
      const r = await CBM.api('/api/world-hub/spaice', { sub_action: 'pull_colab' });
      if (r && r.ok) {
        if (r.world) syncFromOfficeData({ world: r.world });
        clearEarthCache();
        await streamEarthAroundCamera(true);
        paintWorldSidebar(world.detailEl);
        CBM.toast(`✅ Merged ${r.patches_merged || 0} Colab patches (${r.chunks_merged || 0} chunks · ${r.buildings_added || 0} buildings · ${r.props_added || 0} props) · ${r.packs_synced || 0} world packs fetched`);
        if (r.packs_refused && r.packs_refused.length) {
          CBM.toast(`⚠️ Not fetched whole, so left out: ${r.packs_refused.join(', ')}. The pack in use was kept; pull again.`);
        }
      }
    } catch (e) {
      CBM.toast(e.message || 'Pull from Colab failed');
    }
  }

  async function syncSpaiceAll() {
    try {
      CBM.toast('🔄 Syncing SpAIce GitHub repo & Google Drive (weights, replay buffers, telemetry & backups)…');
      const r = await CBM.api('/api/world-hub/spaice', { sub_action: 'sync_all' });
      if (r && r.ok) {
        CBM.toast(`✅ Synced SpAIce GitHub (${(r.github && r.github.head) || 'main'}) & Google Drive!`);
      }
    } catch (e) {
      CBM.toast(e.message || 'SpAIce sync failed');
    }
  }

  function agoText(at) {
    const s = Math.max(0, Math.round(Date.now() / 1000 - at));
    return s < 90 ? 'just now' : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`;
  }

  // What `name` is saying right now in a conversation that is being played, or ''. Each line of a
  // conversation is shown for `line_s` seconds, in order, from when this page first saw it.
  function spokenLineNow(name) {
    const nowS = Date.now() / 1000;
    for (let i = world.conversations.length - 1; i >= 0; i--) {
      const c = world.conversations[i];
      const seen = world.talkSeen[c.id];
      if (!seen || !Array.isArray(c.lines)) continue;
      const k = Math.floor((nowS - seen) / (c.line_s || 5));
      if (k >= 0 && k < c.lines.length && c.lines[k].who === name) return c.lines[k].say;
    }
    for (let i = world.ownerTalk.length - 1; i >= 0; i--) {
      const m = world.ownerTalk[i];
      const seen = world.ownerTalkSeen[m.id];
      if (m.from === name && m.reply_to && seen && nowS - seen < OWNER_TALK_BUBBLE_S) return m.text;
    }
    return '';
  }

  // ---- Walking up to an agent and talking to it -------------------------------------------------
  // The Owner's character (or the agent they pilot) can speak to an agent standing within TALK_RANGE
  // metres. The line goes to that agent alone, with the place they are standing in; its answer comes back
  // through the world's state and is shown over the agent and in the Agents drawer.
  const TALK_RANGE = 14;
  const TALK_KEEP_RANGE = 45;   // agents stroll: one the Owner has started talking to stays in earshot this far
  const OWNER_TALK_BUBBLE_S = 10;

  function agentNearMe() {
    let best = null, bd = TALK_RANGE;
    for (const a of world.agents) {
      if (a.name === world.controlWho) continue;
      const d = Math.hypot(a.x - world.cam.x, a.z - world.cam.z);
      if (d < bd) { bd = d; best = a; }
    }
    if (best) return { agent: best, dist: bd };
    // nobody that close: the one the Owner was already talking to, if it has not gone far
    const kept = world.talkTo && world.talkTo !== world.controlWho && world.agents.find((a) => a.name === world.talkTo);
    const kd = kept ? Math.hypot(kept.x - world.cam.x, kept.z - world.cam.z) : Infinity;
    return kd < TALK_KEEP_RANGE ? { agent: kept, dist: kd } : null;
  }

  // Where an agent is, in words, for the line that tells it the Owner walked up.
  function placeOf(name) {
    const sit = (world.awareness && world.awareness[name]) || {};
    return (sit.inside_space && sit.inside_space.label) || sit.city_label || 'the street';
  }

  // The "Talk to Nova" pill: there while an agent is in range, gone when nobody is.
  function updateTalkPill() {
    if (!world.talkPillEl) return;
    const near = world.wardrobe ? null : agentNearMe();
    const show = !!near && near.dist < TALK_RANGE && world.drawerTab !== 'agents';
    world.talkPillEl.style.display = show ? 'block' : 'none';
    if (show) {
      const label = `💬 Talk to ${near.agent.name}`;
      if (world.talkPillEl.textContent !== label) world.talkPillEl.textContent = label;
      world.talkPillEl.dataset.agent = near.agent.name;
    }
    // the drawer says who is in range; keep it true as people walk about
    const nearName = near ? near.agent.name : '';
    if (world.drawerTab === 'agents' && nearName !== world.talkNearShown) refreshAgentsDrawer();
  }

  function openTalk(name) {
    const near = agentNearMe();
    world.talkTo = name || (near ? near.agent.name : '');
    if (world.drawerTab !== 'agents') { world.drawerTab = 'agents'; paintDrawer(); } else refreshAgentsDrawer(true);
    if (world.talkInpEl && world.talkTo) setTimeout(() => world.talkInpEl && world.talkInpEl.focus(), 30);
  }

  async function sayToAgent() {
    const near = agentNearMe();
    const text = (world.talkText || '').trim();
    if (!text || world.talkBusy) return;
    if (!near) { CBM.toast('Walk up to an agent first'); return; }
    const name = near.agent.name;
    world.talkTo = name;
    world.talkBusy = true;
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'talk', agent: name, text, place: placeOf(name) });
      world.talkText = '';
      if (world.talkInpEl) world.talkInpEl.value = '';
      if (r && r.item) {
        world.ownerTalk = world.ownerTalk.concat([r.item]);
        world.ownerTalkSeen[r.item.id] = Date.now() / 1000;
      }
      CBM.toast(`${name} heard you`);
    } catch (e) { CBM.toast(e.message || 'Could not say that'); }
    world.talkBusy = false;
    refreshAgentsDrawer(true);
  }

  // What the Agents drawer shows besides the box to type in: the talk with the Owner, how the agents get on,
  // and what was overheard in town. Built apart from the box so that it can be renewed while the Owner types.
  function agentsDrawerBody(boxStyle) {
    const near = agentNearMe();
    world.talkNearShown = near ? near.agent.name : '';
    const lines = (world.ownerTalk || []).slice(-6);
    return [
      h('div', { style: 'font-size:11px;color:#94a3b8;margin:0 0 7px' },
        near ? `${near.agent.emoji || ''} ${near.agent.name} is ${Math.max(1, Math.round(near.dist))} m away, at ${placeOf(near.agent.name)}.`
          : 'Nobody is within talking distance. Walk up to an agent, or go to one:'),
      near ? null : h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:8px' },
        ...world.agents.filter((a) => a.name !== world.controlWho).map((a) => h('button', {
          class: 'small', style: 'border-radius:999px',
          title: `${Math.round(Math.hypot(a.x - world.cam.x, a.z - world.cam.z))} m away`,
          onclick: () => { teleportTo(a.x + 1.6, a.z + 1.6, a.name); world.talkTo = a.name; refreshAgentsDrawer(true); },
        }, `${a.emoji || ''} ${a.name} · ${Math.round(Math.hypot(a.x - world.cam.x, a.z - world.cam.z))} m`))),
      lines.length ? h('div', { style: boxStyle + ';border-color:rgba(125,211,252,.35)' },
        ...lines.map((m) => h('div', { style: 'font-size:11.5px;line-height:1.45;margin-bottom:3px' },
          h('span', { style: `font-weight:700;color:${m.reply_to ? '#7dd3fc' : '#fbbf24'}`, text: m.reply_to ? `${m.from}: ` : `You → ${m.to}: ` }),
          h('span', { style: 'color:#e2e8f0', text: m.text }))),
        lines[lines.length - 1].reply_to ? null : h('div', { style: 'font-size:10.5px;color:#94a3b8;font-style:italic', text: `${lines[lines.length - 1].to} is thinking…` })) : null,
      relationshipsCard(boxStyle),
      conversationsCard(boxStyle),
    ];
  }

  // Renew the Agents drawer. While the Owner is typing, only the part below the box is replaced.
  function refreshAgentsDrawer(force) {
    if (world.drawerTab !== 'agents' || !world.drawerEl) return;
    if (world.talkBodyEl && world.talkBodyEl.isConnected && (!force || document.activeElement === world.talkInpEl)) {
      world.talkBodyEl.replaceChildren(...agentsDrawerBody(world.talkBoxStyle).filter(Boolean));
      const near = agentNearMe();
      if (world.talkSendEl) world.talkSendEl.disabled = !near || world.talkBusy;
      if (world.talkInpEl) world.talkInpEl.placeholder = near ? `Say something to ${near.agent.name}…` : 'Walk up to an agent to talk…';
      return;
    }
    paintDrawer();
  }

  // A line an agent is speaking, over its name tag: light with dark text and up to three rows, so it
  // reads apart from the dark one-line bubble of an agent's passing remark.
  function drawTalkBubble(ctx, pt, text, color, dpr, HW) {
    const rows = [];
    let row = '';
    for (const wd of String(text).split(' ')) {
      if (row && (row + ' ' + wd).length > 44) { rows.push(row); row = wd; } else row = row ? row + ' ' + wd : wd;
    }
    if (row) rows.push(row);
    if (rows.length > 3) { rows.length = 3; rows[2] = rows[2].slice(0, 41) + '…'; }
    ctx.font = `600 ${Math.round(8.5 * dpr)}px ui-monospace, monospace`;
    const bw = Math.min(HW * 0.6, Math.max(...rows.map((r) => ctx.measureText(r).width)) + 14 * dpr);
    const lh = 12 * dpr, bh = rows.length * lh + 7 * dpr, top = pt.y - 11 * dpr - bh;
    ctx.fillStyle = 'rgba(254,252,232,0.96)'; ctx.fillRect(pt.x - bw / 2, top, bw, bh);
    ctx.strokeStyle = color; ctx.lineWidth = 1.5 * dpr; ctx.strokeRect(pt.x - bw / 2, top, bw, bh);
    ctx.fillStyle = '#0f172a';
    rows.forEach((r, k) => ctx.fillText(r, pt.x, top + 10.5 * dpr + k * lh));
    ctx.font = `700 ${Math.round(9 * dpr)}px ui-monospace, monospace`;
  }

  // The latest conversations agents had where they met in the world, newest first.
  const TALK_MOODS = { warm: ['#86efac', 'a good talk'], tense: ['#fca5a5', 'an argument'], plain: ['#94a3b8', ''] };
  function conversationsCard(cardS) {
    const talks = (world.conversations || []).slice(-3).reverse();
    if (!talks.length) return null;
    return h('div', { style: cardS + ';border-color:rgba(253,224,71,.3);background:rgba(253,224,71,.04)' },
      h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px' },
        h('b', { style: 'color:#fde047', text: '💬 Overheard in town' }),
        h('span', { class: 'muted', style: 'font-size:10.5px', text: 'agents talk when they meet' })),
      ...talks.map((c) => {
        const mood = TALK_MOODS[c.mood] || TALK_MOODS.plain;
        return h('div', { style: 'margin-bottom:6px;font-size:11px;line-height:1.45' },
          h('div', { style: 'color:#94a3b8;font-size:10.5px' },
            h('span', { text: `${(c.who || []).join(' & ')} at ${c.label} · ${agoText(c.at)}` }),
            mood[1] ? h('span', { style: `color:${mood[0]};font-weight:600`, text: ` · ${mood[1]}` }) : null),
          ...(c.lines || []).map((ln) => h('div', {},
            h('span', { style: 'color:#e2e8f0;font-weight:600', text: `${ln.who}: ` }),
            h('span', { style: 'color:#cbd5e1', text: ln.say }))));
      }));
  }

  // How the agents get on: each one's feelings about the others (0-100, warmest first) and what moved
  // them lately. The numbers and the words for them come from the server (cbm/relationships.py).
  const REL_COLORS = { 'close friend': '#f9a8d4', friend: '#86efac', teammate: '#cbd5e1', cool: '#fcd34d', strained: '#fca5a5' };
  function relationshipsCard(cardS) {
    const view = world.relView;
    const names = view && view.feelings ? Object.keys(view.feelings) : [];
    if (!names.length) return null;
    return h('div', { style: cardS + ';border-color:rgba(249,168,212,.3);background:rgba(249,168,212,.04)' },
      h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px' },
        h('b', { style: 'color:#f9a8d4', text: '🤝 How the agents get on' }),
        h('span', { class: 'muted', style: 'font-size:10.5px', text: '0–100 · 68 is neutral' })),
      ...names.map((a) => h('div', { style: 'font-size:11px;margin-bottom:2px;display:flex;flex-wrap:wrap;gap:4px 9px' },
        h('span', { style: 'color:#e2e8f0;font-weight:600;min-width:44px', text: a }),
        ...(view.feelings[a] || []).map((f) => h('span', {
          style: `color:${REL_COLORS[f.band] || '#cbd5e1'}`,
          title: `${a} feels about ${f.name}: ${f.value} (${f.band})`,
          text: `${f.name} ${f.value}${f.band === 'teammate' ? '' : ' · ' + f.band}`,
        })))),
      (view.recent || []).length
        ? h('div', { style: 'margin-top:5px;padding-top:5px;border-top:1px solid var(--line);font-size:10.5px;color:#94a3b8;line-height:1.5' },
          ...view.recent.slice(0, 5).map((e) => h('div', {},
            h('span', { style: `color:${e.delta > 0 ? '#86efac' : '#fca5a5'};font-weight:600`, text: `${e.a} → ${e.b} ${e.delta > 0 ? '+' : ''}${e.delta}` }),
            h('span', { text: ` · ${e.why} · ${agoText(e.at)}` }))))
        : h('div', { class: 'muted', style: 'margin-top:4px;font-size:10.5px', text: 'Nothing has moved them yet. Chats, replies, likes, gifts, shared work, votes and time in the same place do.' }));
  }

  function paintWorldSidebar(detailEl) {
    const box = detailEl || world.detailEl;
    if (!box || !box.isConnected) return;
    if (document.activeElement && box.contains(document.activeElement) &&
        (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'SELECT' || document.activeElement.tagName === 'TEXTAREA')) {
      return;
    }
    const cardS = 'padding:10px 12px;border-radius:10px;background:rgba(255,255,255,.03);border:1px solid var(--line);margin-bottom:9px;font-size:12px';
    const inpS = 'width:100%;padding:6px 8px;border-radius:7px;background:var(--bg);color:var(--fg);border:1px solid var(--line);font-size:12px';

    const agentSel = h('select', {
      style: inpS + ';margin-bottom:7px',
      onchange: (e) => {
        world.controlWho = e.target.value;
        if (world.controlWho !== 'Owner') {
          const ag = world.agents.find((a) => a.name === world.controlWho);
          if (ag) { world.cam.x = ag.x; world.cam.z = ag.z + 2; }
        }
        CBM.toast(`Controlling: ${world.controlWho}`);
        paintWorldSidebar(box);
      },
    },
      h('option', { value: 'Owner', selected: world.controlWho === 'Owner', text: '👤 Owner (Free Roam)' }),
      ...AGENT_NAMES.map((nm) => {
        const ag = world.agents.find((a) => a.name === nm);
        return h('option', { value: nm, selected: world.controlWho === nm, text: `🕹 ${nm}${ag ? ' · Lv.' + (ag.level || 1) + ' ($' + (ag.credits || 250) + ')' : ''}` });
      }));

    const camBtn = (mode, lbl) => h('button', {
      class: 'small' + (world.camMode === mode ? ' primary' : ''),
      onclick: () => { cycleCamMode(mode); paintWorldSidebar(box); },
    }, lbl);

    const flyInp = h('input', {
      style: inpS + ';margin-bottom:6px',
      value: world.sidebarFlyDraft || '',
      placeholder: 'Fly to US City or Landmark (e.g. Times Square)…',
      oninput: (e) => { world.sidebarFlyDraft = e.target.value; },
      onkeydown: (e) => { if (e.key === 'Enter' && flyInp.value.trim()) flyToUsLocation(flyInp.value.trim()); },
    });

    const bKindSel = h('select', { style: inpS + ';margin-bottom:6px' },
      h('option', { value: 'data_center', text: '🖥️ AI Data Center' }),
      h('option', { value: 'emergency_hq', text: '🚓 Emergency Services HQ' }),
      h('option', { value: 'maker_lab', text: '🔬 ScrapWired Maker Lab' }),
      h('option', { value: 'arcade_lounge', text: '🕹️ Neon Cyber Arcade' }),
      h('option', { value: 'rooftop_cafe', text: '☕ Skybridge Espresso Club' }),
      h('option', { value: 'solar_hub', text: '☀️ Microgrid Solar Array' }));

    const cg = world.commonGoal || {};
    const cgPct = Math.min(100, Math.round(((cg.progress_xp || 0) / Math.max(1, cg.target_xp || 500)) * 100));
    const openMissions = (world.missions || []).filter((m) => m.status !== 'completed');

    box.replaceChildren(
      h('div', { style: 'padding:11px 13px;overflow-y:auto;height:100%' },
        h('div', { style: 'display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px' },
          h('div', {},
            h('div', { style: 'font-weight:800;font-size:13.5px', text: '🌍 3D World Controls' }),
            h('div', { class: 'muted', style: 'font-size:11px', text: '1-finger orbit/tilt (a swipe glides on) · 2-finger pinch zoom & pan · double-tap closer · ⛶ full screen · Thumbstick/WASD move (held right over: sprint) · Shift sprint · Z walk · X crouch · Space jump · O wardrobe · walk right up to an object and press its (i) to read what it is' })),
          h('button', { class: 'small', onclick: returnToOfficeDoor }, '🏢 Office')),

        h('div', { style: cardS },
          h('div', { style: 'font-weight:700;margin-bottom:5px;color:#38bdf8', text: '🕹 Pilot & Camera POV' }),
          agentSel,
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:7px' },
            camBtn('fpv', '👁 1st'),
            camBtn('third', '🎥 3rd'),
            camBtn('dog', '🐕 Dog'),
            camBtn('explorer', '🧭 Explorer')),
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
            h('button', { class: 'small' + (world.wardrobe ? ' primary' : ''), onclick: () => { if (world.wardrobe) closeWardrobe(); else openWardrobe(); paintWorldSidebar(box); } }, '👕 Wardrobe'),
            h('button', { class: 'small' + (world.crouchOn ? ' primary' : ''), onclick: () => { world.crouchOn = !world.crouchOn && !world.inCarId && !world.wardrobe; paintWorldSidebar(box); } }, '🧎 Crouch'),
            h('button', { class: 'small', onclick: () => { toggleCar(); paintWorldSidebar(box); } }, world.inCarId ? '🚶 Exit Car' : '🚗 Drive Car'),
            h('button', { class: 'small', onclick: () => { repairAllWorldDamage(); paintWorldSidebar(box); } }, '🔧 Repair Damage'),
            h('button', { class: 'small', onclick: interactNearby }, '✨ Interact'),
            h('button', { class: 'small', onclick: cycleWeather }, winterNow().on ? `❄️ SNOW · ${(world.weather || 'sunny').toUpperCase()}` : `🌤️ ${(world.weather || 'sunny').toUpperCase()}`),
            h('button', { class: 'small', onclick: () => { toggleAutonomy(); setTimeout(() => paintWorldSidebar(box), 220); } }, world.autonomy ? '🧠 Sim: ON' : '🧠 Sim: OFF'),
            h('button', { class: 'small', onclick: triggerSimStep }, '⚡ Step Sim'),
            h('button', { class: 'small' + (world.townHidden ? ' primary' : ''), title: townButtonTitle(), onclick: () => { setTownHidden(!world.townHidden); paintWorldSidebar(box); } }, townButtonText()),
            h('button', { class: 'small' + (world.gridShown ? ' primary' : ''), title: GRID_BUTTON_TITLE, onclick: () => { setGridShown(!world.gridShown); paintWorldSidebar(box); } }, gridButtonText()),
            h('button', { class: 'small', title: 'The sounds of the town: engines, footsteps, birds, rain', onclick: () => { setTownSound(!townSoundOn()); paintWorldSidebar(box); } }, townSoundOn() ? '🔊 Sound: ON' : '🔇 Sound: OFF'))),

        (() => {
          const panM = Math.round(Math.hypot(world.panOffset.x, world.panOffset.z));
          const tiltDeg = Math.round((-world.cam.pitch * 180) / Math.PI);
          const zoomLbl = world.zoomDist < 1.25 ? '0m (Eye)' : `${Math.round(world.zoomDist)}m`;
          return h('div', { style: cardS + ';border-color:rgba(56,189,248,.32)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:6px' },
              h('b', { style: 'color:#38bdf8', text: '🧭 Pan · Zoom · Tilt Navigation' }),
              h('span', { class: 'muted', style: 'font-size:10.5px', text: `Zoom ${zoomLbl} · Tilt ${tiltDeg}°${panM ? ' · Pan ' + panM + 'm' : ''}` })),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px' },
              h('button', { class: 'small' + (world.navMode === 'orbit' ? ' primary' : ''), onclick: () => { setNavMode('orbit'); paintWorldSidebar(box); } }, '🔄 Drag: Orbit & Tilt'),
              h('button', { class: 'small' + (world.navMode === 'pan' ? ' primary' : ''), onclick: () => { setNavMode('pan'); paintWorldSidebar(box); } }, '✋ Drag: Pan Map'),
              h('button', { class: 'small', onclick: () => { recenterCamera(true); paintWorldSidebar(box); } }, '🎯 Recenter'),
              panM > 2 ? h('button', { class: 'small primary', onclick: () => { movePilotToPanFocus(); paintWorldSidebar(box); } }, '📍 Move Pilot Here') : null),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px' },
              h('button', { class: 'small', onclick: () => { zoomByFactor(0.75); paintWorldSidebar(box); } }, '🔍＋ Zoom In'),
              h('button', { class: 'small', onclick: () => { zoomByFactor(1.33); paintWorldSidebar(box); } }, '🔍－ Zoom Out'),
              h('button', { class: 'small', onclick: () => { setZoomDist(6.8); paintWorldSidebar(box); } }, '6m Street'),
              h('button', { class: 'small', onclick: () => { setZoomDist(36); paintWorldSidebar(box); } }, '36m Block'),
              h('button', { class: 'small', onclick: () => { setZoomDist(150); paintWorldSidebar(box); } }, '150m City')),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px' },
              h('button', { class: 'small', onclick: () => { adjustTilt(0.18); paintWorldSidebar(box); } }, '⬆️ Tilt Up'),
              h('button', { class: 'small', onclick: () => { adjustTilt(-0.18); paintWorldSidebar(box); } }, '⬇️ Tilt Down'),
              h('button', { class: 'small', onclick: () => { ensureOrbitForPan(); world.cam.pitch = -0.24; paintWorldSidebar(box); } }, '14° Chase'),
              h('button', { class: 'small', onclick: () => { if (world.zoomDist < 16) setZoomDist(24); world.cam.pitch = -0.78; paintWorldSidebar(box); } }, '45° Iso'),
              h('button', { class: 'small', onclick: () => { if (world.zoomDist < 42) setZoomDist(75); world.cam.pitch = -1.44; paintWorldSidebar(box); } }, '83° Top-Down')),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
              h('button', { class: 'small', onclick: () => { panWorldStep(0, -1); paintWorldSidebar(box); } }, '⬅️ Pan W'),
              h('button', { class: 'small', onclick: () => { panWorldStep(1, 0); paintWorldSidebar(box); } }, '⬆️ Pan N'),
              h('button', { class: 'small', onclick: () => { panWorldStep(-1, 0); paintWorldSidebar(box); } }, '⬇️ Pan S'),
              h('button', { class: 'small', onclick: () => { panWorldStep(0, 1); paintWorldSidebar(box); } }, '➡️ Pan E'),
              h('button', { class: 'small', onclick: () => { world.cam.yaw += Math.PI / 4; paintWorldSidebar(box); } }, '↺ Rotate 45°'),
              h('button', { class: 'small', onclick: () => { world.cam.yaw -= Math.PI / 4; paintWorldSidebar(box); } }, '↻ Rotate 45°')));
        })(),

        (() => {
          const tpCard = getEffectiveTerrainParams();
          const curRelY = getTerrainHeight(world.cam.x, world.cam.z);
          const curAslM = Math.round((Number(tpCard.base_asl_m) || 18) + curRelY);
          const curGrade = getTerrainGradePct(world.cam.x, world.cam.z, world.cam.yaw);
          const curPreset = world.sceneryOverride || 'auto_regional';
          const curRelief = Number(world.terrainReliefScale ?? 1.0);
          const presets = (world.sceneryPresets && world.sceneryPresets.length) ? world.sceneryPresets : [
            { id: 'auto_regional', label: '🧭 Auto Regional Landscape (GPS Matched)' },
            { id: 'rolling_hill_country', label: '🤠 Rolling Hill Country & Limestone Valleys' },
            { id: 'alpine_mountain_pass', label: '🏔️ Alpine Mountain Pass & Snowy Ridges' },
            { id: 'california_coastal_hills', label: '☀️ Golden Coastal Hills & Ocean Bluffs' },
            { id: 'pacific_forest_ridge', label: '🌲 Evergreen Forest Ridges & Fjord Hills' },
            { id: 'desert_canyon_mesa', label: '🌵 Red-Rock Canyon, Washes & Mesas' },
            { id: 'coastal_bay_bluffs', label: '🌴 Subtropical Coastal Bay & Causeways' },
            { id: 'urban_harbor_terraces', label: '🗽 Harbor Terraces & River Palisades' },
            { id: 'heartland_river_valley', label: '🌾 Prairie Bluffs & Great Lakes Valley' },
          ];
          return h('div', { style: cardS + ';border-color:rgba(163,230,53,.42);background:rgba(163,230,53,.05)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px' },
              h('b', { style: 'color:#bef264', text: '⛰️ Landscape Scenery & 3D Ground Elevation' }),
              h('span', { class: 'muted', style: 'font-size:10.5px', text: `Elev ${curAslM}m ASL · Road Grade ${curGrade > 0 ? '+' + curGrade : curGrade}%` })),
            h('select', {
              style: inpS + ';margin-bottom:6px',
              onchange: (e) => setWorldScenery(e.target.value, curRelief),
            }, ...presets.map((p) => h('option', { value: p.id, selected: p.id === curPreset, text: p.label }))),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:5px' },
              ...[
                ['0x Flat', 0.0],
                ['1.0x Realistic', 1.0],
                ['1.6x Dramatic Hills', 1.6],
                ['2.2x Alpine Ridges', 2.2],
              ].map(([lbl, sc]) => h('button', {
                class: 'small' + (Math.abs(curRelief - sc) < 0.12 ? ' primary' : ''),
                onclick: () => setWorldScenery(curPreset, sc),
              }, lbl))),
            h('div', { class: 'muted', style: 'font-size:10.5px' },
              `Seamless 32x32 3D ground heightfields · Hillside-pitched roads, sidewalks & guardrails · Relief ±${Math.round(Number(tpCard.amp) || 12)}m`));
        })(),

        (() => {
          const bst = world.worldBuildStats || {};
          const corpsCount = (world.builderSquad || []).length || 12;
          const totalLocalBuilders = 4 + corpsCount;
          const swarmOn = !world.rulesets || world.rulesets.max_swarm_builders !== false;
          const recentActs = Array.isArray(bst.last_wave_actions) ? bst.last_wave_actions.slice(-3) : [];
          return h('div', { style: cardS + ';border-color:rgba(56,189,248,.42);background:rgba(56,189,248,.05)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;gap:6px' },
              h('b', { style: 'color:#7dd3fc', text: `👷 3D World Builders (${totalLocalBuilders} builders · ${(bst.capacity && bst.capacity.total) || bst.wave_jobs || totalLocalBuilders} jobs a wave)` }),
              h('span', { style: 'font-size:10.5px;color:#4ade80;font-weight:700', text: swarmOn ? '● SWARM ACTIVE' : '○ PAUSED' })),
            h('div', { style: 'font-size:11px;color:#cbd5e1;margin-bottom:6px' },
              `Built: ${(world.buildings || []).length} walk-in 3D buildings · ${Object.keys(world.buildingUpgrades || {}).length} Lv.2–5 upgrades · ${(world.cityProps || []).length} streetscape/greenery props · ${bst.chunks_detailed || 0} detailed chunks`),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px' },
              h('button', { class: 'small primary', onclick: () => triggerSwarmBuildWave(0) }, `⚡ Build Wave Now (${(bst.capacity && bst.capacity.total) || totalLocalBuilders} jobs)`),
              h('button', { class: 'small' + (swarmOn ? ' primary' : ''), onclick: () => triggerSwarmBuildWave(8, !swarmOn) },
                swarmOn ? '🧠 Auto-Build Swarm: ON' : '🧠 Auto-Build Swarm: OFF')),
            h('div', { class: 'muted', style: 'font-size:10.5px;margin-bottom:6px' },
              `Kerbside cars: ${bst.vehicles_placed || 0} · interior pieces fitted: ${bst.interior_pieces || 0}. `
              + (bst.capacity ? `Jobs a wave follow the agent limits: ${bst.capacity.why}. ` : '')
              + 'The builders are scripted: they call no model and use no API credit.'),
            ...(recentActs.map((ln) => h('div', { style: 'font-size:10.5px;color:#93c5fd;padding:2px 0;border-top:1px solid rgba(255,255,255,.06)', text: ln }))),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-top:7px;padding-top:6px;border-top:1px solid rgba(255,255,255,.08)' },
              h('button', { class: 'small primary', onclick: () => dispatchColabWorldJob(3, '') }, '🚀 Send Job to Colab GPU (All)'),
              h('button', { class: 'small', onclick: pullColabWorldOutputs }, '📥 Pull Colab GPU World'),
              h('button', { class: 'small', onclick: syncSpaiceAll }, '🔄 Sync SpAIce (GitHub + Drive)'),
              world.colabLastUrl ? h('a', { href: world.colabLastUrl, target: '_blank', rel: 'noopener', class: 'small', style: 'color:#fde047;text-decoration:none;padding:4px 8px;border:1px solid rgba(253,224,71,.45);border-radius:6px' }, '▶ Open in Google Colab ↗') : null),
            (() => {
              const stVal = world.colabStatePick || 'alabama';
              const wsMap = world.colabWorkspaces || {};
              const stChoices = [
                ['alabama', 'Alabama'], ['florida', 'Florida'], ['georgia', 'Georgia'],
                ['texas', 'Texas'], ['california', 'California'], ['new-york', 'New York'],
                ['north-carolina', 'North Carolina'], ['south-carolina', 'South Carolina'], ['tennessee', 'Tennessee'],
                ['washington', 'Washington'], ['colorado', 'Colorado'], ['illinois', 'Illinois'],
                ['massachusetts', 'Massachusetts'], ['virginia', 'Virginia'], ['arizona', 'Arizona'],
                ['nevada', 'Nevada'], ['ohio', 'Ohio'], ['pennsylvania', 'Pennsylvania'],
                ['michigan', 'Michigan'], ['louisiana', 'Louisiana'], ['mississippi', 'Mississippi'],
                ['us-major-cities', '20 Major US Cities Only'],
              ];
              const stInp = h('input', {
                style: inpS + ';flex:1;min-width:120px',
                list: 'spaice-us-states-list',
                value: stVal,
                placeholder: 'Enter US state (e.g. alabama, texas)…',
                oninput: (e) => { world.colabStatePick = e.target.value; },
                onkeydown: (e) => { if (e.key === 'Enter' && stInp.value.trim()) dispatchColabWorldJob(3, stInp.value.trim(), true); },
              });
              const dl = h('datalist', { id: 'spaice-us-states-list' },
                ...stChoices.map(([slug, lbl]) => h('option', { value: slug, label: lbl })));
              const wsEntries = Object.values(wsMap || {});
              return h('div', { style: 'margin-top:6px;padding-top:6px;border-top:1px dashed rgba(255,255,255,.10)' },
                dl,
                h('div', { style: 'font-size:10.5px;color:#cbd5e1;margin-bottom:4px', text: '🗺️ Build 1 State at a Time (Separate Colab Workspace):' }),
                h('div', { style: 'display:flex;gap:5px;align-items:center;flex-wrap:wrap' },
                  stInp,
                  h('button', {
                    class: 'small primary',
                    onclick: () => dispatchColabWorldJob(3, stInp.value || world.colabStatePick || 'alabama', true),
                  }, '🚀 Create State Colab Workspace')),
                wsEntries.length ? h('div', { style: 'display:flex;flex-wrap:wrap;gap:4px;margin-top:5px' },
                  ...wsEntries.slice(-5).map((ws) => h('a', {
                    href: ws.colab_url, target: '_blank', rel: 'noopener', class: 'small',
                    style: 'color:#86efac;text-decoration:none;padding:3px 7px;border:1px solid rgba(74,222,128,.40);border-radius:6px;font-size:10.5px',
                  }, `▶ ${ws.target_state || 'Colab'} ↗`))) : null,
                (() => {
                  const itemInp = h('textarea', {
                    rows: 2,
                    placeholder: 'e.g. solar drone dock, roadside taco stand, retro phone booth, park fountain, ev scooter rack',
                    style: 'width:100%;box-sizing:border-box;margin-top:7px;background:#0f172a;color:#e2e8f0;border:1px solid rgba(167,139,250,.45);border-radius:6px;padding:5px 7px;font-size:11px;resize:vertical',
                    oninput: (ev) => { world.colabItemPromptDraft = ev.target.value; },
                  });
                  itemInp.value = world.colabItemPromptDraft || '';
                  return h('div', { style: 'margin-top:6px;padding-top:6px;border-top:1px dashed rgba(167,139,250,.3)' },
                    h('div', { style: 'font-size:10.5px;color:#c4b5fd;font-weight:600', text: '🧩 Miscellaneous Objects & Agent Item Pack Colab' }),
                    itemInp,
                    h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-top:5px;align-items:center' },
                      h('button', {
                        class: 'small primary',
                        onclick: () => dispatchColabItemPack(itemInp.value, 'custom_agent_items'),
                      }, '🧩 Build Item Pack in Colab'),
                      world.colabItemPackUrl ? h('a', {
                        href: world.colabItemPackUrl, target: '_blank', rel: 'noopener', class: 'small',
                        style: 'color:#c4b5fd;text-decoration:none;padding:3px 7px;border:1px solid rgba(167,139,250,.45);border-radius:6px;font-size:10.5px',
                      }, '▶ Open Item Pack Colab ↗') : null));
                })());
            })());
        })(),

        (() => {
          const stInfo = world.storageInfo || {};
          const hw = stInfo.hardware_streamer || {};
          const wdb = stInfo.world_db || {};
          const bc = world.browserCacheStats || {};
          const bcMb = ((bc.bytes || 0) / (1024 * 1024)).toFixed(2);
          const bioLbl = (world.activeBiome && world.activeBiome.label) || '🌴 Subtropical Coastal & Gulf';
          const wxLbl = (world.liveWeather && world.liveWeather.condition_label) || `${(world.weather || 'clear').toUpperCase()} Sky`;
          return h('div', { style: cardS + ';border-color:rgba(74,222,128,.38);background:rgba(74,222,128,.04)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;gap:6px' },
              h('b', { style: 'color:#4ade80', text: '⚡ US Biome, Browser Cache & D:\\ CPU/RAM Streamer' }),
              h('span', { class: 'muted', style: 'font-size:10.5px', text: `${bc.lastStreamMs || 0}ms · ${world.deliveryMode === 'ultra' ? 'ULTRA' : 'FAST'}` })),
            h('div', { style: 'font-size:11px;color:#86efac;font-weight:600;margin-bottom:2px', text: bioLbl }),
            h('div', { style: 'font-size:11px;color:#bae6fd;margin-bottom:5px', text: `🌦️ ${wxLbl}` }),
            h('div', { style: 'font-size:10.5px;color:#cbd5e1;line-height:1.45;margin-bottom:6px' },
              `Browser IndexedDB: ${bc.chunks || 0} chunks (${bcMb} MB · ${bc.hits || 0} hits) · PC Streamer: ${hw.worker_threads || '--'} CPU threads · Hot RAM ${hw.chunks_in_ram || 0} chunks (${hw.ram_cache_mb || 0} MB) · D:\\ World DB: ${wdb.indexed_chunks || (stInfo.assets && stInfo.assets.chunks_cached) || 0} map chunks (${wdb.indexed_3d_buildings || 0} 3D bldgs) · GPU PBR/LOD: ${(world.renderStats && world.renderStats.drawCalls) || 0} draws (${Math.round(((world.renderStats && world.renderStats.triangles) || 0) / 1000)}k tris · LOD0:${(world.renderStats && world.renderStats.lod0Chunks) || 0} LOD1:${(world.renderStats && world.renderStats.lod1Chunks) || 0})`),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:5px' },
              h('button', { class: 'small' + (!world.orthoOverlay ? ' primary' : ''), onclick: toggleOrthoBaseLayer },
                world.orthoOverlay ? '🛰️ Ortho Overlay: ON' : '🗺️ Biome PBR Base (Fast)'),
              h('button', { class: 'small' + (world.deliveryMode === 'ultra' ? ' primary' : ''), onclick: toggleDeliveryMode },
                world.deliveryMode === 'ultra' ? '⚡ Ultra Local PC' : '🚀 Fast Live Stream'),
              h('button', { class: 'small' + (world.autoRegionalWeather ? ' primary' : ''), onclick: toggleAutoRegionalWeather },
                world.autoRegionalWeather ? '🌦️ Auto Weather: ON' : '🌤️ Auto Weather: OFF')),
            h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
              h('button', { class: 'small primary', onclick: precacheCurrentSector }, '⚡ Pre-Cache 2.56km² Sector'),
              h('button', { class: 'small', onclick: syncWorldDbToDDrive }, '🔄 Sync D:\\ World DB'),
              h('button', { class: 'small', onclick: clearBrowserWorldCache }, '🧹 Clear Browser Cache')));
        })(),

        (() => {
          const focusAg = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
          const sit = (world.awareness && world.awareness[focusAg]) || null;
          if (!sit) return null;
          const prof = sit.persona || {};
          return h('div', { style: cardS + ';border-color:rgba(74,222,128,.35);background:rgba(74,222,128,.04)' },
            h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;gap:6px' },
              h('b', { style: 'color:#86efac', text: `📡 ${focusAg} · Live Awareness` }),
              h('span', { class: 'muted', style: 'font-size:10.5px', text: `${sit.time_label || ''} · ${(sit.weather || '').toUpperCase()}` })),
            h('div', { style: 'font-size:11px;color:#7dd3fc;font-weight:600;margin-bottom:3px', text: `🎭 ${prof.archetype || ''} (${prof.style_tag || ''})` }),
            h('div', { style: 'font-size:11px;color:#cbd5e1', text: `📍 ${sit.inside_space ? sit.inside_space.label : sit.city_label}` }),
            (sit.nearby_entities || []).length ? h('div', { style: 'font-size:10.5px;color:#94a3b8;margin-top:2px', text: `👀 Radar: ${sit.nearby_entities.map((e) => e.name + ' (' + e.dist_m + 'm)').join(', ')}` }) : null,
            sit.thought ? h('div', { style: 'font-size:11px;color:#fde68a;font-style:italic;margin-top:4px', text: `💭 "${sit.thought}"` }) : null);
        })(),

        relationshipsCard(cardS),
        conversationsCard(cardS),

        h('div', { style: cardS },
          h('div', { style: 'font-weight:700;margin-bottom:5px;color:#38bdf8', text: '🌎 1:1 City / Street Address Teleport & Real Home' }),
          flyInp,
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-bottom:6px' },
            h('button', { class: 'small primary', onclick: () => flyToUsLocation(flyInp.value || 'miami', false) }, '🚶 Go to Street'),
            h('button', { class: 'small', onclick: () => buildRealLifeHomeHere({ address: flyInp.value }) }, '🏡 Build Home Here'),
            h('button', { class: 'small', onclick: () => toggleDrawer('vault') }, '💾 D:\\ Backups')),
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:4px' },
            ...[['NYC', 'times square'], ['Miami', 'miami'], ['Austin', 'austin'], ['LA', 'los angeles'], ['Tokyo', 'tokyo'], ['London', 'london']].map(([lbl, q]) =>
              h('button', { class: 'small', onclick: () => flyToUsLocation(q, false) }, lbl)),
            ...(world.realHomes || []).slice(0, 3).map((hm) =>
              h('button', { class: 'small', style: 'color:#86efac', onclick: () => flyToUsLocation(`${hm.lat}, ${hm.lon}`, false) }, `🏡 ${hm.short_address.slice(0, 14)}`)))),

        h('div', { style: cardS },
          h('div', { style: 'font-weight:700;margin-bottom:5px;color:#c084fc', text: '🏗️ Build & Space Interiors' }),
          bKindSel,
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px' },
            h('button', { class: 'small primary', onclick: () => buildNewStructure(bKindSel.value) }, '+ Build Structure'),
            h('button', { class: 'small', style: 'border-color:rgba(52,211,153,.48);color:#6ee7b7', title: 'Send agent back to nearest/current building to upgrade its 3D detail tier (Lv.1 → Lv.5)', onclick: () => improveExistingBuildingInWorld('') }, '🏛️ Improve Building (+Detail)'),
            h('button', { class: 'small', style: 'border-color:rgba(56,189,248,.48);color:#7dd3fc', onclick: () => toggleDrawer('web3') }, `⛓️ Web3 & Deeds (#${(world.web3Telemetry && world.web3Telemetry.block_height) ?? 0})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('devs') }, `🧠 AI Dev Hub (${(world.devLessons && (world.devLessons.lessons || []).length) || 6})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('arena') }, `🧰 Tools & Arena (${(world.toolCapsules && (world.toolCapsules.capsules || []).length) || 3})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('court') }, `⚖️ Court & Switches (${((world.sentinelCourt && world.sentinelCourt.waiting_docket) || []).length})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('jail') }, `🔒 Sentinel Jail (${((world.sentinelJail && world.sentinelJail.active_detainees) || []).length})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('interiors') }, `🏛️ Interiors (${(world.interiorProposals || []).filter((p) => p.status === 'open').length})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('social') }, `🌐 Social (${(world.visitors || []).length})`),
            h('button', { class: 'small', onclick: () => toggleDrawer('builder') }, '🎨 Shaders'))),

        h('div', { style: cardS },
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:4px' },
            h('b', { style: 'color:#fde68a', text: `🌟 R&D & Code Goal Stg.${cg.stage || 1}` }),
            h('span', { class: 'muted', style: 'font-size:11px', text: `${cg.progress_xp || 0}/${cg.target_xp || 500} XP (${cgPct}%)` })),
          h('div', { style: 'font-size:11.5px;margin-bottom:5px', text: cg.title || 'Codebase Bug-Hunt & Frontier R&D (Wi-Fi Spatial Sensing)' }),
          h('div', { style: 'height:6px;border-radius:999px;background:rgba(255,255,255,.08);overflow:hidden;margin-bottom:6px' },
            h('div', { style: `height:100%;width:${cgPct}%;background:linear-gradient(90deg,#38bdf8,#a855f7)` })),
          h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap;margin-bottom:7px;font-size:10px' },
            h('span', { style: 'color:#7dd3fc', text: `💻 Code Bugs: ${((cg.tracks && cg.tracks.coding && cg.tracks.coding.xp) || 0)} XP` }),
            h('span', { style: 'color:#d8b4fe', text: `· 📡 Frontier R&D: ${((cg.tracks && cg.tracks.frontier_research && cg.tracks.frontier_research.xp) || 0)} XP` })),
          h('div', { style: 'display:flex;justify-content:space-between;align-items:center;margin-bottom:5px' },
            h('b', { style: 'font-size:11.5px', text: `🎯 Coding & Frontier Missions (${openMissions.length})` }),
            h('button', { class: 'small', onclick: () => toggleDrawer('missions') }, '🔬 R&D & Bug Board')),
          ...(openMissions.slice(0, 4).map((m) => h('div', { style: 'padding:6px 0;border-top:1px solid var(--line);display:flex;justify-content:space-between;align-items:center;gap:6px' },
            h('div', {},
              h('div', { style: 'font-weight:600;font-size:11.5px', text: `${m.emoji || (m.track === 'frontier_research' ? '📡' : '🐛')} ${m.title}` }),
              h('div', { class: 'muted', style: 'font-size:10px', text: `${m.track === 'frontier_research' ? '📡 FRONTIER R&D' : '💻 CODE BUG-HUNT'} · ${(m.effort || 'medium').toUpperCase()} · +${m.reward_xp || 25} XP` })),
            h('div', { style: 'display:flex;gap:4px' },
              h('button', { class: 'small', onclick: () => teleportTo(m.x || 0, (m.z || 80) + 8, m.title) }, '📍'),
              h('button', { class: 'small primary', onclick: async () => { await completeMission(m.id); paintWorldSidebar(box); } }, '✓'))))))
      )
    );
  }

  async function refreshStandaloneWorld() {
    if (world.fetchingStandalone) return;
    world.fetchingStandalone = true;
    try {
      const r = await CBM.api('/api/office');
      if (r && r.ok) {
        world.lastOfficeData = r;
        syncFromOfficeData(r);
        paintWorldSidebar(world.detailEl);
      }
    } catch (e) {}
    finally { world.fetchingStandalone = false; }
  }

  if (window.CBM && typeof CBM.registerMode === 'function') {
    CBM.registerMode('world', {
      label: '3D World',
      badge() {
        return (world.visitors || []).length || 0;
      },
      render(main, detail) {
        world.mainEl = main;
        world.detailEl = detail;
        main.replaceChildren(mount(world.lastOfficeData || null));
        paintWorldSidebar(detail);
        refreshStandaloneWorld();
      },
      restWhenHidden: true,
      poll() {
        if (world.mainEl && world.mainEl.isConnected) refreshStandaloneWorld();
      },
      resize() {
        if (!world.raf && world.canvas && world.canvas.isConnected) {
          world.raf = requestAnimationFrame(renderFrame);
        }
      },
    });
  }

  // Restore cached browser world snapshot & stats immediately on script load for <50ms zero-wait boot!
  refreshBrowserCacheStats();
  WorldBrowserCache.getMeta('world_snapshot').then((snap) => {
    if (!snap || world.lastOfficeData) return;
    if (snap.geoAnchor && !world.geoAnchor) world.geoAnchor = snap.geoAnchor;
    if (Array.isArray(snap.buildings) && !world.buildings.length) world.buildings = snap.buildings;
    if (Array.isArray(snap.cityProps) && !world.cityProps.length) world.cityProps = snap.cityProps;
    if (Array.isArray(snap.realHomes) && !world.realHomes.length) world.realHomes = snap.realHomes;
    if (Array.isArray(snap.missions) && !world.missions.length) world.missions = snap.missions;
    if (snap.commonGoal && !world.commonGoal) world.commonGoal = snap.commonGoal;
    if (snap.interiors && !Object.keys(world.interiors || {}).length) world.interiors = snap.interiors;
    if (snap.interiorStyles && !Object.keys(world.interiorStyles || {}).length) world.interiorStyles = snap.interiorStyles;
    if (snap.activeBiome) applyBiomeScenery(snap.activeBiome);
    if (snap.liveWeather) applyLiveRegionalWeather(snap.liveWeather);
    rebuildDynamicSceneObjects();
  }).catch(() => {});

  window.CBMWorld = {
    mount, syncFromOfficeData, sendAgentTo, toggleFullscreen,
    enterFromOfficeDoor, returnToOfficeDoor, buildNewStructure,
    improveExistingBuildingInWorld, spawnCityProp, applyShader, completeMission,
    shareOutingReport, switchControlledCareer, triggerSimStep,
    toggleAutonomy, interactNearby, cycleWeather, toggleAutoRegionalWeather,
    toggleOrthoBaseLayer, toggleDeliveryMode, precacheCurrentSector,
    syncWorldDbToDDrive, clearBrowserWorldCache, paintWorldSidebar,
    setNavMode, setZoomDist, zoomByFactor, panWorldByPixels, panWorldStep,
    adjustTilt, cycleTiltPreset, recenterCamera, movePilotToPanFocus,
    getTerrainHeight, getWorldStats, showTownAtHour, setTownSound, setWorldScenery, triggerSwarmBuildWave,
    dispatchColabWorldJob, dispatchColabItemPack, pullColabWorldOutputs, syncSpaiceAll,
    openWardrobe, closeWardrobe, setWardrobeTab,
    getLook: () => lookFor(world.controlWho),
    setLook: (look) => { const worn = setLook(world.controlWho, look); if (world.wardrobe) { world.wardrobe.look = worn; paintWardrobe(); } return worn; },
  };
})();
