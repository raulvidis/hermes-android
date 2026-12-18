#!/usr/bin/env python3
"""TikTok'ta insan ritminde dolaşma (Hermes Bridge / yerel relay üstünden).

Kullanım: tiktok_gez.py [--dakika 10] [--gunluk DOSYA]

İzler ve kaydırır; varsayılanı pasiftir: beğeni ve yorum kapalıdır (oran 0),
hazır yorum metinleri varsayılan akışta kullanılmaz. Beğeni/yorum ancak
--begeni-oran / --yorum-oran açıkça verilirse yapılır. Takip, paylaşım, mesaj yok.
Kaydırma mesafesi (short/medium/long) ve bekleme süresi her videoda değişir.
Ön plandaki paket TikTok değilse veya akış ekranından çıkılmışsa durur.
Uyarı/doğrulama/giriş ekranı görülürse durur. Görülen kullanıcı adı ve
açıklamalar günlüğe yazılır (rakip araştırması için).
"""
import json, pathlib, random, re, sys, time, requests

H = pathlib.Path(__file__).resolve().parent
def _yerel_deger(ad, varsayilan=""):
    dosya = H / ad
    return dosya.read_text().strip() if dosya.exists() else varsayilan
ADRES = "http://" + _yerel_deger("adres.txt", "127.0.0.1") + ":8766"
PAKET = "com.zhiliaoapp.musically"
S = requests.Session()
_yerel_kod = _yerel_deger("kod.txt")
if _yerel_kod: S.headers["Authorization"] = "Bearer " + _yerel_kod

UYARI = ("verify", "verification", "captcha", "log in", "login", "sign in", "suspended",
         "too many", "try again later", "community guidelines", "restricted", "account is",
         "unusual activity", "suspicious", "couldn't load", "something went wrong", "banned")
ILGI = ("linux", "ubuntu", "kali", "terminal", "bash", "shell", "server", "homelab", "docker",
        "python", "coding", "programming", "ssh", "command", "sysadmin", "network", "cybersecurity",
        "hacking", "open source", "debian", "fedora", "arch", "raspberry", "windows", "computer",
        "tech", "laptop", "distro", "kernel", "git", "cloud", "devops")
TR = str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")
KONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z~]|[\x00-\x1f\x7f]")

def temiz(s):
    return KONTROL.sub("", s or "").strip()

def cagir(m, yol, **b):
    x = S.request(m, ADRES + yol, json=b or None, timeout=40)
    try: return x.json()
    except ValueError: return {"http": x.status_code}

def gez(n):
    for x in n if isinstance(n, list) else [n]:
        yield x; yield from gez(x.get("children") or [])

def ekran():
    d = cagir("GET", "/screen"); d = d.get("data") or d
    dugumler = list(gez(d.get("tree") or []))
    paketler = {x["packageName"] for x in dugumler if x.get("packageName")}
    metinler = [x.get("text") or x.get("contentDescription") or "" for x in dugumler
                if x.get("packageName") not in ("gesture", "com.android.systemui")]
    return paketler, [m for m in (temiz(x) for x in metinler) if m]

def yorum_paneli(metinler):
    kucuk = [m.lower() for m in metinler]
    kat = " | ".join(kucuk)
    # Feed'deki "Read or add comments. N comments" yorum paneli değildir.
    giris = any(re.search(r"\badd (a )?comment\b(?!s)", m) for m in kucuk)
    return (giris or "view all comments" in kat
            or any(m.strip() == "comments" for m in kucuk))

def profil_sayfasi(metinler):
    kat = " | ".join(m.lower() for m in metinler)
    return any(k in kat for k in ("edit profile", "share profile", "follow back", "profile views", "reposts"))

def durum(metinler):
    """feed: akışta; uyari: durulacak ekran; yorum/profil: akış dışı zararsız; diger: akış değil."""
    alt = " | ".join(metinler).lower()
    if any(u in alt for u in UYARI):
        return "uyari"
    if yorum_paneli(metinler):
        return "yorum"
    if "for you" in alt and ("video" in alt or "like video" in alt or "add or remove" in alt):
        return "feed"
    if profil_sayfasi(metinler):
        return "profil"
    return "diger"

