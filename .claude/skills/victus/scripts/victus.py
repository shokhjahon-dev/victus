#!/usr/bin/env python3
"""Victus — bitta buyruq bilan avtomatik video montaj.

Besh ichki modul bitta quvur (pipeline) bo'lib ishlaydi:
  setup    — ffmpeg, papkalar va sozlamalarni tayyorlaydi
  route    — har bir videoni o'lchab, qaysi yo'l bilan montaj qilishni tanlaydi
  mem      — sozlamalar va bajarilgan ishlar tarixini saqlaydi
  headroom — ffmpeg'ning uzun chiqishini log faylga yozib, qisqa xulosa beradi
  observer — foydalanuvchi tuzatishlarini yig'ib, standartni o'zgartirishni taklif qiladi

Faqat Python standart kutubxonasi va ffmpeg/ffprobe kerak.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".3gp", ".flv", ".wmv"}

DEFAULTS = {
    "format": "auto",          # auto | 16x9 | 9x16 | 1x1 | orig
    "fit": "auto",             # auto | pad | crop
    "cut_silence": True,
    "silence_db": -35,         # shu darajadan past ovoz jimlik hisoblanadi
    "silence_min": 0.7,        # shuncha soniyadan uzun jimlik kesiladi
    "silence_pad": 0.15,       # gap boshi/oxirida qoldiriladigan nafas
    "normalize_audio": True,
    "title_seconds": 3,
    "auto_subs": True,         # Whisper bilan avtomatik subtitr
    "whisper_model": "small",  # tiny | base | small | medium | large-v3
    "subs_lang": "auto",       # auto yoki til kodi: uz, ru, en ...
    "crf": 20,                 # sifat: kichik son = yuqori sifat, katta fayl
    "preset": "medium",
    "audio_bitrate": "160k",
    "max_fps": 60,
    "out_dir": "victus-out",
}

SIZES = {"16x9": (1920, 1080), "9x16": (1080, 1920), "1x1": (1080, 1080)}


def die(msg):
    print(f"XATO: {msg}", file=sys.stderr)
    sys.exit(1)


# ───────────────────────── mem ─────────────────────────

def state_dir():
    d = Path.cwd() / ".victus"
    d.mkdir(exist_ok=True)
    return d


def load_config():
    cfg = dict(DEFAULTS)
    p = state_dir() / "config.json"
    if p.exists():
        try:
            cfg.update(json.loads(p.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            die(f"{p} buzilgan (JSON emas). Tuzating yoki o'chirib tashlang.")
    else:
        p.write_text(json.dumps(DEFAULTS, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return cfg


def save_config(cfg):
    keep = {k: cfg[k] for k in DEFAULTS}
    (state_dir() / "config.json").write_text(
        json.dumps(keep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_value(key, raw):
    if key not in DEFAULTS:
        die(f"Noma'lum sozlama: {key}. Mavjudlari: {', '.join(DEFAULTS)}")
    kind = type(DEFAULTS[key])
    try:
        if kind is bool:
            if raw.lower() in ("true", "1", "ha", "yes", "on"):
                return True
            if raw.lower() in ("false", "0", "yoq", "yo'q", "no", "off"):
                return False
            raise ValueError
        if kind in (int, float):
            v = float(raw)
            return int(v) if kind is int and v == int(v) else v
    except ValueError:
        die(f"{key} uchun noto'g'ri qiymat: {raw}")
    if key == "format" and raw not in ("auto", "orig", *SIZES):
        die("format: auto, 16x9, 9x16, 1x1 yoki orig bo'lishi kerak")
    if key == "fit" and raw not in ("auto", "pad", "crop"):
        die("fit: auto, pad yoki crop bo'lishi kerak")
    return raw


def log_history(entry):
    with (state_dir() / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ───────────────────────── setup ─────────────────────────

def setup():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            die(f"{tool} topilmadi. O'rnating: https://ffmpeg.org/download.html")
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"],
                             capture_output=True, text=True).stdout
    return {name: bool(re.search(rf"\s{name}\s", filters))
            for name in ("drawtext", "subtitles", "loudnorm")}


def find_font():
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip() and Path(r.stdout.strip()).exists():
            return r.stdout.strip()
    for pat in ("/usr/share/fonts", "/Library/Fonts", "/System/Library/Fonts", "C:/Windows/Fonts"):
        root = Path(pat)
        if root.exists():
            for f in sorted(root.rglob("*")):
                if f.suffix.lower() in (".ttf", ".otf"):
                    return str(f)
    return None


# ───────────────────────── route ─────────────────────────

def collect_inputs(paths):
    files = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            found = sorted(f for f in p.iterdir() if f.suffix.lower() in VIDEO_EXT)
            if not found:
                die(f"{p} papkasida video topilmadi")
            files += found
        elif p.is_file():
            files.append(p)
        else:
            die(f"Fayl topilmadi: {p}")
    if not files:
        die("Video berilmadi")
    return [f.resolve() for f in files]


def probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        die(f"{path.name} o'qilmadi: {r.stderr.strip()[:200]}")
    data = json.loads(r.stdout)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"
              and s.get("disposition", {}).get("attached_pic") != 1), None)
    if not v:
        die(f"{path.name} ichida video oqimi yo'q")
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(v.get("tags", {}).get("rotate", rot))
    if abs(rot) % 180 == 90:
        w, h = h, w
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    dur = float(data["format"].get("duration") or v.get("duration") or 0)
    if dur <= 0:
        die(f"{path.name} davomiyligi aniqlanmadi")
    return {"path": path, "w": w, "h": h, "fps": fps, "dur": dur, "audio": a is not None}


def route(infos, cfg):
    """Videoning o'ziga qarab montaj yo'lini tanlaydi."""
    first = infos[0]
    fmt = cfg["format"]
    if fmt == "auto":
        ratio = first["w"] / first["h"]
        fmt = "16x9" if ratio > 1.2 else "9x16" if ratio < 0.83 else "1x1"
    if fmt == "orig":
        tw, th = first["w"] - first["w"] % 2, first["h"] - first["h"] % 2
    else:
        tw, th = SIZES[fmt]
    fps = first["fps"] if 1 <= first["fps"] <= cfg["max_fps"] else (cfg["max_fps"] if first["fps"] > cfg["max_fps"] else 30)
    return {"format": fmt, "w": tw, "h": th, "fps": round(fps, 3)}


# ───────────────────────── headroom ─────────────────────────

class Runner:
    """ffmpeg chiqishini log faylga yozadi; ekranga faqat kerakli qismi chiqadi."""

    def __init__(self, log_path):
        self.log_path = log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("", encoding="utf-8")

    def run(self, cmd, label):
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(f"\n===== {label} =====\n$ {' '.join(map(str, cmd))}\n{r.stderr}\n")
        if r.returncode != 0:
            tail = "\n".join(r.stderr.strip().splitlines()[-12:])
            die(f"{label} bajarilmadi. To'liq log: {self.log_path}\n{tail}")
        return r.stderr


# ───────────────────────── montaj ─────────────────────────

def keep_segments(info, cfg, runner):
    """Jimlikni topib, qoladigan bo'laklarni qaytaradi. None = kesish shart emas."""
    if not (cfg["cut_silence"] and info["audio"]):
        return None
    err = runner.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(info["path"]), "-vn", "-af",
         f"silencedetect=noise={cfg['silence_db']}dB:d={cfg['silence_min']}", "-f", "null", "-"],
        f"jimlikni aniqlash: {info['path'].name}")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", err)]
    if not starts:
        return None
    if len(ends) < len(starts):
        ends.append(info["dur"])
    pad, dur = cfg["silence_pad"], info["dur"]
    keeps, cursor = [], 0.0
    for s, e in zip(starts, ends):
        s, e = max(0.0, s) + pad, min(dur, e) - pad
        if e <= s:
            continue
        if s - cursor > 0.2:
            keeps.append((cursor, s))
        cursor = e
    if dur - cursor > 0.2:
        keeps.append((cursor, dur))
    kept = sum(b - a for a, b in keeps)
    if not keeps or dur - kept < 0.5:
        return None
    return keeps


