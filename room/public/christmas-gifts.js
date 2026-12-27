import * as THREE from './vendor/three.module.js';

const TAU = Math.PI * 2;

// ── Deterministic PRNG for reproducible botanical & sparkle placement ─────
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ── CanvasTexture helper (crisp sRGB output) ──────────────────────────────
function makeCanvasTexture(w, h, draw, { srgb = true, repeat = null, anisotropy = 4 } = {}) {
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  draw(ctx, w, h);
  const tex = new THREE.CanvasTexture(canvas);
  if (srgb) tex.colorSpace = THREE.SRGBColorSpace;
  if (repeat) {
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(repeat[0], repeat[1]);
  }
  tex.anisotropy = anisotropy;
  tex.needsUpdate = true;
  return tex;
}

// ── Vertex-colored Geometry Baker (for oak planter tub staves) ────────────
function createMeshBaker() {
  const positions = [];
  const normals = [];
  const colors = [];
  const indices = [];
  const tmpPos = new THREE.Vector3();
  const tmpNorm = new THREE.Vector3();
  const tmpScale = new THREE.Vector3();
  const tmpQuat = new THREE.Quaternion();
  const tmpEuler = new THREE.Euler();
  const tmpMat = new THREE.Matrix4();
  const tmpNMat = new THREE.Matrix3();
  const tmpCol = new THREE.Color();

  function pushGeo(geo, colorHex, x = 0, y = 0, z = 0, sx = 1, sy = 1, sz = 1, rot = null, shade = 1) {
    if (Array.isArray(rot)) {
      tmpEuler.set(rot[0] || 0, rot[1] || 0, rot[2] || 0, rot[3] || 'XYZ');
      tmpQuat.setFromEuler(tmpEuler);
    } else if (rot && rot.isQuaternion) {
      tmpQuat.copy(rot);
    } else {
      tmpQuat.identity();
    }
    tmpMat.compose(tmpPos.set(x, y, z), tmpQuat, tmpScale.set(sx, sy, sz));
    tmpNMat.getNormalMatrix(tmpMat);
    tmpCol.set(colorHex).multiplyScalar(shade);

    const posAttr = geo.attributes.position;
    const normAttr = geo.attributes.normal;
    const base = positions.length / 3;

    for (let i = 0; i < posAttr.count; i++) {
      tmpPos.fromBufferAttribute(posAttr, i).applyMatrix4(tmpMat);
      tmpNorm.fromBufferAttribute(normAttr, i).applyNormalMatrix(tmpNMat).normalize();
      positions.push(tmpPos.x, tmpPos.y, tmpPos.z);
      normals.push(tmpNorm.x, tmpNorm.y, tmpNorm.z);
      colors.push(tmpCol.r, tmpCol.g, tmpCol.b);
    }
    if (geo.index) {
      const arr = geo.index.array;
      for (let i = 0; i < arr.length; i++) indices.push(base + arr[i]);
    } else {
      for (let i = 0; i < posAttr.count; i++) indices.push(base + i);
    }
  }

  function buildGeometry() {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    g.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    g.setIndex(indices);
    g.computeBoundingSphere();
    return g;
  }

  return { pushGeo, buildGeometry };
}

// ── Shared Procedural Textures ────────────────────────────────────────────
function createWalnutTexture() {
  const rnd = mulberry32(20261225);
  return makeCanvasTexture(512, 256, (ctx, w, h) => {
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, '#4c2918');
    grad.addColorStop(0.5, '#5f3520');
    grad.addColorStop(1, '#3a1e11');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    for (let i = 0; i < 170; i++) {
      const y = rnd() * h;
      const amp = 2 + rnd() * 7;
      const freq = 0.008 + rnd() * 0.018;
      const phase = rnd() * TAU;
      ctx.beginPath();
      ctx.strokeStyle = i % 3 === 0 ? 'rgba(26,11,4,0.30)' : 'rgba(145,92,56,0.18)';
      ctx.lineWidth = 0.8 + rnd() * 2.2;
      for (let x = 0; x <= w; x += 12) {
        const yy = y + Math.sin(x * freq + phase) * amp;
        if (x === 0) ctx.moveTo(x, yy);
        else ctx.lineTo(x, yy);
      }
      ctx.stroke();
    }
    for (let i = 0; i < 240; i++) {
      ctx.fillStyle = 'rgba(22,10,4,0.15)';
      ctx.fillRect(rnd() * w, rnd() * h, 6 + rnd() * 24, 1);
    }
  }, { repeat: [2, 1] });
}

function createPlaqueTexture() {
  return makeCanvasTexture(768, 256, (ctx, w, h) => {
    const bg = ctx.createLinearGradient(0, 0, w, h);
    bg.addColorStop(0, '#f2d37c');
    bg.addColorStop(0.28, '#e0b758');
    bg.addColorStop(0.52, '#fbe49f');
    bg.addColorStop(0.76, '#c9983c');
    bg.addColorStop(1, '#e6c268');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    for (let y = 0; y < h; y += 2) {
      ctx.fillStyle = y % 4 === 0 ? 'rgba(255,250,232,0.11)' : 'rgba(92,58,14,0.07)';
      ctx.fillRect(0, y, w, 1);
    }

    ctx.strokeStyle = '#57360f';
    ctx.lineWidth = 5;
    ctx.strokeRect(14, 14, w - 28, h - 28);
    ctx.strokeStyle = 'rgba(255,248,218,0.68)';
    ctx.lineWidth = 2;
    ctx.strokeRect(20, 20, w - 40, h - 40);
    ctx.strokeStyle = '#6f4716';
    ctx.lineWidth = 2.5;
    ctx.strokeRect(27, 27, w - 54, h - 54);

    const drawStar = (cx, cy, rOuter, rInner) => {
      ctx.beginPath();
      for (let i = 0; i < 8; i++) {
        const a = (i * Math.PI) / 4;
        const r = i % 2 === 0 ? rOuter : rInner;
        const px = cx + Math.cos(a) * r;
        const py = cy + Math.sin(a) * r;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.fill();
    };
    ctx.fillStyle = '#633c11';
    for (const [sx, sy] of [[56, 54], [w - 56, 54], [56, h - 54], [w - 56, h - 54]]) {
      drawStar(sx, sy, 10, 4);
    }

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = '700 62px "Microsoft YaHei", "PingFang SC", "Noto Sans SC", serif';
    ctx.fillStyle = 'rgba(255,250,226,0.74)';
    const _petLbl = globalThis.__PET_NAME__ || '小宠';
    ctx.fillText(`2026 圣诞快乐 · ${_petLbl}`, w / 2 + 1.5, h * 0.46 + 2);
    ctx.fillStyle = '#2d1606';
    ctx.fillText(`2026 圣诞快乐 · ${_petLbl}`, w / 2, h * 0.46);

    ctx.font = '600 22px Georgia, "Times New Roman", serif';
    ctx.fillStyle = '#623c12';
    ctx.fillText('✦  MERRY CHRISTMAS · WHALE MUSIC BOX  ✦', w / 2, h * 0.78);
  });
}

function createLighthouseTexture() {
  return makeCanvasTexture(256, 256, (ctx, w, h) => {
    ctx.fillStyle = '#f8f3ea';
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#b91f28';
    ctx.fillRect(0, h * 0.14, w, h * 0.22);
    ctx.fillRect(0, h * 0.54, w, h * 0.22);
    ctx.fillStyle = '#382218';
    ctx.fillRect(w * 0.43, h * 0.78, w * 0.14, h * 0.22);
    ctx.fillStyle = '#ffd670';
    ctx.beginPath();
    ctx.arc(w * 0.5, h * 0.45, 8, 0, TAU);
    ctx.fill();
    ctx.strokeStyle = '#382218';
    ctx.lineWidth = 2.5;
    ctx.stroke();
  });
}

function createSnowflakeSpriteTexture() {
  return makeCanvasTexture(128, 128, (ctx, w, h) => {
    const cx = w / 2;
    const cy = h / 2;
    ctx.clearRect(0, 0, w, h);

    // Crisp luminous icy-white diamond snow glow that pops cleanly against warm walls
    const g = ctx.createRadialGradient(cx, cy, 4, cx, cy, w * 0.48);
    g.addColorStop(0.0, 'rgba(255,255,255,1.0)');
    g.addColorStop(0.42, 'rgba(255,255,255,0.98)');
    g.addColorStop(0.68, 'rgba(202,234,255,0.68)');
    g.addColorStop(1.0, 'rgba(186,226,255,0.0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);

    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = 'rgba(255,255,255,1.0)';
    ctx.lineWidth = 5.4;
    ctx.lineCap = 'round';
    for (let i = 0; i < 6; i++) {
      ctx.rotate(Math.PI / 3);
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(0, -42);
      ctx.moveTo(0, -22);
      ctx.lineTo(-12, -32);
      ctx.moveTo(0, -22);
      ctx.lineTo(12, -32);
      ctx.stroke();
    }
    ctx.restore();
  });
}

function createGlowHaloTexture(innerHex = '#fff5cc', midHex = 'rgba(255,190,82,0.52)') {
  return makeCanvasTexture(128, 128, (ctx, w, h) => {
    const cx = w / 2;
    const cy = h / 2;
    const g = ctx.createRadialGradient(cx, cy, 1, cx, cy, w * 0.48);
    g.addColorStop(0.0, innerHex);
    g.addColorStop(0.24, midHex);
    g.addColorStop(0.58, 'rgba(255,180,75,0.12)');
    g.addColorStop(1.0, 'rgba(255,170,60,0.0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);
  });
}

// ── High-Detail Botanical Norway-Spruce Bough Fan Texture (Alpha-Cutout) ──
function createSpruceBranchTexture(seed = 202601) {
  const rnd = mulberry32(seed);
  return makeCanvasTexture(512, 512, (ctx, w, h) => {
    ctx.clearRect(0, 0, w, h);

    // Helper: draw a rich feathered spruce twig bursting with dense individual pine needles
    const drawTwig = (x0, y0, x1, y1, widthStart, widthEnd, snowTip = true) => {
      const dx = x1 - x0;
      const dy = y1 - y0;
      const len = Math.hypot(dx, dy);
      const ang = Math.atan2(dy, dx);
      const steps = Math.max(16, Math.floor(len * 0.42));

      // Woody brown inner stem
      ctx.strokeStyle = '#3d2415';
      ctx.lineWidth = Math.max(2.5, widthStart * 0.12);
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();

      // Layer 1: deep shadow pine needles underneath for lush thickness
      // Layer 2: rich mid balsam-spruce needles
      // Layer 3: sunlit vibrant blue-spruce upper needles + delicate winter frost dusting at tips
      const palettes = [
        ['#0d2c1b', '#123922', '#164228'],
        ['#184a2d', '#1f5a37', '#256740'],
        ['#2c7449', '#368255', '#429062'],
      ];

      for (let layer = 0; layer < 3; layer++) {
        for (let i = 0; i <= steps; i++) {
          const f = i / steps;
          const bx = x0 + dx * f;
          const by = y0 + dy * f;
          const nLen = THREE.MathUtils.lerp(widthStart, widthEnd, f) * (0.76 + rnd() * 0.42) * (layer === 0 ? 1.08 : layer === 1 ? 0.96 : 0.80);

          for (const side of [-1, 1]) {
            const spread = (0.48 + (1 - f) * 0.34 + (rnd() - 0.5) * 0.22) * side;
            const nAng = ang + spread;
            const nx = bx + Math.cos(nAng) * nLen;
            const ny = by + Math.sin(nAng) * nLen;

            const pal = palettes[layer];
            ctx.strokeStyle = pal[Math.floor(rnd() * pal.length)];
            ctx.lineWidth = layer === 0 ? 5.6 : layer === 1 ? 4.4 : 3.2;
            ctx.beginPath();
            ctx.moveTo(bx, by);
            ctx.lineTo(nx, ny);
            ctx.stroke();

            // Delicate frosty winter-snow tips on outer sunlit needles (never washed-out sheets!)
            if (snowTip && layer === 2 && f > 0.56 && rnd() < (f - 0.42) * 0.95) {
              ctx.strokeStyle = rnd() > 0.35 ? 'rgba(244,250,252,0.92)' : 'rgba(218,236,244,0.82)';
              ctx.lineWidth = 3.0;
              ctx.beginPath();
              ctx.moveTo(bx + Math.cos(nAng) * nLen * 0.56, by + Math.sin(nAng) * nLen * 0.56);
              ctx.lineTo(nx, ny);
              ctx.stroke();
            }
          }
        }
      }

      // Lush needle rosette at the very tip of the twig
      for (let k = -4; k <= 4; k++) {
        const tAng = ang + k * 0.16;
        const tLen = widthEnd * (0.95 + rnd() * 0.35);
        ctx.strokeStyle = snowTip && Math.abs(k) <= 2 ? '#edf6f9' : '#2c754a';
        ctx.lineWidth = 3.6;
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x1 + Math.cos(tAng) * tLen, y1 + Math.sin(tAng) * tLen);
        ctx.stroke();
      }
    };

    // Build a full, bushy, asymmetrical natural spruce bough fan anchored at bottom-center (256, 488)
    // and fanning lushly upward toward (256, 36)!
    // Back lateral shoots
    drawTwig(256, 455, 86, 322, 66, 34, false);
    drawTwig(256, 455, 426, 322, 66, 34, false);
    // Mid lateral shoots
    drawTwig(256, 370, 58, 215, 62, 32, true);
    drawTwig(256, 370, 454, 215, 62, 32, true);
    // Upper lateral shoots
    drawTwig(256, 250, 114, 114, 52, 26, true);
    drawTwig(256, 250, 398, 114, 52, 26, true);
    // Fine upper-inner sub-shoots
    drawTwig(256, 175, 176, 68, 38, 22, true);
    drawTwig(256, 175, 336, 68, 38, 22, true);
    // Main central spruce spine (drawn last so it overlaps lushly on top!)
    drawTwig(256, 488, 256, 38, 76, 34, true);
  });
}

function createTreeSkirtTexture() {
  return makeCanvasTexture(512, 512, (ctx, w, h) => {
    const cx = w / 2;
    const cy = h / 2;
    const R = w * 0.49;

    const baseGrad = ctx.createRadialGradient(cx, cy, R * 0.14, cx, cy, R);
    baseGrad.addColorStop(0, '#6a121d');
    baseGrad.addColorStop(0.52, '#961c29');
    baseGrad.addColorStop(0.76, '#801623');
    baseGrad.addColorStop(0.84, '#f5ecd9');
    baseGrad.addColorStop(0.95, '#f2e4ca');
    baseGrad.addColorStop(1, '#d9ab50');
    ctx.fillStyle = baseGrad;
    ctx.fillRect(0, 0, w, h);

    for (let r = R * 0.24; r < R * 0.96; r += 7) {
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, TAU);
      ctx.strokeStyle = r > R * 0.79 && r < R * 0.94
        ? 'rgba(166,120,66,0.16)'
        : 'rgba(255,220,210,0.09)';
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 4]);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    const drawNordicFlake = (x, y, size, color) => {
      ctx.save();
      ctx.translate(x, y);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.4;
      for (let i = 0; i < 6; i++) {
        ctx.rotate(Math.PI / 3);
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.lineTo(0, -size);
        ctx.moveTo(0, -size * 0.55);
        ctx.lineTo(-size * 0.3, -size * 0.8);
        ctx.moveTo(0, -size * 0.55);
        ctx.lineTo(size * 0.3, -size * 0.8);
        ctx.stroke();
      }
      ctx.restore();
    };

    const ringCount = 16;
    for (let i = 0; i < ringCount; i++) {
      const a = (i / ringCount) * TAU;
      drawNordicFlake(cx + Math.cos(a) * R * 0.67, cy + Math.sin(a) * R * 0.67, 13, '#f7ecd6');
      const a2 = a + Math.PI / ringCount;
      ctx.fillStyle = '#e5bd67';
      ctx.beginPath();
      ctx.arc(cx + Math.cos(a2) * R * 0.67, cy + Math.sin(a2) * R * 0.67, 4.5, 0, TAU);
      ctx.fill();
    }

    ctx.strokeStyle = '#991f2d';
    ctx.lineWidth = 4;
    ctx.setLineDash([7, 5]);
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.825, 0, TAU);
    ctx.stroke();
    ctx.setLineDash([]);

    const scallops = 32;
    ctx.strokeStyle = '#d4a342';
    ctx.lineWidth = 5;
    ctx.beginPath();
    for (let i = 0; i <= scallops * 8; i++) {
      const t = (i / (scallops * 8)) * TAU;
      const r = R * 0.935 + Math.abs(Math.sin(t * scallops * 0.5)) * 10;
      const px = cx + Math.cos(t) * r;
      const py = cy + Math.sin(t) * r;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.stroke();
  });
}

