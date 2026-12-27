const petName = () => globalThis.__PET_NAME__ || '小宠';
function syncPetNameUI(rawName) {
  const n = String(rawName || '').trim();
  if (!n || globalThis.__PET_NAME__ === n) return;
  globalThis.__PET_NAME__ = n;
  document.title = `${n}的家 · 大平层`;
  const h1 = document.querySelector('h1'); if (h1) h1.textContent = `${n}的家`;
  const actH3 = document.querySelector('#petActions h3'); if (actH3) actH3.textContent = `${n}动作`;
  const tvLbl = document.querySelector('.tv-companion-label'); if (tvLbl) tvLbl.textContent = `${n} · 陪你一起看`;
  const chatB = document.querySelector('#roomChat header b, #chatDrawer header b'); if (chatB) chatB.textContent = `和房间里的${n}聊聊`;
  const chatNote = document.querySelector('.chat-note'); if (chatNote) chatNote.textContent = `房间私聊 · 与主人 QQ 共用${n}的对话和房间经历`;
  const gH2 = document.querySelector('#gardenPanel h2'); if (gH2) gH2.textContent = `${n}的菜园`;
  const invBtn = document.querySelector('[data-invite-lower]'); if (invBtn) invBtn.textContent = `请${n}去海底窗前`;
  const xmasNote = document.getElementById('christmasNote'); if (xmasNote) xmasNote.textContent = `送给${n}的 2026 圣诞礼物`;
}
import {deliPanel} from './deli-ui.js';
import {boardDefaults,atlasItems} from './bakery-goods.js';
import {safePoint} from './walkways.js';
import {deckY,floorLevel,lowerRooms} from './lower-layout.js';
import { endpoint,reflectAccess,needsUnlock,syncChat,wireChat,invite } from './room-client.js';
// living-pet Room —— 页面表现层。
// 事实/行为在 src/home-state.js；这里只读快照、画房间、处理相机与交互。
import * as THREE from './vendor/three.module.js';
import { createWorld } from './world.js';
import { SpriteActor, CLIPS } from './actor.js';
import { createGardenClient } from './garden-client.js';
import { createGardenWorld } from './garden-world.js';
import { getGardenFraming } from './garden-camera.js';
import { createChristmasAudio, MELODIES } from './christmas-audio.js?v=20261225';

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const SHOT = params.get('shot') === '1';
const SHOT_VIEW = params.get('shotView') || (params.get('pov') === '1' ? 'eyes' : 'overview');
const SHOT_LOOK = params.get('shotLook') || 'forward';
const INITIAL_CAM = params.get('cam');
import {eyeFrame} from './sight.js';
const INITIAL_ROOM = params.get('room');

const isTouch = matchMedia('(pointer: coarse)').matches || innerWidth < 760;
const tier = params.get('q') || (isTouch ? 'low' : 'balanced');

// 有些云端工作区把端口映射到 https://host/proxy/13100/… 这种带路径前缀的 URL。
// 页面资源是相对路径，天然能跟上；API 是绝对路径，需要把前缀补回去。
const api = endpoint;
const withToken = api;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;

// 客户端沿服务端给的路点前进：快照每 1.2 秒才来一次，靠它做插值，
// 出发那一刻就能连续移动，不再等下一次轮询。
function advanceRoute(points, start, distance) {
  if (!Array.isArray(points) || points.length < 2) return start;
  let idx = 0;
  let best = Infinity;
  // Choose the current segment, not the nearest waypoint. After a segment's
  // midpoint, nearest-waypoint prediction would skip the next corner and cut
  // through a wall or raised bed before the next server snapshot arrives.
  for (let i = 0; i < points.length - 1; i += 1) {
    const a = points[i], b = points[i + 1];
    const dx = b[0] - a[0], dz = b[1] - a[1], len2 = dx * dx + dz * dz;
    const t = len2 ? clamp(((start[0] - a[0]) * dx + (start[1] - a[1]) * dz) / len2, 0, 1) : 0;
    const d = Math.hypot(a[0] + dx * t - start[0], a[1] + dz * t - start[1]);
    if (d < best) { best = d; idx = i; }
  }
  let pos = [start[0], start[1]];
  let left = Math.max(0, distance);
  for (let i = idx + 1; i < points.length; i += 1) {
    const nx = points[i][0];
    const nz = points[i][1];
    const seg = Math.hypot(nx - pos[0], nz - pos[1]);
    if (seg < 1e-6) continue;
    if (left <= seg) {
      const t = left / seg;
      return [pos[0] + (nx - pos[0]) * t, pos[1] + (nz - pos[1]) * t];
    }
    left -= seg;
    pos = [nx, nz];
  }
  return pos;
}

const canvas = $('scene');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio || 1, tier === 'low' ? 1 : 1.35));
renderer.setSize(innerWidth, innerHeight, false);
renderer.shadowMap.enabled = tier !== 'low';
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.shadowMap.autoUpdate = false;
renderer.shadowMap.needsUpdate = true;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.04;
renderer.outputColorSpace = THREE.SRGBColorSpace;
if ('useLegacyLights' in renderer) renderer.useLegacyLights = false;

const world = createWorld(renderer, { quality: tier });

// ── 电视投屏（浏览器标签页 → 电视纹理）───────────────────────────────────
// 抖音网页不能可靠地 iframe 进 3D 画布；这里用用户主动选择的屏幕共享流做实时纹理，
// 选「抖音标签页」后，原标签页里滚动/刷视频，房间电视同步显示。
let lastSharedClip=0;
let tvStream = null;
let tvTexture = null;
let tvVideoEl = null;
const tvMat = world.tvScreen?.material || null;
const tvOriginalMap = tvMat?.map || null;
const tvOriginalEmissiveMap = tvMat?.emissiveMap || null;
const tvOriginalEmissiveIntensity = tvMat?.emissiveIntensity ?? 0.55;

// 投屏控制扩展：页面只发命令，真正的鼠标事件由本机 Chrome/Edge 扩展转发到抖音标签页。
let tvControlOn = false;
let tvFollowOn = false;
let tvCompanionSize = Math.max(160, Math.min(520, Number(localStorage.getItem('home-tv-companion-size')) || 320));
let tvBubbleOn = false;
let tvOpinionBusy = false;
let tvOpinionTimer = 0;
let tvOpinionWarmup = 0;
let tvBubbleTimer = 0;
let tvExtensionReady = false;
let tvCommandSeq = 0;
const tvCommandWaiters = new Map();
let tvLastMoveAt = 0;
let tvPointerStart = null;

function tvExtensionPost(data) {
  window.postMessage({ source: 'dafiyu-tv-page', ...data }, '*');
}
function sendTvCommand(action, payload = {}) {
  if (!tvStream) return Promise.reject(new Error('先打开电视投屏'));
  if (!tvExtensionReady) return Promise.reject(new Error('没有检测到投屏控制扩展；请安装 extensions/douyin-control'));
  const id = `tv-${Date.now()}-${++tvCommandSeq}`;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      tvCommandWaiters.delete(id);
      reject(new Error('抖音标签页没有响应，请确认它已打开'));
    }, 3000);
    tvCommandWaiters.set(id, { resolve, reject, timer });
    tvExtensionPost({ type: 'command', id, action, payload });
  });
}
function applyTvControlPref() {
  const overlay = $('tvOverlay');
  const button = $('tvControlBtn');
  if (overlay) overlay.classList.toggle('control', tvControlOn && !!tvStream);
  if (button) {
    button.classList.toggle('active', tvControlOn && !!tvStream);
    button.textContent = tvControlOn && !!tvStream ? '控制中' : '控制';
    button.title = tvExtensionReady
      ? '在电视画面上移动/点击/滚动，把鼠标操作转发到抖音标签页'
      : '需要安装扩展 extensions/douyin-control';
  }
}
function applyTvFollow() {
  const box = $('tvCompanion');
  const video = $('tvCompanionVideo');
  const button = $('tvFollowBtn');
  const on = !!tvFollowOn && !!tvStream;
  if (box) {
    box.classList.toggle('on', on);
    box.setAttribute('aria-hidden', String(!on));
  }
  if (video) {
    if (on) video.play().catch(() => {});
    else { try { video.pause(); } catch {} }
  }
  if (button) {
    button.classList.toggle('active', on);
    button.textContent = on ? '跟随中' : '跟随一起看';
    button.setAttribute('aria-pressed', String(on));
  }
  if (!on) hideTvCompanionBubble();
  syncTvOpinionTimer();
}

function applyTvCompanionSize() {
  const box = $('tvCompanion');
  const input = $('tvCompanionSize');
  tvCompanionSize = Math.max(160, Math.min(520, Number(tvCompanionSize) || 320));
  if (box) box.style.setProperty('--tv-companion-size', `${tvCompanionSize}px`);
  if (input && Number(input.value) !== tvCompanionSize) input.value = String(tvCompanionSize);
}
function applyTvBubblePref() {
  const button = $('tvCompanionBubbleBtn');
  if (button) {
    button.classList.toggle('active', tvBubbleOn);
    button.textContent = tvBubbleOn ? '气泡 开' : '气泡 关';
    button.setAttribute('aria-pressed', String(tvBubbleOn));
  }
  if (!tvBubbleOn) hideTvCompanionBubble();
}
function hideTvCompanionBubble() {
  const bubble = $('tvCompanionBubble');
  if (bubble) bubble.hidden = true;
  if (tvBubbleTimer) { clearTimeout(tvBubbleTimer); tvBubbleTimer = 0; }
}
function showTvCompanionBubble(text) {
  if (!tvBubbleOn || !tvFollowOn || !text) return;
  const bubble = $('tvCompanionBubble');
  if (!bubble) return;
  bubble.textContent = String(text).trim().slice(0, 260);
  bubble.hidden = false;
  if (tvBubbleTimer) clearTimeout(tvBubbleTimer);
  tvBubbleTimer = setTimeout(() => { bubble.hidden = true; tvBubbleTimer = 0; }, 14_000);
}
function captureTvFrame() {
  const video = ($('tvOverlayVideo')?.videoWidth ? $('tvOverlayVideo') : tvVideoEl);
  if (!video || !video.videoWidth || video.readyState < 2) return '';
  const maxW = 1280;
  const scale = Math.min(1, maxW / video.videoWidth);
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
  const ctx = canvas.getContext('2d');
  if (!ctx) return '';
  try { ctx.drawImage(video, 0, 0, canvas.width, canvas.height); } catch { return ''; }
  return canvas.toDataURL('image/jpeg', 0.82);
}
async function requestTvOpinion(manual = false) {
  if (tvOpinionBusy || needsUnlock(setRoomChatOpen)) return;
  if (!tvStream || (!manual && !tvFollowOn)) { if (manual) toast(!tvStream ? '先打开电视投屏' : '先让她跟随一起看'); return; }
  if (!manual && document.hidden) return;
  const image = captureTvFrame();
  if (!image) { if (manual) toast('电视画面还没准备好'); return; }
  tvOpinionBusy = true;
  if (manual && tvBubbleOn) showTvCompanionBubble('……让我看看。');
  try {
    const response = await fetch(api('/api/tv/opinion'), {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ image })
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) throw new Error(data.error || `HTTP ${response.status}`);
    const reply = String(data.reply || '').trim();
    if (!reply) throw new Error('她没说出看法');
    showTvCompanionBubble(reply);
    if (manual && !tvBubbleOn) toast(`她：${reply.slice(0, 90)}`);
  } catch (error) {
    if (manual) toast(`她没看清：${error?.message || error}`);
  } finally {
    tvOpinionBusy = false;
  }
}
function syncTvOpinionTimer() {
  if (tvOpinionTimer) { clearInterval(tvOpinionTimer); tvOpinionTimer = 0; }
  if (tvOpinionWarmup) { clearTimeout(tvOpinionWarmup); tvOpinionWarmup = 0; }
  if (!tvFollowOn || !tvBubbleOn || !tvStream) return;
  tvOpinionWarmup = setTimeout(() => { tvOpinionWarmup = 0; requestTvOpinion(false); }, 2200);
  tvOpinionTimer = setInterval(() => requestTvOpinion(false), 60_000);
}

async function takeHerToTv() {
  try {
    if (state?.her?.asleep) {
      await act('wake');
      setTimeout(() => { act('command', { room: 'living', spot: 'tv' }); }, 500);
    } else {
      act('command', { room: 'living', spot: 'tv' });
    }
  } catch { /* 状态轮询会继续；不阻断陪伴层 */ }
}

function tvContentPoint(e) {
  const video = $('tvOverlayVideo');
  if (!video) return { x: 0.5, y: 0.5 };
  const rect = video.getBoundingClientRect();
  const vw = Number(video.videoWidth) || rect.width || 1;
  const vh = Number(video.videoHeight) || rect.height || 1;
  const scale = Math.min(rect.width / vw, rect.height / vh);
  const contentW = vw * scale;
  const contentH = vh * scale;
  const left = rect.left + (rect.width - contentW) / 2;
  const top = rect.top + (rect.height - contentH) / 2;
  return {
    x: clamp((e.clientX - left) / contentW, 0, 1),
    y: clamp((e.clientY - top) / contentH, 0, 1)
  };
}

window.addEventListener('message', (event) => {
  if (event.source !== window || !event.data || event.data.source !== 'dafiyu-tv-extension') return;
  if (event.data.type === 'ready') {
    tvExtensionReady = true;
    applyTvControlPref();
    return;
  }
  if (event.data.type !== 'result' || !event.data.id) return;
  const waiter = tvCommandWaiters.get(event.data.id);
  if (!waiter) return;
  clearTimeout(waiter.timer);
  tvCommandWaiters.delete(event.data.id);
  if (event.data.ok === false) waiter.reject(new Error(event.data.error || '投屏控制失败'));
  else waiter.resolve(event.data);
});
// 扩展的 content script 可能比 app.js 晚，页面主动握手并重试两次。
tvExtensionPost({ type: 'ping' });
setTimeout(() => tvExtensionPost({ type: 'ping' }), 900);
setTimeout(() => tvExtensionPost({ type: 'ping' }), 2600);

function applyTvCastChip() {
  const chip = $('tvChip');
  if (!chip) return;
  const on = !!tvStream;
  chip.classList.toggle('active', on);
  chip.setAttribute('aria-pressed', String(on));
  const state = $('tvState');
  if (state) state.textContent = on ? '投屏中' : '投屏';
  const bar = $('tvBar');
  if (bar) bar.hidden = !on;
  if (!on) {
    tvControlOn = false;
    tvFollowOn = false;
    setTvOverlayMode('off');
  }
  applyTvControlPref();
  applyTvFollow();
}

function stopTvCast(message) {
  if (tvStream) {
    const stream = tvStream;void act('note_event',{note:'tv_stop'});
    tvStream = null;
    try { stream.getTracks().forEach((track) => { try { track.stop(); } catch {} }); } catch {}
  }
  if (tvVideoEl) {
    try { tvVideoEl.pause(); } catch {}
    try { tvVideoEl.srcObject = null; } catch {}
    try { tvVideoEl.remove(); } catch {}
    tvVideoEl = null;
  }
  const overlayVideo = $('tvOverlayVideo');
  if (overlayVideo) {
    try { overlayVideo.pause(); } catch {}
    try { overlayVideo.srcObject = null; } catch {}
  }
  if (tvQuoteTimer) { clearTimeout(tvQuoteTimer); tvQuoteTimer = 0; }
  const quote = $('tvQuote');
  if (quote) quote.hidden = true;
  if (tvTexture) {
    try { tvTexture.dispose(); } catch {}
    tvTexture = null;
  }
  if (tvMat) {
    tvMat.map = tvOriginalMap;
    tvMat.emissiveMap = tvOriginalEmissiveMap;
    tvMat.emissiveIntensity = tvOriginalEmissiveIntensity;
    tvMat.needsUpdate = true;
  }
  tvControlOn = false;
  tvFollowOn = false;
  applyTvControlPref();
  applyTvFollow();
  applyTvCompanionSize();
applyTvBubblePref();
applyTvCastChip();
  if (message) toast(message);
}

function tvCastUnavailableReason() {
  if (!window.isSecureContext) {
    const where = location.host || location.protocol;
    return `投屏需要 HTTPS 或 localhost；当前是 ${where}。用局域网 IP 直接打开时浏览器不会弹共享窗口，请用 localhost/SSH 隧道或 HTTPS。`;
  }
  if (!navigator.mediaDevices?.getDisplayMedia) {
    return '这个浏览器不支持投屏，请用桌面 Chrome / Edge，不要用手机内置浏览器';
  }
  return '';
}

