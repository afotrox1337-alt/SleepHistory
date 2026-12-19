import os
import re
import json
import time
import math
import random
import subprocess
import requests
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

def temizle(metin):
    if not metin:
        return ""
    metin = str(metin).strip()
    m = re.search(r'\((https?://[^\)]+)\)', metin)
    if m:
        return m.group(1).strip()
    return metin.replace("[", "").replace("]", "").strip()

GEMINI_KEY = temizle(os.environ.get("GEMINI_API_KEY", ""))
PIXABAY_KEY = temizle(os.environ.get("PIXABAY_API_KEY", ""))
YT_CLIENT_ID = temizle(os.environ.get("YT_CLIENT_ID", ""))
YT_CLIENT_SECRET = temizle(os.environ.get("YT_CLIENT_SECRET", ""))
YT_REFRESH_TOKEN = temizle(os.environ.get("YT_REFRESH_TOKEN", ""))

HAFIZA_DOSYASI = "gecmis_uyku_konulari.txt"
AKTIF_MODELLER = None

KONU_HAVUZU = [
    "A Quiet Night Inside the Great Library of Alexandria in 200 BC",
    "The Peaceful Daily Life of a Medieval Monastery Scribe",
    "Walking Through the Rainy Streets of Ancient Kyoto at Midnight",
    "Life Aboard a Quiet Merchant Ship Crossing the Ancient Mediterranean",
    "The Silent Watchtower on Hadrian's Wall During a Winter Snowfall",
    "An Evening in an Ancient Roman Bathhouse and Villa Garden",
    "The Forgotten Astronomers of Ancient Babylon Watching the Night Sky",
    "A Quiet Journey Along the Silk Road Caravanserai at Dusk",
    "Inside a 17th Century Candlelit Clockmaker's Workshop in Geneva",
    "The Peaceful Life of an Ancient Egyptian Temple Keeper Along the Nile",
    "A Rainy Evening in a Victorian London Bookshop in 1885",
    "The Quiet Villages of the Ancient Inca Empire High in the Andes",
    "Working the Night Shift at a 19th Century Coastal Lighthouse in Maine",
    "The Glassblowers of Murano Island in Renaissance Venice at Dusk",
    "A Calm Autumn Evening in an Edo Period Japanese Tea House",
    "The Ancient Cartographers of Baghdad Mapping the Known World",
    "Life Inside a Quiet Roman Olive Grove Estate in Tuscany",
    "A Snowbound Winter Night in a Medieval Alpine Abbey",
    "The Royal Botanical Gardens of Ancient Nineveh After Sunset",
    "Sailing the Quiet Fjords of 9th Century Norway Under the Northern Lights",
    "An Evening in a 16th Century Dutch Painter's Candlelit Studio",
    "The Peaceful Tea Caravans Crossing the Misty Mountains of Yunnan",
    "A Quiet Night in the Hanging Gardens of Ancient Mesopotamia",
    "The Monastery Bells of Medieval Ireland on a Foggy Morning",
    "Life as an Ancient Greek Potter in Classical Athens at Twilight",
    "A Rainy Night Inside an Old Parisian Printing Press in 1750",
    "The Quiet Desert Oasis of Siwa Under a Million Stars",
    "An Evening Walk Through the Lantern-Lit Alleys of Ancient Chang'an",
    "The Forgotten Watchmakers of the Black Forest in Winter",
    "A Calm Voyage Down the Nile River on a Royal Papyrus Barge",
    "Inside a Quiet Apothecary Shop in 15th Century Florence",
    "The Night Archivists of Constantinople Copying Ancient Scrolls",
    "A Foggy Evening at an Old Scottish Highland Stone Cottage in 1780",
    "The Peaceful Bamboo Forests and Paper Makers of Ancient Korea",
    "Stargazing from an Ancient Mayan Observatory in Chichen Itza"
]

def gecmis_konulari_oku():
    if os.path.exists(HAFIZA_DOSYASI):
        with open(HAFIZA_DOSYASI, "r", encoding="utf-8") as f:
            return [satir.strip() for satir in f if satir.strip()]
    return []