function createCandyCaneTexture() {
  return makeCanvasTexture(256, 256, (ctx, w, h) => {
    ctx.fillStyle = '#fffaf2';
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#d42632';
    for (let i = -h; i < w + h; i += 44) {
      ctx.beginPath();
      ctx.moveTo(i, 0);
      ctx.lineTo(i + 20, 0);
      ctx.lineTo(i + 20 - h, h);
      ctx.lineTo(i - h, h);
      ctx.closePath();
      ctx.fill();
    }
    ctx.fillStyle = '#2a7d46';
    for (let i = -h + 26; i < w + h; i += 44) {
      ctx.beginPath();
      ctx.moveTo(i, 0);
      ctx.lineTo(i + 4, 0);
      ctx.lineTo(i + 4 - h, h);
      ctx.lineTo(i - h, h);
      ctx.closePath();
      ctx.fill();
    }
  }, { repeat: [1, 3] });
}

function createGiftTagTexture() {
  return makeCanvasTexture(420, 232, (ctx, w, h) => {
    ctx.fillStyle = '#fbf3e1';
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = '#c89b44';
    ctx.lineWidth = 8;
    ctx.strokeRect(12, 12, w - 24, h - 24);
    ctx.strokeStyle = '#a3242f';
    ctx.lineWidth = 3;
    ctx.strokeRect(22, 22, w - 44, h - 44);
    ctx.fillStyle = '#b98932';
    ctx.beginPath();
    ctx.arc(42, h / 2, 11, 0, TAU);
    ctx.fill();
    ctx.fillStyle = '#4f2818';
    ctx.beginPath();
    ctx.arc(42, h / 2, 5.5, 0, TAU);
    ctx.fill();

    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = '#74121d';
    ctx.font = '700 58px "KaiTi", "STKaiti", "Microsoft YaHei", serif';
    ctx.fillText(`给${globalThis.__PET_NAME__ || '小宠'} · 主人`, w * 0.58, h * 0.44);
    ctx.fillStyle = '#235e3d';
    ctx.font = '700 25px "Microsoft YaHei", sans-serif';
    ctx.fillText('★ 2026 圣诞快乐 ★', w * 0.58, h * 0.77);
  });
}

function createGiftWrapTexture(baseHex, patternHex, kind = 'stars') {
  return makeCanvasTexture(256, 256, (ctx, w, h) => {
    ctx.fillStyle = baseHex;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = patternHex;
    ctx.strokeStyle = patternHex;
    if (kind === 'stars') {
      const rnd = mulberry32(8831);
      for (let i = 0; i < 42; i++) {
        const x = rnd() * w;
        const y = rnd() * h;
        const r = 3 + rnd() * 5;
        ctx.beginPath();
        for (let k = 0; k < 8; k++) {
          const a = (k * Math.PI) / 4;
          const rr = k % 2 === 0 ? r : r * 0.35;
          if (k === 0) ctx.moveTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr);
          else ctx.lineTo(x + Math.cos(a) * rr, y + Math.sin(a) * rr);
        }
        ctx.closePath();
        ctx.fill();
      }
    } else if (kind === 'plaid') {
      ctx.globalAlpha = 0.28;
      for (let i = 0; i < w; i += 32) {
        ctx.fillRect(i, 0, 8, h);
        ctx.fillRect(0, i, w, 8);
      }
      ctx.globalAlpha = 0.55;
      ctx.fillStyle = '#e8c468';
      for (let i = 16; i < w; i += 32) {
        ctx.fillRect(i, 0, 2, h);
        ctx.fillRect(0, i, w, 2);
      }
      ctx.globalAlpha = 1;
    } else {
      for (let y = 16; y < h; y += 32) {
        for (let x = 16 + ((y / 32) % 2) * 16; x < w; x += 32) {
          ctx.beginPath();
          ctx.arc(x, y, 3.8, 0, TAU);
          ctx.fill();
        }
      }
    }
  });
}

// ── Custom Fresnel Crystal Glass Rim Shader (hand-blown crystal clarity) ──
function createCrystalFresnelMaterial() {
  return new THREE.ShaderMaterial({
    uniforms: {
      uRimColor: { value: new THREE.Color(0xcceeff) },
      uWarmColor: { value: new THREE.Color(0xffecc4) },
      uIntensity: { value: 0.44 },
    },
    vertexShader: `
      varying vec3 vNormalW;
      varying vec3 vViewW;
      varying vec3 vLocalPos;
      void main() {
        vLocalPos = position;
        vec4 worldPos = modelMatrix * vec4(position, 1.0);
        vNormalW = normalize(mat3(modelMatrix) * normal);
        vViewW = normalize(cameraPosition - worldPos.xyz);
        gl_Position = projectionMatrix * viewMatrix * worldPos;
      }
    `,
    fragmentShader: `
      uniform vec3 uRimColor;
      uniform vec3 uWarmColor;
      uniform float uIntensity;
      varying vec3 vNormalW;
      varying vec3 vViewW;
      varying vec3 vLocalPos;
      void main() {
        vec3 N = normalize(vNormalW);
        vec3 V = normalize(vViewW);
        float ndotv = clamp(dot(N, V), 0.0, 1.0);
        float fresnel = pow(1.0 - ndotv, 3.7);
        vec3 L1 = normalize(vec3(-0.48, 0.78, 0.56));
        vec3 H1 = normalize(L1 + V);
        float spec1 = pow(max(dot(N, H1), 0.0), 210.0);
        vec3 nLoc = normalize(vLocalPos);
        float arcDot = dot(nLoc, normalize(vec3(-0.56, 0.62, 0.55)));
        float arc = smoothstep(0.87, 0.965, arcDot) * (1.0 - smoothstep(0.965, 0.992, arcDot));
        vec3 L2 = normalize(vec3(0.68, 0.28, 0.60));
        vec3 H2 = normalize(L2 + V);
        float spec2 = pow(max(dot(N, H2), 0.0), 96.0);

        vec3 col = uRimColor * (fresnel * 0.72 + arc * 0.50) + vec3(1.0) * (spec1 * 1.10) + uWarmColor * (spec2 * 0.40);
        float alpha = clamp((fresnel * 0.44 + spec1 * 0.88 + arc * 0.30 + spec2 * 0.26) * uIntensity, 0.0, 0.82);
        gl_FragColor = vec4(col, alpha);
      }
    `,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    side: THREE.FrontSide,
  });
}

