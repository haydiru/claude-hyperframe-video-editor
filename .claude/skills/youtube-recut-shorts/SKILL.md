---
name: youtube-recut-shorts
description: The user's SOP for recreating viral content - their daily YouTube Shorts series of viral gameplay Shorts from other creators (Minecraft and similar) re-narrated in English with a fast, word-pinned cut, 5-10 videos a day. Use whenever the user sends VID-xx rows from their research sheet, another creator's video URL to "recreate", "recut", "narasikan ulang", or asks for today's batch. Not for the user's own talking-head footage (youtube-talking-head, short-form-edit). Covers the daily folder and upload package (file name = upload title, short description with source credit), free Kokoro voice, fast cut, QA and the daily report.
---

# YouTube recut Shorts (approved SOP)

**Edit type: recreate viral content.** The footage is someone else's and already proved
itself; the job is a new English story told over it, fast, credited, and in volume. That
purpose sets everything below. Do not bring in the talking-head house style (chapter cards,
breathers, scrapbook graphics, room backgrounds) or the own-footage reel kit (B-roll,
music beds, hooks rewritten around a speaker).

Approved on 2026-11-03 after VID-01 ("He Built a Secret Base to Protect ONE Block",
TuxeBro source). Follow it by default; ask only about what is new. Reply in Indonesian;
narration, titles and descriptions are English. Load `hyperframes` and `hyperframes-cli`
for mechanics. Reference project:
`video-projects/recut-shorts/_arsip-sudah-upload/2026-11-03/kerja/VID-01-secret-bunker/` (its `video.json` is
the worked example of every field).

## Input: the research sheet row

The user pastes rows like `VID-01 | date | game | genre | source title | length | creator |
views | idea | music/SFX notes | Source: <creator> - <url> | Ready to Edit`, sometimes with
a per-scene note. Take the URL, creator, idea and notes. The notes are ideas, not a spec:
the footage decides (see PROMPT rules below).

## Output layout (one folder per air day)

```
video-projects/recut-shorts/
  JADWAL-UPLOAD.md                    dashboard: what to upload next, calendar, checks (generated)
  jadwal-upload.json                  per VID: title, description, air date and time (generated)
  _shared/fonts/                      Montserrat 700/900, fetched once
  tayang-<YYYY-MM-DD>/                NOT uploaded yet; the name is the day it goes public
    DAFTAR.md                         generated table: No, ID, title, length, source, status, YouTube link
    UPLOAD/                           ONLY upload-ready files
      <Title>.mp4                     file name = the upload title
      <Title>.txt                     TITLE + DESCRIPTION, ready to paste
    kerja/<VID-ID>-<slug>/            working project (source, video.json, build, qa, renders)
  _arsip-sudah-upload/<folder>/       scheduled or public on YouTube; never upload again
```

- Five videos per air day at 18:00, 18:30, 19:00, 19:30, 20:00 WIB, in VID order.
  `scripts/jadwal.py` assigns the slots, fails on a duplicate slot or a skipped day, and
  rewrites the dashboard; `jadwal.py next` prints the next free day, so a new batch is
  `recut.py new VID-xx slug url --day tayang-<that day>`.
- After a folder is scheduled in Studio: set each video.json `status` "Sudah upload" and
  `youtube_url`, then `jadwal.py archive <YYYY-MM-DD>`. The owner sees at a glance that every
  folder still outside the archive needs uploading.
- `UPLOAD/` never holds drafts. A revision overwrites the pair; the old render is kept in
  `kerja/<VID>/renders/archive/`.
- Status flow in `video.json` and DAFTAR.md: Dikerjakan -> Siap review -> Disetujui ->
  Sudah upload. Only the user moves it past Siap review (`recut.py status`).