# ───────────────────────── whisper ─────────────────────────

_MODEL = {}


def transcribe(info, cfg, lang):
    """Manba vaqtida (start, end, so'z) ro'yxati va aniqlangan tilni qaytaradi."""
    import numpy as np
    from faster_whisper import WhisperModel
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(info["path"]), "-vn",
         "-f", "f32le", "-ac", "1", "-ar", "16000", "-"], capture_output=True)
    if raw.returncode != 0:
        raise RuntimeError(raw.stderr.decode(errors="replace")[-200:])
    audio = np.frombuffer(raw.stdout, np.float32)
    name = cfg["whisper_model"]
    if name not in _MODEL:
        _MODEL[name] = WhisperModel(name, device="cpu", compute_type="int8")
    segments, meta = _MODEL[name].transcribe(
        audio, language=None if lang == "auto" else lang,
        word_timestamps=True, vad_filter=True)
    words = [(w.start, w.end, w.word.strip()) for s in segments for w in (s.words or []) if w.word.strip()]
    return words, meta.language


def remap(t, keep):
    """Manba vaqtini jimlik kesilgandan keyingi vaqtga o'tkazadi."""
    if not keep:
        return t
    acc = 0.0
    for a, b in keep:
        if t < a:
            return acc
        if t <= b:
            return acc + t - a
        acc += b - a
    return acc