async function startTvCast() {
  if (tvStream || needsUnlock(setRoomChatOpen)) return;
  if (!tvMat) { toast('电视屏幕还没准备好，等房间加载完再点'); return; }
  const reason = tvCastUnavailableReason();
  if (reason) { toast(reason); return; }
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { frameRate: 30 },
      audio: false
    });
    if (!stream) return;
    tvStream = stream;tvBubbleOn=false;applyTvBubblePref();void act('note_event',{note:'tv_start'});
    tvVideoEl = document.createElement('video');
    tvVideoEl.muted = true;
    tvVideoEl.playsInline = true;
    tvVideoEl.autoplay = true;
    tvVideoEl.srcObject = stream;
    tvVideoEl.style.cssText = 'position:fixed;left:-2px;top:-2px;width:1px;height:1px;opacity:0;pointer-events:none';
    document.body.appendChild(tvVideoEl);
    tvVideoEl.play().catch(() => { /* 静音的 MediaStream 一般能自动播放 */ });
    tvTexture = new THREE.VideoTexture(tvVideoEl);
    tvTexture.colorSpace = THREE.SRGBColorSpace;
    tvTexture.minFilter = THREE.LinearFilter;
    tvTexture.magFilter = THREE.LinearFilter;
    tvTexture.generateMipmaps = false;
    tvMat.map = tvTexture;
    tvMat.emissiveMap = tvTexture;
    tvMat.emissiveIntensity = 0.95;
    tvMat.needsUpdate = true;
    const overlayVideo = $('tvOverlayVideo');
    if (overlayVideo) {
      overlayVideo.srcObject = stream;
      overlayVideo.play().catch(() => { /* 用户已点击，静音视频通常可以播放 */ });
    }
    const track = stream.getVideoTracks?.()[0];
    if (track) track.addEventListener('ended', () => stopTvCast('电视投屏已结束'), { once: true });
    applyTvCastChip();
    toast('已投到电视：在原标签页里打开抖音并滚动，房间电视会同步');
  } catch (error) {
    const name = String(error?.name || '');
    if (name === 'NotAllowedError' || name === 'AbortError') {
      stopTvCast();
      toast('投屏已取消：你没有选择标签页，或浏览器/系统权限拦截了屏幕共享。请点允许后重试。');
      return;
    }
    if (name === 'NotFoundError') {
      stopTvCast();
      toast('没有可共享的窗口：请打开一个抖音标签页后再点投屏');
      return;
    }
    if (name === 'NotReadableError' || name === 'SecurityError' || name === 'NotSupportedError') {
      stopTvCast();
      toast(`投屏被浏览器拦截（${name}）：请检查系统屏幕录制权限、企业策略，或换桌面 Chrome/Edge`);
      return;
    }
    tvStream = null;
    stopTvCast();
    toast(`投屏失败：${error?.message || name || '浏览器拒绝共享'}`);
  }
}

const scene = world.scene;
let gardenController = null;

// 点击移动用的透明拾取面：覆盖主屋、菜园、连接步道与海风甜品店。
const pickFloor = new THREE.Mesh(
  new THREE.PlaneGeometry(38, 28),
  new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false })
);
pickFloor.rotation.x = -Math.PI / 2;
pickFloor.position.set(10, 0, 1.8);
pickFloor.name = 'pick-floor';
pickFloor.renderOrder = -1;
scene.add(pickFloor);

const clickMarker = new THREE.Mesh(
  new THREE.RingGeometry(0.17, 0.235, 36),
  new THREE.MeshBasicMaterial({ color: 0x8fc1ff, transparent: true, opacity: 0, depthWrite: false, side: THREE.DoubleSide })
);
clickMarker.rotation.x = -Math.PI / 2;
clickMarker.position.set(6.6, 0.13, 4.5);
clickMarker.visible = false;
clickMarker.raycast = () => {}; // 不挡住下一次点击
scene.add(clickMarker);
let clickMarkerUntil = 0;

// 角色的统一外层：点击时对整只角色做 Q 弹/压扁，不碰地面阴影和相机。
const charWrap = new THREE.Group();
charWrap.name = 'char-wrap';
scene.add(charWrap);
let bounceAt = 0;

function bounceCharacter() {
  bounceAt = performance.now();
}

function updateBounce(now) {
  if (!bounceAt) return;
  const t = (now - bounceAt) / 420;
  if (t >= 1) {
    bounceAt = 0;
    charWrap.position.y = 0;
    charWrap.scale.set(1, 1, 1);
    return;
  }
  const e = Math.sin(t * Math.PI);
  // 只压 Y；X/Z 缩放会把角色按世界原点缩放，导致她横向漂移。
  charWrap.position.y = e * 0.055;
  charWrap.scale.set(1, 1 - e * 0.10, 1);
}
const camera = new THREE.PerspectiveCamera(40, innerWidth / innerHeight, 0.08, 500);

const actor = new SpriteActor(scene, {
  onEnded: () => { /* 由 syncActor 兜底 */ }
});
charWrap.add(actor.group);
let chibi = null;
let chibiReady = false;
let chibiLoading = null;
let model3d = null;
let modelReady = false;
let modelLoading = null;
let modelQuality = 'optimized';
let modelSwitching = null;
const MODEL_URLS = Object.freeze({
  optimized: './assets/models/da-feiyu.opt.glb',
  source: './assets/models/da-feiyu.glb'
});
let charMode = localStorage.getItem('home-char-mode') === '3d' ? '3d' : 'webm';
if (params.get('char') === '3d') charMode = '3d';
let currentOutfit = 'default';
const HIDE_HUD = params.get('hud') === '0';

// 成品模型优先；加载失败才退回程序化占位。默认（立绘）不加载 3D 模型。
// 两个画质档共用同一套 ModelActor，只换 GLB URL。
function ensureModel3d(quality = modelQuality) {
  if (modelReady && model3d && modelQuality === quality) return Promise.resolve(true);
  if (modelLoading) return modelLoading;
  modelLoading = import('./model-actor.js').then(async (mod) => {
    if (!mod?.ModelActor) return false;
    const url = MODEL_URLS[quality] || MODEL_URLS.optimized;
    const m = new mod.ModelActor(scene, { url, quality, outfit: currentOutfit });
    charWrap.add(m.group);
    const ok = await m.load();
    if (!ok) { try { m.dispose(); } catch { /* 忽略 */ } return false; }
    const old = model3d;
    model3d = m;
    modelReady = true;
    modelQuality = quality;
    if (old) { try { old.dispose(); } catch { /* 忽略 */ } }
    return true;
  }).catch(() => false).finally(() => { modelLoading = null; });
  return modelLoading;
}
function ensureChibi() {
  if (chibiLoading) return chibiLoading;
  chibiLoading = import('./actor3d.js').then((mod) => {
    if (!mod?.ChibiActor) return false;
    chibi = new mod.ChibiActor(scene);
    chibi.setOutfit?.(currentOutfit);
    charWrap.add(chibi.group);
    chibiReady = true;
    return true;
  }).catch(() => false);
  return chibiLoading;
}
async function ensure3d(quality = modelQuality) {
  if (await ensureModel3d(quality)) {
    await model3d?.setOutfit?.(currentOutfit);
    return true;
  }
  return ensureChibi();
}
function updateModelQualityChip(loading = false) {
  const button = $('modelQualityChip');
  const stateEl = $('modelQualityState');
  if (!button) return;
  const high = modelQuality === 'source';
  button.classList.toggle('active', high);
  button.setAttribute('aria-pressed', String(high));
  button.disabled = loading;
  button.title = high
    ? '当前：高画质 58.9 MB 原始模型；点击切回 6.7 MB 标准模型'
    : '当前：标准 6.7 MB；点击加载 58.9 MB 原始模型（首次较慢）';
  if (stateEl) stateEl.textContent = loading ? '加载中…' : high ? '高画质' : '标准';
}

async function switchModelQuality() {
  if (modelSwitching || modelLoading) return;
  const next = modelQuality === 'source' ? 'optimized' : 'source';
  const previousMode = charMode;
  const previousQuality = modelQuality;
  modelSwitching = next;
  updateModelQualityChip(true);
  toast(next === 'source'
    ? '正在加载 58.9 MB 原始模型，首次会比较久…'
    : '正在切回 6.7 MB 标准模型…');
  try {
    // 如果当前还在加载标准模型，等它结束后再加载目标档；不能误报成功。
    let ok = await ensureModel3d(next);
    if (ok && modelQuality !== next) ok = await ensureModel3d(next);
    if (!ok) {
      toast(next === 'source' ? '原始模型加载失败，继续用标准模型' : '模型切换失败');
      if (!modelReady && previousQuality === 'optimized') await ensureModel3d('optimized').catch(() => false);
      if (!modelReady) {
        charMode = previousMode;
        document.querySelectorAll('#modeChip button').forEach((x) => x.classList.toggle('on', x.dataset.mode === charMode));
      }
    } else {
      charMode = '3d';
      document.querySelectorAll('#modeChip button').forEach((x) => x.classList.toggle('on', x.dataset.mode === charMode));
      applySpriteViewPref();
      applyCharVisibility();
      syncCharacter();
      focusCharacter();
      toast(next === 'source' ? '已切换高画质：原始模型 58.9 MB' : '已切回标准画质：6.7 MB');
    }
  } catch (error) {
    toast(`模型切换失败：${error?.message || error}`);
  } finally {
    modelSwitching = null;
    updateModelQualityChip(false);
    applyCharVisibility();
  }
}

const OUTFIT_LABELS = Object.freeze({
  default: '蓝白女仆裙',
  claude_hoodie: '小黄花卫衣套',
  snow_whale: '雪落鲸背（冬夜暖光）',
  song_whale: '春和景明-百褶藏鲸',
  xmas_cloak: '糖霜小鲸',
  fluff_whale: '雪绒鲸'
});
const OUTFIT_SHORT = Object.freeze({
  default: '蓝白裙',
  claude_hoodie: '小黄花卫衣',
  snow_whale: '雪落鲸背',
  song_whale: '百褶藏鲸',
  xmas_cloak: '糖霜小鲸',
  fluff_whale: '雪绒鲸'
});
const OUTFIT_IDS = Object.freeze(Object.keys(OUTFIT_LABELS));
function nextOutfitId(cur) {
  const idx = OUTFIT_IDS.indexOf(cur);
  return OUTFIT_IDS[(idx >= 0 ? idx + 1 : 1) % OUTFIT_IDS.length];
}

function use3dActive() { return charMode === '3d' && (modelReady || chibiReady); }
function applyOutfit(nextOutfit = 'default') {
  const id = Object.hasOwn(OUTFIT_LABELS, nextOutfit) ? nextOutfit : 'default';
  const changed = currentOutfit !== id;
  currentOutfit = id;
  actor.setOutfit?.(id);
  chibi?.setOutfit?.(id);
  world.setOutfit?.(id);
  if (model3d) {
    Promise.resolve(model3d.setOutfit?.(id)).then(() => {
      applyCharVisibility();
      syncCharacter();
    }).catch(() => {});
  } else if (charMode === '3d') {
    ensure3d().then(() => {
      applyCharVisibility();
      syncCharacter();
    }).catch(() => {});
  }
  if (changed) {
    applyCharVisibility();
  }
}
function applyCharVisibility() {
  const eyes = VIEW.mode === 'eyes';
  const showModel = !eyes && charMode === '3d' && modelReady;
  const showChibi = !eyes && charMode === '3d' && !showModel && chibiReady;
  const use3d = showModel || showChibi;
  actor.setVisible(!eyes && !use3d);
  model3d?.setVisible(showModel);
  chibi?.setVisible(showChibi);
}

// ── 相机 ──────────────────────────────────────────────────────────────────
const INITIAL_VIEW = Object.freeze({
  target: Object.freeze([6.7, 0.35, 4.6]),
  az: -0.62,
  elev: 1.0,
  radius: 19.2,
  fov: 40
});
const VIEW = {
  target: new THREE.Vector3(...INITIAL_VIEW.target),
  az: INITIAL_VIEW.az,
  elev: INITIAL_VIEW.elev,
  radius: INITIAL_VIEW.radius,
  mode: 'overview',
  fpRoom: 'living',
  fpPos: new THREE.Vector3(4.7, 1.55, 7.0),
  fpLook: new THREE.Vector3(7.2, 1.05, 2.2),
  fpYaw: 0,
  fpPitch: 0,
  follow: false,
  shot: false
};
const camPos = new THREE.Vector3();
const camLook = new THREE.Vector3(6.4, 1.0, 4.35);
const desiredPos = new THREE.Vector3();
const desiredLook = new THREE.Vector3();

// 房间照片用的近景机位：给 QQ 发图时，重点是她和所在的房间，而不是整张大平层平面图。
const ROOM_CAM = {
  living: { center: [6.3, 4.3], az: -0.72, elev: 0.8, r: 8.2 },
  kitchen: { center: [2.0, 2.1], az: 0.65, elev: 0.78, r: 7.0 },
  dining: { center: [2.1, 5.1], az: 0.55, elev: 0.78, r: 6.8 },
  her_room: { center: [10.8, 2.2], az: -0.75, elev: 0.78, r: 7.6 },
  corridor: { center: [10.4, 5.0], az: 0.55, elev: 0.8, r: 6.0 },
  bathroom: { center: [12.0, 6.9], az: -0.6, elev: 0.76, r: 5.4 },
  laundry: { center: [9.6, 6.5], az: 0.5, elev: 0.78, r: 5.2 },
  balcony: { center: [4.6, 8.2], az: 0.15, elev: 0.72, r: 7.0 },
  foyer: { center: [1.0, 6.2], az: -0.55, elev: 0.76, r: 5.2 },
  garden: { center: [6.6, -3.8], az: -2.92, elev: .85, r: 9.2 },
  yard: { center: [-.65, 3.0], az: -1.8, elev: .75, r: 7 },
  deli_path: { center: [17.1, .25], az: -1.26, elev: .76, r: 10.5 },
  deli: { center: [21.7, 3.48], az: -1.24, elev: .85, r: 8.8 },
  bakery_path: { center: [15.8, -1.6], az: -1.02, elev: .76, r: 9.0 },
  bakery: { center: [20.1, -3.4], az: -1.16, elev: .68, r: 8.6 }
};

const FP_PRESETS = {
  west:{pos:[-2,1.62,6.27],look:[-4.9,1.28,1.60],label:'西侧草地'},
  east:{pos:[14.1,1.61,3.4],look:[18.5,1.25,2.3],label:'东侧草地'},
  north:{pos:[6.2,1.63,-9.7],look:[6.17,1.27,-6.9],label:'菜园后草坡'},
  lookout:{pos:[16.42,1.65,4.5],look:[16.5,1.29,9],label:'看海木台'},
  patio:{pos:[17.18,1.55,-4.8],look:[15.46,1.05,-5.42],label:'遮阳伞座'},
  observatory:{pos:[8.34,-2.35,9.72],look:[8.34,-2.46,18.5],label:'负一楼'},
  sea_stairs:{pos:[3.61,-2.45,12.96],look:[7,-2.46,13.2],label:'海景楼梯'},
  living: { pos: [4.10, 1.55, 6.63], look: [6.50, 1.0, 2.95], label: '客厅' },
  kitchen: { pos: [3.9, 1.55, 3.25], look: [0.8, 1.0, 0.9], label: '厨房' },
  dining: { pos: [0.75, 1.55, 6.95], look: [2.6, 1.0, 4.6], label: '餐厅' },
  her_room: { pos: [8.75, 1.55, 4.15], look: [11.6, 0.95, 1.15], label: '她的房间' },
  corridor: { pos: [12.9, 1.55, 5.0], look: [8.6, 1.2, 5.0], label: '走廊' },
  bathroom: { pos: [12.35, 1.55, 5.86], look: [11.1, 1.0, 7.4], label: '卫生间' },
  laundry: { pos: [9.0, 1.55, 5.8], look: [10.4, 1.0, 7.0], label: '家政间' },
  balcony: { pos: [6.75, 1.66, 7.98], look: [5.8, .83, 12.0], label: '阳台' },
  foyer: { pos: [1.55, 1.55, 6.9], look: [0.15, 1.2, 5.55], label: '玄关' },
  garden: { pos: [.72, 1.55, -3.6], look: [6.2, .85, -4.6], label: '菜园' },
  yard: { pos: [-.65, 1.55, 3], look: [-.65, 1, -3.6], label: '屋外小径' },
  deli_path: { pos:[16.32,1.5,-1.6], look:[19.66,1.52,2.73], label:'暖潮小径' },
  deli: { pos:[19.79,1.57,1.69], look:[23,1.43,3.23], label:'暖潮熟食店' },
  bakery_path: { pos: [13.48, 1.52, -3.59], look: [18.6, 1.86, -3.38], label: '甜品店步道' },
  bakery: { pos: [19.72, 1.602, -1.18], look: [20.13, 1.38, -4.58], label: '海风甜品店' }
};
function atMealSeat(her){
  return her?.room==='deli' && her.spot==='window' && her.pose==='sit' && !her.walking;
}
const standingSpriteScale=actor.group.scale.clone();
function seatSprite(her){
  // The original 640x360 videos share a half-width travel card. Fit them to
  // their native aspect only at this table; other outfits already scale by aspect.
  actor.group.scale.copy(standingSpriteScale);
  if(!atMealSeat(her))return;
  actor.group.scale.multiplyScalar(.78);
  if(actor.outfit==='default')actor.group.scale.x*=2;
  actor.group.position.y-=.069;
}
function setFP(room, snap = true) {
  if (room === 'garden' && gardenController) {
    gardenController.setOpen(true);
    return;
  }
  const p = FP_PRESETS[room] || FP_PRESETS.living;
  VIEW.fpRoom = FP_PRESETS[room] ? room : 'living';
  if(!SHOT){
    camera.fov=room==='deli'?64:['bakery','bakery_path','deli_path'].includes(room)?57:40;
    camera.updateProjectionMatrix();
  }
  if (snap) {
    VIEW.fpPos.set(...p.pos);
    VIEW.fpLook.set(...p.look);
    const d = new THREE.Vector3().subVectors(VIEW.fpLook, VIEW.fpPos);
    VIEW.fpYaw = Math.atan2(d.x, d.z);
    VIEW.fpPitch = Math.asin(clamp(d.y / d.length(), -1, 1));
  }
  updateRoomsUI();
}
let giftFocusKey = null;
function setMode(mode, requestedRoom = null) {
  giftFocusKey = null;
  VIEW.mode = mode;
  if (mode !== 'overview') VIEW.follow = false;
  document.querySelectorAll('#cams button').forEach((b) => b.classList.toggle('active', b.dataset.cam === mode));
  const fp = mode === 'first';
  if(camera.view?.enabled)camera.clearViewOffset();
  if(!SHOT && !gardenController?.isOpen){
    const activeRoom=requestedRoom||state?.her?.room||VIEW.fpRoom;
    camera.fov=mode==='eyes'?57:fp && (['bakery','bakery_path','deli','deli_path'].includes(activeRoom))?57:40;
    camera.updateProjectionMatrix();
  }
  $('rooms').classList.toggle('show', fp);
  world.setCeilingVisible(mode !== 'overview');
  world.setLabelsVisible(mode === 'overview');
  applyRoofPref(false);
  if (fp) setFP(requestedRoom || state?.her?.room || VIEW.fpRoom);
  if (mode === 'eyes') {
    $('bubble').classList.remove('show');
    if(state?.her)eyesCamera(state.her,sceneTime());
    applyCharVisibility();
    world.updateCutaway(camera.position,camLook,false);
  }
}
function resetView({ announce = false } = {}) {
  if (gardenController?.isOpen) {
    gardenController.setOpen(false);
    if (announce) toast('已回到初始视角');
    return;
  }
  clearOpenViewKeys();
  VIEW.follow = false;
  setMode('overview');
  camera.clearViewOffset();
  if (!SHOT) {
    camera.fov = INITIAL_VIEW.fov;
    camera.updateProjectionMatrix();
  }
  VIEW.az = INITIAL_VIEW.az;
  VIEW.elev = INITIAL_VIEW.elev;
  VIEW.radius = INITIAL_VIEW.radius;
  VIEW.target.set(...INITIAL_VIEW.target);
  if (announce) toast('已回到初始视角');
}
// 切到 3D 时给一个「在她正面偏侧」的半身机位：静态模型坐在沙发上也不会被靠背挡住。
function focusCharacter() {
  const her = state?.her;
  if (!her) return;
  giftFocusKey = null;
  const facing = (Number(her.facing) || 0) * Math.PI / 180;
  VIEW.follow = true;
  VIEW.mode = 'overview';
  document.querySelectorAll('#cams button').forEach((b) => b.classList.toggle('active', b.dataset.cam === 'overview'));
  world.setCeilingVisible(false);
  world.setLabelsVisible(true);
  applyRoofPref(false);
  $('rooms').classList.remove('show');
  VIEW.target.set(her.pos[0], (her.elev || 0) + 0.8, her.pos[1]);
  VIEW.az = Math.PI - facing + 0.42;
  VIEW.elev = 0.6;
  VIEW.radius = 5.0;
}

