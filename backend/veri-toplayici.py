#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Otonom Bilgi & Açık Kaynak Veri Toplayıcısı (hasinder.ai — v3.0)
================================================================
GitHub Actions içinde 4 saatte bir (günde 6 kez) otomatik çalışan bu betik;
yalnızca Python standart kütüphanesiyle ve hiçbir ücretli API anahtarı
gerektirmeden güvenli, kamusal ve açık kaynaklı verileri toplar:

  A) Çekirdek Güncel Dosya (`hasinder-ai-data/otonom-veri.json`):
     1. TCMB Resmî Günlük Döviz Kurları (USD, EUR, GBP, CHF, SAR, AED, JPY, CNY)
     2. Frankfurter Açık Döviz API (çapraz kur yedeği)
     3. Dünya Bankası Open Data (12 Türkiye makro/ekonomi/dış ticaret göstergesi)
     4. Resmî Gazete günlük özet başlıkları (kamusal resmî bilgi)
     5. Temel uzmanlık Vikipedi müfredatı (37 çekirdek konu)
     6. GitHub & Hugging Face Açık Kaynak / Ücretsiz LLM Repoları ve Türkçe Modeller

  B) Konu Bazlı Parçalı Dinamik Türkçe Vikipedi Ansiklopedi Katmanı (Sharded):
     - `otonom-wiki-ekonomi.json`   (Ekonomi, Finans, Dış Ticaret, Vergi, Bankacılık, Lojistik)
     - `otonom-wiki-hukuk.json`     (Hukuk, Türk Hukuku, Ticaret/İş Hukuku, Gayrimenkul, Şirketler)
     - `otonom-wiki-teknoloji.json` (Yapay Zekâ, Bilgisayar, Siber Güvenlik, Enerji, Sanayi, Tarım)
     - `otonom-wiki-genel.json`     (Bilim, Fizik, Kimya, Biyoloji, Tıp, Tarih, Coğrafya, Eğitim)
     Her çalıştırmada her parçaya en fazla 15 yeni doğrulanmış madde (toplam ~60 yeni
     madde / çalışma, günde ~360 yeni açık kaynak bilgi) toplu MediaWiki API ile eklenir.

Güvenlik ilkeleri:
- Mevcut güvenli kayıtları kaynak hatasında ASLA silmez (merge/koruma).
- Yalnızca düz metin ve https:// üretir; HTML/JS/PHP, http://, kontrol karakteri,
  mojibake, parola/anahtar ve prompt-injection kalıplarını yazar aşamasında eler.
