# -*- coding: utf-8 -*-
"""Ortak Playwright Chrome profili icin TEK kilit: birden fazla tarayici ajani/script ayni profili sirayla kullanir.

Gorsel uretim script'leri (ChatGPT, Google Flow vb.) ayni profili kullanir; aynı anda iki Chrome
aynı profili açamaz. Her script tarayıcıyı açmadan önce bu kilidi alır, kapatınca bırakır.

Kilit: <bu klasor>/.kilit_chrome/ (mkdir = atomik) + içinde sahip.json (pid, iş, başlangıç, nabız).
- Sahip süreç ölmüşse ya da nabız 10 dk'dır gelmiyorsa kilit bayat sayılır, silinir.
- Kilit boş olsa bile profil başka bir Chrome'da açıksa (ör. Playwright MCP) beklenir.
- kopya=True: ana profil meşgulse profilin kopyasıyla (_profil_kopya/, kendi kilidi .kilit_kopya) hemen çalışır.

Script içinde:
    from chrome_lock import ChromeKilidi
    with ChromeKilidi("image job", bekle_sn=10800, kopya=False, log=log) as profil:
        ctx = pw.chromium.launch_persistent_context(str(profil), ...)

Komut satırı:
    python chrome_lock.py durum                 # kim tutuyor, profil açık mı
    python chrome_lock.py temizle               # yalnız BAYAT kilidi siler
    python chrome_lock.py sar [--bekle SN] -- <komut ...>   # kilitsiz eski bir script'i kilit altında çalıştır
"""
import atexit
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

KLASOR = Path(__file__).resolve().parent
PROFIL = Path(os.environ.get("CHROME_PROFILE_DIR", str(Path.home() / ".chrome-agent-profile")))
KOPYA_PROFIL = KLASOR / "_profil_kopya"
KILIT_ANA = KLASOR / ".kilit_chrome"
KILIT_KOPYA = KLASOR / ".kilit_kopya"
NABIZ_SN = 30          # sahip bu aralıkla nabız yazar
BAYAT_NABIZ_SN = 600   # nabız bu kadar gelmezse kilit bayat
YARIM_KILIT_SN = 120   # sahip.json yazılmamış kilit klasörü bu kadar eskiyse bayat
KONTROL_SN = 10
RAPOR_SN = 60


def _log_varsayilan(m):
    print(f"[{datetime.now():%H:%M:%S}] {m}", flush=True)