let sceneAnchor=0;
function sceneTime(t=performance.now()){
  return SHOT ? state?.now : t+sceneAnchor;
}
function eyesCamera(her,epoch){
  const e=eyeFrame(her,state?.life,epoch,camera.aspect);
  if(camera.view?.enabled)camera.clearViewOffset();
  if(camera.fov!==e.fov){camera.fov=e.fov;camera.updateProjectionMatrix();}
  camPos.fromArray(e.pos);camLook.fromArray(e.look);
  desiredPos.copy(camPos);desiredLook.copy(camLook);
  camera.position.copy(camPos);
  camera.lookAt(camLook);
}
function updateCamera(dt, display = state?.her, epoch=sceneTime()) {
  if (VIEW.mode === 'overview' || VIEW.shot) {
    if (VIEW.follow && !VIEW.shot && display) {
      const h = display;
      const dp = lastDisplayPos || h.pos;
      VIEW.target.lerp(new THREE.Vector3(dp[0], (h.elev || 0) + 0.8, dp[1]), Math.min(1, dt * 3.2));
    }
    const az = VIEW.shot ? -0.58 : VIEW.az;
    const elev = VIEW.shot ? 1.0 : VIEW.elev;
    const r = VIEW.shot ? 18.8 : VIEW.radius;
    const cy = Math.sin(elev) * r;
    const horiz = Math.cos(elev) * r;
    desiredPos.set(
      VIEW.target.x + Math.sin(az) * horiz,
      VIEW.target.y + cy,
      VIEW.target.z + Math.cos(az) * horiz
    );
    desiredLook.copy(VIEW.target);
  } else if (VIEW.mode === 'first') {
    desiredPos.copy(VIEW.fpPos);
    const dir = new THREE.Vector3(
      Math.sin(VIEW.fpYaw) * Math.cos(VIEW.fpPitch),
      Math.sin(VIEW.fpPitch),
      Math.cos(VIEW.fpYaw) * Math.cos(VIEW.fpPitch)
    );
    desiredLook.copy(VIEW.fpPos).add(dir.multiplyScalar(5));
  } else {
    if(display)return eyesCamera(display,epoch);
  }
  const k = 1 - Math.pow(0.0008, Math.min(dt, 0.06));
  camPos.lerp(desiredPos, k);
  camLook.lerp(desiredLook, k);
  camera.position.copy(camPos);
  camera.lookAt(camLook);
}

// 初始化相机位置，避免第一帧从原点飞过来
(() => {
  const cy = Math.sin(VIEW.elev) * VIEW.radius;
  const horiz = Math.cos(VIEW.elev) * VIEW.radius;
  camPos.set(VIEW.target.x + Math.sin(VIEW.az) * horiz, VIEW.target.y + cy, VIEW.target.z + Math.cos(VIEW.az) * horiz);
  camera.position.copy(camPos);
  camera.lookAt(camLook);
})();

// ── 输入 ──────────────────────────────────────────────────────────────────
let dragging = false;
let charPress = null;
let charPressTimer = 0;
let charDrag = null;
let placeHold = null;
let last = { x: 0, y: 0 };
let moved = 0;

// 开放视角：用移动键改变观察位置/方向，不依赖右键拖拽。
const openViewKeys = new Set();
let openViewBoost = false;
const OPEN_VIEW_CODES = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);
function openViewTypingTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable === true;
}
function updateOpenView(dt) {
  if (!cameraUsesKeyboard() || SHOT || VIEW.mode !== 'overview') return;
  const boost = openViewBoost ? 2.1 : 1;
  const pan = Math.min(0.12, Math.max(0, dt)) * 3.6 * boost;
  const turn = Math.min(0.12, Math.max(0, dt)) * 1.35 * boost;
  const tilt = Math.min(0.12, Math.max(0, dt)) * 0.85 * boost;
  const rightX = Math.cos(VIEW.az);
  const rightZ = -Math.sin(VIEW.az);
  const forwardX = -Math.sin(VIEW.az);
  const forwardZ = -Math.cos(VIEW.az);
  if (openViewKeys.has('KeyW')) { VIEW.target.x += forwardX * pan; VIEW.target.z += forwardZ * pan; }
  if (openViewKeys.has('KeyS')) { VIEW.target.x -= forwardX * pan; VIEW.target.z -= forwardZ * pan; }
  if (openViewKeys.has('KeyD')) { VIEW.target.x += rightX * pan; VIEW.target.z += rightZ * pan; }
  if (openViewKeys.has('KeyA')) { VIEW.target.x -= rightX * pan; VIEW.target.z -= rightZ * pan; }
  if (openViewKeys.has('ArrowLeft')) VIEW.az += turn;
  if (openViewKeys.has('ArrowRight')) VIEW.az -= turn;
  if (openViewKeys.has('ArrowUp')) VIEW.elev = clamp(VIEW.elev + tilt, 0.06, 1.45);
  if (openViewKeys.has('ArrowDown')) VIEW.elev = clamp(VIEW.elev - tilt, 0.06, 1.45);
  VIEW.target.x = clamp(VIEW.target.x, -4, 25);
  VIEW.target.z = clamp(VIEW.target.z, -9.5, 11);
  VIEW.target.y = clamp(VIEW.target.y, 0.15, 2.6);
}
function clearOpenViewKeys() {
  openViewKeys.clear();
  openViewBoost = false;
}
window.addEventListener('keydown', (e) => {
  if (!cameraUsesKeyboard() || SHOT) return;
  if (e.key === 'Shift') { openViewBoost = true; return; }
  if (!OPEN_VIEW_CODES.has(e.code)) return;
  if (openViewTypingTarget(e.target) || openViewTypingTarget(document.activeElement)) return;
  e.preventDefault();
  openViewKeys.add(e.code);
});
window.addEventListener('keyup', (e) => {
  if (e.key === 'Shift') { openViewBoost = false; return; }
  openViewKeys.delete(e.code);
});
window.addEventListener('blur', clearOpenViewKeys);
document.addEventListener('visibilitychange', () => { if (document.hidden) clearOpenViewKeys(); });

function clearCharPress() {
  if (charPressTimer) {
    clearTimeout(charPressTimer);
    charPressTimer = 0;
  }
  charPress = null;
}

function legalDragPoint(p) {
  return safePoint(p,state?.layout?.rooms || []) || charDrag?.pos || lastDisplayPos || state.her.pos;
}

let pickupReceipt=null;
function beginCharDrag() {
  if (!charPress || !dragging || SHOT || needsUnlock(setRoomChatOpen)) return;
  const e = { clientX: charPress.lastX, clientY: charPress.lastY };
  const base = (lastDisplayPos || state?.her?.pos || [6.3, 5.1]).slice();
  const fp = floorPointAt(e) || base;
  charDrag = {
    active: true,
    pos: base.slice(),
    offset: [base[0] - fp[0], base[1] - fp[1]]
  };
  clearCharPress();
  dragging = false;
  canvas.classList.remove('dragging');
  canvas.classList.add('grabbing');
  if (charMode === 'webm') {
    try { actor.setClip('react_scare'); } catch { /* 忽略 */ }
  }
  showClickMarker(base);
  pickupReceipt=act('pickup');
  playPickup();
  toast('按住拖动她，松手放下');
}

function updateCharDrag(e) {
  if (!charDrag?.active) return;
  const fp = floorPointAt(e);
  if (!fp) return;
  charDrag.pos = legalDragPoint([fp[0] + charDrag.offset[0], fp[1] + charDrag.offset[1]]);
  showClickMarker(charDrag.pos);
}

function finishCharDrag(e) {
  if (!charDrag?.active) return;
  if (e) updateCharDrag(e);
  const p = charDrag.pos.slice();
  charDrag = null;
  canvas.classList.remove('grabbing');
  placeHold = { pos: p, until: performance.now() + 1800 };
  lastDisplayPos = p.slice();
  showClickMarker(p);
  playDrop();
  bounceCharacter();
  const receipt=pickupReceipt;pickupReceipt=null;
  Promise.resolve(receipt).then(ok=>{if(ok)act('place',{pos:p,free:true});});
}

function cancelCharDrag() {
  if(charDrag?.active && pickupReceipt){const receipt=pickupReceipt;pickupReceipt=null;const p=state.her.pos.slice();Promise.resolve(receipt).then(ok=>{if(ok)act('place',{pos:p,free:true});});}
  charDrag = null;
  clearCharPress();
  canvas.classList.remove('grabbing');
  try { syncCharacter(); } catch { /* 恢复当前片段 */ }
}

canvas.addEventListener('pointerdown', (e) => {
  if (SHOT || charDrag?.active) return;
  if (e.button !== 0) return;
  if (soundOn) unlockAudio();
  dragging = true;
  moved = 0;
  last = { x: e.clientX, y: e.clientY };
  canvas.classList.add('dragging');
  try { canvas.setPointerCapture?.(e.pointerId); } catch { /* 合成事件/无活动指针 */ }
  // 点在角色身上：先挂 330ms 长按；移动超过阈值就作废，交给相机拖拽。
  if (charHit(e) && !state?.her?.asleep) {
    clearCharPress();
    charPress = { startX: e.clientX, startY: e.clientY, lastX: e.clientX, lastY: e.clientY };
    charPressTimer = setTimeout(() => {
      charPressTimer = 0;
      beginCharDrag();
    }, 330);
  }
});
canvas.addEventListener('pointermove', (e) => {
  if (charDrag?.active) { updateCharDrag(e); return; }
  if (!dragging) return;
  const dx = e.clientX - last.x;
  const dy = e.clientY - last.y;
  last = { x: e.clientX, y: e.clientY };
  moved += Math.abs(dx) + Math.abs(dy);
  if (charPress) {
    charPress.lastX = e.clientX;
    charPress.lastY = e.clientY;
    if (Math.hypot(e.clientX - charPress.startX, e.clientY - charPress.startY) > 8) clearCharPress();
  }
  if (!isTouch && !cameraUsesMouse()) return;
  if (VIEW.mode === 'overview') {
    VIEW.az -= dx * 0.0045;
    VIEW.elev = clamp(VIEW.elev + dy * 0.0035, 0.08, 1.35);
  } else if (VIEW.mode === 'first') {
    VIEW.fpYaw -= dx * 0.004;
    VIEW.fpPitch = clamp(VIEW.fpPitch - dy * 0.003, -0.7, 0.55);
  }
});
canvas.addEventListener('pointerup', (e) => {
  if (charDrag?.active) { finishCharDrag(e); return; }
  const wasDragging = dragging;
  dragging = false;
  clearCharPress();
  canvas.classList.remove('dragging');
  if (!wasDragging || SHOT) return;
  if (moved < 5) onClick(e);
});
canvas.addEventListener('pointercancel', () => {
  dragging = false;
  clearCharPress();
  if (charDrag) cancelCharDrag();
  canvas.classList.remove('dragging', 'grabbing');
});
canvas.addEventListener('lostpointercapture', () => {
  if (charDrag) cancelCharDrag();
  clearCharPress();
  dragging = false;
  canvas.classList.remove('dragging', 'grabbing');
});
canvas.addEventListener('wheel', (e) => {
  if (SHOT) return;
  e.preventDefault();
  if (VIEW.mode === 'overview') {
    const wheelStep = VIEW.radius < 2.5 ? 0.0025 : 0.012;
    VIEW.radius = clamp(VIEW.radius + e.deltaY * wheelStep, 0.42, gardenController?.isOpen ? 48 : 36);
  }
}, { passive: false });
canvas.addEventListener('dblclick', () => { if (!SHOT) { if (gardenController?.isOpen) focusGarden(); else resetView(); } });

const raycaster = new THREE.Raycaster();
const ndc = new THREE.Vector2();
function hotspotAt(e) {
  ndc.x = (e.clientX / innerWidth) * 2 - 1;
  ndc.y = -(e.clientY / innerHeight) * 2 + 1;
  raycaster.setFromCamera(ndc, camera);
  const hits = raycaster.intersectObjects(world.hotspots, false);
  return hits[0]?.object?.userData?.hotspot || null;
}
function charHit(e) {
  if (!state?.her) return false;
  const dp = lastDisplayPos || state.her.pos;
  const p = new THREE.Vector3(dp[0], (state.her.elev || 0) + 0.85, dp[1]);
  p.project(camera);
  if (p.z > 1) return false;
  const x = (p.x * 0.5 + 0.5) * innerWidth;
  const y = (-p.y * 0.5 + 0.5) * innerHeight;
  return Math.hypot(x - e.clientX, y - e.clientY) < (isTouch ? 80 : 58);
}
function onClick(e) {
  if (gardenController?.handlePointer(e)) return;
  if (VIEW.mode === 'eyes') return;
  // 点角色优先于点击移动：轻点永远是 Q 弹 + 摸头，不会误触地板。
  if (charHit(e)) {
    playClick();
    bounceCharacter();
    act('pet');
    return;
  }
  if (gardenController?.isOpen) {
    if (!clickMoveOn) return;
    const p = safePoint(floorPointAt(e),state?.layout?.rooms || []);
    if (!p) { toast('点菜园地面，别点房子或围栏'); return; }
    showClickMarker(p);
    playTap();
    act('go', { pos: p });
    return;
  }
  if (clickMoveOn) {
    $('info').classList.add('hide');
    const p = safePoint(floorPointAt(e),state?.layout?.rooms || []);
    if (!p) { toast('点地面，别点墙或家具'); return; }
    showClickMarker(p);
    playTap();
    act('go', { pos: p });
    return;
  }
  const hs = hotspotAt(e);
  if (hs) { showInfo(hs); return; }
  $('info').classList.add('hide');
}

// ── 数据 / 表现 ───────────────────────────────────────────────────────────
let state = null;
let roomView = null;
let petActionOverride = null;
let requestInFlight = false;
let lastActivity = '';
let bubbleUntil = 0;
let lastSleep = false;
let sleepPhase = 'none';
let lastOnceKey = '';
let lastOnceAt = 0;
let opinionUntil = 0;
let opinionClip = '';
let opinionTimer = 0;
let tvOverlayMode = 'off';
let tvQuoteTimer = 0;
let pendingAction = '';
let bubbleOn = localStorage.getItem('home-bubble') !== '0';
if (params.get('bubble') === '0') bubbleOn = false;
let clickMoveOn = localStorage.getItem('home-click-move') === '1';
const CAMERA_MODES = new Set(['open', 'left', 'both']);
const CAMERA_MODE_SAVED = (() => {
  const saved = localStorage.getItem('home-camera-mode');
  if (CAMERA_MODES.has(saved)) return saved;
  // 兼容旧版“开放视角开/关”：开=只用键盘，关=原来的左键视角。
  return localStorage.getItem('home-free-cam') === '1' ? 'open' : 'left';
})();
let cameraMode = CAMERA_MODE_SAVED;
function cameraUsesKeyboard() { return cameraMode === 'open' || cameraMode === 'both'; }
function cameraUsesMouse() { return cameraMode === 'left' || cameraMode === 'both'; }
if (params.get('clickmove') === '1') clickMoveOn = true;
if (params.get('clickmove') === '0') clickMoveOn = false;
let soundOn = localStorage.getItem('home-sound') !== '0';
if (params.get('sound') === '0') soundOn = false;
let spriteView = localStorage.getItem('home-sprite-view') === 'free' ? 'free' : 'front';
if (params.get('view') === 'free') spriteView = 'free';
if (params.get('view') === 'front') spriteView = 'front';
const ROOF_MODES = new Set(['opaque', 'translucent']);
let roofMode = (() => {
  const saved = localStorage.getItem('home-roof-mode');
  return ROOF_MODES.has(saved) ? saved : 'opaque';
})();
let roofHidden = localStorage.getItem('home-roof-hidden') === '1';
let lastBackView = null;
let lastViewZone = null;
let audioCtx = null;
const clickSfx = new Audio('assets/sound/click-duck.wav');
clickSfx.preload = 'auto';
clickSfx.volume = 0.38;

