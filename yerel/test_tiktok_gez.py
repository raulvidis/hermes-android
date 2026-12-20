#!/usr/bin/env python3
"""Çevrimdışı testler: tiktok_gez.py begen / yorum_yap / yorum_metni."""
import unittest
from unittest import mock

import tiktok_gez as tg


def dugum(text=None, desc=None, paket="com.zhiliaoapp.musically", clickable=False,
          checked=None, editable=False, node_id=None, cocuklar=None):
    d = {"packageName": paket, "nodeId": node_id or (text or desc or "n")}
    if text is not None:
        d["text"] = text
    if desc is not None:
        d["contentDescription"] = desc
    if clickable:
        d["clickable"] = True
    if checked is not None:
        d["checked"] = checked
    if editable:
        d["editable"] = True
    if cocuklar:
        d["children"] = cocuklar
    return d


class FakeCagir:
    def __init__(self, ekranlar):
        self.ekranlar = list(ekranlar)
        self.taps = []
        self.diger = []

    def dugumler(self):
        return self.ekranlar.pop(0) if self.ekranlar else []

    def __call__(self, m, yol, **b):
        if yol == "/tap":
            self.taps.append(b.get("nodeId"))
            return {"data": {"success": True}}
        self.diger.append((m, yol, b))
        return {"data": {"success": True}}


class BegenTest(unittest.TestCase):
    def test_tek_like_dugumune_dokunur(self):
        ds = [
            dugum(text="Like video 12 likes", desc="Like video", clickable=True, checked=False, node_id="like1"),
            dugum(text="Comment 3", clickable=True, node_id="cmt"),
        ]
        f = FakeCagir([])
        with mock.patch.object(tg, "cagir", f):
            self.assertTrue(tg.begen(ds))
        self.assertEqual(f.taps, ["like1"])

    def test_isaretli_checked_dugume_dokunmaz(self):
        ds = [dugum(text="Like video", desc="Like video", clickable=True, checked=True, node_id="like1")]
        f = FakeCagir([])
        with mock.patch.object(tg, "cagir", f):
            self.assertFalse(tg.begen(ds))
        self.assertEqual(f.taps, [])

    def test_iki_aday_varsa_dokunmaz(self):
        ds = [
            dugum(text="Like video", desc="Like video", clickable=True, checked=False, node_id="like1"),
            dugum(text="Like video", desc="Like video", clickable=True, checked=False, node_id="like2"),
        ]
        f = FakeCagir([])
        with mock.patch.object(tg, "cagir", f):
            self.assertFalse(tg.begen(ds))
        self.assertEqual(f.taps, [])

    def test_unlike_dugumune_dokunmaz(self):
        ds = [dugum(text="Unlike video", desc="Unlike", clickable=True, checked=False, node_id="u1")]
        f = FakeCagir([])
        with mock.patch.object(tg, "cagir", f):
            self.assertFalse(tg.begen(ds))
        self.assertEqual(f.taps, [])

    def test_hic_like_yoksa_false(self):
        ds = [dugum(text="Comment 3", clickable=True, node_id="cmt")]
        f = FakeCagir([])
        with mock.patch.object(tg, "cagir", f):
            self.assertFalse(tg.begen(ds))
        self.assertEqual(f.taps, [])