def gecmis_konu_kaydet(konu):
    with open(HAFIZA_DOSYASI, "a", encoding="utf-8") as f:
        f.write(konu.strip() + "\n")

def gemini_modellerini_kesfet():
    global AKTIF_MODELLER
    if AKTIF_MODELLER is not None:
        return AKTIF_MODELLER

    sabit_havuz = [
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-2.5-pro",
        "gemini-1.5-flash",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemma-3-27b-it",
        "gemma-3-12b-it"
    ]

    host = "".join(["https", "://", "generativelanguage.googleapis.com"])
    bulunanlar = []
    try:
        r = requests.get(f"{host}/v1beta/models?key={GEMINI_KEY}", timeout=20)
        if r.status_code == 200:
            for m in r.json().get("models", []):
                methods = m.get("supportedGenerationMethods", [])
                if "generateContent" in methods:
                    ad = m.get("name", "").replace("models/", "").strip()
                    if any(k in ad for k in ["gemini", "gemma"]) and not any(
                        yasak in ad for yasak in ["embedding", "imagen", "veo", "aqa", "tts", "audio", "robotics", "computer-use"]
                    ):
                        bulunanlar.append(ad)
    except Exception as e:
        print(f"Model kesif uyarisi: {e}", flush=True)

    birlesik = []
    for m in sabit_havuz + bulunanlar:
        if m and m not in birlesik:
            birlesik.append(m)

    AKTIF_MODELLER = birlesik
    print(f"Aktif Gemini model havuzu ({len(AKTIF_MODELLER)} model) hazir.", flush=True)
    return AKTIF_MODELLER

def gemini_istek(prompt, max_tokens=8192):
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY bos! GitHub Secrets ayarini kontrol et.")

    modeller = gemini_modellerini_kesfet()
    host = "".join(["https", "://", "generativelanguage.googleapis.com"])
    son_hata = ""

    for tur in range(2):
        for model in modeller:
            url = f"{host}/v1beta/models/{model}:generateContent?key={GEMINI_KEY}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.72,
                    "maxOutputTokens": max_tokens
                }
            }
            try:
                r = requests.post(url, json=payload, timeout=90)
                if r.status_code == 200:
                    veri = r.json()
                    adaylar = veri.get("candidates", [])
                    if adaylar and "content" in adaylar[0]:
                        parcalar = adaylar[0]["content"].get("parts", [])
                        metin = "".join(p.get("text", "") for p in parcalar).strip()
                        if len(metin) > 20:
                            return metin
                elif r.status_code == 429:
                    son_hata = f"{model} -> 429 Kota"
                    time.sleep(1)
                    continue
                elif r.status_code in (400, 404):
                    son_hata = f"{model} -> {r.status_code}"
                    continue
                else:
                    son_hata = f"{model} -> HTTP {r.status_code}"
                    time.sleep(2)
            except Exception as e:
                son_hata = f"{model} -> {e}"
                time.sleep(1)

        if tur == 0:
            time.sleep(10)

    raise RuntimeError(f"Tum Gemini modelleri denendi ancak yanit alinamadi. Son hata: {son_hata}")

def konu_sec():
    gecmis = gecmis_konulari_oku()
    kalanlar = [k for k in KONU_HAVUZU if k not in gecmis]
    if kalanlar:
        return random.choice(kalanlar)
    prompt = (
        "Generate ONE unique, calming, atmospheric historical sleep story topic "
        "about peaceful everyday life in an ancient or historical setting. "
        f"Do NOT repeat any of these: {', '.join(gecmis[-30:])}. "
        "Return ONLY the topic title in English, nothing else."
    )
    return gemini_istek(prompt, max_tokens=150).strip().strip('"')