function unlockAudio() {
  if (!soundOn) return;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    if (!audioCtx) audioCtx = new AC();
    if (audioCtx.state === 'suspended') {
      audioCtx.resume().then(() => {
        if (!SHOT && state?.life?.snowGlobe?.playing) christmasAudio.syncState(state.life.snowGlobe);
      }).catch(() => {});
    }
  } catch { /* 浏览器禁用音频 */ }
}

const christmasAudio = createChristmasAudio({
  getAudioCtx: () => audioCtx,
  isSoundOn: () => soundOn && !SHOT,
  onEnded: () => { syncChristmasUI(); }
});
document.addEventListener('pointerdown', () => {
  if (soundOn && !SHOT && (!audioCtx || audioCtx.state === 'suspended')) unlockAudio();
}, { passive: true });

function playClick() {
  if (!soundOn) return;
  try {
    const a = new Audio(clickSfx.src);
    a.volume = clickSfx.volume;
    a.play().catch(() => {});
  } catch { /* 忽略 */ }
}

function playTone({ from = 440, to = from, dur = 0.12, vol = 0.07, type = 'sine' } = {}) {
  if (!soundOn) return;
  unlockAudio();
  if (!audioCtx) return;
  try {
    const t = audioCtx.currentTime;
    const o = audioCtx.createOscillator();
    const g = audioCtx.createGain();
    o.type = type;
    o.frequency.setValueAtTime(from, t);
    if (to !== from) o.frequency.exponentialRampToValueAtTime(Math.max(1, to), t + dur);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(vol, t + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g).connect(audioCtx.destination);
    o.start(t);
    o.stop(t + dur + 0.03);
  } catch { /* 忽略 */ }
}

function playPickup() { playTone({ from: 430, to: 690, dur: 0.10, vol: 0.055, type: 'sine' }); }
function playDrop() { playTone({ from: 190, to: 105, dur: 0.16, vol: 0.085, type: 'triangle' }); }
function playTap() { playTone({ from: 520, to: 610, dur: 0.065, vol: 0.032, type: 'sine' }); }
let walkPredict = null;
let lastDisplayPos = null;

function fmtAgo(min) {
  if (min < 1) return '刚刚';
  if (min < 60) return `${min} 分钟前`;
  return `${Math.floor(min / 60)} 小时前`;
}

function applyBubblePref() {
  const chip = $('bubbleChip');
  if (!chip) return;
  chip.classList.toggle('active', bubbleOn);
  chip.setAttribute('aria-pressed', String(bubbleOn));
  const st = $('bubbleState');
  if (st) st.textContent = bubbleOn ? '开' : '关';
  if (!bubbleOn) $('bubble').classList.remove('show');
}

function applyClickMovePref(announce = false) {
  const chip = $('clickMoveChip');
  if (chip) {
    chip.classList.toggle('active', clickMoveOn);
    chip.setAttribute('aria-pressed', String(clickMoveOn));
    const st = $('clickMoveState');
    if (st) st.textContent = clickMoveOn ? '开' : '关';
  }
  canvas.classList.toggle('picking', clickMoveOn);
  if (announce) toast(clickMoveOn ? '点击地面，让她走过去' : '点击移动已关闭');
}

function applySoundPref() {
  const chip = $('soundChip');
  if (chip) {
    chip.classList.toggle('active', soundOn);
    chip.setAttribute('aria-pressed', String(soundOn));
    const st = $('soundState');
    if (st) st.textContent = soundOn ? '开' : '关';
  }
  if (!soundOn) {
    try { clickSfx.pause(); } catch { /* 忽略 */ }
    christmasAudio.stop();
  }
}

function applySpriteViewPref() {
  const chip = $('viewChip');
  if (!chip) return;
  chip.style.display = charMode === 'webm' ? '' : 'none';
  chip.classList.toggle('active', spriteView === 'free');
  chip.setAttribute('aria-pressed', String(spriteView === 'free'));
  const st = $('viewState');
  if (st) st.textContent = spriteView === 'free' ? '自由' : '正面';
}

function applyRoofPref(announce = false) {
  const isTranslucent = roofMode === 'translucent';
  if(VIEW.mode==='eyes'){
    world.setRoofMode?.('opaque');
    world.setRoofVisible?.(true);
    return;
  }
  if (SHOT) {
    const outInYard = state?.her?.room === 'garden' || state?.her?.room === 'yard' || ['bakery_path','deli_path'].includes(state?.her?.room) || INITIAL_ROOM === 'garden';
    const insideBakery = state?.her?.room === 'bakery';
    world.setRoofMode?.('opaque');
    world.setRoofVisible?.(VIEW.mode === 'overview' && outInYard);
    if (insideBakery) world.setShopRoofVisible?.(false);
    return;
  }
  world.setRoofMode?.(roofMode);
  if (VIEW.mode === 'overview') {
    world.setRoofVisible?.(!roofHidden);
  } else {
    // 第一人称/她的视角下保留外部坡屋顶外观（走进室内由天花板自然封顶），不露出裸白顶板
    world.setRoofVisible?.(true);
  }

  const btn = $('btnRoofOpacity');
  if (btn) {
    btn.classList.toggle('primary', !roofHidden && !isTranslucent);
    btn.setAttribute('aria-pressed', String(isTranslucent));
    btn.textContent = isTranslucent ? '🔍 透视 (30%)' : '🏠 完整 (100%)';
  }
  const hideBtn = $('btnRoofHide');
  if (hideBtn) {
    hideBtn.classList.toggle('primary', roofHidden);
    hideBtn.setAttribute('aria-pressed', String(roofHidden));
    hideBtn.textContent = roofHidden ? '盖回屋顶' : '掀开屋顶';
  }
  const note = $('roofState');
  if (note) {
    if (roofHidden) {
      note.textContent = '已临时掀开屋顶；点「盖回屋顶」或左侧按钮恢复';
    } else if (isTranslucent) {
      note.textContent = `透视状态（30%）：保留木梁轮廓，可清晰看透屋内的${petName()}`;
    } else {
      note.textContent = '完整坡屋顶外观（100%），点左侧切为 30% 透视';
    }
  }
  if (announce) {
    if (roofHidden) toast('已掀开屋顶');
    else toast(isTranslucent ? '屋顶已切为透视状态（30%）' : '屋顶已切为完整显示（100%）');
  }
}

function toggleRoofOpacity() {
  if (roofHidden) {
    roofHidden = false;
    localStorage.setItem('home-roof-hidden', '0');
  } else {
    roofMode = roofMode === 'opaque' ? 'translucent' : 'opaque';
    localStorage.setItem('home-roof-mode', roofMode);
  }
  playClick();
  applyRoofPref(true);
}

function toggleRoofHidden() {
  roofHidden = !roofHidden;
  localStorage.setItem('home-roof-hidden', roofHidden ? '1' : '0');
  playClick();
  applyRoofPref(true);
}

$('btnRoofOpacity')?.addEventListener('click', toggleRoofOpacity);
$('btnRoofHide')?.addEventListener('click', toggleRoofHidden);

function applyCameraModePref() {
  const chip = $('camModeChip');
  if (!chip) return;
  chip.querySelectorAll('button[data-cam-mode]').forEach((button) => {
    const active = button.dataset.camMode === cameraMode;
    button.classList.toggle('on', active);
    button.setAttribute('aria-pressed', String(active));
  });
  chip.classList.toggle('active', cameraMode !== 'left');
  canvas.classList.toggle('free-cam', cameraUsesKeyboard());
  if (!cameraUsesKeyboard()) clearOpenViewKeys();
  if (cameraUsesKeyboard()) {
    VIEW.follow = false;
    if (VIEW.mode !== 'overview') setMode('overview');
  }
}
function setCameraMode(next) {
  if (!CAMERA_MODES.has(next)) return;
  cameraMode = next;
  localStorage.setItem('home-camera-mode', cameraMode);
  localStorage.removeItem('home-free-cam');
  applyCameraModePref();
  const text = {
    open: '开放视角：WASD 移动，方向键转动视角，Shift 加速',
    left: '左键视角：按住鼠标左键拖动镜头',
    both: '组合视角：键盘和鼠标左键都能移动视角'
  }[cameraMode];
  toast(text);
}

function showClickMarker(pos) {
  clickMarker.position.set(pos[0],floorLevel(...pos)+.13,pos[1]);
  clickMarker.visible = true;
  clickMarker.material.opacity = 0.95;
  clickMarker.scale.setScalar(1);
  clickMarkerUntil = performance.now() + 1300;
}

function floorPointAt(e) {
  ndc.x = (e.clientX / innerWidth) * 2 - 1;
  ndc.y = -(e.clientY / innerHeight) * 2 + 1;
  raycaster.setFromCamera(ndc, camera);
  // 只对地面平面做投影：墙/家具不参与拾取，点到桌面也落到桌脚所在的地面。
  // 预览与服务端都用 safePoint 避让家具和墙体。
  const hit = raycaster.intersectObject(pickFloor, false)[0];
  // Cast onto the actual slope of the glass stairs and onto the lower floor.
  // Reject the far intersection when the ray first reaches a main-floor surface.
  const ray=raycaster.ray;
  const low=ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0,1,0),-deckY),new THREE.Vector3());
  const slope=-deckY/(12.82-9);
  const step=ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0,1,slope),-9*slope),new THREE.Vector3());
  if(camera.position.y<-.5||!hit||hit.point.z>=9){
    if(step && step.x>=3.1 && step.x<=4.14 && step.z>=9 && step.z<=12.82)return [step.x,step.z];
    if(low && low.x>=3.1 && low.x<4.14 && low.z>=12.82 && low.z<=13.65)return [low.x,low.z];
    if(low && low.x>=4.14&&low.x<=12.55&&low.z>=9.15&&low.z<=14.55)return [low.x,low.z];
    return null;
  }
  if(hit){
    let p=hit.point;
    for(let i=0;i<3;i++){
      const y=floorLevel(p.x,p.z);
      if(y<-.45)break;
      const q=ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0,1,0),-y),new THREE.Vector3());
      if(!q)break;
      p=q;
    }
    return [Math.round(p.x*1000)/1000,Math.round(p.z*1000)/1000];
  }
  return null;
}

function applyState(next) {
  if (!next) return;
  if(state?.unlocked && next?.unlocked && next.revision < state.revision)return;
  if(state?.unlocked && next.unlocked && next.revision===state.revision && next.now<state.now)return;
  state = next;
  // Room and app normally share the Windows clock. Synthetic/sample or remote clocks
  // use a snapshot anchor. A wall clock adjustment is corrected by the next poll.
  sceneAnchor=Math.abs(next.now-Date.now())<2000 ? Date.now()-performance.now() : next.now-performance.now();
  if(!SHOT && next.unlocked && next.watch)watchRoom();
  world.yue.set(next);
  reflectAccess(next.unlocked);
  if(!SHOT && next.life){
    const t=next.life, water={empty:'水壶是空的',boiling:`烧水中（${t.remaining||0}s）`,boiled:'水已烧开'}[t.kettle]||'水壶是空的';
    if(t.botName) syncPetNameUI(t.botName);
    const _pet=petName(), _owner=t.ownerName||'主人';
    const _petCup=t.cupOwner?t.cupOwner==='pet':(Boolean(t.cup)&&t.cup!==_owner&&t.cup!=='主人');
    const drinkText=t.cup?(_petCup?(t.drinking?`${_pet}正捧着喝${t.drinkLabel||'热饮'}`:`${_pet}双手捧着${t.drinkLabel||'热饮'}`):`${_owner}端着${t.drinkLabel||'热饮'}`):'空杯';
    if($('teaState')) $('teaState').textContent=`${water} · ${drinkText}`;
    if($('windowState')) $('windowState').textContent='鲸鱼灯'+(t.whaleLamp?'亮':'灭');
    applyOutfit(t.outfit || 'default');
    syncDrinkAndSnackUI(t);
    syncBakeryUI(t);
    syncDeli(t);
    syncWardrobeUI(t);
    syncChristmasUI(t);
    christmasAudio.syncState(t.snowGlobe);
    if(t.clip && t.clip.at!==lastSharedClip){lastSharedClip=t.clip.at; showPetAction(t.clip.clip,t.clip.label);}
  } else if (next.life) {
    applyOutfit(next.life.outfit || 'default');
  }
  roomView = next.room || roomView;
  if (next.her) {
    world.updateEnvironment({
      hour: next.hour, lamp: next.env?.lamp !== false, asleep: next.her.asleep, kind: next.her.kind
    });
    world.setClock?.(next.hour || 0, 0);
    if (next.her.walking && Array.isArray(next.her.route) && next.her.route.length > 1) {
      walkPredict = {
        points: next.her.route,
        start: next.her.routeStart ? next.her.route[0] : next.her.pos.slice(),
        at: (next.her.routeStart || next.now)-sceneAnchor,
        speed: Math.max(0.5, Number(next.her.speed) || 1.05)
      };
    } else {
      walkPredict = null;
    }
    lastDisplayPos = next.her.pos.slice();
  }
  if (placeHold && next.her) {
    const hp = next.her.pos;
    if (next.her.spot === 'free' && Math.hypot(hp[0] - placeHold.pos[0], hp[1] - placeHold.pos[1]) < 0.2) {
      placeHold = null;
    }
  }
  renderHUD();
  if (!SHOT) applyRoofPref(false);
  if (!charDrag?.active) syncCharacter();
  if (SHOT) return;
  const bubbleText = state.her?.activity || '';
  if (bubbleOn && bubbleText && (bubbleText !== lastActivity || Date.now() < bubbleUntil)) {
    lastActivity = bubbleText;
    bubbleUntil = Date.now() + 4800;
  }
}

