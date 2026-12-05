# -*- coding: utf-8 -*-
"""Kanal bulma (YouTube) — bir nişte panele eklenecek kaynak kanalları bulur.
Kullanim:
  python -I channel_finder.py <sorgular.txt> <cikti_klasoru> --kelime "iq,fooled,genius,explained"
                         [--gun 30] [--kisa] [--haric panel_handles.txt] [--ilk 25]
                         [--izle 10 --soru "<nişi tam tarif eden soru>"] [--sayfa]
sorgular.txt: her satir bir arama; # ile baslayan satir yorum.
--kelime: nis kelimeleri (virgulle). Baslikta en az biri gecmeyen video kanal puanina SAYILMAZ (alakasiz buyuk kanallari eler).
--sayfa: aramayi API yerine YouTube sonuc sayfasindan yap (kota bitince kendiliginden de gecer).
Cikti: <klasor>/videolar.tsv, kanallar.tsv, kanallar.md (+ izle.json).
Anahtarlar .env'den okunur, ekrana basilmaz: YOUTUBE_API_KEY; Gemini GEMINI_API_KEY (+ optional GEMINI_API_KEY_2).
Kota: API aramasi 100 birim, diger cagrilar 1 birim; gunluk ~10.000.
"""
import argparse, json, math, os, re, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

def env(ad):
    """Ortam degiskeni, yoksa calisilan klasordeki .env"""
    if os.environ.get(ad):
        return os.environ[ad]
    if os.path.exists(".env"):
        for l in open(".env", encoding="utf-8"):
            if l.strip().startswith(ad + "="):
                return l.split("=", 1)[1].strip().strip('"').strip("'")
    return None


YT = env("YOUTUBE_API_KEY")
birim = 0
SAYFA = False  # True olunca arama sonuc sayfasindan


class KotaBitti(Exception):
    pass


def yt(yol, **p):
    global birim
    p["key"] = YT
    u = "https://www.googleapis.com/youtube/v3/" + yol + "?" + urllib.parse.urlencode(p)
    for deneme in range(3):
        try:
            with urllib.request.urlopen(u, timeout=60) as r:
                d = json.load(r)
            birim += 100 if yol == "search" else 1
            return d
        except urllib.error.HTTPError as e:
            govde = e.read().decode("utf-8", "replace")
            if e.code in (403, 429) and "quota" in govde.lower():
                raise KotaBitti()
            if deneme == 2:
                raise
            time.sleep(5)


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
# bu ay + <4 dk video ; bu ay + Shorts sekmesi (sp parametreleri YouTube'un kendi filtreleri)
SP_KISA = [("EgYIBBABGAQ%3D", r'"videoRenderer":\{"videoId":"([\w-]{11})"'), ("EgQIBBAJ", r'"videoId":"([\w-]{11})"')]
SP_HEPSI = [("EgQIBBAB", r'"videoRenderer":\{"videoId":"([\w-]{11})"')]  # bu ay + video


def sayfa_ara(q, kisa):
    ids = []
    for sp, rx in (SP_KISA if kisa else SP_HEPSI):
        u = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q) + "&sp=" + sp
        req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        html = ""
        for _ in range(3):
            try:
                html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
                break
            except Exception as e:
                print("sayfa hata", q, e)
                time.sleep(10)
        for i in re.findall(rx, html):
            if i not in ids:
                ids.append(i)
        time.sleep(1.5)
    return ids


def ara(q, after, kisa):
    global SAYFA
    if not SAYFA:
        p = dict(part="id", q=q, type="video", publishedAfter=after, order="viewCount", maxResults=50)
        if kisa:
            p["videoDuration"] = "short"
        try:
            return [it["id"]["videoId"] for it in yt("search", **p).get("items", [])]
        except KotaBitti:
            print("API arama kotasi bitti -> sonuc sayfasindan devam")
            SAYFA = True
    return sayfa_ara(q, kisa)