def uyku_senaryosu_yaz(konu):
    print(f"8 bolumluk derin uyku senaryosu yaziliyor: {konu}", flush=True)
    bolum_basliklari = [
        "Stepping Into the Quiet Past",
        "Architecture, Shadows and Evening Air",
        "Tools, Textures and Everyday Craftsmanship",
        "Slow Rhythms of Daily Life",
        "Distant Sounds and Gentle Twilight",
        "Lantern Light and Evening Preparations",
        "Deep Night and Quiet Contemplation",
        "Midnight Stillness and Peaceful Slumber"
    ]
    tam_metin_parcalari = []
    onceki_ozet = ""

    for idx, bolum in enumerate(bolum_basliklari, 1):
        print(f"Senaryo bolum {idx}/8 yaziliyor...", flush=True)
        ozel_talimat = ""
        if idx == 1:
            ozel_talimat = (
                "Start immediately with a vivid, deeply atmospheric sensory hook placing the listener right inside "
                "this historical world in the first 2 sentences (no generic greeting), then smoothly invite them "
                "to slow their breathing, relax their shoulders, and drift through the story."
            )
        elif idx == 8:
            ozel_talimat = (
                "Make the pacing gradually slower, softer, and dreamier toward the end, "
                "closing with a peaceful, comforting goodnight whisper that guides the listener into deep sleep."
            )

        baglam = f"Continue seamlessly from where the previous part ended: '{onceki_ozet}'\n" if onceki_ozet else ""

        prompt = (
            f"You are a master soothing sleep-story narrator. "
            f"Write Part {idx} of 8 for a deeply relaxing historical sleep documentary titled '{konu}'.\n"
            f"Focus of this chapter: {bolum}.\n"
            f"{baglam}"
            f"{ozel_talimat}\n"
            "Strict Rules:\n"
            "- Write approximately 700 to 800 words of rich, sensory, slow-paced prose.\n"
            "- Focus on soft textures, gentle sounds (light rain, crackling fire, rustling parchment, "
            "distant footsteps, soft wind), warm candlelight, cool night air, and fascinating historical details.\n"
            "- NO battles, NO violence, NO shouting, NO bullet points, NO headings, NO markdown.\n"
            "- Write ONLY continuous, soothing spoken paragraphs."
        )
        parca = gemini_istek(prompt)
        parca = re.sub(r'[#*`_>-]', '', parca).strip()
        cumleler = parca.split(".")
        onceki_ozet = ".".join(cumleler[-3:]).strip() if len(cumleler) >= 3 else parca[-250:]
        tam_metin_parcalari.append((bolum, parca))

    return tam_metin_parcalari

def ses_uret(metin, cikti_dosyasi, bolum_no):
    ham_mp3 = f"ham_{cikti_dosyasi}"
    for deneme in range(4):
        try:
            tts = gTTS(text=metin, lang="en", tld="co.uk", slow=False)
            tts.save(ham_mp3)
            if os.path.exists(ham_mp3) and os.path.getsize(ham_mp3) > 1000:
                break
        except Exception as e:
            print(f"gTTS deneme {deneme+1} uyarisi: {e}", flush=True)
            time.sleep(3)

    pitch_orani = 0.89 if bolum_no <= 4 else (0.87 if bolum_no <= 6 else 0.85)
    hiz_carpani = 0.94 / pitch_orani if bolum_no <= 4 else (0.90 / pitch_orani)

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", ham_mp3,
        "-af", f"asetrate=24000*{pitch_orani},aresample=24000,atempo={hiz_carpani:.4f}",
        "-c:a", "libmp3lame", "-b:a", "128k", cikti_dosyasi
    ], check=True)

    try:
        os.remove(ham_mp3)
    except Exception:
        pass

def sessizlik_uret(sure_sn, dosya_adi):
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
        "-t", str(sure_sn), "-c:a", "libmp3lame", "-b:a", "64k", dosya_adi
    ], check=True)

def sure_al(dosya):
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", dosya
    ]
    sonuc = subprocess.check_output(cmd).decode().strip()
    return float(sonuc)