function renderHUD() {
  if (!state?.her) return;
  const her = state.her;
  const body = state.body || state.mood || {};
  $('roomName').textContent = her.roomName || '';
  $('clock').textContent = state.clock || '--:--';
  const actLine = [her.activity, state.life?.external].filter(Boolean).join(' · ') || '在发呆';
  $('spotLabel').textContent = her.spotLabel || '';
  $('activityText').textContent = actLine;
  $('barEnergy').style.width = `${Math.round((body.energy ?? 0) * 100)}%`;
  $('barHunger').style.width = `${Math.round((body.hunger ?? 0) * 100)}%`;
  $('barThirst').style.width = `${Math.round((body.thirst ?? 0) * 100)}%`;
  $('barPain').style.width = `${Math.round((body.pain ?? 0) * 100)}%`;
  $('wordEnergy').textContent = body.words?.energy || '';
  $('wordHunger').textContent = body.words?.hunger || '';
  $('wordThirst').textContent = body.words?.thirst || '';
  $('wordPain').textContent = body.words?.pain || '';

  const emo = state.emotion;
  const emoChip = $('emotionChip');
  if (emo && Number.isFinite(emo.mood)) {
    emoChip.textContent = `心情 · ${emo.label || ''}`;
    emoChip.title = '来自 dsh-feiyu-mood 的只读心情';
    emoChip.classList.toggle('low', emo.mood < 40);
    emoChip.classList.toggle('high', emo.mood >= 70);
  } else {
    emoChip.textContent = '';
    emoChip.title = '';
  }
  $('qqText').textContent = !state.unlocked ? '解锁房间' : her.asleep ? '睡着了' : (state.env?.unread > 0 ? 'QQ 有人找' : '在家');
  $('qqChip').classList.toggle('active', !!state.env?.unread);

  $('sleep').textContent = her.asleep ? '叫她起来' : '哄她睡';
  $('lamp').textContent = state.env?.lamp ? '关灯' : '开灯';

  const aff = roomView?.affection;
  if (aff !== undefined && aff !== null) {
    $('affection').textContent = String(aff);
    $('affStage').textContent = roomView.stage || '';
  }

  const events = (state.events || []).slice(-5).reverse();
  $('events').innerHTML = events.length
    ? events.map((e) => `<li><span>${fmtAgo(e.ago)}</span><b>${escapeHtml(e.text)}</b></li>`).join('')
    : '<li class="empty">她刚回到家，还没发生什么。</li>';

  // 记忆板只读：优先用 QQ 会话里已有的 activeTopic（旧小屋同源），再补小屋留言。
  // 不写回任何记忆文件，也不在这里新建第二套记忆。
  const memTopics = Array.isArray(state.memory?.topics) ? state.memory.topics : [];
  const memLines = [
    ...memTopics.slice(-3).map((t) => String(t.text || '')).filter(Boolean),
    ...((roomView?.notes || []).slice(-2).map((n) => n.text))
  ];
  const board = JSON.stringify(memLines); if (world.lastNoteBoard !== board) { world.setMemoryNotes(memLines); world.lastNoteBoard=board; }
  updateRoomsUI();
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function updateRoomsUI() {
  const registered = state?.layout?.rooms || [];
  const boxes = [...registered.filter(r=>!['sea_stairs','observatory'].includes(r.id)), ...lowerRooms.filter(r=>r.id==='observatory')];
  const el = $('rooms');
  if (!el.dataset.built) {
    el.dataset.built = '1';
    el.innerHTML = boxes.map((r) => `<button data-room="${r.id}">${r.name}</button>`).join('');
    el.querySelectorAll('button[data-room]').forEach((b) => {
      b.addEventListener('click', () => {
        if (b.dataset.room === 'garden' && gardenController) { gardenController.setOpen(true); return; }
        setMode('first', b.dataset.room);
      });
    });
  }
  el.querySelectorAll('button').forEach((b) => b.classList.toggle('active', b.dataset.room === VIEW.fpRoom && VIEW.mode === 'first'));
}

function viewDiff(her = state?.her) {
  if (!her) return 0;
  const p = lastDisplayPos || her.pos;
  const toCam = Math.atan2(camera.position.x - p[0], -(camera.position.z - p[1])) * 180 / Math.PI;
  const facing = Number(her.facing) || 0;
  return Math.abs(((facing - toCam + 540) % 360) - 180);
}
function isBackView(her = state?.her) {
  if (charMode !== 'webm' || !state?.her) return false;
  // 「正面」只是待机偏好：站着时看镜头；一旦走路，必须按真实移动方向选背面/侧面，
  // 否则朝远处走时还播正面帧，看起来就是倒着走。
  if (spriteView !== 'free' && !state.her.walking) return false;
  // 进入用 108°，退出用 95°，避免镜头在边界附近抖动时来回切正/背面。
  return viewDiff(her) > (lastBackView ? 95 : 108);
}
/** 侧身跑只用在“镜头看到侧面”的区间；正面/背面不再套用左侧跑。 */
function isSideRun(her = state?.her) {
  if (!her?.walking || charMode !== 'webm') return false;
  if (VIEW.mode === 'first' || VIEW.mode === 'eyes') return false;
  // 背面奔跑已删除：镜头在背后时用侧跑帧，不再切 back_run。
  return viewDiff(her) >= 48;
}

let idleCycleIndex = 0;
let idleCycleAt = 0;

function isSideStand(her = state?.her) {
  if (!her || her.walking || charMode !== 'webm') return false;
  if (spriteView !== 'free') return false;
  if (!actor.hasNativeClip?.('side_idle')) return false;
  const diff = viewDiff(her);
  return diff >= 58 && diff <= (lastBackView ? 95 : 108);
}

function clipFor(her) {
  if (!her) return 'idle';
  if (petActionOverride && !her.asleep && Date.now() < petActionOverride.until) return petActionOverride.clip;
  if (her.asleep) {
    // 兜底：旧状态/异常状态下如果还没到床，绝不播睡眠动画。
    if (her.spot !== 'bed') return her.walking ? 'run_happy' : 'idle';
    return sleepPhase === 'loop' || sleepPhase === 'none' ? 'sleep_loop' : 'sleep_in';
  }
  if (her.walking) {
    // 背面跑 / 侧面跑 / 正面跑分开选，避免拿左侧跑帧去跑右侧方向。
    if (isSideRun(her)) return 'run_hurry';
    return 'run_happy'; // 正面只有 run_happy 是正面帧；walk_fast 是侧跑，不能当前面用
  }
  if (Date.now() < opinionUntil && opinionClip) return opinionClip;

  const k = her.kind || 'idle';
  if(state?.life?.eating && state.life.snackSource==='deli'){
    return actor.hasNativeClip?.('eat_rice')?'eat_rice':'idle';
  }
  if ((state?.life?.eating || state?.life?.drinking) && !her.walking && !her.asleep) return 'eat_snack';
  if (k.startsWith('garden_')) {
    if (k === 'garden_till' || k === 'garden_plant' || k === 'garden_harvest') return 'desk_tap';
    return 'idle_look';
  }
  // 自由视角只在站立/自由落点/行走时用背面/侧面；坐着、吃饭、反应等仍保留正面动作。
  if (her.pose === 'stand' && (her.elev || 0) < 0.2 && (k === 'idle' || k === 'free')) {
    if (isBackView()) return 'back_idle';
    if (isSideStand(her)) return 'side_idle';
  }
  const night = (state?.hour ?? 12) >= 19 || (state?.hour ?? 12) < 7;
  switch (k) {
    case 'eat': return (her.activity || '').includes('小鱼干') || state?.life?.eating ? 'eat_snack' : 'eat_rice';
    case 'drink': return 'eat_snack';
    case 'toilet': return 'mutter';
    case 'bath': return 'brush';
    case 'balcony': return night ? 'mooncake' : 'fan';
    case 'tv': return 'game';
    case 'desk': return 'desk_code';
    case 'phone': return 'desk_mutter';
    case 'nap': return 'nap';
    case 'laundry': return 'mutter';
    case 'sick':
    case 'help': return 'sick';
    case 'react_happy': return 'react_happy';
    case 'react_shy': return 'react_shy';
    case 'react_scare': return 'react_scare';
    case 'idle_look': return 'idle_look';
    case 'wake': return 'stretch';
    case 'play': return 'dance';
    case 'idle':
    default: {
      if (her.pose === 'lie') return 'nap';
      if (her.pose === 'sit') return 'mutter';
      const hour = state?.hour ?? 12;
      if (hour >= 22 || hour < 6) return 'yawn';
      const mood = state?.emotion?.mood;
      if (Number.isFinite(mood) && mood < 40) return 'idle_look';
      const h = [...(her.spot || '')].reduce((n, c) => n + c.charCodeAt(0), 0) + (her.kind || '').length;
      if (Number.isFinite(mood) && mood >= 78 && h % 4 === 0) return 'dance';
      if (actor.outfit !== 'default' && !SHOT) {
        const pool = actor.hasNativeClip?.('turn_look')
          ? ['idle', 'turn_look', 'idle_look', 'idle_hum']
          : ['idle', 'idle_look', 'idle_hum'];
        return pool[(h + idleCycleIndex) % pool.length];
      }
      return h % 7 === 0 ? 'dance' : h % 3 === 0 ? 'idle_hum' : h % 2 === 0 ? 'idle_look' : 'idle';
    }
  }
}

const ONCE = new Set(['react_happy', 'react_shy', 'react_scare', 'stretch', 'curtsy']);
function syncCharacter() {
  const her = state?.her;
  if (!her) return;
  if (her.asleep || her.room === 'garden') petActionOverride = null;
  const wasAsleep = lastSleep;
  lastSleep = her.asleep;

  if (her.asleep && her.spot !== 'bed') {
    // 还没进被窝：按移动/站立处理，不进入 sleep_in/sleep_loop。
    const name = her.walking ? 'run_happy' : 'idle';
    if (actor.current !== name) actor.setClip(name);
    return;
  }
  if (her.asleep && her.spot === 'bed') {
    if (!wasAsleep) {
      sleepPhase = 'in';
      actor.setClip('sleep_in', { once: true, onEnded: () => { if (lastSleep) { sleepPhase = 'loop'; actor.setClip('sleep_loop'); } } });
    } else if (sleepPhase === 'none') {
      sleepPhase = 'loop';
      actor.setClip('sleep_loop');
    }
    if (sleepPhase === 'out') sleepPhase = 'loop';
  } else if (!her.asleep && wasAsleep) {
    sleepPhase = 'out';
    actor.setClip('sleep_out', { once: true, onEnded: () => { sleepPhase = 'none'; actor.setClip(clipFor(state.her), { fade: true }); } });
  } else if (!her.asleep && sleepPhase !== 'none' && !her.walking) {
    sleepPhase = 'none';
  }

  if (her.asleep || sleepPhase === 'in' || sleepPhase === 'out') return;

  let name = clipFor(her);
  const once = ONCE.has(name);
  const key = `${name}:${her.activity}:${her.spot}`;
  if (once) {
    if (lastOnceKey === key && Date.now() - lastOnceAt < 9000) name = 'idle';
    else { lastOnceKey = key; lastOnceAt = Date.now(); }
  }
  if (actor.current !== name) {
    actor.setClip(name, { once, onEnded: () => { if (actor.current === name) actor.setClip(clipFor(state?.her), { fade: true }); } });
  }

  const pose = {
    pos: her.pos, elev: her.elev, pose: her.pose, kind: her.kind, walking: her.walking,
    facing: her.facing, asleep: her.asleep, activity: her.activity, runStyle: her.runStyle
  };
  model3d?.setPose(pose);
  if (chibi) chibi.setPose(pose);
}

// ── 动作栏 ────────────────────────────────────────────────────────────────
const PET_ACTION_DURATION = Object.freeze({
  dance: 6200, stretch: 4200, curtsy: 3800, game: 5200, fan: 5200,
  mooncake: 5200, eat_snack: 4800, yawn: 4200, nap: 7000,
  idle_look: 4200, brush: 4600, idle_hum: 4600
});
function showPetAction(clip, label) {
  if (!state?.her) { toast('她还没出来'); return; }
  if (charMode !== 'webm') { toast('动作栏目前只在立绘模式播放；先切到「立绘」'); return; }
  if (state.her.asleep) { toast('她睡着了，先叫醒再让她跳舞'); return; }
  // 走路中也可以跳：先把“当前看到的脚下位置”提交为落点，停住路线再播。
  // 不等待网络返回，动作立即可见；place 返回后会把她的服务端位置对齐。
  const duration = PET_ACTION_DURATION[clip] || 4800;
  const token = `${clip}:${Date.now()}`;
  petActionOverride = { clip, label, until: Date.now() + duration, token };
  try {
    actor.setClip(clip, {
      once: true,
      onEnded: () => {
        if (petActionOverride?.token === token) { petActionOverride = null; syncCharacter(); }
      }
    });
  } catch { petActionOverride = null; toast('这个动作没加载出来'); return; }
  setBubble(label, Math.min(duration, 6000));
  toast(`${petName()}：${label}`);
  setTimeout(() => {
    if (petActionOverride?.token === token) { petActionOverride = null; syncCharacter(); }
  }, duration + 120);
}

// ── 动作 ──────────────────────────────────────────────────────────────────
async function act(action, extra = {}) {
  if (SHOT) return;
  if (needsUnlock(setRoomChatOpen)) {
    if (action === 'lamp') toast('请先用本机口令解锁，再开关室内灯。');
    return;
  }
  if(action==='invite_sea'){invite(setRoomChatOpen,'我邀请你一起在窗边坐着看鱼，你想来吗？');return;}
  if(action==='ask_tea'){invite(setRoomChatOpen,'你想不想烧壶水泡茶，端到窗边坐着喝？');return;}
  if (pendingAction) return;
  pendingAction = action;
  try {
    if (action === 'lamp' && extra.on && state.her?.asleep) {
      toast(`${petName()}睡着了，先叫醒她就能开灯。`);
      return;
    }
    const id = crypto.randomUUID();
    const send = () => fetch(withToken('/api/home/act'), {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ action, ...extra, id, revision: state.revision })
    });
    let res = await send();
    let data = await res.json().catch(() => ({}));
    // A rejected revision has not changed the lamp. Retry the same explicit
    // on/off value once against the latest state instead of toggling it again.
    if (action === 'lamp' && res.status === 400 && data.error === '房间状态已更新，请看一下当前状态再操作。') {
      const latest = await readRoomState();
      applyState(latest);
      if (!state.unlocked) {
        needsUnlock(setRoomChatOpen);
        toast('房间已锁定，请重新解锁。');
        return;
      }
      if (extra.on && state.her?.asleep) {
        toast(`${petName()}睡着了，先叫醒她就能开灯。`);
        return;
      }
      res = await send();
      data = await res.json().catch(() => ({}));
    }
    if (res.status === 401) {
      reflectAccess(false);
      needsUnlock(setRoomChatOpen);
      toast('房间已锁定，请重新解锁。');
      return;
    }
    if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
    if (data.changed === false) { toast(state?.her?.asleep ? '她睡着了，先叫醒她再点' : '这里去不了，换块地面试试'); return; }
    if (data.home) applyState(data.home);
    else await poll();
    if (['buy_dessert', 'shop_buy', 'buy_meal', 'set_shop_price'].includes(action)) {
      gardenController?.refresh(true);
    }
    const reactionText = data.event?.reaction;
    if (reactionText) setBubble(reactionText, 3800);
    const msg = { pet: '她眯起眼睛，尾巴晃了一下', feed: '小鱼干被她叼走了', water: '她捧着杯子小口喝', play: '她被逗笑了', talk: '这句话贴到墙上了', sleep: '灯关了，她钻进被窝', wake: '她揉着眼睛坐起来', lamp: '灯换了状态', command: '她朝那边走过去', go: '她朝你指的地方走过去', place: '她乖乖落在你放下的地方', tree_light: '迷你圣诞树换了灯光', snow_globe: '水晶球飘起了雪花' }[action];
    const lampStatus = state.env?.lamp;
    const confirmed = action === 'lamp'
      ? (extra.on && !lampStatus && state.her?.asleep ? `${petName()}睡着了，先叫醒她就能开灯。`
        : lampStatus ? '室内灯已打开' : '室内灯已关闭')
      : data.message || msg;
    if (confirmed) toast(confirmed);
    setBubble(reactionText || confirmed || '',3600);
    return data;
  } catch (error) {
    toast(`没接上：${error.message}`);
  } finally {
    pendingAction = '';
  }
}

let talkOpen = false;
function openTalk() {
  talkOpen = !talkOpen;
  $('talk').classList.toggle('show', talkOpen);
  if (talkOpen) $('talkInput').focus();
}
async function sendTalk() {
  const text = $('talkInput').value.trim();
  if (!text) return;
  $('talkInput').value = '';
  $('talk').classList.remove('show');
  talkOpen = false;
  await act('talk', { text });
}

function showInfo(hs) {
  $('infoTitle').textContent = hs.title || '房间';
  $('infoKind').textContent = hs.label || '';
  const gift = hs.gift || '';
  if (gift === 'christmas_tree') {
    const mode = state?.life?.christmasTree || 'twinkle';
    const modeLabel = state?.life?.christmasTreeLabel || TREE_MODE_LABELS[mode] || '星光闪烁';
    $('infoSub').textContent = `${hs.sub || `送给${petName()}的客厅迷你圣诞树，挂满温暖彩灯与鲸鱼星顶。`}（当前：${modeLabel}）`;
  } else if (gift === 'snow_globe') {
    const sg = state?.life?.snowGlobe || {};
    const mId = sg.melody && MELODIES[sg.melody] ? sg.melody : pickedMelody;
    const mLabel = sg.melodyLabel || MELODIES[mId]?.label || '平安夜';
    const sgDesc = sg.playing ? `正在飘雪演奏《${mLabel}》` : `安静摆在桌角 · 曲目《${mLabel}》`;
    $('infoSub').textContent = `${hs.sub || `送给${petName()}的圣诞鲸鱼雪花水晶球八音盒。`}（${sgDesc}）`;
  } else {
    $('infoSub').textContent = hs.sub || '';
  }
  $('info').dataset.room = hs.room || '';
  $('info').dataset.spot = hs.spot || '';
  $('info').dataset.gift = gift;
  const swapBtn = $('infoWardrobeSwap');
  if (swapBtn) {
    const isWardrobe = hs.spot === 'wardrobe';
    swapBtn.style.display = isWardrobe ? '' : 'none';
    if (isWardrobe) {
      const targetId = nextOutfitId(currentOutfit);
      swapBtn.dataset.outfit = targetId;
      swapBtn.textContent = targetId === 'default' ? '换回蓝白裙' : `换${OUTFIT_SHORT[targetId] || OUTFIT_LABELS[targetId]}`;
    }
  }
  $('infoOpenDeli').style.display = hs.isDeli ? '' : 'none';
  const bakeryBtn = $('infoOpenBakery');
  if (bakeryBtn) bakeryBtn.style.display = hs.isBakery ? '' : 'none';
  const giftActionBtn = $('infoGiftAction');
  const giftFocusBtn = $('infoGiftFocus');
  if (giftActionBtn && giftFocusBtn) {
    if (gift === 'christmas_tree') {
      const mode = state?.life?.christmasTree || 'twinkle';
      giftActionBtn.style.display = '';
      giftActionBtn.textContent = mode === 'off' ? '点亮星光闪烁' : mode === 'twinkle' ? '切为暖光常亮' : '关掉树灯';
      giftFocusBtn.style.display = '';
      giftFocusBtn.textContent = '凑近看树';
    } else if (gift === 'snow_globe') {
      const sgPlaying = Boolean(state?.life?.snowGlobe?.playing) || christmasAudio.isPlaying();
      giftActionBtn.style.display = '';
      giftActionBtn.textContent = sgPlaying ? '停下八音盒' : '摇雪花·放八音盒';
      giftFocusBtn.style.display = '';
      giftFocusBtn.textContent = '凑近看水晶球';
    } else {
      giftActionBtn.style.display = 'none';
      giftFocusBtn.style.display = 'none';
    }
  }
  $('info').classList.remove('hide');
}
$('infoClose').addEventListener('click', () => $('info').classList.add('hide'));
$('infoGo').addEventListener('click', () => {
  const room = $('info').dataset.room;
  const spot = $('info').dataset.spot;
  $('info').classList.add('hide');
  if (room && spot) act('command', { room, spot });
});
$('infoWardrobeSwap')?.addEventListener('click', () => {
  const targetId = $('infoWardrobeSwap')?.dataset?.outfit || nextOutfitId(currentOutfit);
  $('info').classList.add('hide');
  pickedOutfit = targetId;
  syncWardrobeUI();
  act('change_outfit', { outfit: targetId });
});
$('infoOpenBakery')?.addEventListener('click', () => {
  $('info').classList.add('hide');
  const zone = $('bakeryZone');
  if (zone) {
    zone.open = true;
    zone.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
});
$('infoGiftAction')?.addEventListener('click', () => {
  const gift = $('info').dataset.gift;
  $('info').classList.add('hide');
  if (gift === 'christmas_tree') {
    const cur = state?.life?.christmasTree || 'twinkle';
    const next = cur === 'off' ? 'twinkle' : cur === 'twinkle' ? 'steady' : 'off';
    triggerTreeLight(next);
  } else if (gift === 'snow_globe') {
    const sgPlaying = Boolean(state?.life?.snowGlobe?.playing) || christmasAudio.isPlaying();
    if (sgPlaying) triggerSnowGlobeStop();
    else triggerSnowGlobePlay(pickedMelody);
  }
});
$('infoGiftFocus')?.addEventListener('click', () => {
  const gift = $('info').dataset.gift;
  $('info').classList.add('hide');
  if (gift === 'christmas_tree') focusChristmasTree();
  else if (gift === 'snow_globe') focusSnowGlobe();
});

function toast(text) {
  const el = $('toast');
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove('show'), 2600);
}
function setBubble(text, ms = 4500) {
  if (!bubbleOn || !text || SHOT || VIEW.mode === 'eyes') return;
  const el = $('bubble');
  el.textContent = text;
  el.classList.add('show');
  bubbleUntil = Date.now() + ms;
}