class YorumTest(unittest.TestCase):
    def _calistir(self, ekranlar, metin="Clean explanation, this helps a lot."):
        f = FakeCagir(ekranlar)
        with mock.patch.object(tg, "dugumler", f.dugumler), \
                mock.patch.object(tg, "cagir", f), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            sonuc = tg.yorum_yap(metin)
        return sonuc, f

    def test_gonder_dugmesi_yoksa_false_ve_gonderim_yapmaz(self):
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        panel = [
            dugum(text="Add comment...", clickable=True, node_id="giris"),
            dugum(text="", editable=True, clickable=True, node_id="alan"),
        ]
        yazili = [
            dugum(text="", editable=True, clickable=True, node_id="alan"),
            dugum(text="Post video", clickable=True, node_id="postvid"),
        ]
        sonuc, f = self._calistir([acilis, panel, yazili])
        self.assertFalse(sonuc)
        self.assertNotIn("postvid", f.taps)
        self.assertTrue(any(y == "/press_key" for _, y, _ in f.diger))

    def test_tek_gonder_dugmesine_basar_true(self):
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        panel = [
            dugum(text="Add comment...", clickable=True, node_id="giris"),
            dugum(text="", editable=True, clickable=True, node_id="alan"),
        ]
        yazili = [
            dugum(text="", editable=True, clickable=True, node_id="alan"),
            dugum(text="Post comment", clickable=True, node_id="gonder"),
        ]
        sonuc, f = self._calistir([acilis, panel, yazili])
        self.assertTrue(sonuc)
        self.assertEqual(f.taps, ["cmt", "alan", "gonder"])
        self.assertIn(("POST", "/type", {"text": "Clean explanation, this helps a lot."}), f.diger)

    def test_iki_yorum_dugmesi_varsa_dokunmaz(self):
        acilis = [
            dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt1"),
            dugum(text="Comments", desc="Comment", clickable=True, node_id="cmt2"),
        ]
        sonuc, f = self._calistir([acilis])
        self.assertFalse(sonuc)
        self.assertEqual(f.taps, [])

    def test_yorum_panelinde_uyari_cikarsa_durur(self):
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        panel = [dugum(text="Verify your account to comment", clickable=True, node_id="uyari")]
        sonuc, f = self._calistir([acilis, panel])
        self.assertFalse(sonuc)
        self.assertEqual(f.taps, ["cmt"])
        self.assertTrue(any(y == "/press_key" and b.get("key") == "back" for _, y, b in f.diger))

    def test_gonder_diger_videoyu_secmez(self):
        # "Post" kelimesi başka düğümde de geçse ("Posts from creator") yalnız tam
        # etiketli gönder düğmesine basılır, diğerine asla
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        panel = [
            dugum(text="", editable=True, clickable=True, node_id="alan"),
        ]
        yazili = [
            dugum(text="Post comment", clickable=True, node_id="gonder"),
            dugum(text="Posts from creator", clickable=True, node_id="yanlis"),
        ]
        sonuc, f = self._calistir([acilis, panel, yazili])
        self.assertTrue(sonuc)
        self.assertEqual(f.taps, ["cmt", "alan", "gonder"])
        self.assertNotIn("yanlis", f.taps)


class KopruHatasiTest(unittest.TestCase):
    """/tap hata dönerse (HTTP 400/500) dokunma başarılı sayılmamalı."""

    def _hatali(self, m, yol, **b):
        if yol == "/tap":
            return {"error": "Unknown nodeId"}
        return {"data": {"success": True}}

    def test_tap_hatali_donerse_begen_false(self):
        ds = [dugum(text="Like video 12 likes", desc="Like video", clickable=True,
                    checked=False, node_id="like1")]
        with mock.patch.object(tg, "cagir", self._hatali):
            self.assertFalse(tg.begen(ds))

    def test_tap_hatali_donerse_yorum_false_ve_geri_basmaz(self):
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        f = FakeCagir([])
        cagrilar = []

        def cagir(m, yol, **b):
            cagrilar.append((m, yol, b))
            return self._hatali(m, yol, **b)

        with mock.patch.object(tg, "dugumler", lambda: acilis), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            self.assertFalse(tg.yorum_yap("Clean explanation, this helps a lot."))
        # yorum paneli hiç açılmadı: geri tuşuna basıp akıştan çıkmamalı
        self.assertFalse(any(y == "/press_key" for _, y, _ in cagrilar))
        self.assertFalse(any(y == "/type" for _, y, _ in cagrilar))