def vtt_zaman(sn):
    saat = int(sn // 3600)
    dk = int((sn % 3600) // 60)
    saniye = sn % 60
    sep = ":"
    return f"{saat:02d}{sep}{dk:02d}{sep}{saniye:06.3f}"

def altyazi_vtt_olustur(bolum_kayitlari, cikti="altyazi.vtt"):
    with open(cikti, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for baslangic, bitis, metin in bolum_kayitlari:
            cumleler = [c.strip() for c in re.split(r'(?<=[.!?])\s+', metin) if c.strip()]
            if not cumleler:
                continue
            toplam_karakter = sum(len(c) for c in cumleler)
            gecen = baslangic
            toplam_aralik = max(1.0, bitis - baslangic)
            for c in cumleler:
                pay = (len(c) / max(1, toplam_karakter)) * toplam_aralik
                son = min(bitis, gecen + pay)
                f.write(f"{vtt_zaman(gecen)} --> {vtt_zaman(son)}\n{c}\n\n")
                gecen = son
    return cikti

def pixabay_sahneleri_indir(konu):
    print("Konuya ozel gece modu sahneleri indiriliyor...", flush=True)
    temel_sorgular = [
        "candlelight dark",
        "rain window night",
        "old library books",
        "fireplace cozy dark",
        "night sky stars mountains",
        "lantern dark street"
    ]
    anahtar_kelimeler = [w for w in re.findall(r'[A-Za-z]+', konu) if len(w) > 4][:2]
    if anahtar_kelimeler:
        temel_sorgular.append(" ".join(anahtar_kelimeler) + " night")

    host = "".join(["https", "://", "pixabay.com"])
    indirilenler = []

    for i, sorgu in enumerate(temel_sorgular):
        url = (
            f"{host}/api/videos/?key={PIXABAY_KEY}"
            f"&q={requests.utils.quote(sorgu)}&orientation=horizontal&per_page=6"
        )
        try:
            r = requests.get(url, timeout=25)
            if r.status_code == 200:
                hits = r.json().get("hits", [])
                if hits:
                    secilen = random.choice(hits)
                    video_url = secilen["videos"]["medium"]["url"]
                    dosya_adi = f"ham_sahne_{i}.mp4"
                    vr = requests.get(video_url, timeout=45)
                    with open(dosya_adi, "wb") as f:
                        f.write(vr.content)
                    if os.path.getsize(dosya_adi) > 50000:
                        indirilenler.append(dosya_adi)
        except Exception:
            pass

    if not indirilenler:
        yedek = "ham_sahne_yedek.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=#07090e:s=1280x720:d=15",
            "-vf", "noise=alls=8:allf=t+u,vignette=PI/3.5", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", yedek
        ], check=True)
        indirilenler.append(yedek)

    random.shuffle(indirilenler)
    parlaklik = round(random.uniform(-0.25, -0.19), 2)
    kontrast = round(random.uniform(0.86, 0.94), 2)
    doygunluk = round(random.uniform(0.62, 0.78), 2)

    temiz_klipler = []
    for idx, ham in enumerate(indirilenler):
        temiz = f"klip_{idx}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-i", ham, "-t", "12",
            "-vf", (
                "scale=1340:754:force_original_aspect_ratio=increase,"
                "crop=1280:720:(iw-1280)/2:(ih-720)/2,"
                f"eq=brightness={parlaklik}:contrast={kontrast}:saturation={doygunluk},"
                "vignette=PI/3.2,fps=24"
            ),
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-pix_fmt", "yuv420p", temiz
        ], check=True)
        temiz_klipler.append(temiz)
        try:
            os.remove(ham)
        except Exception:
            pass
    return temiz_klipler

