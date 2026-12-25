# -*- coding: utf-8 -*-
"""
Footage Shorts renderer — cuts vertical Shorts from a client's long video.

What it does
------------
1. Cuts selected source ranges, crops/blur-fills them to 1080x1920, and stitches them.
2. Pulls the creator's own (auto) captions, chunks them into readable Shorts captions,
   highlights numbers / keywords, and burns them in with libass (HarfBuzz-shaped Devanagari).
3. Burns an animated kinetic hook (kicker pill + 2 lines) over the first few seconds.
4. Exports an H.264/AAC MP4 plus a poster frame.

Usage
-----
    python toolkit/footage_short.py path/to/spec.json

The spec is JSON (UTF-8). See clients/shivam/short1.json for a full example.
Requires: ffmpeg/ffprobe (libass), Python 3.10+. No network needed.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# BGR hex (ASS colour order) for the ShortLoop palette
WHITE_BGR = "E7F1F6"   # #F6F1E7
DARK_BGR = "0C0D0B"    # #0B0D0C
DEFAULT_ACCENT_BGR = "3DFFC8"  # #C8FF3D

CAPTION_TAG = re.compile(r"\[[^\]]*\]")


def run(cmd: list[str], cwd: Path | None = None, ok_codes=(0,)) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode not in ok_codes:
        tail = (r.stderr or "")[-1800:]
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(str(c) for c in cmd[:8])}\n{tail}")
    return r


def probe(path: Path) -> tuple[int, int, float]:
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:format=duration", "-of", "json", str(path)])
    d = json.loads(r.stdout)
    s = d["streams"][0]
    return int(s["width"]), int(s["height"]), float(d["format"]["duration"])


def ass_time(t: float) -> str:
    t = max(0.0, float(t))
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def load_tokens(json3: Path) -> list[dict]:
    data = json.loads(Path(json3).read_text(encoding="utf-8"))
    raw: list[tuple[float, str]] = []
    for ev in data.get("events", []):
        if "segs" not in ev:
            continue
        base = ev.get("tStartMs", 0)
        for seg in ev["segs"]:
            txt = CAPTION_TAG.sub(" ", seg.get("utf8", "").replace("\n", " "))
            txt = re.sub(r"\s+", " ", txt).strip()
            if not txt:
                continue
            raw.append(((base + seg.get("tOffsetMs", 0)) / 1000.0, txt))
    raw.sort(key=lambda x: x[0])
    tokens = []
    for i, (st, txt) in enumerate(raw):
        nxt = raw[i + 1][0] if i + 1 < len(raw) else st + 0.8
        en = nxt if 0.05 < nxt - st <= 1.1 else st + 0.35
        tokens.append({"start": st, "end": max(en, st + 0.22), "text": txt})
    return tokens


CLIP_COLOUR_TAGS = ["-color_primaries", "bt709", "-color_trc", "bt709",
                     "-colorspace", "bt709", "-color_range", "tv"]


def probe_trc(path: Path) -> str:
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=color_transfer", "-of", "default=nw=1:nk=1", str(path)])
    return r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""


def sdr_pre(src_trc: str) -> str:
    """HLG / PQ HDR (phone footage) -> SDR BT.709, with highlight tone-mapping."""
    if src_trc not in ("arib-std-b67", "smpte2084"):
        return ""
    return ("zscale=min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def cut_clip(src: Path, dst: Path, start: float, end: float, focus_x: float, layout: str,
             fps: int, src_w: int, src_h: int, src_trc: str = "") -> None:
    dur = round(end - start, 3)
    pre = sdr_pre(src_trc)
    if layout == "blur":
        fg_h = int(round(1080 * src_h / src_w / 2) * 2)
        fg_h = min(1600, max(400, fg_h))
        fc = (
            f"[0:v]{pre}split=2[bg][fg];"
            f"[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"gblur=sigma=30,eq=brightness=-0.10:saturation=0.85[bg];"
            f"[fg]scale=1080:{fg_h}:flags=lanczos[fg];"
            f"[bg][fg]overlay=0:(H-h)/2,setsar=1,fps={fps},unsharp=5:5:0.4:5:5:0[v]"
        )
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
               "-filter_complex", fc, "-map", "[v]", "-map", "0:a:0?",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
               "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", str(fps * 2),
               *CLIP_COLOUR_TAGS,
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
               "-af", "aresample=async=1:first_pts=0", "-t", f"{dur:.3f}",
               "-movflags", "+faststart", str(dst)]
        run(cmd)
        return
    # full-bleed crop
    scaled_w = int(round(src_w * 1920 / src_h / 2.0) * 2)
    scaled_w = max(scaled_w, 1080)
    x = int(round((scaled_w - 1080) * max(0.0, min(1.0, focus_x))))
    vf = (f"{pre}scale={scaled_w}:1920:flags=lanczos,crop=1080:1920:{x}:0,setsar=1,"
          f"fps={fps},unsharp=5:5:0.45:5:5:0.0")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
           "-vf", vf, "-map", "0:v:0", "-map", "0:a:0?",
           "-t", f"{dur:.3f}", "-r", str(fps),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-pix_fmt", "yuv420p", "-profile:v", "high", "-g", str(fps * 2),
           *CLIP_COLOUR_TAGS,
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-af", "aresample=async=1:first_pts=0",
           "-movflags", "+faststart", str(dst)]
    run(cmd)


def mark_accent(text: str, accent_bgr: str, white_bgr: str) -> str:
    """Convert [accent words] markers to ASS colour tags."""
    out = text
    out = out.replace("[", "{\\c&H" + accent_bgr + "&}").replace("]", "{\\c&H" + white_bgr + "&}")
    return out


def token_is_accent(core: str, keywords: list[str], auto_digits: bool) -> bool:
    if auto_digits and re.search(r"\d", core):
        return True
    low = core.casefold()
    return any(k.casefold() in low for k in keywords if k)


def build_chunks(tokens: list[dict], start: float, end: float, clip_dur: float, cap_cfg: dict,
                 offset: float, keywords: list[str], accent_bgr: str) -> list[dict]:
    max_chars = int(cap_cfg.get("max_chars", 30))
    max_words = int(cap_cfg.get("max_words", 5))
    gap_break = float(cap_cfg.get("gap_break", 0.9))
    auto_digits = bool(cap_cfg.get("auto_digits", True))
    max_accents = int(cap_cfg.get("max_accents", 2))

    toks = [t for t in tokens if t["start"] >= start - 0.35 and t["end"] > start + 0.05 and t["start"] < end - 0.12]
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for t in toks:
        ls = max(0.0, t["start"] - start)
        le = min(clip_dur, max(t["end"] - start, ls + 0.25))
        item = {"text": t["text"], "ls": ls, "le": le}
        if cur:
            prev = cur[-1]
            cur_chars = len(" ".join(x["text"] for x in cur))
            gap = ls - prev["ls"]
            sentence_end = prev["text"].endswith(("।", "?", "!"))
            if (cur_chars + 1 + len(item["text"]) > max_chars or len(cur) >= max_words
                    or gap > gap_break or sentence_end):
                groups.append(cur)
                cur = []
        cur.append(item)
    if cur:
        groups.append(cur)

    out = []
    for i, grp in enumerate(groups):
        cs = grp[0]["ls"]
        ce = min(clip_dur, grp[-1]["le"] + 0.14)
        extends = " ".join(x["text"] for x in grp).rstrip().endswith(("।", "?", "!"))
        if not extends:
            ce = min(clip_dur, grp[-1]["le"] + 0.06)
        if ce - cs < 0.62:
            ce = min(clip_dur, cs + 0.62)
        if i + 1 < len(groups):
            nxt = groups[i + 1][0]["ls"]
            if ce > nxt - 0.02:
                ce = max(cs + 0.22, nxt - 0.02)
        out.append({"start": cs, "end": ce, "tokens": grp})

    # build ASS text with accent highlighting (cap the number of accent tokens per caption)
    events = []
    for ch in out:
        accent_flags = [token_is_accent(x["text"], keywords, auto_digits) for x in ch["tokens"]]
        if sum(accent_flags) > max_accents:
            kept = 0
            for j, flag in enumerate(accent_flags):
                if flag and kept < max_accents:
                    kept += 1
                else:
                    accent_flags[j] = False
        parts = []
        for x, flag in zip(ch["tokens"], accent_flags):
            tx = x["text"].replace("{", "(").replace("}", ")")
            if flag:
                parts.append("{\\c&H" + accent_bgr + "&}" + tx + "{\\c&H" + WHITE_BGR + "&}")
            else:
                parts.append(tx)
        text = re.sub(r"\s+", " ", " ".join(parts)).strip()
        events.append({"start": offset + ch["start"], "end": offset + ch["end"], "text": text,
                       "plain": " ".join(x["text"] for x in ch["tokens"])})
    return events


def build_ass(spec: dict, offsets: list[float], clip_durs: list[float], tokens: list[dict]) -> tuple[str, list[dict]]:
    hook = spec.get("hook", {})
    cap_cfg = spec.get("captions", {})
    hook_dur = float(hook.get("duration", 3.0))
    accent_bgr = (hook.get("accent", "#C8FF3D")).lstrip("#")
    accent_bgr = accent_bgr[4:6] + accent_bgr[2:4] + accent_bgr[0:2]
    hook_size = int(hook.get("size", 104))
    kicker_size = int(hook.get("kicker_size", 32))
    cap_size = int(cap_cfg.get("size", 66))
    cap_y = int(cap_cfg.get("y", 1540))
    flash = bool(cap_cfg.get("flash", True))
    keywords = cap_cfg.get("keywords", [])

    ass = []
    ass.append("\ufeff[Script Info]")
    ass.append("ScriptType: v4.00+")
    ass.append("PlayResX: 1080")
    ass.append("PlayResY: 1920")
    ass.append("WrapStyle: 0")
    ass.append("ScaledBorderAndShadow: yes")
    ass.append("YCbCr Matrix: TV.709")
    ass.append("")
    ass.append("[V4+ Styles]")
    ass.append("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
               "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
               "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
    # Spacing MUST stay 0: libass/DirectWrite falls back to unshaped glyphs (dotted circles)
    # for Devanagari conjuncts when letter-spacing is non-zero.
    ass.append(f"Style: Kick,Nirmala UI,{kicker_size},&H00{DARK_BGR},&H000000FF,&H00{accent_bgr},&H00000000,"
               f"-1,0,0,0,100,100,0,0,3,11,0,7,90,90,0,1")
    ass.append(f"Style: Hook,Nirmala UI,{hook_size},&H00{WHITE_BGR},&H000000FF,&H00{DARK_BGR},&H99000000,"
               f"-1,0,0,0,100,100,0,0,1,10,5,7,90,90,0,1")
    badge_cfg = spec.get("badges", {})
    badge_size = int(badge_cfg.get("size", 38))
    badge_x = int(badge_cfg.get("x", 64))
    badge_y = int(badge_cfg.get("y", 150))
    ass.append(f"Style: Badge,Nirmala UI,{badge_size},&H00{DARK_BGR},&H000000FF,&H00{accent_bgr},&H00000000,"
               f"-1,0,0,0,100,100,0,0,3,12,0,7,90,90,0,1")
    ass.append(f"Style: Cap,Nirmala UI,{cap_size},&H00{WHITE_BGR},&H000000FF,&H00{DARK_BGR},&H99000000,"
               f"-1,0,0,0,100,100,0,0,1,5,3,2,60,60,0,1")
    ass.append("")
    ass.append("[Events]")
    ass.append("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text")

    # --- hook ---
    hx = int(hook.get("x", 68))
    hy = int(hook.get("y", 1180))
    kicker = hook.get("kicker", "")
    lines = hook.get("lines", [])
    if kicker:
        ev = (f"Dialogue: 0,{ass_time(0)},0:00:{max(0.05, hook_dur - 0.03):05.2f},Kick,,0,0,0,,"
              f"{{\\an7\\pos({hx},{hy})\\fad(80,150)}}{kicker}")
        ass.append(ev)
    line_y = hy + kicker_size + 48
    for i, raw in enumerate(lines):
        if isinstance(raw, dict):
            txt = raw.get("text", "")
            size = int(raw.get("size", hook_size))
            gap = int(raw.get("gap", round(hook_size * 1.16)))
        else:
            txt, size, gap = raw, hook_size, int(round(hook_size * 1.16))
        txt = mark_accent(txt, accent_bgr, WHITE_BGR)
        start = 0.08 + 0.17 * i
        ev = (f"Dialogue: 0,{ass_time(start)},0:00:{max(start + 0.1, hook_dur - 0.03):05.2f},Hook,,0,0,0,,"
              f"{{\\an7\\pos({hx},{line_y})\\fad(90,140)\\fscx108\\fscy108\\t(0,240,\\fscx100\\fscy100)}}"
              f"{{\\fs{size}}}{txt}")
        ass.append(ev)
        line_y += gap

    # --- per-clip time / step badges (top-left pill) ---
    for i, clip in enumerate(spec["clips"]):
        badge = str(clip.get("badge", "")).replace("{", "(").replace("}", ")").strip()
        if not badge:
            continue
        bs = max(0.05, offsets[i] + 0.04)
        be = max(bs + 0.2, offsets[i] + clip_durs[i] - 0.12)
        ass.append(f"Dialogue: 0,{ass_time(bs)},{ass_time(be)},Badge,,0,0,0,,"
                   f"{{\\an7\\pos({badge_x},{badge_y})\\fad(120,120)}}{badge}")

    # --- captions ---
    all_caps: list[dict] = []
    for i, clip in enumerate(spec["clips"]):
        caps = build_chunks(tokens, float(clip["start"]), float(clip["end"]), clip_durs[i],
                            cap_cfg, offsets[i], keywords, accent_bgr)
        all_caps.extend(caps)
    clean = []
    for c in all_caps:
        st, en, text = c["start"], c["end"], c["text"]
        if en <= hook_dur + 0.04:
            continue
        if st < hook_dur + 0.02:
            st = hook_dur + 0.02
        if en - st < 0.18:
            continue
        clean.append({**c, "start": st, "end": en})
    for i, c in enumerate(clean):
        # never overlap the previous / next caption
        if i > 0 and c["start"] < clean[i - 1]["end"] + 0.02:
            clean[i - 1]["end"] = max(clean[i - 1]["start"] + 0.15, c["start"] - 0.02)
        if i + 1 < len(clean) and c["end"] > clean[i + 1]["start"] - 0.02:
            c["end"] = max(c["start"] + 0.15, clean[i + 1]["start"] - 0.02)
        pop = "\\fscx106\\fscy106\\t(0,110,\\fscx100\\fscy100)" if flash else ""
        ass.append(f"Dialogue: 0,{ass_time(c['start'])},{ass_time(c['end'])},Cap,,0,0,0,,"
                   f"{{\\an2\\pos(540,{cap_y})\\fad(45,30){pop}}}{c['text']}")
    return "\n".join(ass) + "\n", clean


def render(spec_path: Path, keep_work: bool = True) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    base_dir = spec_path.parent if spec.get("relative_to_spec", True) else ROOT

    def resolve(p: str) -> Path:
        q = Path(p)
        return q if q.is_absolute() else (base_dir / q).resolve()

    src = resolve(spec["source"])
    out = resolve(spec["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    work = resolve(spec.get("workdir", str(Path(spec["out"]).with_suffix("")) + "_work"))
    work.mkdir(parents=True, exist_ok=True)
    fps = int(spec.get("fps", 30))
    layout = spec.get("layout", "crop")
    src_w, src_h, src_dur = probe(src)
    src_trc = probe_trc(src)
    print(f"source: {src.name} {src_w}x{src_h} {src_dur:.2f}s trc={src_trc or '-'} | "
          f"layout={layout} fps={fps}")

    # 1. clips
    clip_files, clip_durs = [], []
    for i, clip in enumerate(spec["clips"]):
        s, e = float(clip["start"]), float(clip["end"])
        e = min(e, src_dur)
        dst = work / f"clip_{i:02d}.mp4"
        focus = float(clip.get("focus_x", 0.5))
        clip_layout = clip.get("layout", layout)
        print(f"  clip {i+1}/{len(spec['clips'])}: {s:.2f}-{e:.2f}s ({e-s:.2f}s) "
              f"focus_x={focus} layout={clip_layout}")
        cut_clip(src, dst, s, e, focus, clip_layout, fps, src_w, src_h, src_trc)
        _, _, d = probe(dst)
        clip_files.append(dst)
        clip_durs.append(d)
    offsets = []
    acc = 0.0
    for d in clip_durs:
        offsets.append(acc)
        acc += d
    total = acc
    print(f"timeline: {total:.2f}s across {len(clip_files)} clips")

    # 2. concat (stream copy; all clips share identical encode settings)
    concat_txt = work / "concat.txt"
    concat_txt.write_text("".join(f"file '{f.name}'\n" for f in clip_files), encoding="utf-8")
    base = work / "base.mp4"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
         "-i", concat_txt.name, "-c", "copy", "-movflags", "+faststart", base.name], cwd=work)
    _, _, base_dur = probe(base)
    print(f"base: {base_dur:.2f}s")

    # 3. captions + hook (ASS)
    subs_path = Path(spec["subs_source"])
    tokens = load_tokens(resolve(str(subs_path))) if spec.get("subs_source") else []
    ass_text, caps = build_ass(spec, offsets, clip_durs, tokens)
    ass_file = work / "captions.ass"
    ass_file.write_text(ass_text, encoding="utf-8")
    print(f"captions: {len(caps)} chunks | first: {caps[0]['plain'] if caps else '-'}")

    # 4. final burn-in
    norm = spec.get("audio_norm", {})
    if norm.get("enabled", True):
        af = (f"highpass=f=70,loudnorm=I={norm.get('I', -14)}:TP={norm.get('TP', -1.5)}:"
              f"LRA={norm.get('LRA', 11)}")
        audio_tail = ["-af", af, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        audio_tail = ["-c:a", "copy"]
    crf = int(spec.get("final_crf", 20))
    final_cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", "base.mp4",
                 "-vf", "ass=captions.ass", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                 "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.2", "-r", str(fps),
                 *CLIP_COLOUR_TAGS, *audio_tail, "-movflags", "+faststart", str(out)]
    run(final_cmd, cwd=work)
    _, _, out_dur = probe(out)

    # 5. poster + QA frames
    hook_dur = float(spec.get("hook", {}).get("duration", 3.0))
    poster = resolve(spec.get("poster", str(Path(spec["out"]).with_suffix("")) + "-poster.jpg"))
    qa_dir = work / "qa"
    qa_dir.mkdir(exist_ok=True)
    shots = {"poster": min(1.5, hook_dur * 0.5)}
    for j, tt in enumerate(spec.get("qa_times", [])):
        shots[f"qa_{j+1:02d}"] = float(tt)
    for name, tt in shots.items():
        tt = min(max(0.0, tt), max(0.0, out_dur - 0.1))
        dst = poster if name == "poster" else qa_dir / f"{name}.jpg"
        dst.parent.mkdir(parents=True, exist_ok=True)
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{tt:.2f}", "-i", str(out),
             "-frames:v", "1", "-q:v", "2", str(dst)])
    cap_dump = work / "captions.json"
    cap_dump.write_text(json.dumps(caps, ensure_ascii=False, indent=2), encoding="utf-8")

    if not keep_work:
        shutil.rmtree(work, ignore_errors=True)
    print(f"done: {out} ({out_dur:.2f}s) | poster: {poster}")
    return {"out": str(out), "poster": str(poster), "duration": out_dur, "captions": len(caps),
            "workdir": str(work)}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Cut a vertical Short from a client's long video")
    ap.add_argument("spec", help="path to spec JSON")
    ap.add_argument("--clean", action="store_true", help="delete the work directory after rendering")
    args = ap.parse_args()
    info = render(Path(args.spec).resolve(), keep_work=not args.clean)
    print(json.dumps({k: v for k, v in info.items() if k != "workdir"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
