import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';

const root = resolve(import.meta.dirname, '..');
const hasFfmpeg = spawnSync('ffmpeg', ['-version'], { windowsHide: true }).status === 0;

test('contact sheets cover each beat and flag blank frames, pops, and hard cuts', { skip: !hasFfmpeg && 'ffmpeg not installed' }, () => {
  const project = mkdtempSync(join(tmpdir(), 'hyperframes-kit-sheet-'));
  mkdirSync(join(project, 'renders'));
  // red 1 s | black 0.3 s | red 0.5 s | one white frame | red 0.5 s | blue 1 s
  const segments = [['red', 1], ['black', 0.3], ['red', 0.5], ['white', 1 / 30], ['red', 0.5], ['blue', 1]];
  const inputs = segments.flatMap(([c, d]) => ['-f', 'lavfi', '-i', `color=${c}:s=160x90:r=30:d=${d}`]);
  const concat = `${segments.map((_, i) => `[${i}:v]`).join('')}concat=n=${segments.length}:v=1:a=0,format=yuv420p[v]`;
  const made = spawnSync('ffmpeg', ['-v', 'error', '-y', ...inputs, '-filter_complex', concat, '-map', '[v]',
    '-c:v', 'libx264', '-preset', 'ultrafast', join(project, 'renders/draft.mp4')], { encoding: 'utf8', windowsHide: true });
  assert.equal(made.status, 0, made.stderr);
  writeFileSync(join(project, 'index.html'), [
    '<div id="root" data-composition-id="root" data-start="0" data-duration="3.33">',
    '<div id="intro" class="clip" data-start="0.2" data-duration="1" data-track-index="1"></div>',
    '<div id="outro" class="clip" data-start="intro + 2" data-duration="1" data-track-index="1"></div>',
    '</div>'].join('\n'));

  const out = join(project, 'sheets');
  const r = spawnSync(process.execPath, [join(root, 'scripts/contact-sheet.mjs'), project, '--out', out, '--json'], { encoding: 'utf8', cwd: root });
  assert.equal(r.status, 0, r.stderr);
  const report = JSON.parse(readFileSync(join(out, 'report.json'), 'utf8'));

  assert.equal(report.timeline.beats, 2, 'intro and outro are beats; root is a layer');
  assert.deepEqual(report.timeline.layers, ['root']);
  assert.equal(report.scan.blank.length, 1);
  assert.ok(Math.abs(report.scan.blank[0].start - 1) < 0.05 && report.scan.blank[0].frames >= 8);
  assert.equal(report.scan.pops.length, 1);
  assert.ok(Math.abs(report.scan.pops[0].t - 1.8) < 0.05);
  assert.ok(report.scan.cutsDetected >= 1, 'red to blue is a hard cut');
  for (const name of ['00-overview.jpg', '01-first-3s.jpg', 'beat-01-intro.jpg', 'beat-02-outro.jpg', 'cuts-01.jpg', 'flags.jpg', 'CONTACT-SHEETS.md']) {
    assert.ok(existsSync(join(out, name)), `${name} exists`);
  }
});