def thumbnail_olustur(konu, sure_dk, cikti="thumbnail.jpg"):
    paletler = [
        ((9, 12, 20), (215, 178, 65)),
        ((14, 10, 22), (222, 184, 82)),
        ((8, 16, 20), (205, 175, 75))
    ]
    baz_renk, altin_renk = random.choice(paletler)
    img = Image.new("RGB", (1280, 720), color=baz_renk)
    draw = ImageDraw.Draw(img)

    for y in range(720):
        ton = int(6 + (y / 720) * 18)
        draw.line([(0, y), (1280, y)], fill=(ton, ton + 2, ton + 11))

    random.seed(len(konu))
    for _ in range(95):
        sx = random.randint(20, 1260)
        sy = random.randint(20, 680)
        parlaklik = random.randint(120, 235)
        boyut = random.choice([1, 1, 2])
        draw.ellipse((sx, sy, sx + boyut, sy + boyut), fill=(parlaklik, parlaklik - 10, parlaklik - 30))

    draw.rectangle((28, 28, 1252, 692), outline=altin_renk, width=2)
    draw.ellipse((565, 65, 715, 215), fill=(238, 222, 175))
    draw.ellipse((598, 52, 738, 192), fill=(8, 11, 20))

    try:
        font_rozet = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 26)
        font_ust = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", 32)
        font_ana = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", 50)
    except Exception:
        font_rozet = ImageFont.load_default()
        font_ust = ImageFont.load_default()
        font_ana = ImageFont.load_default()

    draw.text((640, 265), f"CALM HISTORY FOR SLEEP  •  {int(sure_dk)} MIN", fill=altin_renk, font=font_ust, anchor="mm")

    kelimeler = konu.split()
    satirlar, mevcut = [], ""
    for k in kelimeler:
        if len(mevcut + " " + k) <= 32:
            mevcut = (mevcut + " " + k).strip()
        else:
            satirlar.append(mevcut)
            mevcut = k
    if mevcut:
        satirlar.append(mevcut)

    y_pos = 355
    for s in satirlar[:3]:
        draw.text((642, y_pos + 3), s, fill=(0, 0, 0), font=font_ana, anchor="mm")
        draw.text((640, y_pos), s, fill=(244, 241, 234), font=font_ana, anchor="mm")
        y_pos += 66

    draw.rounded_rectangle((450, 595, 830, 642), radius=20, fill=(22, 28, 44), outline=altin_renk, width=1)
    draw.text((640, 618), "SOFT NARRATION & NIGHT AMBIENCE", fill=(210, 205, 190), font=font_rozet, anchor="mm")

    img.save(cikti, quality=94)
    return cikti

def oynatma_listesine_ekle(youtube, video_id):
    liste_adi = "Calm History Stories for Sleep (Full Episodes)"
    try:
        yanit = youtube.playlists().list(part="snippet", mine=True, maxResults=25).execute()
        playlist_id = None
        for item in yanit.get("items", []):
            if item["snippet"]["title"] == liste_adi:
                playlist_id = item["id"]
                break

        if not playlist_id:
            yeni = youtube.playlists().insert(
                part="snippet,status",
                body={
                    "snippet": {
                        "title": liste_adi,
                        "description": "Soothing, slow-paced historical stories designed to help you fall asleep fast."
                    },
                    "status": {"privacyStatus": "public"}
                }
            ).execute()
            playlist_id = yeni["id"]

        youtube.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": video_id
                    }
                }
            }
        ).execute()
        print("Video otomatik olarak uyku oynatma listesine eklendi.", flush=True)
    except Exception as e:
        print(f"Playlist uyarisi: {e}", flush=True)

def sabitlenen_yorum_at(youtube, video_id):
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {
                            "textOriginal": (
                                "Close your eyes, take a slow deep breath, and enjoy a peaceful night's rest. "
                                "Which country and time are you tuning in from tonight?"
                            )
                        }
                    }
                }
            }
        ).execute()
        print("Etkilesim yorumu paylasildi.", flush=True)
    except Exception as e:
        print(f"Yorum uyarisi: {e}", flush=True)

def shorts_fragman_uretip_yukle(youtube, ana_video, ana_video_id, konu):
    shorts_dosya = "sleep_trailer_shorts.mp4"
    try:
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-ss", "120", "-i", ana_video, "-t", "55",
            "-vf", (
                "crop=ih*9/16:ih:(iw-ih*9/16)/2:0,"
                "scale=1080:1920,"
                "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf:"
                "text='CLOSE YOUR EYES & LISTEN':fontcolor=#e6c667:fontsize=46:x=(w-text_w)/2:y=260,"
                "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
                "text='FULL SLEEP STORY ON CHANNEL':fontcolor=white:fontsize=34:x=(w-text_w)/2:y=1620"
            ),
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", shorts_dosya
        ], check=True)

        yt_kisa_host = "".join(["https", "://", "youtu.be"])
        shorts_baslik = f"Fall Asleep Fast - {konu[:55]} #shorts #sleephistory"
        body = {
            "snippet": {
                "title": shorts_baslik[:100],
                "description": (
                    f"Listen to the full calming historical sleep story here -> {yt_kisa_host}/{ana_video_id}\n\n"
                    "#shorts #sleephistory #boringhistoryforsleep #bedtimestories #calmhistory"
                ),
                "tags": ["sleep history", "boring history for sleep", "shorts", "bedtime story"],
                "categoryId": "27"
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False
            }
        }
        media = MediaFileUpload(shorts_dosya, chunksize=4 * 1024 * 1024, resumable=True)
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        print(f"Tanitim Shorts videosu da yayinlandi! ID: {resp['id']}", flush=True)
    except Exception as e:
        print(f"Shorts fragman uyarisi: {e}", flush=True)