// ── Sculpted Cute Coastal Chibi Blue Whale in Santa Hat & Scarf ───────────
function buildSantaWhale() {
  const whale = new THREE.Group();
  whale.name = 'santa-blue-whale';

  const whaleBlue = new THREE.MeshStandardMaterial({
    color: 0x2674be,
    roughness: 0.30,
    metalness: 0.05,
  });
  const whaleBelly = new THREE.MeshStandardMaterial({
    color: 0xf4f8fc,
    roughness: 0.42,
    metalness: 0.02,
  });
  const eyeMat = new THREE.MeshStandardMaterial({
    color: 0x0e1622,
    roughness: 0.06,
    metalness: 0.25,
  });
  const catchlightMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const cheekMat = new THREE.MeshStandardMaterial({
    color: 0xf4829a,
    roughness: 0.52,
    transparent: true,
    opacity: 0.88,
  });
  const santaRed = new THREE.MeshStandardMaterial({
    color: 0xc21626,
    roughness: 0.54,
    metalness: 0.04,
  });
  const furWhite = new THREE.MeshStandardMaterial({
    color: 0xfefcf8,
    roughness: 0.88,
  });
  const scarfCream = new THREE.MeshStandardMaterial({
    color: 0xf7ecd8,
    roughness: 0.78,
  });
  const scarfGold = new THREE.MeshStandardMaterial({
    color: 0xe6bf5e,
    roughness: 0.30,
    metalness: 0.62,
  });

  // Sculpted plump whale torso (+X is rounded face/brow, -X is swept tail)
  const bodyGeo = new THREE.SphereGeometry(1, 32, 24);
  const pos = bodyGeo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i);
    let y = pos.getY(i);
    let z = pos.getZ(i);
    const frontFactor = Math.max(0, x);
    const tailFactor = Math.max(0, -x);
    const taper = 1.0 - tailFactor * 0.56 + frontFactor * 0.14;
    const archY = tailFactor * tailFactor * 0.25 - frontFactor * 0.04;
    x = x * 0.029;
    y = (y * 0.0188 * taper) + archY * 0.015;
    z = z * 0.0188 * taper;
    if (x > 0.008 && y > 0) y *= 1.09;
    pos.setXYZ(i, x, y, z);
  }
  bodyGeo.computeVertexNormals();
  whale.add(new THREE.Mesh(bodyGeo, whaleBlue));

  const bellyGeo = new THREE.SphereGeometry(1, 24, 18);
  const bPos = bellyGeo.attributes.position;
  for (let i = 0; i < bPos.count; i++) {
    const x = bPos.getX(i);
    const y = bPos.getY(i);
    const z = bPos.getZ(i);
    const tailFactor = Math.max(0, -x);
    const taper = 1.0 - tailFactor * 0.52;
    bPos.setXYZ(i, x * 0.0248 + 0.0034, y * 0.0118 * taper - 0.0076, z * 0.0158 * taper);
  }
  bellyGeo.computeVertexNormals();
  whale.add(new THREE.Mesh(bellyGeo, whaleBelly));

  for (const sign of [-1, 1]) {
    const fluke = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), whaleBlue);
    fluke.scale.set(0.0098, 0.0027, 0.0148);
    fluke.position.set(-0.0305, 0.0058, sign * 0.0088);
    fluke.rotation.set(sign * 0.14, sign * 0.52, -0.34);
    whale.add(fluke);
  }

  for (const sign of [-1, 1]) {
    const flipper = new THREE.Mesh(new THREE.SphereGeometry(1, 14, 10), whaleBlue);
    flipper.scale.set(0.0108, 0.0030, 0.0064);
    flipper.position.set(0.003, -0.0078, sign * 0.0186);
    flipper.rotation.set(sign * 0.42, sign * -0.45, -0.25);
    whale.add(flipper);
  }

  for (const sign of [-1, 1]) {
    const eye = new THREE.Mesh(new THREE.SphereGeometry(0.0034, 14, 10), eyeMat);
    eye.position.set(0.0188, 0.0030, sign * 0.0152);
    whale.add(eye);
    const sparkle = new THREE.Mesh(new THREE.SphereGeometry(0.0012, 8, 8), catchlightMat);
    sparkle.position.set(0.0210, 0.0044, sign * 0.0172);
    whale.add(sparkle);
    const cheek = new THREE.Mesh(new THREE.SphereGeometry(0.0038, 12, 8), cheekMat);
    cheek.scale.set(1.18, 0.68, 0.45);
    cheek.position.set(0.0155, -0.0020, sign * 0.0168);
    whale.add(cheek);
  }

  const smileCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.020, -0.0036, -0.0128),
    new THREE.Vector3(0.0288, -0.0056, -0.005),
    new THREE.Vector3(0.0310, -0.0052, 0.0),
    new THREE.Vector3(0.0288, -0.0056, 0.005),
    new THREE.Vector3(0.020, -0.0036, 0.0128),
  ]);
  whale.add(new THREE.Mesh(new THREE.TubeGeometry(smileCurve, 20, 0.00085, 6, false), eyeMat));

  const scarfRing = new THREE.Mesh(new THREE.TorusGeometry(0.0180, 0.0032, 10, 28), santaRed);
  scarfRing.position.set(0.003, -0.0008, 0);
  scarfRing.rotation.y = Math.PI / 2;
  scarfRing.scale.set(1.06, 1.0, 1.0);
  whale.add(scarfRing);

  const scarfStripe = new THREE.Mesh(new THREE.TorusGeometry(0.0183, 0.0013, 8, 28), scarfCream);
  scarfStripe.position.set(0.0048, -0.0008, 0);
  scarfStripe.rotation.y = Math.PI / 2;
  scarfStripe.scale.set(1.06, 1.0, 1.0);
  whale.add(scarfStripe);

  const tailCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.003, -0.004, 0.0176),
    new THREE.Vector3(-0.004, -0.007, 0.0210),
    new THREE.Vector3(-0.013, -0.0085, 0.0195),
    new THREE.Vector3(-0.0195, -0.0072, 0.0170),
  ]);
  const scarfTail = new THREE.Mesh(new THREE.TubeGeometry(tailCurve, 14, 0.0026, 8, false), santaRed);
  scarfTail.scale.set(1, 0.72, 1.15);
  whale.add(scarfTail);

  const fringe = new THREE.Mesh(new THREE.SphereGeometry(0.0024, 8, 8), scarfGold);
  fringe.position.set(-0.020, -0.0052, 0.0188);
  whale.add(fringe);

  // Jaunty Red-and-White Santa Hat perched cleanly on the rounded forehead (zero forehead poke-through!)
  const hat = new THREE.Group();
  hat.position.set(0.0112, 0.0196, 0.001);
  hat.rotation.set(0.10, 0.0, -0.16);
  whale.add(hat);

  // Inner solid white cap cushion closing the hat brim cleanly
  const hatBaseCap = new THREE.Mesh(new THREE.CylinderGeometry(0.0102, 0.0106, 0.0035, 20), furWhite);
  hatBaseCap.position.y = 0.0005;
  hat.add(hatBaseCap);

  const brimBase = new THREE.Mesh(new THREE.TorusGeometry(0.0106, 0.0033, 10, 24), furWhite);
  brimBase.rotation.x = Math.PI / 2;
  hat.add(brimBase);
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * TAU;
    const puff = new THREE.Mesh(new THREE.SphereGeometry(0.0036, 8, 8), furWhite);
    puff.position.set(Math.cos(a) * 0.0106, 0.0004, Math.sin(a) * 0.0106);
    hat.add(puff);
  }

  const hatSpine = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, 0.001, 0),
    new THREE.Vector3(-0.001, 0.0115, 0.0005),
    new THREE.Vector3(-0.0058, 0.0198, 0.0025),
    new THREE.Vector3(-0.0132, 0.0212, 0.0055),
    new THREE.Vector3(-0.0182, 0.0158, 0.0074),
  ]);
  const hatSegs = 22;
  const hatRadial = 16;
  const frames = hatSpine.computeFrenetFrames(hatSegs, false);
  const hatPts = hatSpine.getPoints(hatSegs);
  const hVerts = [];
  const hIdx = [];
  for (let i = 0; i <= hatSegs; i++) {
    const t = i / hatSegs;
    const rad = Math.max(0.0012, 0.0110 * Math.pow(1 - t, 1.05));
    const c = hatPts[i];
    const N = frames.normals[i];
    const B = frames.binormals[i];
    for (let j = 0; j <= hatRadial; j++) {
      const a = (j / hatRadial) * TAU;
      const cos = Math.cos(a);
      const sin = Math.sin(a);
      hVerts.push(
        c.x + rad * (cos * N.x + sin * B.x),
        c.y + rad * (cos * N.y + sin * B.y),
        c.z + rad * (cos * N.z + sin * B.z)
      );
    }
  }
  for (let i = 0; i < hatSegs; i++) {
    for (let j = 0; j < hatRadial; j++) {
      const a = i * (hatRadial + 1) + j;
      const b = (i + 1) * (hatRadial + 1) + j;
      hIdx.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }
  const hatGeo = new THREE.BufferGeometry();
  hatGeo.setAttribute('position', new THREE.Float32BufferAttribute(hVerts, 3));
  hatGeo.setIndex(hIdx);
  hatGeo.computeVertexNormals();
  hat.add(new THREE.Mesh(hatGeo, santaRed));

  const pom = new THREE.Mesh(new THREE.SphereGeometry(0.0049, 12, 10), furWhite);
  pom.position.set(-0.0192, 0.0148, 0.0078);
  hat.add(pom);

  return whale;
}

// ── Micro Frosted Pine Tree inside the Snow Globe ─────────────────────────
function buildMicroFrostedPine(height = 0.028) {
  const pine = new THREE.Group();
  const trunkMat = new THREE.MeshStandardMaterial({ color: 0x54321e, roughness: 0.85 });
  const spruceDark = new THREE.MeshStandardMaterial({ color: 0x164a2d, roughness: 0.78 });
  const spruceMid = new THREE.MeshStandardMaterial({ color: 0x20613c, roughness: 0.76 });
  const snowCap = new THREE.MeshStandardMaterial({
    color: 0xf4f9fc,
    roughness: 0.68,
    emissive: 0x162535,
    emissiveIntensity: 0.10,
  });

  const trunk = new THREE.Mesh(new THREE.CylinderGeometry(height * 0.055, height * 0.085, height * 0.28, 8), trunkMat);
  trunk.position.y = height * 0.14;
  pine.add(trunk);

  const tiers = 4;
  for (let i = 0; i < tiers; i++) {
    const f = i / (tiers - 1);
    const r = height * (0.35 - f * 0.21);
    const th = height * (0.34 - f * 0.05);
    const y = height * (0.30 + f * 0.56);
    const cone = new THREE.Mesh(new THREE.ConeGeometry(r, th, 9), i % 2 === 0 ? spruceDark : spruceMid);
    cone.position.y = y;
    cone.rotation.y = i * 0.65;
    pine.add(cone);

    const snow = new THREE.Mesh(new THREE.ConeGeometry(r * 0.78, th * 0.46, 9), snowCap);
    snow.position.y = y + th * 0.29;
    snow.rotation.y = i * 0.65 + 0.3;
    pine.add(snow);
  }
  return pine;
}

