#!/usr/bin/env node
// Contact-sheet QA for an encoded draft or final render.
//
// Builds labeled frame sheets an agent or a person can review in a few images
// instead of scrubbing the whole video, and runs cheap automatic scans:
//   00-overview.jpg     one frame inside every timed beat (safe zones on vertical video)
//   01-first-3s.jpg     the hook, every 0.25 s
//   beat-NN-<id>.jpg    entry strip (top row) and exit strip (bottom row) of each beat
//   cuts-NN.jpg         the frame before and after every detected hard cut
//   flags.jpg           frames around automatic blank-frame and single-frame-pop flags
//   report.json / CONTACT-SHEETS.md   measurements, flags, and the review checklist
//
// Usage:
//   node scripts/contact-sheet.mjs <project> [--video renders/x.mp4] [--out dir]
//        [--safe-zone auto|on|off] [--max-cuts 36] [--jobs 4] [--no-scan] [--json]
//
// Beats come from the project's index.html (timed div/template elements); layers
// that cover most of the video (root, plate, captions) are not stripped per beat.
// The scans are heuristics that point at frames to inspect, not verdicts.

import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync, copyFileSync } from 'node:fs';
import { basename, extname, join, relative, resolve } from 'node:path';
import { cpus } from 'node:os';
import { parseTimedElements, resolveStarts } from './lib/timeline.mjs';

const HELP = `Usage: node scripts/contact-sheet.mjs <project> [--video <mp4>] [--out <dir>]
       [--safe-zone auto|on|off] [--max-cuts 36] [--jobs 4] [--no-scan] [--json]

Defaults: the newest .mp4 in <project>/renders, output in <project>/work/qc/<video>/sheets.`;

// ---------- arguments ----------
const argv = process.argv.slice(2);
if (argv.includes('--help') || argv.includes('-h')) { console.log(HELP); process.exit(0); }
const opt = (name, fallback) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[i + 1] : fallback;
};
const valueFlags = new Set(['--video', '--out', '--safe-zone', '--max-cuts', '--jobs']);
const positional = argv.filter((a, i) => !a.startsWith('--') && !valueFlags.has(argv[i - 1]));
if (!positional[0]) { console.error(HELP); process.exit(2); }

const projectDir = resolve(positional[0]);
if (!existsSync(projectDir) || !statSync(projectDir).isDirectory()) fatal(`Project folder not found: ${projectDir}`);
const videoPath = opt('video') ? resolve(opt('video')) : newestRender(projectDir);
if (!videoPath || !existsSync(videoPath)) fatal('No video found. Pass --video <file> or render into <project>/renders first.');
const outDir = resolve(opt('out') ?? join(projectDir, 'work', 'qc', basename(videoPath, extname(videoPath)), 'sheets'));
const safeZoneMode = opt('safe-zone', 'auto');
const maxCuts = Math.max(0, Number(opt('max-cuts', 36)) || 0);
const jobs = Math.max(1, Math.min(8, Number(opt('jobs', Math.min(4, cpus().length))) || 4));
const doScan = !argv.includes('--no-scan');
const jsonOut = argv.includes('--json');

const LAYER_COVERAGE = 0.9;   // timed elements covering >= 90% of the video are layers, not beats
const BLANK_LUMA = 24;        // pixels at or above this 0-255 luma count as visible content
const BLANK_SHARE = 0.005;    // a frame with under 0.5% visible pixels is blank (black or empty dark)
const POP_DIFF = 18;          // frame-to-frame change that counts as a jump
const POP_RETURN = 5;         // ...and the frame after returns this close to the one before
const CUT_DIFF = 28;          // single-frame change that counts as a hard cut

// ---------- helpers ----------
function fatal(message) { console.error(message); process.exit(2); }
function newestRender(dir) {
  const renders = join(dir, 'renders');
  if (!existsSync(renders)) return null;
  const mp4 = readdirSync(renders).filter(f => /\.mp4$/i.test(f)).map(f => join(renders, f));
  return mp4.sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)[0] ?? null;
}
function run(cmd, args, options = {}) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', windowsHide: true, maxBuffer: 64 * 1024 * 1024, ...options });
  if (r.error) fatal(`${cmd} could not start: ${r.error.message}`);
  return r;
}
function runAsync(cmd, args, cwd) {
  return new Promise((ok, fail) => {
    const p = spawn(cmd, args, { cwd, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
    let err = '';
    p.stderr.on('data', d => { err += d; });
    p.on('error', fail);
    p.on('close', code => (code === 0 ? ok() : fail(new Error(`${cmd} exited ${code}: ${err.slice(-400)}`))));
  });
}
async function pool(items, limit, worker) {
  let next = 0;
  const lanes = Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (next < items.length) { const i = next++; await worker(items[i], i); }
  });
  await Promise.all(lanes);
}
const r2 = n => Math.round(n * 100) / 100;
const r3 = n => Math.round(n * 1000) / 1000;
const clean = s => String(s).replace(/[^A-Za-z0-9 ._+-]/g, '').slice(0, 30);
const fmtT = t => `${t.toFixed(2)}s`;

