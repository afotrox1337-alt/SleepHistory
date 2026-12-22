#!/usr/bin/env python3
"""Sleep History bot: one long video + 2 Shorts."""
import asyncio, html, io, json, math, os, random, re, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

MODELS = ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash-lite", "gemini-2.5-flash"]
VOICES = ["en-US-AndrewNeural", "en-GB-RyanNeural", "en-US-AriaNeural"]
COOLDOWN_SECONDS = 259200
VISUAL_SECONDS, SLIDE, FADE, FPS = 780, 28, 2, 15
MIN_SECONDS, CHAPTERS, MAX_CHAPTERS = 35 * 60, 7, 8
DIM = "colorchannelmixer=rr=0.66:gg=0.61:bb=0.52"   # about 40% darker, warm
ROOT = Path(__file__).resolve().parent
STATE, OUT = ROOT / "state.json", ROOT / "output"
UA = {"User-Agent": f"SleepHistoryBot/1.0 (https://github.com/{os.getenv('GITHUB_REPOSITORY', 'local/bot')})"}
BLOCKED = ("shutterstock", "gettyimages", "istock", "alamy", "dreamstime", "depositphotos", "logo", "watermark")
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-g", str(FPS * 2), "-an", "-f", "mpegts"]

def log(*a):
    print(*a, flush=True)

def load_state():
    s = {"topics": [], "last_upload": 0, "used_images": []}
    if STATE.exists():
        s.update(json.loads(STATE.read_text(encoding="utf-8")))
    if isinstance(s["last_upload"], dict):
        s["last_upload"] = s["last_upload"].get("en", 0)
    if isinstance(s["topics"], dict):
        s["topics"] = s["topics"].get("en", [])
    return s

def save_state(s):
    s["used_images"] = s["used_images"][-3000:]
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------- Gemini ----------
def gemini(prompt, check, as_json=True):
    from google import genai
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    for model in MODELS:
        for attempt in range(3):
            try:
                cfg = {"response_mime_type": "application/json"} if as_json else None
                text = client.models.generate_content(model=model, contents=prompt, config=cfg).text.strip()
                data = json.loads(text) if as_json else text
                check(data)
                return data
            except Exception as e:
                log(f"{model} try {attempt + 1}: {e}")
                time.sleep(20 * (attempt + 1))
    raise RuntimeError("all Gemini models failed")

def make_plan(history):
    def check(d):
        assert len(d["chapters"]) >= MAX_CHAPTERS and len(d["image_queries"]) >= 20
        assert 1 <= len(d["thumb_text"].split()) <= 3 and len(d["subject"]) <= 40
        assert d["subject"].casefold() not in [h.casefold() for h in history]
    return gemini(f"""Plan a calm bedtime history video in English. Topic: peaceful deep history or gentle mystery
(libraries, caravanserais, ancient observatories, scriptoria...). No war, violence, disease or horror.
Never repeat these: {history}
Return JSON: {{"subject": "max 40 chars, e.g. Ancient Alexandria",
"thumb_text": "2-3 intriguing words", "thumb_query": "atmospheric historical painting search",
"description": "3 honest sentences", "tags": ["10 tags"],
"chapters": [{{"title": "short", "outline": "2 sentences"}} x {MAX_CHAPTERS}],
"image_queries": ["30 specific searches for paintings, maps, ruins, manuscripts"]}}""", check)

def write_chapter(plan, i, previous):
    ch = plan["chapters"][i]
    def check(t):
        assert 550 <= len(t.split()) <= 900, f"{len(t.split())} words"
    return gemini(f"""Write chapter {i + 1} of a sleep story about {plan['subject']}: "{ch['title']}".
{ch['outline']}
650-750 words, plain prose only (no headings, lists or markdown). Slow, soothing, second person where natural,
rich sensory detail. Use well-established facts; say "perhaps" or "imagine" for anything invented.
{'Open with a gentle, intriguing hook.' if i == 0 else 'Continue smoothly, no greeting or recap. Previous ending: ' + previous[-600:]}""",
                  check, as_json=False).replace("*", "").replace("#", "")