def sure_sn(iso):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def videolar(ids):
    out = {}
    for i in range(0, len(ids), 50):
        d = yt("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for v in d.get("items", []):
            out[v["id"]] = v
    return out


GEM_MODELLER = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def gemini_izle(url, soru, anahtar):
    govde = {"contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": soru +
             "\nSIKI OL: yalniz videoda ACIKCA bu nis goruluyor/duyuluyorsa 'evet'. Emin degilsen ya da baska spor/konuysa 'hayir'. "
             "Derleme/muzikli klip, haber, roportaj, liste videosu bu nis DEGILDIR (soru aksini soylemedikce). UYDURMA YOK. "
             "JSON don: {\"uygun\": \"evet|hayir\", \"anlatim_var\": true/false, \"dil\": \"...\", \"tarz\": \"<videonun tarzi, bir cumle>\", \"neden\": \"<karar sebebi, bir cumle>\"}"}]}],
             "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}
    hata = ""
    for model in GEM_MODELLER:
        u = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={anahtar}"
        req = urllib.request.Request(u, data=json.dumps(govde).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                d = json.load(r)
            return json.loads(d["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as e:
            hata = str(e)
    return {"hata": hata[:200]}


def main():
    global SAYFA
    ap = argparse.ArgumentParser()
    ap.add_argument("sorgular"); ap.add_argument("klasor")
    ap.add_argument("--kelime", required=True, help="nis kelimeleri, virgulle (baslik filtresi)")
    ap.add_argument("--gun", type=int, default=30)
    ap.add_argument("--kisa", action="store_true", help="yalniz Shorts (<=3 dk)")
    ap.add_argument("--haric", help="panelde olan handle listesi (satir basi @handle)")
    ap.add_argument("--ilk", type=int, default=25, help="ayrintili bakilacak kanal sayisi")
    ap.add_argument("--izle", type=int, default=0, help="Gemini'ye izletilecek kanal sayisi")
    ap.add_argument("--soru", default="Bu video bu nise uygun bir kaynak mi?")
    ap.add_argument("--sayfa", action="store_true", help="aramayi sonuc sayfasindan yap")
    a = ap.parse_args()
    if not YT:
        raise SystemExit(".env icinde YOUTUBE_API_KEY yok")
    SAYFA = a.sayfa
    kelimeler = [k.strip().lower() for k in a.kelime.split(",") if k.strip()]
    nise_uyar = lambda baslik: any(k in baslik.lower() for k in kelimeler)
    os.makedirs(a.klasor, exist_ok=True)
    after = (datetime.now(timezone.utc) - timedelta(days=a.gun)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sinir = datetime.now(timezone.utc) - timedelta(days=a.gun)
    haric = set()
    if a.haric and os.path.exists(a.haric):
        haric = {l.strip().lower().lstrip("@") for l in open(a.haric, encoding="utf-8") if l.strip()}

    # 1) arama
    bulunan = {}
    for l in open(a.sorgular, encoding="utf-8"):
        q = l.strip()
        if not q or q.startswith("#"):
            continue
        ids = ara(q, after, a.kisa)
        print(f"ara: {len(ids):3d}  {q}")
        for vid in ids:
            bulunan.setdefault(vid, q)
        time.sleep(1.5)
    if not bulunan:
        raise SystemExit("HIC VIDEO BULUNAMADI (arama calismadi) — cikti yazilmadi")
    try:
        V = videolar(list(bulunan))
    except KotaBitti:
        raise SystemExit("API kotasi tamamen bitti (videos cagrisi da yok) — yarin tekrar")

    # 2) videolar.tsv + kanala grupla (yalniz nise uyan basliklar sayilir)
    kanal = {}
    with open(os.path.join(a.klasor, "videolar.tsv"), "w", encoding="utf-8") as f:
        f.write("video\tizlenme\tsn\ttarih\tkanal_id\tkanal\tnis\tbaslik\tsorgu\n")
        for vid, v in V.items():
            s, st = v["snippet"], v.get("statistics", {})
            sn = sure_sn(v["contentDetails"].get("duration"))
            if a.kisa and sn > 180:
                continue
            if datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00")) < sinir:
                continue
            iz = int(st.get("viewCount", 0))
            uy = nise_uyar(s["title"])
            f.write(f"{vid}\t{iz}\t{sn}\t{s['publishedAt'][:10]}\t{s['channelId']}\t{s['channelTitle']}\t{int(uy)}\t{s['title'].replace(chr(9), ' ')}\t{bulunan[vid]}\n")
            if not uy:
                continue
            k = kanal.setdefault(s["channelId"], {"ad": s["channelTitle"], "isabet": 0, "izlenmeler": [], "sorgular": set(), "en_iyi": (0, "", "")})
            k["isabet"] += 1; k["izlenmeler"].append(iz); k["sorgular"].add(bulunan[vid])
            if iz > k["en_iyi"][0]:
                k["en_iyi"] = (iz, vid, s["title"])
    if not kanal:
        raise SystemExit("Nise uyan baslik yok — --kelime listesini genislet")

    # 3) on eleme: nise uyan video sayisi onde, izlenme logaritmik (buyuk genel kanallar one cikmasin)
    sira = sorted(kanal.items(), key=lambda kv: kv[1]["isabet"] * math.log10(10 + statistics.median(kv[1]["izlenmeler"])), reverse=True)
    ids = [cid for cid, _ in sira[: a.ilk * 2]]
    C = {}
    for i in range(0, len(ids), 50):
        d = yt("channels", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for c in d.get("items", []):
            C[c["id"]] = c

    # 4) ayrinti: son 20 yukleme → siklik, medyan izlenme, nis orani
    satir = []
    for cid, k in sira[: a.ilk * 2]:
        c = C.get(cid)
        if not c:
            continue
        handle = (c["snippet"].get("customUrl") or "").lstrip("@")
        if handle.lower() in haric:
            continue
        abone = int(c["statistics"].get("subscriberCount", 0) or 0)
        try:
            pl = c["contentDetails"]["relatedPlaylists"]["uploads"]
            items = yt("playlistItems", part="contentDetails", playlistId=pl, maxResults=20).get("items", [])
            son = videolar([it["contentDetails"]["videoId"] for it in items])
        except Exception:
            son = {}
        sv = sorted(son.values(), key=lambda v: v["snippet"]["publishedAt"], reverse=True)
        tarihler = [v["snippet"]["publishedAt"] for v in sv]
        izl = [int(v.get("statistics", {}).get("viewCount", 0)) for v in sv]
        kisa_oran = (sum(1 for v in sv if sure_sn(v["contentDetails"].get("duration")) <= 180) / len(sv)) if sv else 0
        nis_oran = (sum(1 for v in sv if nise_uyar(v["snippet"]["title"])) / len(sv)) if sv else 0
        haftada = 0.0
        if len(tarihler) >= 2:
            ilk_t = datetime.fromisoformat(tarihler[-1].replace("Z", "+00:00"))
            haftada = round(len(tarihler) / max(1, (datetime.now(timezone.utc) - ilk_t).days) * 7, 1)
        son_tarih = tarihler[0][:10] if tarihler else ""
        med = int(statistics.median(izl)) if izl else 0
        son_nis = next((v for v in sv if nise_uyar(v["snippet"]["title"]) and v["id"] != k["en_iyi"][1]), None)
        # puan /10: medyan 0-3 · siklik 0-2 · nis orani (son 20) 0-2 · isabet 0-1 · izlenme/abone 0-1 · Shorts 0-1
        puan = round((3 if med >= 100000 else 2 if med >= 30000 else 1 if med >= 10000 else 0)
                     + min(haftada, 7) / 7 * 2 + nis_oran * 2 + min(k["isabet"], 5) / 5
                     + min(med / max(abone, 1), 1) + (kisa_oran if a.kisa else 1), 1)
        satir.append({"kanal": c["snippet"]["title"], "handle": "@" + handle if handle else cid, "kanal_id": cid,
                      "abone": abone, "haftada": haftada, "son_yukleme": son_tarih, "son20_medyan": med,
                      "kisa_orani": round(kisa_oran, 2), "nis_orani": round(nis_oran, 2), "isabet": k["isabet"],
                      "en_iyi_video": f"https://www.youtube.com/watch?v={k['en_iyi'][1]}", "en_iyi_izlenme": k["en_iyi"][0],
                      "en_iyi_baslik": k["en_iyi"][2],
                      "ikinci_video": f"https://www.youtube.com/watch?v={son_nis['id']}" if son_nis else "",
                      "sorgular": " | ".join(sorted(k["sorgular"]))[:200], "puan": puan})
        if len(satir) >= a.ilk:
            break
    satir.sort(key=lambda r: r["puan"], reverse=True)

    # 5) Gemini (istege bagli): nise uyan en iyi video + kanalin son nis videosu; ikisi de 'evet' ise uygun
    izle = {}
    if a.izle:
        anahtarlar = [x for x in (env("GEMINI_API_KEY"), env("GEMINI_API_KEY_2")) if x]
        for i, r in enumerate(satir[: a.izle]):
            sonuc = [gemini_izle(r["en_iyi_video"], a.soru, anahtarlar[i % len(anahtarlar)])]
            time.sleep(6)
            if r["ikinci_video"]:
                sonuc.append(gemini_izle(r["ikinci_video"], a.soru, anahtarlar[(i + 1) % len(anahtarlar)]))
                time.sleep(6)
            evet = all(isinstance(x, dict) and x.get("uygun") == "evet" for x in sonuc)
            r["gemini"] = {"uygun": "evet" if evet else "hayir", "tarz": (sonuc[0].get("tarz", "") if isinstance(sonuc[0], dict) else ""), "videolar": sonuc}
            izle[r["handle"]] = r["gemini"]
        json.dump(izle, open(os.path.join(a.klasor, "izle.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    alanlar = ["puan", "kanal", "handle", "abone", "haftada", "son_yukleme", "son20_medyan", "nis_orani", "kisa_orani", "isabet",
               "en_iyi_izlenme", "en_iyi_video", "ikinci_video", "en_iyi_baslik", "sorgular", "kanal_id"]
    with open(os.path.join(a.klasor, "kanallar.tsv"), "w", encoding="utf-8") as f:
        f.write("\t".join(alanlar) + "\tgemini\n")
        for r in satir:
            f.write("\t".join(str(r[x]).replace("\t", " ") for x in alanlar) + "\t" + json.dumps(r.get("gemini", ""), ensure_ascii=False) + "\n")
    with open(os.path.join(a.klasor, "kanallar.md"), "w", encoding="utf-8") as f:
        kaynak = "sonuc sayfasi" if SAYFA else "API"
        f.write(f"# Kanal adaylari ({datetime.now():%d.%m.%Y}) — son {a.gun} gun, {len(V)} video, arama: {kaynak}, ~{birim} API birimi\n\n")
        f.write("| # | Kanal | Abone | Haftada | Son 20 medyan | Nis orani | En iyi video | Puan | Gemini |\n|---|---|---|---|---|---|---|---|---|\n")
        for i, r in enumerate(satir, 1):
            g = r.get("gemini") or {}
            gtxt = f"{g.get('uygun', '')}: {g.get('tarz', '')}" if g else ""
            f.write(f"| {i} | [{r['kanal']}](https://www.youtube.com/{r['handle']}) | {r['abone']:,} | {r['haftada']} | {r['son20_medyan']:,} | {r['nis_orani']} | [{r['en_iyi_izlenme']:,}]({r['en_iyi_video']}) | {r['puan']} | {gtxt} |\n")
    print(f"bitti: {len(V)} video, {len(satir)} kanal, arama {'sayfa' if SAYFA else 'API'}, ~{birim} birim -> {a.klasor}")


if __name__ == "__main__":
    main()
