# -*- coding: utf-8 -*-
"""Ses kesimi v4 (5 Ara 2026) — Kelime koruyan kesim + CapCut tarzi ust uste dizilim.

Ne yapar (TTS sesini Shorts icin akici keser, kelime sonlarini yutmaz):
  - Sessizlik = 5 ms kare enerjisi ESIK'in (−45 dBFS) altı. ≥ MIN_SESSIZ (0,15 sn) süren her sessizlik TAMAMEN atılır;
    sonraki konuşma bloğu bir öncekinin bitişinden 1/30 sn ÖNCE girer (bloklar üst üste biner, CapCut gibi).
  - Koruma (kelime yutulmaz): hiçbir ses parçası atılmaz; 0,15 sn'den kısa duraklar (kelime içi k-t/t-t kapanması) olduğu gibi kalır;
    kelime kuyruğu (−60 dBFS'nin üstündeki sönüm, en çok 0,12 sn) ve sonraki kelimenin yumuşak başı (h/f, en çok 0,08 sn) korunur.
    Binme bu korunan kuyruğun/başın üstüne olur. Binen yerde iki blok toplanır; kesim kenarlarında 6 ms yumuşak geçiş.
  - Baştaki sessizlik atılır (yumuşak baş kalır), sondaki sessizlik kuyruk + 0,05 sn'ye iner.
  - Bitince ölçer: konuşma arasında 0,15 sn'den uzun boşluk kaldı mı (−45 dB ve −35 dB) → olcum.json.

Kullanım (Windows'ta -X utf8 GEREKMEZ):
  python ses_kes.py <iş klasörü>                       → <iş>/ses/ses_ham.mp3'ten <iş>/ses/ses.wav + bloklar.json + olcum.json
  python ses_kes.py <iş> --girdi X.mp3 --cikti Y.wav   → Y.wav + Y_bloklar.json + Y_olcum.json (deneme/karşılaştırma için)
  Ayar: --esik -45  --min 0.15  --bindir 0.0333
bloklar.json: her blok {kaynak_bas, kaynak_son, zaman_bas, zaman_son} — ham sn ↔ kesilmiş sn. Bloklar üst üste biner:
  zaman_bas(k+1) = zaman_son(k) − bindirme. Ham t ∈ [kaynak_bas, kaynak_son] → yeni = zaman_bas + (t − kaynak_bas).
"""
import os, sys, json, argparse, subprocess, wave
from pathlib import Path
import numpy as np

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace"); sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

FF = os.environ.get("FFMPEG", "ffmpeg"); SR = 48000  # ffmpeg must be on PATH or set FFMPEG
KARE = 0.005                 # enerji penceresi
KUYRUK_ESIK = -60.0          # sönüm/kuyruk bu seviyenin üstündeyse ses sayılır
KUYRUK_MAX, BAS_MAX = 0.12, 0.08
SON_SESSIZ = 0.05            # dosya sonunda kuyruktan sonra bırakılan sessizlik
GECIS = 0.006

def db_kare(x):
    pw = int(KARE * SR); m = len(x) // pw
    return 20 * np.log10(np.sqrt((x[:m * pw].reshape(m, pw) ** 2).mean(1)) + 1e-9)

def kosular(maske):
    """maske False olan ardışık kare aralıkları"""
    out = []; i = 0; m = len(maske)
    while i < m:
        if maske[i]: i += 1; continue
        j = i
        while j < m and not maske[j]: j += 1
        out.append((i, j)); i = j
    return out