class GonderDugmesiTest(unittest.TestCase):
    """Gönder düğmesi tam etiketle seçilmeli: yorum satırındaki 'post' sayılmamalı."""

    def _calistir(self, yazili):
        acilis = [dugum(text="Comment", desc="Comment", clickable=True, node_id="cmt")]
        panel = [dugum(text="", editable=True, clickable=True, node_id="alan")]
        f = FakeCagir([acilis, panel, yazili])
        with mock.patch.object(tg, "dugumler", f.dugumler), \
                mock.patch.object(tg, "cagir", f), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            sonuc = tg.yorum_yap("Clean explanation, this helps a lot.")
        return sonuc, f

    def test_yorum_satirinda_post_gecse_de_gonder_dugmesini_secer(self):
        yazili = [
            dugum(text="nice post, thanks", clickable=True, node_id="yorum1"),
            dugum(text="Post", clickable=True, node_id="gonder"),
        ]
        sonuc, f = self._calistir(yazili)
        self.assertTrue(sonuc)
        self.assertEqual(f.taps, ["cmt", "alan", "gonder"])

    def test_iki_gonder_dugmesi_varsa_gondermez(self):
        yazili = [
            dugum(text="Post", clickable=True, node_id="g1"),
            dugum(text="Send", clickable=True, node_id="g2"),
        ]
        sonuc, f = self._calistir(yazili)
        self.assertFalse(sonuc)
        self.assertNotIn("g1", f.taps)
        self.assertNotIn("g2", f.taps)


class AkisTest(unittest.TestCase):
    """Ana döngü: koşu başına en çok yorum_max, hesap başına 1 yorum."""

    DS = [dugum(text="Like video 10 likes", desc="Like video", clickable=True,
                checked=False, node_id="like1"),
          dugum(text="Comment 4", desc="Comment", clickable=True, node_id="cmt")]

    def _kos(self, hesaplar, aciklama="Kali linux terminal tips and tricks for beginners",
             yorum_max=2, begeni_oran="1", yorum_oran="1", oranlari_ver=True):
        konum = {"i": 0}
        saat = {"v": 1000}

        def zaman():
            saat["v"] += 1
            return saat["v"]

        def ekran():
            h = hesaplar[min(konum["i"], len(hesaplar) - 1)]
            # Her kaydırma başka bir video gösterir (imza değişir); aynı hesapta
            # kalınan senaryolarda bile video farkını sıra numarası taşır.
            return ({"com.zhiliaoapp.musically"},
                    ["For You", "@kullanici", "Like video 10 likes", "Comment 4",
                     h + " profile", aciklama + " #" + str(konum["i"])])

        def cagir(m, yol, **b):
            if yol == "/swipe":
                konum["i"] += 1
            return {"success": True}

        yorumlar = []

        def yorum_yap(metin):
            yorumlar.append(metin)
            return True

        ciktilar = []
        begeni_cagrilari = []

        def begen(ds):
            begeni_cagrilari.append(ds)
            return True

        argv = ["tiktok_gez.py", "--dakika", "3", "--yorum-max", str(yorum_max)]
        if oranlari_ver:
            argv += ["--begeni-oran", begeni_oran, "--yorum-oran", yorum_oran]
        with mock.patch.object(tg, "ekran", ekran), \
                mock.patch.object(tg, "dugumler", lambda: self.DS), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg, "yorum_yap", yorum_yap), \
                mock.patch.object(tg, "begen", begen), \
                mock.patch.object(tg.time, "sleep", lambda s: None), \
                mock.patch.object(tg.time, "time", zaman), \
                mock.patch.object(tg.sys, "argv", argv), \
                mock.patch("builtins.print", lambda *a, **k: ciktilar.append(a[0])):
            tg.main()
        import json
        return yorumlar, json.loads(ciktilar[-1]), begeni_cagrilari

    def test_ayni_hesaba_ikinci_yorum_yok(self):
        yorumlar, ozet, _begeni_cagrilari = self._kos(["aynihesap"])
        self.assertEqual(len(yorumlar), 1)
        self.assertEqual(ozet["yorum"], 1)

    def test_kosu_basina_en_cok_yorum_max(self):
        yorumlar, ozet, _begeni_cagrilari = self._kos(["a", "b", "c", "d", "e", "f"], yorum_max=2)
        self.assertEqual(len(yorumlar), 2)
        self.assertEqual(ozet["yorum"], 2)

    def test_yorum_max_sifirsa_hic_yorum_yok(self):
        yorumlar, ozet, _begeni_cagrilari = self._kos(["a", "b", "c"], yorum_max=0)
        self.assertEqual(yorumlar, [])
        self.assertEqual(ozet["yorum"], 0)

    def test_oranlar_verilmezse_varsayilan_pasif_begeni_yorum_yok(self):
        # Nadia yöntemi: --begeni-oran/--yorum-oran yoksa aday videoda bile
        # beğeni çağrılmaz, hazır yorum metni kullanılmaz (oranlar 0).
        yorumlar, ozet, begeni_cagrilari = self._kos(["a", "b"], oranlari_ver=False)
        self.assertEqual(begeni_cagrilari, [])
        self.assertEqual(yorumlar, [])
        self.assertEqual(ozet["begendi"], 0)
        self.assertEqual(ozet["yorum"], 0)
        self.assertGreater(ozet["aday"], 0)  # video yine de aday sayılır; sadece etkileşim yok

    def test_ilgi_disi_videoda_begeni_yok(self):
        yorumlar, ozet, _begeni_cagrilari = self._kos(["a"], aciklama="Funny cat video compilation")
        self.assertEqual(ozet["begendi"], 0)
        self.assertEqual(ozet["aday"], 0)
        self.assertEqual(yorumlar, [])


