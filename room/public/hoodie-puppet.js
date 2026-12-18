// 小黄花卫衣套（claude_hoodie）分件动态 2D 立绘合成器：
// 告别单张静态 PNG 硬歪纸片，实时驱动眨眼/笑眼/害羞/睡眠表情、呼吸、头发与鲸鱼尾摆动、双臂摆动与双腿交替迈步。
import * as THREE from './vendor/three.module.js';

const BASE = 'assets/outfits/claude_hoodie/parts';
const FALLBACK = {
  front: 'assets/outfits/claude_hoodie/front.png',
  side: 'assets/outfits/claude_hoodie/side.png',
  back: 'assets/outfits/claude_hoodie/back.png'
};

const PART_FILES = Object.freeze({
  front_tail: `${BASE}/front_tail.png`,
  front_back_hair: `${BASE}/front_back_hair.png`,
  front_leg_l: `${BASE}/front_leg_l.png`,
  front_leg_r: `${BASE}/front_leg_r.png`,
  front_torso: `${BASE}/front_torso.png`,
  front_arm_l: `${BASE}/front_arm_l.png`,
  front_arm_r: `${BASE}/front_arm_r.png`,
  front_head: `${BASE}/front_head.png`,
  expr_half: `${BASE}/expr_half.png`,
  expr_closed: `${BASE}/expr_closed.png`,
  expr_happy: `${BASE}/expr_happy.png`,
  expr_shy: `${BASE}/expr_shy.png`,
  expr_mouth_o: `${BASE}/expr_mouth_o.png`,
  side_tail: `${BASE}/side_tail.png`,
  side_leg: `${BASE}/side_leg.png`,
  side_upper: `${BASE}/side_upper.png`,
  back_tail: `${BASE}/back_tail.png`,
  back_leg_l: `${BASE}/back_leg_l.png`,
  back_leg_r: `${BASE}/back_leg_r.png`,
  back_upper: `${BASE}/back_upper.png`,
  fb_front: FALLBACK.front,
  fb_side: FALLBACK.side,
  fb_back: FALLBACK.back
});

const PIVOTS = Object.freeze({
  front: {
    tail: [316, 466],
    back_hair: [303, 255],
    leg_l: [272, 462],
    leg_r: [333, 462],
    torso: [303, 425],
    arm_l: [249, 332],
    arm_r: [356, 332],
    head: [303, 292]
  },
  side: {
    tail: [310, 456],
    leg: [320, 462],
    upper: [320, 425]
  },
  back: {
    tail: [320, 446],
    leg_l: [290, 462],
    leg_r: [350, 462],
    upper: [320, 425]
  }
});