// ── PIECE 1: 圣诞鲸鱼雪花水晶球（八音盒） ─────────────────────────────────
function buildSnowGlobe(anchorPos) {
  const group = new THREE.Group();
  group.name = 'christmas-snow-globe';
  group.position.set(anchorPos[0], anchorPos[1], anchorPos[2]);
  group.rotation.y = 0.64;
  group.scale.setScalar(1.06);

  const walnutTex = createWalnutTexture();
  const plaqueTex = createPlaqueTexture();
  const lighthouseTex = createLighthouseTexture();
  const snowTex = createSnowflakeSpriteTexture();
  const warmHaloTex = createGlowHaloTexture('#fff5cc', 'rgba(255,186,78,0.48)');

  const walnutMat = new THREE.MeshStandardMaterial({
    map: walnutTex,
    roughness: 0.34,
    metalness: 0.06,
  });
  const brassMat = new THREE.MeshStandardMaterial({
    color: 0xe2bc66,
    roughness: 0.22,
    metalness: 0.88,
  });
  const antiqueBrassMat = new THREE.MeshStandardMaterial({
    color: 0xc99c45,
    roughness: 0.30,
    metalness: 0.82,
  });
  const feltMat = new THREE.MeshStandardMaterial({
    color: 0x5c1822,
    roughness: 0.96,
  });

  // 1. Soft crimson felt pad seated flush on tabletop (y = 0)
  const feltPad = new THREE.Mesh(new THREE.CylinderGeometry(0.088, 0.089, 0.003, 40), feltMat);
  feltPad.position.y = 0.0015;
  feltPad.receiveShadow = true;
  group.add(feltPad);

  // 2. Sculpted Lathe-turned walnut pedestal (y = 0.003 .. 0.088)
  const profile = [
    new THREE.Vector2(0.000, 0.003),
    new THREE.Vector2(0.091, 0.003),
    new THREE.Vector2(0.092, 0.008),
    new THREE.Vector2(0.089, 0.014),
    new THREE.Vector2(0.083, 0.018),
    new THREE.Vector2(0.078, 0.026),
    new THREE.Vector2(0.075, 0.042),
    new THREE.Vector2(0.077, 0.058),
    new THREE.Vector2(0.082, 0.068),
    new THREE.Vector2(0.084, 0.074),
    new THREE.Vector2(0.081, 0.081),
    new THREE.Vector2(0.079, 0.086),
    new THREE.Vector2(0.072, 0.087),
    new THREE.Vector2(0.000, 0.087),
  ];
  const pedestal = new THREE.Mesh(new THREE.LatheGeometry(profile, 48), walnutMat);
  pedestal.castShadow = true;
  pedestal.receiveShadow = true;
  group.add(pedestal);

  // 3. Brushed Brass Moulding Rings & 36-Bead Pearl Collar
  const bottomTrim = new THREE.Mesh(new THREE.TorusGeometry(0.090, 0.0026, 12, 48), brassMat);
  bottomTrim.rotation.x = Math.PI / 2;
  bottomTrim.position.y = 0.0135;
  group.add(bottomTrim);

  const midTrim = new THREE.Mesh(new THREE.TorusGeometry(0.0825, 0.0022, 10, 48), antiqueBrassMat);
  midTrim.rotation.x = Math.PI / 2;
  midTrim.position.y = 0.0695;
  group.add(midTrim);

  const upperCollar = new THREE.Mesh(new THREE.TorusGeometry(0.0812, 0.0036, 14, 48), brassMat);
  upperCollar.rotation.x = Math.PI / 2;
  upperCollar.position.y = 0.0835;
  group.add(upperCollar);

  const beadCount = 36;
  const beadMesh = new THREE.InstancedMesh(new THREE.SphereGeometry(0.0028, 10, 8), brassMat, beadCount);
  const dummy = new THREE.Object3D();
  for (let i = 0; i < beadCount; i++) {
    const a = (i / beadCount) * TAU;
    dummy.position.set(Math.cos(a) * 0.0838, 0.0745, Math.sin(a) * 0.0838);
    dummy.rotation.set(0, 0, 0);
    dummy.scale.setScalar(1);
    dummy.updateMatrix();
    beadMesh.setMatrixAt(i, dummy.matrix);
  }
  beadMesh.instanceMatrix.needsUpdate = true;
  group.add(beadMesh);

  // 4. Curved Golden Engraved Plaque ("2026 圣诞快乐")
  const plaqueSpan = 0.88;
  const plaqueRadius = 0.0785;
  const plaqueH = 0.030;
  const plaqueY = 0.043;
  const plaqueFrame = new THREE.Mesh(
    new THREE.CylinderGeometry(plaqueRadius + 0.0006, plaqueRadius + 0.0006, plaqueH + 0.004, 24, 1, true, -plaqueSpan * 0.54, plaqueSpan * 1.08),
    antiqueBrassMat
  );
  plaqueFrame.position.y = plaqueY;
  group.add(plaqueFrame);

  const plaqueFace = new THREE.Mesh(
    new THREE.CylinderGeometry(plaqueRadius + 0.0014, plaqueRadius + 0.0014, plaqueH, 24, 1, true, -plaqueSpan * 0.5, plaqueSpan),
    new THREE.MeshStandardMaterial({ map: plaqueTex, roughness: 0.28, metalness: 0.56 })
  );
  plaqueFace.position.y = plaqueY;
  group.add(plaqueFace);

  for (const sA of [-0.46, 0.46]) {
    for (const sY of [-0.0115, 0.0115]) {
      const a = sA * plaqueSpan;
      const rivet = new THREE.Mesh(new THREE.SphereGeometry(0.0014, 8, 6), brassMat);
      rivet.position.set(Math.sin(a) * (plaqueRadius + 0.0018), plaqueY + sY, Math.cos(a) * (plaqueRadius + 0.0018));
      group.add(rivet);
    }
  }

  // 5. Side Brass Butterfly / T-Bar Wind-Up Key (+X)
  const escutcheon = new THREE.Mesh(new THREE.CylinderGeometry(0.0115, 0.0125, 0.004, 20), antiqueBrassMat);
  escutcheon.rotation.z = Math.PI / 2;
  escutcheon.position.set(0.0765, 0.043, 0);
  group.add(escutcheon);

  const windKey = new THREE.Group();
  windKey.name = 'music-box-wind-key';
  windKey.position.set(0.078, 0.043, 0);
  group.add(windKey);

  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0030, 0.0034, 0.022, 12), brassMat);
  shaft.rotation.z = Math.PI / 2;
  shaft.position.x = 0.011;
  windKey.add(shaft);
  const shaftRing = new THREE.Mesh(new THREE.TorusGeometry(0.0044, 0.0014, 8, 16), brassMat);
  shaftRing.rotation.y = Math.PI / 2;
  shaftRing.position.x = 0.012;
  windKey.add(shaftRing);
  const keyHub = new THREE.Mesh(new THREE.SphereGeometry(0.0048, 12, 10), brassMat);
  keyHub.position.x = 0.022;
  windKey.add(keyHub);
  for (const s of [-1, 1]) {
    const loop = new THREE.Mesh(new THREE.TorusGeometry(0.0092, 0.0021, 10, 20), brassMat);
    loop.scale.set(0.76, 1.18, 1);
    loop.position.set(0.022, s * 0.0118, 0);
    windKey.add(loop);
    const bar = new THREE.Mesh(new THREE.CylinderGeometry(0.0018, 0.0018, 0.010, 8), brassMat);
    bar.position.set(0.022, s * 0.006, 0);
    windKey.add(bar);
  }

  // 6. Winter Sea Diorama Inside the Crystal Dome
  const diorama = new THREE.Group();
  diorama.name = 'winter-sea-diorama';
  group.add(diorama);

  const seaBed = new THREE.Mesh(
    new THREE.CylinderGeometry(0.0745, 0.075, 0.006, 40),
    new THREE.MeshStandardMaterial({ color: 0x0f3c63, roughness: 0.42, metalness: 0.10 })
  );
  seaBed.position.y = 0.0885;
  diorama.add(seaBed);

  const oceanGeo = new THREE.CircleGeometry(0.0742, 44);
  oceanGeo.rotateX(-Math.PI / 2);
  const oPos = oceanGeo.attributes.position;
  for (let i = 0; i < oPos.count; i++) {
    const ox = oPos.getX(i);
    const oz = oPos.getZ(i);
    const rr = Math.hypot(ox, oz);
    oPos.setY(i, Math.sin(rr * 135) * 0.0010 + Math.cos(ox * 90 + oz * 70) * 0.0005);
  }
  oceanGeo.computeVertexNormals();
  const oceanSurface = new THREE.Mesh(
    oceanGeo,
    new THREE.MeshPhysicalMaterial({
      color: 0x42b2de,
      emissive: 0x0e3856,
      emissiveIntensity: 0.22,
      roughness: 0.12,
      metalness: 0.08,
      transparent: true,
      opacity: 0.84,
      clearcoat: 0.90,
    })
  );
  oceanSurface.position.y = 0.0925;
  diorama.add(oceanSurface);

  const rockMat = new THREE.MeshStandardMaterial({ color: 0x4f6070, roughness: 0.88 });
  const snowMat = new THREE.MeshStandardMaterial({
    color: 0xf4faff,
    roughness: 0.68,
    emissive: 0x16283a,
    emissiveIntensity: 0.10,
  });

  const islandBase = new THREE.Mesh(new THREE.CylinderGeometry(0.024, 0.032, 0.013, 18), rockMat);
  islandBase.scale.set(1.20, 1.0, 0.92);
  islandBase.position.set(-0.028, 0.095, -0.022);
  diorama.add(islandBase);

  const islandSnow = new THREE.Mesh(new THREE.SphereGeometry(0.0285, 20, 14, 0, TAU, 0, Math.PI * 0.56), snowMat);
  islandSnow.scale.set(1.15, 0.44, 0.90);
  islandSnow.position.set(-0.028, 0.099, -0.022);
  diorama.add(islandSnow);

  const foamRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.031, 0.0018, 8, 28),
    new THREE.MeshBasicMaterial({ color: 0xeef9ff, transparent: true, opacity: 0.72 })
  );
  foamRing.rotation.x = Math.PI / 2;
  foamRing.scale.set(1.16, 0.90, 1);
  foamRing.position.set(-0.028, 0.0928, -0.022);
  diorama.add(foamRing);

  for (const [px, py, pz, ph, rot] of [
    [-0.013, 0.105, -0.031, 0.029, 0.3],
    [-0.047, 0.102, -0.011, 0.024, 1.5],
    [-0.023, 0.104, -0.038, 0.021, 2.4],
  ]) {
    const pTree = buildMicroFrostedPine(ph);
    pTree.position.set(px, py, pz);
    pTree.rotation.y = rot;
    diorama.add(pTree);
  }

  // Glowing Golden Mini Coastal Lighthouse
  const lighthouse = new THREE.Group();
  lighthouse.position.set(-0.035, 0.108, -0.022);
  lighthouse.rotation.y = 0.5;
  diorama.add(lighthouse);

  const lhTower = new THREE.Mesh(
    new THREE.CylinderGeometry(0.0056, 0.0086, 0.034, 18),
    new THREE.MeshStandardMaterial({ map: lighthouseTex, roughness: 0.42 })
  );
  lhTower.position.y = 0.017;
  lighthouse.add(lhTower);

  const lhDeck = new THREE.Mesh(
    new THREE.CylinderGeometry(0.0076, 0.0068, 0.0024, 18),
    new THREE.MeshStandardMaterial({ color: 0x322826, roughness: 0.5, metalness: 0.5 })
  );
  lhDeck.position.y = 0.0348;
  lighthouse.add(lhDeck);

  const lhLanternMat = new THREE.MeshStandardMaterial({
    color: 0xffeba8,
    emissive: 0xffb336,
    emissiveIntensity: 1.75,
    roughness: 0.18,
  });
  const lhLantern = new THREE.Mesh(new THREE.CylinderGeometry(0.0052, 0.0052, 0.0076, 14), lhLanternMat);
  lhLantern.position.y = 0.0398;
  lighthouse.add(lhLantern);

  const lhCap = new THREE.Mesh(
    new THREE.ConeGeometry(0.0072, 0.0082, 16),
    new THREE.MeshStandardMaterial({ color: 0xb21e28, roughness: 0.45 })
  );
  lhCap.position.y = 0.0476;
  lighthouse.add(lhCap);
  const lhFinial = new THREE.Mesh(new THREE.SphereGeometry(0.0016, 8, 8), brassMat);
  lhFinial.position.y = 0.0522;
  lighthouse.add(lhFinial);

  const lhHaloMat = new THREE.SpriteMaterial({
    map: warmHaloTex,
    color: 0xffcb62,
    transparent: true,
    opacity: 0.55,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const lhHalo = new THREE.Sprite(lhHaloMat);
  lhHalo.position.set(0, 0.040, 0);
  lhHalo.scale.set(0.025, 0.025, 1);
  lighthouse.add(lhHalo);

  const rock2 = new THREE.Mesh(new THREE.DodecahedronGeometry(0.011, 1), rockMat);
  rock2.scale.set(1.2, 0.55, 0.9);
  rock2.position.set(0.041, 0.093, -0.022);
  diorama.add(rock2);
  const rock2Snow = new THREE.Mesh(new THREE.SphereGeometry(0.0095, 12, 8, 0, TAU, 0, Math.PI * 0.5), snowMat);
  rock2Snow.scale.set(1.15, 0.48, 0.9);
  rock2Snow.position.set(0.041, 0.096, -0.022);
  diorama.add(rock2Snow);
  const miniPineRight = buildMicroFrostedPine(0.020);
  miniPineRight.position.set(0.042, 0.098, -0.022);
  diorama.add(miniPineRight);

  // 7. Music-Box Carousel Turntable + Sculpted Wave Crest + Santa Blue Whale
  const carousel = new THREE.Group();
  carousel.name = 'whale-carousel';
  carousel.position.set(0.008, 0.093, 0.012);
  diorama.add(carousel);

  const waveMat = new THREE.MeshPhysicalMaterial({
    color: 0x8cdaf8,
    emissive: 0x164a6c,
    emissiveIntensity: 0.20,
    roughness: 0.14,
    transparent: true,
    opacity: 0.80,
    clearcoat: 0.9,
  });
  const waveBase = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.025, 0.016, 20), waveMat);
  waveBase.scale.set(1.30, 1, 0.92);
  waveBase.position.set(0, 0.007, 0);
  carousel.add(waveBase);

  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * TAU;
    const foam = new THREE.Mesh(new THREE.SphereGeometry(0.0044 + (i % 2) * 0.0013, 10, 8), snowMat);
    foam.scale.set(1.2, 0.72, 1.0);
    foam.position.set(Math.cos(a) * 0.022, 0.003 + Math.sin(a * 2) * 0.0014, Math.sin(a) * 0.0165);
    carousel.add(foam);
  }

  const whalePivot = new THREE.Group();
  whalePivot.position.set(0, 0.0285, 0);
  whalePivot.rotation.y = -0.82;
  carousel.add(whalePivot);

  const santaWhale = buildSantaWhale();
  santaWhale.scale.setScalar(1.18);
  whalePivot.add(santaWhale);

  // 8. Dual-Layer Live Animated Snowfall Inside Crystal Dome (strictly clipped inside sphere!)
  const domeCenterY = 0.161;
  const domeRadius = 0.0815;
  const snowInnerR = 0.0705;
  const snowFloorY = 0.097;

  const snowRnd = mulberry32(20262512);
  const createSnowLayer = (count, baseSize, opacity) => {
    const positions = new Float32Array(count * 3);
    const meta = [];
    for (let i = 0; i < count; i++) {
      let sx = 0, sy = domeCenterY, sz = 0;
      for (let tries = 0; tries < 24; tries++) {
        const rx = (snowRnd() * 2 - 1) * snowInnerR;
        const ry = (snowRnd() * 2 - 1) * snowInnerR;
        const rz = (snowRnd() * 2 - 1) * snowInnerR;
        if (rx * rx + ry * ry + rz * rz <= snowInnerR * snowInnerR && domeCenterY + ry >= snowFloorY + 0.004) {
          sx = rx;
          sy = domeCenterY + ry;
          sz = rz;
          break;
        }
      }
      positions[i * 3] = sx;
      positions[i * 3 + 1] = sy;
      positions[i * 3 + 2] = sz;
      meta.push({
        speed: 0.010 + snowRnd() * 0.015,
        phase: snowRnd() * TAU,
        swirlR: 0.016 + snowRnd() * 0.050,
        swirlSpeed: (snowRnd() > 0.2 ? 1 : -0.7) * (1.2 + snowRnd() * 1.9),
        angle: Math.atan2(sz, sx),
      });
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({
      map: snowTex,
      color: 0xffffff,
      size: baseSize,
      sizeAttenuation: true,
      transparent: true,
      opacity,
      depthWrite: false,
      alphaTest: 0.03,
    });
    const pts = new THREE.Points(geo, mat);
    pts.renderOrder = 12;
    group.add(pts);
    return { geo, mat, meta, count, baseSize, baseOpacity: opacity };
  };

  const heroSnow = createSnowLayer(96, 0.0096, 0.82);
  const dustSnow = createSnowLayer(68, 0.0058, 0.72);

  // 9. Crystal-Clear Hand-Blown Glass Dome
  const glassDome = new THREE.Mesh(
    new THREE.SphereGeometry(domeRadius, 48, 36, 0, TAU, 0, Math.PI * 0.855),
    new THREE.MeshPhysicalMaterial({
      color: 0xeaf7ff,
      roughness: 0.03,
      metalness: 0.04,
      reflectivity: 1.0,
      clearcoat: 1.0,
      clearcoatRoughness: 0.02,
      ior: 1.48,
      transparent: true,
      opacity: 0.11,
      depthWrite: false,
      side: THREE.FrontSide,
    })
  );
  glassDome.position.y = domeCenterY;
  glassDome.renderOrder = 20;
  glassDome.name = 'crystal-glass-dome';
  group.add(glassDome);

  const fresnelMat = createCrystalFresnelMaterial();
  const fresnelDome = new THREE.Mesh(
    new THREE.SphereGeometry(domeRadius + 0.0007, 48, 36, 0, TAU, 0, Math.PI * 0.85),
    fresnelMat
  );
  fresnelDome.position.y = domeCenterY;
  fresnelDome.renderOrder = 21;
  group.add(fresnelDome);

  const meniscus = new THREE.Mesh(
    new THREE.TorusGeometry(0.0758, 0.0014, 8, 40),
    new THREE.MeshBasicMaterial({ color: 0xdff6ff, transparent: true, opacity: 0.45, depthWrite: false })
  );
  meniscus.rotation.x = Math.PI / 2;
  meniscus.position.y = 0.088;
  meniscus.renderOrder = 19;
  group.add(meniscus);

  // 10. Soft Linear-Decay Warm Candlelight PointLight (zero inverse-square hotspot bleaching on Santa hat!)
  const innerLight = new THREE.PointLight(0xffd288, 0.35, 1.35, 1.0);
  innerLight.position.set(0.0, 0.21, 0.075);
  group.add(innerLight);

  let lastT = null;
  let swirlBlend = 0;
  let carouselSpin = 0;

  function stepSnowLayer(layer, dt, sec) {
    const posAttr = layer.geo.attributes.position;
    for (let i = 0; i < layer.count; i++) {
      const m = layer.meta[i];
      let x = posAttr.getX(i);
      let y = posAttr.getY(i);
      let z = posAttr.getZ(i);

      if (swirlBlend > 0.04) {
        m.angle += dt * m.swirlSpeed * (0.45 + swirlBlend * 1.45);
        const targetR = m.swirlR * (0.85 + 0.18 * Math.sin(sec * 1.7 + m.phase));
        const tx = Math.cos(m.angle) * targetR;
        const tz = Math.sin(m.angle) * targetR;
        x += (tx - x) * Math.min(1, dt * (1.8 + swirlBlend * 2.2));
        z += (tz - z) * Math.min(1, dt * (1.8 + swirlBlend * 2.2));
        const eddyY = Math.sin(sec * 2.2 + m.phase) * 0.028 * swirlBlend;
        y += (eddyY - m.speed * (0.55 - 0.25 * swirlBlend)) * dt;
      } else {
        y -= m.speed * dt;
        x += Math.sin(sec * 0.9 + m.phase) * 0.0055 * dt;
        z += Math.cos(sec * 0.8 + m.phase * 1.3) * 0.0055 * dt;
      }

      if (y < snowFloorY) {
        const rr = snowInnerR * (0.18 + ((i * 0.6180339) % 0.72));
        const aa = m.phase + sec * 0.7;
        x = Math.cos(aa) * rr;
        z = Math.sin(aa) * rr;
        const maxH = Math.sqrt(Math.max(0.0001, snowInnerR * snowInnerR - x * x - z * z));
        y = domeCenterY + maxH * (0.45 + ((i * 0.37) % 0.50));
      }

      const dy = y - domeCenterY;
      const distSq = x * x + dy * dy + z * z;
      if (distSq > snowInnerR * snowInnerR) {
        const inv = (snowInnerR * 0.97) / Math.sqrt(distSq);
        x *= inv;
        y = domeCenterY + dy * inv;
        z *= inv;
      }
      if (y < snowFloorY) y = snowFloorY;
      posAttr.setXYZ(i, x, y, z);
    }
    posAttr.needsUpdate = true;
    // Dramatic +45% snow crystal sparkle boost when shaken or playing!
    layer.mat.size = layer.baseSize * (1 + swirlBlend * 0.45);
    layer.mat.opacity = Math.min(1.0, layer.baseOpacity + swirlBlend * 0.24);
  }

  function update(t, snowGlobeLife, nightFactor) {
    const dt = lastT === null ? 0.016 : Math.min(0.08, Math.max(0.001, (t - lastT) / 1000));
    lastT = t;
    const sec = t * 0.001;

    const sg = snowGlobeLife && typeof snowGlobeLife === 'object' ? snowGlobeLife : {};
    const playing = Boolean(sg.playing);
    const nowMs = Date.now();
    const snowUntil = Number(sg.snowUntil) || 0;
    const swirling = playing || Boolean(sg.snowing) || (snowUntil > nowMs);

    const targetSwirl = swirling ? 1.0 : 0.0;
    swirlBlend += (targetSwirl - swirlBlend) * Math.min(1, dt * 3.2);

    if (playing) {
      windKey.rotation.x -= dt * 1.65;
      carouselSpin += dt * 0.42;
      carousel.rotation.y = carouselSpin;
    } else {
      const wrapped = ((carouselSpin % TAU) + TAU) % TAU;
      const shortest = wrapped > Math.PI ? wrapped - TAU : wrapped;
      carouselSpin = shortest * Math.max(0, 1 - dt * 1.8);
      carousel.rotation.y = carouselSpin + Math.sin(sec * 0.85) * 0.12;
    }

    const bobAmp = playing ? 0.0036 : 0.0012;
    const bobFreq = playing ? 2.6 : 1.15;
    whalePivot.position.y = 0.0285 + Math.sin(sec * bobFreq) * bobAmp;
    whalePivot.rotation.z = Math.sin(sec * bobFreq * 0.7) * (playing ? 0.08 : 0.025);
    whalePivot.rotation.x = Math.cos(sec * bobFreq * 0.5) * (playing ? 0.04 : 0.015);

    const beaconPulse = 0.88 + Math.sin(sec * 2.4) * 0.12 + (playing ? Math.sin(sec * 6.2) * 0.07 : 0);
    lhLanternMat.emissiveIntensity = (1.35 + nightFactor * 0.85 + (playing ? 0.35 : 0)) * beaconPulse;
    lhHaloMat.opacity = (0.36 + nightFactor * 0.28 + (playing ? 0.12 : 0)) * beaconPulse;
    const haloSize = 0.024 + (playing ? 0.004 : 0) * beaconPulse;
    lhHalo.scale.set(haloSize, haloSize, 1);

    innerLight.intensity = (0.12 + nightFactor * 0.26 + (playing ? 0.14 : 0)) * beaconPulse;
    fresnelMat.uniforms.uIntensity.value = 0.40 + nightFactor * 0.16;

    stepSnowLayer(heroSnow, dt, sec);
    stepSnowLayer(dustSnow, dt, sec);
  }

  return { group, update };
}

