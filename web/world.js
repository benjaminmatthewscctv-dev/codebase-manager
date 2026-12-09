'use strict';
/* Dispatch 3D World (web/world.js): Realistic First-Person WebGL Sims-style open world.
   Zero external libraries — runs at 60 FPS on desktop browsers & Android WebView.
   Includes Office HQ, Agent Homes, CyberMart Store, IronWorks Gym, SunDeck Pool,
   drivable 3D cars, living agents that roam/visit locations and auto-return to Office HQ on jobs. */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;

  const AGENT_NAMES = ['Atlas', 'Nova', 'Koda', 'Vega'];
  const AGENT_RGB = [
    [0.35, 0.65, 1.0],
    [0.64, 0.44, 0.97],
    [0.25, 0.73, 0.31],
    [0.85, 0.47, 0.34],
  ];
  const AGENT_HEX = ['#58a6ff', '#a371f7', '#3fb950', '#d97757'];

  const ZONES = [
    { id: 'office', label: '🏢 Dispatch Office HQ', short: '🏢 Office', x: 0, z: 0, col: '#d97757' },
    { id: 'home', label: '🏡 Agent Homes', short: '🏡 Home', x: -32, z: 4, col: '#f59e0b' },
    { id: 'store', label: '🛒 CyberMart Store', short: '🛒 Store', x: 34, z: -14, col: '#38bdf8' },
    { id: 'gym', label: '🏋️ IronWorks Gym', short: '🏋️ Gym', x: 34, z: 22, col: '#3fb950' },
    { id: 'pool', label: '🏊 SunDeck Pool', short: '🏊 Pool', x: 0, z: 34, col: '#22d3ee' },
  ];

  // Minimal 4x4 matrix math (column-major for WebGL)
  function mat4Persp(fovRad, aspect, near, far) {
    const f = 1 / Math.tan(fovRad / 2), nf = 1 / (near - far);
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, 2 * far * near * nf, 0,
    ]);
  }
  function mat4Mul(a, b) {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
      }
    }
    return o;
  }
  function mat4View(px, py, pz, yaw, pitch) {
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const rx = cy, ry = 0, rz = -sy;
    const ux = sy * sp, uy = cp, uz = cy * sp;
    const fx = sy * cp, fy = -sp, fz = cy * cp;
    return new Float32Array([
      rx, ux, -fx, 0,
      ry, uy, -fy, 0,
      rz, uz, -fz, 0,
      -(rx * px + ry * py + rz * pz),
      -(ux * px + uy * py + uz * pz),
      (fx * px + fy * py + fz * pz),
      1,
    ]);
  }
  function mat4Model(x, y, z, sx, sy, sz, yaw) {
    const cy = Math.cos(yaw || 0), syw = Math.sin(yaw || 0);
    return new Float32Array([
      cy * sx, 0, -syw * sx, 0,
      0, sy, 0, 0,
      syw * sz, 0, cy * sz, 0,
      x, y, z, 1,
    ]);
  }

  // Unit cube geometry (position + normal + uv)
  function buildCubeGeo() {
    const p = [], n = [], u = [];
    const faces = [
      { n: [0, 0, 1], v: [[-.5, -.5, .5], [.5, -.5, .5], [.5, .5, .5], [-.5, .5, .5]] },
      { n: [0, 0, -1], v: [[.5, -.5, -.5], [-.5, -.5, -.5], [-.5, .5, -.5], [.5, .5, -.5]] },
      { n: [0, 1, 0], v: [[-.5, .5, .5], [.5, .5, .5], [.5, .5, -.5], [-.5, .5, -.5]] },
      { n: [0, -1, 0], v: [[-.5, -.5, -.5], [.5, -.5, -.5], [.5, -.5, .5], [-.5, -.5, .5]] },
      { n: [1, 0, 0], v: [[.5, -.5, .5], [.5, -.5, -.5], [.5, .5, -.5], [.5, .5, .5]] },
      { n: [-1, 0, 0], v: [[-.5, -.5, -.5], [-.5, -.5, .5], [-.5, .5, .5], [-.5, .5, -.5]] },
    ];
    const tri = [0, 1, 2, 0, 2, 3];
    const uvs = [[0, 1], [1, 1], [1, 0], [0, 0]];
    faces.forEach((f) => {
      tri.forEach((idx) => {
        p.push(...f.v[idx]);
        n.push(...f.n);
        u.push(...uvs[idx]);
      });
    });
    return { pos: new Float32Array(p), norm: new Float32Array(n), uv: new Float32Array(u), count: 36 };
  }

  // Procedural realistic canvas texture generator (supports 128px balanced or 256px Ultra crisp detail)
  function makeTexture(gl, kind, ultra) {
    const S = ultra ? 256 : 128;
    const cv = document.createElement('canvas');
    cv.width = S; cv.height = S;
    const ctx = cv.getContext('2d');
    const sc = S / 128;
    ctx.scale(sc, sc);
    if (kind === 'grass') {
      ctx.fillStyle = ultra ? '#386631' : '#3d6b35'; ctx.fillRect(0, 0, 128, 128);
      const n = ultra ? 900 : 420;
      for (let i = 0; i < n; i++) {
        ctx.fillStyle = i % 3 === 0 ? 'rgba(110,178,84,0.34)' : i % 2 ? 'rgba(82,142,64,0.34)' : 'rgba(28,54,24,0.32)';
        ctx.fillRect((i * 37) % 128, (i * 61) % 128, ultra ? 2 : 3, ultra ? 5 : 6);
      }
    } else if (kind === 'road') {
      ctx.fillStyle = '#232730'; ctx.fillRect(0, 0, 128, 128);
      for (let i = 0; i < (ultra ? 520 : 260); i++) {
        ctx.fillStyle = i % 2 ? 'rgba(255,255,255,0.055)' : 'rgba(0,0,0,0.16)';
        ctx.fillRect((i * 53) % 128, (i * 29) % 128, 2, 2);
      }
      ctx.fillStyle = 'rgba(255,255,255,0.16)';
      ctx.fillRect(4, 0, 3, 128); ctx.fillRect(121, 0, 3, 128);
      ctx.fillStyle = 'rgba(250,204,21,0.82)';
      ctx.fillRect(61, 14, 6, 40);
      ctx.fillRect(61, 74, 6, 40);
    } else if (kind === 'brick') {
      ctx.fillStyle = '#7c4333'; ctx.fillRect(0, 0, 128, 128);
      ctx.fillStyle = '#382520';
      for (let y = 0; y < 128; y += 16) {
        ctx.fillRect(0, y, 128, 2);
        const off = (y / 16) % 2 ? 16 : 0;
        for (let x = off; x < 128; x += 32) {
          ctx.fillRect(x, y, 2, 16);
          if (ultra) {
            ctx.fillStyle = ((x + y) % 48 === 0) ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.07)';
            ctx.fillRect(x + 2, y + 2, 30, 14);
            ctx.fillStyle = '#382520';
          }
        }
      }
    } else if (kind === 'glass') {
      const g = ctx.createLinearGradient(0, 0, 128, 128);
      g.addColorStop(0, '#72bcf0'); g.addColorStop(0.45, '#254a72'); g.addColorStop(1, '#92d6fa');
      ctx.fillStyle = g; ctx.fillRect(0, 0, 128, 128);
      if (ultra) {
        ctx.fillStyle = 'rgba(255,255,255,0.18)';
        ctx.beginPath(); ctx.moveTo(0, 26); ctx.lineTo(54, 0); ctx.lineTo(82, 0); ctx.lineTo(0, 52); ctx.fill();
      }
      ctx.strokeStyle = 'rgba(255,255,255,0.40)'; ctx.lineWidth = 4;
      ctx.strokeRect(2, 2, 124, 124);
      ctx.beginPath(); ctx.moveTo(0, 64); ctx.lineTo(128, 64); ctx.moveTo(64, 0); ctx.lineTo(64, 128); ctx.stroke();
    } else if (kind === 'water') {
      ctx.fillStyle = '#0ea5e9'; ctx.fillRect(0, 0, 128, 128);
      ctx.strokeStyle = 'rgba(186,230,253,0.52)'; ctx.lineWidth = 2;
      for (let y = 8; y < 128; y += 16) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.bezierCurveTo(42, y - 6, 86, y + 6, 128, y); ctx.stroke();
      }
    } else if (kind === 'wood') {
      ctx.fillStyle = '#7c5538'; ctx.fillRect(0, 0, 128, 128);
      ctx.fillStyle = 'rgba(0,0,0,0.16)';
      for (let y = 0; y < 128; y += 16) ctx.fillRect(0, y, 128, 2);
    } else if (kind === 'sidewalk') {
      ctx.fillStyle = '#9aa3b2'; ctx.fillRect(0, 0, 128, 128);
      ctx.strokeStyle = 'rgba(40,48,60,0.32)'; ctx.lineWidth = 2;
      for (let x = 0; x <= 128; x += 32) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 128); ctx.stroke(); }
      for (let y = 0; y <= 128; y += 32) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(128, y); ctx.stroke(); }
    } else if (kind === 'skyline') {
      ctx.fillStyle = '#182234'; ctx.fillRect(0, 0, 128, 128);
      for (let y = 6; y < 122; y += 14) {
        for (let x = 6; x < 122; x += 14) {
          const lit = ((x * 7 + y * 13) % 5) !== 0;
          ctx.fillStyle = lit ? 'rgba(186,230,253,0.78)' : 'rgba(30,41,59,0.9)';
          ctx.fillRect(x, y, 9, 9);
        }
      }
    } else {
      ctx.fillStyle = '#e2e8f0'; ctx.fillRect(0, 0, 128, 128);
    }
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, cv);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.generateMipmap(gl.TEXTURE_2D);
    return tex;
  }

  function hexToRgb01(hex) {
    const s = String(hex || '#38bdf8').replace('#', '');
    if (s.length !== 6) return [0.22, 0.74, 0.97];
    return [parseInt(s.slice(0, 2), 16) / 255, parseInt(s.slice(2, 4), 16) / 255, parseInt(s.slice(4, 6), 16) / 255];
  }

  const VS = `
    attribute vec3 aPos;
    attribute vec3 aNorm;
    attribute vec2 aUv;
    uniform mat4 uVP;
    uniform mat4 uM;
    uniform vec2 uUvScale;
    varying vec3 vNorm;
    varying vec3 vWorld;
    varying vec2 vUv;
    void main() {
      vec4 w = uM * vec4(aPos, 1.0);
      vWorld = w.xyz;
      vNorm = normalize(mat3(uM) * aNorm);
      vUv = aUv * uUvScale;
      gl_Position = uVP * w;
    }
  `;
  const FS = `
    precision mediump float;
    varying vec3 vNorm;
    varying vec3 vWorld;
    varying vec2 vUv;
    uniform sampler2D uTex;
    uniform vec3 uTint;
    uniform vec3 uSunDir;
    uniform vec3 uFogCol;
    uniform vec3 uCamPos;
    uniform float uEmit;
    uniform float uTime;
    uniform float uWave;
    uniform float uQuality;
    void main() {
      vec2 uv = vUv;
      if (uWave > 0.5) {
        uv.x += sin(vWorld.z * 0.5 + uTime * 2.2) * 0.08;
        uv.y += cos(vWorld.x * 0.5 + uTime * 1.8) * 0.08;
      }
      vec3 texCol = texture2D(uTex, uv).rgb * uTint;
      vec3 N = normalize(vNorm);
      vec3 L = normalize(uSunDir);
      vec3 V = normalize(uCamPos - vWorld);
      float diff = max(dot(N, L), 0.0);
      float hemi = N.y * 0.25 + 0.75;
      float spec = uQuality > 1.5 ? pow(max(dot(N, normalize(L + V)), 0.0), 28.0) * 0.22 : 0.0;
      float rim = uQuality > 1.5 ? pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.08 : 0.0;
      vec3 lit = texCol * (0.34 * hemi + 0.80 * diff) + vec3(spec + rim) + texCol * uEmit;
      float dist = length(uCamPos - vWorld);
      float fogRate = uQuality > 1.5 ? 0.0082 : 0.0105;
      float fog = clamp(1.0 - exp(-dist * fogRate), 0.0, 0.86);
      gl_FragColor = vec4(mix(lit, uFogCol, fog), 1.0);
    }
  `;

  function createProgram(gl) {
    const compile = (type, src) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      return sh;
    };
    const pr = gl.createProgram();
    gl.attachShader(pr, compile(gl.VERTEX_SHADER, VS));
    gl.attachShader(pr, compile(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(pr);
    return pr;
  }

  // Build static town geometry list: {x,y,z,sx,sy,sz,yaw,tex,tint,uv:[u,v],emit,wave}
  function buildTownObjects() {
    const objs = [];
    const box = (x, y, z, sx, sy, sz, tex, tint, uv, emit, yaw, wave) =>
      objs.push({ x, y, z, sx, sy, sz, tex: tex || 'plain', tint: tint || [1, 1, 1], uv: uv || [1, 1], emit: emit || 0, yaw: yaw || 0, wave: wave || 0 });

    // Ground grass expanse (140 x 140)
    box(0, -0.25, 0, 140, 0.5, 140, 'grass', [0.95, 1.0, 0.92], [28, 28]);

    // Sidewalk Boulevards & Asphalt Road Loop + Crosswalks (GTA-style city grid!)
    box(0, 0.01, 16, 92, 0.04, 11.4, 'sidewalk', [0.88, 0.90, 0.92], [20, 2]);
    box(0, 0.01, -16, 92, 0.04, 11.4, 'sidewalk', [0.88, 0.90, 0.92], [20, 2]);
    box(-18, 0.01, 0, 11.4, 0.04, 74, 'sidewalk', [0.88, 0.90, 0.92], [2, 16]);
    box(18, 0.01, 0, 11.4, 0.04, 74, 'sidewalk', [0.88, 0.90, 0.92], [2, 16]);
    box(0, 0.03, 16, 86, 0.05, 7.2, 'road', [1, 1, 1], [12, 1]);
    box(0, 0.03, -16, 86, 0.05, 7.2, 'road', [1, 1, 1], [12, 1]);
    box(-18, 0.03, 0, 7.2, 0.05, 68, 'road', [1, 1, 1], [1, 10]);
    box(18, 0.03, 0, 7.2, 0.05, 68, 'road', [1, 1, 1], [1, 10]);
    // White Zebra Crosswalk Stripes at the 4 main intersections
    for (const [ix, iz] of [[-18, 16], [18, 16], [-18, -16], [18, -16]]) {
      for (let s = -2.4; s <= 2.4; s += 1.2) {
        box(ix + s, 0.06, iz + 4.4, 0.55, 0.02, 1.8, 'plain', [0.95, 0.96, 0.98]);
        box(ix + s, 0.06, iz - 4.4, 0.55, 0.02, 1.8, 'plain', [0.95, 0.96, 0.98]);
      }
    }

    // 1. 🏢 DISPATCH OFFICE HQ (center: 0, 0)
    box(0, 0.1, 0, 16, 0.2, 14, 'plain', [0.22, 0.24, 0.28], [4, 4]); // plaza slab
    box(0, 3.2, -5.5, 14, 6.4, 1.0, 'brick', [0.92, 0.86, 0.82], [4, 2]);
    box(-6.5, 3.2, 0, 1.0, 6.4, 12, 'glass', [0.85, 0.92, 1.0], [3, 2]);
    box(6.5, 3.2, 0, 1.0, 6.4, 12, 'glass', [0.85, 0.92, 1.0], [3, 2]);
    box(0, 6.6, 0, 15.2, 0.6, 13.2, 'plain', [0.16, 0.19, 0.25]); // flat roof
    box(0, 7.3, 5.8, 7.0, 0.9, 0.4, 'plain', [0.88, 0.48, 0.34], [1, 1], 0.45); // HQ glowing sign
    // Glowing Office HQ Front Entrance Doorway (walk right in to return indoors!)
    box(-1.55, 1.55, 5.9, 0.28, 3.1, 0.35, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.55);
    box(1.55, 1.55, 5.9, 0.28, 3.1, 0.35, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.55);
    box(0, 3.05, 5.9, 3.4, 0.28, 0.38, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.65);
    box(0, 0.14, 6.6, 3.2, 0.04, 1.6, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.22); // glowing welcome mat
    // 4 Interior desks inside Office HQ
    for (const [dx, dz] of [[-3.2, -2.0], [3.2, -2.0], [-3.2, 2.6], [3.2, 2.6]]) {
      box(dx, 0.6, dz, 2.4, 0.9, 1.2, 'wood', [0.88, 0.72, 0.56]);
      box(dx, 1.35, dz - 0.2, 0.9, 0.55, 0.12, 'glass', [0.4, 0.95, 0.6], [1, 1], 0.35);
    }

    // Helper: hollow walk-in 3D room shell with doorway opening + interior floor & ceiling light
    const addRoom = (cx, cz, w, h, d, wallTex, wallTint, roofTex, roofTint, floorTint, doorSide) => {
      const t = 0.45, dw = 3.2, dh = 2.85;
      // Interior floor slab + ceiling light
      box(cx, 0.08, cz, w - 0.2, 0.16, d - 0.2, 'wood', floorTint || [0.55, 0.45, 0.36], [3, 3]);
      box(cx, h - 0.18, cz, w * 0.36, 0.12, d * 0.36, 'plain', [1.0, 0.96, 0.85], [1, 1], 0.85);
      // Roof
      box(cx, h + 0.35, cz, w + 0.9, 0.7, d + 0.9, roofTex || 'plain', roofTint || [0.22, 0.26, 0.34], [3, 2]);
      // Walls (leaving a wide walk-through doorway on doorSide: 'east' | 'west' | 'south' | 'north')
      const drawWallWithDoor = (axis, pos, span) => {
        const sideW = Math.max(0.8, (span - dw) / 2);
        const off = dw / 2 + sideW / 2;
        if (axis === 'x') {
          box(pos, h / 2, cz - off, t, h, sideW, wallTex, wallTint, [1, 2]);
          box(pos, h / 2, cz + off, t, h, sideW, wallTex, wallTint, [1, 2]);
          if (h > dh) box(pos, dh + (h - dh) / 2, cz, t, h - dh, dw, wallTex, wallTint, [1, 1]);
          // Glowing doorway trim
          box(pos, dh + 0.1, cz, t + 0.12, 0.18, dw + 0.3, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.55);
        } else {
          box(cx - off, h / 2, pos, sideW, h, t, wallTex, wallTint, [1, 2]);
          box(cx + off, h / 2, pos, sideW, h, t, wallTex, wallTint, [1, 2]);
          if (h > dh) box(cx, dh + (h - dh) / 2, pos, dw, h - dh, t, wallTex, wallTint, [1, 1]);
          box(cx, dh + 0.1, pos, dw + 0.3, 0.18, t + 0.12, 'plain', [0.22, 0.74, 0.97], [1, 1], 0.55);
        }
      };
      if (doorSide === 'east') drawWallWithDoor('x', cx + w / 2, d); else box(cx + w / 2, h / 2, cz, t, h, d, wallTex, wallTint, [3, 2]);
      if (doorSide === 'west') drawWallWithDoor('x', cx - w / 2, d); else box(cx - w / 2, h / 2, cz, t, h, d, wallTex, wallTint, [3, 2]);
      if (doorSide === 'south') drawWallWithDoor('z', cz + d / 2, w); else box(cx, h / 2, cz + d / 2, w, h, t, wallTex, wallTint, [3, 2]);
      if (doorSide === 'north') drawWallWithDoor('z', cz - d / 2, w); else box(cx, h / 2, cz - d / 2, w, h, t, wallTex, wallTint, [3, 2]);
    };

    // 2. 🏡 AGENT HOMES (hollow walk-in interiors with starter furniture!)
    for (const [hx, hz, wallTint, roofTint] of [
      [-34, -8, [0.92, 0.87, 0.78], [0.55, 0.28, 0.22]],
      [-34, 16, [0.82, 0.88, 0.94], [0.24, 0.32, 0.45]],
    ]) {
      addRoom(hx, hz, 11, 4.8, 9, 'wood', wallTint, 'brick', roofTint, [0.68, 0.54, 0.40], 'east');
      box(hx + 6.4, 0.2, hz, 2.2, 0.32, 4.6, 'wood', [0.7, 0.55, 0.4]); // front porch
      // Starter Home Interior: cozy bed, sofa, coffee table, wall TV
      box(hx - 3.2, 0.45, hz - 2.4, 2.6, 0.65, 2.0, 'plain', [0.38, 0.45, 0.82]); // bed
      box(hx - 3.2, 0.85, hz - 3.0, 2.5, 0.25, 0.55, 'plain', [0.95, 0.95, 0.98]); // pillow
      box(hx - 2.6, 0.5, hz + 2.2, 3.0, 0.85, 1.1, 'plain', [0.25, 0.55, 0.78]); // sofa
      box(hx + 0.2, 0.35, hz + 2.2, 1.4, 0.45, 0.9, 'wood', [0.62, 0.44, 0.28]); // coffee table
      box(hx - 5.1, 2.1, hz + 1.5, 0.16, 1.4, 2.6, 'glass', [0.35, 0.85, 1.0], [1, 1], 0.45); // wall TV
    }

    // 3. 🛒 CYBERMART TECH STORE (hollow walk-in interior with tech display counters!)
    addRoom(34, -14, 13, 5.6, 11, 'plain', [0.22, 0.27, 0.36], 'plain', [0.15, 0.19, 0.26], [0.26, 0.30, 0.38], 'west');
    box(27.2, 5.0, -14, 1.4, 0.7, 11.4, 'plain', [0.22, 0.75, 0.98], [1, 1], 0.55); // cyan awning
    // Interior checkout counter & 2 tech showcase tables
    box(37.5, 0.65, -14, 1.4, 1.1, 5.2, 'wood', [0.42, 0.35, 0.30]);
    box(32.5, 0.55, -16.5, 3.4, 0.9, 1.3, 'plain', [0.85, 0.88, 0.92]);
    box(32.5, 1.25, -16.5, 1.4, 0.45, 0.15, 'glass', [0.35, 0.92, 1.0], [1, 1], 0.5);
    box(32.5, 0.55, -11.5, 3.4, 0.9, 1.3, 'plain', [0.85, 0.88, 0.92]);

    // 4. 🏋️ IRONWORKS GYM (hollow walk-in interior with workout gear!)
    addRoom(34, 22, 13, 6.0, 12, 'brick', [0.45, 0.48, 0.54], 'plain', [0.18, 0.21, 0.27], [0.20, 0.22, 0.26], 'west');
    box(27.2, 5.4, 22, 1.2, 0.6, 10.0, 'plain', [0.25, 0.78, 0.38], [1, 1], 0.5);
    // Interior treadmills & weight benches
    for (const gz of [18.5, 22.0, 25.5]) {
      box(37.2, 0.32, gz, 2.4, 0.35, 1.0, 'plain', [0.16, 0.18, 0.22]);
      box(38.2, 1.05, gz, 0.25, 1.3, 0.9, 'plain', [0.25, 0.80, 0.42], [1, 1], 0.25);
    }
    box(32.0, 0.42, 22.0, 2.2, 0.5, 0.8, 'plain', [0.75, 0.22, 0.22]);

    // 5. 🏊 SUNDECK POOL & WALK-IN CABANA (south park: 0, 34)
    box(0, 0.12, 34, 22, 0.24, 15, 'plain', [0.84, 0.80, 0.72]); // stone deck
    box(0, 0.22, 34, 16, 0.12, 9.5, 'water', [0.45, 0.92, 1.0], [4, 3], 0.25, 0, 1); // shimmering animated pool
    addRoom(0, 44.5, 9.5, 3.8, 5.5, 'wood', [0.85, 0.72, 0.56], 'plain', [0.18, 0.65, 0.85], [0.78, 0.68, 0.54], 'north');
    box(0, 0.6, 46.0, 5.2, 1.0, 0.9, 'wood', [0.58, 0.40, 0.25]); // cabana bar counter

    // Palm Trees lining the GTA-style coastal boulevard + Oak park trees
    const palms = [[-11, 21.5], [11, 21.5], [-11, -21.5], [11, -21.5], [-24, 21.5], [24, 21.5], [-24, -21.5], [24, -21.5], [-10, 10.5], [10, 10.5]];
    palms.forEach(([px, pz]) => {
      box(px, 2.8, pz, 0.48, 5.6, 0.48, 'wood', [0.62, 0.48, 0.34]);
      box(px, 5.7, pz, 4.4, 0.35, 1.1, 'grass', [0.30, 0.76, 0.34], [2, 1]);
      box(px, 5.7, pz, 1.1, 0.35, 4.4, 'grass', [0.34, 0.80, 0.36], [1, 2]);
      box(px, 6.1, pz, 2.8, 0.35, 2.8, 'grass', [0.40, 0.85, 0.40], [1, 1], 0, Math.PI / 4);
    });
    const trees = [[-12, -28], [12, -28], [-24, 34], [24, 36], [-13, 34], [13, 34], [-44, 4], [44, 4]];
    trees.forEach(([tx, tz]) => {
      box(tx, 1.5, tz, 0.7, 3.0, 0.7, 'wood', [0.52, 0.36, 0.24]);
      box(tx, 3.8, tz, 3.2, 2.6, 3.2, 'grass', [0.35, 0.72, 0.38], [2, 2]);
      box(tx, 5.4, tz, 2.1, 1.5, 2.1, 'grass', [0.42, 0.82, 0.42], [2, 2]);
    });
    // Streetlights & Neon ScrapWired Boulevard Billboard
    const lamps = [[-12.5, 11.2], [12.5, 11.2], [-12.5, -11.2], [12.5, -11.2], [-12.5, 21.2], [12.5, 21.2]];
    lamps.forEach(([lx, lz]) => {
      box(lx, 2.7, lz, 0.22, 5.4, 0.22, 'plain', [0.22, 0.26, 0.32]);
      box(lx, 5.45, lz, 0.85, 0.35, 0.85, 'plain', [1.0, 0.92, 0.62], [1, 1], 0.85);
    });
    // Glowing Neon City Billboard overlooking the main intersection
    box(23.5, 4.0, -23.5, 0.45, 8.0, 0.45, 'plain', [0.24, 0.28, 0.35]);
    box(23.5, 7.6, -23.5, 8.6, 3.4, 0.38, 'plain', [0.10, 0.14, 0.22], [1, 1], 0.15, -Math.PI / 4);
    box(23.3, 7.6, -23.3, 7.8, 2.6, 0.16, 'plain', [0.95, 0.42, 0.22], [1, 1], 0.72, -Math.PI / 4);
    // Distant Downtown GTA-Style Coastal High-Rise Skyline framing the horizon!
    const skyline = [
      [-62, -62, 12, 26, 12], [-42, -66, 14, 36, 12], [-18, -68, 13, 30, 12], [16, -68, 15, 42, 13], [44, -64, 14, 28, 12], [64, -56, 12, 34, 12],
      [66, -18, 12, 32, 14], [66, 18, 13, 28, 13], [60, 56, 14, 24, 12], [-64, 52, 14, 26, 12], [-66, 6, 12, 30, 14],
    ];
    skyline.forEach(([sx, sz, sw, sh, sd]) => {
      box(sx, sh / 2, sz, sw, sh, sd, 'skyline', [0.85, 0.90, 0.98], [2, Math.max(3, Math.round(sh / 6))], 0.14);
      box(sx, sh + 0.5, sz, sw * 0.6, 1.0, sd * 0.6, 'plain', [0.18, 0.22, 0.30]);
      box(sx, sh + 1.4, sz, 0.6, 0.6, 0.6, 'plain', [1.0, 0.22, 0.25], [1, 1], 0.9); // aviation warning beacon
    });
    return objs;
  }

  const world = {
    mountEl: null,
    canvas: null,
    hudCanvas: null,
    gl: null,
    prog: null,
    geo: null,
    texs: {},
    town: buildTownObjects(),
    raf: 0,
    lastTs: 0,
    keys: {},
    lookDrag: null,
    sky: 'day', // day | sunset | night
    controlWho: 'Owner', // Owner | Atlas | Nova | Koda | Vega
    inCarId: null,
    fullscreen: false,
    cam: { x: 0, y: 1.75, z: 12, vy: 0, yaw: Math.PI, pitch: -0.05 },
    agents: AGENT_NAMES.map((name, i) => ({
      name, slot: i + 1,
      x: i % 2 === 0 ? -3 : 3, z: i < 2 ? -2 : 3,
      tx: i % 2 === 0 ? -3 : 3, tz: i < 2 ? -2 : 3,
      location: 'office', activity: 'At Office HQ', busy: false, level: 1, emoji: '✨',
    })),
    cars: [
      { id: 'car-1', label: 'CyberCoupe', col: [0.85, 0.47, 0.34], x: -10, z: 16, yaw: 0 },
      { id: 'car-2', label: 'NeonGT', col: [0.22, 0.74, 0.97], x: 12, z: -16, yaw: Math.PI / 2 },
      { id: 'car-3', label: 'EmeraldEV', col: [0.25, 0.73, 0.31], x: -18, z: -12, yaw: Math.PI },
      { id: 'car-4', label: 'MetroCruiser', col: [0.12, 0.16, 0.24], x: 18, z: 6, yaw: 0, police: true },
    ],
    npcTraffic: [
      { seg: 0, t: 0.15, col: [0.92, 0.25, 0.28], speed: 0.055 },
      { seg: 1, t: 0.45, col: [0.95, 0.78, 0.22], speed: 0.048 },
      { seg: 2, t: 0.75, col: [0.88, 0.90, 0.95], speed: 0.052 },
    ],
    autonomy: true,
    decisions: [],
    buildings: [],
    interiors: {},
    insideBuilding: null,
    decorBarEl: null,
    decorLabelEl: null,
    skyCanvas: null,
    camMode: 'fpv', // fpv (1st Person) | third (3rd Person) | dog (Low / Dog POV)
    graphics: { quality: 'ultra', detail_level: 3 },
    texUltra: true,
    lastZoneId: '',
    doorCooldown: 0,
    syncTimer: 0,
    speedMph: 0,
  };

  const STATIC_INTERIORS = [
    { id: 'office', label: '🏢 Dispatch Office HQ', x: 0, z: 0, w: 14, d: 12 },
    { id: 'home_north', label: '🏡 North Agent Home', x: -34, z: -8, w: 11, d: 9 },
    { id: 'home_south', label: '🏡 South Agent Home', x: -34, z: 16, w: 11, d: 9 },
    { id: 'store', label: '🛒 CyberMart Tech Store', x: 34, z: -14, w: 13, d: 11 },
    { id: 'gym', label: '🏋️ IronWorks Gym', x: 34, z: 22, w: 13, d: 12 },
    { id: 'pool_cabana', label: '🏊 SunDeck Cabana', x: 0, z: 44.5, w: 9.5, d: 5.5 },
  ];

  function detectInsideBuilding(px, pz) {
    for (const s of STATIC_INTERIORS) {
      if (Math.abs(px - s.x) < s.w / 2 - 0.3 && Math.abs(pz - s.z) < s.d / 2 - 0.3) return s;
    }
    for (const b of (world.buildings || [])) {
      const bw = b.w || 12, bd = b.d || 10;
      if (Math.abs(px - b.x) < bw / 2 - 0.3 && Math.abs(pz - b.z) < bd / 2 - 0.3) {
        return { id: b.id || b.kind, label: `${b.emoji || '🏗️'} ${b.label}`, x: b.x, z: b.z, w: bw, d: bd };
      }
    }
    return null;
  }

  async function placeInteriorDecor(kind) {
    const bldg = world.insideBuilding;
    if (!bldg) { CBM.toast('Walk inside any building first to decorate its interior!'); return; }
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const dx = Math.max(bldg.x - bldg.w / 2 + 1.0, Math.min(bldg.x + bldg.w / 2 - 1.0, world.cam.x + Math.sin(world.cam.yaw) * 2.4));
    const dz = Math.max(bldg.z - bldg.d / 2 + 1.0, Math.min(bldg.z + bldg.d / 2 - 1.0, world.cam.z + Math.cos(world.cam.yaw) * 2.4));
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_decorate',
        agent: who,
        building_id: bldg.id,
        kind,
        x: Math.round(dx * 100) / 100,
        z: Math.round(dz * 100) / 100,
      });
      if (r && r.ok && r.world && r.world.interiors) {
        world.interiors = r.world.interiors;
        CBM.toast(`🛋️ ${who} placed ${r.item.emoji} ${r.item.label} inside ${bldg.label}!`);
      }
    } catch (e) { CBM.toast(e.message || 'Could not place decor'); }
  }

  async function undoInteriorDecor() {
    const bldg = world.insideBuilding;
    if (!bldg) return;
    const list = (world.interiors && world.interiors[bldg.id]) || [];
    if (!list.length) { CBM.toast('No custom decor placed in this room yet'); return; }
    const last = list[list.length - 1];
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_decorate',
        building_id: bldg.id,
        remove_id: last.id,
      });
      if (r && r.ok && r.world && r.world.interiors) {
        world.interiors = r.world.interiors;
        CBM.toast(`Removed ${last.label}`);
      }
    } catch (e) {}
  }

  function cycleCamMode(modeOpt) {
    const modes = ['fpv', 'third', 'dog'];
    world.camMode = modeOpt && modes.includes(modeOpt) ? modeOpt : modes[(modes.indexOf(world.camMode) + 1) % modes.length];
    const lbl = world.camMode === 'third' ? '🎥 3rd Person' : world.camMode === 'dog' ? '🐕 Dog / Low POV' : '👁 1st Person (FPV)';
    CBM.toast(`Camera: ${lbl}`);
  }

  function rebuildTextures(ultra) {
    if (!world.gl) return;
    const gl = world.gl;
    world.texUltra = !!ultra;
    world.texs = {
      grass: makeTexture(gl, 'grass', ultra),
      road: makeTexture(gl, 'road', ultra),
      brick: makeTexture(gl, 'brick', ultra),
      glass: makeTexture(gl, 'glass', ultra),
      water: makeTexture(gl, 'water', ultra),
      wood: makeTexture(gl, 'wood', ultra),
      sidewalk: makeTexture(gl, 'sidewalk', ultra),
      skyline: makeTexture(gl, 'skyline', ultra),
      plain: makeTexture(gl, 'plain', ultra),
    };
  }

  function syncFromOfficeData(officeData) {
    if (!officeData) return;
    const slots = officeData.slots || [];
    const pets = (officeData.lounge && officeData.lounge.pets) || {};
    const wData = officeData.lounge && officeData.lounge.world;
    if (wData && Array.isArray(wData.buildings)) world.buildings = wData.buildings;
    if (wData && wData.interiors && typeof wData.interiors === 'object') world.interiors = wData.interiors;
    if (wData && typeof wData.autonomy === 'boolean') world.autonomy = wData.autonomy;
    if (wData && Array.isArray(wData.decisions)) world.decisions = wData.decisions;
    if (wData && wData.graphics) {
      world.graphics = wData.graphics;
      const wantUltra = wData.graphics.quality === 'ultra' || (wData.graphics.detail_level || 0) >= 3;
      if (world.gl && wantUltra !== world.texUltra) rebuildTextures(wantUltra);
    }
    AGENT_NAMES.forEach((nm, i) => {
      const a = world.agents[i];
      const s = slots[i] || { state: 'idle' };
      const p = pets[nm] || {};
      a.busy = s.state !== 'idle';
      a.level = p.level || 1;
      a.mood = p.mood || 'focused';
      a.energy = typeof p.energy === 'number' ? p.energy : 80;
      a.happiness = typeof p.happiness === 'number' ? p.happiness : 80;
      a.emoji = (p.avatar && p.avatar.emoji) || '✨';
      a.career = p.career || null;
      if (a.busy) {
        a.location = 'office';
        a.in_car = false;
        a.tx = i % 2 === 0 ? -3.2 : 3.2;
        a.tz = i < 2 ? -2.0 : 2.6;
        a.activity = '⚡ Working at Office HQ';
        a.thought = '';
      } else if (wData && wData.agents && wData.agents[nm] && world.controlWho !== nm) {
        const wa = wData.agents[nm];
        a.location = wa.location || 'office';
        a.in_car = !!wa.in_car;
        a.tx = typeof wa.tx === 'number' ? wa.tx : (typeof wa.x === 'number' ? wa.x : a.tx);
        a.tz = typeof wa.tz === 'number' ? wa.tz : (typeof wa.z === 'number' ? wa.z : a.tz);
        a.activity = wa.activity || 'Exploring';
        a.thought = wa.thought || '';
        a.decision_reason = wa.decision_reason || '';
      }
    });
  }

  function enterFromOfficeDoor(agentName, officeData) {
    if (officeData) syncFromOfficeData(officeData);
    world.controlWho = AGENT_NAMES.includes(agentName) ? agentName : 'Atlas';
    world.inCarId = null;
    world.cam.x = 0;
    world.cam.y = 1.75;
    world.cam.z = 8.4;
    world.cam.yaw = 0; // face south out into town
    world.cam.pitch = -0.04;
    world.doorCooldown = 2.8;
    world.lastZoneId = 'office';
    CBM.api('/api/office/lounge', {
      action: 'world_control',
      agent: world.controlWho,
      visit_zone: 'office',
      activity: 'Exited Office HQ door into the 3D World',
    }).catch(() => {});
  }

  async function returnToOfficeDoor() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    world.inCarId = null;
    world.doorCooldown = 3.0;
    try {
      await CBM.api('/api/office/lounge', {
        action: 'world_control',
        agent: who,
        release: true,
        share_story: true,
      });
    } catch (e) {}
    CBM.toast(`🚪 ${who} returned to Office HQ & shared their outing with the team!`);
    if (window.CBMOfficeBridge && typeof window.CBMOfficeBridge.returnFromWorld === 'function') {
      window.CBMOfficeBridge.returnFromWorld(who);
    }
  }

  async function buildNewStructure(kind) {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    const bx = Math.round((world.cam.x + Math.sin(world.cam.yaw) * 14) * 10) / 10;
    const bz = Math.round((world.cam.z + Math.cos(world.cam.yaw) * 14) * 10) / 10;
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_build',
        agent: who,
        kind,
        x: Math.max(-50, Math.min(50, bx)),
        z: Math.max(-50, Math.min(50, bz)),
      });
      if (r && r.ok && r.building) {
        if (r.world && Array.isArray(r.world.buildings)) world.buildings = r.world.buildings;
        CBM.toast(`🏗️ ${who} built ${r.building.emoji} ${r.building.label}!`);
      }
    } catch (e) { CBM.toast(e.message || 'Could not build structure'); }
  }

  async function optimizeWorldImagery() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Nova';
    const nextQ = (world.graphics && world.graphics.quality === 'ultra') ? 'high' : 'ultra';
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_optimize',
        agent: who,
        quality: nextQ,
        lighting: nextQ === 'ultra' ? 'cinematic' : 'natural',
      });
      if (r && r.ok && r.graphics) {
        world.graphics = r.graphics;
        rebuildTextures(nextQ === 'ultra');
        CBM.toast(`✨ ${who} optimized 3D World imagery to ${nextQ.toUpperCase()}!`);
      }
    } catch (e) { CBM.toast(e.message || 'Could not optimize imagery'); }
  }

  async function shareOutingReport() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'world_control',
        agent: who,
        share_story: true,
      });
      if (r && r.ok) CBM.toast(`📢 ${who} shared their 3D World outing with the Office team!`);
    } catch (e) { CBM.toast(e.message || 'Could not share outing'); }
  }

  async function switchControlledCareer() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'set_career', agent: who });
      if (r && r.ok && r.career) {
        const ag = world.agents.find((a) => a.name === who);
        if (ag) ag.career = r.career;
        CBM.toast(`${r.career.emoji} ${who}'s sentient career today: ${r.career.title}!`);
      }
    } catch (e) { CBM.toast(e.message || 'Could not switch career'); }
  }

  async function triggerSimStep() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_sim_tick' });
      if (r && r.ok && r.world) {
        syncFromOfficeData({ slots: [], lounge: { world: r.world, pets: {} } });
        const n = (r.decisions || []).length;
        CBM.toast(n ? `🧠 ${n} agent(s) made new autonomous Sims decisions!` : 'All agents are currently busy or controlled');
      }
    } catch (e) { CBM.toast(e.message || 'Sim tick failed'); }
  }

  async function toggleAutonomy() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_autonomy', enabled: !world.autonomy });
      if (r && r.ok) {
        world.autonomy = !!r.autonomy;
        CBM.toast(`🧠 Autonomous Free-Roam: ${world.autonomy ? 'ON' : 'OFF'}`);
      }
    } catch (e) {}
  }

  async function interactNearby() {
    const who = world.controlWho !== 'Owner' ? world.controlWho : 'Atlas';
    // 1. Check if near another agent to socialize!
    const nearAg = world.agents.find((a) => a.name !== world.controlWho && Math.hypot(a.x - world.cam.x, a.z - world.cam.z) < 7.5);
    let kind = 'socialize', target = nearAg ? nearAg.name : '';
    if (!nearAg) {
      const b = world.insideBuilding;
      if (b && b.id.startsWith('home')) kind = 'rest';
      else if (b && b.id === 'gym') kind = 'workout';
      else if (b && b.id === 'store') kind = 'shop';
      else if (Math.hypot(world.cam.x, world.cam.z - 34) < 14) kind = 'swim';
      else kind = 'coffee';
    }
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_interact', agent: who, kind, target });
      if (r && r.ok) CBM.toast(`${r.activity} (+XP & Sims Vitals!)`);
    } catch (e) { CBM.toast(e.message || 'Could not interact'); }
  }

  async function sendAgentTo(agentName, zoneId) {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'world_move', agent: agentName, location: zoneId });
      if (r && r.ok) {
        const z = ZONES.find((x) => x.id === zoneId);
        if (r.moved && r.moved.length) {
          CBM.toast(`🌍 Sent ${r.moved.join(', ')} to ${z ? z.label : zoneId}!`);
        } else {
          CBM.toast(`⚡ Agent is working on an active job and must stay at the Office!`);
        }
        if (r.world && r.world.agents) {
          syncFromOfficeData({ slots: [], lounge: { world: r.world, pets: {} } });
        }
      }
    } catch (e) { CBM.toast(e.message || 'Could not move agent'); }
  }

  function teleportPlayer(zoneId) {
    const z = ZONES.find((x) => x.id === zoneId);
    if (!z) return;
    world.inCarId = null;
    world.cam.x = z.x;
    world.cam.z = z.z + 9.5;
    world.cam.y = 1.75;
    world.cam.yaw = Math.PI;
    world.cam.pitch = -0.04;
    CBM.toast(`Teleported to ${z.label}`);
  }

  function toggleCar() {
    if (world.inCarId) {
      world.inCarId = null;
      world.cam.y = 1.75;
      CBM.toast('Exited car');
      return;
    }
    let best = null, bestD = 9.0;
    world.cars.forEach((c) => {
      const d = Math.hypot(c.x - world.cam.x, c.z - world.cam.z);
      if (d < bestD) { bestD = d; best = c; }
    });
    if (!best) best = world.cars[0]; // convenience: hop into nearest car from HUD button
    world.inCarId = best.id;
    world.cam.x = best.x;
    world.cam.z = best.z;
    world.cam.y = 1.45;
    CBM.toast(`🚗 Driving ${best.label}! Use WASD / D-Pad to cruise`);
  }

  function toggleFullscreen(on) {
    world.fullscreen = on !== undefined ? !!on : !world.fullscreen;
    if (world.mountEl) world.mountEl.classList.toggle('of-fullscreen', world.fullscreen);
    try {
      if (window.CBMNative && typeof window.CBMNative.setFullscreen === 'function') {
        window.CBMNative.setFullscreen(world.fullscreen);
      }
    } catch (e) {}
  }

  function initWebGL(cv) {
    const gl = cv.getContext('webgl', { antialias: true, alpha: true });
    if (!gl) return null;
    gl.enable(gl.DEPTH_TEST);
    const prog = createProgram(gl);
    gl.useProgram(prog);
    const geo = buildCubeGeo();
    const mkBuf = (arr, loc, size) => {
      const b = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, arr, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
      return b;
    };
    mkBuf(geo.pos, gl.getAttribLocation(prog, 'aPos'), 3);
    mkBuf(geo.norm, gl.getAttribLocation(prog, 'aNorm'), 3);
    mkBuf(geo.uv, gl.getAttribLocation(prog, 'aUv'), 2);
    world.gl = gl;
    world.prog = prog;
    world.geo = geo;
    const wantUltra = !!(world.graphics && (world.graphics.quality === 'ultra' || (world.graphics.detail_level || 0) >= 3));
    rebuildTextures(wantUltra);
    return gl;
  }

  function drawBox(gl, u, vp, x, y, z, sx, sy, sz, texName, tint, uv, emit, yaw, wave) {
    gl.uniformMatrix4fv(u.uM, false, mat4Model(x, y, z, sx, sy, sz, yaw || 0));
    gl.uniform2f(u.uUvScale, (uv && uv[0]) || 1, (uv && uv[1]) || 1);
    gl.uniform3f(u.uTint, tint[0], tint[1], tint[2]);
    gl.uniform1f(u.uEmit, emit || 0);
    gl.uniform1f(u.uWave, wave || 0);
    gl.bindTexture(gl.TEXTURE_2D, world.texs[texName] || world.texs.plain);
    gl.drawArrays(gl.TRIANGLES, 0, world.geo.count);
  }

  function stepWorld(dt, nowSec) {
    const cam = world.cam;
    const speed = world.inCarId ? 24.0 : (world.keys['shift'] ? 13.5 : 8.2);
    const fx = Math.sin(cam.yaw), fz = Math.cos(cam.yaw);
    const rx = Math.cos(cam.yaw), rz = -Math.sin(cam.yaw);
    let mx = 0, mz = 0;
    if (world.keys['w'] || world.keys['arrowup']) { mx += fx; mz += fz; }
    if (world.keys['s'] || world.keys['arrowdown']) { mx -= fx; mz -= fz; }
    if (world.keys['a'] || world.keys['arrowleft']) { mx -= rx; mz -= rz; }
    if (world.keys['d'] || world.keys['arrowright']) { mx += rx; mz += rz; }
    const len = Math.hypot(mx, mz);
    if (len > 0.01) {
      cam.x = Math.max(-64, Math.min(64, cam.x + (mx / len) * speed * dt));
      cam.z = Math.max(-64, Math.min(64, cam.z + (mz / len) * speed * dt));
      world.speedMph = Math.round(speed * 2.2);
    } else {
      world.speedMph = 0;
    }
    // Advance ambient GTA-style city traffic smoothly along the boulevard loop
    const loopPts = [[-18, 16], [18, 16], [18, -16], [-18, -16]];
    world.npcTraffic.forEach((nc) => {
      nc.t += nc.speed * dt;
      if (nc.t >= 1) { nc.t -= 1; nc.seg = (nc.seg + 1) % 4; }
      const a = loopPts[nc.seg], b = loopPts[(nc.seg + 1) % 4];
      nc.x = a[0] + (b[0] - a[0]) * nc.t;
      nc.z = a[1] + (b[1] - a[1]) * nc.t;
      nc.yaw = Math.atan2(b[0] - a[0], b[1] - a[1]);
    });
    if (world.inCarId) {
      const car = world.cars.find((c) => c.id === world.inCarId);
      if (car) { car.x = cam.x; car.z = cam.z; car.yaw = cam.yaw; }
      cam.y = 1.45;
    } else {
      if (world.keys[' '] && cam.y <= 1.76) cam.vy = 6.2;
      cam.vy -= 17.0 * dt;
      cam.y += cam.vy * dt;
      if (cam.y < 1.75) { cam.y = 1.75; cam.vy = 0; }
    }

    if (world.doorCooldown > 0) world.doorCooldown = Math.max(0, world.doorCooldown - dt);

    // Track whether the player/agent is currently inside any building interior!
    const prevInsideId = world.insideBuilding ? world.insideBuilding.id : '';
    world.insideBuilding = detectInsideBuilding(cam.x, cam.z);
    const curInsideId = world.insideBuilding ? world.insideBuilding.id : '';
    if (curInsideId !== prevInsideId && world.decorBarEl) {
      world.decorBarEl.style.display = world.insideBuilding ? 'flex' : 'none';
      if (world.insideBuilding && world.decorLabelEl) {
        world.decorLabelEl.textContent = `🛋️ Inside ${world.insideBuilding.label} · Decorate:`;
      }
    }

    // Walk back into Office HQ front door to re-enter indoors & share outing with the team!
    if (world.doorCooldown <= 0 && !world.inCarId && Math.abs(cam.x) < 2.1 && cam.z > 4.4 && cam.z < 6.4) {
      returnToOfficeDoor();
      return;
    }

    // If user is controlling an agent directly, move that agent with the player, log zones visited & sync!
    if (world.controlWho !== 'Owner') {
      const ag = world.agents.find((a) => a.name === world.controlWho);
      if (ag && !ag.busy) {
        ag.x = cam.x; ag.z = cam.z; ag.tx = cam.x; ag.tz = cam.z;
        // Detect entering a town zone or custom building so the agent remembers where it went!
        const allPlaces = [
          ...ZONES.filter((z) => z.id !== 'office').map((z) => ({ id: z.id, label: z.label, x: z.x, z: z.z })),
          ...(world.buildings || []).map((b) => ({ id: b.kind || b.id, label: `${b.emoji || '🏗️'} ${b.label}`, x: b.x, z: b.z })),
        ];
        const near = allPlaces.find((p) => Math.hypot(p.x - cam.x, p.z - cam.z) < 12.0);
        if (near && near.id !== world.lastZoneId) {
          world.lastZoneId = near.id;
          const act = world.inCarId ? `Cruised to ${near.label} by car` : `Visited & explored ${near.label}`;
          CBM.api('/api/office/lounge', {
            action: 'world_control',
            agent: ag.name,
            visit_zone: near.id,
            activity: act,
          }).catch(() => {});
          CBM.toast(`📍 ${ag.name} logged stop: ${near.label}`);
        }
        world.syncTimer += dt;
        if (world.syncTimer > 3.5) {
          world.syncTimer = 0;
          CBM.api('/api/office/lounge', { action: 'world_move', agent: ag.name, location: 'roaming', x: ag.x, z: ag.z, in_car: !!world.inCarId }).catch(() => {});
        }
      }
    }

    // Smoothly walk or drive all agents toward their autonomous Sims target locations!
    world.agents.forEach((a) => {
      if (world.controlWho === a.name && !a.busy) return;
      const dx = a.tx - a.x, dz = a.tz - a.z;
      const dist = Math.hypot(dx, dz);
      if (dist > 0.35) {
        const sp = a.busy ? 14.0 : (a.in_car ? 12.5 : 5.4);
        a.x += (dx / dist) * Math.min(dist, sp * dt);
        a.z += (dz / dist) * Math.min(dist, sp * dt);
        a.yaw = Math.atan2(dx, dz);
        a.walking = true;
      } else {
        a.walking = false;
      }
    });
  }

  function renderFrame(ts) {
    if (!world.canvas || !world.canvas.isConnected) { world.raf = 0; return; }
    const dt = Math.min(0.06, world.lastTs ? (ts - world.lastTs) / 1000 : 0.016);
    world.lastTs = ts;
    const nowSec = ts / 1000;
    stepWorld(dt, nowSec);

    const cv = world.canvas, hcv = world.hudCanvas, scv = world.skyCanvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = Math.max(300, Math.floor(cv.clientWidth * dpr));
    const H = Math.max(220, Math.floor(cv.clientHeight * dpr));
    if (cv.width !== W || cv.height !== H) {
      cv.width = W; cv.height = H;
      if (hcv) { hcv.width = W; hcv.height = H; }
      if (scv) { scv.width = W; scv.height = H; }
    }

    // 0. Draw GTA-style Coastal Atmospheric Sky Gradient + Sun/Moon + Drifting Clouds behind WebGL!
    if (scv) {
      const sctx = scv.getContext('2d');
      const g = sctx.createLinearGradient(0, 0, 0, H);
      if (world.sky === 'night') {
        g.addColorStop(0, '#040814'); g.addColorStop(0.55, '#0c1830'); g.addColorStop(1, '#18263d');
      } else if (world.sky === 'sunset') {
        g.addColorStop(0, '#1e2a54'); g.addColorStop(0.45, '#b84c42'); g.addColorStop(0.78, '#f59e56'); g.addColorStop(1, '#ffd59a');
      } else {
        g.addColorStop(0, '#1b64b8'); g.addColorStop(0.52, '#5ca8e6'); g.addColorStop(0.86, '#b8def8'); g.addColorStop(1, '#dceef9');
      }
      sctx.fillStyle = g;
      sctx.fillRect(0, 0, W, H);
      // Glowing Sun or Moon disc shifted gently with camera yaw
      const sunX = ((0.68 - (world.cam.yaw / (Math.PI * 2)) % 1) + 1) % 1 * W;
      const sunY = (world.sky === 'sunset' ? 0.36 : 0.20) * H + world.cam.pitch * H * 0.45;
      const rad = (world.sky === 'night' ? 18 : 34) * dpr;
      const sg = sctx.createRadialGradient(sunX, sunY, rad * 0.15, sunX, sunY, rad * 2.6);
      if (world.sky === 'night') {
        sg.addColorStop(0, 'rgba(226,238,255,0.95)'); sg.addColorStop(0.4, 'rgba(148,184,255,0.28)'); sg.addColorStop(1, 'rgba(148,184,255,0)');
      } else {
        sg.addColorStop(0, 'rgba(255,250,224,0.98)'); sg.addColorStop(0.35, 'rgba(255,208,128,0.42)'); sg.addColorStop(1, 'rgba(255,200,120,0)');
      }
      sctx.fillStyle = sg;
      sctx.beginPath(); sctx.arc(sunX, sunY, rad * 2.6, 0, Math.PI * 2); sctx.fill();
      if (world.sky === 'night') {
        sctx.fillStyle = 'rgba(255,255,255,0.72)';
        for (let i = 0; i < 42; i++) {
          const sx = ((i * 97 + 13) % 100) / 100 * W;
          const sy = ((i * 53 + 7) % 52) / 100 * H;
          sctx.fillRect(sx, sy, 1.6 * dpr, 1.6 * dpr);
        }
      } else {
        sctx.fillStyle = world.sky === 'sunset' ? 'rgba(255,214,175,0.26)' : 'rgba(255,255,255,0.28)';
        for (let i = 0; i < 6; i++) {
          const cx = (((i * 0.19 + nowSec * 0.004) % 1.2) - 0.1) * W;
          const cy = (0.12 + (i % 3) * 0.09) * H;
          sctx.beginPath(); sctx.ellipse(cx, cy, 78 * dpr, 18 * dpr, 0, 0, Math.PI * 2); sctx.fill();
        }
      }
    }

    const gl = world.gl || initWebGL(cv);
    if (!gl) return;
    gl.viewport(0, 0, W, H);

    const skyPal = world.sky === 'night'
      ? { bg: [0.07, 0.11, 0.20], sun: [-0.3, 0.6, -0.5] }
      : world.sky === 'sunset'
        ? { bg: [0.85, 0.52, 0.36], sun: [0.8, 0.28, -0.4] }
        : { bg: [0.68, 0.85, 0.96], sun: [0.55, 0.85, 0.35] };

    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    const proj = mat4Persp(68 * Math.PI / 180, W / H, 0.2, 220);
    // Selectable Camera Mode: 1st Person (fpv), 3rd Person (third), or Low/Dog POV (dog)
    let eyeX = world.cam.x, eyeY = world.cam.y, eyeZ = world.cam.z;
    let viewPitch = world.cam.pitch;
    if (world.camMode === 'dog' && !world.inCarId) {
      eyeY = Math.max(0.62, world.cam.y - 1.13);
    } else if (world.camMode === 'third') {
      const distBack = world.inCarId ? 6.8 : 4.6;
      eyeX = world.cam.x - Math.sin(world.cam.yaw) * distBack;
      eyeZ = world.cam.z - Math.cos(world.cam.yaw) * distBack;
      eyeY = (world.inCarId ? 2.8 : world.cam.y + 1.85);
      viewPitch = Math.max(-0.85, Math.min(0.65, world.cam.pitch - 0.16));
    }
    const view = mat4View(eyeX, eyeY, eyeZ, world.cam.yaw, viewPitch);
    const vp = mat4Mul(proj, view);

    const pr = world.prog;
    const u = {
      uVP: gl.getUniformLocation(pr, 'uVP'),
      uM: gl.getUniformLocation(pr, 'uM'),
      uUvScale: gl.getUniformLocation(pr, 'uUvScale'),
      uTint: gl.getUniformLocation(pr, 'uTint'),
      uSunDir: gl.getUniformLocation(pr, 'uSunDir'),
      uFogCol: gl.getUniformLocation(pr, 'uFogCol'),
      uCamPos: gl.getUniformLocation(pr, 'uCamPos'),
      uEmit: gl.getUniformLocation(pr, 'uEmit'),
      uTime: gl.getUniformLocation(pr, 'uTime'),
      uWave: gl.getUniformLocation(pr, 'uWave'),
      uQuality: gl.getUniformLocation(pr, 'uQuality'),
    };
    gl.uniformMatrix4fv(u.uVP, false, vp);
    gl.uniform3f(u.uSunDir, skyPal.sun[0], skyPal.sun[1], skyPal.sun[2]);
    gl.uniform3f(u.uFogCol, skyPal.bg[0], skyPal.bg[1], skyPal.bg[2]);
    gl.uniform3f(u.uCamPos, eyeX, eyeY, eyeZ);
    gl.uniform1f(u.uTime, nowSec);
    gl.uniform1f(u.uQuality, world.texUltra ? 3.0 : 1.0);

    // 1. Draw Town Buildings, Pool, Roads, Trees & Lamps
    world.town.forEach((o) => drawBox(gl, u, vp, o.x, o.y, o.z, o.sx, o.sy, o.sz, o.tex, o.tint, o.uv, o.emit, o.yaw, o.wave));

    // 1.5 Draw Dynamic Agent-Built 3D Buildings (Hollow Walk-In Interiors + Custom Exteriors!)
    (world.buildings || []).forEach((b) => {
      const bw = b.w || 12, bh = b.h || 6.2, bd = b.d || 10, wt = 0.45, dw = 3.4, dh = 2.95;
      const col = hexToRgb01(b.color || '#273142');
      const acc = hexToRgb01(b.accent || '#38bdf8');
      const wTex = b.kind === 'coffee_roastery' ? 'brick' : 'plain';
      // Interior floor & warm ceiling light
      drawBox(gl, u, vp, b.x, 0.08, b.z, bw - 0.2, 0.16, bd - 0.2, 'plain', [0.22, 0.25, 0.30], [3, 3], 0.03);
      drawBox(gl, u, vp, b.x, bh - 0.2, b.z, bw * 0.38, 0.12, bd * 0.38, 'plain', [0.95, 0.98, 1.0], [1, 1], 0.85);
      // 3 Solid Walls + Front Wall with Walk-In Doorway
      drawBox(gl, u, vp, b.x, bh / 2, b.z - bd / 2, bw, bh, wt, wTex, col, [2, 2], 0.04);
      drawBox(gl, u, vp, b.x - bw / 2, bh / 2, b.z, wt, bh, bd, wTex, col, [2, 2], 0.04);
      drawBox(gl, u, vp, b.x + bw / 2, bh / 2, b.z, wt, bh, bd, wTex, col, [2, 2], 0.04);
      const sideW = Math.max(0.8, (bw - dw) / 2), off = dw / 2 + sideW / 2;
      drawBox(gl, u, vp, b.x - off, bh / 2, b.z + bd / 2, sideW, bh, wt, wTex, col, [1, 2], 0.04);
      drawBox(gl, u, vp, b.x + off, bh / 2, b.z + bd / 2, sideW, bh, wt, wTex, col, [1, 2], 0.04);
      if (bh > dh) drawBox(gl, u, vp, b.x, dh + (bh - dh) / 2, b.z + bd / 2, dw, bh - dh, wt, wTex, col, [1, 1], 0.04);
      drawBox(gl, u, vp, b.x, dh + 0.12, b.z + bd / 2 + 0.1, dw + 0.35, 0.2, 0.35, 'plain', acc, [1, 1], 0.65);
      // Roof & accent fascia
      drawBox(gl, u, vp, b.x, bh + 0.3, b.z, bw + 0.8, 0.55, bd + 0.8, 'plain', [0.16, 0.19, 0.25], [1, 1], 0.05);
      drawBox(gl, u, vp, b.x, bh - 0.45, b.z + bd / 2 + 0.28, bw * 0.86, 0.42, 0.22, 'plain', acc, [1, 1], 0.65);
      if (b.kind === 'data_center') {
        // Exterior cooling towers + Interior glowing server racks!
        drawBox(gl, u, vp, b.x - 3.6, bh + 1.1, b.z - 1.5, 2.4, 1.5, 2.4, 'plain', [0.35, 0.42, 0.52], [1, 1], 0.05);
        drawBox(gl, u, vp, b.x + 3.6, bh + 1.1, b.z - 1.5, 2.4, 1.5, 2.4, 'plain', [0.35, 0.42, 0.52], [1, 1], 0.05);
        const pulse = 0.45 + 0.45 * Math.sin(nowSec * 3.8);
        drawBox(gl, u, vp, b.x, bh + 1.9, b.z, 1.2, 0.6, 1.2, 'plain', [0.22, 0.82, 1.0], [1, 1], pulse);
        for (const rx of [-4.2, -1.6, 1.6, 4.2]) {
          drawBox(gl, u, vp, b.x + rx, 1.35, b.z - 2.6, 1.1, 2.4, 1.3, 'plain', [0.12, 0.16, 0.24], [1, 1], 0.08);
          drawBox(gl, u, vp, b.x + rx, 1.45, b.z - 1.92, 0.75, 1.8, 0.08, 'plain', [0.18, 0.86, 1.0], [1, 1], 0.4 + 0.3 * Math.sin(nowSec * 4 + rx));
        }
      } else if (b.kind === 'emergency_services') {
        // Flashing Red & Blue Roof Beacons + Interior Dispatch Console & Red Fire Engine Bay!
        const flash = Math.sin(nowSec * 9.0) > 0;
        drawBox(gl, u, vp, b.x - 2.6, bh + 1.1, b.z + 2.0, 1.4, 0.75, 1.4, 'plain', [1.0, 0.18, 0.22], [1, 1], flash ? 0.95 : 0.15);
        drawBox(gl, u, vp, b.x + 2.6, bh + 1.1, b.z + 2.0, 1.4, 0.75, 1.4, 'plain', [0.18, 0.55, 1.0], [1, 1], flash ? 0.15 : 0.95);
        drawBox(gl, u, vp, b.x + 3.2, 0.6, b.z - 2.4, 3.2, 0.95, 1.2, 'wood', [0.42, 0.34, 0.28], [1, 1], 0.05);
        drawBox(gl, u, vp, b.x + 3.2, 1.45, b.z - 2.6, 2.4, 0.65, 0.14, 'glass', [0.35, 0.85, 1.0], [1, 1], 0.55);
        drawBox(gl, u, vp, b.x - 3.4, 1.15, b.z - 1.5, 2.8, 2.0, 5.2, 'plain', [0.85, 0.16, 0.18], [1, 1], 0.15); // fire truck inside bay
      } else {
        drawBox(gl, u, vp, b.x, 0.55, b.z - 2.2, 3.4, 0.9, 1.3, 'wood', [0.62, 0.46, 0.32], [1, 1], 0.05);
      }
    });

    // 1.8 Draw User & Agent-Placed Building Interior Decorations!
    Object.values(world.interiors || {}).forEach((items) => {
      if (!Array.isArray(items)) return;
      items.forEach((it) => {
        const rgb = hexToRgb01(it.color || '#38bdf8');
        const k = it.kind || 'sofa';
        if (k === 'sofa') {
          drawBox(gl, u, vp, it.x, 0.42, it.z, 2.4, 0.55, 1.0, 'plain', rgb, [1, 1], 0.05);
          drawBox(gl, u, vp, it.x, 0.82, it.z - 0.38, 2.4, 0.55, 0.25, 'plain', rgb, [1, 1], 0.05);
        } else if (k === 'desk') {
          drawBox(gl, u, vp, it.x, 0.52, it.z, 2.1, 0.8, 1.05, 'wood', rgb, [1, 1], 0.05);
          drawBox(gl, u, vp, it.x, 1.25, it.z - 0.2, 0.95, 0.55, 0.12, 'glass', [0.4, 0.92, 1.0], [1, 1], 0.45);
        } else if (k === 'plant') {
          drawBox(gl, u, vp, it.x, 0.35, it.z, 0.65, 0.55, 0.65, 'wood', [0.58, 0.38, 0.24], [1, 1], 0.03);
          drawBox(gl, u, vp, it.x, 1.05, it.z, 1.05, 0.95, 1.05, 'grass', [0.25, 0.78, 0.36], [1, 1], 0.08);
        } else if (k === 'tv') {
          drawBox(gl, u, vp, it.x, 1.45, it.z, 2.2, 1.25, 0.18, 'glass', rgb, [1, 1], 0.55);
        } else if (k === 'lamp') {
          drawBox(gl, u, vp, it.x, 0.85, it.z, 0.22, 1.65, 0.22, 'plain', [0.3, 0.34, 0.42], [1, 1], 0.05);
          drawBox(gl, u, vp, it.x, 1.75, it.z, 0.65, 0.42, 0.65, 'plain', [1.0, 0.92, 0.55], [1, 1], 0.85);
        } else if (k === 'server_rack') {
          drawBox(gl, u, vp, it.x, 1.25, it.z, 1.0, 2.3, 1.0, 'plain', [0.14, 0.18, 0.25], [1, 1], 0.08);
          drawBox(gl, u, vp, it.x, 1.35, it.z + 0.52, 0.72, 1.7, 0.08, 'plain', rgb, [1, 1], 0.55);
        } else if (k === 'rug') {
          drawBox(gl, u, vp, it.x, 0.18, it.z, 3.2, 0.05, 2.2, 'plain', rgb, [1, 1], 0.08);
        } else if (k === 'bed') {
          drawBox(gl, u, vp, it.x, 0.42, it.z, 2.4, 0.62, 1.9, 'plain', rgb, [1, 1], 0.05);
          drawBox(gl, u, vp, it.x, 0.82, it.z - 0.62, 2.2, 0.24, 0.52, 'plain', [0.95, 0.96, 0.98], [1, 1], 0.05);
        } else if (k === 'arcade') {
          drawBox(gl, u, vp, it.x, 1.05, it.z, 0.95, 1.9, 0.9, 'plain', [0.18, 0.14, 0.28], [1, 1], 0.12);
          drawBox(gl, u, vp, it.x, 1.35, it.z + 0.46, 0.72, 0.65, 0.08, 'glass', rgb, [1, 1], 0.65);
        } else {
          drawBox(gl, u, vp, it.x, 0.55, it.z, 1.2, 0.95, 1.0, 'plain', rgb, [1, 1], 0.18);
        }
      });
    });

    // 1.9 Animated GTA-Style Intersection Traffic Lights
    const sigPhase = Math.floor(nowSec / 4.5) % 3; // 0: green, 1: yellow, 2: red
    const sigCol = sigPhase === 0 ? [0.22, 0.95, 0.38] : sigPhase === 1 ? [0.98, 0.82, 0.18] : [0.98, 0.22, 0.22];
    for (const [tx, tz] of [[-14.2, 12.2], [14.2, 12.2], [-14.2, -12.2], [14.2, -12.2]]) {
      drawBox(gl, u, vp, tx, 2.8, tz, 0.22, 5.6, 0.22, 'plain', [0.18, 0.20, 0.25]);
      drawBox(gl, u, vp, tx, 5.2, tz, 0.52, 1.15, 0.42, 'plain', [0.10, 0.12, 0.15]);
      drawBox(gl, u, vp, tx, 5.2, tz, 0.56, 0.35, 0.46, 'plain', sigCol, [1, 1], 0.95);
    }

    // Helper: detailed multi-part GTA-style 3D vehicle (chassis, cabin, 4 wheels, headlights, taillights, police lightbar)
    const drawVehicle = (vx, vz, vyaw, col, police) => {
      const sy = Math.sin(vyaw), cy = Math.cos(vyaw);
      drawBox(gl, u, vp, vx, 0.58, vz, 2.25, 0.72, 4.5, 'plain', col, [1, 1], 0.08, vyaw);
      drawBox(gl, u, vp, vx, 1.18, vz, 1.85, 0.58, 2.25, 'glass', [0.78, 0.92, 1.0], [1, 1], 0.16, vyaw);
      // 4 Dark Wheels
      for (const [wx, wz] of [[-1.08, 1.35], [1.08, 1.35], [-1.08, -1.35], [1.08, -1.35]]) {
        drawBox(gl, u, vp, vx + wx * cy + wz * sy, 0.36, vz - wx * sy + wz * cy, 0.32, 0.68, 0.72, 'plain', [0.10, 0.11, 0.14], [1, 1], 0.02, vyaw);
      }
      // Glowing White Headlights (front) & Red Taillights (rear)
      drawBox(gl, u, vp, vx + sy * 2.26, 0.58, vz + cy * 2.26, 1.8, 0.22, 0.14, 'plain', [1.0, 0.98, 0.85], [1, 1], 0.92, vyaw);
      drawBox(gl, u, vp, vx - sy * 2.26, 0.58, vz - cy * 2.26, 1.8, 0.20, 0.14, 'plain', [1.0, 0.18, 0.18], [1, 1], 0.85, vyaw);
      if (police) {
        const fl = Math.sin(nowSec * 10.0) > 0;
        drawBox(gl, u, vp, vx - cy * 0.42, 1.56, vz + sy * 0.42, 0.55, 0.20, 0.28, 'plain', [1.0, 0.16, 0.20], [1, 1], fl ? 0.98 : 0.12, vyaw);
        drawBox(gl, u, vp, vx + cy * 0.42, 1.56, vz - sy * 0.42, 0.55, 0.20, 0.28, 'plain', [0.18, 0.55, 1.0], [1, 1], fl ? 0.12 : 0.98, vyaw);
      }
    };

    // 2. Draw Drivable 3D Cars + Ambient GTA-Style City Traffic
    world.cars.forEach((car) => {
      if (world.inCarId === car.id && world.camMode !== 'third') return;
      drawVehicle(car.x, car.z, car.yaw, car.col, !!car.police);
    });
    world.npcTraffic.forEach((nc) => {
      if (typeof nc.x === 'number') drawVehicle(nc.x, nc.z, nc.yaw || 0, nc.col, false);
    });

    // Helper: Articulated Sims-Style 3D Agent (legs, torso, arms, head, + glowing Sims Plumbob mood diamond!)
    const drawSimsAgent = (ax, az, ayaw, rgb, mood, walking, busy, idx) => {
      const stride = walking ? Math.sin(nowSec * 9.5 + idx) * 0.24 : 0;
      const bob = walking ? Math.abs(Math.sin(nowSec * 9.5 + idx)) * 0.08 : Math.sin(nowSec * 3.2 + idx) * 0.04;
      const cy = Math.cos(ayaw), sy = Math.sin(ayaw);
      // Legs
      drawBox(gl, u, vp, ax - cy * 0.18 + sy * stride, 0.36, az + sy * 0.18 + cy * stride, 0.24, 0.72, 0.26, 'plain', [0.16, 0.20, 0.28], [1, 1], 0.04, ayaw);
      drawBox(gl, u, vp, ax + cy * 0.18 - sy * stride, 0.36, az - sy * 0.18 - cy * stride, 0.24, 0.72, 0.26, 'plain', [0.16, 0.20, 0.28], [1, 1], 0.04, ayaw);
      // Torso & Arms
      drawBox(gl, u, vp, ax, 1.12 + bob, az, 0.68, 0.86, 0.42, 'plain', rgb, [1, 1], busy ? 0.35 : 0.14, ayaw);
      drawBox(gl, u, vp, ax - cy * 0.44 - sy * stride * 0.7, 1.08 + bob, az + sy * 0.44 - cy * stride * 0.7, 0.20, 0.72, 0.22, 'plain', rgb, [1, 1], 0.10, ayaw);
      drawBox(gl, u, vp, ax + cy * 0.44 + sy * stride * 0.7, 1.08 + bob, az - sy * 0.44 + cy * stride * 0.7, 0.20, 0.72, 0.22, 'plain', rgb, [1, 1], 0.10, ayaw);
      // Head
      drawBox(gl, u, vp, ax, 1.84 + bob, az, 0.50, 0.52, 0.50, 'plain', [0.95, 0.85, 0.76], [1, 1], 0.08, ayaw);
      // Rotating Glowing Sims Plumbob Mood Diamond above head!
      const pCol = busy ? [0.22, 0.95, 0.42]
        : mood === 'in_the_zone' ? [0.18, 0.96, 0.48]
        : mood === 'happy' ? [0.22, 0.86, 1.0]
        : mood === 'sleepy' ? [0.98, 0.45, 0.35]
        : [0.98, 0.80, 0.22];
      drawBox(gl, u, vp, ax, 2.48 + Math.sin(nowSec * 3.5 + idx) * 0.08, az, 0.22, 0.42, 0.22, 'plain', pCol, [1, 1], 0.92, nowSec * 1.8 + idx);
    };

    // 3. Draw the 4 Living Sims Agents in 3D World Space (cruising in cars or walking!)
    world.agents.forEach((a, i) => {
      const isMe = world.controlWho === a.name;
      if (isMe && (world.camMode !== 'third' || world.inCarId)) return;
      if (a.in_car && !isMe) {
        const isCop = a.career && /police|fire/i.test(a.career.title || '');
        drawVehicle(a.x, a.z, a.yaw || 0, isCop ? [0.12, 0.16, 0.24] : AGENT_RGB[i], isCop);
        return;
      }
      const rgb = a.busy ? [0.25, 0.85, 0.42] : AGENT_RGB[i];
      drawSimsAgent(a.x, a.z, isMe ? world.cam.yaw : (a.yaw || 0), rgb, a.mood, !!a.walking || (isMe && world.speedMph > 0), a.busy, i);
    });
    if (world.controlWho === 'Owner' && world.camMode === 'third' && !world.inCarId) {
      drawSimsAgent(world.cam.x, world.cam.z, world.cam.yaw, [0.95, 0.72, 0.28], 'in_the_zone', world.speedMph > 0, false, 9);
    }

    // 4. Draw Crisp 2D HUD Overlay (Proximity-Scaled Labels, Hidden Inside Buildings, Crosshair, Mini-Map Radar)
    if (hcv) {
      const ctx = hcv.getContext('2d');
      ctx.clearRect(0, 0, W, H);
      const proj2d = (wx, wy, wz) => {
        const cx = vp[0] * wx + vp[4] * wy + vp[8] * wz + vp[12];
        const cy = vp[1] * wx + vp[5] * wy + vp[9] * wz + vp[13];
        const cw = vp[3] * wx + vp[7] * wy + vp[11] * wz + vp[15];
        if (cw <= 0.4) return null;
        return { x: (cx / cw * 0.5 + 0.5) * W, y: (-cy / cw * 0.5 + 0.5) * H, d: cw };
      };
      // Helper: compact proximity-scaled label that NEVER covers half the screen!
      const drawBuildingTag = (wx, wy, wz, fullText, shortText, color) => {
        const pt = proj2d(wx, wy, wz);
        if (!pt || pt.d > 54 || pt.d < 4.0) return;
        const close = pt.d < 18.0;
        const fontPx = Math.round((close ? 10.5 : 8.2) * dpr);
        ctx.font = `700 ${fontPx}px ui-monospace, monospace`;
        ctx.textAlign = 'center';
        const maxW = Math.min((close ? 168 : 112) * dpr, W * 0.24);
        let txt = close ? fullText : (shortText || fullText);
        while (txt.length > 6 && ctx.measureText(txt).width + 12 * dpr > maxW) txt = txt.slice(0, -2) + '…';
        const tw = Math.min(maxW, ctx.measureText(txt).width + 12 * dpr);
        const bh = Math.round((close ? 18 : 14) * dpr);
        ctx.save();
        ctx.globalAlpha = close ? 0.92 : 0.66;
        ctx.fillStyle = 'rgba(13,17,23,0.82)';
        ctx.fillRect(pt.x - tw / 2, pt.y - bh / 2, tw, bh);
        ctx.fillStyle = color || '#38bdf8';
        ctx.fillText(txt, pt.x, pt.y + Math.round(fontPx * 0.34));
        ctx.restore();
      };
      // Hide ALL building labels once inside any building for a 100% clean interior visual space!
      if (!world.insideBuilding) {
        ZONES.forEach((z) => drawBuildingTag(z.x, 7.2, z.z, z.label, z.short, z.col));
        drawBuildingTag(0, 3.65, 5.9, '🚪 Enter Office HQ', '🚪 Office', '#38bdf8');
        (world.buildings || []).forEach((b) => {
          const shortLbl = `${b.emoji || '🏗️'} ${b.label}`;
          drawBuildingTag(b.x, (b.h || 6.2) + 2.2, b.z, shortLbl, shortLbl, b.accent || '#38bdf8');
        });
      }
      // Agent Nametags (compact & proximity-capped)
      ctx.font = `700 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`;
      ctx.textAlign = 'center';
      world.agents.forEach((a, i) => {
        if (world.controlWho === a.name) return;
        const pt = proj2d(a.x, 2.75, a.z);
        if (!pt || pt.d > 48 || pt.d < 2.2) return;
        const cTag = pt.d < 16 && a.career && a.career.title ? ` · ${a.career.emoji || ''}${a.career.title}` : '';
        const lbl = `${a.emoji} ${a.name}·L${a.level}${a.busy ? ' ⚡' : cTag}`;
        const tw = Math.min(W * 0.25, ctx.measureText(lbl).width + 12 * dpr);
        ctx.fillStyle = 'rgba(13,17,23,0.82)';
        ctx.fillRect(pt.x - tw / 2, pt.y - 9 * dpr, tw, 16 * dpr);
        ctx.fillStyle = a.busy ? '#4ade80' : AGENT_HEX[i];
        ctx.fillText(lbl, pt.x, pt.y + 3 * dpr);
      });
      // Top-Left Controlled Agent Status + Live Autonomous Sims Decisions Ticker!
      ctx.font = `700 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`;
      ctx.textAlign = 'left';
      let topY = 10 * dpr;
      if (world.controlWho !== 'Owner' || world.inCarId) {
        const me = world.agents.find((a) => a.name === world.controlWho);
        const cStr = me && me.career ? `${me.career.emoji || ''} ${me.career.title}` : 'Free Roam';
        const camStr = world.camMode === 'third' ? '3rd' : world.camMode === 'dog' ? 'Dog' : '1st';
        const spdStr = world.inCarId ? ` · 🚗 ${world.speedMph} MPH` : '';
        const badge = `🕹 ${world.controlWho} · ${cStr} · ${camStr}${spdStr}`;
        const bw = ctx.measureText(badge).width + 16 * dpr;
        ctx.fillStyle = 'rgba(13,17,23,0.84)';
        ctx.fillRect(10 * dpr, topY, bw, 19 * dpr);
        ctx.fillStyle = '#38bdf8';
        ctx.fillText(badge, 18 * dpr, topY + 13 * dpr);
        topY += 23 * dpr;
      }
      // Show latest 2 autonomous Sims agent decisions cleanly in top-left
      const latestDecs = (world.decisions || []).slice(-2).reverse();
      if (latestDecs.length && !world.insideBuilding) {
        ctx.font = `600 ${Math.round(8.6 * dpr)}px ui-monospace, monospace`;
        latestDecs.forEach((dec) => {
          const line = `🧠 ${dec.agent}: ${dec.reason || dec.activity}`.slice(0, 52);
          const lw = Math.min(W * 0.42, ctx.measureText(line).width + 14 * dpr);
          ctx.fillStyle = 'rgba(13,17,23,0.72)';
          ctx.fillRect(10 * dpr, topY, lw, 16 * dpr);
          ctx.fillStyle = '#cbd5e1';
          ctx.fillText(line, 16 * dpr, topY + 11 * dpr);
          topY += 18 * dpr;
        });
      }
      ctx.textAlign = 'center';
      // Center Crosshair
      ctx.strokeStyle = 'rgba(255,255,255,0.65)'; ctx.lineWidth = 1.6 * dpr;
      ctx.beginPath();
      ctx.moveTo(W / 2 - 7 * dpr, H / 2); ctx.lineTo(W / 2 + 7 * dpr, H / 2);
      ctx.moveTo(W / 2, H / 2 - 7 * dpr); ctx.lineTo(W / 2, H / 2 + 7 * dpr);
      ctx.stroke();
      // Top-Right Town Radar Mini-Map
      const mm = Math.round(104 * dpr), mx = W - mm - 12 * dpr, my = 12 * dpr;
      ctx.fillStyle = 'rgba(13,17,23,0.82)';
      ctx.fillRect(mx, my, mm, mm);
      ctx.strokeStyle = 'rgba(255,255,255,0.25)'; ctx.lineWidth = 1.2 * dpr;
      ctx.strokeRect(mx, my, mm, mm);
      const mapPt = (wx, wz) => [mx + (wx / 120 + 0.5) * mm, my + (wz / 120 + 0.5) * mm];
      ZONES.forEach((z) => {
        const [rx, ry] = mapPt(z.x, z.z);
        ctx.fillStyle = z.col;
        ctx.fillRect(rx - 3.5 * dpr, ry - 3.5 * dpr, 7 * dpr, 7 * dpr);
      });
      (world.buildings || []).forEach((b) => {
        const [rx, ry] = mapPt(b.x, b.z);
        ctx.fillStyle = b.accent || '#38bdf8';
        ctx.fillRect(rx - 3 * dpr, ry - 3 * dpr, 6 * dpr, 6 * dpr);
      });
      world.agents.forEach((a, i) => {
        const [ax, ay] = mapPt(a.x, a.z);
        ctx.fillStyle = AGENT_HEX[i];
        ctx.beginPath(); ctx.arc(ax, ay, 3 * dpr, 0, Math.PI * 2); ctx.fill();
      });
      const [px, py] = mapPt(world.cam.x, world.cam.z);
      ctx.fillStyle = '#ffffff';
      ctx.beginPath(); ctx.arc(px, py, 3.8 * dpr, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 1.8 * dpr;
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.lineTo(px + Math.sin(world.cam.yaw) * 14 * dpr, py + Math.cos(world.cam.yaw) * 14 * dpr);
      ctx.stroke();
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
        world.cam.yaw += (x - world.lookDrag.x) * 0.0055;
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

    const selAgent = h('select', {
      style: 'font-size:11.5px;padding:4px 7px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.18)',
      onchange: (e) => {
        world.controlWho = e.target.value;
        if (world.controlWho !== 'Owner') {
          const ag = world.agents.find((a) => a.name === world.controlWho);
          if (ag) { world.cam.x = ag.x; world.cam.z = ag.z + 1.5; }
        }
        CBM.toast(`Controlling: ${world.controlWho}`);
      },
    },
      h('option', { value: 'Owner', selected: world.controlWho === 'Owner', text: '👤 Play as Owner' }),
      ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: world.controlWho === nm, text: `🕹 Move ${nm}` })));

    const sendTarget = h('select', {
      style: 'font-size:11.5px;padding:4px 7px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.18)',
    },
      h('option', { value: 'all', text: 'Send: All Idle' }),
      ...AGENT_NAMES.map((nm) => h('option', { value: nm, text: `Send: ${nm}` })));

    const buildKind = h('select', {
      style: 'font-size:11.5px;padding:4px 7px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.18)',
    },
      h('option', { value: 'data_center', text: '🖥️ Data Center' }),
      h('option', { value: 'emergency_services', text: '🚨 Emergency Services HQ' }),
      h('option', { value: 'robotics_lab', text: '🤖 Robotics Lab' }),
      h('option', { value: 'coffee_roastery', text: '☕ Coffee Roastery' }),
      h('option', { value: 'observatory', text: '🔭 Sky Observatory' }),
      h('option', { value: 'salvage_yard', text: '🔧 Salvage Lab' }));

    const camSel = h('select', {
      style: 'font-size:11.5px;padding:4px 7px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.18)',
      title: 'Switch Camera POV [V]',
      onchange: (e) => cycleCamMode(e.target.value),
    },
      h('option', { value: 'fpv', selected: world.camMode === 'fpv', text: '👁 1st Person (FPV)' }),
      h('option', { value: 'third', selected: world.camMode === 'third', text: '🎥 3rd Person' }),
      h('option', { value: 'dog', selected: world.camMode === 'dog', text: '🐕 Dog / Low POV' }));

    const topControls = h('div', {
      style: 'display:flex;flex-wrap:wrap;align-items:center;gap:5px;padding:6px 8px;background:rgba(13,17,23,.94);border-bottom:1px solid rgba(255,255,255,.09);flex:none',
    },
      selAgent,
      camSel,
      sendTarget,
      ...ZONES.map((z) => h('button', {
        class: 'small',
        title: `Send agent to ${z.label}`,
        onclick: () => sendAgentTo(sendTarget.value, z.id),
      }, z.short)),
      buildKind,
      h('button', { class: 'small primary', title: 'Controlled agent constructs this 3D building ahead of you', onclick: () => buildNewStructure(buildKind.value) }, '🏗️ Build'),
      h('button', { class: 'small', title: 'Controlled agent optimizes 3D World textures & lighting', onclick: optimizeWorldImagery }, '✨ Optimize'),
      h('button', { class: 'small', title: 'Pick a new sentient daily career (e.g. Police Officer)', onclick: switchControlledCareer }, '🎭 Career'),
      h('button', { class: 'small', title: 'Share where you went & what you did with the Office team', onclick: shareOutingReport }, '📢 Share'),
      h('button', { class: 'small', title: 'Toggle autonomous Sims free-roam decisions', onclick: toggleAutonomy }, world.autonomy ? '🧠 Auto-Sim: ON' : '🧠 Auto-Sim: OFF'),
      h('button', { class: 'small', title: 'Have idle agents make a Sims decision right now', onclick: triggerSimStep }, '⚡ Sim Step'),
      h('button', { class: 'small', title: 'Socialize with nearby agent or use venue [F]', onclick: interactNearby }, '✨ Interact [F]'),
      h('button', { class: 'small', onclick: returnToOfficeDoor }, '🚪 Office'),
      h('button', { class: 'small', onclick: toggleCar }, '🚗 Drive'),
      h('button', { class: 'small', onclick: () => { world.sky = world.sky === 'day' ? 'sunset' : world.sky === 'sunset' ? 'night' : 'day'; } }, '☀️/🌙'),
      h('button', { class: 'small primary', style: 'margin-left:auto', onclick: () => toggleFullscreen() }, world.fullscreen ? '✕ Exit Full' : '⛶ Full'));

    // Floating Interior Decorator Bar (automatically appears when inside ANY building!)
    const decorKind = h('select', {
      style: 'font-size:11.5px;padding:4px 7px;border-radius:7px;background:#0d1117;color:#e6edf3;border:1px solid rgba(255,255,255,.22)',
    },
      h('option', { value: 'sofa', text: '🛋️ Sofa' }),
      h('option', { value: 'desk', text: '🖥️ Desk' }),
      h('option', { value: 'plant', text: '🪴 Plant' }),
      h('option', { value: 'tv', text: '📺 Wall TV' }),
      h('option', { value: 'lamp', text: '💡 Floor Lamp' }),
      h('option', { value: 'server_rack', text: '🗄️ Server Rack' }),
      h('option', { value: 'arcade', text: '🕹️ Arcade' }),
      h('option', { value: 'bed', text: '🛏️ Bed' }),
      h('option', { value: 'rug', text: '🧶 Rug' }),
      h('option', { value: 'coffee_bar', text: '☕ Espresso Bar' }));
    world.decorLabelEl = h('span', { style: 'font-size:11.5px;font-weight:700;color:#38bdf8' },
      world.insideBuilding ? `🛋️ Inside ${world.insideBuilding.label} · Decorate:` : '🛋️ Decorate Interior:');
    world.decorBarEl = h('div', {
      style: `position:absolute;top:10px;left:50%;transform:translateX(-50%);display:${world.insideBuilding ? 'flex' : 'none'};align-items:center;gap:6px;padding:6px 10px;border-radius:10px;background:rgba(13,17,23,.90);border:1px solid rgba(56,189,248,.45);z-index:6;backdrop-filter:blur(6px)`,
    },
      world.decorLabelEl,
      decorKind,
      h('button', { class: 'small primary', onclick: () => placeInteriorDecor(decorKind.value) }, '+ Place Here'),
      h('button', { class: 'small', onclick: undoInteriorDecor }, '↩ Undo'));

    const bottomHud = h('div', {
      style: 'position:absolute;left:12px;right:12px;bottom:12px;display:flex;align-items:flex-end;justify-content:space-between;pointer-events:none;z-index:5',
    },
      h('div', { style: 'display:grid;grid-template-columns:repeat(3,38px);gap:4px;pointer-events:auto' },
        h('span'), holdBtn('▲', 'w'), h('span'),
        holdBtn('◀', 'a'), holdBtn('▼', 's'), holdBtn('▶', 'd')),
      h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;pointer-events:auto' },
        ...ZONES.map((z) => h('button', {
          class: 'small',
          style: 'background:rgba(13,17,23,.82);color:#f8fafc;border:1px solid rgba(255,255,255,.22)',
          onclick: () => teleportPlayer(z.id),
        }, `Go ${z.short}`)),
        h('button', {
          class: 'small primary',
          onclick: toggleCar,
        }, '🚗 Car [E]')));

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
    optimizeWorldImagery, shareOutingReport, switchControlledCareer,
    triggerSimStep, toggleAutonomy, interactNearby,
  };
})();