def srt_time(t):
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def make_cues(words, max_chars):
    cues, cur = [], None
    for st, en, w in words:
        if cur and (len(cur[2]) + 1 + len(w) > max_chars or st - cur[1] > 0.8
                    or en - cur[0] > 5 or cur[2][-1] in ".?!"):
            cues.append(cur)
            cur = None
        cur = [st, en, w] if cur is None else [cur[0], en, cur[2] + " " + w]
    if cur:
        cues.append(cur)
    for i, c in enumerate(cues):
        c[1] = max(c[1], c[0] + 0.4)
        if i + 1 < len(cues):
            c[1] = min(c[1], cues[i + 1][0])
    return [c for c in cues if c[1] > c[0]]


def auto_subtitles(infos, segs, cfg, plan, lang, srt_path):
    """Hamma manbani transkripsiya qilib, tayyor video vaqtiga mos .srt yozadi."""
    words, offset, langs = [], 0.0, []
    for info, keep in zip(infos, segs):
        dur = sum(b - a for a, b in keep) if keep else info["dur"]
        if info["audio"]:
            found, detected = transcribe(info, cfg, lang)
            langs.append(detected)
            for st, en, w in found:
                mid = (st + en) / 2
                if keep and not any(a <= mid <= b for a, b in keep):
                    continue
                words.append((offset + remap(st, keep), offset + remap(en, keep), w))
        offset += dur
    cues = make_cues(words, 22 if plan["format"] == "9x16" else 42)
    if not cues:
        return 0, (langs[0] if langs else "?")
    srt_path.write_text("".join(
        f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n\n" for i, (a, b, text) in enumerate(cues, 1)),
        encoding="utf-8")
    return len(cues), langs[0]


def esc_path(p):
    """ffmpeg filter ichidagi (bittalik qo'shtirnoqdagi) fayl yo'li uchun qochirish."""
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")


def build_filter(infos, segs, plan, cfg, caps, title_file, font, subs):
    parts, pairs, notes = [], [], []
    w, h, fps = plan["w"], plan["h"], plan["fps"]
    for i, (info, keep) in enumerate(zip(infos, segs)):
        same_orient = (info["w"] >= info["h"]) == (w >= h)
        fit = cfg["fit"] if cfg["fit"] != "auto" else ("pad" if same_orient else "crop")
        if fit == "crop":
            geom = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        else:
            geom = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        sel = asel = ""
        dur = info["dur"]
        if keep:
            expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)
            sel = f"select='{expr}',setpts=N/FRAME_RATE/TB,"
            asel = f"aselect='{expr}',asetpts=N/SR/TB,"
            dur = sum(b - a for a, b in keep)
        parts.append(f"[{i}:v:0]fps={fps},{sel}{geom},setsar=1,format=yuv420p[v{i}]")
        if info["audio"]:
            parts.append(f"[{i}:a:0]{asel}aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={dur:.3f}[a{i}]")
        pairs.append(f"[v{i}][a{i}]")
    parts.append(f"{''.join(pairs)}concat=n={len(infos)}:v=1:a=1[vc][ac]")

    vchain = []
    if title_file:
        if caps["drawtext"] and font:
            size = max(28, int(min(w, h) * 0.07))
            vchain.append(
                f"drawtext=fontfile='{esc_path(font)}':textfile='{esc_path(title_file)}':"
                f"fontsize={size}:fontcolor=white:borderw={max(2, size // 14)}:bordercolor=black@0.85:"
                f"x=(w-text_w)/2:y=(h-text_h)/2:enable='lt(t,{cfg['title_seconds']})'")
        else:
            notes.append("sarlavha qo'yilmadi (ffmpeg'da drawtext yoki shrift yo'q)")
    if subs:
        if caps["subtitles"]:
            vchain.append(f"subtitles='{esc_path(subs)}'")
        else:
            notes.append("subtitr qo'yilmadi (ffmpeg'da libass yo'q)")
    parts.append(f"[vc]{','.join(vchain) or 'null'}[vout]")

    any_audio = any(i["audio"] for i in infos)
    if cfg["normalize_audio"] and any_audio and caps["loudnorm"]:
        parts.append("[ac]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]")
    else:
        parts.append("[ac]anull[aout]")
    return ";".join(parts), notes