// ── Curved 3D Botanical Spruce Bough Cluster Geometry (UV-mapped Pine Needles!) ──
function createCurvedSpruceBoughGeometry() {
  // Two crossed/arched botanical frond sheets merged into one plush 3D bough fan:
  // Sheet 1: arched horizontal bough canopy drooping gently then sweeping up at the needle tip
  // Sheet 2: subtle V-crested vertical volume blade along the bough spine so it reads bushy from every angle!
  const positions = [];
  const uvs = [];
  const indices = [];

  // Sheet 1: curved horizontal bough fan (x in [-0.5, 0.5], z in [0, 1])
  const segX = 4;
  const segZ = 5;
  for (let iz = 0; iz <= segZ; iz++) {
    const v = iz / segZ; // 0 = base near trunk, 1 = outer tip
    const z = v;
    const droop = -Math.sin(v * Math.PI * 0.82) * 0.14 + Math.pow(v, 2.5) * 0.18;
    for (let ix = 0; ix <= segX; ix++) {
      const u = ix / segX;
      const x = (u - 0.5);
      // Slight gentle downward arch from central twig out to side needles
      const crossArch = -Math.abs(x) * 0.16 * (1 - v * 0.3);
      positions.push(x, droop + crossArch, z);
      // UV: bottom of texture (v=0) is branch base, top of texture (v=1) is feathery snow-frosted tip!
      uvs.push(u, v);
    }
  }
  for (let iz = 0; iz < segZ; iz++) {
    for (let ix = 0; ix < segX; ix++) {
      const a = iz * (segX + 1) + ix;
      const b = (iz + 1) * (segX + 1) + ix;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }

  // Sheet 2: pitched diagonal upper-crest bough fin giving lush 3D needle volume from side/eye-level views!
  const base2 = positions.length / 3;
  for (const tilt of [-0.46, 0.46]) {
    const startIdx = positions.length / 3;
    for (let iz = 0; iz <= 4; iz++) {
      const v = iz / 4;
      const z = v * 0.94;
      const droop = -Math.sin(v * Math.PI * 0.82) * 0.14 + Math.pow(v, 2.5) * 0.18;
      for (let ix = 0; ix <= 2; ix++) {
        const u = ix / 2;
        const s = (u - 0.5) * 0.64;
        const x = s * Math.cos(tilt);
        const y = droop + Math.abs(s) * 0.52 + s * Math.sin(tilt) * 0.35 + 0.02;
        positions.push(x, y, z);
        uvs.push(0.16 + u * 0.68, v);
      }
    }
    for (let iz = 0; iz < 4; iz++) {
      for (let ix = 0; ix < 2; ix++) {
        const a = startIdx + iz * 3 + ix;
        const b = startIdx + (iz + 1) * 3 + ix;
        indices.push(a, b, a + 1, b, b + 1, a + 1);
      }
    }
  }
  void base2;

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

// ── Bespoke 3D Faceted Golden 5-Pointed Star Geometry ─────────────────────
function createFacetedStarGeometry(outerR = 0.062, innerR = 0.025, depth = 0.016) {
  const pts = [];
  for (let i = 0; i < 10; i++) {
    const a = (i * Math.PI) / 5 + Math.PI / 2;
    const r = i % 2 === 0 ? outerR : innerR;
    pts.push([Math.cos(a) * r, Math.sin(a) * r]);
  }
  const verts = [];
  const pushTri = (a, b, c) => {
    verts.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]);
  };
  const frontApex = [0, 0, depth];
  const backApex = [0, 0, -depth];
  for (let i = 0; i < 10; i++) {
    const p1 = [pts[i][0], pts[i][1], 0];
    const p2 = [pts[(i + 1) % 10][0], pts[(i + 1) % 10][1], 0];
    pushTri(frontApex, p1, p2);
    pushTri(backApex, p2, p1);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
  geo.computeVertexNormals();
  return geo;
}

// ── Dainty 3D Velvet Ribbon Bow Helper ────────────────────────────────────
function buildRibbonBow(material, scale = 1) {
  const bow = new THREE.Group();
  for (const s of [-1, 1]) {
    const loop = new THREE.Mesh(new THREE.TorusGeometry(0.013 * scale, 0.0044 * scale, 8, 18), material);
    loop.scale.set(1.25, 0.78, 0.55);
    loop.position.set(s * 0.014 * scale, 0.004 * scale, 0);
    loop.rotation.z = s * -0.25;
    bow.add(loop);

    const tail = new THREE.Mesh(new THREE.BoxGeometry(0.0072 * scale, 0.025 * scale, 0.0022 * scale), material);
    tail.position.set(s * 0.0085 * scale, -0.013 * scale, 0.001 * scale);
    tail.rotation.z = s * 0.28;
    bow.add(tail);
  }
  const knot = new THREE.Mesh(new THREE.SphereGeometry(0.0056 * scale, 10, 8), material);
  knot.scale.set(1.0, 0.85, 0.78);
  bow.add(knot);
  return bow;
}

// ── Exquisitely Wrapped Gift Box with Crossed Satin Ribbons & Silk Bow ────
function buildGiftBox({ w, h, d, wrapTex, wrapColor, ribbonColor, bowColor, tagTex = null }) {
  const g = new THREE.Group();
  const wrapMat = new THREE.MeshStandardMaterial({
    map: wrapTex || null,
    color: wrapTex ? 0xffffff : wrapColor,
    roughness: 0.44,
    metalness: 0.06,
  });
  const ribbonMat = new THREE.MeshStandardMaterial({
    color: ribbonColor,
    roughness: 0.26,
    metalness: 0.42,
  });
  const bowMat = new THREE.MeshStandardMaterial({
    color: bowColor || ribbonColor,
    roughness: 0.24,
    metalness: 0.48,
  });

  const body = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.84, d), wrapMat);
  body.position.y = h * 0.42;
  body.castShadow = true;
  body.receiveShadow = true;
  g.add(body);

  const lid = new THREE.Mesh(new THREE.BoxGeometry(w + 0.006, h * 0.20, d + 0.006), wrapMat);
  lid.position.y = h * 0.90;
  lid.castShadow = true;
  g.add(lid);

  const rW = Math.min(w, d) * 0.165;
  const bandX = new THREE.Mesh(new THREE.BoxGeometry(w + 0.009, h + 0.004, rW), ribbonMat);
  bandX.position.y = h * 0.502;
  g.add(bandX);
  const bandZ = new THREE.Mesh(new THREE.BoxGeometry(rW, h + 0.004, d + 0.009), ribbonMat);
  bandZ.position.y = h * 0.502;
  g.add(bandZ);

  const bowTop = new THREE.Group();
  bowTop.position.y = h + 0.003;
  g.add(bowTop);
  const loopR = Math.min(w, d) * 0.15;
  for (let i = 0; i < 4; i++) {
    const a = (i * Math.PI) / 2 + Math.PI / 4;
    const petal = new THREE.Mesh(new THREE.SphereGeometry(loopR, 14, 10), bowMat);
    petal.scale.set(1.22, 0.44, 0.62);
    petal.position.set(Math.cos(a) * loopR * 1.05, 0.007, Math.sin(a) * loopR * 1.05);
    petal.rotation.y = -a;
    petal.rotation.z = 0.28;
    bowTop.add(petal);
  }
  const centerKnot = new THREE.Mesh(new THREE.SphereGeometry(0.0075, 10, 8), bowMat);
  centerKnot.scale.set(1, 0.72, 1);
  centerKnot.position.y = 0.0055;
  bowTop.add(centerKnot);

  if (tagTex) {
    const tagMat = new THREE.MeshStandardMaterial({
      map: tagTex,
      roughness: 0.50,
      side: THREE.DoubleSide,
    });
    const tag = new THREE.Mesh(new THREE.BoxGeometry(0.062, 0.035, 0.0024), tagMat);
    tag.position.set(0.008, h * 0.55, d * 0.5 + 0.0068);
    tag.rotation.set(-0.08, 0.05, -0.09);
    g.add(tag);
    // Crimson tie-string gracefully attached to the left eyelet hole without overlapping text!
    const strCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-0.004, h + 0.004, 0),
      new THREE.Vector3(-0.022, h + 0.004, d * 0.48),
      new THREE.Vector3(-0.020, h * 0.57, d * 0.5 + 0.006),
    ]);
    g.add(new THREE.Mesh(
      new THREE.TubeGeometry(strCurve, 10, 0.0012, 6, false),
      new THREE.MeshStandardMaterial({ color: 0xb8222e, roughness: 0.6 })
    ));
  }

  return g;
}

