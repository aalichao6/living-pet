import {floorLevel} from './lower-layout.js';
// 角色立绘播放器 —— dsh-pet 的透明 webm 动画贴在 3D 画面上。
//
// 只做表现：切片段、交叉淡入、脚下阴影、朝向相机。行为由 home-state.js 决定。
import * as THREE from './vendor/three.module.js';
import { HoodiePuppet } from './hoodie-puppet.js';

// 有些原始走路片段开头是站立/起步前摇。循环时从 trim 点开始，
// 避免角色已经在移动、画面却还站着滑一段。
const LOOP_TRIM = Object.freeze({ run_happy: 0.90 });

export const CLIPS = Object.freeze({
  idle: 'assets/pet/idle.webm',
  idle_look: 'assets/pet/idle_look.webm',
  idle_hum: 'assets/pet/idle_hum.webm',
  walk: 'assets/pet/walk.webm',
  walk_fast: 'assets/pet/walk_fast.webm',
  run_happy: 'assets/pet/run_happy.webm',
  run_hurry: 'assets/pet/run_hurry.webm',
  // 公开模板不含用户私有的背面帧；保留 key，用正面待机兜底。
  back_idle: 'assets/pet/idle.webm',
  side_idle: 'assets/pet/idle_look.webm',
  turn_look: 'assets/pet/idle_look.webm',
  sleep_in: 'assets/pet/sleep_in.webm',
  sleep_loop: 'assets/pet/sleep_loop.webm',
  sleep_out: 'assets/pet/sleep_out.webm',
  eat_rice: 'assets/pet/eat_rice.webm',
  eat_snack: 'assets/pet/eat_snack.webm',
  wait_food: 'assets/pet/wait_food.webm',
  brush: 'assets/pet/brush.webm',
  mirror: 'assets/pet/mirror.webm',
  desk_code: 'assets/pet/desk_code.webm',
  desk_tap: 'assets/pet/desk_tap.webm',
  desk_mutter: 'assets/pet/desk_mutter.webm',
  fan: 'assets/pet/fan.webm',
  mooncake: 'assets/pet/mooncake.webm',
  kite: 'assets/pet/kite.webm',
  react_happy: 'assets/pet/react_happy.webm',
  react_shy: 'assets/pet/react_shy.webm',
  react_scare: 'assets/pet/react_scare.webm',
  stretch: 'assets/pet/stretch.webm',
  sick: 'assets/pet/sick.webm',
  game: 'assets/pet/game.webm',
  dance: 'assets/pet/dance.webm',
  nap: 'assets/pet/nap.webm',
  curtsy: 'assets/pet/curtsy.webm',
  yawn: 'assets/pet/yawn.webm',
  mutter: 'assets/pet/mutter.webm'
});

const POSTER = Object.fromEntries(Object.keys(CLIPS).map((k) => [k, `assets/pet/${k}.png`]));
const OUTFIT_CLIP_MANIFESTS = Object.freeze({
  claude_hoodie: 'assets/outfits/claude_hoodie/clips/manifest.json',
  snow_whale: 'assets/outfits/snow_whale/clips/manifest.json',
  song_whale: 'assets/outfits/song_whale/clips/manifest.json',
  xmas_cloak: 'assets/outfits/xmas_cloak/clips/manifest.json',
  fluff_whale: 'assets/outfits/fluff_whale/clips/manifest.json'
});
export const OUTFIT_SPRITES = Object.freeze({
  claude_hoodie: Object.freeze({
    front: 'assets/outfits/claude_hoodie/front.png',
    side: 'assets/outfits/claude_hoodie/side.png',
    back: 'assets/outfits/claude_hoodie/back.png',
    planeW: 1.6,
    planeH: 1.6,
    feetCenterY: 0.667
  }),
  snow_whale: Object.freeze({
    front: 'assets/outfits/snow_whale/front.png',
    side: 'assets/outfits/snow_whale/side.png',
    back: 'assets/outfits/snow_whale/back.png',
    planeW: 1.6,
    planeH: 1.6,
    feetCenterY: 0.667
  }),
  song_whale: Object.freeze({
    front: 'assets/outfits/song_whale/front.png',
    side: 'assets/outfits/song_whale/side.png',
    back: 'assets/outfits/song_whale/back.png',
    planeW: 1.6,
    planeH: 1.6,
    feetCenterY: 0.667
  }),
  xmas_cloak: Object.freeze({
    front: 'assets/outfits/xmas_cloak/front.png',
    side: 'assets/outfits/xmas_cloak/side.png',
    back: 'assets/outfits/xmas_cloak/back.png',
    planeW: 1.6,
    planeH: 1.6,
    feetCenterY: 0.667
  }),
  fluff_whale: Object.freeze({
    front: 'assets/outfits/fluff_whale/front.png',
    side: 'assets/outfits/fluff_whale/side.png',
    back: 'assets/outfits/fluff_whale/back.png',
    planeW: 1.6,
    planeH: 1.6,
    feetCenterY: 0.667
  })
});
const PLANE_W = 1.422;
const PLANE_H = 1.6;
const FEET_CENTER_Y = 0.667; // 角色脚底在画面 91.7% 高度处，保证脚踩在地面
const FADE_MS = 260;