// ---------- probe ----------
const probe = JSON.parse(run('ffprobe', ['-v', 'error', '-show_entries',
  'stream=codec_type,width,height,r_frame_rate,duration:format=duration', '-of', 'json', videoPath]).stdout || '{}');
const vStream = probe.streams?.find(s => s.codec_type === 'video');
const aStream = probe.streams?.find(s => s.codec_type === 'audio');
if (!vStream) fatal(`No video stream in ${videoPath}`);
const [fn, fd] = vStream.r_frame_rate.split('/').map(Number);
const fps = fd ? fn / fd : fn;
const W = vStream.width, H = vStream.height;
const duration = Number(probe.format?.duration ?? vStream.duration);
const frameDur = 1 / fps;
const lastT = Math.max(0, duration - frameDur * 1.5);
const clampT = t => Math.min(lastT, Math.max(0, t));
const vertical = H > W;
const safeZone = safeZoneMode === 'on' || (safeZoneMode === 'auto' && vertical);

// ---------- timeline ----------
const timeline = { beats: [], layers: [], errors: [] };
const indexPath = join(projectDir, 'index.html');
if (existsSync(indexPath)) {
  const items = parseTimedElements(readFileSync(indexPath, 'utf8'));
  const { starts, errors } = resolveStarts(items, { strict: false });
  timeline.errors.push(...errors);
  for (const item of items) {
    if (!starts.has(item.id)) continue;
    const start = starts.get(item.id), end = start + item.duration;
    const entry = { id: item.id, start: r3(start), end: r3(end), duration: item.duration, src: item.src };
    if (start >= duration) { timeline.errors.push(`${item.id}: starts at ${fmtT(start)}, after the video ends (${fmtT(duration)})`); continue; }
    if (end > duration + 0.05) timeline.errors.push(`${item.id}: ends at ${fmtT(end)}, after the video ends (${fmtT(duration)})`);
    (item.duration >= duration * LAYER_COVERAGE ? timeline.layers : timeline.beats).push(entry);
  }
  timeline.beats.sort((a, b) => a.start - b.start);
}