function loadImg(url) {
  return new Promise((resolve) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

export class HoodiePuppet {
  constructor() {
    this.canvas = document.createElement('canvas');
    this.canvas.width = 640;
    this.canvas.height = 640;
    this.ctx = this.canvas.getContext('2d');
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.texture.minFilter = THREE.LinearFilter;
    this.texture.magFilter = THREE.LinearFilter;
    this.texture.generateMipmaps = false;

    this.imgs = {};
    this.partsReady = false;
    this._loading = null;
    this._time = 0;
    this._nextBlink = 1.8 + Math.random() * 2.2;
    this._blinkEnd = 0;
    this._doubleBlinkPending = false;
    this._lastDrawAt = -1;
  }

  ensureLoaded() {
    if (this.partsReady) return Promise.resolve(true);
    if (this._loading) return this._loading;
    this._loading = Promise.all(
      Object.entries(PART_FILES).map(async ([k, url]) => {
        this.imgs[k] = await loadImg(url);
      })
    ).then(() => {
      this.partsReady = Boolean(
        this.imgs.front_torso && this.imgs.front_head && this.imgs.front_leg_l && this.imgs.front_leg_r
      );
      this.renderFrame({ view: 'front', walking: false, kind: 'idle', asleep: false, clip: 'idle', force: true });
      return this.partsReady;
    });
    return this._loading;
  }

  _drawPart(img, pivot, rotRad = 0, dx = 0, dy = 0, sx = 1, sy = 1, alpha = 1) {
    if (!img) return;
    const ctx = this.ctx;
    ctx.save();
    if (alpha < 1) ctx.globalAlpha = alpha;
    ctx.translate(pivot[0] + dx, pivot[1] + dy);
    if (rotRad) ctx.rotate(rotRad);
    if (sx !== 1 || sy !== 1) ctx.scale(sx, sy);
    ctx.translate(-pivot[0], -pivot[1]);
    ctx.drawImage(img, 0, 0);
    ctx.restore();
  }

  _blinkStage(t) {
    if (t >= this._nextBlink) {
      const dur = 0.15;
      this._blinkEnd = t + dur;
      if (this._doubleBlinkPending) {
        this._doubleBlinkPending = false;
        this._nextBlink = t + 2.6 + Math.random() * 2.4;
      } else if (Math.random() < 0.24) {
        this._doubleBlinkPending = true;
        this._nextBlink = t + 0.24;
      } else {
        this._nextBlink = t + 2.6 + Math.random() * 2.4;
      }
    }
    if (t < this._blinkEnd) {
      const rem = this._blinkEnd - t;
      if (rem > 0.105 || rem < 0.045) return 'half';
      return 'closed';
    }
    return 'open';
  }

  update(dt, state) {
    this._time += dt;
    this.ensureLoaded();
    // 36fps 离屏重绘既丝滑又极省 GPU 上传带宽
    if (this._time - this._lastDrawAt < 1 / 36 && !state?.force) return 0;
    this._lastDrawAt = this._time;
    return this.renderFrame(state);
  }

  renderFrame({ view = 'front', walking = false, kind = 'idle', asleep = false, clip = 'idle' } = {}) {
    const ctx = this.ctx;
    const t = this._time;
    ctx.clearRect(0, 0, 640, 640);

    const sleeping = asleep || clip === 'sleep_in' || clip === 'sleep_loop' || clip === 'nap' || kind === 'sleep';
    const actualView = sleeping ? 'front' : (view || 'front');

    if (!this.partsReady) {
      const fb = this.imgs[`fb_${actualView}`] || this.imgs.fb_front;
      if (fb) {
        ctx.drawImage(fb, 0, 0);
        this.texture.needsUpdate = true;
      }
      return 0;
    }

    if (actualView === 'side') {
      const pv = PIVOTS.side;
      const fast = clip === 'run_happy' || clip === 'run_hurry' || clip === 'walk_fast';
      const wFreq = walking ? (fast ? 11.5 : 8.2) : 2.0;
      const s = walking ? Math.sin(t * wFreq) : 0;
      const tailRot = walking ? Math.sin(t * wFreq - 0.7) * 0.22 : Math.sin(t * 2.2) * 0.10;
      const lean = walking ? (fast ? -0.075 : -0.04) : Math.sin(t * 1.6) * 0.012;
      const bobY = walking ? -Math.abs(s) * (fast ? 11 : 6) : Math.sin(t * 2.0) * 2.0;

      this._drawPart(this.imgs.side_tail, pv.tail, tailRot, 0, bobY);
      if (walking) {
        // 前后双腿剪刀迈步 + 膝盖抬升弧线
        const swingA = s * (fast ? 0.42 : 0.28);
        const swingB = -swingA;
        const liftA = Math.max(0, s) * -8;
        const liftB = Math.max(0, -s) * -8;
        this._drawPart(this.imgs.side_leg, pv.leg, swingB, -swingB * 14, bobY + liftB, 0.96, 0.98);
        this._drawPart(this.imgs.side_leg, pv.leg, swingA, -swingA * 14, bobY + liftA);
      } else {
        this._drawPart(this.imgs.side_leg, pv.leg, 0, 0, 0);
      }
      this._drawPart(this.imgs.side_upper, pv.upper, lean, 0, bobY, 1, 1 + Math.sin(t * 2.1) * 0.008);
      this.texture.needsUpdate = true;
      return walking ? Math.abs(s) * 0.022 : 0;
    }

    if (actualView === 'back') {
      const pv = PIVOTS.back;
      const wFreq = walking ? 9.6 : 1.9;
      const s = walking ? Math.sin(t * wFreq) : 0;
      const bobY = walking ? -Math.abs(s) * 8 : Math.sin(t * 1.9) * 2.0;
      const liftL = walking ? Math.max(0, s) * -11 : 0;
      const liftR = walking ? Math.max(0, -s) * -11 : 0;

      this._drawPart(this.imgs.back_leg_l, pv.leg_l, s * 0.12, 0, liftL);
      this._drawPart(this.imgs.back_leg_r, pv.leg_r, -s * 0.12, 0, liftR);
      this._drawPart(this.imgs.back_upper, pv.upper, walking ? s * 0.035 : Math.sin(t * 1.3) * 0.015, 0, bobY, 1, 1 + Math.sin(t * 2.0) * 0.008);
      this._drawPart(this.imgs.back_tail, pv.tail, Math.sin(t * (walking ? wFreq : 2.3) - 0.5) * (walking ? 0.22 : 0.11), 0, bobY);
      this.texture.needsUpdate = true;
      return walking ? Math.abs(s) * 0.018 : 0;
    }

    // ── 正面与睡眠全分件姿态合成 ─────────────────────────────────────────────
    const pv = PIVOTS.front;
    if (sleeping) {
      const breathe = Math.sin(t * 1.35);
      ctx.save();
      // 床上平躺微蜷姿态（围绕身体重心柔和横卧，脚与尾巴自然收拢）
      ctx.translate(320, 465);
      ctx.rotate(1.34);
      ctx.translate(-310, -420);

      this._drawPart(this.imgs.front_tail, pv.tail, 0.26 + breathe * 0.04, 0, 0);
      this._drawPart(this.imgs.front_back_hair, pv.back_hair, 0.03 * breathe, 0, 0);
      this._drawPart(this.imgs.front_leg_l, pv.leg_l, 0.18, 0, -9);
      this._drawPart(this.imgs.front_leg_r, pv.leg_r, 0.12, 0, -9);
      this._drawPart(this.imgs.front_torso, pv.torso, 0, 0, 0, 1 + breathe * 0.012, 1 + breathe * 0.016);
      this._drawPart(this.imgs.front_arm_l, pv.arm_l, 0.26, 4, -2);
      this._drawPart(this.imgs.front_arm_r, pv.arm_r, -0.26, -4, -2);
      this._drawPart(this.imgs.front_head, pv.head, 0.08 + breathe * 0.018, 0, 2);
      this._drawPart(this.imgs.expr_closed, pv.head, 0.08 + breathe * 0.018, 0, 2);
      ctx.restore();
      this.texture.needsUpdate = true;
      return 0;
    }

    const fastRun = clip === 'run_happy' || clip === 'run_hurry' || clip === 'walk_fast';
    const eating = clip === 'eat_snack' || clip === 'eat_rice' || clip === 'mooncake' || kind === 'eat' || kind === 'drink';
    const dancing = clip === 'dance' || clip === 'fan' || clip === 'kite';
    const happy = dancing || clip === 'react_happy' || clip === 'idle_hum' || clip === 'run_happy' || clip === 'game';
    const shy = clip === 'react_shy' || clip === 'react_scare';
    const stretching = clip === 'stretch' || clip === 'yawn';
    const curtsy = clip === 'curtsy';
    const looking = clip === 'idle_look' || clip === 'mirror' || clip === 'brush';

    let torsoY = Math.sin(t * 2.1) * 2.2;
    let torsoRot = Math.sin(t * 1.2) * 0.01;
    let torsoSX = 1 - Math.sin(t * 2.1) * 0.005;
    let torsoSY = 1 + Math.sin(t * 2.1) * 0.009;
    let headRot = Math.sin(t * 1.35 - 0.4) * 0.028;
    let headY = torsoY * 0.9;
    let hairRot = Math.sin(t * 1.4 - 0.9) * 0.025;
    let tailRot = Math.sin(t * 2.2 - 0.6) * 0.11;
    let armLRot = Math.sin(t * 1.8) * 0.045 - 0.02;
    let armRRot = -Math.sin(t * 1.8) * 0.045 + 0.02;
    let legLRot = 0, legRRot = 0, legLY = 0, legRY = 0, legLSY = 1, legRSY = 1;
    let hopWorld = 0;

    if (walking) {
      const freq = fastRun ? 10.8 : 7.8;
      const s = Math.sin(t * freq);
      const c = Math.cos(t * freq);
      const stride = fastRun ? 1.0 : 0.65;
      torsoY = -Math.abs(s) * (10 * stride);
      torsoRot = s * 0.038 * stride;
      headRot = -s * 0.045 * stride;
      headY = torsoY - Math.abs(c) * 2.5;
      hairRot = -s * 0.055 * stride;
      tailRot = Math.sin(t * freq - 0.8) * 0.24 * stride;
      // 左右双臂反向前后摆动
      armLRot = -s * 0.34 * stride - 0.08;
      armRRot = -s * 0.34 * stride + 0.08;
      // 左右双腿真实交替抬膝迈步（抬起侧缩短透视 + 上提，落地侧伸展踏地）
      const liftL = Math.max(0, s);
      const liftR = Math.max(0, -s);
      legLY = -liftL * 15 * stride;
      legRY = -liftR * 15 * stride;
      legLSY = 1 - liftL * 0.075 * stride;
      legRSY = 1 - liftR * 0.075 * stride;
      legLRot = s * 0.09 * stride;
      legRRot = s * 0.09 * stride;
      hopWorld = Math.abs(s) * (fastRun ? 0.028 : 0.015);
    } else if (dancing) {
      const beat = Math.sin(t * 6.2);
      const half = Math.sin(t * 3.1);
      torsoY = -Math.abs(beat) * 9;
      torsoRot = half * 0.07;
      headRot = -half * 0.10;
      headY = torsoY - 2;
      hairRot = half * 0.075;
      tailRot = Math.sin(t * 6.2 - 0.6) * 0.28;
      armLRot = -0.44 + beat * 0.24;
      armRRot = 0.44 + beat * 0.24;
      legLY = -Math.max(0, half) * 12;
      legRY = -Math.max(0, -half) * 12;
      legLRot = half * 0.14;
      legRRot = half * 0.14;
      hopWorld = Math.abs(beat) * 0.022;
    } else if (eating) {
      const chew = Math.sin(t * 5.6);
      torsoY = Math.abs(chew) * -2.5;
      headRot = Math.sin(t * 2.4) * 0.055;
      headY = torsoY;
      // 双手往内收拢捧到胸前吃零食 / 捧热可可喝（Canvas2D 顺时针为正：左袖负角往内收，右袖正角往内收）
      armLRot = -0.26 - chew * 0.04;
      armRRot = 0.26 + chew * 0.04;
      tailRot = Math.sin(t * 4.4) * 0.19;
    } else if (stretching) {
      const k = 0.5 + 0.5 * Math.sin(t * 2.2);
      torsoY = -k * 6;
      torsoSY = 1 + k * 0.032;
      torsoSX = 1 - k * 0.018;
      headY = torsoY - k * 3;
      headRot = -0.05 * k;
      armLRot = -0.58 * k - 0.12;
      armRRot = 0.58 * k + 0.12;
      tailRot = -0.18 * k;
    } else if (curtsy) {
      const dip = Math.sin(Math.min(Math.PI, (t % 3.2) * 1.4));
      torsoY = dip * 9;
      headY = torsoY + dip * 3;
      headRot = dip * 0.07;
      armLRot = -dip * 0.30;
      armRRot = dip * 0.30;
      legLSY = 1 - dip * 0.05;
      legRSY = 1 - dip * 0.05;
    } else if (looking) {
      const look = Math.sin(t * 1.9);
      headRot = look * 0.11;
      torsoRot = look * 0.025;
      hairRot = look * 0.05;
      tailRot = Math.sin(t * 2.8) * 0.15;
    } else if (shy) {
      const tremb = Math.sin(t * 13.0) * 0.018;
      headRot = 0.07 + tremb;
      armLRot = 0.24;
      armRRot = -0.24;
      legLRot = -0.06;
      legRRot = 0.06;
      tailRot = 0.14;
    }

    // 按正确遮挡层级绘制：鲸鱼尾 -> 后发 -> 左右小腿鞋袜 -> 卫衣躯干百褶裙 -> 左右衣袖手 -> 头部与动态表情
    this._drawPart(this.imgs.front_tail, pv.tail, tailRot, 0, torsoY * 0.6);
    this._drawPart(this.imgs.front_back_hair, pv.back_hair, hairRot, 0, headY);
    this._drawPart(this.imgs.front_leg_l, pv.leg_l, legLRot, 0, legLY, 1, legLSY);
    this._drawPart(this.imgs.front_leg_r, pv.leg_r, legRRot, 0, legRY, 1, legRSY);
    this._drawPart(this.imgs.front_torso, pv.torso, torsoRot, 0, torsoY, torsoSX, torsoSY);
    this._drawPart(this.imgs.front_arm_l, pv.arm_l, armLRot, 0, torsoY);
    this._drawPart(this.imgs.front_arm_r, pv.arm_r, armRRot, 0, torsoY);
    this._drawPart(this.imgs.front_head, pv.head, headRot, 0, headY);

    // 面部动态表情选择
    const blink = this._blinkStage(t);
    if (clip === 'yawn') {
      this._drawPart(this.imgs.expr_closed, pv.head, headRot, 0, headY);
      this._drawPart(this.imgs.expr_mouth_o, pv.head, headRot, 0, headY);
    } else if (stretching) {
      this._drawPart(this.imgs.expr_closed, pv.head, headRot, 0, headY);
    } else if (eating) {
      const munchOpen = Math.sin(t * 6.4) > 0.15;
      if (blink === 'closed') this._drawPart(this.imgs.expr_closed, pv.head, headRot, 0, headY);
      else this._drawPart(this.imgs.expr_happy, pv.head, headRot, 0, headY);
      if (munchOpen) this._drawPart(this.imgs.expr_mouth_o, pv.head, headRot, 0, headY);
    } else if (happy || curtsy) {
      this._drawPart(this.imgs.expr_happy, pv.head, headRot, 0, headY);
    } else {
      if (blink === 'half') this._drawPart(this.imgs.expr_half, pv.head, headRot, 0, headY);
      else if (blink === 'closed') this._drawPart(this.imgs.expr_closed, pv.head, headRot, 0, headY);
      if (shy) this._drawPart(this.imgs.expr_shy, pv.head, headRot, 0, headY);
    }

    this.texture.needsUpdate = true;
    return hopWorld;
  }

  async preparePoster(clip = 'idle', view = 'front') {
    await this.ensureLoaded();
    this._time = 1.15;
    this.renderFrame({
      view,
      walking: clip === 'walk' || clip === 'walk_fast' || clip === 'run_happy' || clip === 'run_hurry',
      kind: clip,
      asleep: clip === 'sleep_in' || clip === 'sleep_loop' || clip === 'nap',
      clip,
      force: true
    });
    return true;
  }

  dispose() {
    this.texture?.dispose?.();
    this.imgs = {};
  }
}