# ---------- voice ----------
def ff(*args, cwd=None):
    p = subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, args)], cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-2000:])

def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(path)]))

async def speak(text, voice, path):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, voice, rate="-14%", pitch="-4Hz", boundary="WordBoundary")
    with open(path, "wb") as f:
        async for c in com.stream():
            if c["type"] == "audio":
                f.write(c["data"])
            elif c["type"] == "WordBoundary":
                s = c["offset"] / 1e7
                words.append((s, s + c["duration"] / 1e7, html.unescape(c["text"])))
    return words

def tts(text, voice, path):
    for attempt in range(5):
        try:
            words = asyncio.run(speak(text, voice, path))
            if words:
                return words
        except Exception as e:
            log("tts", e)
        time.sleep(10 * (attempt + 1))
    raise RuntimeError("TTS failed")

def add_punctuation(words, text):
    """WordBoundary drops punctuation; restore sentence ends from the script."""
    pos, out = 0, []
    for s, e, w in words:
        j = text.find(w, pos)
        if j >= 0:
            pos = j + len(w)
            tail = text[pos:pos + 1]
            if tail and tail in ".?!,":
                w += tail
        out.append((s, e, w))
    return out

def narrate(plan, tmp):
    voice = random.choice(VOICES)
    words, marks, wavs, offset, previous, i = [], [], [], 0.0, "", 0
    while i < CHAPTERS or (i < MAX_CHAPTERS and offset < MIN_SECONDS):
        previous = write_chapter(plan, i, previous)
        mp3, wav = tmp / f"ch{i}.mp3", tmp / f"ch{i}.wav"
        w = add_punctuation(tts(previous, voice, mp3), previous)
        ff("-i", mp3, "-af", "apad=pad_dur=2.5", "-ar", "48000", "-ac", "1", wav)
        marks.append((offset, plan["chapters"][i]["title"]))
        words += [(s + offset, e + offset, t) for s, e, t in w]
        offset += duration(wav)
        wavs.append(wav)
        i += 1
        log(f"chapter {i}: {offset / 60:.1f} min total")
    (tmp / "wavs.txt").write_text("".join(f"file '{p.name}'\n" for p in wavs))
    ff("-f", "concat", "-safe", "0", "-i", "wavs.txt", "-c", "copy", "voice.wav", cwd=tmp)
    return words, marks, offset

def mix(voice, out, total, fade_in=15, fade_out=30):
    fade_in, fade_out = min(fade_in, total / 4), min(fade_out, total / 4)
    graph = ("[1:a]highpass=f=400,lowpass=f=3500,volume=0.11[rain];"
             "[2:a]lowpass=f=250,volume=0.10[rumble];[3:a]volume=0.008[drone];"
             "[0:a]loudnorm=I=-18:TP=-3:LRA=7,aresample=48000[v];"
             "[v][rain][rumble][drone]amix=inputs=4:duration=first:normalize=0,alimiter=limit=0.7:level=0,"
             f"afade=t=in:d={fade_in},afade=t=out:st={total - fade_out:.2f}:d={fade_out}[a]")
    ff("-i", voice, "-f", "lavfi", "-i", "anoisesrc=color=pink:r=48000", "-f", "lavfi", "-i",
       "anoisesrc=color=brown:r=48000", "-f", "lavfi", "-i", "sine=frequency=82:sample_rate=48000",
       "-filter_complex", graph, "-map", "[a]", "-t", f"{total:.2f}", "-c:a", "aac", "-b:a", "160k", out)

