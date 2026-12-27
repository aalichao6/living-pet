// 圣诞鲸鱼雪花水晶球（八音盒）& 迷你圣诞树 —— 纯 Web Audio API 合成音频模块
// 零外部音频资源依赖，优雅复现瑞士钢齿八音盒（钢片拨弦泛音 + 木质共鸣箱 + 轻盈星光回声）。

const LOOKAHEAD_MS = 50;
const SCHEDULE_AHEAD_SEC = 0.15;
const START_OFFSET_SEC = 0.03;
const LOCAL_PLAY_SYNC_GRACE_MS = 3500;
const TAIL_DECAY_SEC = 2.4;

const NOTE_OFFSETS = Object.freeze({
  C: 0,
  D: 2,
  E: 4,
  F: 5,
  G: 7,
  A: 9,
  B: 11,
});

const MELODY_ALIASES = Object.freeze({
  silent_night: 'silent_night',
  '平安夜': 'silent_night',
  merry_christmas: 'merry_christmas',
  '圣诞快乐': 'merry_christmas',
  jingle_bells: 'jingle_bells',
  '铃儿响叮当': 'jingle_bells',
});

export const DEFAULT_MELODY = 'silent_night';

/**
 * 将音名（如 "G5", "F#5", "Bb4"）转换为 MIDI 音高编号。
 */