def ekran_oku(deneme=3):
    """Ekranı oku; geçici boş ağaçta kısa bekleyip birkaç kez dene."""
    paketler, metinler = set(), []
    for i in range(max(1, deneme)):
        paketler, metinler = ekran()
        if metinler and PAKET in paketler:
            return paketler, metinler
        if i + 1 < deneme:
            time.sleep(0.7)
    return paketler, metinler

def video_imzasi(metinler):
    """Aynı videoyu başka videodan ayıran kısa imza (kaydırma ilerledi mi?)."""
    kullanici = next((m for m in metinler if m.startswith("@")), "")
    hesap = next((m[:-len(" profile")].strip() for m in metinler if m.endswith(" profile")), "")
    begeni = next((m for m in metinler if m.startswith("Like video ")), "")
    aciklama = max((m for m in metinler if len(m) > 25), key=len, default="")
    return (kullanici, hesap, begeni, aciklama[:200])

def sekmeye_dokun():
    """Akıştaki 'For You' / 'Sana Özel' sekmesine dokunmayı dener."""
    ds = dugumler()
    adaylar = [x for x in ds
               if x.get("packageName") not in (None, "gesture", "com.android.systemui")
               and gorunur(x) and etiket(x).lower() in ("for you", "sana özel")]
    tik = [x for x in adaylar if x.get("clickable")]
    secim = tik or adaylar
    # Aynı sekme iki düğüm olarak gelebilir (metin + görünüm); merkezleri aynıysa tek say.
    merkezler = []
    for x in secim:
        m = merkez(x)
        if m is not None and m not in merkezler:
            merkezler.append(m)
    if len(merkezler) != 1:
        return False
    return dokun_xy(secim[0]) or dokun_dugum(secim[0])

def kapat_dogrudan(metinler):
    """Zararsız alt sayfa (ör. telefon ekleme isteği) açıksa Close düğmesine bas."""
    kat = " | ".join(m.lower() for m in metinler)
    if not any(k in kat for k in ("add your phone number", "add phone", "extra security")):
        return False
    ds = dugumler()
    kapat = [x for x in ds
             if x.get("packageName") not in (None, "gesture", "com.android.systemui")
             and gorunur(x) and etiket(x).lower() == "close"]
    if len(kapat) != 1:
        return False
    return dokun_xy(kapat[0]) or dokun_dugum(kapat[0])

def _tiktok_uyandir():
    """Ekran uyumuş olabilir: tablet.py uyandir gibi önce uyandır, sonra gerekirse
    yukarı kaydır; TikTok önde değilse yeniden aç."""
    cagir("POST", "/press_key", key="wake"); time.sleep(1.0)
    paketler, metinler = ekran_oku(2)
    if PAKET in paketler:
        return paketler, metinler
    if durum(metinler) == "uyari":
        return paketler, metinler
    # Ekran ağacı boşsa uyku/kilit ekranı olabilir: tableti uyandır.
    cagir("POST", "/swipe", direction="up", distance="long"); time.sleep(1.2)
    paketler, metinler = ekran_oku(2)
    if PAKET in paketler:
        return paketler, metinler
    if durum(metinler) == "uyari":
        return paketler, metinler
    cagir("POST", "/open_app", package=PAKET); time.sleep(3.5)
    return ekran_oku()

def akis_kurtar():
    """Akış dışı ama zararsız ekranda (yorum paneli, profil, alt sayfa) önce geri
    tuşu veya For You sekmesiyle akışa dönmeyi dene. Uyarı/doğrulama/giriş
    ekranında dur. Dönüş: (durum, paketler, metinler).
    """
    paketler, metinler = ekran_oku()
    if PAKET not in paketler:
        paketler, metinler = _tiktok_uyandir()
        if PAKET not in paketler:
            return ("uyari" if durum(metinler) == "uyari" else "paket"), paketler, metinler
    for i in range(6):
        d = durum(metinler)
        if d in ("feed", "uyari"):
            return d, paketler, metinler
        if d == "yorum":
            # Yorum paneli açık: geri tuşu paneli kapatır, aynı videoya döner.
            cagir("POST", "/press_key", key="back"); time.sleep(0.8)
        elif kapat_dogrudan(metinler):
            time.sleep(0.9)
        elif sekmeye_dokun():
            time.sleep(0.9)
        else:
            cagir("POST", "/press_key", key="back"); time.sleep(0.8)
        paketler, metinler = ekran_oku()
        if PAKET not in paketler:
            if durum(metinler) == "uyari":
                return "uyari", paketler, metinler
            # Profil/yorum/alt sayfadan geri çıkılmış olabilir: TikTok'u yeniden öne getir.
            cagir("POST", "/open_app", package=PAKET); time.sleep(3.0)
            paketler, metinler = ekran_oku()
            if PAKET not in paketler:
                return "paket", paketler, metinler
    return durum(metinler), paketler, metinler