// ---------- scan: blank frames, single-frame pops, hard cuts ----------
async function scanFrames() {
  const sw = 96, sh = Math.max(2, Math.round((sw * H / W) / 2) * 2), size = sw * sh;
  const lum = [], diff = [], ret = [], blankFrame = [];
  let prev = null, prev2 = null, frame = 0, pending = Buffer.alloc(0);
  await new Promise((ok, fail) => {
    const p = spawn('ffmpeg', ['-v', 'error', '-i', videoPath, '-an', '-vf', `scale=${sw}:${sh},format=gray`, '-f', 'rawvideo', '-'],
      { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
    let err = '';
    p.stderr.on('data', d => { err += d; });
    p.stdout.on('data', chunk => {
      pending = pending.length ? Buffer.concat([pending, chunk]) : chunk;
      while (pending.length >= size) {
        const cur = Buffer.from(pending.subarray(0, size));
        pending = pending.subarray(size);
        let sum = 0, d = 0, d2 = 0, bright = 0;
        for (let i = 0; i < size; i++) {
          sum += cur[i];
          if (cur[i] >= BLANK_LUMA) bright++;
          if (prev) d += Math.abs(cur[i] - prev[i]);
          if (prev2) d2 += Math.abs(cur[i] - prev2[i]);
        }
        lum.push(sum / size);
        blankFrame.push(bright / size < BLANK_SHARE);
        diff.push(prev ? d / size : 0);     // change from frame-1 to this frame
        ret.push(prev2 ? d2 / size : 0);    // change from frame-2 to this frame
        prev2 = prev; prev = cur; frame++;
      }
    });
    p.on('error', fail);
    p.on('close', code => (code === 0 ? ok() : fail(new Error(`frame scan failed: ${err.slice(-300)}`))));
  });

  const blank = [];
  for (let i = 0; i < lum.length; i++) {
    if (!blankFrame[i]) continue;
    const last = blank.at(-1);
    if (last && last.endFrame === i - 1) last.endFrame = i; else blank.push({ startFrame: i, endFrame: i });
  }
  const pops = [], cuts = [];
  for (let i = 1; i < lum.length; i++) {
    const isPop = i + 1 < lum.length && diff[i] > POP_DIFF && diff[i + 1] > POP_DIFF && ret[i + 1] < POP_RETURN;
    if (isPop) { pops.push(i); continue; }
    const wasPop = pops.at(-1) === i - 1;
    if (!wasPop && diff[i] > CUT_DIFF && !blankFrame[i] && !blankFrame[i - 1]) cuts.push(i);
  }
  const frameT = i => r3(i / fps);
  return {
    frames: lum.length,
    blank: blank.map(b => ({ start: frameT(b.startFrame), end: frameT(b.endFrame + 1), frames: b.endFrame - b.startFrame + 1 })),
    pops: pops.map(i => ({ t: frameT(i), change: r2(diff[i]) })),
    cuts: cuts.map(i => ({ t: frameT(i), change: r2(diff[i]) })),
  };
}

function loudness() {
  if (!aStream) return null;
  const err = run('ffmpeg', ['-hide_banner', '-nostats', '-i', videoPath, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-']).stderr;
  const tail = err.slice(err.lastIndexOf('Summary:'));
  const num = re => { const m = tail.match(re); return m ? Number(m[1]) : null; };
  return { integratedLufs: num(/I:\s+(-?[\d.]+) LUFS/), truePeakDbfs: num(/Peak:\s+(-?[\d.]+) dBFS/), lraLu: num(/LRA:\s+(-?[\d.]+) LU/) };
}

// ---------- sheets ----------
const tileW = vertical ? 216 : 384;
const tileH = Math.round((tileW * H / W) / 2) * 2;
const fontCandidates = [
  'C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/segoeui.ttf',
  '/System/Library/Fonts/Supplemental/Arial.ttf', '/Library/Fonts/Arial.ttf',
  '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/dejavu/DejaVuSans.ttf',
];
const fontSrc = fontCandidates.find(existsSync);
const tmpRoot = join(outDir, '.tiles');

function tileFilter(label, overlay) {
  const parts = [`scale=${tileW}:${tileH}`];
  if (overlay) {
    // Approximate Reels/Shorts UI: top bar, right action column, bottom caption and handle.
    const sx = tileW / W, sy = tileH / H, box = (x, y, w, h) =>
      `drawbox=x=${Math.round(x * sx)}:y=${Math.round(y * sy)}:w=${Math.round(w * sx)}:h=${Math.round(h * sy)}:color=red@0.28:t=fill`;
    parts.push(box(0, 0, W, H * 160 / 1920), box(W * 900 / 1080, H * 1000 / 1920, W * 180 / 1080, H * 760 / 1920), box(0, H * 1500 / 1920, W, H * 420 / 1920));
  }
  if (fontSrc && label) {
    const size = Math.max(11, Math.round(tileW / 17));
    parts.push(`drawtext=fontfile=label.ttf:text='${clean(label)}':x=5:y=5:fontsize=${size}:fontcolor=yellow:box=1:boxcolor=black@0.6:boxborderw=3`);
  }
  return parts.join(',');
}

async function buildSheet(name, tiles, cols, overlay = false) {
  if (!tiles.length) return null;
  const dir = join(tmpRoot, name);
  mkdirSync(dir, { recursive: true });
  if (fontSrc) copyFileSync(fontSrc, join(dir, 'label.ttf'));
  await pool(tiles, jobs, (tile, i) => runAsync('ffmpeg', ['-v', 'error', '-y', '-ss', clampT(tile.t).toFixed(3), '-i', videoPath,
    '-frames:v', '1', '-vf', tileFilter(tile.label, overlay), '-q:v', '3', `${String(i).padStart(3, '0')}.jpg`], dir));
  const rows = Math.ceil(tiles.length / cols);
  const file = join(outDir, `${name}.jpg`);
  await runAsync('ffmpeg', ['-v', 'error', '-y', '-framerate', '1', '-i', '%03d.jpg',
    '-vf', `tile=${cols}x${rows}:padding=4:margin=4:color=0x161616`, '-frames:v', '1', '-q:v', '3', file], dir);
  return { file: relative(outDir, file).replaceAll('\\', '/'), tiles: tiles.length, overlay };
}

function sampleEvenly(list, n) {
  if (list.length <= n) return list;
  return Array.from({ length: n }, (_, i) => list[Math.round(i * (list.length - 1) / (n - 1))]);
}

// ---------- main ----------
async function main() {
  mkdirSync(outDir, { recursive: true });
  rmSync(tmpRoot, { recursive: true, force: true });
  for (const f of readdirSync(outDir)) if (/^(beat-|cuts-).*\.jpg$|^(00-overview|01-first-3s|flags)\.jpg$/.test(f)) rmSync(join(outDir, f));

  const scan = doScan ? await scanFrames() : null;
  const audio = loudness();
  const sheets = [];
  const cols = vertical ? 6 : 4;

  // Overview: one frame inside each beat, or even samples when there is no timeline.
  const overview = timeline.beats.length
    ? timeline.beats.map(b => ({ t: b.start + Math.min(b.duration * 0.6, Math.max(0, b.duration - 0.4)), label: `${b.id} ${fmtT(b.start)}` }))
    : Array.from({ length: 24 }, (_, i) => { const t = (i + 0.5) * duration / 24; return { t, label: fmtT(t) }; });
  sheets.push({ kind: 'overview', ...(await buildSheet('00-overview', overview, cols, safeZone)) });

  const hook = Array.from({ length: 13 }, (_, i) => i * 0.25).filter(t => t <= lastT).map(t => ({ t, label: fmtT(t) }));
  sheets.push({ kind: 'first-3s', ...(await buildSheet('01-first-3s', hook, vertical ? 7 : 5)) });

  // Beat strips: entry row and exit row, 0.2 s apart, labeled with time relative to the boundary.
  const offsets = [-0.2, 0, 0.2, 0.4, 0.6, 0.8];
  for (const [k, b] of timeline.beats.entries()) {
    const entry = offsets.map(o => ({ t: b.start + o, label: `in ${o >= 0 ? '+' : ''}${o.toFixed(1)} ${fmtT(b.start + o)}` }));
    const exit = offsets.map(o => o - 0.6).map(o => ({ t: b.end + o, label: `out ${o >= 0 ? '+' : ''}${o.toFixed(1)} ${fmtT(b.end + o)}` }));
    const name = `beat-${String(k + 1).padStart(2, '0')}-${clean(b.id).replace(/[ .+]/g, '-')}`;
    const sheet = await buildSheet(name, [...entry, ...exit], 6);
    sheets.push({ kind: 'beat', beat: b.id, start: b.start, end: b.end, ...sheet });
  }

  // Hard cuts: frame before and after each cut, four pairs per row, twelve per sheet.
  const cutList = scan ? sampleEvenly(scan.cuts, maxCuts) : [];
  for (let s = 0; s < cutList.length; s += 12) {
    const tiles = cutList.slice(s, s + 12).flatMap(c => [
      { t: c.t - frameDur, label: `cut ${fmtT(c.t)} before` }, { t: c.t, label: `cut ${fmtT(c.t)} after` },
    ]);
    sheets.push({ kind: 'cuts', ...(await buildSheet(`cuts-${String(s / 12 + 1).padStart(2, '0')}`, tiles, 8)) });
  }

  // Flags: three frames around every blank interval and pop.
  if (scan) {
    const flagTiles = [
      ...scan.blank.slice(0, 8).flatMap(b => [-1, 0, 1].map(o => ({ t: b.start + o * frameDur, label: `blank ${fmtT(b.start)} ${o ? (o > 0 ? '+1f' : '-1f') : ''}` }))),
      ...scan.pops.slice(0, 8).flatMap(p => [-1, 0, 1].map(o => ({ t: p.t + o * frameDur, label: `pop ${fmtT(p.t)} ${o ? (o > 0 ? '+1f' : '-1f') : ''}` }))),
    ];
    if (flagTiles.length) sheets.push({ kind: 'flags', ...(await buildSheet('flags', flagTiles, 6)) });
  }
  rmSync(tmpRoot, { recursive: true, force: true });

  const avGap = aStream && vStream.duration && aStream.duration ? r3(Math.abs(Number(vStream.duration) - Number(aStream.duration))) : null;
  const report = {
    video: relative(projectDir, videoPath).replaceAll('\\', '/'),
    width: W, height: H, fps: r3(fps), duration: r3(duration), frames: scan?.frames ?? null,
    audio: audio ? { ...audio, avDurationGapSecs: avGap } : null,
    timeline: { beats: timeline.beats.length, layers: timeline.layers.map(l => l.id), errors: timeline.errors },
    scan: scan ? { blank: scan.blank, pops: scan.pops, cutsDetected: scan.cuts.length, cutsShown: cutList.length } : 'skipped (--no-scan)',
    labels: fontSrc ? 'burned in' : 'no font found: tiles are unlabeled, use the timestamps in this report',
    sheets,
  };
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
  writeFileSync(join(outDir, 'CONTACT-SHEETS.md'), markdown(report));

  const flags = (scan?.blank.length ?? 0) + (scan?.pops.length ?? 0) + timeline.errors.length;
  if (jsonOut) console.log(JSON.stringify(report, null, 2));
  else {
    console.log(`Contact sheets: ${relative(process.cwd(), outDir).replaceAll('\\', '/') || '.'}`);
    console.log(`  ${W}x${H} ${r2(fps)} fps, ${duration.toFixed(2)} s; ${timeline.beats.length} beats, ${sheets.length} sheets`);
    if (scan) console.log(`  blank intervals ${scan.blank.length}, single-frame pops ${scan.pops.length}, hard cuts ${scan.cuts.length}${scan.cuts.length > cutList.length ? ` (showing ${cutList.length})` : ''}`);
    if (audio) console.log(`  loudness ${audio.integratedLufs} LUFS, true peak ${audio.truePeakDbfs} dBFS${avGap != null ? `, A/V length gap ${avGap} s` : ''}`);
    for (const e of timeline.errors) console.log(`  timeline: ${e}`);
    console.log(flags ? `  ${flags} automatic flag(s): open flags.jpg and CONTACT-SHEETS.md` : '  no automatic flags; the sheets still need a visual review');
  }
}

function markdown(r) {
  const lines = [`# Contact sheets: \`${r.video}\``, '',
    `${r.width}x${r.height}, ${r.fps} fps, ${r.duration} s${r.frames ? `, ${r.frames} frames` : ''}.`, ''];
  lines.push('## Automatic scan', '', '| Check | Result |', '| --- | --- |');
  if (typeof r.scan === 'object') {
    lines.push(`| Blank intervals (black or empty dark, under ${BLANK_SHARE * 100}% pixels at luma ${BLANK_LUMA}+) | ${r.scan.blank.length ? r.scan.blank.map(b => `${b.start}-${b.end} s (${b.frames}f)`).join(', ') : 'none'} |`);
    lines.push(`| Single-frame pops | ${r.scan.pops.length ? r.scan.pops.map(p => `${p.t} s`).join(', ') : 'none'} |`);
    lines.push(`| Hard cuts detected | ${r.scan.cutsDetected}${r.scan.cutsDetected > r.scan.cutsShown ? ` (${r.scan.cutsShown} shown)` : ''} |`);
  } else lines.push('| Frame scan | skipped |');
  if (r.audio) lines.push(`| Loudness | ${r.audio.integratedLufs} LUFS integrated, true peak ${r.audio.truePeakDbfs} dBFS, LRA ${r.audio.lraLu} LU |`,
    `| A/V stream length gap | ${r.audio.avDurationGapSecs ?? 'unknown'} s |`);
  else lines.push('| Audio | no audio stream |');
  if (r.timeline.errors.length) lines.push(`| Timeline problems | ${r.timeline.errors.join('; ')} |`);
  lines.push('', 'Flags are heuristics: an intentional fade, flash, or fast motion graphic can trigger them.', 'Inspect each flagged frame before calling it a defect.', '');
  lines.push('## Sheets', '');
  for (const s of r.sheets) {
    const what = {
      overview: `One frame inside every beat${s.overlay ? ', red = approximate Reels/Shorts UI zones' : ''}.`,
      'first-3s': 'The hook, every 0.25 s.',
      beat: `\`${s.beat}\` ${s.start}-${s.end} s. Top row: entry from -0.2 s. Bottom row: exit up to +0.2 s.`,
      cuts: 'Frame before and after each detected hard cut.',
      flags: 'Frames around the automatic flags.',
    }[s.kind];
    lines.push(`- [${s.file}](${s.file}): ${what}`);
  }
  lines.push('', '## Review checklist', '',
    'Look at every sheet and record each problem with its time in VERIFY.md.', '',
    '- Faces: not cropped by the frame, graphics, or captions; eyes stay clear at cuts.',
    '- Text: inside the frame and safe zones, no overflow or clipping, readable at phone size.',
    '- Entries and exits: no empty or half-drawn first frame, no flash of the speaker between graphics, no element stuck after its beat.',
    '- Cuts: no jump that lands mid-gesture or mid-blink when a cleaner frame was available, no black or white flash.',
    '- Consistency: palette, type, and motif match the project DESIGN.md across beats.',
    '- Audio is not covered here: listen to the joins and check A/V sync separately.', '',
    '## Reviewer notes', '', '| Time | Sheet | Problem | Fix |', '| --- | --- | --- | --- |', '|  |  |  |  |', '');
  return lines.join('\n');
}

main().catch(error => { console.error(error.message); rmSync(tmpRoot, { recursive: true, force: true }); process.exit(1); });