// ── PIECE 2: 客厅迷你圣诞树 (`christmas_tree`) ─────────────────────────────
function buildMiniChristmasTree(anchorPos) {
  const group = new THREE.Group();
  group.name = 'living-mini-christmas-tree';
  group.position.set(anchorPos[0], anchorPos[1], anchorPos[2]);
  // Keep root axis-aligned (rotation.y = 0) so AABB matches true circular footprint with >=4cm clearance on all 4 sides;
  // orient hero face (gifts, tag, topper, candy canes, light) along HERO_YAW (-0.52 rad SW toward living room & sofa).
  const HERO_YAW = -0.52;

  const rnd = mulberry32(20261224);
  const skirtTex = createTreeSkirtTexture();
  const candyTex = createCandyCaneTexture();
  const giftTagTex = createGiftTagTexture();
  const spruceTex = createSpruceBranchTexture(20261225);
  const warmHaloTex = createGlowHaloTexture('#fff5c8', 'rgba(255,186,74,0.52)');
  const rubyHaloTex = createGlowHaloTexture('#ffe0e6', 'rgba(255,68,94,0.50)');
  const iceHaloTex = createGlowHaloTexture('#e4f9ff', 'rgba(92,208,255,0.50)');

  // 1. Draped Crimson & Cream Fair-Isle Knit Tree Skirt (outer scalloped max r <= 0.345m, well clear of walls/TV/shelf)
  const skirtRadSegs = 64;
  const skirtRings = 10;
  const skirtR = 0.335;
  const skirtVerts = [];
  const skirtUVs = [];
  const skirtIdx = [];
  for (let r = 0; r <= skirtRings; r++) {
    const rf = r / skirtRings;
    const rad = 0.04 + rf * (skirtR - 0.04);
    for (let s = 0; s <= skirtRadSegs; s++) {
      const a = (s / skirtRadSegs) * TAU;
      const mound = Math.pow(1 - rf, 1.8) * 0.015;
      const drapeFold = Math.sin(a * 7 + 0.6) * 0.0035 * rf * Math.sin(rf * Math.PI)
        + Math.cos(a * 11 - 0.4) * 0.0020 * rf;
      const y = 0.004 + mound + Math.max(0, drapeFold);
      const scallopedR = rad * (1 + (rf > 0.85 ? Math.abs(Math.sin(a * 16)) * 0.022 : 0));
      skirtVerts.push(Math.cos(a) * scallopedR, y, Math.sin(a) * scallopedR);
      skirtUVs.push(0.5 + (Math.cos(a) * rf * 0.49), 0.5 + (Math.sin(a) * rf * 0.49));
    }
  }
  for (let r = 0; r < skirtRings; r++) {
    for (let s = 0; s < skirtRadSegs; s++) {
      const a = r * (skirtRadSegs + 1) + s;
      const b = (r + 1) * (skirtRadSegs + 1) + s;
      skirtIdx.push(a, a + 1, b, b, a + 1, b + 1);
    }
  }
  const skirtGeo = new THREE.BufferGeometry();
  skirtGeo.setAttribute('position', new THREE.Float32BufferAttribute(skirtVerts, 3));
  skirtGeo.setAttribute('uv', new THREE.Float32BufferAttribute(skirtUVs, 2));
  skirtGeo.setIndex(skirtIdx);
  skirtGeo.computeVertexNormals();
  const skirtMesh = new THREE.Mesh(
    skirtGeo,
    new THREE.MeshStandardMaterial({ map: skirtTex, roughness: 0.90, metalness: 0.03, side: THREE.DoubleSide })
  );
  skirtMesh.receiveShadow = true;
  group.add(skirtMesh);

  // 2. Handcrafted Oak-Stave & Brushed Brass Planter Tub (y = 0.014 .. 0.175)
  const brassMat = new THREE.MeshStandardMaterial({ color: 0xe0b656, roughness: 0.24, metalness: 0.86 });
  const oakRimMat = new THREE.MeshStandardMaterial({ color: 0x7a5233, roughness: 0.55 });
  const tubBaker = createMeshBaker();
  const staveGeo = new THREE.BoxGeometry(0.042, 0.158, 0.018);
  const stavePalette = [0x8b5d3b, 0x7c5132, 0x966744, 0x6f472b];
  const staveCount = 18;
  for (let i = 0; i < staveCount; i++) {
    const a = (i / staveCount) * TAU;
    const midR = 0.120;
    tubBaker.pushGeo(
      staveGeo,
      stavePalette[i % stavePalette.length],
      Math.cos(a) * midR, 0.093, Math.sin(a) * midR,
      1, 1, 1,
      [-0.075 * Math.sin(a), -a + Math.PI / 2, 0.075 * Math.cos(a)]
    );
  }
  const tubMesh = new THREE.Mesh(
    tubBaker.buildGeometry(),
    new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.62, metalness: 0.04 })
  );
  tubMesh.castShadow = true;
  tubMesh.receiveShadow = true;
  group.add(tubMesh);

  const tubCore = new THREE.Mesh(new THREE.CylinderGeometry(0.126, 0.110, 0.154, 24), oakRimMat);
  tubCore.position.y = 0.091;
  group.add(tubCore);

  const tubRim = new THREE.Mesh(new THREE.TorusGeometry(0.130, 0.0095, 10, 32), oakRimMat);
  tubRim.rotation.x = Math.PI / 2;
  tubRim.position.y = 0.170;
  group.add(tubRim);

  for (const [hy, hr] of [[0.055, 0.124], [0.132, 0.133]]) {
    const hoop = new THREE.Mesh(new THREE.TorusGeometry(hr, 0.005, 10, 36), brassMat);
    hoop.rotation.x = Math.PI / 2;
    hoop.position.y = hy;
    group.add(hoop);
  }

  const soil = new THREE.Mesh(
    new THREE.CylinderGeometry(0.122, 0.120, 0.022, 24),
    new THREE.MeshStandardMaterial({ color: 0x35251a, roughness: 0.96 })
  );
  soil.position.y = 0.156;
  group.add(soil);

  // Slender natural pine trunk hidden deep inside lush foliage (stops at y = 0.78 so zero bare trunk peeks near crown!)
  const trunk = new THREE.Mesh(
    new THREE.CylinderGeometry(0.008, 0.024, 0.62, 12),
    new THREE.MeshStandardMaterial({ color: 0x3b2214, roughness: 0.94 })
  );
  trunk.position.y = 0.46;
  group.add(trunk);

  // 3. LUSH BOTANICAL TEXTURED NORWAY-SPRUCE FOLIAGE (210+ 3D Curved Pine-Needle Bough Fans, strictly <=0.34m radius!)
  const foliageRadiusAt = (y) => {
    const f = THREE.MathUtils.clamp((y - 0.22) / (0.91 - 0.22), 0, 1);
    return 0.285 * Math.pow(1 - f, 0.90) + 0.020;
  };

  const boughGeo = createCurvedSpruceBoughGeometry();
  const boughMat = new THREE.MeshStandardMaterial({
    map: spruceTex,
    alphaTest: 0.38,
    roughness: 0.88,
    metalness: 0.02,
    side: THREE.DoubleSide,
  });

  const boughInstances = [];
  const tintPalette = [
    new THREE.Color(0x98b59c),
    new THREE.Color(0xa6c4a8),
    new THREE.Color(0x88a890),
    new THREE.Color(0xb2cdb4),
    new THREE.Color(0x92b49e),
  ];

  // 10 densely staggered botanical bough tiers (extra dense across upper tiers 5-8 so zero trunk gap shows!)
  const tierConfigs = [
    { y: 0.240, reach: 0.282, width: 0.248, count: 16, pitch: 0.30, innerFill: 10 },
    { y: 0.316, reach: 0.258, width: 0.232, count: 15, pitch: 0.26, innerFill: 9 },
    { y: 0.392, reach: 0.232, width: 0.214, count: 14, pitch: 0.22, innerFill: 8 },
    { y: 0.468, reach: 0.204, width: 0.194, count: 13, pitch: 0.18, innerFill: 8 },
    { y: 0.542, reach: 0.174, width: 0.172, count: 13, pitch: 0.14, innerFill: 7 },
    { y: 0.614, reach: 0.146, width: 0.150, count: 12, pitch: 0.09, innerFill: 7 },
    { y: 0.680, reach: 0.120, width: 0.130, count: 12, pitch: 0.04, innerFill: 6 },
    { y: 0.742, reach: 0.098, width: 0.114, count: 11, pitch: -0.02, innerFill: 6 },
    { y: 0.794, reach: 0.080, width: 0.098, count: 10, pitch: -0.10, innerFill: 6 },
    { y: 0.836, reach: 0.064, width: 0.084, count: 9,  pitch: -0.22, innerFill: 4 },
  ];

  const dummy = new THREE.Object3D();
  tierConfigs.forEach((tc, ti) => {
    const tierOffset = ti * 0.618 * TAU + HERO_YAW;

    for (let i = 0; i < tc.count; i++) {
      const a = (i / tc.count) * TAU + tierOffset + (rnd() - 0.5) * 0.14;
      const reach = tc.reach * (0.92 + rnd() * 0.12);
      const width = tc.width * (0.92 + rnd() * 0.16);
      const yPos = tc.y + (rnd() - 0.5) * 0.020;
      const pitch = tc.pitch + (rnd() - 0.5) * 0.10;
      const roll = (rnd() - 0.5) * 0.20;

      dummy.position.set(Math.sin(a) * 0.012, yPos, Math.cos(a) * 0.012);
      dummy.rotation.set(pitch, a, roll, 'YXZ');
      dummy.scale.set(width, width * 0.68, reach);
      dummy.updateMatrix();
      const tint = tintPalette[(ti + i) % tintPalette.length].clone().multiplyScalar(0.86 + (ti / 10) * 0.18);
      boughInstances.push({ matrix: dummy.matrix.clone(), color: tint });
    }

    for (let j = 0; j < tc.innerFill; j++) {
      const a = (j / tc.innerFill) * TAU + tierOffset + Math.PI / tc.count + (rnd() - 0.5) * 0.18;
      const reach = tc.reach * (0.70 + rnd() * 0.15);
      const width = tc.width * (0.88 + rnd() * 0.16);
      const yPos = tc.y + 0.028 + (rnd() - 0.5) * 0.016;
      const pitch = tc.pitch - 0.14 + (rnd() - 0.5) * 0.12;

      dummy.position.set(Math.sin(a) * 0.006, yPos, Math.cos(a) * 0.006);
      dummy.rotation.set(pitch, a, (rnd() - 0.5) * 0.26, 'YXZ');
      dummy.scale.set(width, width * 0.65, reach);
      dummy.updateMatrix();
      const darkTint = new THREE.Color(0x526e58).multiplyScalar(0.88 + rnd() * 0.18);
      boughInstances.push({ matrix: dummy.matrix.clone(), color: darkTint });
    }
  });

  // Upright plush apical evergreen crown tufts cradling the golden Whale-Star topper!
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * TAU + 0.25 + HERO_YAW;
    dummy.position.set(Math.sin(a) * 0.005, 0.852, Math.cos(a) * 0.005);
    dummy.rotation.set(-0.92, a, (rnd() - 0.5) * 0.14, 'YXZ');
    dummy.scale.set(0.068, 0.052, 0.088);
    dummy.updateMatrix();
    boughInstances.push({ matrix: dummy.matrix.clone(), color: new THREE.Color(0xb2cfb4) });
  }

  const foliageInst = new THREE.InstancedMesh(boughGeo, boughMat, boughInstances.length);
  foliageInst.name = 'spruce-needle-boughs';
  foliageInst.castShadow = true;
  foliageInst.receiveShadow = true;
  boughInstances.forEach((item, idx) => {
    foliageInst.setMatrixAt(idx, item.matrix);
    foliageInst.setColorAt(idx, item.color);
  });
  foliageInst.instanceMatrix.needsUpdate = true;
  if (foliageInst.instanceColor) foliageInst.instanceColor.needsUpdate = true;
  group.add(foliageInst);

  // 4. Bespoke Glowing Golden WHALE-STAR Tree Topper (oriented toward living room HERO_YAW!)
  const topperGroup = new THREE.Group();
  topperGroup.name = 'whale-star-topper';
  topperGroup.position.set(0, 0.968, 0);
  topperGroup.rotation.y = HERO_YAW;
  group.add(topperGroup);

  const coilPts = [];
  for (let i = 0; i <= 24; i++) {
    const f = i / 24;
    const a = f * TAU * 3.0;
    const r = 0.014 - f * 0.007;
    coilPts.push(new THREE.Vector3(Math.cos(a) * r, -0.078 + f * 0.036, Math.sin(a) * r));
  }
  topperGroup.add(new THREE.Mesh(
    new THREE.TubeGeometry(new THREE.CatmullRomCurve3(coilPts), 32, 0.0020, 6, false),
    brassMat
  ));

  const starMat = new THREE.MeshStandardMaterial({
    color: 0xf4c24c,
    emissive: 0xd68816,
    emissiveIntensity: 0.68,
    roughness: 0.22,
    metalness: 0.78,
  });
  topperGroup.add(new THREE.Mesh(createFacetedStarGeometry(0.064, 0.027, 0.015), starMat));

  topperGroup.add(new THREE.Mesh(
    new THREE.TorusGeometry(0.025, 0.0026, 10, 28),
    new THREE.MeshStandardMaterial({ color: 0xffdf7a, emissive: 0xd9901c, emissiveIntensity: 0.5, roughness: 0.2, metalness: 0.85 })
  ));

  const whaleCrescentMat = new THREE.MeshStandardMaterial({
    color: 0x2070b8,
    emissive: 0x164d88,
    emissiveIntensity: 0.45,
    roughness: 0.22,
    metalness: 0.30,
  });
  const whaleBellyMiniMat = new THREE.MeshStandardMaterial({ color: 0xf4f9ff, roughness: 0.35 });
  for (const zSign of [-1, 1]) {
    const miniWhale = new THREE.Group();
    miniWhale.position.set(0.001, 0, zSign * 0.0155);
    miniWhale.rotation.y = zSign > 0 ? 0 : Math.PI;
    topperGroup.add(miniWhale);

    const mwBody = new THREE.Mesh(new THREE.SphereGeometry(0.0125, 16, 12), whaleCrescentMat);
    mwBody.scale.set(1.42, 0.86, 0.44);
    miniWhale.add(mwBody);
    const mwBelly = new THREE.Mesh(new THREE.SphereGeometry(0.0095, 12, 8), whaleBellyMiniMat);
    mwBelly.scale.set(1.22, 0.45, 0.38);
    mwBelly.position.set(0.002, -0.0048, 0.0016);
    miniWhale.add(mwBelly);
    const mwTail1 = new THREE.Mesh(new THREE.SphereGeometry(0.0072, 10, 8), whaleCrescentMat);
    mwTail1.scale.set(1.1, 0.46, 0.36);
    mwTail1.position.set(-0.017, 0.0052, 0);
    mwTail1.rotation.z = 0.56;
    miniWhale.add(mwTail1);
    const mwTail2 = new THREE.Mesh(new THREE.SphereGeometry(0.0072, 10, 8), whaleCrescentMat);
    mwTail2.scale.set(1.1, 0.46, 0.36);
    mwTail2.position.set(-0.017, -0.0032, 0);
    mwTail2.rotation.z = -0.46;
    miniWhale.add(mwTail2);
    const mwEye = new THREE.Mesh(new THREE.SphereGeometry(0.0020, 8, 6), new THREE.MeshBasicMaterial({ color: 0x0c1622 }));
    mwEye.position.set(0.0092, 0.0018, 0.0048);
    miniWhale.add(mwEye);
    const mwGlint = new THREE.Mesh(new THREE.SphereGeometry(0.0008, 6, 6), new THREE.MeshBasicMaterial({ color: 0xffffff }));
    mwGlint.position.set(0.0102, 0.0026, 0.0062);
    miniWhale.add(mwGlint);
  }

  const topperHaloMat = new THREE.SpriteMaterial({
    map: warmHaloTex,
    color: 0xffca58,
    transparent: true,
    opacity: 0.42,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const topperHalo = new THREE.Sprite(topperHaloMat);
  topperHalo.position.set(0, 0, -0.016);
  topperHalo.scale.set(0.18, 0.18, 1);
  topperGroup.add(topperHalo);

  // 5. Spiraled Champagne-Gold Beaded Garland draped snugly over the evergreen needles
  const garlandPts = [];
  const garlandTurns = 3.8;
  const gSteps = 124;
  for (let i = 0; i <= gSteps; i++) {
    const f = i / gSteps;
    const a = f * TAU * garlandTurns + 0.3;
    const yBase = 0.265 + f * 0.585;
    const swagDip = Math.abs(Math.sin(a * 3.0)) * 0.020 * (1 - f * 0.5);
    const y = yBase - swagDip;
    const r = foliageRadiusAt(y) * 0.90 + 0.005;
    garlandPts.push(new THREE.Vector3(Math.sin(a) * r, y, Math.cos(a) * r));
  }
  const garlandCurve = new THREE.CatmullRomCurve3(garlandPts);
  group.add(new THREE.Mesh(new THREE.TubeGeometry(garlandCurve, 130, 0.0016, 6, false), brassMat));

  const garlandBeadCount = 116;
  const garlandBeads = new THREE.InstancedMesh(
    new THREE.SphereGeometry(0.0046, 8, 8),
    new THREE.MeshStandardMaterial({ color: 0xf4d27c, roughness: 0.16, metalness: 0.90 }),
    garlandBeadCount
  );
  const gDummy = new THREE.Object3D();
  for (let i = 0; i < garlandBeadCount; i++) {
    const pt = garlandCurve.getPoint(i / (garlandBeadCount - 1));
    gDummy.position.copy(pt);
    gDummy.scale.setScalar(i % 3 === 0 ? 1.18 : 0.78);
    gDummy.updateMatrix();
    garlandBeads.setMatrixAt(i, gDummy.matrix);
  }
  garlandBeads.instanceMatrix.needsUpdate = true;
  group.add(garlandBeads);

  // 6. 38 Warm Twinkling Fairy-Light Bulbs + Soft Halo Sprites
  const bulbSpecs = [
    { color: 0xffe082, emissive: 0xffba3c, halo: warmHaloTex, weight: 0.50 },
    { color: 0xffaf4d, emissive: 0xff841c, halo: warmHaloTex, weight: 0.24 },
    { color: 0xff6276, emissive: 0xf42a46, halo: rubyHaloTex, weight: 0.14 },
    { color: 0x90e4ff, emissive: 0x3ebdff, halo: iceHaloTex,  weight: 0.12 },
  ];
  const pickBulbType = (idx) => {
    const r = (idx * 0.6180339887) % 1;
    let acc = 0;
    for (const spec of bulbSpecs) {
      acc += spec.weight;
      if (r <= acc) return spec;
    }
    return bulbSpecs[0];
  };

  const fairyLights = [];
  const bulbGeo = new THREE.SphereGeometry(0.0074, 10, 8);
  const socketGeo = new THREE.CylinderGeometry(0.0032, 0.0036, 0.0055, 6);
  const socketMat = new THREE.MeshStandardMaterial({ color: 0x133320, roughness: 0.8 });

  const totalBulbs = 38;
  for (let i = 0; i < totalBulbs; i++) {
    const f = (i + 0.5) / totalBulbs;
    const a = i * 2.39996 + 0.45;
    const y = 0.250 + Math.pow(f, 0.92) * 0.615;
    const r = foliageRadiusAt(y) * (0.87 + (i % 3) * 0.03);
    const bx = Math.sin(a) * r;
    const bz = Math.cos(a) * r;

    const spec = pickBulbType(i);
    const bMat = new THREE.MeshStandardMaterial({
      color: spec.color,
      emissive: spec.emissive,
      emissiveIntensity: 1.55,
      roughness: 0.16,
      metalness: 0.05,
    });
    const bulb = new THREE.Mesh(bulbGeo, bMat);
    bulb.scale.set(0.86, 1.24, 0.86);
    bulb.position.set(bx, y, bz);
    group.add(bulb);

    const sock = new THREE.Mesh(socketGeo, socketMat);
    sock.position.set(bx, y + 0.0085, bz);
    group.add(sock);

    const hMat = new THREE.SpriteMaterial({
      map: spec.halo,
      color: spec.color,
      transparent: true,
      opacity: 0.56,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const halo = new THREE.Sprite(hMat);
    halo.position.set(bx, y, bz);
    halo.scale.set(0.054, 0.054, 1);
    group.add(halo);

    fairyLights.push({
      mat: bMat,
      halo,
      haloMat: hMat,
      phase: i * 0.85,
      speed: 2.2 + (i % 5) * 0.45,
      heightNorm: f,
      litColor: new THREE.Color(spec.color),
      offColor: new THREE.Color(spec.color).multiplyScalar(0.45),
    });
  }

  // 7. Glossy Handcrafted Ornaments (26 Baubles + 6 Candy Canes + 6 Velvet Bows)
  const baubleMats = [
    new THREE.MeshPhysicalMaterial({ color: 0xb81828, roughness: 0.12, metalness: 0.62, clearcoat: 1.0 }),
    new THREE.MeshPhysicalMaterial({ color: 0xeac058, roughness: 0.14, metalness: 0.85, clearcoat: 0.9 }),
    new THREE.MeshPhysicalMaterial({ color: 0xf7efe2, roughness: 0.16, metalness: 0.28, clearcoat: 1.0 }),
    new THREE.MeshPhysicalMaterial({ color: 0x2277a0, roughness: 0.12, metalness: 0.65, clearcoat: 1.0 }),
  ];
  const baubleGeo = new THREE.SphereGeometry(1, 18, 14);
  const capGeo = new THREE.CylinderGeometry(0.0044, 0.0052, 0.0056, 10);
  const baubleCount = 26;

  for (let i = 0; i < baubleCount; i++) {
    const f = (i + 0.5) / (baubleCount + 1.2);
    const a = i * 2.39996 + 1.35;
    const y = 0.260 + f * 0.560;
    const rad = (0.0205 - f * 0.0052) * (0.92 + (i % 3) * 0.07);
    const r = foliageRadiusAt(y) * 0.88 + rad * 0.25;
    const ox = Math.sin(a) * r;
    const oz = Math.cos(a) * r;

    const ball = new THREE.Mesh(baubleGeo, baubleMats[i % baubleMats.length]);
    ball.scale.setScalar(rad);
    ball.position.set(ox, y, oz);
    ball.castShadow = true;
    group.add(ball);

    const cap = new THREE.Mesh(capGeo, brassMat);
    cap.position.set(ox, y + rad + 0.0016, oz);
    group.add(cap);

    if (i % 3 === 0) {
      const band = new THREE.Mesh(new THREE.TorusGeometry(rad * 0.99, 0.0015, 6, 20), brassMat);
      band.rotation.x = Math.PI / 2;
      band.position.set(ox, y, oz);
      group.add(band);
    }
  }

  // 6 Mini Red-and-White Striped Candy Canes oriented TANGENT to the tree silhouette so every J-hook reads broadside!
  const caneCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0, -0.024, 0),
    new THREE.Vector3(0, 0.012, 0),
    new THREE.Vector3(0.003, 0.021, 0),
    new THREE.Vector3(0.011, 0.022, 0),
    new THREE.Vector3(0.016, 0.015, 0),
  ]);
  const caneGeo = new THREE.TubeGeometry(caneCurve, 22, 0.0036, 10, false);
  const caneMat = new THREE.MeshPhysicalMaterial({ map: candyTex, roughness: 0.16, clearcoat: 0.95 });
  for (let i = 0; i < 6; i++) {
    const a = HERO_YAW + (i / 6) * TAU + 0.22;
    const f = 0.18 + (i % 3) * 0.24;
    const y = 0.295 + f * 0.44;
    const r = foliageRadiusAt(y) * 0.93 + 0.006;
    const cane = new THREE.Mesh(caneGeo, caneMat);
    cane.position.set(Math.sin(a) * r, y, Math.cos(a) * r);
    // rotation.y = a aligns the local XY hook plane tangent to the circumference at azimuth a!
    cane.rotation.set(0.10, a, (i % 2 ? 1 : -1) * 0.14);
    group.add(cane);
  }

  const velvetRedMat = new THREE.MeshStandardMaterial({ color: 0xb01b2a, roughness: 0.62, metalness: 0.06 });
  for (let i = 0; i < 6; i++) {
    const a = HERO_YAW + (i / 6) * TAU + 0.80;
    const f = 0.26 + (i % 2) * 0.32;
    const y = 0.33 + f * 0.42;
    const r = foliageRadiusAt(y) * 0.94 + 0.006;
    const bow = buildRibbonBow(velvetRedMat, 1.05);
    bow.position.set(Math.sin(a) * r, y, Math.cos(a) * r);
    bow.rotation.y = a;
    bow.rotation.x = -0.15;
    group.add(bow);
  }

  // 8. Four Exquisitely Wrapped Christmas Gift Boxes Nestled Cleanly on Skirt (r <= 0.25m, oriented toward living room!)
  const navyStarsTex = createGiftWrapTexture('#1b3b64', '#f2cf72', 'stars');
  const berryPlaidTex = createGiftWrapTexture('#9c1e2e', '#5a111a', 'plaid');
  const creamDotsTex = createGiftWrapTexture('#f6ecd7', '#d8a648', 'dots');
  const tealStarsTex = createGiftWrapTexture('#2b7985', '#f7e5b7', 'stars');

  const cosH = Math.cos(HERO_YAW);
  const sinH = Math.sin(HERO_YAW);
  const rotateHero = (lx, ly, lz) => [lx * cosH + lz * sinH, ly, -lx * sinH + lz * cosH];

  const giftSpecs = [
    {
      pos: rotateHero(0.088, 0.011, 0.214),
      ry: HERO_YAW + 0.24,
      opts: { w: 0.114, h: 0.084, d: 0.092, wrapTex: navyStarsTex, ribbonColor: 0xe8be5d, bowColor: 0xf4d37c, tagTex: giftTagTex },
    },
    {
      pos: rotateHero(-0.122, 0.011, 0.184),
      ry: HERO_YAW - 0.42,
      opts: { w: 0.098, h: 0.072, d: 0.094, wrapTex: berryPlaidTex, ribbonColor: 0xf6ebd6, bowColor: 0xfff4e0 },
    },
    {
      pos: rotateHero(-0.205, 0.010, 0.040),
      ry: HERO_YAW + 0.55,
      opts: { w: 0.076, h: 0.098, d: 0.076, wrapTex: creamDotsTex, ribbonColor: 0x246b42, bowColor: 0xe6be5c },
    },
    {
      pos: rotateHero(0.204, 0.010, 0.070),
      ry: HERO_YAW - 0.62,
      opts: { w: 0.078, h: 0.062, d: 0.076, wrapTex: tealStarsTex, ribbonColor: 0xc92534, bowColor: 0xe8be5d },
    },
  ];
  for (const spec of giftSpecs) {
    const gift = buildGiftBox(spec.opts);
    gift.position.set(spec.pos[0], spec.pos[1], spec.pos[2]);
    gift.rotation.y = spec.ry;
    group.add(gift);
  }

  // 9. Soft Warm Linear-Decay Festive PointLight positioned along living-room front
  const treeLight = new THREE.PointLight(0xffbd64, 1.05, 3.3, 1.0);
  const tlPos = rotateHero(0, 0.62, 0.34);
  treeLight.position.set(tlPos[0], tlPos[1], tlPos[2]);
  group.add(treeLight);

  function update(t, mode, nightFactor) {
    const sec = t * 0.001;
    const m = mode === 'steady' || mode === 'off' ? mode : 'twinkle';
    const ambientBoost = 0.58 + nightFactor * 0.68;

    if (m === 'off') {
      treeLight.intensity = 0;
      starMat.emissiveIntensity = 0.05;
      whaleCrescentMat.emissiveIntensity = 0.04;
      topperHaloMat.opacity = 0;
      topperHalo.visible = false;
      for (const f of fairyLights) {
        f.mat.color.copy(f.offColor);
        f.mat.emissiveIntensity = 0.03;
        f.halo.visible = false;
      }
      return;
    }

    topperHalo.visible = true;
    if (m === 'steady') {
      const gentle = 0.96 + Math.sin(sec * 1.2) * 0.04;
      treeLight.intensity = 1.02 * ambientBoost * gentle;
      starMat.emissiveIntensity = (0.72 + nightFactor * 0.52) * gentle;
      whaleCrescentMat.emissiveIntensity = 0.46 + nightFactor * 0.28;
      topperHaloMat.opacity = (0.42 + nightFactor * 0.28) * gentle;
      topperHalo.scale.setScalar(0.205 + nightFactor * 0.040);
      for (const f of fairyLights) {
        f.mat.color.copy(f.litColor);
        f.mat.emissiveIntensity = 1.75 + nightFactor * 0.85;
        f.halo.visible = true;
        f.haloMat.opacity = 0.58 + nightFactor * 0.26;
        f.halo.scale.setScalar(0.066 + nightFactor * 0.014);
      }
      return;
    }

    // Default: 'twinkle' — sparkling golden holiday wave (extra luminous across living room in evening!)
    const topPulse = 0.84 + 0.16 * Math.sin(sec * 2.5);
    starMat.emissiveIntensity = (0.78 + nightFactor * 0.56) * topPulse;
    whaleCrescentMat.emissiveIntensity = (0.48 + nightFactor * 0.32) * topPulse;
    topperHaloMat.opacity = (0.45 + nightFactor * 0.29) * topPulse;
    const haloScale = (0.21 + nightFactor * 0.045) * (0.94 + 0.10 * topPulse);
    topperHalo.scale.set(haloScale, haloScale, 1);

    let sumGlow = 0;
    for (const f of fairyLights) {
      const wave = 0.5 + 0.5 * Math.sin(sec * 2.1 - f.heightNorm * 5.2 + f.phase * 0.45);
      const sparkle = 0.5 + 0.5 * Math.sin(sec * f.speed + f.phase);
      const glow = 0.36 + 0.64 * (0.55 * wave + 0.45 * sparkle * sparkle);
      sumGlow += glow;

      f.mat.color.copy(f.litColor);
      f.mat.emissiveIntensity = 0.52 + glow * (1.82 + nightFactor * 0.92);
      f.halo.visible = true;
      f.haloMat.opacity = 0.28 + glow * (0.52 + nightFactor * 0.20);
      const hs = 0.050 + glow * (0.032 + nightFactor * 0.015);
      f.halo.scale.set(hs, hs, 1);
    }
    const avgGlow = sumGlow / fairyLights.length;
    treeLight.intensity = (0.72 + avgGlow * 0.58) * ambientBoost;
  }

  return { group, update };
}