class YorumMetniTest(unittest.TestCase):
    def test_konuya_gore_secer(self):
        self.assertEqual(tg.yorum_metni("Kali linux terminal tricks"), "Good breakdown, learned something new.")
        self.assertEqual(tg.yorum_metni("Ubuntu desktop tour"), "Nice, Linux makes this so much easier.")
        self.assertEqual(tg.yorum_metni("Docker compose setup"), "This really simplifies the setup, thanks.")
        self.assertEqual(tg.yorum_metni("Python tips"), "Clean explanation, this helps a lot.")
        self.assertEqual(tg.yorum_metni("My homelab tour"), "Great tip, thanks for sharing.")
        self.assertEqual(tg.yorum_metni("Bash tricks"), "Useful tip, thanks for sharing.")
        self.assertEqual(tg.yorum_metni("Funny cat video"), "Great video, thanks for sharing.")

    def test_turkce_karakterler(self):
        self.assertEqual(tg.yorum_metni("Sistem yönetimi ve sunucu İPUÇLARI"), "Great video, thanks for sharing.")
        self.assertEqual(tg.yorum_metni("İşletim sistemi Ubuntu"), "Nice, Linux makes this so much easier.")

    def test_yanlis_tetiklenmemeli(self):
        # "arch" -> "search", "git" -> "digital" gibi ek eşleşmeler konuyu yanlış seçmemeli
        self.assertEqual(tg.yorum_metni("Google search tricks"), "Great video, thanks for sharing.")
        self.assertEqual(tg.yorum_metni("Digital art timelapse"), "Great video, thanks for sharing.")