def unique_out(out_dir, stem, suffix):
    out_dir.mkdir(parents=True, exist_ok=True)
    cand, n = out_dir / f"{stem}_{suffix}.mp4", 2
    while cand.exists():
        cand = out_dir / f"{stem}_{suffix}_{n}.mp4"
        n += 1
    return cand


def fmt_t(sec):
    m, s = divmod(int(round(sec)), 60)
    return f"{m}:{s:02d}"


def cmd_run(args):
    caps = setup()
    cfg = load_config()
    for key in ("format", "fit"):
        if getattr(args, key):
            cfg[key] = parse_value(key, getattr(args, key))
    if args.no_silence:
        cfg["cut_silence"] = False
    if args.out:
        cfg["out_dir"] = args.out
    if args.no_subs:
        cfg["auto_subs"] = False
    lang = args.lang or cfg["subs_lang"]

    files = collect_inputs(args.inputs)
    infos = [probe(f) for f in files]
    plan = route(infos, cfg)

    out_dir = Path(cfg["out_dir"]).expanduser()
    out_dir = out_dir if out_dir.is_absolute() else Path.cwd() / out_dir
    out = unique_out(out_dir, files[0].stem, f"montaj_{plan['format']}")
    runner = Runner(out_dir / "logs" / (out.stem + ".log"))

    segs = [keep_segments(i, cfg, runner) for i in infos]

    with tempfile.TemporaryDirectory(prefix="victus_") as tmp:
        tmp = Path(tmp)
        title_file = subs = None
        if args.title:
            title_file = tmp / "title.txt"
            title_file.write_text(args.title, encoding="utf-8")
        if args.subs:
            src = Path(args.subs).expanduser()
            if not src.is_file():
                die(f"Subtitr fayli topilmadi: {src}")
            subs = tmp / ("subs" + src.suffix.lower())
            shutil.copyfile(src, subs)
        auto_note, sub_info = None, None
        if not subs and cfg["auto_subs"] and any(i["audio"] for i in infos):
            srt_out = out.with_suffix(".srt")
            try:
                count, found_lang = auto_subtitles(infos, segs, cfg, plan, lang, srt_out)
                if count:
                    subs = tmp / "subs.srt"
                    shutil.copyfile(srt_out, subs)
                    sub_info = (count, found_lang, srt_out)
                else:
                    auto_note = "avtomatik subtitr: nutq topilmadi"
            except ImportError:
                auto_note = ("avtomatik subtitr o'tkazib yuborildi: faster-whisper o'rnatilmagan "
                             "(pip install faster-whisper)")
            except Exception as e:  # model yuklanmadi, tarmoq yo'q va h.k.
                auto_note = f"avtomatik subtitr ishlamadi: {str(e)[:160]}"
        graph, notes = build_filter(infos, segs, plan, cfg, caps, title_file,
                                    find_font() if title_file else None, subs)
        if auto_note:
            notes.append(auto_note)
        cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y"]
        for f in files:
            cmd += ["-i", str(f)]
        cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", str(cfg["preset"]), "-crf", str(cfg["crf"]),
                "-c:a", "aac", "-b:a", str(cfg["audio_bitrate"]),
                "-movflags", "+faststart", str(out)]
        runner.run(cmd, "montaj va eksport")

    res = probe(out)
    src_total = sum(i["dur"] for i in infos)
    cut = sum(i["dur"] - sum(b - a for a, b in k) for i, k in zip(infos, segs) if k)
    size_mb = out.stat().st_size / 1e6
    try:
        shown = out.relative_to(Path.cwd())
    except ValueError:
        shown = out

    print("VICTUS: tayyor")
    print(f"  natija:    {shown}")
    print(f"  format:    {plan['format']}  {res['w']}x{res['h']}  {plan['fps']:g} fps  {size_mb:.1f} MB")
    print(f"  manba:     {len(infos)} ta fayl, jami {fmt_t(src_total)}")
    print(f"  natija:    {fmt_t(res['dur'])}" + (f"  (jimlik kesildi: {fmt_t(cut)})" if cut else "  (kesiladigan jimlik topilmadi)" if cfg["cut_silence"] else ""))
    if sub_info:
        print(f"  subtitr:   avtomatik, til: {sub_info[1]}, {sub_info[0]} qator -> {sub_info[2].name}")
    extras = [x for x, on in (("sarlavha", args.title), ("subtitr (fayldan)", args.subs),
                              ("ovoz tekislandi", cfg["normalize_audio"] and any(i["audio"] for i in infos))) if on]
    if extras:
        print(f"  qo'shimcha: {', '.join(extras)}")
    for n in notes:
        print(f"  DIQQAT:    {n}")
    print(f"  log:       {runner.log_path.relative_to(Path.cwd()) if runner.log_path.is_relative_to(Path.cwd()) else runner.log_path}")

    log_history({
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
        "inputs": [f.name for f in files], "output": str(shown), "format": plan["format"],
        "source_sec": round(src_total, 1), "result_sec": round(res["dur"], 1),
        "cut_sec": round(cut, 1), "title": bool(args.title), "subs": bool(args.subs or sub_info),
    })
    hint = observer_hint()
    if hint:
        print(hint)