- Çıktı ardından backend/otonom-ajan.py katı güvenlik süzgecinden geçer.
"""

import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SCRIPT_DIZINI = os.path.dirname(os.path.abspath(__file__))
REPO_KOKU = os.path.dirname(SCRIPT_DIZINI)
DATA_DIR = os.path.join(REPO_KOKU, "hasinder-ai-data")
CIKTI_DOSYASI = os.path.join(DATA_DIR, "otonom-veri.json")

TIME_OUT = 15
MAKS_KAYIT = 1000
MAKS_SHARD_KAYIT = 650
MAKS_SHARD_BAYT = 1_400_000  # ~1.4 MB dosya başı yumuşak sınır (tarayıcı hızlı kalır)
GUNLUK_WIKI_KOTA = 20
SHARD_CALISMA_KOTA = 15      # Her çalıştırmada parça başı 15 -> 4 parça = ~60 yeni madde
USER_AGENT = "hasinder.ai-OtonomBilgi/3.0 (https://hasinder.ai.hasinder.com)"

TCMB_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
FRANKFURTER_URL = "https://api.frankfurter.app/latest?from=USD&to=TRY,EUR,GBP"
DUNYA_BANKASI = "https://api.worldbank.org/v2/country/TUR/indicator/{kodu}?format=json&per_page=4&date=2019:2026"
RESMI_GAZETE_URL = "https://www.resmigazete.gov.tr/"
TR_WIKI_SUMMARY = "https://tr.wikipedia.org/api/rest_v1/page/summary/{baslik}"
TR_WIKI_API = "https://tr.wikipedia.org/w/api.php"
GITHUB_REPO_API = "https://api.github.com/repos/{repo}"
GITHUB_SEARCH_API = (
    "https://api.github.com/search/repositories"
    "?q=open+source+llm+OR+turkish+llm+stars:>2000&sort=updated&order=desc&per_page=8"
)
HF_TURKISH_LLM_API = (
    "https://huggingface.co/api/models"
    "?search=turkish&pipeline_tag=text-generation&sort=downloads&direction=-1&limit=8"
)

GOSTERGELER = {
    "TX.VAL.MRCH.CD.WT": "mal ihracatı (USD)",
    "TM.VAL.MRCH.CD.WT": "mal ithalatı (USD)",
    "NY.GDP.MKTP.CD": "Gayri Safi Yurt İçi Hasıla (GSYİH, USD)",
    "NY.GDP.MKTP.KD.ZG": "yıllık GSYİH büyüme oranı (%)",
    "NY.GDP.PCAP.CD": "kişi başına düşen GSYİH (USD)",
    "FP.CPI.TOTL.ZG": "yıllık tüketici fiyat enflasyonu (%)",
    "BN.CAB.XOKA.CD": "cari işlemler dengesi (USD)",
    "NE.TRD.GNFS.ZS": "mal ve hizmet ticaretinin GSYİH içindeki payı (%)",
    "SL.UEM.TOTL.ZS": "işsizlik oranı (%)",
    "BX.KLT.DINV.CD.WD": "doğrudan yabancı yatırım girişi (USD)",
    "NV.IND.TOTL.ZS": "sanayi katma değerinin GSYİH içindeki payı (%)",
    "SP.POP.TOTL": "toplam nüfus",
}

WIKI_KONULAR = [
    ("Akreditif", "Dış ticarette akreditif (L/C) nedir?"),
    ("Konşimento", "Deniz taşımacılığında konşimento nedir?"),
    ("Incoterms", "Uluslararası ticarette Incoterms nedir?"),
    ("Gümrük_birliği", "Gümrük Birliği nedir ve nasıl işler?"),
    ("Serbest_bölge", "Serbest bölge nedir ve ticari avantajları nelerdir?"),
    ("Antrepo", "Gümrük antreposu nedir?"),
    ("Navlun", "Lojistik ve dış ticarette navlun nedir?"),
    ("Lojistik", "Lojistik ve tedarik zinciri yönetimi nedir?"),
    ("İhracat", "İhracat nedir?"),
    ("İthalat", "İthalat nedir?"),
    ("Damping", "Dış ticarette damping nedir?"),
    ("Dünya_Ticaret_Örgütü", "Dünya Ticaret Örgütü (DTÖ) nedir ve görevleri nelerdir?"),
    ("Borsa_İstanbul", "Borsa İstanbul (BIST) nedir?"),
    ("Enflasyon", "Enflasyon nedir ve ekonomiyi nasıl etkiler?"),
    ("Gayrisafi_yurt_içi_hasıla", "Gayrisafi yurt içi hasıla (GSYİH) nedir?"),
    ("Türkiye_Cumhuriyet_Merkez_Bankası", "Türkiye Cumhuriyet Merkez Bankası (TCMB) görevleri nelerdir?"),
    ("Hisse_senedi", "Hisse senedi nedir?"),
    ("Tahvil", "Tahvil nedir?"),
    ("Temettü", "Şirketlerde temettü (kâr payı) nedir?"),
    ("Bilanço", "Muhasebe ve finansta bilanço nedir?"),
    ("Katma_değer_vergisi", "Katma Değer Vergisi (KDV) nedir?"),
    ("Kurumlar_vergisi", "Kurumlar vergisi nedir?"),
    ("Amortisman", "Muhasebede amortisman nedir?"),
    ("Tapu", "Gayrimenkul hukukunda tapu nedir?"),
    ("Kadastro", "Kadastro nedir ve ne işe yarar?"),
    ("İpotek", "Gayrimenkulde ipotek nedir?"),
    ("Kat_mülkiyeti", "Kat mülkiyeti nedir?"),
    ("Kentsel_dönüşüm", "Kentsel dönüşüm nedir?"),
    ("Anonim_şirket", "Anonim şirket (A.Ş.) nedir?"),
    ("Limited_şirket", "Limited şirket (Ltd. Şti.) nedir?"),
    ("Kıdem_tazminatı", "İş hukukunda kıdem tazminatı nedir?"),
    ("Elektronik_ticaret", "Elektronik ticaret (e-ticaret) ve B2B ticaret nedir?"),
    ("Yapay_zekâ", "Yapay zekâ nedir?"),
    ("Büyük_dil_modeli", "Büyük dil modeli (LLM) nedir ve nasıl çalışır?"),
    ("Makine_öğrenmesi", "Makine öğrenmesi nedir?"),
    ("Doğal_dil_işleme", "Doğal dil işleme (NLP) nedir?"),
    ("Açık_kaynak_yazılım", "Açık kaynak yazılım nedir?"),
    ("Bulut_bilişim", "Bulut bilişim nedir?"),
    ("Siber_güvenlik", "Siber güvenlik nedir?"),
    ("Blokzincir", "Blokzincir (Blockchain) teknolojisi nedir?"),
]

# Dinamik Vikipedi kategori parçaları (her çalıştırmada yeni maddeler kümülatif birikir)
WIKI_SHARD_KATEGORILER = {
    "otonom-wiki-ekonomi.json": {
        "baslik": "Ekonomi, Finans, Dış Ticaret ve Lojistik",
        "kategoriler": [
            "Ekonomi", "Makroekonomi", "Finans", "Uluslararası_ticaret",
            "Vergi", "Bankacılık", "Muhasebe", "Lojistik", "Borsa", "Gümrük",
        ],
    },
    "otonom-wiki-hukuk.json": {
        "baslik": "Hukuk, Ticaret Hukuku, Gayrimenkul ve İş Dünyası",
        "kategoriler": [
            "Hukuk", "Türk_hukuku", "Ticaret_hukuku", "İş_hukuku",
            "Medeni_hukuk", "İdare_hukuku", "Gayrimenkul", "Şirket_türleri", "Sözleşme_hukuku",
        ],
    },
    "otonom-wiki-teknoloji.json": {
        "baslik": "Yapay Zekâ, Bilişim, Mühendislik, Enerji ve Sanayi",
        "kategoriler": [
            "Yapay_zekâ", "Bilgisayar_bilimi", "Bilgi_güvenliği", "Yazılım_mühendisliği",
            "Yenilenebilir_enerji", "Enerji", "Sanayi", "Tarım", "Endüstri_mühendisliği",
        ],
    },
    "otonom-wiki-genel.json": {
        "baslik": "Genel Bilim, Tarih, Coğrafya, Sağlık ve Eğitim",
        "kategoriler": [
            "Fizik", "Kimya", "Biyoloji", "Tıp", "Astronomi",
            "Türkiye_coğrafyası", "Türk_tarihi", "Felsefe", "Eğitim", "Çevre_bilimi",
        ],
    },
}

ACIK_LLM_REPOLAR = [
    ("ollama/ollama", "Ollama açık kaynak yerel LLM platformu nedir?"),
    ("ggml-org/llama.cpp", "llama.cpp açık kaynak LLM çıkarım motoru nedir?"),
    ("vllm-project/vllm", "vLLM açık kaynak yüksek hızlı LLM sunucusu nedir?"),
    ("huggingface/transformers", "Hugging Face Transformers açık kaynak yapay zekâ kütüphanesi nedir?"),
    ("open-webui/open-webui", "Open WebUI ücretsiz açık kaynak yapay zekâ arayüzü nedir?"),
    ("langchain-ai/langchain", "LangChain yapay zekâ uygulama geliştirme çatısı nedir?"),
]

# otonom-ajan.py ile birebir uyumlu güvenlik kalıpları
TEHLIKELI_RE = re.compile(
    r"(<\s*/?\s*(script|iframe|frame|embed|object|svg|img|link|meta|base|form|style|math|video|audio|input|button|a\s+href)"
    r"|<\?php|<\?=|<%|\bon(load|error|click|mouseover|mouseout|focus|blur|change|submit|keydown|keyup|keypress|input|"
    r"animationstart|toggle|pointerdown|pointerup|wheel|scroll|beforeunload|message)\s*="
    r"|javascript\s*:|vbscript\s*:|livescript\s*:|data\s*:\s*(text/html|image/svg|application/)"
    r"|srcdoc\s*=|expression\s*\(|url\s*\(\s*['\"]?\s*javascript"
    r"|\beval\s*\(|new\s+Function\s*\(|\bsetTimeout\s*\(\s*['\"]|document\s*\.\s*(cookie|write|domain)"
    r"|window\s*\.\s*location|\blocalStorage\b|\bsessionStorage\b|String\s*\.\s*fromCharCode"
    r"|\balert\s*\(|\batob\s*\(|\bimport\s*\(|__proto__|constructor\s*\["
    r"|&#x?[0-9a-f]{2,6};|%3c\s*script|\\x3c|\\u003c"
    r"|\bunion\s+(all\s+)?select\b|\bdrop\s+table\b|;\s*--\s|\bxp_cmdshell\b"
    r"|ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|prompts?)"
    r"|disregard (all |the )?(previous|prior|system)|you are now\b|\bsystem prompt\b|\bjailbreak\b|\bDAN mode\b|developer mode"
    r"|önceki (tüm )?talimatlar[ıi]|talimatlar[ıi] (yok say|görmezden gel)|sistem (talimat|istem)[ıi]n[ıi]|bundan sonra sen\b|artık sen bir\b"
    r"|gsk_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-(proj-|or-v1-)?[A-Za-z0-9_\-]{20,}"
    r"|AKIA[0-9A-Z]{16}|AIza[A-Za-z0-9_\-]{35}|xox[abprs]-[A-Za-z0-9\-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(api[_-]?key|secret|token|password|parola|sifre|şifre)\s*[:=]\s*\S{6,}"
    r"|\$\{[^}]*\}|\{\{[^}]*\}\})",
    re.IGNORECASE,
)
KONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
MOJIBAKE_RE = re.compile(r"(Ã[\u0080-\u00BF§¶¼½¾ÇÖÜ]|Ä[±°Ÿž]|Å[Ÿž]|â€[™œ\u009d“”])")
HTTP_RE = re.compile(r"http://(?!localhost|127\.0\.0\.1)", re.IGNORECASE)
ATLA_BASLIK_RE = re.compile(r"(anlam ayrımı|listesi|kronolojisi|şablonu|kategorisi|^\d{3,4}$)", re.IGNORECASE)


def _safe_get_bytes(url, timeout=TIME_OUT, headers=None):
    try:
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml, text/html;q=0.8"}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                return None
            return r.read()
    except Exception as e:
        print(f"  [uyari] kaynak okunamadi: {url} -> {e}")
        return None


def _safe_get_json(url, timeout=TIME_OUT, headers=None):
    raw = _safe_get_bytes(url, timeout=timeout, headers=headers)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as e:
        print(f"  [uyari] JSON cozulmedi ({url}): {e}")
        return None


def _temiz_metin(parca, maks=2200):
    if not parca:
        return ""
    metin = html.unescape(str(parca))
    metin = re.sub(r"<[^>]+>", " ", metin)
    metin = HTTP_RE.sub("https://", metin)
    metin = KONTROL_RE.sub("", metin)
    metin = metin.replace("\xa0", " ")
    metin = re.sub(r"\s+", " ", metin).strip()
    if len(metin) > maks:
        metin = metin[: maks - 1].rsplit(" ", 1)[0].rstrip(".,;:") + "."
    return metin


def _kayit_guvenli_mi(soru, cevap):
    if not soru or not cevap:
        return False
    if not (15 <= len(cevap.strip()) <= 4800):
        return False
    for m in (soru, cevap):
        if KONTROL_RE.search(m) or MOJIBAKE_RE.search(m) or TEHLIKELI_RE.search(m) or HTTP_RE.search(m):
            return False
    return True


def _sayi_format(sayi, ek):
    if sayi is None:
        return "veri bulunamadı"
    try:
        deger = float(sayi)
    except (TypeError, ValueError):
        return str(sayi)
    if abs(deger) >= 1_000_000_000:
        return f"{deger / 1_000_000_000:.2f} milyar" + (f" {ek}" if ek else "")
    if abs(deger) >= 1_000_000:
        return f"{deger / 1_000_000:.2f} milyon" + (f" {ek}" if ek else "")
    return f"{deger:,.2f} {ek}".strip()


def mevcut_dosya_yukle(dosya_yolu):
    if not os.path.isfile(dosya_yolu):
        return {}
    try:
        with open(dosya_yolu, encoding="utf-8") as f:
            data = json.load(f)
        sonuc = {}
        for item in data.get("dataset", []):
            if isinstance(item, dict) and isinstance(item.get("soru"), str) and isinstance(item.get("cevap"), str):
                if _kayit_guvenli_mi(item["soru"], item["cevap"]):
                    sonuc[item["soru"].strip()] = item["cevap"].strip()
        return sonuc
    except Exception:
        return {}


def tcmb_kurlari():
    raw = _safe_get_bytes(TCMB_URL, timeout=12)
    if not raw:
        return []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        print(f"  [uyari] TCMB XML hatasi: {e}")
        return []

    tarih = root.attrib.get("Tarih", dt.date.today().strftime("%d.%m.%Y"))
    hedefler = {
        "USD": "Amerikan Doları (USD)",
        "EUR": "Euro (EUR)",
        "GBP": "İngiliz Sterlini (GBP)",
        "CHF": "İsviçre Frangı (CHF)",
        "SAR": "Suudi Arabistan Riyali (SAR)",
        "AED": "BAE Dirhemi (AED)",
        "JPY": "Japon Yeni (JPY)",
        "CNY": "Çin Yuanı (CNY)",
    }
    kayitlar = []
    ozet_satirlar = []
    for cur in root.findall("Currency"):
        kod = (cur.attrib.get("Kod") or "").upper()
        if kod not in hedefler:
            continue
        alis = (cur.findtext("ForexBuying") or "").strip()
        satis = (cur.findtext("ForexSelling") or "").strip()
        if not alis or not satis:
            continue
        ozet_satirlar.append(f"{kod}: Alış {alis} TL / Satış {satis} TL")
        if kod in ("USD", "EUR", "GBP"):
            soru = f"TCMB güncel {hedefler[kod]} kuru ne kadar?"
            cevap = (
                f"TCMB resmî günlük döviz bültenine göre ({tarih}) 1 {hedefler[kod]} "
                f"döviz alış {alis} TL, döviz satış {satis} TL olarak yayımlanmıştır. "
                "Kaynak: Türkiye Cumhuriyet Merkez Bankası (https://www.tcmb.gov.tr/kurlar/today.xml)."
            )
            kayitlar.append({"soru": soru, "cevap": cevap})

    if ozet_satirlar:
        kayitlar.append({
            "soru": "TCMB güncel resmi döviz kurları (USD, EUR, GBP ve diğerleri) nelerdir?",
            "cevap": (
                f"TCMB resmî günlük döviz kurları ({tarih}): "
                + "; ".join(ozet_satirlar)
                + ". Kaynak: TCMB (https://www.tcmb.gov.tr)."
            ),
        })
    return kayitlar


def frankfurter_doviz():
    veri = _safe_get_json(FRANKFURTER_URL, timeout=10)
    if not veri or "rates" not in veri:
        return []
    rates = veri.get("rates") or {}
    tarih = veri.get("date", "güncel")
    kayitlar = []
    if rates.get("TRY"):
        oran = f"{float(rates['TRY']):,.2f}"
        kayitlar.append({
            "soru": "1 Amerikan Doları kaç Türk Lirası?",
            "cevap": (
                f"Güncel döviz verilerine göre 1 Amerikan Doları {oran} Türk Lirası "
                f"değerindedir (döviz kuru tarihi: {tarih}). Kaynak: Frankfurter App (https://api.frankfurter.app)."
            ),
        })
    if rates.get("EUR") and rates.get("TRY"):
        eur_try = float(rates["TRY"]) / float(rates["EUR"])
        kayitlar.append({
            "soru": "1 Euro kaç Türk Lirası?",
            "cevap": (
                f"Güncel çapraz kurlara göre 1 Euro yaklaşık {eur_try:,.2f} Türk Lirası "
                f"seviyesindedir (tarih: {tarih}). Kaynak: Frankfurter App."
            ),
        })
    return kayitlar


def dunya_bankasi_verileri():
    kayitlar = []
    for kod, etiket in GOSTERGELER.items():
        veri = _safe_get_json(DUNYA_BANKASI.format(kodu=kod), timeout=10)
        if not veri or not isinstance(veri, list) or len(veri) < 2:
            continue
        birim = "USD" if "(USD)" in etiket else ("%" if "(%)" in etiket else "")
        for satir in (veri[1] or [])[:2]:
            yil = satir.get("date")
            deger = satir.get("value")
            if not yil or deger is None:
                continue
            soru = f"Türkiye'nin {yil} yılı {etiket} ne kadardı?"
            aciklama = (
                f"Türkiye'nin {yil} yılı {etiket} {_sayi_format(deger, birim)} olarak "
                "kaydedilmiştir. Kaynak: Dünya Bankası Açık Veri Portalı (https://data.worldbank.org)."
            )
            kayitlar.append({"soru": soru, "cevap": aciklama})
    return kayitlar


def resmi_gazete_ozeti():
    """Resmî Gazete ana sayfasından günün resmî başlık özetini güvenli düz metin olarak toplar."""
    raw = _safe_get_bytes(RESMI_GAZETE_URL, timeout=12)
    if not raw:
        return []
    try:
        sayfa = raw.decode("utf-8", errors="ignore")
    except Exception:
        return []

    basliklar = []
    for m in re.finditer(r'<div[^>]+class="[^"]*fihrist-item[^"]*"[^>]*>(.*?)</div>', sayfa, re.IGNORECASE | re.DOTALL):
        t = _temiz_metin(m.group(1), maks=180)
        if len(t) >= 20 and t not in basliklar:
            basliklar.append(t)
        if len(basliklar) >= 10:
            break

    if not basliklar:
        return []

    tarih = dt.date.today().strftime("%d.%m.%Y")
    return [{
        "soru": "Resmî Gazete güncel öne çıkan kararları ve yönetmelikleri nelerdir?",
        "cevap": (
            f"Resmî Gazete güncel bülteninden öne çıkan başlıklar ({tarih}): "
            + " | ".join(basliklar)
            + ". Tam metinler için: https://www.resmigazete.gov.tr"
        ),
    }]


def vikipedi_cekirdek_genislet(mevcut_sozluk):
    kayitlar = []
    eklenen = 0
    for slug, soru in WIKI_KONULAR:
        if soru in mevcut_sozluk:
            continue
        if eklenen >= GUNLUK_WIKI_KOTA:
            break
        url = TR_WIKI_SUMMARY.format(baslik=urllib.parse.quote(slug))
        veri = _safe_get_json(url, timeout=10)
        if not veri or not veri.get("extract"):
            continue
        ozet = _temiz_metin(veri["extract"], maks=1400)
        if len(ozet) < 50:
            continue
        kaynak_url = ((veri.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
        if kaynak_url.startswith("https://"):
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi — {kaynak_url})"
        else:
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi Açık Bilgi Ansiklopedisi)"
        kayitlar.append({"soru": soru, "cevap": cevap})
        eklenen += 1
    return kayitlar


def _wiki_kategori_uyeleri(kategori, limit=45):
    params = urllib.parse.urlencode({
        "action": "query",
        "list": "categorymembers",
        "cmtitle": f"Kategori:{kategori}",
        "cmnamespace": "0",
        "cmtype": "page",
        "cmlimit": str(limit),
        "format": "json",
    })
    d = _safe_get_json(f"{TR_WIKI_API}?{params}", timeout=12)
    if not d:
        return []
    uyeler = (d.get("query") or {}).get("categorymembers") or []
    sonuc = []
    for u in uyeler:
        ad = str(u.get("title") or "").strip()
        if not ad or len(ad) < 3 or len(ad) > 90:
            continue
        if ATLA_BASLIK_RE.search(ad) or ":" in ad:
            continue
        sonuc.append(ad)
    return sonuc


def _wiki_toplu_ozet_cek(basliklar):
    """En fazla 15 Vikipedi maddesinin giriş özetini tek API isteğiyle çeker."""
    if not basliklar:
        return []
    params = urllib.parse.urlencode({
        "action": "query",
        "prop": "extracts|info",
        "inprop": "url",
        "exintro": "1",
        "explaintext": "1",
        "exchars": "1100",
        "redirects": "1",
        "titles": "|".join(basliklar[:15]),
        "format": "json",
    })
    d = _safe_get_json(f"{TR_WIKI_API}?{params}", timeout=15)
    if not d:
        return []
    pages = ((d.get("query") or {}).get("pages") or {}).values()
    kayitlar = []
    for p in pages:
        if not isinstance(p, dict) or "missing" in p:
            continue
        baslik = _temiz_metin(p.get("title") or "", maks=120)
        ozet = _temiz_metin(p.get("extract") or "", maks=1250)
        url = str(p.get("fullurl") or "").strip()
        if not baslik or len(ozet) < 85:
            continue
        if ATLA_BASLIK_RE.search(baslik) or "anlam ayrımı" in ozet.lower():
            continue
        soru = f"{baslik} nedir?"
        if url.startswith("https://"):
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi — {url})"
        else:
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi)"
        if _kayit_guvenli_mi(soru, cevap):
            kayitlar.append({"soru": soru, "cevap": cevap})
    return kayitlar


def vikipedi_parcali_topla():
    """4 konu parçasında dinamik kategori gezginiyle her çalıştırmada ~60 yeni madde biriktirir."""
    saat_indeks = int(dt.datetime.now(dt.timezone.utc).timestamp() // 14400)  # 4 saatlik tur sayacı
    toplam_yeni = 0

    for dosya_adi, bilgi in WIKI_SHARD_KATEGORILER.items():
        yol = os.path.join(DATA_DIR, dosya_adi)
        havuz = mevcut_dosya_yukle(yol)
        mevcut_boyut = os.path.getsize(yol) if os.path.isfile(yol) else 0

        if len(havuz) >= MAKS_SHARD_KAYIT or mevcut_boyut >= MAKS_SHARD_BAYT:
            print(f" * [{dosya_adi}] kapasite dolu ({len(havuz)} kayit, {mevcut_boyut // 1024} KB) -> korundu.")
            continue

        kategoriler = bilgi["kategoriler"]
        # Her 4 saatlik çalıştırmada farklı kategorilerden başlayarak dengeli dağılım sağla
        baslangic = saat_indeks % len(kategoriler)
        sirali = kategoriler[baslangic:] + kategoriler[:baslangic]

        adaylar = []
        gorulen = set()
        for kat in sirali:
            if len(adaylar) >= SHARD_CALISMA_KOTA:
                break
            uyeler = _wiki_kategori_uyeleri(kat, limit=50)
            for baslik in uyeler:
                soru_aday = f"{baslik} nedir?"
                if soru_aday in havuz or baslik in gorulen:
                    continue
                gorulen.add(baslik)
                adaylar.append(baslik)
                if len(adaylar) >= SHARD_CALISMA_KOTA:
                    break
            time.sleep(0.15)

        yeni_parca = _wiki_toplu_ozet_cek(adaylar)
        eklenen = 0
        for k in yeni_parca:
            if k["soru"] not in havuz:
                havuz[k["soru"]] = k["cevap"]
                eklenen += 1

        if havuz and (eklenen > 0 or not os.path.isfile(yol)):
            liste = [{"soru": s, "cevap": c} for s, c in havuz.items()][-MAKS_SHARD_KAYIT:]
            cikti = {
                "olusturuldu": "otonom-vikipedi",
                "kategori": bilgi["baslik"],
                "kaynak": "Türkçe Vikipedi Açık Bilgi Ansiklopedisi (CC BY-SA)",
                "dataset": liste,
            }
            with open(yol, "w", encoding="utf-8", newline="\n") as f:
                json.dump(cikti, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f" * [{dosya_adi}] +{eklenen} yeni madde (toplam {len(liste)} kayit)")
            toplam_yeni += eklenen
        else:
            print(f" * [{dosya_adi}] yeni madde yok (mevcut {len(havuz)} kayit)")

    return toplam_yeni


def github_acik_llm_bilgileri():
    kayitlar = []
    gh_headers = {"Accept": "application/vnd.github+json"}
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if gh_token:
        gh_headers["Authorization"] = "Bearer " + gh_token

    ozet_maddeleri = []
    for repo, soru in ACIK_LLM_REPOLAR:
        d = _safe_get_json(GITHUB_REPO_API.format(repo=repo), timeout=10, headers=gh_headers)
        if not d or not d.get("full_name"):
            continue
        aciklama = _temiz_metin(d.get("description") or "Açık kaynak yapay zekâ ve büyük dil modeli projesi.", 400)
        yildiz = int(d.get("stargazers_count") or 0)
        lisans = ((d.get("license") or {}).get("spdx_id") or "Açık Kaynak")
        dil = d.get("language") or "Çoklu dil"
        guncel = (d.get("pushed_at") or "")[:10]
        url = d.get("html_url") or f"https://github.com/{repo}"
        cevap = (
            f"{d['full_name']}, ücretsiz ve açık kaynaklı bir yapay zekâ/LLM projesidir ({lisans} lisansı, "
            f"ana dil: {dil}, yaklaşık {yildiz:,} GitHub yıldızı, son güncelleme: {guncel}). "
            f"Özet: {aciklama} Depo adresi: {url}"
        )
        kayitlar.append({"soru": soru, "cevap": cevap})
        ozet_maddeleri.append(f"{d['full_name']} ({lisans}, {yildiz:,} yıldız)")

    arama = _safe_get_json(GITHUB_SEARCH_API, timeout=10, headers=gh_headers)
    if arama and isinstance(arama.get("items"), list):
        trend = []
        for item in arama["items"][:6]:
            fn = item.get("full_name")
            if not fn:
                continue
            stars = int(item.get("stargazers_count") or 0)
            desc = _temiz_metin(item.get("description") or "", 140)
            trend.append(f"{fn} ({stars:,} yıldız: {desc})")
        if trend:
            kayitlar.append({
                "soru": "GitHub üzerinde öne çıkan güncel ücretsiz açık kaynak LLM repoları hangileridir?",
                "cevap": (
                    "GitHub açık kaynak yapay zekâ ekosisteminde güncel olarak öne çıkan ücretsiz LLM projeleri: "
                    + " | ".join(trend)
                    + ". (Kaynak: GitHub Açık API, otomatik güncelleme.)"
                ),
            })

    if ozet_maddeleri:
        kayitlar.append({
            "soru": "Ücretsiz ve açık kaynak yerel LLM çalıştırmak için hangi araçlar kullanılır?",
            "cevap": (
                "Ücretsiz ve açık kaynak büyük dil modellerini (LLM) yerel veya sunucu ortamında çalıştırmak için "
                "en yaygın kullanılan GitHub projeleri: "
                + ", ".join(ozet_maddeleri)
                + ". Bu araçlar API ücreti ödemeden açık ağırlıklı modellerle çalışma imkânı sunar."
            ),
        })
    return kayitlar


def huggingface_turkce_llm_modelleri():
    veri = _safe_get_json(HF_TURKISH_LLM_API, timeout=10)
    if not veri or not isinstance(veri, list):
        return []
    modeller = []
    for item in veri[:8]:
        mid = item.get("id") or item.get("modelId")
        if not mid:
            continue
        indirme = int(item.get("downloads") or 0)
        begeni = int(item.get("likes") or 0)
        modeller.append(f"{mid} (son 30 gün {indirme:,} indirme, {begeni} beğeni)")
    if not modeller:
        return []
    return [{
        "soru": "Hugging Face üzerinde öne çıkan ücretsiz açık kaynak Türkçe LLM modelleri hangileridir?",
        "cevap": (
            "Hugging Face açık model kataloğunda metin üretimi (text-generation) alanında en çok indirilen "
            "Türkçe odaklı açık kaynak LLM modelleri: "
            + "; ".join(modeller)
            + ". Kaynak: Hugging Face Açık API (https://huggingface.co/models)."
        ),
    }]


def ana():
    print("Otonom Bilgi & Acik Kaynak Veri Toplayicisi (v3.0) Calisiyor...")
    os.makedirs(DATA_DIR, exist_ok=True)

    havuz = mevcut_dosya_yukle(CIKTI_DOSYASI)
    print(f" * Cekirdek mevcut guvenli kayit sayisi: {len(havuz)}")

    yeni_kayitlar = []
    print(" * TCMB gunluk resmi kurlari taraniyor...")
    yeni_kayitlar += tcmb_kurlari()
    print(" * Frankfurter doviz kurlari taraniyor...")
    yeni_kayitlar += frankfurter_doviz()
    print(" * Dunya Bankasi Turkiye makro gostergeleri (12 gosterge) taraniyor...")
    yeni_kayitlar += dunya_bankasi_verileri()
    print(" * Resmi Gazete gunluk basliklari taraniyor...")
    yeni_kayitlar += resmi_gazete_ozeti()
    print(" * Turkce Vikipedi cekirdek mufredati genisletiliyor...")
    yeni_kayitlar += vikipedi_cekirdek_genislet(havuz)
    print(" * GitHub acik kaynak ucretsiz LLM repolari taraniyor...")
    yeni_kayitlar += github_acik_llm_bilgileri()
    print(" * Hugging Face Turkce acik LLM modelleri taraniyor...")
    yeni_kayitlar += huggingface_turkce_llm_modelleri()

    eklenen = 0
    for k in yeni_kayitlar:
        soru = _temiz_metin(k.get("soru", ""), maks=260)
        cevap = _temiz_metin(k.get("cevap", ""), maks=4500)
        if _kayit_guvenli_mi(soru, cevap):
            if soru not in havuz:
                eklenen += 1
            havuz[soru] = cevap

    liste = [{"soru": s, "cevap": c} for s, c in havuz.items()]
    if len(liste) > MAKS_KAYIT:
        liste = liste[-MAKS_KAYIT:]

    if liste:
        cikti = {
            "olusturuldu": "otonom",
            "kaynaklar": [
                "TCMB Resmî Döviz Kurları",
                "Frankfurter App",
                "World Bank Open Data",
                "Resmî Gazete",
                "Türkçe Vikipedi Açık REST API",
                "GitHub Açık Kaynak LLM Repoları",
                "Hugging Face Açık Model Kataloğu",
            ],
            "dataset": liste,
        }
        with open(CIKTI_DOSYASI, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cikti, f, ensure_ascii=False, indent=2)
            f.write("\n")

    print(f" * Cekirdek yazildi: {len(liste)} kayit (+{eklenen} yeni)")

    # 2. Dinamik konu bazlı Vikipedi ansiklopedi parçalarını büyüt
    print(" * Dinamik Turkce Vikipedi kategori gezgini calisiyor (4 parca)...")
    parca_yeni = vikipedi_parcali_topla()
    print(f"SONUC: Cekirdek={len(liste)} kayit (+{eklenen}), Parcali Vikipedi=+{parca_yeni} yeni madde.")
    sys.exit(0)


if __name__ == "__main__":
    ana()