class AkisKurtarmaTest(unittest.TestCase):
    def test_zararsiz_ekranlar_uyari_degil(self):
        self.assertEqual(tg.durum(["For You", "Like video 2", "Comment 4"]), "feed")
        self.assertEqual(tg.durum(["Comments", "Add comment...", "Like video 2"]), "yorum")
        self.assertEqual(tg.durum(["Edit profile", "Followers", "Following"]), "profil")
        self.assertEqual(tg.durum(["Verify your identity", "For You"]), "uyari")
        self.assertEqual(tg.durum(["Log in to TikTok"]), "uyari")

    def test_yorum_panelinde_once_geri_basarak_akisa_doner(self):
        ekranlar = [
            ({"com.zhiliaoapp.musically"}, ["Comments", "Add comment...", "Like video 2"]),
            ({"com.zhiliaoapp.musically"}, ["For You", "Like video 2", "Comment 4"]),
        ]
        cagrilar = []

        def cagir(m, yol, **b):
            cagrilar.append((m, yol, b))
            return {"data": {"success": True}}

        with mock.patch.object(tg, "ekran", lambda: ekranlar.pop(0)), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            d, _, _ = tg.akis_kurtar()
        self.assertEqual(d, "feed")
        self.assertTrue(any(y == "/press_key" and b.get("key") == "back" for _, y, b in cagrilar))

    def test_profil_sayfasinda_for_you_sekmesine_dokunur(self):
        ekranlar = [
            ({"com.zhiliaoapp.musically"}, ["Edit profile", "Followers", "Following"]),
            ({"com.zhiliaoapp.musically"}, ["For You", "Like video 2", "Comment 4"]),
        ]
        sekme = dugum(text="For You", clickable=True, node_id="1_2_3_4",
                      cocuklar=None)
        sekme["bounds"] = {"left": 200, "top": 100, "right": 400, "bottom": 180}
        cagrilar = []

        def cagir(m, yol, **b):
            cagrilar.append((m, yol, b))
            if yol == "/screen":
                return {"data": {"tree": [sekme]}}
            return {"data": {"success": True}}

        with mock.patch.object(tg, "ekran", lambda: ekranlar.pop(0)), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            d, _, _ = tg.akis_kurtar()
        self.assertEqual(d, "feed")
        self.assertTrue(any(y == "/tap" for _, y, _ in cagrilar))
        self.assertFalse(any(y == "/press_key" for _, y, _ in cagrilar))

    def test_kaydirma_ayni_videoda_kalirsa_daha_uzun_mesafeyle_tekrarlar(self):
        konum = {"swipe": 0, "ekran": 0}
        cagrilar = []

        def ekran():
            # İlk kaydırmadan sonra hâlâ aynı video; ikinci kaydırmadan sonra yeni video.
            v = 1 if konum["swipe"] <= 1 else 2
            return ({"com.zhiliaoapp.musically"},
                    ["For You", "@u", "Like video " + str(v), "Comment 4",
                     "hesap profile", "Linux video " + str(v) + " description long enough"])

        def cagir(m, yol, **b):
            cagrilar.append((m, yol, b))
            if yol == "/swipe":
                konum["swipe"] += 1
            return {"data": {"success": True}}

        with mock.patch.object(tg, "ekran", ekran), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            ilk = tg.video_imzasi(ekran()[1])
            d, ilerledi, _, metinler, _ = tg.kaydir_ve_dogrula(ilk, "short")
        self.assertEqual(d, "feed")
        self.assertTrue(ilerledi)
        self.assertIn("Linux video 2", " | ".join(metinler))
        self.assertEqual([b.get("distance") for _, y, b in cagrilar if y == "/swipe"],
                         ["short", "medium"])

    def test_uyari_ekraninda_kaydirma_durdurur(self):
        cagrilar = []

        def ekran():
            return ({"com.zhiliaoapp.musically"},
                    ["Verify your account", "For You", "Like video 1"])

        def cagir(m, yol, **b):
            cagrilar.append((m, yol, b))
            return {"data": {"success": True}}

        with mock.patch.object(tg, "ekran", ekran), \
                mock.patch.object(tg, "cagir", cagir), \
                mock.patch.object(tg.time, "sleep", lambda s: None):
            d, ilerledi, _, _, _ = tg.kaydir_ve_dogrula(("x",), "short")
        self.assertEqual(d, "uyari")
        self.assertFalse(ilerledi)
        self.assertEqual([y for _, y, _ in cagrilar], ["/swipe"])


if __name__ == "__main__":
    unittest.main()