export function noteToMidi(note) {
  if (typeof note === 'number' && Number.isFinite(note)) {
    return note;
  }
  if (typeof note !== 'string') {
    throw new Error(`Invalid note: ${String(note)}`);
  }
  const match = /^([A-Ga-g])([#b]?)(-?\d)$/.exec(note.trim());
  if (!match) {
    throw new Error(`Unrecognized note name: ${note}`);
  }
  const letter = match[1].toUpperCase();
  const accidental = match[2] === '#' ? 1 : match[2] === 'b' ? -1 : 0;
  const octave = Number(match[3]);
  return (octave + 1) * 12 + NOTE_OFFSETS[letter] + accidental;
}

/**
 * MIDI 音高编号 -> 频率（Hz，A4 = 440Hz 十二平均律）。
 */
export function midiToHz(midi) {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

/**
 * 归一化曲目名（支持英文 ID 及中文别名）。
 */
export function resolveMelodyId(melodyId, fallback = DEFAULT_MELODY) {
  if (typeof melodyId === 'string') {
    const key = melodyId.trim();
    if (MELODY_ALIASES[key]) return MELODY_ALIASES[key];
    const lower = key.toLowerCase();
    if (MELODY_ALIASES[lower]) return MELODY_ALIASES[lower];
  }
  return MELODY_ALIASES[fallback] || DEFAULT_MELODY;
}

// ── 编曲辅助工具 ─────────────────────────────────────────────────────────────
// 每个事件格式: { midi, freq, beat, durBeats, timeSec, durSec, velocity, role, pan }

function buildScore(bpm, rawEvents) {
  const secPerBeat = 60 / bpm;
  let maxEndBeat = 0;

  const notes = rawEvents
    .map((ev) => {
      const midi = noteToMidi(ev.note);
      const freq = midiToHz(midi);
      const beat = ev.beat;
      const durBeats = ev.dur;
      const endBeat = beat + durBeats;
      if (endBeat > maxEndBeat) maxEndBeat = endBeat;
      return Object.freeze({
        note: ev.note,
        midi,
        freq,
        beat,
        durBeats,
        timeSec: beat * secPerBeat,
        durSec: durBeats * secPerBeat,
        velocity: ev.vel ?? 0.85,
        role: ev.role || 'melody',
        pan: ev.pan ?? 0,
      });
    })
    .sort((a, b) => a.timeSec - b.timeSec || a.midi - b.midi);

  const rawDurationSec = maxEndBeat * secPerBeat + TAIL_DECAY_SEC;
  const durationSec = Math.round(rawDurationSec * 10) / 10;

  return Object.freeze({
    bpm,
    secPerBeat,
    totalBeats: maxEndBeat,
    durationSec,
    notes: Object.freeze(notes),
  });
}

function addLine(events, list, { role = 'melody', vel = 0.92, pan = 0.08 } = {}) {
  for (const item of list) {
    const [note, beat, dur, customVel] = item;
    events.push({
      note,
      beat,
      dur,
      vel: customVel ?? vel,
      role,
      pan,
    });
  }
}

function addArpPattern(events, startBeat, notes, stepBeats, { vel = 0.4, role = 'arp', pan = -0.14 } = {}) {
  for (let i = 0; i < notes.length; i += 1) {
    const n = notes[i];
    if (!n) continue;
    // 强拍略暖，弱拍更轻盈，像真正的八音盒摇篮曲伴奏
    const accent = i === 0 ? 1.08 : i % 3 === 0 ? 1.0 : 0.88;
    events.push({
      note: n,
      beat: startBeat + i * stepBeats,
      dur: stepBeats * 2.2,
      vel: vel * accent,
      role,
      pan: pan + (i % 2 === 0 ? -0.04 : 0.04),
    });
  }
}

// ── 1. 《平安夜》Silent Night (C 大调 · 6/8 摇篮曲 · BPM 78) ────────────────
// 1 小节 6/8 = 3.0 个四分拍；完整一段主歌 + 星光八音盒尾奏
function composeSilentNight() {
  const ev = [];

  // 主旋律 (G5–F6，晶莹清澈的八音盒音域)
  addLine(ev, [
    // Bar 1 (0–3): 平安夜 (C)
    ['G5', 0.0, 0.75, 0.92], ['A5', 0.75, 0.25, 0.82], ['G5', 1.0, 0.5, 0.86], ['E5', 1.5, 1.5, 0.90],
    // Bar 2 (3–6): 圣善夜 (C)
    ['G5', 3.0, 0.75, 0.90], ['A5', 3.75, 0.25, 0.80], ['G5', 4.0, 0.5, 0.84], ['E5', 4.5, 1.5, 0.88],
    // Bar 3 (6–9): 万暗中 (G7)
    ['D6', 6.0, 1.0, 0.96], ['D6', 7.0, 0.5, 0.86], ['B5', 7.5, 1.5, 0.90],
    // Bar 4 (9–12): 光华射 (C)
    ['C6', 9.0, 1.0, 0.94], ['C6', 10.0, 0.5, 0.84], ['G5', 10.5, 1.5, 0.88],
    // Bar 5 (12–15): 照着圣母也 (F)
    ['A5', 12.0, 1.0, 0.92], ['A5', 13.0, 0.5, 0.84],
    ['C6', 13.5, 0.75, 0.94], ['B5', 14.25, 0.25, 0.82], ['A5', 14.5, 0.5, 0.86],
    // Bar 6 (15–18): 照着圣婴 (C)
    ['G5', 15.0, 0.75, 0.90], ['A5', 15.75, 0.25, 0.80], ['G5', 16.0, 0.5, 0.84], ['E5', 16.5, 1.5, 0.88],
    // Bar 7 (18–21): 多少慈祥也 (F)
    ['A5', 18.0, 1.0, 0.93], ['A5', 19.0, 0.5, 0.85],
    ['C6', 19.5, 0.75, 0.95], ['B5', 20.25, 0.25, 0.83], ['A5', 20.5, 0.5, 0.87],
    // Bar 8 (21–24): 多少天真 (C)
    ['G5', 21.0, 0.75, 0.90], ['A5', 21.75, 0.25, 0.80], ['G5', 22.0, 0.5, 0.84], ['E5', 22.5, 1.5, 0.88],
    // Bar 9 (24–27): 静享天赐安 (G7)
    ['D6', 24.0, 1.0, 0.96], ['D6', 25.0, 0.5, 0.88],
    ['F6', 25.5, 0.75, 1.00], ['D6', 26.25, 0.25, 0.86], ['B5', 26.5, 0.5, 0.88],
    // Bar 10 (27–30): 眠—— (C)
    ['C6', 27.0, 1.5, 0.96], ['E6', 28.5, 1.5, 0.98],
    // Bar 11 (30–33): 静享天赐安眠 (C/G -> G7)
    ['C6', 30.0, 0.5, 0.90], ['G5', 30.5, 0.5, 0.85], ['E5', 31.0, 0.5, 0.82],
    ['G5', 31.5, 0.75, 0.88], ['F5', 32.25, 0.25, 0.78], ['D5', 32.5, 0.5, 0.80],
    // Bar 12 (33–36): 落音 (C)
    ['C5', 33.0, 3.0, 0.90],
  ], { role: 'melody', pan: 0.1 });

  // 柔美三度/六度铃铛和声（点缀长音，不抢主旋律）
  addLine(ev, [
    ['E5', 0.0, 0.75, 0.44], ['C5', 1.5, 1.5, 0.42],
    ['E5', 3.0, 0.75, 0.42], ['C5', 4.5, 1.5, 0.40],
    ['F5', 6.0, 1.0, 0.44], ['G5', 7.5, 1.5, 0.44],
    ['E5', 9.0, 1.0, 0.44], ['E5', 10.5, 1.5, 0.42],
    ['F5', 12.0, 1.0, 0.45], ['A5', 13.5, 0.75, 0.44],
    ['E5', 15.0, 0.75, 0.42], ['C5', 16.5, 1.5, 0.42],
    ['F5', 18.0, 1.0, 0.45], ['A5', 19.5, 0.75, 0.44],
    ['E5', 21.0, 0.75, 0.42], ['C5', 22.5, 1.5, 0.42],
    ['B5', 24.0, 1.0, 0.46], ['D6', 25.5, 0.75, 0.46],
    ['E5', 27.0, 1.5, 0.48], ['G5', 28.5, 1.5, 0.50],
    ['E5', 33.0, 2.5, 0.46],
  ], { role: 'harmony', pan: 0.22 });

  // 轻柔 6/8 八音盒滚奏低音分解和弦
  const arps = [
    [0.0,  ['C4', 'G4', 'C5', 'C4', 'G4', 'C5']],
    [3.0,  ['C4', 'G4', 'C5', 'G4', 'C5', 'G4']],
    [6.0,  ['G3', 'D4', 'B4', 'G4', 'D5', 'F5']],
    [9.0,  ['C4', 'G4', 'C5', 'C4', 'G4', 'C5']],
    [12.0, ['F4', 'C5', 'F5', 'F4', 'C5', 'F5']],
    [15.0, ['C4', 'G4', 'C5', 'C4', 'G4', 'C5']],
    [18.0, ['F4', 'A4', 'C5', 'F4', 'C5', 'F5']],
    [21.0, ['C4', 'G4', 'C5', 'C4', 'G4', 'C5']],
    [24.0, ['G3', 'D4', 'B4', 'G4', 'B4', 'F5']],
    [27.0, ['C4', 'G4', 'C5', 'C4', 'G4', 'C5']],
    [30.0, ['G3', 'E4', 'C5', 'G3', 'D4', 'B4']],
  ];
  for (const [beat, chord] of arps) {
    addArpPattern(ev, beat, chord, 0.5, { vel: 0.37, role: 'arp', pan: -0.18 });
  }

  // Bar 12–13 尾奏：轻盈渐慢的雪花星光上行分解和弦，收束在夜空高音 C6
  addLine(ev, [
    ['C4', 33.0, 2.5, 0.42],
    ['G4', 33.5, 2.0, 0.38],
    ['E5', 34.0, 2.0, 0.42],
    ['G5', 34.5, 2.0, 0.46],
    ['C6', 35.0, 2.2, 0.54],
    ['E6', 35.65, 2.2, 0.48],
    ['G6', 36.35, 2.4, 0.40],
    ['C6', 37.2, 2.6, 0.52],
  ], { role: 'sparkle', pan: 0.16 });

  return buildScore(78, ev);
}

// ── 2. 《圣诞快乐》We Wish You a Merry Christmas (G 大调 · 3/4 圆舞曲 · BPM 108) ─
// 结构: 弱起 + A 段 + B 段 ("Good tidings we bring") + 铃铛闪烁 A' 段 + 璀璨尾音
function composeMerryChristmas() {
  const ev = [];

  function addSectionA(offset, { sparkle = false } = {}) {
    // 8 bars (24 beats): offset .. offset + 24
    const boost = sparkle ? 0.03 : 0;
    addLine(ev, [
      // Bar 1 (G)
      ['G5', offset + 0, 1.0, 0.92 + boost],
      ['G5', offset + 1, 0.5, 0.84], ['A5', offset + 1.5, 0.5, 0.86],
      ['G5', offset + 2, 0.5, 0.84], ['F#5', offset + 2.5, 0.5, 0.84],
      // Bar 2 (C)
      ['E5', offset + 3, 1.0, 0.90], ['E5', offset + 4, 1.0, 0.84], ['E5', offset + 5, 1.0, 0.86],
      // Bar 3 (A7)
      ['A5', offset + 6, 1.0, 0.94 + boost],
      ['A5', offset + 7, 0.5, 0.86], ['B5', offset + 7.5, 0.5, 0.88],
      ['A5', offset + 8, 0.5, 0.86], ['G5', offset + 8.5, 0.5, 0.86],
      // Bar 4 (D)
      ['F#5', offset + 9, 1.0, 0.90], ['D5', offset + 10, 1.0, 0.84], ['D5', offset + 11, 1.0, 0.86],
      // Bar 5 (B7)
      ['B5', offset + 12, 1.0, 0.96 + boost],
      ['B5', offset + 13, 0.5, 0.88], ['C6', offset + 13.5, 0.5, 0.92],
      ['B5', offset + 14, 0.5, 0.88], ['A5', offset + 14.5, 0.5, 0.88],
      // Bar 6 (Em)
      ['G5', offset + 15, 1.0, 0.92], ['E5', offset + 16, 1.0, 0.86],
      ['D5', offset + 17, 0.5, 0.82], ['D5', offset + 17.5, 0.5, 0.84],
      // Bar 7 (C -> D7)
      ['E5', offset + 18, 1.0, 0.90], ['A5', offset + 19, 1.0, 0.92], ['F#5', offset + 20, 1.0, 0.92],
      // Bar 8 (G)
      ['G5', offset + 21, 2.0, 0.96],
    ], { role: 'melody', pan: 0.1 });

    // 轻快 3/4 音乐盒华尔兹伴奏
    const waltz = [
      [0,  ['G4', 'B4', 'D5']],
      [3,  ['C4', 'G4', 'C5']],
      [6,  ['A4', 'C#5', 'E5']],
      [9,  ['D4', 'A4', 'D5']],
      [12, ['B4', 'D#5', 'F#5']],
      [15, ['E4', 'B4', 'E5']],
      [18, ['C4', 'A4', 'D4']],
      [21, ['G4', 'D5', 'B4']],
    ];
    for (const [b, tri] of waltz) {
      addArpPattern(ev, offset + b, tri, 1.0, { vel: 0.39, role: 'arp', pan: -0.16 });
    }

    // 灵动小铃铛和声（A' 段升级为高八度星光铃铛点缀！）
    if (sparkle) {
      addLine(ev, [
        ['B5', offset + 0, 1.0, 0.45], ['D6', offset + 1, 0.5, 0.42],
        ['G5', offset + 3, 1.0, 0.42], ['C6', offset + 4, 1.0, 0.42],
        ['C#6', offset + 6, 1.0, 0.44], ['E6', offset + 7, 0.5, 0.42],
        ['A5', offset + 9, 1.0, 0.42], ['D6', offset + 10, 1.0, 0.42],
        ['D#6', offset + 12, 1.0, 0.45], ['F#6', offset + 13.5, 0.5, 0.44],
        ['B5', offset + 15, 1.0, 0.44], ['E6', offset + 16, 1.0, 0.42],
        ['C6', offset + 18, 1.0, 0.44], ['D6', offset + 19, 1.0, 0.45], ['A5', offset + 20, 1.0, 0.45],
        ['B5', offset + 21, 2.0, 0.50], ['D6', offset + 21.5, 1.5, 0.46],
      ], { role: 'harmony', pan: 0.24 });
    } else {
      addLine(ev, [
        ['D5', offset + 0, 1.0, 0.40],
        ['C5', offset + 3, 1.0, 0.38],
        ['E5', offset + 6, 1.0, 0.40],
        ['A4', offset + 9, 1.0, 0.38],
        ['F#5', offset + 12, 1.0, 0.40],
        ['B4', offset + 15, 1.0, 0.38],
        ['C5', offset + 18, 1.0, 0.40], ['D5', offset + 20, 1.0, 0.40],
        ['B4', offset + 21, 2.0, 0.42],
      ], { role: 'harmony', pan: 0.2 });
    }
  }

  // 弱起拍 "We"
  addLine(ev, [['D5', 0.0, 1.0, 0.84]], { role: 'melody', pan: 0.1 });

  // A 段 (beats 1..24)
  addSectionA(1.0, { sparkle: false });

  // 过渡弱起 "Good" (beat 24)
  addLine(ev, [['D5', 24.0, 1.0, 0.84]], { role: 'melody', pan: 0.1 });

  // B 段: "Good tidings we bring to you and your kin..." (beats 25..48)
  addLine(ev, [
    // Bar 9 (G)
    ['G5', 25.0, 1.0, 0.92], ['G5', 26.0, 1.0, 0.88], ['G5', 27.0, 1.0, 0.88],
    // Bar 10 (D)
    ['F#5', 28.0, 2.0, 0.90], ['F#5', 30.0, 1.0, 0.86],
    // Bar 11 (Em -> D)
    ['G5', 31.0, 1.0, 0.90], ['F#5', 32.0, 1.0, 0.88], ['E5', 33.0, 1.0, 0.86],
    // Bar 12 (D)
    ['D5', 34.0, 2.0, 0.88], ['A5', 36.0, 1.0, 0.90],
    // Bar 13 (G)
    ['B5', 37.0, 1.0, 0.94], ['A5', 38.0, 1.0, 0.90], ['G5', 39.0, 1.0, 0.88],
    // Bar 14 (D)
    ['D6', 40.0, 1.0, 0.98], ['D5', 41.0, 1.0, 0.86],
    ['D5', 42.0, 0.5, 0.82], ['D5', 42.5, 0.5, 0.84],
    // Bar 15 (C -> D7)
    ['E5', 43.0, 1.0, 0.90], ['A5', 44.0, 1.0, 0.92], ['F#5', 45.0, 1.0, 0.92],
    // Bar 16 (G)
    ['G5', 46.0, 2.0, 0.96],
  ], { role: 'melody', pan: 0.1 });

  const bWaltz = [
    [25, ['G4', 'B4', 'D5']],
    [28, ['D4', 'A4', 'D5']],
    [31, ['E4', 'B4', 'G4']],
    [34, ['D4', 'A4', 'F#4']],
    [37, ['G4', 'D5', 'B4']],
    [40, ['D4', 'A4', 'F#5']],
    [43, ['C4', 'A4', 'D4']],
    [46, ['G4', 'D5', 'B4']],
  ];
  for (const [b, tri] of bWaltz) {
    addArpPattern(ev, b, tri, 1.0, { vel: 0.38, role: 'arp', pan: -0.16 });
  }
  addLine(ev, [
    ['B4', 25.0, 1.0, 0.40], ['D5', 26.0, 1.0, 0.38], ['B4', 27.0, 1.0, 0.38],
    ['A4', 28.0, 2.0, 0.40],
    ['B4', 31.0, 1.0, 0.38], ['A4', 32.0, 1.0, 0.38], ['G4', 33.0, 1.0, 0.38],
    ['F#4', 34.0, 2.0, 0.40],
    ['D5', 37.0, 1.0, 0.42], ['C5', 38.0, 1.0, 0.40], ['B4', 39.0, 1.0, 0.40],
    ['F#5', 40.0, 1.0, 0.44],
    ['C5', 43.0, 1.0, 0.40], ['D5', 45.0, 1.0, 0.42],
    ['B4', 46.0, 2.0, 0.44],
  ], { role: 'harmony', pan: 0.2 });

  // 过渡弱起 "We" (beat 48) -> 星光闪烁 A' 段 (beats 49..72)
  addLine(ev, [['D5', 48.0, 1.0, 0.86]], { role: 'melody', pan: 0.1 });
  addSectionA(49.0, { sparkle: true });

  // 晶莹圣诞铃尾奏 (beats 72..75.5)
  addLine(ev, [
    ['B5', 72.0, 1.5, 0.48],
    ['D6', 72.55, 1.8, 0.52],
    ['G6', 73.25, 2.4, 0.56],
  ], { role: 'sparkle', pan: 0.18 });

  return buildScore(108, ev);
}

// ── 3. 《铃儿响叮当》Jingle Bells (F 大调 · 4/4 柔和摇篮八音盒版 · BPM 118) ──
// 16 小节经典副歌 + 温柔摇篮曲阿尔贝蒂分解和弦 + 高音星光铃铛尾奏
function composeJingleBells() {
  const ev = [];

  // 第一遍副歌前半 (Bars 1–8, beats 0..32)
  addLine(ev, [
    // Bar 1 (F)
    ['A5', 0, 1.0, 0.90], ['A5', 1, 1.0, 0.86], ['A5', 2, 2.0, 0.92],
    // Bar 2 (F)
    ['A5', 4, 1.0, 0.90], ['A5', 5, 1.0, 0.86], ['A5', 6, 2.0, 0.92],
    // Bar 3 (F)
    ['A5', 8, 1.0, 0.92], ['C6', 9, 1.0, 0.96], ['F5', 10, 1.5, 0.88], ['G5', 11.5, 0.5, 0.84],
    // Bar 4 (F)
    ['A5', 12, 4.0, 0.94],
    // Bar 5 (Bb)
    ['Bb5', 16, 1.0, 0.92], ['Bb5', 17, 1.0, 0.88], ['Bb5', 18, 1.5, 0.92], ['Bb5', 19.5, 0.5, 0.84],
    // Bar 6 (F)
    ['Bb5', 20, 1.0, 0.90], ['A5', 21, 1.0, 0.88], ['A5', 22, 1.0, 0.86],
    ['A5', 23, 0.5, 0.82], ['A5', 23.5, 0.5, 0.84],
    // Bar 7 (G7)
    ['A5', 24, 1.0, 0.90], ['G5', 25, 1.0, 0.88], ['G5', 26, 1.0, 0.86], ['A5', 27, 1.0, 0.90],
    // Bar 8 (C7)
    ['G5', 28, 2.0, 0.90], ['C6', 30, 2.0, 0.94],

    // 副歌后半 (Bars 9–16, beats 32..64) —— 更明亮甜美的八音盒花音
    // Bar 9 (F)
    ['A5', 32, 1.0, 0.92], ['A5', 33, 1.0, 0.88], ['A5', 34, 2.0, 0.94],
    // Bar 10 (F)
    ['A5', 36, 1.0, 0.92], ['A5', 37, 1.0, 0.88], ['A5', 38, 2.0, 0.94],
    // Bar 11 (F)
    ['A5', 40, 1.0, 0.94], ['C6', 41, 1.0, 0.98], ['F5', 42, 1.5, 0.90], ['G5', 43.5, 0.5, 0.86],
    // Bar 12 (F)
    ['A5', 44, 4.0, 0.96],
    // Bar 13 (Bb)
    ['Bb5', 48, 1.0, 0.94], ['Bb5', 49, 1.0, 0.90], ['Bb5', 50, 1.5, 0.94], ['Bb5', 51.5, 0.5, 0.86],
    // Bar 14 (F)
    ['Bb5', 52, 1.0, 0.92], ['A5', 53, 1.0, 0.90], ['A5', 54, 1.0, 0.88],
    ['A5', 55, 0.5, 0.84], ['A5', 55.5, 0.5, 0.86],
    // Bar 15 (C7)
    ['C6', 56, 1.0, 0.96], ['C6', 57, 1.0, 0.92], ['Bb5', 58, 1.0, 0.92], ['G5', 59, 1.0, 0.90],
    // Bar 16 (F)
    ['F5', 60, 4.0, 0.94],
  ], { role: 'melody', pan: 0.1 });

  // 柔和摇篮八音盒分解伴奏（每小节 8 个八分音符，像摇篮轻轻晃动）
  const F_ARP  = ['F4', 'C5', 'A4', 'C5', 'F4', 'C5', 'A4', 'C5'];
  const BB_ARP = ['Bb3', 'F4', 'D5', 'F4', 'Bb3', 'F4', 'D5', 'F4'];
  const G7_ARP = ['G3', 'D4', 'B4', 'D4', 'G4', 'B4', 'D5', 'F5'];
  const C7_ARP = ['C4', 'G4', 'Bb4', 'G4', 'C4', 'G4', 'E5', 'Bb4'];

  const barArps = [
    [0,  F_ARP], [4,  F_ARP], [8,  F_ARP], [12, F_ARP],
    [16, BB_ARP], [20, F_ARP], [24, G7_ARP], [28, C7_ARP],
    [32, F_ARP], [36, F_ARP], [40, F_ARP], [44, F_ARP],
    [48, BB_ARP], [52, F_ARP], [56, C7_ARP], [60, ['F4', 'C5', 'A4', 'C5', 'F5', 'A5', null, null]],
  ];
  for (const [beat, pattern] of barArps) {
    addArpPattern(ev, beat, pattern, 0.5, { vel: 0.36, role: 'arp', pan: -0.16 });
  }

  // 铃铛星光点缀与第二遍高音和声
  addLine(ev, [
    // Bar 4 & Bar 8 间奏小铃铛花音
    ['C6', 14.0, 0.5, 0.46], ['F6', 14.5, 0.5, 0.44], ['C6', 15.0, 0.5, 0.42], ['A5', 15.5, 0.5, 0.40],
    ['E5', 28.0, 2.0, 0.42], ['G5', 30.0, 2.0, 0.44],
    // Bars 9–16 温柔三度/六度和声 + 晶莹雪花高音花饰
    ['F5', 32, 1.0, 0.42], ['F5', 34, 2.0, 0.44],
    ['F5', 36, 1.0, 0.42], ['F5', 38, 2.0, 0.44],
    ['F5', 40, 1.0, 0.44], ['A5', 41, 1.0, 0.46],
    ['C6', 44, 2.0, 0.46],
    ['C6', 46.0, 0.5, 0.48], ['F6', 46.5, 0.5, 0.48], ['E6', 47.0, 0.5, 0.44], ['C6', 47.5, 0.5, 0.44],
    ['D5', 48, 1.0, 0.44], ['F5', 50, 1.5, 0.44],
    ['F5', 52, 1.0, 0.42], ['C6', 54, 1.0, 0.44],
    ['E5', 56, 1.0, 0.44], ['G5', 57, 1.0, 0.44], ['E5', 58, 1.0, 0.44], ['C5', 59, 1.0, 0.42],
    ['A5', 60, 3.0, 0.46],
  ], { role: 'harmony', pan: 0.22 });

  // 梦幻雪花尾奏（Fmaj9 渐弱星光，安然入梦）
  addLine(ev, [
    ['C6', 63.0, 2.0, 0.50],
    ['F6', 64.0, 2.2, 0.52],
    ['G6', 65.0, 2.2, 0.44],
    ['F6', 66.2, 2.8, 0.50],
  ], { role: 'sparkle', pan: 0.14 });

  return buildScore(118, ev);
}

const SCORES = Object.freeze({
  silent_night: composeSilentNight(),
  merry_christmas: composeMerryChristmas(),
  jingle_bells: composeJingleBells(),
});

export const MELODIES = Object.freeze({
  silent_night: Object.freeze({
    id: 'silent_night',
    label: '平安夜',
    bpm: SCORES.silent_night.bpm,
    durationSec: SCORES.silent_night.durationSec,
  }),
  merry_christmas: Object.freeze({
    id: 'merry_christmas',
    label: '圣诞快乐',
    bpm: SCORES.merry_christmas.bpm,
    durationSec: SCORES.merry_christmas.durationSec,
  }),
  jingle_bells: Object.freeze({
    id: 'jingle_bells',
    label: '铃儿响叮当',
    bpm: SCORES.jingle_bells.bpm,
    durationSec: SCORES.jingle_bells.durationSec,
  }),
});

/**
 * 读取只读乐谱数据（用于调试与自动化校验）。
 */
export function getMelodyScore(melodyId) {
  const id = resolveMelodyId(melodyId);
  return SCORES[id];
}

// ── 安全连接与节点工具 ──────────────────────────────────────────────────────

function safeDisconnect(node) {
  if (!node) return;
  try {
    node.disconnect();
  } catch { /* 节点已断开或实现不支持 */ }
}

function safeStop(node, when) {
  if (!node || typeof node.stop !== 'function') return;
  try {
    if (Number.isFinite(when)) {
      node.stop(Math.max(0, when));
    } else {
      node.stop();
    }
  } catch { /* 尚未启动或已停止 */ }
}

function createNoiseBuffer(ctx, durationSec = 0.25) {
  if (typeof ctx.createBuffer !== 'function') return null;
  try {
    const sampleRate = Math.max(8000, Number(ctx.sampleRate) || 44100);
    const length = Math.max(64, Math.floor(sampleRate * durationSec));
    const buffer = ctx.createBuffer(1, length, sampleRate);
    const data = buffer.getChannelData?.(0);
    if (!data) return null;
    // 确定性伪随机白噪，保证声色纯净且跨环境稳定
    let seed = 0x20261225;
    for (let i = 0; i < length; i += 1) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      data[i] = (seed / 0xffffffff) * 2 - 1;
    }
    return buffer;
  } catch {
    return null;
  }
}

function normalizeTreeMode(mode) {
  if (mode === false || mode === 0) return 'off';
  const raw = String(mode ?? 'twinkle').trim().toLowerCase();
  if (raw === 'off' || raw === '关' || raw === '关灯' || raw === '已关灯') return 'off';
  if (raw === 'steady' || raw === '常亮' || raw === '暖光' || raw === '暖光常亮' || raw === 'on' || raw === '开') {
    return 'steady';
  }
  return 'twinkle';
}

// ── 主音频引擎工厂 ──────────────────────────────────────────────────────────

export function createChristmasAudio({
  getAudioCtx = () => null,
  isSoundOn = () => true,
  onEnded = null,
} = {}) {
  let disposed = false;
  let playing = false;
  let activeMelodyId = null;
  let activeScore = null;
  let noteIndex = 0;
  let playbackStartTime = 0;
  let playbackEndTime = 0;
  let schedulerTimer = null;
  let activeRunId = 0;

  // syncState 幂等防抖状态
  let lastSyncedPlaying = null;
  let lastSyncedMelody = null;
  let lastSyncedWoundAt = 0;
  let lastLocalPlayAt = 0;
  let lastLocalPlayMelody = null;

  // AudioContext 绑定的主输出链路
  let graphCtx = null;
  let masterInput = null;
  let masterGain = null;
  let compressor = null;
  let sfxBus = null;
  let noiseBuffer = null;

  // 每次播放独享的八音盒共鸣箱 + 回声子总线（stop 时立刻整体断开，杜绝尾音残留）
  let melodyChain = null;

  // 活跃节点追踪（确保 stop/mute/dispose 零残留、零泄漏）
  const melodyNodes = new Set();
  const sfxNodes = new Set();

  function checkSoundOn() {
    if (disposed) return false;
    try {
      return Boolean(isSoundOn());
    } catch {
      return false;
    }
  }

  function acquireCtx() {
    if (disposed) return null;
    let ctx = null;
    try {
      ctx = getAudioCtx();
    } catch {
      return null;
    }
    if (!ctx || ctx.state === 'closed') return null;
    if (typeof ctx.createOscillator !== 'function' || typeof ctx.createGain !== 'function') {
      return null;
    }
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      try {
        const p = ctx.resume();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch { /* 忽略自动播放限制 */ }
    }
    return ctx;
  }

  function teardownMasterGraph() {
    safeDisconnect(sfxBus);
    safeDisconnect(masterInput);
    safeDisconnect(masterGain);
    safeDisconnect(compressor);
    sfxBus = null;
    masterInput = null;
    masterGain = null;
    compressor = null;
    noiseBuffer = null;
    graphCtx = null;
  }

  function ensureMasterGraph(ctx) {
    if (graphCtx === ctx && masterInput && masterGain) {
      return true;
    }
    teardownMasterGraph();
    try {
      masterInput = ctx.createGain();
      masterInput.gain.setValueAtTime(1.0, Math.max(0, Number(ctx.currentTime) || 0));

      masterGain = ctx.createGain();
      masterGain.gain.setValueAtTime(0.82, Math.max(0, Number(ctx.currentTime) || 0));

      // 主总线软压缩限幅器：多声部和弦叠加绝不削波破音
      if (typeof ctx.createDynamicsCompressor === 'function') {
        compressor = ctx.createDynamicsCompressor();
        const now = Math.max(0, Number(ctx.currentTime) || 0);
        compressor.threshold?.setValueAtTime?.(-14, now);
        compressor.knee?.setValueAtTime?.(18, now);
        compressor.ratio?.setValueAtTime?.(4, now);
        compressor.attack?.setValueAtTime?.(0.004, now);
        compressor.release?.setValueAtTime?.(0.14, now);
        masterInput.connect(masterGain);
        masterGain.connect(compressor);
        compressor.connect(ctx.destination);
      } else {
        masterInput.connect(masterGain);
        masterGain.connect(ctx.destination);
      }

      sfxBus = ctx.createGain();
      sfxBus.gain.setValueAtTime(1.0, Math.max(0, Number(ctx.currentTime) || 0));
      sfxBus.connect(masterInput);

      noiseBuffer = createNoiseBuffer(ctx, 0.45);
      graphCtx = ctx;
      return true;
    } catch {
      teardownMasterGraph();
      return false;
    }
  }

  function teardownMelodyChain() {
    if (!melodyChain) return;
    for (const node of melodyChain.allNodes) {
      safeDisconnect(node);
    }
    melodyChain = null;
  }

  /**
   * 创建八音盒专属音色总线：
   * - 木质共鸣箱滤波（peaking 420Hz 温暖腔体 + lowpass 5600Hz 柔和去除刺耳高频）
   * - 精致立体声/星光回声（delay 0.24s, wet 0.18, feedback 0.26 经 3200Hz 柔和低通）
   */
  function createMelodyChain(ctx) {
    teardownMelodyChain();
    const now = Math.max(0, Number(ctx.currentTime) || 0);
    const allNodes = [];
    const input = ctx.createGain();
    input.gain.setValueAtTime(1.0, now);
    allNodes.push(input);

    let dryTail = input;

    if (typeof ctx.createBiquadFilter === 'function') {
      const woodBody = ctx.createBiquadFilter();
      woodBody.type = 'peaking';
      woodBody.frequency?.setValueAtTime?.(420, now);
      woodBody.Q?.setValueAtTime?.(1.1, now);
      woodBody.gain?.setValueAtTime?.(2.4, now);

      const woodLPF = ctx.createBiquadFilter();
      woodLPF.type = 'lowpass';
      woodLPF.frequency?.setValueAtTime?.(5600, now);
      woodLPF.Q?.setValueAtTime?.(0.65, now);

      dryTail.connect(woodBody);
      woodBody.connect(woodLPF);
      dryTail = woodLPF;
      allNodes.push(woodBody, woodLPF);
    }

    dryTail.connect(masterInput);

    // 柔和星光回声（0.24s 反馈延迟，湿声 0.18）
    if (typeof ctx.createDelay === 'function') {
      const delay = ctx.createDelay(1.0);
      delay.delayTime?.setValueAtTime?.(0.24, now);

      const feedback = ctx.createGain();
      feedback.gain.setValueAtTime(0.26, now);

      const wet = ctx.createGain();
      wet.gain.setValueAtTime(0.18, now);

      allNodes.push(delay, feedback, wet);

      if (typeof ctx.createBiquadFilter === 'function') {
        const echoLPF = ctx.createBiquadFilter();
        echoLPF.type = 'lowpass';
        echoLPF.frequency?.setValueAtTime?.(3100, now);
        echoLPF.Q?.setValueAtTime?.(0.7, now);
        allNodes.push(echoLPF);

        dryTail.connect(delay);
        delay.connect(echoLPF);
        echoLPF.connect(feedback);
        feedback.connect(delay);
        echoLPF.connect(wet);
        wet.connect(masterInput);
      } else {
        dryTail.connect(delay);
        delay.connect(feedback);
        feedback.connect(delay);
        delay.connect(wet);
        wet.connect(masterInput);
      }
    }

    melodyChain = { input, allNodes };
    return melodyChain;
  }

  function stopTrackedNodes(nodeSet, ctx) {
    const now = Math.max(0, Number(ctx?.currentTime) || 0);
    for (const node of nodeSet) {
      safeStop(node, now);
      safeDisconnect(node);
    }
    nodeSet.clear();
  }

  function clearScheduler() {
    if (schedulerTimer !== null) {
      clearInterval(schedulerTimer);
      schedulerTimer = null;
    }
  }

  function stopMelodyOnly() {
    activeRunId += 1;
    clearScheduler();
    playing = false;
    activeMelodyId = null;
    activeScore = null;
    noteIndex = 0;
    playbackStartTime = 0;
    playbackEndTime = 0;
    stopTrackedNodes(melodyNodes, graphCtx);
    teardownMelodyChain();
  }

  /**
   * 合成单颗八音盒钢齿拨弦音：
   * - 纯净正弦基频 + 2.004x / 3.012x / 5.404x 钢片微非谐泛音
   * - ~3ms 极快金属拨片起音 + 自然两段式指数铃声衰减
   */
  function triggerMusicBoxTine(ctx, dest, nodeSet, {
    freq,
    startTime,
    velocity = 0.85,
    durSec = 0.6,
    role = 'melody',
    pan = 0,
  }) {
    if (!Number.isFinite(freq) || freq < 20 || freq > 18000) return;
    if (!Number.isFinite(startTime) || startTime < 0) return;

    const now = Math.max(0, Number(ctx.currentTime) || 0);
    const t0 = Math.max(now, startTime);
    const attack = 0.003; // 3ms 钢齿瞬态拨击
    // 低音钢片余韵更长，高音钢片更清脆短促
    const pitchScale = Math.pow(523.25 / Math.max(130, freq), 0.34);
    const baseDecay = role === 'sparkle' ? 2.1 : role === 'melody' ? 1.85 : 1.45;
    const decaySec = Math.max(0.45, Math.min(2.8, baseDecay * pitchScale + durSec * 0.25));
    const stopAt = t0 + decaySec + 0.04;

    const peak = Math.max(0.002, Math.min(0.22, 0.165 * velocity));
    const voiceNodes = [];

    // 可选轻柔声像微偏，赋予水晶球八音盒空间感
    let voiceDest = dest;
    if (pan !== 0 && typeof ctx.createStereoPanner === 'function') {
      const panner = ctx.createStereoPanner();
      panner.pan?.setValueAtTime?.(Math.max(-0.5, Math.min(0.5, pan)), t0);
      panner.connect(dest);
      voiceDest = panner;
      voiceNodes.push(panner);
    }

    // 钢片四层泛音配方（基频 + 2.004x + 3.012x + 5.404x 金属拨击泛音）
    const highRollOff = freq > 1100 ? 0.65 : 1.0;
    const partials = [
      { ratio: 1.0,   amp: 1.0,                   decay: decaySec,                 midDrop: 0.54 },
      { ratio: 2.004, amp: 0.16 * highRollOff,    decay: decaySec * 0.42,          midDrop: 0.38 },
      { ratio: 3.012, amp: 0.065 * highRollOff,   decay: decaySec * 0.22,          midDrop: 0.28 },
      { ratio: 5.404, amp: 0.034 * highRollOff,   decay: Math.min(0.14, decaySec * 0.09), midDrop: 0.22 },
    ];

    const nyquistSafe = Math.min(16500, (Number(ctx.sampleRate) || 44100) * 0.45);
    let primaryOsc = null;
    for (let i = 0; i < partials.length; i += 1) {
      const p = partials[i];
      const pFreq = freq * p.ratio;
      if (!Number.isFinite(pFreq) || pFreq >= nyquistSafe) continue;

      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(pFreq, t0);

      const pPeak = Math.max(0.0004, peak * p.amp);
      const tAttack = t0 + attack;
      const pDecay = Math.max(0.05, p.decay);
      const tMid = tAttack + Math.min(0.12, pDecay * 0.25);
      const tEnd = tAttack + pDecay;

      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.linearRampToValueAtTime(pPeak, tAttack);
      gain.gain.exponentialRampToValueAtTime(Math.max(0.0002, pPeak * p.midDrop), tMid);
      gain.gain.exponentialRampToValueAtTime(0.0001, tEnd);

      osc.connect(gain);
      gain.connect(voiceDest);

      osc.start(t0);
      osc.stop(tEnd + 0.025);

      voiceNodes.push(osc, gain);
      if (i === 0) primaryOsc = osc;
    }

    for (const node of voiceNodes) {
      nodeSet.add(node);
    }

    if (primaryOsc) {
      primaryOsc.onended = () => {
        for (const node of voiceNodes) {
          safeDisconnect(node);
          nodeSet.delete(node);
        }
      };
    }

    return stopAt;
  }

  // ── 固定间隔前瞻调度器（50ms 轮询，提前 150ms 排程，零漂移）────────────────

  function scheduleAhead(runId) {
    if (disposed || !playing || runId !== activeRunId) {
      clearScheduler();
      return;
    }
    if (!checkSoundOn()) {
      stop();
      return;
    }
    const ctx = acquireCtx();
    if (!ctx || !melodyChain || !activeScore) {
      stopMelodyOnly();
      return;
    }

    const now = Math.max(0, Number(ctx.currentTime) || 0);
    const horizon = now + SCHEDULE_AHEAD_SEC;
    const notes = activeScore.notes;

    while (noteIndex < notes.length) {
      const n = notes[noteIndex];
      const scheduledTime = playbackStartTime + n.timeSec;
      if (scheduledTime > horizon) break;

      // 忽略因页面后台挂起而远落后于当前时间的过期音符，避免恢复瞬间爆音
      if (scheduledTime >= now - 0.08) {
        triggerMusicBoxTine(ctx, melodyChain.input, melodyNodes, {
          freq: n.freq,
          startTime: Math.max(now, scheduledTime),
          velocity: n.velocity,
          durSec: n.durSec,
          role: n.role,
          pan: n.pan,
        });
      }
      noteIndex += 1;
    }

    if (noteIndex >= notes.length && now >= playbackEndTime) {
      const finishedId = activeMelodyId;
      stopMelodyOnly();
      if (typeof onEnded === 'function') {
        try {
          onEnded(finishedId);
        } catch { /* 外部回调异常不影响引擎 */ }
      }
    }
  }

  // ── 公共 API 方法 ──────────────────────────────────────────────────────────

  function play(melodyId) {
    if (disposed) return false;
    const id = resolveMelodyId(melodyId, activeMelodyId || DEFAULT_MELODY);
    if (!checkSoundOn()) {
      stop();
      return false;
    }
    const ctx = acquireCtx();
    if (!ctx || !ensureMasterGraph(ctx)) {
      stopMelodyOnly();
      return false;
    }

    // 停止旧曲目，但保留刚刚触发的发条/摇雪音效
    stopMelodyOnly();

    const score = SCORES[id];
    if (!score || !score.notes.length) return false;

    const chain = createMelodyChain(ctx);
    if (!chain) return false;

    const now = Math.max(0, Number(ctx.currentTime) || 0);
    activeMelodyId = id;
    activeScore = score;
    noteIndex = 0;
    playbackStartTime = now + START_OFFSET_SEC;
    playbackEndTime = playbackStartTime + score.durationSec;
    playing = true;
    lastLocalPlayAt = Date.now();
    lastLocalPlayMelody = id;

    const runId = activeRunId;
    scheduleAhead(runId);
    if (playing && runId === activeRunId) {
      schedulerTimer = setInterval(() => scheduleAhead(runId), LOOKAHEAD_MS);
    }
    return true;
  }

  function stop() {
    stopMelodyOnly();
    stopTrackedNodes(sfxNodes, graphCtx);
  }

  /**
   * 发条拧动音效：5 声清脆温柔的黄铜棘轮咔哒声（微升张力感）。
   */
  function playWindUp() {
    if (!checkSoundOn()) return false;
    const ctx = acquireCtx();
    if (!ctx || !ensureMasterGraph(ctx) || !sfxBus) return false;

    try {
      const base = Math.max(0, Number(ctx.currentTime) || 0) + 0.005;
      const offsets = [0.0, 0.074, 0.150, 0.232, 0.320];
      const freqs = [1320, 1410, 1510, 1620, 1740];

      for (let i = 0; i < offsets.length; i += 1) {
        const t = base + offsets[i];
        const voiceNodes = [];

        // 1. 细腻黄铜棘齿高频拨击（窄带滤波噪声，如果无 createBuffer 则仅用金属共鸣）
        if (noiseBuffer && typeof ctx.createBufferSource === 'function') {
          const src = ctx.createBufferSource();
          src.buffer = noiseBuffer;

          const ng = ctx.createGain();
          ng.gain.setValueAtTime(0.0001, t);
          ng.gain.linearRampToValueAtTime(0.065, t + 0.0015);
          ng.gain.exponentialRampToValueAtTime(0.0001, t + 0.018);

          if (typeof ctx.createBiquadFilter === 'function') {
            const bp = ctx.createBiquadFilter();
            bp.type = 'bandpass';
            bp.frequency?.setValueAtTime?.(2600 + i * 160, t);
            bp.Q?.setValueAtTime?.(4.2, t);
            src.connect(bp);
            bp.connect(ng);
            voiceNodes.push(bp);
          } else {
            src.connect(ng);
          }
          ng.connect(sfxBus);
          src.start(t);
          src.stop(t + 0.025);
          voiceNodes.push(src, ng);
        }

        // 2. 黄铜齿轮腔体轻脆谐振音
        const osc = ctx.createOscillator();
        const og = ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(freqs[i], t);
        osc.frequency.exponentialRampToValueAtTime(freqs[i] * 0.78, t + 0.028);

        og.gain.setValueAtTime(0.0001, t);
        og.gain.linearRampToValueAtTime(0.048, t + 0.002);
        og.gain.exponentialRampToValueAtTime(0.0001, t + 0.032);

        osc.connect(og);
        og.connect(sfxBus);
        osc.start(t);
        osc.stop(t + 0.04);
        voiceNodes.push(osc, og);

        for (const n of voiceNodes) sfxNodes.add(n);
        osc.onended = () => {
          for (const n of voiceNodes) {
            safeDisconnect(n);
            sfxNodes.delete(n);
          }
        };
      }
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 摇雪花音效：晶莹剔透的五声/星光风铃瀑布 + 极轻盈玻璃内雪雾轻旋。
   */
  function playSnowShake() {
    if (!checkSoundOn()) return false;
    const ctx = acquireCtx();
    if (!ctx || !ensureMasterGraph(ctx) || !sfxBus) return false;

    try {
      const base = Math.max(0, Number(ctx.currentTime) || 0) + 0.015;
      // 高音晶莹五声星光瀑布（C大调 Lydian/Pentatonic）
      const sparkles = [
        { note: 'E6', offset: 0.00, vel: 0.30, pan: -0.28 },
        { note: 'G6', offset: 0.055, vel: 0.34, pan: 0.24 },
        { note: 'B6', offset: 0.115, vel: 0.32, pan: -0.20 },
        { note: 'C7', offset: 0.180, vel: 0.36, pan: 0.30 },
        { note: 'D7', offset: 0.255, vel: 0.32, pan: -0.25 },
        { note: 'E7', offset: 0.340, vel: 0.28, pan: 0.22 },
        { note: 'G6', offset: 0.435, vel: 0.26, pan: -0.15 },
        { note: 'A6', offset: 0.540, vel: 0.24, pan: 0.18 },
        { note: 'D7', offset: 0.660, vel: 0.22, pan: -0.10 },
      ];

      for (const sp of sparkles) {
        const freq = midiToHz(noteToMidi(sp.note));
        const t = base + sp.offset;
        const voiceNodes = [];
        let dest = sfxBus;

        if (typeof ctx.createStereoPanner === 'function') {
          const panner = ctx.createStereoPanner();
          panner.pan?.setValueAtTime?.(sp.pan, t);
          panner.connect(sfxBus);
          dest = panner;
          voiceNodes.push(panner);
        }

        // 晶莹玻璃风铃基频 + 2.756x 玻璃微泛音
        const osc1 = ctx.createOscillator();
        const g1 = ctx.createGain();
        osc1.type = 'sine';
        osc1.frequency.setValueAtTime(freq, t);
        const peak = 0.095 * sp.vel;
        g1.gain.setValueAtTime(0.0001, t);
        g1.gain.linearRampToValueAtTime(peak, t + 0.004);
        g1.gain.exponentialRampToValueAtTime(0.0001, t + 0.68);
        osc1.connect(g1);
        g1.connect(dest);
        osc1.start(t);
        osc1.stop(t + 0.72);
        voiceNodes.push(osc1, g1);

        const overtoneFreq = freq * 2.756;
        const nyquistSafe = Math.min(16500, (Number(ctx.sampleRate) || 44100) * 0.45);
        if (overtoneFreq < nyquistSafe) {
          const osc2 = ctx.createOscillator();
          const g2 = ctx.createGain();
          osc2.type = 'sine';
          osc2.frequency.setValueAtTime(overtoneFreq, t);
          g2.gain.setValueAtTime(0.0001, t);
          g2.gain.linearRampToValueAtTime(peak * 0.22, t + 0.003);
          g2.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
          osc2.connect(g2);
          g2.connect(dest);
          osc2.start(t);
          osc2.stop(t + 0.19);
          voiceNodes.push(osc2, g2);
        }

        for (const n of voiceNodes) sfxNodes.add(n);
        osc1.onended = () => {
          for (const n of voiceNodes) {
            safeDisconnect(n);
            sfxNodes.delete(n);
          }
        };
      }

      // 极轻盈玻璃雪花旋起沙沙声
      if (noiseBuffer && typeof ctx.createBufferSource === 'function') {
        const swirlNodes = [];
        const src = ctx.createBufferSource();
        src.buffer = noiseBuffer;
        const sg = ctx.createGain();
        sg.gain.setValueAtTime(0.0001, base);
        sg.gain.linearRampToValueAtTime(0.012, base + 0.09);
        sg.gain.exponentialRampToValueAtTime(0.0001, base + 0.34);

        if (typeof ctx.createBiquadFilter === 'function') {
          const hp = ctx.createBiquadFilter();
          hp.type = 'highpass';
          hp.frequency?.setValueAtTime?.(5200, base);
          src.connect(hp);
          hp.connect(sg);
          swirlNodes.push(hp);
        } else {
          src.connect(sg);
        }
        sg.connect(sfxBus);
        src.start(base);
        src.stop(base + 0.35);
        swirlNodes.push(src, sg);

        for (const n of swirlNodes) sfxNodes.add(n);
        src.onended = () => {
          for (const n of swirlNodes) {
            safeDisconnect(n);
            sfxNodes.delete(n);
          }
        };
      }
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 圣诞树灯串开关柔和风铃：
   * - 'twinkle': 温暖上升星光大九和弦琶音
   * - 'steady': 温润上升大三和弦暖光提示
   * - 'off': 轻柔下行安睡落音
   */
  function playTreeChime(mode = 'twinkle') {
    if (!checkSoundOn()) return false;
    const ctx = acquireCtx();
    if (!ctx || !ensureMasterGraph(ctx) || !sfxBus) return false;

    try {
      const normalized = normalizeTreeMode(mode);
      const base = Math.max(0, Number(ctx.currentTime) || 0) + 0.008;

      let seq;
      if (normalized === 'off') {
        seq = [
          { note: 'G5', offset: 0.00, vel: 0.48, dur: 0.55, pan: 0.12 },
          { note: 'E5', offset: 0.095, vel: 0.42, dur: 0.60, pan: 0.0 },
          { note: 'C5', offset: 0.195, vel: 0.38, dur: 0.85, pan: -0.12 },
        ];
      } else if (normalized === 'steady') {
        seq = [
          { note: 'C5', offset: 0.00, vel: 0.46, dur: 0.70, pan: -0.14 },
          { note: 'E5', offset: 0.072, vel: 0.50, dur: 0.75, pan: -0.04 },
          { note: 'G5', offset: 0.144, vel: 0.54, dur: 0.85, pan: 0.06 },
          { note: 'C6', offset: 0.220, vel: 0.52, dur: 1.05, pan: 0.16 },
        ];
      } else {
        // twinkle: 晶莹仙女灯串上行闪烁
        seq = [
          { note: 'C5', offset: 0.00, vel: 0.44, dur: 0.65, pan: -0.18 },
          { note: 'G5', offset: 0.056, vel: 0.48, dur: 0.70, pan: -0.08 },
          { note: 'B5', offset: 0.114, vel: 0.50, dur: 0.75, pan: 0.04 },
          { note: 'D6', offset: 0.174, vel: 0.52, dur: 0.80, pan: 0.14 },
          { note: 'E6', offset: 0.236, vel: 0.48, dur: 0.90, pan: 0.22 },
          { note: 'G6', offset: 0.302, vel: 0.44, dur: 1.05, pan: 0.12 },
        ];
      }

      for (const item of seq) {
        triggerMusicBoxTine(ctx, sfxBus, sfxNodes, {
          freq: midiToHz(noteToMidi(item.note)),
          startTime: base + item.offset,
          velocity: item.vel,
          durSec: item.dur,
          role: 'sparkle',
          pan: item.pan,
        });
      }
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 与房间状态 `life.snowGlobe = { playing, melody, woundAt }` 幂等同步：
   * - 同一 woundAt + melody 重复轮询绝不重复触发，曲终后绝不死循环重播
   * - 本地点击 play() 后紧随到达的服务端新 woundAt 平滑认领，绝不重播卡顿
   * - 服务端从 playing: true 变为 false（或首次权威同步为 false）时平滑停止
   * - 静音时立刻静默
   */
  function syncState(snowGlobeLife) {
    if (disposed || !snowGlobeLife || typeof snowGlobeLife !== 'object') {
      return;
    }

    const nextPlaying = Boolean(snowGlobeLife.playing);
    const nextMelody = resolveMelodyId(snowGlobeLife.melody, lastSyncedMelody || DEFAULT_MELODY);
    const rawWoundAt = Number(snowGlobeLife.woundAt);
    const nextWoundAt = Number.isFinite(rawWoundAt) && rawWoundAt > 0 ? rawWoundAt : 0;

    if (!checkSoundOn()) {
      if (playing || melodyNodes.size > 0 || sfxNodes.size > 0) {
        stop();
      }
      lastSyncedPlaying = nextPlaying;
      lastSyncedMelody = nextMelody;
      if (nextWoundAt > 0) lastSyncedWoundAt = nextWoundAt;
      return;
    }

    if (!nextPlaying) {
      const shouldStop =
        lastSyncedPlaying === true ||
        lastSyncedPlaying === null ||
        (nextWoundAt > 0 && nextWoundAt !== lastSyncedWoundAt);
      lastSyncedPlaying = false;
      lastSyncedMelody = nextMelody;
      if (nextWoundAt > 0) lastSyncedWoundAt = nextWoundAt;
      if (shouldStop && playing) {
        stopMelodyOnly();
      }
      return;
    }

    // nextPlaying === true
    const sameWoundEvent =
      nextWoundAt > 0
        ? nextWoundAt === lastSyncedWoundAt && nextMelody === lastSyncedMelody
        : lastSyncedPlaying === true && nextMelody === lastSyncedMelody;

    if (sameWoundEvent) {
      lastSyncedPlaying = true;
      return;
    }

    // 若刚刚由本端 UI 触发了同一曲目的 play()，直接认领服务端回传的新 woundAt 而不重播
    const recentlyStartedLocally =
      playing &&
      activeMelodyId === nextMelody &&
      lastLocalPlayMelody === nextMelody &&
      Date.now() - lastLocalPlayAt < LOCAL_PLAY_SYNC_GRACE_MS;

    if (recentlyStartedLocally) {
      lastSyncedPlaying = true;
      lastSyncedMelody = nextMelody;
      if (nextWoundAt > 0) lastSyncedWoundAt = nextWoundAt;
      return;
    }

    const started = play(nextMelody);
    if (started) {
      lastSyncedPlaying = true;
      lastSyncedMelody = nextMelody;
      if (nextWoundAt > 0) lastSyncedWoundAt = nextWoundAt;
    }
  }

  function isPlaying() {
    return playing;
  }

  function currentMelody() {
    return playing ? activeMelodyId : null;
  }

  function dispose() {
    if (disposed) return;
    stop();
    teardownMasterGraph();
    disposed = true;
    lastSyncedPlaying = null;
    lastSyncedMelody = null;
    lastSyncedWoundAt = 0;
  }

  return {
    play,
    stop,
    playWindUp,
    playSnowShake,
    playTreeChime,
    syncState,
    isPlaying,
    currentMelody,
    dispose,
  };
}