def pid_yasiyor(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # erişim reddi = süreç var
        try:
            kod = ctypes.c_ulong()
            if not k.GetExitCodeProcess(h, ctypes.byref(kod)):
                return True
            return kod.value == 259  # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def profil_acik_mi(profil: Path) -> bool:
    """Profil şu an bir chrome.exe tarafından kullanılıyor mu (komut satırında --user-data-dir)."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | ForEach-Object { $_.CommandLine }"],
            capture_output=True, text=True, timeout=30).stdout or ""
        return str(profil).lower() in out.lower()
    except Exception:
        return False


def _oku(kilit: Path):
    try:
        return json.loads((kilit / "sahip.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def kilit_durumu(kilit: Path):
    """(durum, bilgi): durum = 'bos' | 'dolu' | 'bayat'."""
    if not kilit.exists():
        return "bos", None
    s = _oku(kilit)
    if s is None:
        try:
            yas = time.time() - kilit.stat().st_mtime
        except FileNotFoundError:
            return "bos", None
        return ("bayat" if yas > YARIM_KILIT_SN else "dolu"), {"is": "?(sahip.json yok)", "yas_sn": int(yas)}
    if not pid_yasiyor(s.get("pid", 0)):
        return "bayat", s
    if time.time() - s.get("nabiz", 0) > BAYAT_NABIZ_SN:
        return "bayat", s
    return "dolu", s


def _ozet(s):
    if not s:
        return "?"
    bas = s.get("baslangic_yazi") or "?"
    return f"{s.get('is', '?')} (pid {s.get('pid', '?')}, başladı {bas})"


def _kilit_al(kilit: Path, is_adi: str, log) -> bool:
    durum, s = kilit_durumu(kilit)
    if durum == "bayat":
        log(f"Bayat kilit siliniyor: {kilit.name} ← {_ozet(s)}")
        shutil.rmtree(kilit, ignore_errors=True)
    try:
        kilit.mkdir()
    except FileExistsError:
        return False
    simdi = time.time()
    bilgi = {"pid": os.getpid(), "is": is_adi, "baslangic": simdi,
             "baslangic_yazi": datetime.now().strftime("%d.%m %H:%M:%S"), "nabiz": simdi,
             "komut": " ".join(sys.argv)[:300]}
    _yaz(kilit, bilgi)
    return True


def _yaz(kilit: Path, bilgi):
    tmp = kilit / "sahip.json.tmp"
    tmp.write_text(json.dumps(bilgi, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, kilit / "sahip.json")


def _birak(kilit: Path):
    s = _oku(kilit)
    if s and s.get("pid") == os.getpid():
        shutil.rmtree(kilit, ignore_errors=True)


def profil_kopyala(log=_log_varsayilan) -> Path:
    log(f"Profil kopyalanıyor → {KOPYA_PROFIL}")
    atla = shutil.ignore_patterns("Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache",
                                  "GPUPersistentCache", "Service Worker", "Crashpad", "BrowserMetrics*",
                                  "Singleton*", "lockfile", "*.pma", "optimization_guide_model_store",
                                  "OnDeviceHeadSuggestModel")
    if KOPYA_PROFIL.exists():
        shutil.rmtree(KOPYA_PROFIL, ignore_errors=True)
    shutil.copytree(PROFIL, KOPYA_PROFIL, ignore=atla, dirs_exist_ok=True)
    return KOPYA_PROFIL


class ChromeKilidi:
    def __init__(self, is_adi: str, bekle_sn: int = 10800, kopya: bool = False, log=None):
        self.is_adi = is_adi
        self.bekle_sn = bekle_sn
        self.kopya = kopya
        self.log = log or _log_varsayilan
        self.kilit = None
        self.profil = None
        self._dur = threading.Event()
        self._t = None

    def _dene(self, kilit: Path, profil: Path, kopyala: bool):
        if not _kilit_al(kilit, self.is_adi, self.log):
            return None
        if kopyala:
            # kopya profili hiçbir şey açık tutmamalı; ana profil açık olsa da kopya çalışır
            if profil_acik_mi(KOPYA_PROFIL):
                _birak(kilit)
                return "kopya-acik"
            self.kilit = kilit
            self.profil = profil_kopyala(self.log)
            return self.profil
        if profil_acik_mi(profil):
            _birak(kilit)
            return "profil-acik"
        self.kilit = kilit
        self.profil = profil
        return self.profil

    def __enter__(self) -> Path:
        return self.profil if self.kilit else self.al()

    def al(self) -> Path:
        """Kilidi alır (bekler), kullanılacak profil yolunu döner. Sonra 'with kilit:' ile bırakılır."""
        bas = time.time()
        son_rapor = 0
        while True:
            sonuc = self._dene(KILIT_ANA, PROFIL, False)
            if isinstance(sonuc, Path):
                break
            neden_ana = "profil başka bir Chrome'da açık (kilitsiz; ör. Playwright MCP)" if sonuc == "profil-acik" \
                else f"kilit {_ozet(kilit_durumu(KILIT_ANA)[1])} elinde"
            if self.kopya:
                sonuc2 = self._dene(KILIT_KOPYA, KOPYA_PROFIL, True)
                if isinstance(sonuc2, Path):
                    self.log(f"Ana profil meşgul ({neden_ana}) → kopya profille çalışılıyor")
                    break
            gecen = time.time() - bas
            if gecen > self.bekle_sn:
                raise TimeoutError(f"Chrome profili {int(gecen)} sn boşalmadı: {neden_ana}")
            if time.time() - son_rapor >= RAPOR_SN:
                self.log(f"Chrome bekleniyor ({int(gecen // 60)} dk): {neden_ana}")
                son_rapor = time.time()
            time.sleep(KONTROL_SN)
        if time.time() - bas > 5:
            self.log(f"Chrome kilidi alındı ({int(time.time() - bas)} sn beklendi)")
        atexit.register(self._kapat)
        self._t = threading.Thread(target=self._nabiz, daemon=True)
        self._t.start()
        return self.profil

    def _nabiz(self):
        while not self._dur.wait(NABIZ_SN):
            s = _oku(self.kilit)
            if not s or s.get("pid") != os.getpid():
                return
            s["nabiz"] = time.time()
            try:
                _yaz(self.kilit, s)
            except Exception:
                pass

    def _kapat(self):
        self._dur.set()
        if self.kilit:
            _birak(self.kilit)
            self.kilit = None

    def __exit__(self, *a):
        self._kapat()
        return False


def _durum_yaz():
    for k in (KILIT_ANA, KILIT_KOPYA):
        d, s = kilit_durumu(k)
        print(f"{k.name}: {d}  {_ozet(s) if s else ''}")
    print(f"ana profil Chrome'da açık: {'EVET' if profil_acik_mi(PROFIL) else 'hayır'}")
    print(f"kopya profil Chrome'da açık: {'EVET' if profil_acik_mi(KOPYA_PROFIL) else 'hayır'}")


def main(argv):
    if not argv or argv[0] == "durum":
        _durum_yaz()
        return 0
    if argv[0] == "temizle":
        for k in (KILIT_ANA, KILIT_KOPYA):
            d, s = kilit_durumu(k)
            if d == "bayat":
                shutil.rmtree(k, ignore_errors=True)
                print(f"silindi (bayat): {k.name} {_ozet(s)}")
            else:
                print(f"{k.name}: {d} (dokunulmadı)")
        return 0
    if argv[0] == "sar":
        kalan = argv[1:]
        if "--" not in kalan:
            print("kullanım: chrome_lock.py sar [--bekle SN] -- <komut ...>")
            return 2
        i = kalan.index("--")
        secenek, komut = kalan[:i], kalan[i + 1:]
        bekle = int(secenek[secenek.index("--bekle") + 1]) if "--bekle" in secenek else 10800
        with ChromeKilidi("sar: " + " ".join(komut)[:120], bekle_sn=bekle):
            return subprocess.call(komut)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