# ───────────────────────── observer ─────────────────────────

def obs_path():
    return state_dir() / "observations.jsonl"


def read_obs():
    p = obs_path()
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def pending_suggestions(cfg):
    counts = Counter(o["setting"] for o in read_obs() if o.get("setting"))
    out = []
    for setting, n in counts.items():
        key, _, val = setting.partition("=")
        if n >= 2 and key in DEFAULTS and str(cfg.get(key)).lower() != val.lower():
            out.append((key, val, n))
    return out


def observer_hint():
    sug = pending_suggestions(load_config())
    if not sug:
        return ""
    items = ", ".join(f"{k}={v} ({n} marta)" for k, v, n in sug)
    return f"  KUZATUV:   takrorlangan tuzatish bor: {items}. Standart qilishni taklif qiling."


def cmd_observe(args):
    if args.setting:
        key, sep, val = args.setting.partition("=")
        if not sep:
            die("--setting kalit=qiymat ko'rinishida bo'lishi kerak")
        parse_value(key, val)
    entry = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "note": args.note}
    if args.setting:
        entry["setting"] = args.setting
    with obs_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print("Kuzatuv yozildi.")
    hint = observer_hint()
    if hint:
        print(hint)


def cmd_review(_args):
    obs = read_obs()
    if not obs:
        print("Hali kuzatuv yo'q.")
        return
    print(f"Kuzatuvlar: {len(obs)} ta")
    for o in obs[-15:]:
        print(f"  {o['time'][:10]}  {o['note']}" + (f"  [{o['setting']}]" if o.get("setting") else ""))
    sug = pending_suggestions(load_config())
    if sug:
        print("Standart qilishga nomzodlar:")
        for k, v, n in sug:
            print(f"  victus.py config set {k} {v}    # {n} marta so'ralgan")
    else:
        print("Standartni o'zgartirishga nomzod yo'q.")