def bosluk_olc(y, esik):
    """konuşma arası (baş/son hariç) esik altı boşluklar, sn"""
    d = db_kare(y); k = kosular(d > esik)
    return [round((j - i) * KARE, 3) for i, j in k if i > 0 and j < len(d)]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("is_klasoru"); ap.add_argument("--girdi"); ap.add_argument("--cikti")
    ap.add_argument("--esik", type=float, default=-45.0); ap.add_argument("--min", type=float, default=0.15)
    ap.add_argument("--bindir", type=float, default=1 / 30)
    a = ap.parse_args()
    IS = Path(a.is_klasoru).resolve()
    girdi = Path(a.girdi).resolve() if a.girdi else IS / "ses/ses_ham.mp3"
    if a.cikti:
        cikti = Path(a.cikti).resolve(); bl_yol = cikti.with_name(cikti.stem + "_bloklar.json"); ol_yol = cikti.with_name(cikti.stem + "_olcum.json")
    else:
        cikti = IS / "ses/ses.wav"; bl_yol = IS / "ses/bloklar.json"; ol_yol = IS / "ses/olcum.json"

    r = subprocess.run([FF, "-v", "error", "-i", str(girdi), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True)
    if r.returncode or not r.stdout: sys.exit(f"ses okunamadı: {girdi}\n{r.stderr.decode('utf-8', 'replace')[:400]}")
    x = np.frombuffer(r.stdout, np.float32).astype(np.float64); N = len(x)
    pw = int(KARE * SR); db = db_kare(x); m = len(db)
    ses = db > a.esik
    if not ses.any(): sys.exit("seste konuşma bulunamadı (eşik çok yüksek?)")

    kn, bn = int(round(KUYRUK_MAX / KARE)), int(round(BAS_MAX / KARE))
    def kuyruk(i, j):   # sessizlik başından itibaren korunan sönüm sonu (kare)
        a0 = i; k = 0
        while a0 < j and k < kn and db[a0] > KUYRUK_ESIK: a0 += 1; k += 1
        return a0
    def yumusak_bas(i, j):  # sonraki kelimenin korunan yumuşak başı (kare)
        b0 = j; k = 0
        while b0 > i and k < bn and db[b0 - 1] > KUYRUK_ESIK: b0 -= 1; k += 1
        return b0

    atilacak = []   # (örnek_bas, örnek_son) — ham sesten atılan aralıklar
    for i, j in kosular(ses):
        if i == 0:                                       # baştaki sessizlik
            b0 = yumusak_bas(0, j)
            if b0 > 0: atilacak.append((0, b0 * pw))
            continue
        if j >= m:                                       # sondaki sessizlik
            kes0 = kuyruk(i, m) * pw + int(SON_SESSIZ * SR)
            if kes0 < N: atilacak.append((kes0, N))
            continue
        if (j - i) * KARE < a.min: continue              # kısa duraklar (kelime içi kapanma) olduğu gibi kalır
        a0 = kuyruk(i, j); b0 = yumusak_bas(a0, j)
        if b0 > a0: atilacak.append((a0 * pw, b0 * pw))

    parcalar = []; konum = 0
    for s0, s1 in atilacak:
        if s0 > konum: parcalar.append((konum, s0))
        konum = max(konum, s1)
    if konum < N: parcalar.append((konum, N))

    # CapCut dizilimi: her blok bir öncekinin bitişinden `bindir` sn önce başlar (binme ≤ blokların yarısı)
    bas_ornek = []; t = 0
    for k, (s0, s1) in enumerate(parcalar):
        if k:
            onceki = parcalar[k - 1][1] - parcalar[k - 1][0]
            ov = min(int(a.bindir * SR), onceki // 2, (s1 - s0) // 2)
            t = bas_ornek[-1] + onceki - ov
        bas_ornek.append(t)
    toplam = bas_ornek[-1] + parcalar[-1][1] - parcalar[-1][0]
    y = np.zeros(toplam)
    f = int(GECIS * SR); rp = np.linspace(0, 1, f)
    js = []
    for k, ((s0, s1), o) in enumerate(zip(parcalar, bas_ornek)):
        seg = x[s0:s1].copy()
        if len(seg) > 2 * f:
            if k > 0: seg[:f] *= rp
            if k < len(parcalar) - 1: seg[-f:] *= rp[::-1]
        y[o:o + len(seg)] += seg
        js.append({"kaynak_bas": round(s0 / SR, 6), "kaynak_son": round(s1 / SR, 6), "zaman_bas": round(o / SR, 6), "zaman_son": round((o + len(seg)) / SR, 6)})
    sure = toplam / SR
    cikti.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(cikti), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())

    atilan = [(s1 - s0) / SR for s0, s1 in atilacak]
    b45, b35 = bosluk_olc(y, a.esik), bosluk_olc(y, -35.0)
    kural = (f"ses_kes v4: sessizlik (<{a.esik:g} dBFS) >= {a.min:g} sn tamamen atilir, bloklar {a.bindir:.4f} sn ust uste biner; "
             f"kuyruk >{KUYRUK_ESIK:g} dB (<= {KUYRUK_MAX} sn) ve yumusak bas (<= {BAS_MAX} sn) korunur; ses parcasi atilmaz")
    bl_yol.write_text(json.dumps({"ham_sure": round(N / SR, 4), "sure": round(sure, 4), "bindirme_sn": round(a.bindir, 4), "kural": kural, "bloklar": js},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    olc = {"ham_sure": round(N / SR, 3), "sure": round(sure, 3), "blok": len(js), "atilan_toplam": round(sum(atilan), 3),
           "en_uzun_atilan_bosluk": round(max(atilan), 3) if atilan else 0, "en_kisa_atilan_bosluk": round(min(atilan), 3) if atilan else 0,
           "kalan_en_uzun_bosluk_45db": max(b45, default=0), "kalan_015_ustu_bosluk_45db": [g for g in b45 if g > 0.15],
           "kalan_en_uzun_bosluk_35db_alt": max(b35, default=0), "kalan_015_ustu_bosluk_35db": [g for g in b35 if g > 0.15]}
    metin = IS / "ses/metin_ses.txt"
    if metin.exists():
        kel = len(metin.read_text(encoding="utf-8").split()); olc.update(kelime=kel, kelime_sn=round(kel / sure, 2))
    ol_yol.write_text(json.dumps(olc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ham {N / SR:.2f} sn -> {sure:.2f} sn | {len(js)} blok (üst üste {a.bindir * 1000:.0f} ms) | atılan {len(atilan)} sessizlik, toplam {sum(atilan):.2f} sn"
          + (f" | {olc['kelime_sn']} kelime/sn" if "kelime_sn" in olc else ""))
    print(f"kalan boşluk: en uzun {olc['kalan_en_uzun_bosluk_45db']:.3f} sn (-45 dB), {olc['kalan_en_uzun_bosluk_35db_alt']:.3f} sn (-35 dB YKM ölçüsü); "
          f">0,15 sn: {len(olc['kalan_015_ustu_bosluk_45db'])} / {len(olc['kalan_015_ustu_bosluk_35db'])}")
    print("çıktı:", cikti)

if __name__ == "__main__":
    main()