def kaydir_ve_dogrula(onceki_imza, ilk_mesafe=None):
    """Kaydır ve ekranın gerçekten başka videoya geçtiğini doğrula.
    Aynı video kalırsa daha uzun mesafeyle tekrar dener; yorum paneli/profil gibi
    zararsız ekranda akışa dönmeyi dener; uyarı/giriş görürse durdurur.
    Dönüş: (durum, ilerledi, paketler, metinler, mesafe).
    """
    ilk = ilk_mesafe or mesafe()
    merdiven = {"short": ["medium", "long", "long"],
                "medium": ["medium", "long", "long"],
                "long": ["long", "long", "long"]}
    denemeler = [ilk] + merdiven.get(ilk, ["long", "long"])
    paketler, metinler, kullanilan = set(), [], ilk
    for i, m in enumerate(denemeler):
        kullanilan = m
        cagir("POST", "/swipe", direction="up", distance=m)
        time.sleep(random.uniform(0.9, 1.6) if i < 2 else random.uniform(1.0, 1.8))
        paketler, metinler = ekran_oku()
        if PAKET not in paketler:
            cagir("POST", "/press_key", key="wake"); time.sleep(1.2)
            paketler, metinler = ekran_oku()
            if PAKET not in paketler:
                return "paket", False, paketler, metinler, kullanilan
        d = durum(metinler)
        if d == "uyari":
            return d, False, paketler, metinler, kullanilan
        if d == "feed":
            if video_imzasi(metinler) != onceki_imza:
                return d, True, paketler, metinler, kullanilan
            continue
        # Feed değil ama zararsız olabilir: akışa dönmeyi dene.
        d, paketler, metinler = akis_kurtar()
        if d in ("uyari", "paket"):
            return d, False, paketler, metinler, kullanilan
        if d == "feed" and video_imzasi(metinler) != onceki_imza:
            return d, True, paketler, metinler, kullanilan
    return "ilerlemedi", False, paketler, metinler, kullanilan

def bekleme():
    r = random.random()
    if r < 0.08: return random.uniform(2, 5)
    if r < 0.68: return random.uniform(6, 18)
    if r < 0.93: return random.uniform(18, 38)
    return random.uniform(38, 65)

def mesafe():
    r = random.random()
    return "short" if r < 0.25 else ("medium" if r < 0.55 else "long")

YORUMLAR = (
    (("kali", "cybersecurity", "hacking"), "Good breakdown, learned something new."),
    (("ubuntu", "debian", "fedora", "arch", "distro"), "Nice, Linux makes this so much easier."),
    (("docker", "devops", "cloud"), "This really simplifies the setup, thanks."),
    (("python", "coding", "programming", "git"), "Clean explanation, this helps a lot."),
    (("server", "homelab", "ssh", "network", "raspberry"), "Great tip, thanks for sharing."),
    (("terminal", "bash", "shell", "command", "linux"), "Useful tip, thanks for sharing."),
)

def kelime_var(metin, anahtarlar):
    """Anahtar kelimeyi kelime başından arar: 'arch' -> 'search' eşleşmez."""
    return any(re.search(r"(?<![a-z0-9])" + re.escape(k), metin) for k in anahtarlar)

def yorum_metni(aciklama):
    alt = aciklama.translate(TR).lower()
    for anahtarlar, metin in YORUMLAR:
        if kelime_var(alt, anahtarlar):
            return metin
    return "Great video, thanks for sharing."

def dugumler():
    d = cagir("GET", "/screen"); d = d.get("data") or d
    return list(gez(d.get("tree") or []))

def etiket(x):
    return temiz(x.get("text") or x.get("contentDescription") or "")