function shadowTexture() {
  const c = document.createElement('canvas');
  c.width = 256; c.height = 256;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(128, 128, 8, 128, 128, 120);
  g.addColorStop(0, 'rgba(24,28,34,.58)');
  g.addColorStop(0.42, 'rgba(24,28,34,.24)');
  g.addColorStop(1, 'rgba(24,28,34,0)');
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.ellipse(128, 128, 120, 92, 0, 0, Math.PI * 2);
  ctx.fill();
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// 轻微外凸弧面网格：让 2.5D 立绘表面拥有柔和连续的法线与立体体积感，告别直板纸片感
function createCurvedCardGeometry(w, h, segX = 16, segY = 8, bulge = 0.055) {
  const geo = new THREE.PlaneGeometry(w, h, segX, segY);
  const pos = geo.attributes.position;
  const halfW = w * 0.5;
  const halfH = h * 0.5;
  for (let i = 0; i < pos.count; i++) {
    const nx = pos.getX(i) / halfW;
    const ny = pos.getY(i) / halfH;
    const z = bulge * (1 - nx * nx) * (0.72 + 0.28 * (1 - ny * ny));
    pos.setZ(i, z);
  }
  pos.needsUpdate = true;
  geo.computeVertexNormals();
  return geo;
}

// 给 MeshBasicMaterial 注入轻量 HD-2D 立体体积光影、房间时段色温、边缘轮廓光与鞋底接地 AO
function attachHd2dShader(material, sharedUniforms) {
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uHd2d = sharedUniforms.uHd2d;
    shader.uniforms.uLightDir = sharedUniforms.uLightDir;
    shader.uniforms.uTint = sharedUniforms.uTint;
    shader.uniforms.uRimColor = sharedUniforms.uRimColor;
    shader.uniforms.uRimStrength = sharedUniforms.uRimStrength;
    shader.vertexShader = shader.vertexShader
      .replace(
        '#include <common>',
        `#include <common>
varying vec2 vHdUv;
varying vec3 vHdWorldNormal;
varying vec3 vHdWorldPos;`
      )
      .replace(
        '#include <begin_vertex>',
        `#include <begin_vertex>
vHdUv = uv;
vHdWorldNormal = normalize(mat3(modelMatrix) * normal);
vHdWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;`
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uHd2d;
uniform vec3 uLightDir;
uniform vec3 uTint;
uniform vec3 uRimColor;
uniform float uRimStrength;
varying vec2 vHdUv;
varying vec3 vHdWorldNormal;
varying vec3 vHdWorldPos;`
      )
      .replace(
        '#include <map_fragment>',
        `#include <map_fragment>
if (uHd2d > 0.5) {
  vec3 hdN = normalize(vHdWorldNormal);
  if (!gl_FrontFacing) hdN = -hdN;
  vec3 hdV = normalize(cameraPosition - vHdWorldPos);
  vec3 hdL = normalize(uLightDir);
  float hdNdl = dot(hdN, hdL);
  float hdVol = mix(0.91, 1.06, smoothstep(-0.35, 0.85, hdNdl));
  float hdFresnel = pow(1.0 - clamp(dot(hdN, hdV), 0.0, 1.0), 2.15);
  float hdRim = hdFresnel * mix(0.32, 1.0, smoothstep(-0.2, 0.72, hdNdl)) * uRimStrength;
  float hdFootAo = mix(0.84, 1.0, smoothstep(0.075, 0.165, vHdUv.y));
  diffuseColor.rgb = diffuseColor.rgb * uTint * hdVol * hdFootAo + uRimColor * hdRim;
}`
      );
  };
  material.customProgramCacheKey = () => 'hd2d-sprite-v1';
}

// 实时动态人物地面剪影投影：复用正在播放的透明视频纹理，动作/挥袖/摆尾实时同步投到地板上
function createDynamicCastShadow(layer0Tex, layer1Tex) {
  const w = PLANE_W * 2.0;
  const h = PLANE_H * 0.92;
  const geo = new THREE.PlaneGeometry(w, h);
  // 角色脚底位于纹理底部起 8.33% 处（v = 0.0833），将其精准锚定到本地原点 (0, 0)
  geo.translate(0, 0.4167 * h, 0);
  const uniforms = {
    uMap0: { value: layer0Tex },
    uMap1: { value: layer1Tex },
    uFade0: { value: 1 },
    uFade1: { value: 0 },
    uFlip: { value: 0 },
    uOpacity: { value: 0.27 },
    uColor: { value: new THREE.Color(0x161b24) }
  };
  const mat = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
    vertexShader: `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`,
    fragmentShader: `
uniform sampler2D uMap0;
uniform sampler2D uMap1;
uniform float uFade0;
uniform float uFade1;
uniform float uFlip;
uniform float uOpacity;
uniform vec3 uColor;
varying vec2 vUv;

float sampleSoftAlpha(sampler2D tex, vec2 uv) {
  vec2 d = vec2(0.0075, 0.013);
  float a = texture2D(tex, uv).a * 0.28;
  a += texture2D(tex, uv + vec2( d.x, 0.0)).a * 0.12;
  a += texture2D(tex, uv + vec2(-d.x, 0.0)).a * 0.12;
  a += texture2D(tex, uv + vec2(0.0,  d.y)).a * 0.12;
  a += texture2D(tex, uv + vec2(0.0, -d.y)).a * 0.12;
  a += texture2D(tex, uv + vec2( d.x,  d.y) * 0.85).a * 0.06;
  a += texture2D(tex, uv + vec2(-d.x,  d.y) * 0.85).a * 0.06;
  a += texture2D(tex, uv + vec2( d.x, -d.y) * 0.85).a * 0.06;
  a += texture2D(tex, uv + vec2(-d.x, -d.y) * 0.85).a * 0.06;
  return a;
}

void main() {
  vec2 uv = vec2(uFlip > 0.5 ? (1.0 - vUv.x) : vUv.x, vUv.y);
  float a = 0.0;
  if (uFade0 > 0.001) a += sampleSoftAlpha(uMap0, uv) * uFade0;
  if (uFade1 > 0.001) a += sampleSoftAlpha(uMap1, uv) * uFade1;
  float falloff = smoothstep(0.95, 0.08, vUv.y) * smoothstep(0.04, 0.11, vUv.y);
  float outA = clamp(a * falloff * uOpacity, 0.0, 0.45);
  if (outA < 0.006) discard;
  gl_FragColor = vec4(uColor, outA);
}`
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.rotation.order = 'YXZ';
  mesh.rotation.x = -Math.PI / 2;
  mesh.visible = false;
  return { mesh, uniforms };
}

function wrapAngleDiff(target, current) {
  let d = (target - current) % (Math.PI * 2);
  if (d > Math.PI) d -= Math.PI * 2;
  if (d < -Math.PI) d += Math.PI * 2;
  return d;
}

class Layer {
  constructor(parent, index, hdUniforms) {
    this.video = document.createElement('video');
    this.video.muted = true;
    this.video.playsInline = true;
    this.video.loop = true;
    this.video.preload = 'auto';
    // 离屏 video 也要进入 DOM：部分 Chromium 对完全脱离文档的第二个 video
    // 会一直停在 readyState=0（本次新跑姿就撞上了），不是编码问题。
    this.video.style.cssText = 'position:fixed;left:-10000px;top:0;width:320px;height:180px;pointer-events:none';
    document.body.appendChild(this.video);
    this.texture = new THREE.VideoTexture(this.video);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.texture.minFilter = THREE.LinearFilter;
    this.texture.magFilter = THREE.LinearFilter;
    this.texture.generateMipmaps = false;
    this.material = new THREE.MeshBasicMaterial({
      map: this.texture,
      transparent: true,
      opacity: index === 0 ? 1 : 0,
      alphaTest: 0.02,
      depthWrite: true,
      side: THREE.DoubleSide,
      toneMapped: false
    });
    if (hdUniforms) attachHd2dShader(this.material, hdUniforms);
    this.mesh = new THREE.Mesh(createCurvedCardGeometry(PLANE_W, PLANE_H), this.material);
    this.mesh.position.set(0, FEET_CENTER_Y, index * 0.0018);
    this.mesh.visible = false;
    this.src = '';
    this.loadLog = [];
    this.fade = 0;
    this.target = 0;
    parent.add(this.mesh);
  }
  load(src) {
    // 同一个源已经解码好：直接完成。
    this.loadLog.push({ s: src, p: 'start', rs: this.video.readyState });
    if (this.loadLog.length > 12) this.loadLog.shift();
    // 否则先挂监听再设置 src ——
    // 预取/缓存命中时 loadeddata 可能在监听挂上之前就触发，旧写法会白等 4.5s 超时。
    if (this.src === src) {
      if (this.video.readyState >= 2) return Promise.resolve();
      // 关键：轮询会重复 setClip 同一个片段。若这里重新赋值 src/load()，
      // 会把上一笔加载中止，结果永远停在 idle。复用同一笔 Promise。
      if (this._pendingLoad) return this._pendingLoad;
    }
    this.src = src;
    this.mesh.visible = true;
    const pending = new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; this.loadLog.push({ s: src, p: 'finish', rs: this.video.readyState }); resolve(); } };
      this.video.addEventListener('loadeddata', finish, { once: true });
      this.video.addEventListener('canplay', finish, { once: true });
      this.video.addEventListener('error', finish, { once: true });
      this.video.src = src;
      this.video.load();
      // 离屏 video 不主动 play 时，部分 Chromium 会停在 readyState=0；
      // muted 的 play 只是催加载，真正淡入仍等 setClip。
      this.video.play().catch(() => {});
      if (this.video.readyState >= 2) finish();
      setTimeout(finish, 4500);
    });
    this._pendingLoad = pending;
    pending.finally(() => { if (this._pendingLoad === pending) this._pendingLoad = null; });
    return pending;
  }
  play() {
    this.video.play().catch(() => {});
  }
  setTarget(v) { this.target = v; }
  tick(dt) {
    if (this.fade !== this.target) {
      const step = dt * 1000 / FADE_MS;
      this.fade += Math.sign(this.target - this.fade) * Math.min(step, Math.abs(this.target - this.fade));
      this.material.opacity = this.fade;
      if (this.fade <= 0.001) {
        this.mesh.visible = false;
        try { this.video.pause(); } catch { /* 忽略 */ }
      } else this.mesh.visible = true;
    }
  }
}

export class SpriteActor {
  constructor(scene, { onEnded } = {}) {
    this.scene = scene;
    this.group = new THREE.Group();
    this.group.name = 'da-feiyu-sprite';
    this.group.scale.setScalar(1.28);
    scene.add(this.group);
    this.cardPivot = new THREE.Group();
    this.group.add(this.cardPivot);
    this._hdUniforms = {
      uHd2d: { value: 0 },
      uLightDir: { value: new THREE.Vector3(0.32, 0.72, 0.61) },
      uTint: { value: new THREE.Color(1, 1, 1) },
      uRimColor: { value: new THREE.Color(1.0, 0.96, 0.88) },
      uRimStrength: { value: 0.14 }
    };
    this.layers = [
      new Layer(this.cardPivot, 0, this._hdUniforms),
      new Layer(this.cardPivot, 1, this._hdUniforms)
    ];
    this.active = 0;
    this.current = '';
    this.onEnded = onEnded;
    this.endedHandler = null;
    this.flip = false;
    this.ready = false;
    this.visible = true;
    this.clipLog = [];
    this.outfit = 'default';
    this._outfitView = 'front';
    this._outfitTextures = new Map();
    this._outfitLoader = new THREE.TextureLoader();
    this._outfitManifests = new Map();
    this._outfitManifestPromises = new Map();
    this._videoActive = true;
    this.hoodiePuppet = null;
    for (const id of Object.keys(OUTFIT_CLIP_MANIFESTS)) {
      this._ensureOutfitManifest(id);
    }
    this.outfitMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(1.6, 1.6),
      new THREE.MeshBasicMaterial({
        transparent: true,
        opacity: 1,
        alphaTest: 0.02,
        depthWrite: true,
        side: THREE.DoubleSide,
        toneMapped: false
      })
    );
    this.outfitMesh.position.set(0, FEET_CENTER_Y, 0.004);
    this.outfitMesh.visible = false;
    this.cardPivot.add(this.outfitMesh);

    // 脚下阴影：地面接触核影 + 实时动作同步的动态人物剪影长影 + 坐/躺接触面阴影
    const st = shadowTexture();
    this.floorShadow = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshBasicMaterial({ map: st, transparent: true, depthWrite: false, opacity: 0.9 })
    );
    this.floorShadow.rotation.x = -Math.PI / 2;
    this.floorShadow.position.y = 0.008;
    this.floorShadow.scale.set(0.62, 0.38, 1);
    scene.add(this.floorShadow);
    this.surfaceShadow = this.floorShadow.clone();
    this.surfaceShadow.material = this.floorShadow.material.clone();
    this.surfaceShadow.material.opacity = 0.55;
    scene.add(this.surfaceShadow);
    const dynShadow = createDynamicCastShadow(this.layers[0].texture, this.layers[1].texture);
    this.castShadow = dynShadow.mesh;
    this._castShadowUniforms = dynShadow.uniforms;
    scene.add(this.castShadow);
    this._pos = new THREE.Vector2(6.3, 5.1);
    this._prevPos = new THREE.Vector2(6.3, 5.1);
    this._target = new THREE.Vector2(6.3, 5.1);
    this._elev = 0;
    this._targetElev = 0;
    this._walking = false;
    this._time = 0;
    this._yaw = 0;
    this._yawInit = false;
    this._leanZ = 0;
    this._pitchX = 0;
    this._lastViewTag = 'front:0';
    this._turnPulse = 0;
    this._turnDir = 1;
    this._tmpRight = new THREE.Vector3();
    this._tmpLight = new THREE.Vector3();
  }

  _ensureOutfitManifest(id) {
    const url = OUTFIT_CLIP_MANIFESTS[id];
    if (!url) return Promise.resolve(null);
    if (this._outfitManifests.has(id)) return Promise.resolve(this._outfitManifests.get(id));
    if (this._outfitManifestPromises.has(id)) return this._outfitManifestPromises.get(id);
    const p = fetch(url, { cache: 'no-cache' })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        const valid = data && data.clips && Object.keys(data.clips).length > 0 ? data : null;
        this._outfitManifests.set(id, valid);
        return valid;
      })
      .catch(() => {
        this._outfitManifests.set(id, null);
        return null;
      })
      .finally(() => {
        this._outfitManifestPromises.delete(id);
      });
    this._outfitManifestPromises.set(id, p);
    return p;
  }

  _resolveClipSrc(name, outfit = this.outfit) {
    const key = CLIPS[name] ? name : 'idle';
    if (outfit === 'default') return CLIPS[key];
    const m = this._outfitManifests.get(outfit);
    if (m?.clips?.[key]) return m.clips[key];
    return null;
  }

  _resolvePosterSrc(name, outfit = this.outfit) {
    const key = CLIPS[name] ? name : 'idle';
    if (outfit === 'default') return POSTER[key] || POSTER.idle;
    const m = this._outfitManifests.get(outfit);
    if (m?.posters?.[key]) return m.posters[key];
    return null;
  }

  _resolveLoopTrim(name, outfit = this.outfit) {
    if (outfit === 'default') return LOOP_TRIM[name] || 0;
    const m = this._outfitManifests.get(outfit);
    const t = m?.loop_trim?.[name];
    return typeof t === 'number' && Number.isFinite(t) ? t : 0;
  }

  _usesVideoClip(name = this.current, outfit = this.outfit) {
    return !!this._resolveClipSrc(name || 'idle', outfit);
  }

  // 默认女仆沿用原始 1.422x1.6 平面比例不动；自定义换装 16:9 WebM 按像素等比还原 1:1，不压扁。
  _videoAspectScaleX(outfit = this.outfit) {
    if (outfit === 'default') return 1;
    const m = this._outfitManifests.get(outfit);
    const w = Number(m?.spec?.width) || 640;
    const h = Number(m?.spec?.height) || 360;
    return (w / h) / (PLANE_W / PLANE_H);
  }

  async prime(name = 'idle') {
    const layer = this.layers[this.active];
    const src = this._resolveClipSrc(name) || CLIPS[name] || CLIPS.idle;
    await layer.load(src);
    layer.setTarget(1);
    layer.fade = 1;
    layer.material.opacity = 1;
    layer.play();
    this.current = name;
    this._videoActive = this._usesVideoClip(name);
    this.ready = true;
  }

  // 预取移动用的两种跑姿；真正切换仍走 setClip，避免首次出发还在等视频加载。
  prefetch(names = []) {
    if (!Array.isArray(names) || !names.length) return;
    this._prefetch = this._prefetch || [];
    for (const name of names) {
      const src = this._resolveClipSrc(name);
      if (!src || this._prefetch.some((x) => x.src === src)) continue;
      const v = document.createElement('video');
      v.muted = true;
      v.playsInline = true;
      v.preload = 'auto';
      v.src = src;
      v.load();
      this._prefetch.push({ name, src, el: v });
    }
  }

  async setClip(name, { once = false, fade = true, onEnded = null, force = false } = {}) {
    if (!CLIPS[name]) name = 'idle';
    const reqOutfit = this.outfit;
    const src = this._resolveClipSrc(name, reqOutfit);
    this.clipLog.push({ n: name, p: 'start', cur: this.current, a: this.active, o: reqOutfit, v: !!src });
    if (this.clipLog.length > 20) this.clipLog.shift();

    // 若当前服装还没有该动作的透明 WebM，优雅回退到关节纸偶/静态贴图
    if (!src) {
      this.current = name;
      this._videoActive = false;
      for (const l of this.layers) {
        l.mesh.visible = false;
        try { l.video.pause(); } catch { /* 忽略 */ }
      }
      if (reqOutfit === 'claude_hoodie') {
        if (!this.hoodiePuppet) this.hoodiePuppet = new HoodiePuppet();
        this.outfitMesh.material.map = this.hoodiePuppet.texture;
        this.outfitMesh.material.needsUpdate = true;
        this.outfitMesh.visible = true;
        this.hoodiePuppet.ensureLoaded();
      } else if (OUTFIT_SPRITES[reqOutfit]) {
        this._applyOutfitView(this._outfitView || 'front');
      }
      return;
    }

    const activeLayer = this.layers[this.active];
    if (!force && !once && this._videoActive && activeLayer?.src === src) {
      this.current = name;
      // 若同源图层已加载好但尚未淡入（例如前一次切换被覆盖），确保立刻淡入并隐藏另一层
      if (activeLayer.target < 1 && !activeLayer._pendingLoad) {
        activeLayer.play();
        activeLayer.setTarget(1);
        this.layers[1 - this.active].setTarget(0);
      }
      return;
    }

    const nextIndex = 1 - this.active;
    const next = this.layers[nextIndex];
    const prev = this.layers[this.active];
    next.mesh.visible = true;
    // 清掉这个图层上一轮留下的“跳过前摇后手动循环”监听，避免叠监听。
    if (next.video._trimEnded) {
      next.video.removeEventListener('ended', next.video._trimEnded);
      next.video._trimEnded = null;
    }
    // 不在这里 await 视频：轮询/连续 setClip 时，等待会让 current 一直停在 idle。
    // 先把逻辑片段切过去，视频 ready 后再淡入；加载失败也不会卡住移动。
    const loaded = next.load(src);
    const trimStart = once ? 0 : this._resolveLoopTrim(name, reqOutfit);
    next.video.loop = !once && !trimStart;
    if (trimStart) {
      // 不用 loop 属性：loop 会从 0 重播，前摇每次循环都会出现。
      const onTrimEnded = () => {
        if (this.current !== name || this.outfit !== reqOutfit) return;
        try { next.video.currentTime = trimStart; } catch { /* 还没元数据 */ }
        next.video.play().catch(() => {});
      };
      next.video.addEventListener('ended', onTrimEnded);
      next.video._trimEnded = onTrimEnded;
    }
    next.mesh.visible = true;
    next.fade = 0;
    next.material.opacity = 0;
    next.setTarget(0);
    if (once) {
      this.endedHandler = () => {
        if (this.current === name && this.outfit === reqOutfit) {
          this.onEnded?.(name);
          onEnded?.();
        }
      };
      next.video.addEventListener('ended', this.endedHandler, { once: true });
    }
    this.active = nextIndex;
    this.current = name;
    this._videoActive = true;
    this._lastSwap = performance.now();
    loaded.then(() => {
      if (this.active !== nextIndex || this.outfit !== reqOutfit || next.src !== src) return;
      if (next.video.error && OUTFIT_SPRITES[reqOutfit]) {
        // 仅在视频真正解码/加载报错时回退到关节纸偶，绝不因首帧稍慢就永久停播
        this._videoActive = false;
        for (const l of this.layers) {
          l.mesh.visible = false;
          try { l.video.pause(); } catch { /* 忽略 */ }
        }
        return;
      }
      try { next.video.currentTime = trimStart; } catch { /* 还没元数据 */ }
      next.play();
      next.setTarget(1);
      if (fade) {
        prev.setTarget(0);
      } else {
        prev.fade = 0;
        prev.material.opacity = 0;
        prev.mesh.visible = false;
        next.fade = 1;
        next.material.opacity = 1;
        try { prev.video.pause(); } catch { /* 忽略 */ }
      }
    }).catch(() => {});
    return loaded;
  }

  _loadOutfitTexture(url) {
    const cached = this._outfitTextures.get(url);
    if (cached) return Promise.resolve(cached);
    return this._outfitLoader.loadAsync(url).then((tex) => {
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.minFilter = THREE.LinearFilter;
      tex.magFilter = THREE.LinearFilter;
      tex.generateMipmaps = false;
      this._outfitTextures.set(url, tex);
      return tex;
    });
  }

  _applyOutfitView(view = 'front') {
    const spec = OUTFIT_SPRITES[this.outfit];
    if (!spec) return Promise.resolve(false);
    const key = spec[view] ? view : 'front';
    this._outfitView = key;
    const url = spec[key];
    return this._loadOutfitTexture(url).then((tex) => {
      if (this.outfit !== 'default' && OUTFIT_SPRITES[this.outfit]?.[this._outfitView] === url) {
        this.outfitMesh.material.map = tex;
        this.outfitMesh.material.needsUpdate = true;
        this.outfitMesh.visible = true;
      }
      return true;
    }).catch(() => false);
  }

  setOutfit(id = 'default') {
    const next = OUTFIT_SPRITES[id] ? id : 'default';
    if (this.outfit === next) return;
    this.outfit = next;
    // 切换服装时先彻底隐藏并暂停旧服装的视频层，杜绝跨服装残影（例如女仆层未退场）
    for (const l of this.layers) {
      l.fade = 0;
      l.target = 0;
      l.material.opacity = 0;
      l.mesh.visible = false;
      try { l.video.pause(); } catch { /* 忽略 */ }
    }
    const targetClip = this.current || 'idle';
    if (next === 'default') {
      this.outfitMesh.visible = false;
      this.outfitMesh.rotation.z = 0;
      this.outfitMesh.scale.set(this.flip ? -1 : 1, 1, 1);
      this.outfitMesh.position.y = FEET_CENTER_Y;
      this._videoActive = true;
      this.setClip(targetClip, { fade: false, force: true });
      return;
    }
    const spec = OUTFIT_SPRITES[next];
    this.outfitMesh.position.y = spec.feetCenterY ?? FEET_CENTER_Y;
    this.outfitMesh.rotation.z = 0;
    // 若该服装的 WebM manifest 已缓存且包含当前动作，直接切换透明 WebM 播放
    if (this._resolveClipSrc(targetClip, next)) {
      this.outfitMesh.visible = false;
      this._videoActive = true;
      this.setClip(targetClip, { fade: false, force: true });
      this.prefetch(['run_happy', 'run_hurry']);
      return;
    }
    // 否则先展示关节纸偶/静态贴图兜底，同时异步检查 manifest.json
    this._videoActive = false;
    for (const l of this.layers) {
      l.mesh.visible = false;
      try { l.video.pause(); } catch { /* 忽略 */ }
    }
    if (next === 'claude_hoodie') {
      if (!this.hoodiePuppet) this.hoodiePuppet = new HoodiePuppet();
      this.outfitMesh.material.map = this.hoodiePuppet.texture;
      this.outfitMesh.material.needsUpdate = true;
      this.outfitMesh.visible = true;
      this.hoodiePuppet.ensureLoaded();
    } else {
      for (const v of ['front', 'side', 'back']) {
        if (spec[v]) this._loadOutfitTexture(spec[v]).catch(() => {});
      }
      this._applyOutfitView(this._outfitView || 'front');
    }
    if (OUTFIT_CLIP_MANIFESTS[next]) {
      this._ensureOutfitManifest(next).then((manifest) => {
        if (!manifest || this.outfit !== next) return;
        const curClip = this.current || 'idle';
        if (this._resolveClipSrc(curClip, next)) {
          this.setClip(curClip, { fade: false, force: true });
          this.prefetch(['run_happy', 'run_hurry']);
        }
      });
    }
  }

  setVisible(v) {
    this.visible = v;
    this.group.visible = v;
    this.floorShadow.visible = v;
    this.surfaceShadow.visible = v;
    if (!v && this.castShadow) this.castShadow.visible = false;
  }

  hasNativeClip(name, outfit = this.outfit) {
    if (outfit === 'default') return !!CLIPS[name];
    const m = this._outfitManifests.get(outfit);
    return Array.isArray(m?.native_clips) && m.native_clips.includes(name);
  }

  _updateHd2dLighting({ hour = 14, lampOn = false, sunPos = null } = {}) {
    const h = ((Number(hour) || 14) % 24 + 24) % 24;
    const night = h < 6.5 || h >= 20.5;
    const dusk = h >= 16.8 && h < 20.5;
    const dawn = h >= 5.2 && h < 8;
    const u = this._hdUniforms;
    if (night) {
      if (lampOn) {
        u.uTint.value.setRGB(1.0, 0.94, 0.85);
        u.uRimColor.value.setRGB(1.0, 0.88, 0.70);
        u.uRimStrength.value = 0.16;
      } else {
        u.uTint.value.setRGB(0.76, 0.83, 0.96);
        u.uRimColor.value.setRGB(0.62, 0.78, 1.0);
        u.uRimStrength.value = 0.22;
      }
    } else if (dusk) {
      u.uTint.value.setRGB(1.0, 0.93, 0.87);
      u.uRimColor.value.setRGB(1.0, 0.76, 0.56);
      u.uRimStrength.value = 0.18;
    } else if (dawn) {
      u.uTint.value.setRGB(1.0, 0.96, 0.92);
      u.uRimColor.value.setRGB(1.0, 0.86, 0.72);
      u.uRimStrength.value = 0.15;
    } else {
      u.uTint.value.setRGB(1.0, 0.995, 0.985);
      u.uRimColor.value.setRGB(1.0, 0.97, 0.90);
      u.uRimStrength.value = 0.13;
    }
    if (sunPos) {
      this._tmpLight.set(sunPos.x - this._pos.x, Math.max(3.5, sunPos.y), sunPos.z - this._pos.y).normalize();
      u.uLightDir.value.copy(this._tmpLight);
    }
  }

  update(dt, camera, { pos, elev = 0, walking = false, flip = false, faceCamera = true, view = 'front', kind = 'idle', asleep = false, clip = '', hour = 14, lampOn = false, sunPos = null }) {
    this._time += dt;
    this._prevPos.copy(this._pos);
    this._target.set(pos[0], pos[1]);
    const d = this._pos.distanceTo(this._target);
    if (d > 2.2) {
      this._pos.copy(this._target);
      this._prevPos.copy(this._pos);
    } else {
      const k = 1 - Math.pow(0.001, dt);
      this._pos.lerp(this._target, Math.min(1, k * 1.4));
    }
    this._targetElev = elev;
    const baseY = floorLevel(this._pos.x,this._pos.y);
    this._elev = (d > 2.2 || Math.abs(this._elev-this._targetElev)>1) ? this._targetElev :
      this._elev + (this._targetElev - this._elev) * Math.min(1, dt * 7);
    this._walking = walking;

    const hd2d = this.outfit !== 'default';
    this._hdUniforms.uHd2d.value = hd2d ? 1 : 0;
    if (hd2d) this._updateHd2dLighting({ hour, lampOn, sunPos });

    const bob = walking ? Math.abs(Math.sin(this._time * 7.2)) * 0.014 : Math.sin(this._time * 1.7) * 0.006;
    this.group.position.set(this._pos.x, this._elev + (walking ? bob : 0), this._pos.y);
    if (faceCamera) {
      const dx = camera.position.x - this._pos.x;
      const dz = camera.position.z - this._pos.y;
      const targetYaw = Math.atan2(dx, dz);
      if (!hd2d || !this._yawInit) {
        this._yaw = targetYaw;
        this._yawInit = true;
      } else {
        // 轻微旋转惯性滞后：绕着角色转镜头时产生自然立体视差，而非死板盯镜头
        const yawStep = 1 - Math.exp(-13 * Math.max(dt, 0.001));
        this._yaw += wrapAngleDiff(targetYaw, this._yaw) * yawStep;
      }
      this.group.rotation.y = this._yaw;
    }

    // 2.5D 立体俯仰补偿 + 行走转弯侧倾 + 视角/转向弹性转身微动
    if (hd2d) {
      const dx = camera.position.x - this._pos.x;
      const dz = camera.position.z - this._pos.y;
      const horizDist = Math.max(0.5, Math.hypot(dx, dz));
      const camElevAngle = Math.atan2(camera.position.y - (this._elev + 0.8), horizDist);
      const targetPitch = Math.max(-0.04, Math.min(0.15, camElevAngle * 0.18));
      this._pitchX += (targetPitch - this._pitchX) * Math.min(1, dt * 10);

      let targetLean = 0;
      if (walking && dt > 0.0005) {
        const vx = (this._pos.x - this._prevPos.x) / dt;
        const vz = (this._pos.y - this._prevPos.y) / dt;
        camera.updateMatrixWorld();
        this._tmpRight.setFromMatrixColumn(camera.matrixWorld, 0);
        const lateral = vx * this._tmpRight.x + vz * this._tmpRight.z;
        targetLean = Math.max(-0.055, Math.min(0.055, -lateral * 0.022));
      } else {
        targetLean = Math.sin(this._time * 1.15) * 0.008;
      }
      this._leanZ += (targetLean - this._leanZ) * Math.min(1, dt * 9);

      const viewTag = `${view || 'front'}:${flip ? 1 : 0}`;
      if (viewTag !== this._lastViewTag) {
        this._turnDir = flip ? -1 : 1;
        this._lastViewTag = viewTag;
        this._turnPulse = 1;
      }
      if (this._turnPulse > 0) {
        this._turnPulse = Math.max(0, this._turnPulse - dt / 0.26);
      }
      const tp = this._turnPulse;
      // 弹性转身压缩曲线：1 -> 0.82 -> 1.025 -> 1
      const squashX = tp > 0 ? (1 - Math.sin(tp * Math.PI) * 0.18 + Math.sin(tp * Math.PI * 2) * 0.025) : 1;
      const twistY = tp > 0 ? Math.sin(tp * Math.PI) * 0.15 * this._turnDir : 0;
      this.cardPivot.rotation.set(this._pitchX, twistY, this._leanZ);
      this.cardPivot.scale.set(squashX, 1, 1);
    } else {
      this.cardPivot.rotation.set(0, 0, 0);
      this.cardPivot.scale.set(1, 1, 1);
    }

    this.flip = flip;
    const sx = flip ? -1 : 1;
    const videoScaleX = this._videoAspectScaleX();
    const cardScaleZ = hd2d ? 1 : 0.01;
    const anyVideoVisible = this.layers.some((l) => l.mesh.visible && l.fade > 0.001 && l.video.readyState >= 2);
    const useSpriteFallback = !!OUTFIT_SPRITES[this.outfit] && (!this._videoActive || !anyVideoVisible);
    if (useSpriteFallback) {
      const spec = OUTFIT_SPRITES[this.outfit];
      const baseY = spec.feetCenterY ?? FEET_CENTER_Y;
      const activeClip = clip || this.current;
      const desiredView = asleep ? 'front' : (view || 'front');
      const prevView = this._outfitView;
      this._outfitView = desiredView;
      if (this.outfit === 'claude_hoodie') {
        if (!this.hoodiePuppet) this.hoodiePuppet = new HoodiePuppet();
        if (this.outfitMesh.material.map !== this.hoodiePuppet.texture) {
          this.outfitMesh.material.map = this.hoodiePuppet.texture;
          this.outfitMesh.material.needsUpdate = true;
        }
        this.outfitMesh.visible = true;
        const hopY = this.hoodiePuppet.update(dt, {
          view: desiredView,
          walking,
          kind,
          asleep,
          clip: activeClip
        });
        this.outfitMesh.scale.set(sx, 1, 1);
        this.outfitMesh.rotation.z = 0;
        this.outfitMesh.position.y = baseY + (asleep ? -0.10 : hopY);
      } else {
        if (desiredView !== prevView || !this.outfitMesh.visible || !this.outfitMesh.material.map) {
          this._applyOutfitView(desiredView);
        }
        this.outfitMesh.scale.set(sx, 1, 1);
        this.outfitMesh.rotation.z = 0;
        this.outfitMesh.position.y = baseY;
      }
      if (!this._videoActive) {
        for (const l of this.layers) l.mesh.visible = false;
      } else {
        for (const l of this.layers) l.mesh.scale.set(sx * videoScaleX, 1, cardScaleZ);
        for (const l of this.layers) l.tick(dt);
      }
    } else {
      this.outfitMesh.visible = false;
      for (const l of this.layers) l.mesh.scale.set(sx * videoScaleX, 1, cardScaleZ);
      for (const l of this.layers) l.tick(dt);
    }

    // 阴影：脚底接触核影 + 随主光投射的动态人物剪影长影
    const sitting = this._elev - baseY > 0.1;
    this.floorShadow.position.set(this._pos.x, baseY + 0.008, this._pos.y);
    if (hd2d) {
      const pulse = walking ? Math.sin(this._time * 7.2) * 0.025 : 0;
      this.floorShadow.scale.set(0.56 + pulse, 0.34 + pulse * 0.6, 1);
    } else {
      this.floorShadow.scale.setScalar(walking ? 0.6 + Math.sin(this._time * 7.2) * 0.03 : 0.62);
    }
    this.surfaceShadow.visible = this.visible && sitting;
    if (sitting) {
      this.surfaceShadow.position.set(this._pos.x, this._elev + 0.006, this._pos.y);
      this.surfaceShadow.scale.set(0.52, 0.32, 1);
      this.surfaceShadow.material.opacity = 0.5;
    }
    this.floorShadow.material.opacity = sitting ? 0.18 : (hd2d ? 0.62 : 0.55);

    if (this.castShadow) {
      const showCast = this.visible && hd2d && this._videoActive && anyVideoVisible && !asleep;
      this.castShadow.visible = showCast;
      if (showCast) {
        const l0 = this.layers[0];
        const l1 = this.layers[1];
        const su = this._castShadowUniforms;
        su.uMap0.value = l0.material.map || l0.texture;
        su.uMap1.value = l1.material.map || l1.texture;
        su.uFade0.value = l0.mesh.visible ? l0.fade : 0;
        su.uFade1.value = l1.mesh.visible ? l1.fade : 0;
        su.uFlip.value = flip ? 1 : 0;
        const h = ((Number(hour) || 14) % 24 + 24) % 24;
        const night = h < 6.5 || h >= 20.5;
        su.uOpacity.value = night ? (lampOn ? 0.21 : 0.14) : 0.23;
        const sdx = sunPos ? (this._pos.x - sunPos.x) : -3.6;
        const sdz = sunPos ? (this._pos.y - sunPos.z) : -7.6;
        const sunY = sunPos ? Math.max(4, sunPos.y) : 14;
        const horiz = Math.hypot(sdx, sdz);
        const stretch = Math.max(0.58, Math.min(1.18, (horiz / sunY) * 0.92));
        this.castShadow.position.set(this._pos.x, sitting ? this._elev + 0.009 : baseY + 0.011, this._pos.y);
        this.castShadow.rotation.y = Math.atan2(sdx, sdz) + Math.PI;
        this.castShadow.scale.set(1.28, 1.28 * stretch, 1);
      }
    }
  }

  /** 截图模式：用预生成的透明 PNG，避免无头浏览器等视频首帧。 */
  async prepareShotPoster(name, view = 'front') {
    const key = CLIPS[name] ? name : 'idle';
    if (OUTFIT_CLIP_MANIFESTS[this.outfit]) {
      await this._ensureOutfitManifest(this.outfit);
    }
    const posterUrl = this._resolvePosterSrc(key, this.outfit);
    if (!posterUrl && OUTFIT_SPRITES[this.outfit]) {
      for (const l of this.layers) {
        l.mesh.visible = false;
        try { l.video.pause(); } catch { /* 忽略 */ }
      }
      this._videoActive = false;
      if (this.outfit === 'claude_hoodie') {
        if (!this.hoodiePuppet) this.hoodiePuppet = new HoodiePuppet();
        this.outfitMesh.material.map = this.hoodiePuppet.texture;
        this.outfitMesh.material.needsUpdate = true;
        this.outfitMesh.visible = true;
        const ok = await this.hoodiePuppet.preparePoster(key, view);
        this.current = key;
        return ok;
      }
      const ok = await this._applyOutfitView(view);
      this.current = key;
      return ok;
    }
    const layer = this.layers[this.active];
    try {
      const tex = await new THREE.TextureLoader().loadAsync(posterUrl || POSTER[key] || POSTER.idle);
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.minFilter = THREE.LinearFilter;
      tex.magFilter = THREE.LinearFilter;
      tex.generateMipmaps = false;
      const old = layer.material.map;
      layer.material.map = tex;
      layer.material.opacity = 1;
      layer.material.needsUpdate = true;
      layer.mesh.visible = true;
      layer.mesh.scale.x = (this.flip ? -1 : 1) * this._videoAspectScaleX(this.outfit);
      this.outfitMesh.visible = false;
      this._videoActive = true;
      layer.video.pause();
      this.current = key;
      if (old && old !== tex) { try { old.dispose(); } catch { /* 忽略 */ } }
      return true;
    } catch {
      return this.prepareShot(key, 2.4).then(() => true).catch(() => false);
    }
  }

  /** 截图模式：不用真的等播放，直接把视频 seek 到指定帧。 */
  async prepareShot(name, seconds = 2.4) {
    const layer = this.layers[this.active];
    const src = this._resolveClipSrc(name) || CLIPS[name] || CLIPS.idle;
    await layer.load(src);
    layer.video.pause();
    layer.video.currentTime = seconds;
    await new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; layer.loadLog.push({ s: src, p: 'seeked', rs: layer.video.readyState }); resolve(); } };
      layer.video.addEventListener('seeked', finish, { once: true });
      setTimeout(finish, 1200);
    });
    layer.video.pause();
    layer.material.opacity = 1;
    layer.mesh.visible = true;
    this.outfitMesh.visible = false;
    this._videoActive = true;
    this.current = name;
  }

  dispose() {
    for (const l of this.layers) {
      try { l.video.pause(); l.video.src = ''; } catch { /* 忽略 */ }
      l.texture.dispose();
      l.material.dispose();
      l.mesh.geometry.dispose();
    }
    for (const tex of this._outfitTextures.values()) {
      try { tex.dispose(); } catch { /* 忽略 */ }
    }
    this._outfitTextures.clear();
    this.hoodiePuppet?.dispose?.();
    this.outfitMesh.geometry.dispose();
    this.outfitMesh.material.dispose();
    this.floorShadow.geometry.dispose();
    this.floorShadow.material.dispose();
    this.surfaceShadow.material.dispose();
    if (this.castShadow) {
      this.scene.remove(this.castShadow);
      this.castShadow.geometry.dispose();
      this.castShadow.material.dispose();
    }
  }
}