const SNACK_LABELS = Object.freeze({ fish: '小鱼干', chips: '薯片', chocolate: '巧克力', rabbit: '大白兔奶糖', seaweed: '海苔', pudding: '布丁', strawberry_crepe: '草莓千层' });
const SNACK_FEELS = Object.freeze({ seaweed: '脆脆的', pudding: '凉的' });
const SNACK_MAX_FALLBACK = Object.freeze({ fish: 6, chips: 6, chocolate: 6, rabbit: 6, seaweed: 6, pudding: 6, strawberry_crepe: 3 });
let pickedDrink = 'cocoa';
let pickedSnack = 'fish';
function viewDeli(seat=false){
  if(gardenController?.isOpen)gardenController.setOpen(false);
  setMode('first','deli');
  if(seat){
    VIEW.fpPos.set(20.43,1.54,4.164);
    VIEW.fpLook.set(21.74,1.055,5.108);
    const d=VIEW.fpLook.clone().sub(VIEW.fpPos);
    VIEW.fpYaw=Math.atan2(d.x,d.z);
    VIEW.fpPitch=Math.asin(d.y/d.length());
  }
}
const syncDeli=deliPanel({act,inside:()=>viewDeli(),seat:()=>viewDeli(true),focus:()=>{
  if(gardenController?.isOpen)gardenController.setOpen(false);
  setMode('overview');VIEW.follow=false;
  // Keep the camera in front of the house eaves. Fit the shop with the lens, not by retreating through the roof.
  VIEW.target.set(20.64,1.67,3.32);VIEW.az=-1.705;VIEW.elev=.343;
  VIEW.radius=6.42;
  camera.fov=Math.max(57,Math.min(96,2*Math.atan(1.01/camera.aspect)*180/Math.PI));
  camera.updateProjectionMatrix();
}});
let pickedDessert = 'strawberry_cake';
let pickedOutfit = 'fluff_whale';
const DEFAULT_SHOP_ITEMS = boardDefaults;
let lastShopCatalogSig = '';
function focusBakery() {
  if (gardenController?.isOpen) gardenController.setOpen(false);
  setMode('overview');
  VIEW.follow = false;
  VIEW.target.set(17.59,1.52,-3.75);
  VIEW.az=-1.358;
  VIEW.elev=.465;
  VIEW.radius=Math.max(13.85,18.6/camera.aspect);
  const zone = $('bakeryZone');
  if (zone) {
    zone.open = true;
    requestAnimationFrame(()=>zone.scrollIntoView({block:'nearest'}));
  }
}
function syncBakeryUI(life = state?.life) {
  const shop = life?.shop;
  const items = Array.isArray(shop?.items) && shop.items.length ? shop.items : DEFAULT_SHOP_ITEMS;
  const coins = Number.isFinite(Number(shop?.coins)) ? Number(shop.coins) : 0;
  if ($('shopCoinsSummary')) $('shopCoinsSummary').textContent = String(coins);
  if (!items.some((it) => it.id === pickedDessert)) pickedDessert = items[0].id;
  const grid = $('shopChoiceGrid');
  const sig = items.map((it) => `${it.id}:${it.label}:${it.price}:${it.desc}:${it.owned || 0}`).join('|');
  if (grid && sig !== lastShopCatalogSig) {
    lastShopCatalogSig = sig;
    const atlasRows = Math.max(1, Math.ceil(atlasItems.length / 4));
    grid.innerHTML = items.map((it) => {
      const idx=atlasItems.findIndex(d=>d.id===it.id);
      const yPct = atlasRows > 1 ? Math.floor(idx / 4) * 100 / (atlasRows - 1) : 0;
      const art=idx<0?'':`<i aria-hidden="true" style="background-position:${(idx%4)*100/3}% ${yPct}%"></i>`;
      const ownedTag=it.owned>0?` · 盒×${Number(it.owned)}`:'';
      return `<button class="choice-pill" type="button" data-shop-pick="${escapeHtml(it.id)}" title="${escapeHtml(it.desc || '')}">${art}<span>${escapeHtml(it.short||it.label)}<em>${Number(it.price)} 金币${ownedTag}</em></span></button>`;
    }).join('');
    grid.querySelectorAll('[data-shop-pick]').forEach((btn) => {
      btn.addEventListener('click', () => { pickedDessert = btn.dataset.shopPick || items[0].id; syncBakeryUI(); });
    });
  }
  grid?.querySelectorAll('[data-shop-pick]').forEach((b) => {
    const it = items.find((x) => x.id === b.dataset.shopPick);
    b.classList.toggle('active', b.dataset.shopPick === pickedDessert);
    b.setAttribute('aria-pressed',String(b.dataset.shopPick===pickedDessert));
    b.classList.toggle('empty', !!it && coins < it.price);
  });
  const sel = items.find((it) => it.id === pickedDessert) || items[0];
  if ($('shopNote')) $('shopNote').textContent = sel.label+' · '+(sel.desc||sel.feel||'今日现做');
  const canAfford = coins >= sel.price;
  const diff = Math.max(0, sel.price - coins);
  if ($('btnHerBuyDessert')) {
    $('btnHerBuyDessert').textContent = canAfford ? `她去买 · ${sel.price} 金` : `她去买 · 差${diff}金`;
    $('btnHerBuyDessert').title = canAfford ? `让${petName()}沿步道去海风甜品店用菜园金币买${sel.label}` : `她自己买需要 ${sel.price} 金币，还差 ${diff} 金币`;
    $('btnHerBuyDessert').disabled = !canAfford;
  }
  if ($('btnOwnerBuyDessert')) {
    $('btnOwnerBuyDessert').textContent = '我请她吃';
    $('btnOwnerBuyDessert').title = `主人请${petName()}吃${sel.label}，不扣她的菜园金币`;
    $('btnOwnerBuyDessert').disabled = false;
  }
  const eatBtn = $('btnEatDessert');
  if (eatBtn) {
    const owned = Number(sel.owned) || 0;
    eatBtn.style.display = owned > 0 ? '' : 'none';
    eatBtn.textContent = `吃盒里的${sel.short || sel.label} (${owned})`;
  }
  if ($('shopState')) {
    const bagParts = items.filter((it) => (it.owned || 0) > 0).map((it) => `${it.label}×${it.owned}`);
    const bagText = bagParts.length ? ` · 甜品盒：${bagParts.join('、')}` : '';
    const tip = canAfford ? '她自己买扣菜园金币；你请她吃不扣金币' : `她自己买还差 ${diff} 金币（你请她吃不扣金币）`;
    $('shopState').textContent = `菜园金币：${coins}${bagText} · ${tip}`;
  }
}
function syncWardrobeUI(life = state?.life) {
  const rawId = life?.outfit || currentOutfit;
  const activeId = Object.hasOwn(OUTFIT_LABELS, rawId) ? rawId : 'default';
  const activeName = life?.outfitLabel || OUTFIT_LABELS[activeId] || '蓝白女仆裙';
  const pickName = OUTFIT_SHORT[pickedOutfit] || OUTFIT_LABELS[pickedOutfit] || '蓝白裙';
  document.querySelectorAll('[data-outfit-pick]').forEach((b) => {
    const k = b.dataset.outfitPick;
    b.classList.toggle('active', k === pickedOutfit);
    const tag = $(`outfit-tag-${k}`);
    if (tag) tag.textContent = k === activeId ? '穿着中' : (k === 'default' ? '原版' : '衣柜里');
  });
  const same = pickedOutfit === activeId;
  if ($('btnGoChangeOutfit')) {
    $('btnGoChangeOutfit').textContent = same ? '正穿着这身' : `她去衣柜换${pickName}`;
    $('btnGoChangeOutfit').disabled = same;
  }
  if ($('btnSwitchOutfit')) {
    $('btnSwitchOutfit').textContent = same ? '已是当前套' : '直接换上';
    $('btnSwitchOutfit').disabled = same;
  }
  if ($('wardrobeState')) {
    $('wardrobeState').textContent = `当前穿着：${activeName} · 衣柜共 ${OUTFIT_IDS.length} 套`;
  }
}
function syncDrinkAndSnackUI(life = state?.life) {
  const isCocoa = pickedDrink === 'cocoa';
  const verb = isCocoa ? '冲热可可' : '泡热茶';
  const noun = isCocoa ? '热可可' : '热茶';
  document.querySelectorAll('[data-drink-pick]').forEach((b) => b.classList.toggle('active', b.dataset.drinkPick === pickedDrink));
  if ($('btnOwnerBrew')) $('btnOwnerBrew').textContent = `我来${verb}`;
  if ($('btnHerMakeDrink')) $('btnHerMakeDrink').textContent = `她去${verb}喝`;
  const cupDrink = life?.cup ? (life.drinkLabel || noun) : noun;
  const ownerCup = life?.cupOwner ? life.cupOwner === 'owner' : Boolean(life?.cup && (life.cup === (life.ownerName || '主人') || life.cup === '主人'));
  if ($('btnOfferDrink')) $('btnOfferDrink').textContent = `递${ownerCup ? cupDrink : noun}给她`;

  const snackName = SNACK_LABELS[pickedSnack] || '小鱼干';
  const pantry = life?.pantry || {};
  const limits = life?.pantryLimits || SNACK_MAX_FALLBACK;
  let total = 0;
  document.querySelectorAll('[data-snack-pick]').forEach((b) => {
    const k = b.dataset.snackPick;
    const cap = Number.isFinite(Number(limits[k])) ? Number(limits[k]) : (SNACK_MAX_FALLBACK[k] ?? 6);
    const n = Number.isFinite(Number(pantry[k])) ? Number(pantry[k]) : cap;
    total += n;
    b.classList.toggle('active', k === pickedSnack);
    b.classList.toggle('empty', n <= 0);
    const badge = $(`stock-${k}`);
    if (badge) badge.textContent = n > 0 ? `${n}` : '空';
  });
  if ($('btnGiveSnack')) $('btnGiveSnack').textContent = `递${snackName}给她`;
  if ($('btnTakeSnack')) $('btnTakeSnack').textContent = `她去拿${snackName}吃`;
  if ($('snackState')) {
    const heldName = life?.snackDesc || (life?.snackLabel ? (SNACK_FEELS[life.snack] ? `${life.snackLabel}（${SNACK_FEELS[life.snack]}）` : life.snackLabel) : '');
    const held = heldName ? `正拿在手上吃：${heldName}` : '没在吃零食';
    const maxTotal = Number.isFinite(Number(life?.pantryCapacity))
      ? Number(life.pantryCapacity)
      : Object.keys(SNACK_LABELS).reduce((sum, k) => sum + (Number.isFinite(Number(limits[k])) ? Number(limits[k]) : (SNACK_MAX_FALLBACK[k] ?? 6)), 0);
    $('snackState').textContent = `${held} · 柜里余 ${total}/${maxTotal} 份`;
  }
}
document.querySelectorAll('.her-panel details.house-tea').forEach((det) => {
  det.addEventListener('toggle', () => {
    if (!det.open) return;
    document.querySelectorAll('.her-panel details.house-tea').forEach((other) => {
      if (other !== det && other.open) other.open = false;
    });
    requestAnimationFrame(() => det.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
  });
});
document.querySelectorAll('[data-drink-pick]').forEach((btn) => {
  btn.addEventListener('click', () => { pickedDrink = btn.dataset.drinkPick || 'cocoa'; syncDrinkAndSnackUI(); });
});
document.querySelectorAll('[data-snack-pick]').forEach((btn) => {
  btn.addEventListener('click', () => { pickedSnack = btn.dataset.snackPick || 'fish'; syncDrinkAndSnackUI(); });
});
document.querySelectorAll('[data-outfit-pick]').forEach((btn) => {
  btn.addEventListener('click', () => { pickedOutfit = btn.dataset.outfitPick || 'default'; syncWardrobeUI(); });
});

// 按钮
document.querySelectorAll('[data-act]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const a = btn.dataset.act;
    if (a === 'talk') { openTalk(); return; }
    if (a === 'sleep') { act(lastSleep ? 'wake' : 'sleep'); return; }
    if (a === 'lamp') { act('lamp', { on: !(state?.env?.lamp) }); return; }
    if (a === 'owner_brew_pick') { act('owner_brew', { drink: pickedDrink }); return; }
    if (a === 'her_make_drink') { act(pickedDrink === 'cocoa' ? 'make_cocoa' : 'make_tea'); return; }
    if (a === 'her_window_drink') { act(pickedDrink === 'cocoa' ? 'cocoa_window' : 'tea_window'); return; }
    if (a === 'give_snack_pick') { act('give_snack', { snack: pickedSnack }); return; }
    if (a === 'take_snack_pick') { act('snack_eat', { snack: pickedSnack }); return; }
    if (a === 'her_buy_dessert') { act('buy_dessert', { dessert: pickedDessert }); return; }
    if (a === 'owner_buy_dessert_pick') { act('owner_buy_dessert', { dessert: pickedDessert }); return; }
    if (a === 'eat_dessert_pick') { act('eat_dessert', { dessert: pickedDessert }); return; }
    if (a === 'change_outfit_pick') { act('change_outfit', { outfit: pickedOutfit }); return; }
    if (a === 'switch_outfit_pick') { act('switch_outfit', { outfit: pickedOutfit }); return; }
    act(a);
  });
});
const TREE_MODE_LABELS = Object.freeze({ twinkle: '星光闪烁', steady: '暖光常亮', off: '已关灯' });
let pickedMelody = 'silent_night';
let lastServerMelody = null;

function focusChristmasGift(giftKey, { instant = false, openPanel = true } = {}) {
  const preset = world.christmasGifts?.cameraPresets?.[giftKey];
  if (!preset) return false;
  if (gardenController?.isOpen) gardenController.setOpen(false);
  setMode('overview');
  VIEW.follow = false;
  giftFocusKey = giftKey;
  world.setLabelsVisible(false);
  if (Array.isArray(preset.target)) VIEW.target.set(preset.target[0], preset.target[1], preset.target[2]);
  if (Number.isFinite(preset.az)) VIEW.az = preset.az;
  if (Number.isFinite(preset.elev)) VIEW.elev = preset.elev;
  if (Number.isFinite(preset.radius)) VIEW.radius = preset.radius;
  camera.fov = Number.isFinite(preset.fov) ? preset.fov : 40;
  camera.updateProjectionMatrix();
  if (instant) {
    updateCamera(0.06);
    camPos.copy(desiredPos);
    camLook.copy(desiredLook);
    camera.position.copy(camPos);
    camera.lookAt(camLook);
  }
  const zone = $('christmasZone');
  if (openPanel && zone && !SHOT) {
    zone.open = true;
    requestAnimationFrame(() => zone.scrollIntoView({ block: 'nearest' }));
  }
  return true;
}
function focusChristmasTree(opts) { return focusChristmasGift('christmas_tree', opts); }
function focusSnowGlobe(opts) { return focusChristmasGift('snow_globe', opts); }

function triggerTreeLight(mode) {
  if (SHOT || needsUnlock(setRoomChatOpen)) return;
  const next = mode === 'steady' || mode === 'off' ? mode : 'twinkle';
  if (soundOn) {
    unlockAudio();
    christmasAudio.playTreeChime(next);
  }
  act('tree_light', { target: next, mode: next });
}

function triggerSnowGlobePlay(melodyId = pickedMelody) {
  if (SHOT || needsUnlock(setRoomChatOpen)) return;
  const m = melodyId && MELODIES[melodyId] ? melodyId : 'silent_night';
  pickedMelody = m;
  syncChristmasUI();
  if (soundOn) {
    unlockAudio();
    christmasAudio.playWindUp();
    christmasAudio.playSnowShake();
    christmasAudio.play(m);
  }
  act('snow_globe', { target: m, melody: m });
}

function triggerSnowGlobeStop() {
  if (SHOT || needsUnlock(setRoomChatOpen)) return;
  christmasAudio.stop();
  syncChristmasUI();
  act('snow_globe', { target: 'stop' });
}

function syncChristmasUI(life = state?.life) {
  const treeMode = life?.christmasTree === 'steady' || life?.christmasTree === 'off' ? life.christmasTree : 'twinkle';
  const treeLabel = life?.christmasTreeLabel || TREE_MODE_LABELS[treeMode] || '星光闪烁';
  const treeBadge = $('xmasTreeBadge');
  if (treeBadge) {
    treeBadge.textContent = treeLabel;
    treeBadge.classList.toggle('off', treeMode === 'off');
  }
  document.querySelectorAll('[data-tree-mode]').forEach((b) => {
    const active = b.dataset.treeMode === treeMode;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });

  const sg = life?.snowGlobe && typeof life.snowGlobe === 'object' ? life.snowGlobe : {};
  const serverMelody = sg.melody && MELODIES[sg.melody] ? sg.melody : null;
  if (serverMelody && serverMelody !== lastServerMelody) {
    lastServerMelody = serverMelody;
    pickedMelody = serverMelody;
  }
  const activeMelody = serverMelody || pickedMelody;
  const activeLabel = sg.melodyLabel || MELODIES[activeMelody]?.label || '平安夜';
  const pickedLabel = MELODIES[pickedMelody]?.label || activeLabel;
  const sgPlaying = Boolean(sg.playing);
  const sgSnowing = Boolean(sg.snowing) || (Number(sg.snowUntil) > Date.now());

  const globeBadge = $('xmasGlobeBadge');
  if (globeBadge) {
    if (sgPlaying) {
      globeBadge.textContent = `演奏 · ${activeLabel}`;
      globeBadge.classList.add('playing');
      globeBadge.classList.remove('off');
    } else if (sgSnowing) {
      globeBadge.textContent = '飘雪中';
      globeBadge.classList.remove('playing', 'off');
    } else {
      globeBadge.textContent = '安静摆着';
      globeBadge.classList.remove('playing');
      globeBadge.classList.add('off');
    }
  }
  document.querySelectorAll('[data-globe-melody]').forEach((b) => {
    const active = b.dataset.globeMelody === pickedMelody;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
  const stopBtn = $('btnGlobeStop');
  if (stopBtn) stopBtn.disabled = !sgPlaying && !christmasAudio.isPlaying();
  const note = $('christmasNote');
  if (note) {
    note.textContent = sgPlaying
      ? `八音盒正飘雪演奏《${activeLabel}》 · 爹送的 2026 圣诞礼物`
      : `当前曲目《${pickedLabel}》 · 爹送的 2026 圣诞礼物`;
  }
}

document.querySelectorAll('[data-tree-mode]').forEach((btn) => {
  btn.addEventListener('click', () => triggerTreeLight(btn.dataset.treeMode));
});
document.querySelectorAll('[data-globe-melody]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const m = btn.dataset.globeMelody;
    if (!m || !MELODIES[m]) return;
    pickedMelody = m;
    syncChristmasUI();
    if (state?.life?.snowGlobe?.playing || christmasAudio.isPlaying()) {
      triggerSnowGlobePlay(m);
    }
  });
});
$('btnFocusTree')?.addEventListener('click', () => focusChristmasTree());
$('btnFocusGlobe')?.addEventListener('click', () => focusSnowGlobe());
$('btnGlobePlay')?.addEventListener('click', () => triggerSnowGlobePlay(pickedMelody));
$('btnGlobeStop')?.addEventListener('click', () => triggerSnowGlobeStop());