def bul(dugum_liste, icerir, haric=()):
    es = [x for x in dugum_liste
          if x.get("packageName") not in (None, "gesture", "com.android.systemui")
          and any(k in etiket(x).lower() for k in icerir)
          and not any(h in etiket(x).lower() for h in haric)]
    tik = [x for x in es if x.get("clickable")]
    return tik or es

def gorunur(x):
    # Akista sonraki videolar da yuklu olur; yalniz ekrandaki (2560x1600) dugum gecerli
    b = x.get("bounds") or {}
    if b:
        cx, cy = (b.get("left", 0) + b.get("right", 0)) // 2, (b.get("top", 0) + b.get("bottom", 0)) // 2
    else:
        try:
            l, tp, r, bt = map(int, str(x.get("nodeId", "")).split("_")[-4:])
            cx, cy = (l + r) // 2, (tp + bt) // 2
        except ValueError:
            return True
    return 0 <= cx <= 2560 and 0 <= cy <= 1600

def merkez(x):
    b = x.get("bounds") or {}
    if b:
        return (b.get("left", 0) + b.get("right", 0)) // 2, (b.get("top", 0) + b.get("bottom", 0)) // 2
    try:
        l, tp, r, bt = map(int, str(x.get("nodeId", "")).split("_")[-4:])
    except ValueError:
        return None
    return (l + r) // 2, (tp + bt) // 2

def dokun_xy(x):
    m = merkez(x)
    if m is None:
        return dokun_dugum(x)
    cx, cy = m
    r = cagir("POST", "/tap", x=cx, y=cy)
    d = r.get("data") or r
    return bool(d.get("success")) if isinstance(d, dict) else False

def dokun_dugum(x):
    """Dokunma başarılıysa True. Köprü hatası ({"error": ...}, HTTP 400/500)
    veya boş yanıt başarı sayılmaz: yoksa beğenilmeyen video "begendi" yazılırdı."""
    r = cagir("POST", "/tap", nodeId=x.get("nodeId"))
    d = r.get("data") or r
    return isinstance(d, dict) and d.get("success") is True

def begen(dugum_liste):
    es = [x for x in bul(dugum_liste, ("like video",), ("unlike",))
          if not x.get("checked") and gorunur(x)]
    if len(es) != 1:
        return False
    return dokun_dugum(es[0])

GONDER = ("post", "post comment", "send", "send comment", "send reply")

def gonder_dugmesi(ds):
    """Gönder düğmesini tam etiketle seçer: yorum metninde geçen 'post' kelimesi
    (ör. 'nice post') veya 'Posts' sekmesi gönder düğmesi sanılmaz."""
    return [x for x in ds
            if x.get("packageName") not in (None, "gesture", "com.android.systemui")
            and etiket(x).lower() in GONDER]

def yorum_yap(metin):
    # Yorum dugmesi tek degilse dokunma
    es = [x for x in bul(dugumler(), ("comment",), ("community",)) if gorunur(x)]
    if len(es) != 1:
        return False
    if not dokun_dugum(es[0]):
        return False
    time.sleep(random.uniform(1.5, 2.5))
    ds = dugumler()
    if any(u in " | ".join(etiket(x) for x in ds).lower() for u in UYARI):
        cagir("POST", "/press_key", key="back"); return False
    # Giris kutusu tiklanabilir degil: koordinatla dokunulur (canli dogrulandi)
    giris = [x for x in ds if x.get("editable") and gorunur(x)] or \
            [x for x in bul(ds, ("add comment", "add a comment", "say something")) if gorunur(x)]
    if len(giris) != 1:
        cagir("POST", "/press_key", key="back"); return False
    if not dokun_xy(giris[0]):
        cagir("POST", "/press_key", key="back"); return False
    time.sleep(random.uniform(1.0, 1.6))
    # Odak gec oturabilir: yazma basarisizsa bir kez daha dene
    r = cagir("POST", "/type", text=metin)
    d = r.get("data") or r
    if not (isinstance(d, dict) and d.get("success")):
        time.sleep(1.2)
        r = cagir("POST", "/type", text=metin)
        d = r.get("data") or r
        if not (isinstance(d, dict) and d.get("success")):
            cagir("POST", "/press_key", key="back"); time.sleep(0.8)
            cagir("POST", "/press_key", key="back"); return False
    time.sleep(random.uniform(0.8, 1.5))
    # Gonder: once tam etiket, yoksa yazma cubugunun sag ucundaki dugum (canli: kirmizi ok)
    gonder = [x for x in bul(dugumler(), ("post comment", "post", "send", "send comment", "send reply"))
              if etiket(x).lower() in ("post comment", "post", "send", "send comment", "send reply")
              and gorunur(x)]
    if len(gonder) != 1:
        adaylar = []
        for x in dugumler():
            if not x.get("clickable") or not gorunur(x):
                continue
            if etiket(x).lower() in ("mention someone", "stickers", "close"):
                continue
            cx, cy = merkez(x)
            if cx > 2200 and 700 <= cy <= 1000:
                adaylar.append(x)
        gonder = adaylar
    if len(gonder) != 1:
        cagir("POST", "/press_key", key="back"); time.sleep(0.8)
        cagir("POST", "/press_key", key="back"); return False
    # Gonderim bir kez: TikTok listeyi gec gunceller, dogrulanamadi diye tekrar basilmaz
    if not dokun_xy(gonder[0]):
        return False
    time.sleep(random.uniform(1.5, 2.5))
    cagir("POST", "/press_key", key="back"); time.sleep(0.8)
    return True