def cmd_config(args):
    cfg = load_config()
    if args.action == "set":
        if not args.key or args.value is None:
            die("Ishlatish: config set <kalit> <qiymat>")
        cfg[args.key] = parse_value(args.key, args.value)
        save_config(cfg)
        print(f"Saqlandi: {args.key} = {cfg[args.key]}")
    else:
        for k in DEFAULTS:
            print(f"  {k} = {cfg[k]}")


def cmd_history(_args):
    p = state_dir() / "history.jsonl"
    if not p.exists():
        print("Hali montaj qilinmagan.")
        return
    for line in p.read_text(encoding="utf-8").splitlines()[-10:]:
        e = json.loads(line)
        print(f"  {e['time'][:16]}  {e['format']}  {fmt_t(e['source_sec'])} -> {fmt_t(e['result_sec'])}  {e['output']}")


def main():
    ap = argparse.ArgumentParser(prog="victus.py", description="Avtomatik video montaj")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="videoni montaj qilish")
    r.add_argument("inputs", nargs="+", help="video fayllar yoki papka (berilgan tartibda ulanadi)")
    r.add_argument("--format", choices=["auto", "16x9", "9x16", "1x1", "orig"])
    r.add_argument("--fit", choices=["auto", "pad", "crop"])
    r.add_argument("--title", help="boshida ko'rinadigan sarlavha matni")
    r.add_argument("--subs", help="videoga yoziladigan .srt yoki .ass fayl")
    r.add_argument("--no-silence", action="store_true", help="jimlikni kesmaslik")
    r.add_argument("--no-subs", action="store_true", help="avtomatik subtitr qo'ymaslik")
    r.add_argument("--lang", help="nutq tili kodi (uz, ru, en ...); berilmasa o'zi aniqlaydi")
    r.add_argument("--out", help="natija papkasi")
    r.set_defaults(fn=cmd_run)

    c = sub.add_parser("config", help="sozlamalarni ko'rish yoki o'zgartirish")
    c.add_argument("action", choices=["show", "set"])
    c.add_argument("key", nargs="?")
    c.add_argument("value", nargs="?")
    c.set_defaults(fn=cmd_config)

    o = sub.add_parser("observe", help="foydalanuvchi tuzatishini yozib qo'yish")
    o.add_argument("note")
    o.add_argument("--setting", help="shu tuzatishga mos sozlama, masalan format=9x16")
    o.set_defaults(fn=cmd_observe)

    sub.add_parser("review", help="kuzatuvlar va takliflarni ko'rish").set_defaults(fn=cmd_review)
    sub.add_parser("history", help="oxirgi montajlar").set_defaults(fn=cmd_history)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