syncDrinkAndSnackUI();
syncBakeryUI();
syncWardrobeUI();
syncChristmasUI();
$('btnFocusBakery')?.addEventListener('click', focusBakery);
$('btnInsideBakery')?.addEventListener('click',()=>setMode('first','bakery'));
$('bakeryChip')?.addEventListener('click', focusBakery);
document.querySelectorAll('[data-pet-clip]').forEach((button) => {
  button.addEventListener('click', () => act('clip',{clip:button.dataset.petClip}));
});
$('talkSend').addEventListener('click', sendTalk);
$('talkInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') sendTalk(); });

const visitLower=document.createElement('button');visitLower.type='button';visitLower.textContent='去 -1 楼';
visitLower.addEventListener('click',()=>setMode('first','observatory'));
document.querySelector('#cams').append(visitLower);
const inviteLower=document.createElement('button');inviteLower.type='button';inviteLower.className='act';inviteLower.dataset.inviteLower='1';inviteLower.style.gridColumn='1 / -1';inviteLower.textContent=`请${petName()}去海底窗前`;
inviteLower.addEventListener('click',()=>act('command',{room:'observatory',spot:'window'}));
document.querySelector('[data-act=invite_sea]')?.after(inviteLower);
document.querySelectorAll('#cams button[data-cam]').forEach((b) => {
  b.addEventListener('click', () => {
    if (b.dataset.cam === 'overview' && VIEW.follow) resetView();
    else setMode(b.dataset.cam);
  });
});
$('resetViewBtn')?.addEventListener('click', () => {
  if (SHOT) return;
  playClick();
  resetView({ announce: true });
});
$('clickMoveChip')?.addEventListener('click', () => {
  clickMoveOn = !clickMoveOn;
  localStorage.setItem('home-click-move', clickMoveOn ? '1' : '0');
  applyClickMovePref(true);
  if (!clickMoveOn) $('info').classList.add('hide');
});

$('viewChip')?.addEventListener('click', () => {
  if (charMode !== 'webm') { toast('这个视角切换只在立绘模式可用'); return; }
  spriteView = spriteView === 'free' ? 'front' : 'free';
  localStorage.setItem('home-sprite-view', spriteView);
  applySpriteViewPref();
  lastBackView = null;
  lastViewZone = null;
  syncCharacter();
  toast(spriteView === 'free' ? '自由朝向：待机也会随镜头转身' : '正面待机：站着看镜头，走路仍按方向');
});

document.querySelectorAll('#camModeChip button[data-cam-mode]').forEach((button) => {
  button.addEventListener('click', () => setCameraMode(button.dataset.camMode));
});

function setTvOverlayMode(mode) {
  const overlay = $('tvOverlay');
  const video = $('tvOverlayVideo');
  if (!overlay) return;
  if (!tvStream) mode = 'off';
  if (!['off', '50', '80', 'full'].includes(mode)) mode = 'off';
  tvOverlayMode = mode;
  overlay.classList.remove('is-50', 'is-80', 'is-full');
  overlay.classList.toggle('on', mode !== 'off');
  if (mode !== 'off') overlay.classList.add(`is-${mode}`);
  if (video) {
    if (mode === 'off') {
      try { video.pause(); } catch {}
    } else {
      video.play().catch(() => {});
    }
  }
  const btn = $('tvSizeBtn');
  if (btn) {
    btn.textContent = mode === 'off' ? '电视 50%' : mode === '50' ? '电视 50%' : mode === '80' ? '电视 80%' : '电视 全屏';
    btn.classList.toggle('active', mode !== 'off');
  }
  overlay.setAttribute('aria-hidden', String(mode === 'off'));
}

function showTvQuote(text, ms = 6500) {
  const el = $('tvQuote');
  if (!el) return;
  el.textContent = text;
  el.hidden = false;
  if (tvQuoteTimer) clearTimeout(tvQuoteTimer);
  tvQuoteTimer = setTimeout(() => {
    el.hidden = true;
    tvQuoteTimer = 0;
  }, ms);
}

function focusTvCompanion() {
  setMode('overview');
  VIEW.follow = false;
  VIEW.radius = 6.2;
  VIEW.az = 0;
  VIEW.elev = 0.44;
  VIEW.target.set(6.3, 0.95, 2.6);
}

function showVideoOpinion(){return requestTvOpinion(true);}
async function watchTogether() {
  if (!tvStream) { toast('先把标签页投到电视上，再一起看'); return; }
  if (tvOverlayMode === 'off') setTvOverlayMode('50');
  focusTvCompanion();
  showTvQuote(`已邀请${petName()}到电视前`, 5200);
  setBubble('收到一起看电视的邀请', 5200);
  if (state?.her?.asleep) {
    await act('wake');
    setTimeout(() => act('command', { room: 'living', spot: 'tv' }), 900);
  } else {
    act('command', { room: 'living', spot: 'tv' });
  }
}

$('tvSizeBtn')?.addEventListener('click', () => {
  if (!tvStream) { toast('先点右上角电视投屏'); return; }
  const next = tvOverlayMode === 'off' ? '50' : tvOverlayMode === '50' ? '80' : tvOverlayMode === '80' ? 'full' : 'off';
  setTvOverlayMode(next);
});
$('tvPrevBtn')?.addEventListener('click', () => {
  sendTvCommand('scroll', { deltaY: -1 }).then(() => toast('已切到上一个视频')).catch((error) => toast(error.message));
});
$('tvNextBtn')?.addEventListener('click', () => {
  sendTvCommand('scroll', { deltaY: 1 }).then(() => toast('已切到下一个视频')).catch((error) => toast(error.message));
});
$('tvControlBtn')?.addEventListener('click', () => {
  if (!tvStream) { toast('先打开电视投屏'); return; }
  if (!tvExtensionReady) { toast('没有检测到投屏控制扩展，请按 README 安装'); return; }
  tvControlOn = !tvControlOn;
  applyTvControlPref();
  toast(tvControlOn ? '投屏控制已开启：在电视画面里移动/点击/滚动鼠标' : '投屏控制已关闭');
});
$('tvOverlay')?.addEventListener('pointermove', (e) => {
  if (!tvControlOn || !tvExtensionReady) return;
  const now = performance.now();
  if (now - tvLastMoveAt < 55) return;
  tvLastMoveAt = now;
  const p = tvContentPoint(e);
  sendTvCommand('move', p).catch(() => {});
});
$('tvOverlay')?.addEventListener('pointerdown', (e) => {
  if (!tvControlOn || !tvExtensionReady) return;
  e.preventDefault();
  tvPointerStart = { x: e.clientX, y: e.clientY };
  try { e.currentTarget.setPointerCapture?.(e.pointerId); } catch {}
});
$('tvOverlay')?.addEventListener('pointerup', (e) => {
  if (!tvControlOn || !tvExtensionReady || !tvPointerStart) return;
  const moved = Math.hypot(e.clientX - tvPointerStart.x, e.clientY - tvPointerStart.y);
  tvPointerStart = null;
  if (moved < 7) {
    const p = tvContentPoint(e);
    sendTvCommand('click', p).catch((error) => toast(error.message));
  }
});
$('tvOverlay')?.addEventListener('wheel', (e) => {
  if (!tvControlOn || !tvExtensionReady) return;
  e.preventDefault();
  const p = tvContentPoint(e);
  sendTvCommand('wheel', { ...p, deltaY: e.deltaY > 0 ? 1 : -1 }).catch(() => {});
}, { passive: false });
$('tvFollowBtn')?.addEventListener('click', () => {
  if (!tvStream) { toast('先打开电视投屏，再让她跟过来'); return; }
  tvFollowOn = !tvFollowOn;
  applyTvFollow();
  if (tvFollowOn) {
    void takeHerToTv();
    toast(`${petName()}跟过来了：她在左下角陪你一起看电视`);
  } else {
    toast(`${petName()}不再跟随；电视还在继续`);
  }
});
$('tvCompanionSize')?.addEventListener('input', (event) => {
  tvCompanionSize = Math.max(160, Math.min(520, Number(event.target.value) || 320));
  localStorage.setItem('home-tv-companion-size', String(tvCompanionSize));
  applyTvCompanionSize();
});
$('tvCompanionBubbleBtn')?.addEventListener('click', () => {
  tvBubbleOn = !tvBubbleOn;
  localStorage.setItem('home-tv-bubble', tvBubbleOn ? '1' : '0');
  applyTvBubblePref();
  syncTvOpinionTimer();
  if (tvBubbleOn && tvFollowOn && tvStream) requestTvOpinion(false);
  else if (!tvBubbleOn) toast(`${petName()}的气泡已关闭`);
});
$('tvCompanionShotBtn')?.addEventListener('click', () => requestTvOpinion(true));
$('tvWatchBtn')?.addEventListener('click', watchTogether);
$('tvOpinionBtn')?.addEventListener('click', showVideoOpinion);
$('tvStopBtn')?.addEventListener('click', () => stopTvCast('电视已关闭'));

$('tvChip')?.addEventListener('click', () => {
  if (tvStream) { stopTvCast('已停止电视投屏'); return; }
  startTvCast();
});

$('soundChip')?.addEventListener('click', () => {
  soundOn = !soundOn;
  localStorage.setItem('home-sound', soundOn ? '1' : '0');
  applySoundPref();
  if (soundOn) {
    unlockAudio();
    playClick();
    if (state?.life?.snowGlobe) christmasAudio.syncState(state.life.snowGlobe);
  }
});

$('bubbleChip')?.addEventListener('click', () => {
  bubbleOn = !bubbleOn;
  localStorage.setItem('home-bubble', bubbleOn ? '1' : '0');
  applyBubblePref();
  if (bubbleOn && state?.her?.activity) setBubble(state.her.activity, 3600);
});

document.querySelectorAll('#modeChip button').forEach((b) => {
  b.addEventListener('click', async () => {
    const next = b.dataset.mode;
    if (next === '3d' && !modelReady && !chibiReady) toast('正在加载 3D 模型…');
    charMode = next;
    if (charMode === '3d') {
      const ok = await ensure3d();
      if (!ok) {
        charMode = 'webm';
        toast('3D 模型没加载成功，先看立绘');
      } else {
        toast(modelReady ? '成品 3D 模型已就位' : '3D 占位模型已就位');
        focusCharacter();
      }
    }
    if (charMode === 'webm' && VIEW.follow) resetView();
    localStorage.setItem('home-char-mode', charMode);
    applySpriteViewPref();
    document.querySelectorAll('#modeChip button').forEach((x) => x.classList.toggle('on', x.dataset.mode === charMode));
$('modelQualityChip')?.addEventListener('click', switchModelQuality);
updateModelQualityChip(false);
applyBubblePref();
    applyCharVisibility();
    setMode(VIEW.mode);
  });
});
document.querySelectorAll('#modeChip button').forEach((x) => x.classList.toggle('on', x.dataset.mode === charMode));
applyBubblePref();
applyClickMovePref();
applySoundPref();
applySpriteViewPref();
applyCameraModePref();
applyTvCastChip();

// ── 房间私聊：独立会话，不经过 QQ ──────────────────────────────────────────
let chatOpen=false;
function setRoomChatOpen(open) {
  chatOpen=!!open;$('roomChat').hidden=!open;$('chatToggle').classList.toggle('open',!!open);
  $('chatToggle').textContent=open?'收起聊天':'和她聊聊';
  if(open && !SHOT)syncChat(true).catch(e=>toast(e.message));
}
$('chatToggle').onclick=()=>setRoomChatOpen(!chatOpen);
$('chatClose').onclick=()=>setRoomChatOpen(false);
if(!SHOT)wireChat(setRoomChatOpen,poll,toast,setBubble);
if (charMode === '3d') actor.setVisible(false);
applyCharVisibility();

// ── 轮询 ──────────────────────────────────────────────────────────────────
async function readRoomState() {
  const res = await fetch(withToken('/api/home/state'), { cache: 'no-store' });
  const data = await res.json();
  if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

let watching=false, watchAbort=null;
async function watchRoom(){
  if(watching)return;
  watching=true;
  try{
    while(state?.unlocked && state.watch && !document.hidden){
      const after=state.revision;
      const ctrl=watchAbort=new AbortController();
      const timer=setTimeout(()=>ctrl.abort(),20000);
      try{
        const res=await fetch(api('/api/home/changes?after='+after),{cache:'no-store',signal:ctrl.signal});
        if(!res.ok)break;
        const next=await res.json();
        if(!Number.isInteger(next.revision))break;
        if(next.revision!==state?.revision){
          await poll();
          if(state?.revision===after)await new Promise(r=>setTimeout(r,160));
        }
      }catch{break;}finally{clearTimeout(timer);watchAbort=null;}
    }
  }finally{watching=false;}
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)watchAbort?.abort();});
async function poll() {
  if (requestInFlight) return;
  requestInFlight = true;
  try {
    applyState(await readRoomState());
    if(chatOpen) syncChat().catch(()=>{});
    $('qqChip').classList.add('online');
  } catch (error) {
    $('qqText').textContent = '连不上桥接';
    if (!state) {
      $('activityText').textContent = '桥接还没起来，先把房间亮着。';
    }
  } finally {
    requestInFlight = false;
  }
}

// ── 主循环 ────────────────────────────────────────────────────────────────
let prevT = performance.now();
let fpsAcc = 0;
let fpsN = 0;
let lastAdapt = 0;
let ratio = renderer.getPixelRatio();