def main():
    a = sys.argv[1:]
    dakika = float(a[a.index("--dakika") + 1]) if "--dakika" in a else 10.0
    gunluk = a[a.index("--gunluk") + 1] if "--gunluk" in a else None
    # Pasif varsayılan (Nadia yöntemi): oran ancak bayrak açıkça verilirse >0.
    begeni_oran = float(a[a.index("--begeni-oran") + 1]) if "--begeni-oran" in a else 0.0
    yorum_oran = float(a[a.index("--yorum-oran") + 1]) if "--yorum-oran" in a else 0.0
    yorum_max = int(a[a.index("--yorum-max") + 1]) if "--yorum-max" in a else 2
    bitis = time.time() + dakika * 60
    paketler, metinler = ekran_oku()
    if PAKET not in paketler:
        cagir("POST", "/open_app", package=PAKET); time.sleep(4)
        paketler, metinler = ekran_oku()
    if PAKET not in paketler:
        sys.exit(f"TikTok ön planda değil: {sorted(paketler)}")
    d = durum(metinler)
    if d == "uyari":
        sys.exit("TikTok akışta değil (uyarı veya farklı ekran): " + " | ".join(metinler)[:200])
    if d != "feed":
        d, paketler, metinler = akis_kurtar()
        if d != "feed":
            sys.exit("TikTok akışta değil (uyarı veya farklı ekran): " + " | ".join(metinler)[:200])
    kayitlar, sayi, adaylar = [], 0, []
    yorum_sayi, yorum_hesaplar = 0, set()
    while time.time() < bitis:
        paketler, metinler = ekran_oku()
        if PAKET not in paketler:
            # Ekran uyumuş veya TikTok arka planda kalmış olabilir: uyandır/aç.
            paketler, metinler = _tiktok_uyandir()
        if PAKET not in paketler:
            print(f"Durdu: ön plan değişti {sorted(paketler)}"); break
        d = durum(metinler)
        if d != "feed":
            if d == "uyari":
                print("Durdu: akış dışı/uyarı ekranı: " + " | ".join(metinler)[:200]); break
            d, paketler, metinler = akis_kurtar()
            if d == "uyari":
                print("Durdu: akış dışı/uyarı ekranı: " + " | ".join(metinler)[:200]); break
            if d != "feed":
                print("Durdu: akışa dönülemedi: " + " | ".join(metinler)[:200]); break
        kullanici = next((m for m in metinler if m.startswith("@")), "")
        hesap = next((m[:-len(" profile")].strip() for m in metinler if m.endswith(" profile")), "")
        begeni = next((m for m in metinler if m.startswith("Like video ")), "")
        aciklama = max((m for m in metinler if len(m) > 25), key=len, default="")
        alt = aciklama.translate(TR).lower()
        aday = kelime_var(alt, ILGI)
        sure = bekleme(); sayi += 1
        begendi, yorum = False, ""
        if aday:
            ds = dugumler()
            if random.random() < begeni_oran:
                begendi = begen(ds); time.sleep(random.uniform(0.6, 1.4))
            kim = hesap or kullanici
            if (random.random() < yorum_oran and yorum_sayi < yorum_max
                    and kim and kim not in yorum_hesaplar):
                yorum_aday = yorum_metni(aciklama)
                if yorum_yap(yorum_aday):
                    yorum, yorum_sayi = yorum_aday, yorum_sayi + 1
                    yorum_hesaplar.add(kim)
                time.sleep(random.uniform(0.6, 1.4))
        kayit = {"video": sayi, "hesap": hesap or kullanici, "aciklama": aciklama[:200],
                 "begeni": begeni.replace("Like video ", "").replace(" likes", "").replace(" like", ""),
                 "aday": aday, "begendi": begendi, "yorum": yorum,
                 "bekleme_sn": round(sure, 1), "tarih": time.strftime("%Y-%m-%d"),
                 "saat": time.strftime("%H:%M:%S")}
        kayitlar.append(kayit)
        if aday: adaylar.append(kayit)
        print(json.dumps(kayit, ensure_ascii=False), flush=True)
        time.sleep(sure)
        if random.random() < 0.07: time.sleep(random.uniform(5, 15))
        # Kaydırmadan hemen önce ekranı doğrula: uyarı/live açılmışsa dokunma;
        # zararsız ekranda (yorum paneli, profil) önce akışa dönmeyi dene.
        paketler, son = ekran_oku()
        d_son = durum(son)
        if PAKET not in paketler or d_son != "feed":
            d_son, paketler, son = akis_kurtar()
            if d_son == "uyari":
                print("Durdu: akış dışı/uyarı ekranı: " + " | ".join(son)[:200]); break
            if d_son != "feed":
                print("Durdu: kaydırma öncesi ekran akış değil: " + " | ".join(son)[:200]); break
        # Kaydırmanın gerçekten ilerlediğini doğrula; aynı videoda kalırsa daha
        # uzun mesafeyle tekrar dene (18.12: kısa kaydırma aynı videoda kaldı).
        d_son, ilerledi, paketler, son, _ = kaydir_ve_dogrula(video_imzasi(son), mesafe())
        if d_son == "uyari":
            print("Durdu: akış dışı/uyarı ekranı: " + " | ".join(son)[:200]); break
        if d_son == "paket":
            print(f"Durdu: ön plan değişti {sorted(paketler)}"); break
        if not ilerledi:
            print("Durdu: kaydırma ilerlemedi: " + " | ".join(son)[:200]); break
    if gunluk:
        pathlib.Path(gunluk).parent.mkdir(parents=True, exist_ok=True)
        with open(gunluk, "a", encoding="utf-8") as f:
            for k in kayitlar: f.write(json.dumps(k, ensure_ascii=False) + "\n")
        if adaylar:
            kok = pathlib.Path(gunluk).parent
            with open(kok / "tiktok-adaylar.jsonl", "a", encoding="utf-8") as f:
                for k in adaylar: f.write(json.dumps(k, ensure_ascii=False) + "\n")
            gun = time.strftime("%Y-%m-%d")
            hepsi, gorulen = [], set()
            for satir in (kok / "tiktok-adaylar.jsonl").read_text(encoding="utf-8").splitlines():
                try: k = json.loads(satir)
                except ValueError: continue
                if k.get("tarih") != gun: continue
                anahtar = (k.get("hesap"), k.get("aciklama"))
                if anahtar in gorulen: continue
                gorulen.add(anahtar); hepsi.append(k)
            aday_dosya = kok / f"tiktok-adaylar-{gun}.md"
            satirlar = ["# TikTok beğeni/yorum adayları — " + gun, ""]
            for i, k in enumerate(hepsi, 1):
                satirlar.append(f"{i}. [ ] **{k.get('hesap') or '?'}** ({k.get('begeni','')} beğeni) — {k.get('aciklama')}")
            aday_dosya.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    print(json.dumps({"ozet": f"{sayi} video izlendi", "dakika": dakika,
                      "aday": len(adaylar),
                      "begendi": sum(1 for k in kayitlar if k.get("begendi")),
                      "yorum": yorum_sayi}, ensure_ascii=False))

if __name__ == "__main__":
    main()