def youtube_yukle(video_dosyasi, thumb_dosyasi, vtt_dosyasi, baslik, aciklama, etiketler, konu):
    print("YouTube'a yukleme basliyor...", flush=True)
    token_uri = "".join(["https", "://", "oauth2.googleapis.com", "/token"])
    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri=token_uri,
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET
    )
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": baslik[:100],
            "description": aciklama,
            "tags": etiketler,
            "categoryId": "27",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en"
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(video_dosyasi, chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()

    video_id = response["id"]
    print(f"Ana uyku belgeseli yayinlandi! Video ID: {video_id}", flush=True)

    try:
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=MediaFileUpload(thumb_dosyasi)
        ).execute()
    except Exception as e:
        print(f"Thumbnail uyarisi: {e}", flush=True)

    try:
        youtube.captions().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "language": "en",
                    "name": "English (Sleep Narration)",
                    "isDraft": False
                }
            },
            media_body=MediaFileUpload(vtt_dosyasi, mimetype="text/vtt")
        ).execute()
        print("Zaman kodlu VTT altyazi dosyasi YouTube'a eklendi.", flush=True)
    except Exception as e:
        print(f"Altyazi uyarisi: {e}", flush=True)

    oynatma_listesine_ekle(youtube, video_id)
    sabitlenen_yorum_at(youtube, video_id)
    shorts_fragman_uretip_yukle(youtube, video_dosyasi, video_id, konu)