- Upload and schedule only when the owner authorizes it for that run. The owner drags the
  files into Studio (the agent's browser cannot pick local files); never reload the Studio
  tab while an upload is running.

## Title and description rules

- **Title**: English, the video's hook in a few words, <= 55 characters (hard limit 100),
  true to the footage, no "wait for it" or emoji. Title Case with one word in caps for the
  payoff is the house look ("...Protect ONE Block"). Vary the shape: at most two titles a
  day may use the "X. Then Y" pattern; mix questions, claims, "what you missed" and
  searchable plain names (85% of the series' views came from YouTube search in Nov 2026,
  so name the game, mob or story).
- **File name = title.** YouTube pre-fills the title from the file name. Windows forbids
  `< > : " / \ | ? *`; `package` drops those from the file name and the exact title stays
  in the .txt. Prefer titles without them.
- **Description** (people rarely read it, keep it short):

  ```
  <one sentence: the hook or the twist, <= ~100 characters>

  Original video: <Creator> (<@handle>) <source URL>
  #<game> #<topic> #<niche> #<niche> #shorts
  ```

  Four or five targeted hashtags (game, genre, character or story niche), `#shorts` last.
  The credit line is mandatory.

## Per-video procedure

All commands use the kit's persistent venv (yt-dlp, faster-whisper, numpy):

```
PY="./.venv-recut/Scripts/python -X utf8"
R=.claude/skills/youtube-recut-shorts/scripts/recut.py
P=video-projects/recut-shorts/<day>/kerja/<VID>-<slug>
```

1. `$PY -I $R new VID-02 <slug> <url>` creates the folder, downloads the source with its
   info JSON, writes the `video.json` skeleton and the event map (`analysis/map_*.png` at an
   exact 4 fps with the time on each frame, scene cuts, any source speech in `map.txt`).
   Clean `source.creator` to the display name ("TuxeBro", not "TuxeBro (TBroz15)").
2. **Map**: read every sheet and list the events with times in `events_src` (actions,
   cuts, every sign/tooltip with its exact text). Set `crop` to the gameplay area only
   (drop the creator's burnt-in captions and black bars; `w:h:x:y` in source pixels, at
   least 9:16 wide).
3. **Script** (`lines`, 8-12 short lines, ids A, B, C...): line A is the hook and the
   premise with an open question; escalate in the footage's order; leave silence where
   the footage tells the joke (a sign, a reveal); close the question on screen, then one
   short button line. Every claim true about the footage and the game. Spell numbers as
   words. `gap` per line: 0.10-0.14 s normally, ~0.3 s to let a sign read, 0.4-0.8 s
   before the payoff. **The narration is commentary, not a caption track**: follow
   "Originality" below; a script that only says what the picture already shows fails.
4. `$PY -I $R vo $P` records each line with Kokoro **am_eric at 1.15x** (free, local) and
   transcribes it. Every line must print `ok`; on `CHECK` (a mispronunciation) respell the
   line in `say` and rerun with `--lines <ids>`.
5. **Anchors** (`anchors`): pin each key noun to the source moment it names ("door" on
   the opening door, "lava" on the lava, a sign's word on the sign). The planner retimes
   between anchors and turns anything faster than `max_speed` (1.5x) into a jump cut with a 1.0/1.08
   zoom change. Add `camera_src` pans for signs at the frame edge, at most one punch-in
   per 10-15 s on a reveal (with a `punch_free` zone), `emphasis` key words (red), the
   `game_audio_cut` before the payoff and the `sfx` (`drop`, `crickets`) only where they
   carry meaning. Reference syntax: [reference/video-json.md](reference/video-json.md).
6. `$PY -I $R make $P` = plan + build + compose + lint + render (`renders/final.mp4`) +
   qa. Use `make $P --draft` for a quick look first if the anchors were hard.
7. **Look** at `qa/keywords.png` (each red word on its visual) and `qa/captions-*.png`
   (one caption per frame, nothing over a sign, nothing in the bottom 300 px). Fix the
   anchors or `caption_max_end`, re-make. Write what you saw under "Visual review" in
   `VERIFY.md`; `qa` keeps its measured block up to date (loudness -14 LUFS, true peak <=
   -1.5, no black frames, re-transcription = script).
8. Fill `title`, `description`, `hashtags`, then `$PY -I $R package $P`: copies the
   final into `UPLOAD/`, writes the .txt, sets "Siap review", rewrites DAFTAR.md.

## Style rules (what made VID-01 work)

- **Fast setup, real-time payoff**: lines back to back (~0.2 s average gap) and ~3.5-4
  words/s through the setup, footage at up to 1.5x (`cut.max_speed` 1.5) or jump-cut;
  the twist, reveal or punchline plays at 1.0x with a 0.4-0.8 s hold (see Originality).
  Target 22-35 s; never pad to reach a length, and never squeeze a 30 s source into 12 s.
  A 34 s cut with 0.6 s gaps everywhere read as boring; the holds belong on the payoffs only.
- **Not "AI-looking"**: full-bleed 9:16 gameplay, no title card, no tracker circles, no
  shake on calm shots, no whoosh on every cut, no laugh tracks. The gameplay and the voice
  carry it.
- **Captions**: one word or a short pair, Montserrat Black, white with a black ring,
  centred below the crosshair, key words red, on the spoken onset.
- **Sound**: keep the game's own synced sound, ducked under the voice and back up in the
  gaps; cut to silence on the payoff. Master -14 LUFS.
- **Credit**: "Footage: <Creator> (<@handle>) on YouTube" top left for the whole video;
  keep the creator's own watermark in frame.
- **Voice**: Kokoro am_eric 1.15x is the default (the user found am_michael too deep and
  old). Alternatives: am_fenrir (more expressive), or ElevenLabs Mark via Higgsfield
  (~1.5 credits per take; only with the user's OK, it is paid).

## Originality (added 2026-12-01)

Why: in Nov 2026 the series' Shorts kept viewers (68% stayed to watch) but only 7% of
views came from the Shorts feed, and most videos sat at 0-5 views, while the channel's older
own Shorts had a median of ~200. YouTube is not distributing them, and the usual cause for
re-narrated footage is the reused/inauthentic-content signal. Every video adds its own value:

- **No play-by-play.** Do not narrate what the viewer can already see ("the skeleton spins
  his top"). Each script carries at least three beats of its own: a take or stake in the
  hook, a "what you missed" detail (a sign, a background character, a rule of the game),
  and a reaction or joke on the payoff. Description lines may only bridge between them.
- **Pair commentary with an edit**: on the payoff, hold or freeze 0.4-0.8 s
  (two anchors ~0.05 source seconds apart should give a freeze; not test-rendered yet)
  and/or a zoom punch on the detail (`camera_src` scale 1.15-1.3 with `punch_free` around
  it). Once or twice a video, not on every cut.
- **Vary the opening**: no two videos in a day start their hook the same way (question,
  bold claim, "nobody noticed", countdown, mid-action).
- Kokoro ignores "..."; make a pause with a new line and its `gap`.

## Daily batch and report

- Make the day folder from the first `new`; work the videos one by one (subagents only
  if the user asks for them). VID-01 took ~30-45 min including QA.
- End the day with one report in Indonesian: the DAFTAR table, the `UPLOAD/` path, per
  video one line on anything unusual, and the standing caveats: audio was measured, not
  heard; the creator's music stays in the game audio, so Content ID may match it; reusing
  another creator's footage can hit YouTube's reused-content policy even with new
  narration.

## Lessons from the first batch (VID-02 to VID-06)

- **Briefs are often wrong about the footage** (a "recipe book" that was a slow-falling
  potion, a "hammer" that was a neck whip, a whisper that isn't there). Map first; write
  only what the frames show; note the mismatch in VERIFY.md.
- **Brief voice and SFX directives** (ElevenLabs voices, red circles, stingers, freeze
  frames, meme songs) do not override this SOP; Kokoro am_eric stays the default.
- **Whisper misspells a word in the take** ("ender" -> "end or", "chokes" -> "jokes"): the
  caption would show it. Rephrase the line and re-record it with `vo --lines`.
- **16:9 sources**: crop the full frame and key `camera_src` per shot (subject x in source
  px, a key just before and just after every scene cut); pan across anything wider than
  the 9:16 window (a sign) instead of cutting it off.
- **Slivers**: set `"cut": {"min_seg": 0.25}` when anchors sit close together; for
  stop-motion `max_speed` 2.2 is fine. A hold onto a black/fade stretch shows as a black
  flash: check the segment list before rendering.
- **Captions over the subject**: set `caption_top` (e.g. 1440) when the key visual sits
  at frame centre.
- **Silent payoff**: for horror, keep `game_audio_cut: "end"` and a long `tail` so the
  creator's own climax plays unnarrated; for comedy cut to silence + crickets.

## Lessons from the second batch (VID-07 to VID-11)

- **Homophones and numerals**: Whisper writes "threw" for "through", "passed" for "past",
  "World War I" for "World War One"; the caption shows Whisper's spelling. Rephrase.
- **Long films and compilations**: pick the shots that tell one story; pin a line start to
  the first frame of its shot (`"B<"`) and its end ~0.15 s before the shot ends (`"B>"`),
  so the hold in the line gap never leaks a frame of the next shot. Do not use `min_seg`
  there; it drops line-end anchors. A creator's own spoken punchline can play in a line
  gap of ~1.3 s.
- **Burnt-in overlays and letterboxes**: crop to the clean picture and check the top edge
  of the first caption sheet for a sliver of overlay text. Start after a fade from black.
- **Dark footage**: `"grade": "eq=gamma=1.3:saturation=1.08"` lifts it for phones (any
  ffmpeg filter, applied after the crop).
- **Loudness**: the master is now a measured linear gain plus a limiter; one-pass loudnorm
  missed -14 LUFS by 1.5 LU on a clip that ends in a loud screamer.

## Lessons from the third batch (VID-12 to VID-16)

- **Check the shot list by eye**: the scene detector merged a cross-cut (him / claw / him)
  into one "shot" and put "claws" on his face. Before pinning a noun, look at a 1-4 fps
  sheet around that source time.
- **Shots after the last line**: pin them with offsets on the last line end
  (`["L>+0.15", 97.55], ["L>+1.1", 99.2], ["end", 100.15]`) so the payoff plays in
  order and the edit stops before the creator's title or end cards.
- **On-screen text in the source** (a typed message, a warning): leave it time to finish
  typing (a line start pinned after it) instead of jump-cutting through it.
- **Loud game music**: when the final re-transcription misses a word the take has, check
  the take first (`vo` prints it); do not bury the creator's sound to fix it.
- Anchor and emphasis words ignore `?` and `!` (`"H:there"` matches "there?").

## Lessons from the fourth batch (VID-17 to VID-56)

- **Keep the creator's sound alive**: the owner found fully ducked edits "flat". The bed is
  now set relative to the voice (`game_rel_db`) with a light duck; it stays audible under
  the narration and comes back up in the gaps.
- **Let the creator's own voice speak in a gap**: when the source reads a sign or a line
  aloud ("Surgery for dummies?"), pin the line end before it and the next line start after
  it so it plays at ~1x unnarrated.
- **Burnt-in titles, HUDs and subtitles**: run `cropdetect` and look at a full-size frame;
  crop below the title band and above subtitle/HUD lines (VID-44, 45, 47, 53). A narrow
  crop from a letterboxed 16:9 film needs `camera_src` on the subject of every shot.
- **Creator watermarks across the middle**: move `caption_top` (~1430) below them.
- **Red on red**: drop emphasis on words whose shot is red (captions vanish).
- **Brief vs footage, again**: about half the briefs described events that are not in the
  film (a parade that is a factory, a slap that is a bite). Map at 1-4 fps first.
- **Endings over black**: a creator's payoff can be audio over a black frame (an explosion);
  keep ~0.5 s of it and note the QA black-frame flag as intended.
- **True peak**: the master limiter now runs 4x oversampled at -3 dB; a 48 kHz limiter at
  -2 dB let AAC inter-sample peaks reach -0.9 dBTP.
- **Kokoro names**: it said "the Locust" as "low-cust"; rephrase around the word ("a creature
  named Locust") and check the take's transcription before anchoring.
- **Read the screen text before writing a line**: a pause menu said "Disconnect", not "Save
  and quit". Captions also join Whisper's split "pull" + "-ups" now.

## Lessons from the fifth batch (VID-72 to VID-91)

- **Batch `new` in a shell loop**: ffmpeg and yt-dlp read stdin and eat the loop's input
  ("VID-73" arrived as "73"). Give every `recut.py` call in a loop `</dev/null`.
- **Character names Whisper can't spell** (Grogu, Saitama, Herobrine, Luffy): the caption
  shows Whisper's spelling. Describe the character instead ("a baby", "One Punch Man", "the
  last player"). Every `vo --lines` re-transcribes the whole take, so a name that passed
  before can break ("Luffy" -> "lovey"); read all lines again, not only the re-recorded ones.
- **Short words Kokoro blurs**: "pot" (heard "pod"), "Zap", "Free shower", "Move to tears".
  A one-word line is the riskiest; give it a few more words.
- **16:9 intertitle cards** (silent films) are too wide for a 9:16 window. Read the card's
  line in the narration over the neighbouring scene and keep the anchors off the card.
- **Hard cut over a black transition**: set the next line's `gap` to ~0.04 (not 0; equal
  edit times fail "anchors out of order") and pin the previous line end before the black.
- **Measure 16:9 subject positions on a gridded full frame** (`drawgrid=w=240`); estimates
  from small contact-sheet tiles put the window beside the wheel, spring and mirror in VID-72.

## Lessons from the sixth batch (VID-92 to VID-140)

- **Captions use Whisper's words from the clean take**, not the script. A homophone becomes
  the caption ("rowed" showed as "rode"), so rephrase every CHECK line whose new word changes
  the meaning, even when the audio sounds right.
- **Never write multipliers like "times ten" or "x10".** Whisper returns "x10" and the
  caption builder mangles it into "xten0"; describe the jump in words ("fast, faster, the
  fastest"). Years are fine: Whisper writes them as digits and the captions show "2026".
- **Fix Layer Studio pixel horror (1080x1920)** puts the art in rows 0-1330 and a burned-in
  text band below it: `crop "1080:1330:0:0"` and tell the story in the narration. Some of
  their shorts are full-frame art with no band; check the bottom rows first.
- **Check the source for letterbox bars** with `cropdetect` before choosing a crop; the
  Xaver mirror short has black rows 1010-1080 that showed as a band under the picture.
- **Optical illusions need time**: give the stare segment `cut.max_speed` 1.4 and 1.5 s
  `gap`s between short lines so the fixation runs ~7 s before the grey screen.
- **Same story, new upload**: a creator can re-upload a story under a new URL (Draqar's
  HOLLOW was VID-104 and VID-129). Compare the brief with archived titles; move a duplicate
  to `_dilewati/` with a note, drop its id from `jadwal-upload.json`, and rerun `jadwal.py`.
- **Run Kokoro one project at a time.** Two `vo` runs at once left missing line wavs
  ("FileNotFoundError ... G.wav"); a sequential `vo` + `make` queue never failed.
- A word Whisper mishears only under the game bed ("Talent" as "talon") is not fixed by
  lowering `game_rel_db`; the clean take is the caption source, so it can ship.

## Gotchas (Windows)

- Run Python with `-X utf8 -I`: `-I` ignores PYTHONIOENCODING, and creator names or titles
  with emoji/katakana crash cp1252 printing.

- `recut.py` sets `HYPERFRAMES_PYTHON` to `.venv-tts` for Kokoro. Kokoro ignores "..." and
  paragraph breaks inside a text, which is why every line is its own call.
- YouTube AV1 sources: fast `-ss` seeking is 0.5-1 s off; map with the fps filter (the
  `map` command does). Python output on Windows ends lines with `\r`; strip it in shell
  loops.
- If `.venv-recut` is missing: `python -m venv .venv-recut` then
  `.venv-recut/Scripts/python -m pip install numpy yt-dlp faster-whisper`.