# ---------- images ----------
def commons(query):
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrnamespace": 6,
        "gsrlimit": 25, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1920})
    r.raise_for_status()
    for p in sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda x: x.get("index", 99)):
        i = p["imageinfo"][0]
        meta = i.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not re.match(r"(?i)(cc0|cc by|public domain|pd)", lic) or re.search(r"(?i)\b(nc|nd)\b", lic):
            continue
        if not i.get("mime", "").startswith("image/") or i.get("width", 0) < 1000:
            continue
        artist = html.unescape(re.sub("<[^>]+>", "", meta.get("Artist", {}).get("value", "Unknown"))).strip()
        yield i.get("thumburl") or i["url"], f"{artist[:40]} ({lic}) {i['descriptionurl']}"

def ddg(query):
    from ddgs import DDGS
    for r in DDGS().images(query, max_results=25, safesearch="on", license_image="ModifyCommercially"):
        if int(r.get("width") or 0) >= 1000 and int(r.get("height") or 0) >= 600:
            yield r.get("image", ""), r.get("url", "")

def fetch_image(query, path, used):
    for source in (commons, ddg):
        try:
            for url, credit in source(query):
                if not url or url in used or any(b in (url + credit).lower() for b in BLOCKED):
                    continue
                try:
                    r = requests.get(url, headers=UA, timeout=30)
                    r.raise_for_status()
                    img = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
                    if img.width < 640 or img.height < 360:
                        continue
                    img.thumbnail((2400, 2400))
                    img.save(path, quality=93)
                except Exception:
                    continue
                used.append(url)
                return credit
        except Exception as e:
            log(source.__name__, query, e)
    return None

def night_sky(path):
    img = Image.new("RGB", (1920, 1080), "#1a1c33")
    d = ImageDraw.Draw(img)
    for _ in range(500):
        x, y, r = random.randrange(1920), random.randrange(1080), random.choice((1, 1, 2))
        d.ellipse((x, y, x + r, y + r), fill="#d8d2b8")
    img.save(path)

def collect_images(plan, tmp, used, count):
    images, credits = [], []
    for q in plan["image_queries"]:
        for query in (q, f"{plan['subject']} painting"):
            path = tmp / f"img{len(images)}.jpg"
            credit = fetch_image(query, path, used)
            if credit is not None:
                images.append(path)
                credits.append(credit)
                break
        if len(images) >= count:
            break
    if not images:
        images = [tmp / "sky.jpg"]
        night_sky(images[0])
    return images, credits

# ---------- video ----------
def render_visual(images, tmp, length):
    """Ken Burns slides with crossfades, built in small pieces to keep memory low."""
    n = max(1, math.ceil(length / SLIDE))
    slide = length / n
    fade = min(FADE, slide / 4)
    frames = round((slide + fade) * FPS)
    clips = []
    for i in range(n):
        clip = tmp / f"k{i}.ts"
        ff("-i", images[i % len(images)], "-vf",
           "scale=2880:1620:force_original_aspect_ratio=increase,crop=2880:1620,"
           f"zoompan=z='1+0.08*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s=1920x1080:fps={FPS},"
           f"{DIM},setsar=1", "-frames:v", str(frames), *ENC, clip)
        clips.append(clip)
    parts = []
    for i, clip in enumerate(clips):
        start = 0 if i == 0 else fade
        body = tmp / f"body{i}.ts"
        extra = f",fade=t=out:st={max(slide - start - 20, 0):.2f}:d={min(20, slide - start):.2f}" if i == n - 1 else ""
        ff("-i", clip, "-vf", f"trim=start={start}:end={slide},setpts=PTS-STARTPTS{extra}", *ENC, body)
        parts.append(body)
        if i < n - 1:
            x = tmp / f"x{i}.ts"
            ff("-i", clip, "-i", clips[i + 1], "-filter_complex",
               f"[0:v]trim=start={slide}:end={slide + fade},setpts=PTS-STARTPTS,fps={FPS}[a];"
               f"[1:v]trim=end={fade},setpts=PTS-STARTPTS,fps={FPS}[b];"
               f"[a][b]xfade=duration={fade}:offset=0[v]", "-map", "[v]", *ENC, x)
            parts.append(x)
    concat(parts, tmp / "visual.ts", tmp)
    return tmp / "visual.ts"