function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.06, (now - prevT) / 1000);
  prevT = now;
  gardenController?.tick(now);
  updateOpenView(dt);
  const dragging = !!charDrag?.active;
  if (placeHold && now >= placeHold.until) placeHold = null;
  let her = state?.her;
  if (her && (her.walking || dragging || placeHold)) {
    let pos = her.pos, facing = her.facing;
    if (dragging) pos = charDrag.pos;
    else if (placeHold) pos = placeHold.pos;
    else if (walkPredict) {
      const {points,start,speed,at}=walkPredict;
      const distance=speed*Math.max(0,(now-at)/1000);
      pos = advanceRoute(points,start,distance);
      const ahead = advanceRoute(points,start,distance+.015);
      if (Math.hypot(ahead[0]-pos[0],ahead[1]-pos[1])>.001)
        facing=Math.atan2(ahead[0]-pos[0],pos[1]-ahead[1])*180/Math.PI;
    }
    // Props, door, camera and model use one interpolated pose. Never mutate the snapshot.
    her={...her,pos,facing,elev:floorLevel(...pos),pose:'stand',walking:her.walking&&!dragging&&!placeHold};
  }
  if (her) lastDisplayPos=her.pos;
  const epoch=sceneTime(now);
  updateCamera(dt,her,epoch);
  if(her?.gaze){
    const e=eyeFrame(her,state.life,epoch);
    her={...her,facing:e.body,neck:e.neck,headPitch:e.pitch};
  }
  world.yue.frame(epoch,VIEW.mode,camera.position,her);
  if (her) {
    const displayPos=her.pos, displayElev=her.elev||0, walkingNow=her.walking;
    const backNow = isBackView(her);
    const sideStandNow = !her.walking && isSideStand(her);
    // 镜头从正面转到侧面时，虽然背面状态没变，也要切到侧跑/侧站帧。
    const viewZone = her.walking ? (isSideRun(her) ? 'side' : 'front') : (backNow ? 'back' : (sideStandNow ? 'side' : 'front'));
    if (viewZone !== lastViewZone) {
      lastViewZone = viewZone;
      if (!dragging && !placeHold) syncCharacter();
    }
    if (!SHOT && actor.outfit !== 'default' && !her.walking && !her.asleep && !dragging && !placeHold && (her.kind === 'idle' || !her.kind)) {
      if (!idleCycleAt) idleCycleAt = now;
      else if (now - idleCycleAt >= 18000) {
        idleCycleAt = now;
        idleCycleIndex = (idleCycleIndex + 1) % 12;
        syncCharacter();
      }
    }
    lastBackView = backNow;
    world.updateCutaway(camera.position, giftFocusKey ? VIEW.target : new THREE.Vector3(displayPos[0], 1, displayPos[1]), VIEW.mode !== 'first' && VIEW.mode !== 'eyes');
    const facing = (her.facing || 0) * Math.PI / 180;
    gardenController?.updateCharacter(dragging || placeHold || VIEW.mode === 'eyes' ? { ...her, gardenWork: null } : her, { x: displayPos[0], y: displayElev, z: displayPos[1] }, facing);
    // run_hurry / side_idle 原片是“朝左”：侧面跑或自由视角侧身站立时按屏幕横向朝向决定是否镜像；
    // 正面/背面/正对待机不镜像，避免左右脸和朝向突然翻面。
    let flip = false;
    if (charMode === 'webm' && (isSideRun(her) || sideStandNow) && !dragging && !placeHold) {
      camera.updateMatrixWorld();
      const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
      const move = new THREE.Vector3(Math.sin(facing), 0, -Math.cos(facing));
      flip = move.dot(right) > 0.02;
    }
    actor.update(dt, camera, {
      pos: displayPos, elev: displayElev, walking: walkingNow, flip,
      view: viewZone, kind: her.kind, asleep: her.asleep, clip: actor.current,
      hour: state?.hour ?? 14, lampOn: state?.env?.lamp !== false, sunPos: world.sun?.position || null
    });
    seatSprite(her);
    const pose = {
      pos: displayPos, elev: displayElev, pose: her.pose, kind: her.kind, walking: walkingNow,
      facing: her.facing, asleep: her.asleep, activity: her.activity, runStyle: her.runStyle
    };
    if (modelReady && model3d) {
      model3d.setPose(pose);
      model3d.update(dt, camera, { mode: VIEW.mode, neck: her.neck, headPitch:her.headPitch, lookAtCamera: !her.gaze && !walkingNow && !her.gardenWork && her.spot === "free" });
    }
    if (chibiReady && chibi && !modelReady) {
      chibi.setPose(pose);
      chibi.update(dt, camera, { mode: VIEW.mode, neck: her.neck, headPitch:her.headPitch, lookAtCamera: !her.gaze && !walkingNow && !her.gardenWork && her.spot === "free" });
    }
    applyCharVisibility();
  }
  updateBounce(now);

  // 气泡
  if (bubbleOn && !SHOT && state?.her && VIEW.mode !== 'eyes') {
    const show = Date.now() < bubbleUntil;
    const el = $('bubble');
    if (show) {
      const bp = lastDisplayPos || state.her.pos;
      const p = new THREE.Vector3(
        bp[0],
        (her.elev || 0) + (her.asleep ? 0.75 : 1.72),
        bp[1]
      );
      p.project(camera);
      if (p.z < 1) {
        const x = (p.x * 0.5 + 0.5) * innerWidth;
        const y = (-p.y * 0.5 + 0.5) * innerHeight;
        el.style.left = `${x}px`;
        el.style.top = `${y}px`;
        el.classList.add('show');
      } else el.classList.remove('show');
    } else el.classList.remove('show');
  } else $('bubble').classList.remove('show');

  if (clickMarkerUntil) {
    const left = clickMarkerUntil - performance.now();
    if (left <= 0) {
      clickMarker.visible = false;
      clickMarkerUntil = 0;
    } else {
      const k = Math.min(1, left / 1300);
      clickMarker.material.opacity = 0.95 * k;
      clickMarker.scale.setScalar(1 + (1 - k) * 0.55);
    }
  }

  if (tvStream && tvMat) tvMat.emissiveIntensity = 0.95;
  renderer.render(scene, camera);
  world.setClock?.(state?.hour || 0, 0);

  // 自适应：帧率低了降像素比，连续高了再升回来
  fpsAcc += dt; fpsN += 1;
  if (fpsN >= 60 && now - lastAdapt > 8000 && !SHOT) {
    const fps = fpsN / fpsAcc;
    fpsAcc = 0; fpsN = 0;
    lastAdapt = now;
    if (fps < 42 && ratio > 1.0) {
      ratio = Math.max(1.0, ratio - 0.2);
      renderer.setPixelRatio(ratio);
    } else if (fps > 57 && ratio < Math.min(devicePixelRatio || 1, 1.35)) {
      ratio = Math.min(Math.min(devicePixelRatio || 1, 1.35), ratio + 0.1);
      renderer.setPixelRatio(ratio);
    }
  }
}

// 灯影刷新：太阳角度变了才重画阴影
const origUpdateEnv = world.updateEnvironment;
world.updateEnvironment = (opts) => {
  const r = origUpdateEnv(opts);
  if (r?.shadowDirty) renderer.shadowMap.needsUpdate = true;
  return r;
};

function onResize() {
  renderer.setSize(innerWidth, innerHeight, false);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  if (gardenController?.isOpen) focusGarden();
}
addEventListener('resize', onResize);

// Garden camera looks back toward the house from the north yard.
function focusGarden() {
  const framing=getGardenFraming(innerWidth,innerHeight,$('garden-panel')?.getBoundingClientRect().left);
  setMode('overview');VIEW.follow=false;VIEW.az=framing.az;VIEW.elev=framing.elev;VIEW.radius=framing.radius;
  VIEW.target.set(...framing.target);world.setLabelsVisible(false);world.setCeilingVisible(false);applyRoofPref(false);
  camera.fov=framing.fov;camera.setViewOffset(innerWidth,innerHeight,framing.offsetX,framing.offsetY,innerWidth,innerHeight);
  $('info').classList.add('hide');
}
function gardenHomeAction(action) {
  if (action === 'talk') {
    const text = window.prompt('留一句话给她：');
    if (!text?.trim()) return;
    act('talk', { text: text.trim() });
    return;
  }
  if (action === 'lamp') {
    act('lamp', { on: !(state?.env?.lamp) });
    return;
  }
  act(action);
}
if (!SHOT) {
  gardenController=createGardenClient({world,renderer,camera,api,onOpen:focusGarden,onClose:()=>{camera.fov=40;camera.clearViewOffset();resetView();},onHomeAction:gardenHomeAction});
  $('gardenChip').addEventListener('click',()=>gardenController.toggle());
  window.__gardenDebug=()=>gardenController.inspect();
}

// ── 启动 ──────────────────────────────────────────────────────────────────
// 调试入口：无头截图/现场排查时可从控制台读取，不暴露用户数据。
window.__christmasDebug = {
  focusTree: (instant = false, openPanel = true) => focusChristmasTree({ instant, openPanel }),
  focusGlobe: (instant = false, openPanel = true) => focusSnowGlobe({ instant, openPanel }),
  resetView: () => resetView(),
  setMode: (mode, room) => setMode(mode, room),
  openPanel: (open = true) => { const z = $('christmasZone'); if (z) z.open = Boolean(open); },
  getState: () => ({
    christmasTree: state?.life?.christmasTree || null,
    christmasTreeLabel: state?.life?.christmasTreeLabel || null,
    snowGlobe: state?.life?.snowGlobe || null,
    pickedMelody,
    audioPlaying: christmasAudio.isPlaying(),
    audioMelody: christmasAudio.currentMelody(),
    soundOn,
    giftFocusKey,
    anchors: world.christmasGifts?.anchors || null,
    cameraPresets: world.christmasGifts?.cameraPresets || null
  }),
  hotspots: () => (world.hotspots || []).filter((h) => h?.userData?.hotspot?.gift).map((h) => ({
    name: h.name,
    pos: h.position.toArray().map((v) => +v.toFixed(3)),
    hotspot: h.userData.hotspot
  }))
};

window.__homeDebug = () => ({
  charMode, modelReady, chibiReady,
  outfit: currentOutfit,
  actorOutfit: actor?.outfit || 'default',
  actorOutfitView: actor?._outfitView || 'front',
  chibiOutfit: chibi?.outfit || null,
  chibiVisible: !!chibi?.group?.visible,
  actorVisible: !!actor?.visible,
  modelVisible: !!model3d?.group?.visible,
  modelPos: model3d?.group ? model3d.group.position.toArray().map((v) => +v.toFixed(2)) : null,
  statePos: state?.her?.pos || null,
  displayPos: lastDisplayPos || null,
  walking: !!state?.her?.walking,
  asleep: !!state?.her?.asleep,
  bounceY: +charWrap.scale.y.toFixed(3),
  spriteView, backView: lastBackView,
  tvCasting: !!tvStream,
  chatOpen, chatMessages: $('chatLog').children.length,
  soundOn, soundState: document.getElementById('soundState')?.textContent || null,
  audioState: audioCtx?.state || null,
  clickSfxReady: clickSfx?.readyState ?? null,
  clickMoveOn, clickMoveState: document.getElementById('clickMoveState')?.textContent || null,
  cameraMode, cameraKeyboard: cameraUsesKeyboard(), cameraMouse: cameraUsesMouse(),
  bubbleOn, bubbleVisible: !!document.getElementById('bubble')?.classList.contains('show'),
  bubbleLabel: document.getElementById('bubbleState')?.textContent || null,
  bubbleClass: document.getElementById('bubbleChip')?.className || null,
  spot: state?.her?.spot || null,
  clip: actor?.current || null,
  wantClip: state?.her ? clipFor(state.her) : null,
  charScreen: (() => {
    const dp = lastDisplayPos || state?.her?.pos;
    if (!dp) return null;
    const p = new THREE.Vector3(dp[0], (state?.her?.elev || 0) + 0.85, dp[1]).project(camera);
    return { x: Math.round((p.x * 0.5 + 0.5) * innerWidth), y: Math.round((-p.y * 0.5 + 0.5) * innerHeight), z: p.z };
  })(),
  actorSrc: actor?.layers?.[actor.active]?.src || null,
  actorReadyState: actor?.layers?.[actor.active]?.video?.readyState ?? null,
  actorError: actor?.layers?.[actor.active]?.video?.error?.code ?? null,
  sleepPhase,
  clipLog: actor?.clipLog?.slice(-8) || [],
  loadLog: actor?.layers?.map((l, i) => ({ i, src: l.src, rs: l.video.readyState, log: l.loadLog.slice(-4) })) || [],
  runStyle: state?.her?.runStyle || null,
  herRoom: state?.her?.room || null,
  camera: camera.position.toArray().map((v) => +v.toFixed(2)),
  target: VIEW.target.toArray().map((v) => +v.toFixed(2)),
  camLook: camLook.toArray().map((v) => +v.toFixed(2)),
  cameraQuat: camera.quaternion.toArray().map((v) => +v.toFixed(2)),
  view: VIEW.mode,
  viewAz: +VIEW.az.toFixed(3),
  viewElev: +VIEW.elev.toFixed(3),
  viewRadius: +VIEW.radius.toFixed(2),
  viewFov: +camera.fov.toFixed(2),
  viewFollow: !!VIEW.follow,
  labelsVisible: !!world.labels?.visible,
  shotView: SHOT_VIEW,
  shotLook: SHOT_LOOK,
  follow: VIEW.follow, radius: +VIEW.radius.toFixed(2), az: +VIEW.az.toFixed(2), elev: +VIEW.elev.toFixed(2),
  loading: document.getElementById('loading')?.className || ''
});

async function boot() {
  if (HIDE_HUD) $('hud').style.display = 'none';
  if (SHOT) {
    document.body.classList.add('shot');
    VIEW.shot = true;
    world.setLabelsVisible(false);
    world.setCeilingVisible(false);
    world.setRoofVisible?.(false);
  }
  // 先 prime 再拉状态：否则首帧如果她已经在走，poll 会先切跑姿、
  // 紧接着 prime('idle') 又把 current 覆盖回 idle，造成“人在跑但播站立”。
  if (!SHOT) {
    await actor.prime('idle');
  }
  await poll();
  if (SHOT) {
    await world.yue.ready;
    // A QQ room photograph can now be taken while she is outdoors. Build the
    // same garden without mounting controls, polling, or triggering any actions.
    let gardenShot = null;
    {
      gardenShot = createGardenWorld(world, renderer, { quality: tier });
      const timeout = new AbortController();
      const timer = setTimeout(() => timeout.abort(), 3500);
      try {
        const response = await fetch(api('/api/garden/state'), { cache: 'no-store', signal: timeout.signal });
        if (response.ok) { const data = await response.json(); if (data.garden) gardenShot.update(data.garden); }
      } catch { /* Keep the real garden structures visible if the snapshot is unavailable. */ }
      finally { clearTimeout(timer); }
    }
    applyOutfit(state?.life?.outfit || 'default');
    charMode = params.get('char') === '3d' ? '3d' : 'webm';
    if (charMode === '3d') {
      await Promise.race([ensure3d(), new Promise((r) => setTimeout(r, 12000))]);
      if (!modelReady && !chibiReady) charMode = 'webm';
    }
    if (charMode === '3d') {
      actor.setVisible(false);
      applyCharVisibility();
    }
    if (charMode !== '3d') {
      const n = clipFor(state?.her || { kind: 'idle', spot: 'sofa' });
      const ok = await actor.prepareShotPoster(n, 'front');
      if (!ok) await actor.prepareShot(n, 2.4);
      actor.setVisible(true);
    }
    world.updateEnvironment({
      hour: state?.hour ?? 14, lamp: state?.env?.lamp !== false, asleep: state?.her?.asleep, kind: state?.her?.kind
    });
    // 截图模式：只画一帧，不启动渲染循环。
    // overview = 房间近景（含她）；eyes = 她的第一视角（隐藏她自己）。
    VIEW.shot = true;
    VIEW.follow = false;
    const her = state?.her;
    const pov = SHOT_VIEW === 'eyes' || SHOT_VIEW === 'first';
    applyRoofPref(false);
    if (pov) {
      VIEW.mode = 'eyes';
      world.setCeilingVisible(true);
      world.setLabelsVisible(false);
      applyRoofPref(false);
      actor.setVisible(false);
      model3d?.setVisible(false);
      chibi?.setVisible(false);
      if(!her)throw Error('没有此刻的位置');
      eyesCamera(her,state.now);
      world.updateCutaway(camera.position,camLook,false);
    } else {
      VIEW.mode = 'overview';
      const roomId = her?.room || 'living';
      const preset = ROOM_CAM[roomId] || ROOM_CAM.living;
      const focus = her?.pos || preset.center;
      let az = preset.az, elev = preset.elev, r = preset.r;
      if (params.get('focus') === '1') {
        const facing = (Number(her?.facing) || 0) * Math.PI / 180;
        VIEW.target.set(focus[0], (her?.elev || 0) + 0.8, focus[1]);
        az = Math.PI - facing + 0.42;
        elev = 0.6;
        r = 5.0;
      } else {
        VIEW.target.set(focus[0], 0.75, focus[1]);
      }
      if(params.get('shotView')==='overview' && !params.has('focus') && !['deli','deli_path'].includes(roomId)){VIEW.target.set(6.5,.45,2.5);az=.60;elev=.89;r=20;}
      const horiz = Math.cos(elev) * r;
      camPos.set(VIEW.target.x + Math.sin(az) * horiz, VIEW.target.y + Math.sin(elev) * r, VIEW.target.z + Math.cos(az) * horiz);
      camLook.copy(VIEW.target);
      camera.position.copy(camPos);
      camera.lookAt(camLook);
      if (her) {
        gardenShot?.updateCharacter(her, { x: her.pos[0], y: her.elev || 0, z: her.pos[1] }, (her.facing || 0) * Math.PI / 180);
        gardenShot?.animateCharacter(performance.now());
        actor.update(0.3, camera, {
          pos: her.pos, elev: her.elev || 0, walking: false, flip: false, view: 'front', kind: her.kind, asleep: her.asleep,
          hour: state?.hour ?? 14, lampOn: state?.env?.lamp !== false, sunPos: world.sun?.position || null
        });
        seatSprite(her);
        if (charMode === '3d' && modelReady && model3d) {
          await model3d.setOutfit?.(currentOutfit);
          model3d.setPose({ pos: her.pos, elev: her.elev, pose: her.pose, kind: her.kind, walking: false, facing: her.facing, asleep: her.asleep, activity: her.activity });
          model3d.setVisible(true);
          chibi?.setVisible(false);
          model3d.update(0.3, camera, { mode: 'overview', lookAtCamera: !her.gardenWork && her.spot === "free" });
        } else if (charMode === '3d' && chibi && chibiReady) {
          chibi.setOutfit?.(currentOutfit);
          chibi.setPose({ pos: her.pos, elev: her.elev, pose: her.pose, kind: her.kind, walking: false, facing: her.facing, asleep: her.asleep, activity: her.activity });
          chibi.setVisible(true);
          chibi.update(0.3, camera, { mode: 'overview', lookAtCamera: !her.gardenWork && her.spot === "free" });
        }
        world.updateCutaway(camera.position, new THREE.Vector3(her.pos[0], 1, her.pos[1]), true);
      }
    }
    const body=her?.gaze?{...her,facing:eyeFrame(her,state.life,state.now).body}:her;
    world.yue.frame(state?.now||0,pov?'eyes':'overview',camera.position,body);
    renderer.shadowMap.needsUpdate = true;
    renderer.render(scene, camera);
    setTimeout(() => {
      renderer.render(scene, camera);
      $('loading').classList.add('hide');
      if(state?.her)document.title = 'HOME_READY';
    }, 350);
    return;
  }
  if (charMode === '3d') {
    const ok = await ensure3d();
    if (!ok) charMode = 'webm';
    applyCharVisibility();
    if (charMode === '3d') focusCharacter();
  }
  setMode('overview');
  // 3D 模式必须在 setMode 之后聚焦，否则会被默认全景机位盖住。
  if (charMode === '3d') focusCharacter();
  if (INITIAL_CAM === 'first') setMode('first', INITIAL_ROOM || state?.her?.room || 'living');
  else if (INITIAL_CAM === 'eyes') setMode('eyes');
  world.updateEnvironment({
    hour: state?.hour ?? 14, lamp: state?.env?.lamp !== false, asleep: state?.her?.asleep, kind: state?.her?.kind
  });
  renderer.shadowMap.needsUpdate = true;
  // 先把相机吸附到当前机位，避免首帧/无头截图还停在默认全景。
  updateCamera(0.06);
  camPos.copy(desiredPos);
  camLook.copy(desiredLook);
  camera.position.copy(camPos);
  camera.lookAt(camLook);
  renderer.render(scene, camera);
  setTimeout(() => $('loading').classList.add('hide'), 250);
  setInterval(poll, 1200);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  if(params.get('garden')==='1') gardenController?.setOpen(true);
  requestAnimationFrame(frame);
}

boot();