// ── Public Entry Point ────────────────────────────────────────────────────
export function buildChristmasGifts(world) {
  const root = world?.root || world?.scene || new THREE.Group();

  // Verified unobstructed world anchors:
  // - Mini Christmas tree: cozy NE living nook between TV console (x<=7.46) & bookcase (z>=1.02)
  // - Whale Snow Globe: back-north corner of bedroom writing desk (tabletop y=0.765, clear of monitor/mug/hotspot)
  const anchors = {
    tree: [7.86, 0, 0.54],
    globe: [8.70, 0.765, 1.82],
  };

  const tree = buildMiniChristmasTree(anchors.tree);
  const globe = buildSnowGlobe(anchors.globe);

  root.add(tree.group);
  root.add(globe.group);

  // Register clickable 3D hotspots matching world.js / sea-window.js format
  if (Array.isArray(world?.hotspots)) {
    const hsMat = () => new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });

    const treeHs = new THREE.Mesh(new THREE.CylinderGeometry(0.35, 0.37, 1.05, 14), hsMat());
    treeHs.position.set(anchors.tree[0], 0.525, anchors.tree[2]);
    treeHs.userData.hotspot = {
      title: '迷你圣诞树',
      sub: '主人送的2026圣诞礼物，枝头挂着鲸鱼星星顶饰和暖色灯串，树下摆着写给小宠的小礼盒',
      room: 'living',
      spot: 'shelf',
      label: '客厅迷你圣诞树',
      gift: 'christmas_tree',
    };
    treeHs.name = 'hotspot:迷你圣诞树';
    root.add(treeHs);
    world.hotspots.push(treeHs);

    const globeHs = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.15, 0.30, 14), hsMat());
    globeHs.position.set(anchors.globe[0], anchors.globe[1] + 0.15, anchors.globe[2]);
    globeHs.userData.hotspot = {
      title: '圣诞鲸鱼雪花水晶球',
      sub: '戴着圣诞帽的小蓝鲸在水灯塔旁游曳，拧动发条就会飘起雪花、响起八音盒旋律',
      room: 'her_room',
      spot: 'desk',
      label: '书桌鲸鱼水晶球',
      gift: 'snow_globe',
    };
    globeHs.name = 'hotspot:圣诞鲸鱼雪花水晶球';
    root.add(globeHs);
    world.hotspots.push(globeHs);
  }

  // Exact close-up camera presets framed cleanly ABOVE the bottom #cams HUD bar!
  const treeTarget = [anchors.tree[0], 0.45, anchors.tree[2]];
  const treeAz = -0.7256;
  const treeElev = 0.165;
  const treeRad = 1.94;
  const treeHoriz = Math.cos(treeElev) * treeRad;
  const treePos = [
    Number((treeTarget[0] + Math.sin(treeAz) * treeHoriz).toFixed(3)),
    Number((treeTarget[1] + Math.sin(treeElev) * treeRad).toFixed(3)),
    Number((treeTarget[2] + Math.cos(treeAz) * treeHoriz).toFixed(3)),
  ];

  const globeTarget = [anchors.globe[0], anchors.globe[1] + 0.108, anchors.globe[2]];
  const globeAz = 0.7854;
  const globeElev = 0.208;
  const globeRad = 0.71;
  const globeHoriz = Math.cos(globeElev) * globeRad;
  const globePos = [
    Number((globeTarget[0] + Math.sin(globeAz) * globeHoriz).toFixed(3)),
    Number((globeTarget[1] + Math.sin(globeElev) * globeRad).toFixed(3)),
    Number((globeTarget[2] + Math.cos(globeAz) * globeHoriz).toFixed(3)),
  ];

  const cameraPresets = {
    christmas_tree: {
      pos: treePos,
      look: treeTarget,
      target: treeTarget,
      az: treeAz,
      elev: treeElev,
      radius: treeRad,
      fov: 40,
      room: 'living',
      label: '客厅迷你圣诞树',
    },
    snow_globe: {
      pos: globePos,
      look: globeTarget,
      target: globeTarget,
      az: globeAz,
      elev: globeElev,
      radius: globeRad,
      fov: 36,
      room: 'her_room',
      label: '书桌鲸鱼雪花水晶球',
    },
  };

  function computeNightFactor(env) {
    if (!env || typeof env !== 'object') return 0.55;
    const h = Number.isFinite(Number(env.hour)) ? (((Number(env.hour) % 24) + 24) % 24) : 19;
    const dusk = THREE.MathUtils.smoothstep(h, 16.5, 20.0);
    const dawn = 1 - THREE.MathUtils.smoothstep(h, 5.5, 8.5);
    return Math.min(1, Math.max(0, dusk + dawn));
  }

  function update(t = 0, life = null, env = null) {
    const timeMs = Number.isFinite(Number(t)) ? Number(t) : 0;
    const nightFactor = computeNightFactor(env);
    const safeLife = life && typeof life === 'object' ? life : {};
    const treeMode = safeLife.christmasTree || 'twinkle';
    tree.update(timeMs, treeMode, nightFactor);
    globe.update(timeMs, safeLife.snowGlobe || null, nightFactor);
  }

  // Initialize warm default pose
  update(0, { christmasTree: 'twinkle', snowGlobe: { playing: false, melody: 'silent_night' } }, { hour: 19.5 });

  return {
    treeGroup: tree.group,
    globeGroup: globe.group,
    anchors,
    cameraPresets,
    update,
  };
}