def concat(parts, out, tmp):
    listing = tmp / "concat.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    ff("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", "-f", "mpegts", out)

def stamp(t, sep="."):
    ms = int(round(t * 1000))
    h, m, s = ms // 3600000, ms // 60000 % 60, ms // 1000 % 60
    return f"{h}:{m:02}:{s:02}.{ms % 1000 // 10:02}" if sep == "." else f"{h:02}:{m:02}:{s:02},{ms % 1000:03}"

def ass_file(path, size, styles, events):
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {size[0]}\nPlayResY: {size[1]}\nWrapStyle: 0\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
            "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")
    for name, fs, color, align, mv in styles:
        head += (f"Style: {name},DejaVu Sans,{fs},{color},{color},&H00000000,&H80000000,0,0,0,0,"
                 f"100,100,0,0,1,3,1,{align},80,80,{mv},1\n")
    head += "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    path.write_text(head + "".join(f"Dialogue: 0,{stamp(a)},{stamp(b)},{s},,0,0,0,,{t}\n"
                                   for a, b, s, t in events), encoding="utf-8")

def cues(words, size=10):
    group = []
    for w in words:
        group.append(w)
        if len(group) >= size or w[2].endswith((".", "?", "!")):
            yield group
            group = []
    if group:
        yield group

def long_video(words, total, images, tmp, out):
    length = min(VISUAL_SECONDS, total)
    visual = render_visual(images, tmp, length)
    events = [(g[0][0], min(g[-1][1], length), "Sub", " ".join(w for *_, w in g))
              for g in cues(words) if g[0][0] < length]
    ass_file(tmp / "long.ass", (1920, 1080), [("Sub", 38, "&H60E0E0E0", 2, 60)], events)
    ff("-i", "visual.ts", "-vf", "ass=long.ass", *ENC, "subbed.ts", cwd=tmp)
    parts = [tmp / "subbed.ts"]
    if total > length:
        ff("-f", "lavfi", "-i", f"color=c=black:s=1920x1080:r={FPS}:d=10", *ENC, tmp / "black.ts")
        parts += [tmp / "black.ts"] * math.ceil((total - length) / 10)
    concat(parts, tmp / "full.ts", tmp)
    mix(tmp / "voice.wav", tmp / "mix.m4a", total)
    ff("-i", tmp / "full.ts", "-i", tmp / "mix.m4a", "-map", "0:v", "-map", "1:a", "-c", "copy",
       "-t", f"{total:.2f}", "-movflags", "+faststart", out)
    return visual

def write_srt(words, path):
    path.write_text("".join(
        f"{i}\n{stamp(g[0][0], ',')} --> {stamp(g[-1][1], ',')}\n{' '.join(w for *_, w in g)}\n\n"
        for i, g in enumerate(cues(words), 1)), encoding="utf-8")

# ---------- thumbnail ----------
def font(name, size):
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size)

def thumbnail(source, text, out):
    img = ImageOps.fit(Image.open(source).convert("RGB"), (1280, 720))
    img = Image.blend(img, Image.new("RGB", img.size, "#100a05"), 0.35)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((-150, -120, 1430, 840), fill=255)
    img = Image.composite(img, Image.new("RGB", img.size, "black"), mask.filter(ImageFilter.GaussianBlur(160)))
    d = ImageDraw.Draw(img)
    lines = text.upper().split()
    size = 170
    while size > 60 and max(d.textlength(l, font=font("DejaVuSerif-Bold.ttf", size)) for l in lines) > 1140:
        size -= 6
    f = font("DejaVuSerif-Bold.ttf", size)
    y = 360 - (len(lines) - 1) * size * 0.55
    for line in lines:
        d.text((646, y + 8), line, font=f, fill="black", anchor="mm")
        d.text((640, y), line, font=f, fill="#F4D58D", anchor="mm", stroke_width=4, stroke_fill="#1a1005")
        y += size * 1.1
    small = font("DejaVuSans-Bold.ttf", 30)
    badge = "SLEEP HISTORY • RAIN SOUNDS"
    d.rounded_rectangle((30, 30, 70 + d.textlength(badge, font=small), 92), 14, fill="#1a1005", outline="#F4D58D", width=2)
    d.text((50, 61), badge, font=small, fill="#F4D58D", anchor="lm")
    img.save(out, quality=90)

