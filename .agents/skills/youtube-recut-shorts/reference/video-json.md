# video.json fields

Every per-video decision lives in `kerja/<VID>-<slug>/video.json`; `recut.py plan` turns
it into `build/edl.json`. The VID-01 project is the worked example.

| Field | Meaning |
| --- | --- |
| `id`, `slug` | `VID-02`, `kebab-case` |
| `status`, `youtube_url` | set by `package` / `status` |
| `title`, `description`, `hashtags` | upload package (see SKILL.md rules) |
| `source` | `url`, `creator` (clean display name), `handle` (`@...`), `file` |
| `fps` | 60 for 60 fps sources, else 30 |
| `crop` | `w:h:x:y` gameplay area in source pixels; must be at least 9:16 wide |
| `voice` | `{"name": "am_eric", "speed": 1.15}` |
| `events_src` | the event map: name -> source time or `[start, end]` |
| `lines` | `[{"id": "A", "text": "...", "gap": 0.1, "say": "optional respelling"}]` |
| `anchors` | `[[edit-time reference, source seconds], ...]`, in order, first `[0, 0.0]`, last `["end", <last source second>]` |
| `camera_src` | `[[source s, centre x in plate px, scale, ease?], ...]`; 540 is centred |
| `punch_free` | `[[from, to], ...]` edit-time references where no zoom cut may land |
| `emphasis`, `emphasis_once` | red caption words; `_once` only the first time |
| `game_rel_db` | game bed level relative to the voice, measured on 100 ms windows (default -6; the light duck then leaves it ~13-17 dB under the voice while it speaks). Use -3 for a song that carries the joke. Replaces the old fixed `game_gain_db` |
| `game_audio_cut` | reference where the game audio cuts to silence (the payoff) |
| `sfx` | `[{"id": "drop" or "crickets", "at": ref, "until": ref, "gain_db": -6}]` |
| `caption_max_end` | `{"caption text": ref}` to end a caption early (a sign slides in) |
| `tail` | seconds after the last word, default 0.45 |
| `caption_top` | caption top edge in px, default 1130 (below the crosshair); lower it (max ~1480) when the subject sits behind the captions |
| `grade` (optional) | ffmpeg filter applied after the crop, e.g. `eq=gamma=1.3:saturation=1.08` for very dark footage |
| `cut` (optional) | `max_speed` 1.5 (was 1.8 before 2026-12-01), `cut_speed` 1.3, `min_speed` 0.4, `zoom` 1.08, `min_seg` 0 |

## Time references

A reference is a number (edit seconds) or a string, with an optional `+0.13` / `-0.3`:

| Reference | Edit time of |
| --- | --- |
| `"C<"` | start of line C |
| `"D>"` | end of line D |
| `"A:minecraft"` | start of the word "minecraft" in line A |
| `"A:minecraft#e"` | its end |
| `"D:another@1"` | the second "another" in line D |
| `"src=2.45"` | the edit time where source second 2.45 plays |
| `"end"` | end of the video |
| `"cut"` | the resolved `game_audio_cut` (for sfx) |

Words are matched lower-case without punctuation, as Whisper heard them in the take;
`plan` lists a line's words when a reference misses.