def zaman_damgasi_formatla(saniye):
    dk = int(saniye // 60)
    sn = int(saniye % 60)
    sep = ":"
    return f"{dk:02d}{sep}{sn:02d}"

def main():
    konu = konu_sec()
    bolumler = uyku_senaryosu_yaz(konu)

    sessizlik_dosyasi = "ara_nefes.mp3"
    sessizlik_uret(3.5, sessizlik_dosyasi)

    ses_dosyalari = []
    bolum_kayitlari = []
    bas_zaman = "00" + ":" + "00"
    chapter_satirlari = [f"{bas_zaman} Stepping Into the Quiet Past"]
    toplam_sure = 0.0

    for idx, (baslik, metin) in enumerate(bolumler, 1):
        dosya = f"bolum_{idx}.mp3"
        print(f"Seslendiriliyor ({idx}/8): {baslik}", flush=True)
        ses_uret(metin, dosya, idx)
        baslangic = toplam_sure
        if idx > 1:
            chapter_satirlari.append(f"{zaman_damgasi_formatla(baslangic)} {baslik}")
        s = sure_al(dosya)
        toplam_sure += s
        bolum_kayitlari.append((baslangic, toplam_sure, metin))
        ses_dosyalari.append(dosya)
        if idx < 8:
            ses_dosyalari.append(sessizlik_dosyasi)
            toplam_sure += 3.5

    vtt_dosyasi = altyazi_vtt_olustur(bolum_kayitlari)

    with open("ses_listesi.txt", "w", encoding="utf-8") as f:
        for s_dosya in ses_dosyalari:
            f.write(f"file '{s_dosya}'\n")

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "ses_listesi.txt",
        "-c", "copy", "birlesik_ses.mp3"
    ], check=True)

    final_ses_suresi = sure_al("birlesik_ses.mp3")
    sure_dk = final_ses_suresi / 60.0
    print(f"Toplam derin uyku anlatim suresi: {sure_dk:.1f} dakika. Ses mastering basliyor...", flush=True)

    gurultu_tipi = "pink" if any(k in konu.lower() for k in ["rain", "ocean", "sea", "voyage", "river", "fog"]) else "brown"
    lowpass_hz = "480" if gurultu_tipi == "pink" else "340"

    toplam_render_sure = final_ses_suresi + 6
    fade_baslangic = max(10, toplam_render_sure - 12)

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", "birlesik_ses.mp3",
        "-f", "lavfi", "-i", f"anoisesrc=d={toplam_render_sure}:c={gurultu_tipi}:r=44100:a=0.016",
        "-f", "lavfi", "-i", f"sine=frequency=100:sample_rate=44100:duration={toplam_render_sure}",
        "-f", "lavfi", "-i", f"sine=frequency=102.5:sample_rate=44100:duration={toplam_render_sure}",
        "-filter_complex",
        "[0:a]equalizer=f=110:t=q:w=1:g=3.5,equalizer=f=5200:t=q:w=1.5:g=-4.5,dynaudnorm=f=150:g=15[voice];"
        f"[1:a]lowpass=f={lowpass_hz},afade=t=in:st=0:d=5[amb];"
        "[2:a][3:a]amerge=inputs=2,volume=0.004[binaural];"
        "[voice][amb][binaural]amix=inputs=3:duration=first:dropout_transition=5,afade=t=out:st=" + f"{fade_baslangic:.1f}" + ":d=10[out]",
        "-map", "[out]", "-c:a", "aac", "-b:a", "128k", "final_ses.m4a"
    ], check=True)

    klipler = pixabay_sahneleri_indir(konu)
    with open("video_listesi.txt", "w", encoding="utf-8") as f:
        for tur in range(3):
            kopya = list(klipler)
            random.shuffle(kopya)
            for k in kopya:
                f.write(f"file '{k}'\n")

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "video_listesi.txt",
        "-c", "copy", "dongu_taban.mp4"
    ], check=True)

    print("Gece modu sinematik uyku videosu birlestiriliyor...", flush=True)
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-stream_loop", "-1", "-i", "dongu_taban.mp4",
        "-i", "final_ses.m4a",
        "-t", str(toplam_render_sure),
        "-c:v", "copy",
        "-c:a", "copy",
        "-shortest",
        "final_uyku_belgeseli.mp4"
    ], check=True)

    thumb = thumbnail_olustur(konu, sure_dk)

    baslik_kaliplari = [
        f"Fall Asleep to {konu} | Calm History Story for Sleep",
        f"Boring History for Sleep - {konu} (Soothing Narration)",
        f"{konu} - Calming Bedtime History Documentary for Deep Sleep"
    ]
    youtube_baslik = random.choice(baslik_kaliplari)

    chapters_metni = "\n".join(chapter_satirlari)
    youtube_aciklama = (
        f"What was life really like during {konu}? Close your eyes, slow your breathing, and drift into deep, uninterrupted sleep with this calming historical story.\n\n"
        "Crafted with gentle, slow-paced storytelling, subtle 2.5 Hz Delta relaxation frequencies, soft night ambience, "
        "and dim, eye-friendly visuals designed for dark bedrooms.\n\n"
        "Chapters:\n"
        f"{chapters_metni}\n\n"
        "Subscribe to Nocturne History for daily bedtime history stories and soothing documentaries.\n\n"
        "#sleephistory #boringhistoryforsleep #bedtimestories #calmhistory #sleepdocumentary #fallasleepfast #relaxingnarration"
    )
    etiketler = [
        "sleep history", "boring history for sleep", "history for sleep",
        "fall asleep to history", "calm history documentary", "bedtime history story",
        "soothing voice history", "ancient history sleep", "nocturne history",
        "sleep stories for grown ups", "relaxing history", "history to fall asleep to"
    ]

    youtube_yukle("final_uyku_belgeseli.mp4", thumb, vtt_dosyasi, youtube_baslik, youtube_aciklama, etiketler, konu)
    gecmis_konu_kaydet(konu)
    print("Tum islemler kusursuz sekilde tamamlandi!", flush=True)

if __name__ == "__main__":
    main()