# ---------- Shorts ----------
def pick_moments(words, limit):
    starts = [0] + [i + 1 for i, w in enumerate(words[:-1]) if w[2].endswith((".", "?", "!"))]
    windows = []
    for i in starts:
        t0, end = words[i][0], None
        for w in words[i:]:
            if w[1] - t0 > 51:
                break
            if w[1] - t0 >= 41 and w[2].endswith((".", "?", "!")):
                end = w[1]
                break
        if end and end + 4 <= limit:
            windows.append((t0, end + 4, " ".join(x[2] for x in words[i:i + 30])))
    spaced = []
    for w in windows:
        if not spaced or w[0] - spaced[-1][0] >= 60:
            spaced.append(w)
    if len(spaced) <= 2:
        return spaced
    def check(d):
        a, b = d["picks"]
        assert a != b and all(0 <= x < len(spaced) for x in (a, b))
    try:
        menu = "\n".join(f"{i}: {w[2]}" for i, w in enumerate(spaced))
        picks = gemini(f'Choose the 2 most curiosity-provoking openings. Return {{"picks":[i,j]}}\n{menu}', check)["picks"]
    except Exception:
        picks = [0, len(spaced) // 2]
    return [spaced[i] for i in picks]

def short_video(words, window, visual, tmp, index, out):
    t0, t1, _ = window
    length = t1 - t0
    ff("-ss", f"{t0:.2f}", "-t", f"{length - 4:.2f}", "-i", tmp / "voice.wav", "-af", "apad=pad_dur=4",
       tmp / "sv.wav")
    mix(tmp / "sv.wav", tmp / "sa.m4a", length, 1, 2)
    local = [(s - t0, e - t0, w) for s, e, w in words if s >= t0 and e <= t1 - 4 + 0.05]
    events = [(0, length, "Top", r"SLEEP HISTORY •\NFULL STORY ON CHANNEL")]
    for k in range(0, len(local), 3):
        g = local[k:k + 3]
        for j, (s, e, _) in enumerate(g):
            stop = g[j + 1][0] if j + 1 < len(g) else e
            text = " ".join(r"{\c&H00FFFF&}" + w + r"{\c&HFFFFFF&}" if n == j else w
                            for n, (*_, w) in enumerate(g))
            events.append((s, stop, "Sub", text))
    events.append((length - 4, length, "Cta", r"Listen to the full 45-min story\Nto fall asleep ➔"))
    ass_file(tmp / "short.ass", (1080, 1920), [("Top", 46, "&H008DD5F4", 8, 260), ("Sub", 68, "&H00FFFFFF", 2, 470),
                                               ("Cta", 54, "&H008DD5F4", 5, 0)], events)
    graph = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
             "boxblur=28:6[bg];[b]scale=1040:-2,pad=iw+12:ih+12:6:6:0xF4D58D[fg];"
             "[bg][fg]overlay=(W-w)/2:(H-h)/2-200,ass=short.ass[v]")
    ff("-ss", f"{t0:.2f}", "-i", visual.name, "-i", "sa.m4a", "-filter_complex", graph, "-map", "[v]",
       "-map", "1:a", "-t", f"{length:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "21",
       "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out.resolve(), cwd=tmp)

# ---------- YouTube ----------
def youtube():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN_EN"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)

def attempt(label, action):
    try:
        action()
    except Exception as e:
        log(f"::warning::{label} failed: {e}")

def upload(yt, path, title, description, tags, comment):
    from googleapiclient.http import MediaFileUpload
    clean = lambda s: s.replace("<", "").replace(">", "")
    body = {"snippet": {"title": clean(title)[:100], "description": clean(description)[:4900],
                        "tags": tags[:12], "categoryId": "27", "defaultLanguage": "en",
                        "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": os.getenv("UPLOAD_PRIVACY") or "public",
                       "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(path), chunksize=16 * 1024 * 1024, resumable=True))
    res = None
    while res is None:
        _, res = req.next_chunk(num_retries=8)
    vid = res["id"]
    log("uploaded https://www.youtube.com/watch?v=" + vid)
    attempt("comment", lambda: yt.commentThreads().insert(part="snippet", body={"snippet": {
        "videoId": vid, "topLevelComment": {"snippet": {"textOriginal": comment}}}}).execute())
    return vid

def chapters_text(marks):
    lines = []
    for i, (t, title) in enumerate(marks):
        s = int(t)
        clock = f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60:02}:{s % 60:02}"
        lines.append(f"{clock} {'Introduction' if i == 0 else title}")
    return "\n".join(lines)

def main():
    state = load_state()
    OUT.mkdir(exist_ok=True)
    started = time.time()
    (ROOT / ".keepalive").write_text(datetime.now(timezone.utc).isoformat() + "\n")
    manual = os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if not manual and started - state["last_upload"] < COOLDOWN_SECONDS - 3600:  # cron jitter
        log("cooldown")
        save_state(state)
        return
    yt = youtube()                    # fail early if secrets are missing
    plan = make_plan(state["topics"][-100:])
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        words, marks, total = narrate(plan, tmp)
        used = list(state["used_images"])
        images, credits = collect_images(plan, tmp, used, math.ceil(VISUAL_SECONDS / SLIDE))
        thumb_source = tmp / "thumb_src.jpg"
        thumb_credit = fetch_image(plan["thumb_query"], thumb_source, used)
        if thumb_credit is None:
            thumb_source = images[0]
        else:
            credits.insert(0, thumb_credit)
        thumb = OUT / "thumbnail.jpg"
        thumbnail(thumb_source, plan["thumb_text"], thumb)
        video = OUT / "long.mp4"
        visual = long_video(words, total, images, tmp, video)
        srt = OUT / "captions.srt"
        write_srt(words, srt)

        title = f"Fall Asleep to the Forgotten History of {plan['subject']} | Rain Sounds & Calm Narration"
        if len(title) > 100:
            title = f"Fall Asleep to the History of {plan['subject']} | Rain Sounds"
        description = (f"{plan['description']}\n\n{chapters_text(marks)}\n\n"
                       "Narration uses a synthetic voice.\n\nImage credits:\n")
        for c in dict.fromkeys(credits):
            if len(description) + len(c) < 4850:
                description += c + "\n"
        (OUT / "credits.txt").write_text("\n".join(credits), encoding="utf-8")
        long_id = upload(yt, video, title, description, plan["tags"],
                         "Where are you listening from tonight? Sleep well. 🌙")
        state["topics"].append(plan["subject"])
        state["used_images"] = used
        state["last_upload"] = started
        save_state(state)             # saved now: a later error must not re-upload

        from googleapiclient.http import MediaFileUpload
        attempt("thumbnail", lambda: yt.thumbnails().set(
            videoId=long_id, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute())
        attempt("captions", lambda: yt.captions().insert(part="snippet", body={"snippet": {
            "videoId": long_id, "language": "en", "name": "English"}},
            media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute())

        url = f"https://www.youtube.com/watch?v={long_id}"
        for i, window in enumerate(pick_moments(words, min(720, total)), 1):
            def make_short():
                short = OUT / f"short{i}.mp4"
                short_video(words, window, visual, tmp, i, short)
                hook = window[2].split(".")[0][:70]
                upload(yt, short, f"{hook}… #shorts",
                       f"Full sleep story: {url}\n\n#shorts #sleephistory\n\n" + "\n".join(credits[:6]),
                       plan["tags"], f"Full story here: {url}")
            attempt(f"short {i}", make_short)

if __name__ == "__main__":
    main()
