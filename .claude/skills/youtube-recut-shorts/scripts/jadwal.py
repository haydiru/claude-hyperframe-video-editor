"""Upload queue for the recut Shorts series.

Layout (video-projects/recut-shorts/):
  tayang-YYYY-MM-DD/      not uploaded yet; the folder name is the day it goes public
  _arsip-sudah-upload/    uploaded and scheduled or public; never upload these again

  python jadwal.py               assign slots, check the calendar, rewrite JADWAL-UPLOAD.md
  python jadwal.py next          print the next free tayang day (for `recut.py new --day tayang-...`)
  python jadwal.py archive DAY   move tayang-DAY into the archive after it was scheduled in Studio

Slots: 18:00, 18:30, 19:00, 19:30, 20:00 WIB in VID order. The check fails on a duplicate
slot, a skipped day, or a day with more than five videos.
"""
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

SERIES = Path(__file__).resolve().parents[4] / "video-projects" / "recut-shorts"
ARCHIVE = SERIES / "_arsip-sudah-upload"
QUEUE = SERIES / "jadwal-upload.json"
SLOTS = ["18:00", "18:30", "19:00", "19:30", "20:00"]


def ampm(hm):
    h, m = map(int, hm.split(":"))
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


def projects(day_dir):
    return [json.loads(p.read_text(encoding="utf8")) for p in sorted(day_dir.glob("kerja/*/video.json"))]


def description(v):
    s = v["source"]
    return f"{v['description']}\n\nOriginal video: {s['creator']} ({s['handle']}) {s['url']}\n{' '.join(v['hashtags'])}"


def assign():
    queue = {e["id"]: e for e in json.loads(QUEUE.read_text(encoding="utf8"))} if QUEUE.exists() else {}
    for day_dir in sorted(SERIES.glob("tayang-*")):
        day = dt.date.fromisoformat(day_dir.name[len("tayang-"):])
        vids = projects(day_dir)
        if len(vids) > len(SLOTS):
            raise SystemExit(f"{day_dir.name}: {len(vids)} videos, max {len(SLOTS)} per day")
        for hm, v in zip(SLOTS, vids):
            queue[v["id"]] = {"id": v["id"], "batch": day_dir.name, "date": f"{day:%b} {day.day}, {day.year}",
                              "time": ampm(hm), "when": f"{day}T{hm}:00", "title": v["title"],
                              "description": description(v) if v.get("title") else ""}
    rows = sorted(queue.values(), key=lambda e: e["when"])
    QUEUE.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    return rows


def check(rows):
    problems, seen = [], {}
    for e in rows:
        if e["when"] in seen:
            problems.append(f"slot ganda {e['when']}: {seen[e['when']]} dan {e['id']}")
        seen[e["when"]] = e["id"]
    days = sorted({e["when"][:10] for e in rows if e["when"][11:13] >= "18"})
    for a, b in zip(days, days[1:]):
        gap = (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
        if gap > 1:
            problems.append(f"hari bolong antara {a} dan {b}")
    return problems


def next_day(rows):
    last = max(dt.date.fromisoformat(e["when"][:10]) for e in rows)
    return last + dt.timedelta(days=1)


def status_of(vid):
    for vj in list(ARCHIVE.glob(f"*/kerja/{vid}-*/video.json")) + list(SERIES.glob(f"tayang-*/kerja/{vid}-*/video.json")):
        v = json.loads(vj.read_text(encoding="utf8"))
        return vj.parts[-4], v.get("youtube_url", "")
    return "", ""


def render(rows, problems):
    today = dt.date.today()
    L = ["# Jadwal upload & tayang (WIB)", "",
         f"Diperbarui {today:%d %b %Y}. Aturan: folder `tayang-YYYY-MM-DD` = **belum di-upload**, tayang di tanggal "
         "itu jam 18:00-20:00 (tiap 30 menit). Setelah dijadwalkan di Studio, foldernya pindah ke `_arsip-sudah-upload/`.",
         "", "## Belum di-upload (drag isi folder UPLOAD-nya)", ""]
    pending = sorted(SERIES.glob("tayang-*"))
    if pending:
        L += ["| Folder | Tayang | Video | Siap? |", "|---|---|---|---|"]
        for d in pending:
            vids = projects(d)
            n_ready = len(list((d / "UPLOAD").glob("*.mp4"))) if (d / "UPLOAD").exists() else 0
            L.append(f"| `{d.name}/UPLOAD` | {d.name[7:]} 18:00-20:00 | {', '.join(v['id'] for v in vids)} | "
                     f"{n_ready}/{len(vids)} {'✅ siap upload' if n_ready == len(vids) == 5 else '⏳ masih diedit'} |")
    else:
        L.append("Tidak ada. Semua sudah di-upload.")
    L += ["", f"Hari kosong berikutnya: **{next_day(rows)}** (folder baru: `tayang-{next_day(rows)}`).", ""]
    L += ["## Cek kalender", "", "\n".join(f"- ⚠️ {p}" for p in problems) if problems
          else "- ✅ Tidak ada jam dobel dan tidak ada hari bolong.", ""]
    L += ["## Kalender", ""]
    cur = None
    for e in rows:
        d = e["when"][:10]
        if d < str(today - dt.timedelta(days=1)):
            continue
        if d != cur:
            cur = d
            L += ["", f"### {dt.date.fromisoformat(d):%a %d %b %Y}", "",
                  "| Jam | ID | Judul | Status | Folder |", "|---|---|---|---|---|"]
        folder, url = status_of(e["id"])
        st = ("✅ di YouTube" + (f" ({url})" if url else "")) if not folder.startswith("tayang-") else "⬜ belum upload"
        L.append(f"| {e['when'][11:16]} | {e['id']} | {e['title']} | {st} | `{folder}` |")
    L += ["", "## Arsip (sudah di YouTube)", "", "| Folder | Video |", "|---|---|"]
    for d in sorted(ARCHIVE.iterdir()) if ARCHIVE.exists() else []:
        vids = projects(d)
        if vids:
            L.append(f"| `_arsip-sudah-upload/{d.name}` | {vids[0]['id']}-{vids[-1]['id']} |")
    (SERIES / "JADWAL-UPLOAD.md").write_text("\n".join(L) + "\n", encoding="utf8")


def main():
    a = sys.argv[1:]
    if a[:1] == ["archive"]:
        src = SERIES / f"tayang-{a[1]}"
        ARCHIVE.mkdir(exist_ok=True)
        shutil.move(str(src), str(ARCHIVE / src.name))
        print("archived", src.name)
    rows = assign()
    problems = check(rows)
    if a[:1] == ["next"]:
        print(f"tayang-{next_day(rows)}")
        return
    render(rows, problems)
    print("\n".join(problems) or "calendar ok", f"| next free day {next_day(rows)}")


if __name__ == "__main__":
    main()
