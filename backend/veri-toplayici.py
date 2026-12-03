#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Otonom Bilgi & Açık Kaynak LLM Veri Toplayıcısı (hasinder.ai)
=============================================================
GitHub Actions içinde her gün otomatik çalışan bu betik; mevcut sistemi hiç
bozmadan, yalnızca Python standart kütüphanesiyle ve hiçbir API anahtarı
gerektirmeden güvenli, kamusal ve ücretsiz kaynaklardan bilgi toplayıp
hasinder-ai-data/otonom-veri.json dosyasında kümülatif (biriktirerek) tutar:

  1. TCMB Resmî Günlük Döviz Kurları (USD, EUR, GBP, CHF, SAR, AED, JPY, CNY)
  2. Frankfurter Açık Döviz API (yedek/çapraz kur)
  3. Dünya Bankası Open Data (Türkiye makro/dış ticaret göstergeleri — timeout olursa eski veriyi korur)
  4. Türkçe Vikipedi Açık REST API (Gümrük, Dış Ticaret, Finans, Gayrimenkul, Hukuk, Yapay Zekâ müfredatı — her gün yeni konular ekler)
  5. GitHub & Hugging Face Açık Kaynak / Ücretsiz LLM Repoları ve Türkçe Modeller (kendi kendini güncelleyen AI bilgi katmanı)

Güvenlik ilkeleri:
- Mevcut güvenli kayıtları kaynak hatasında ASLA silmez (merge/koruma).
- Yalnızca düz metin ve https:// üretir; HTML/JS/PHP, http://, kontrol karakteri,
  mojibake ve prompt-injection kalıplarını yazar aşamasında eler.
- Çıktı ardından backend/otonom-ajan.py katı güvenlik süzgecinden geçer.
"""

import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SCRIPT_DIZINI = os.path.dirname(os.path.abspath(__file__))
REPO_KOKU = os.path.dirname(SCRIPT_DIZINI)
DATA_DIR = os.path.join(REPO_KOKU, "hasinder-ai-data")
CIKTI_DOSYASI = os.path.join(DATA_DIR, "otonom-veri.json")

TIME_OUT = 15
MAKS_KAYIT = 450
GUNLUK_WIKI_KOTA = 12
USER_AGENT = "hasinder.ai-OtonomBilgi/2.0 (https://hasinder.ai.hasinder.com)"

TCMB_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
FRANKFURTER_URL = "https://api.frankfurter.app/latest?from=USD&to=TRY,EUR,GBP"
DUNYA_BANKASI = "https://api.worldbank.org/v2/country/TUR/indicator/{kodu}?format=json&per_page=4&date=2019:2026"
TR_WIKI_SUMMARY = "https://tr.wikipedia.org/api/rest_v1/page/summary/{baslik}"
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
    "FP.CPI.TOTL.ZG": "yıllık tüketici fiyat enflasyonu (%)",
    "BN.CAB.XOKA.CD": "cari işlemler dengesi (USD)",
    "NE.TRD.GNFS.ZS": "mal ve hizmet ticaretinin GSYİH içindeki payı (%)",
}

# HAS İNSAN DER uzmanlık alanları + açık kaynak yapay zekâ müfredatı
WIKI_KONULAR = [
    # Gümrük & Dış Ticaret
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
    # Finans, Ekonomi & Vergi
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
    # Gayrimenkul, Şirket & İş Hukuku
    ("Tapu", "Gayrimenkul hukukunda tapu nedir?"),
    ("Kadastro", "Kadastro nedir ve ne işe yarar?"),
    ("İpotek", "Gayrimenkulde ipotek nedir?"),
    ("Kat_mülkiyeti", "Kat mülkiyeti nedir?"),
    ("Kentsel_dönüşüm", "Kentsel dönüşüm nedir?"),
    ("Anonim_şirket", "Anonim şirket (A.Ş.) nedir?"),
    ("Limited_şirket", "Limited şirket (Ltd. Şti.) nedir?"),
    ("Kıdem_tazminatı", "İş hukukunda kıdem tazminatı nedir?"),
    ("Elektronik_ticaret", "Elektronik ticaret (e-ticaret) ve B2B ticaret nedir?"),
    # Yapay Zekâ & Açık Kaynak LLM Bilgisi
    ("Yapay_zekâ", "Yapay zekâ nedir?"),
    ("Büyük_dil_modeli", "Büyük dil modeli (LLM) nedir ve nasıl çalışır?"),
    ("Makine_öğrenmesi", "Makine öğrenmesi nedir?"),
    ("Doğal_dil_işleme", "Doğal dil işleme (NLP) nedir?"),
    ("Açık_kaynak_yazılım", "Açık kaynak yazılım nedir?"),
    ("Bulut_bilişim", "Bulut bilişim nedir?"),
    ("Siber_güvenlik", "Siber güvenlik nedir?"),
    ("Blokzincir", "Blokzincir (Blockchain) teknolojisi nedir?"),
]

# Takip edilen önde gelen ücretsiz & açık kaynak LLM depoları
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
    r"|<\?php|<\?=|<%|\bon(load|error|click|mouseover|focus|blur|change|submit|input)\s*="
    r"|javascript\s*:|vbscript\s*:|data\s*:\s*text/html|eval\s*\(|document\s*\.\s*cookie|alert\s*\("
    r"|__proto__|constructor\s*\[|\bunion\s+(all\s+)?select\b|\bdrop\s+table\b"
    r"|ignore (all |any )?(the )?(previous|prior) (instructions|prompts?)|system prompt|\bjailbreak\b"
    r"|önceki (tüm )?talimatlar[ıi]|sistem (talimat|istem)[ıi]n[ıi]"
    r"|gsk_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_\-]{20,}|AIza[A-Za-z0-9_\-]{35}"
    r"|\$\{[^}]*\}|\{\{[^}]*\}\})",
    re.IGNORECASE,
)
KONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
MOJIBAKE_RE = re.compile(r"(Ã[\u0080-\u00BF§¶¼½¾ÇÖÜ]|Ä[±°Ÿž]|Å[Ÿž]|â€[™œ\u009d“”])")
HTTP_RE = re.compile(r"http://(?!localhost|127\.0\.0\.1)", re.IGNORECASE)


def _safe_get_bytes(url, timeout=TIME_OUT, headers=None):
    try:
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml;q=0.9"}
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


def _temiz_metin(parca, maks=2400):
    if not parca:
        return ""
    metin = re.sub(r"<[^>]+>", " ", str(parca))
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
        return f"{deger / 1_000_000_000:.2f} milyar USD"
    if abs(deger) >= 1_000_000:
        return f"{deger / 1_000_000:.2f} milyon USD"
    return f"{deger:,.2f} {ek}".strip()


def mevcut_kayitlari_yukle():
    """Kaynak hatasında eski güvenli verilerin kaybolmaması için mevcut dosyayı okur."""
    if not os.path.isfile(CIKTI_DOSYASI):
        return {}
    try:
        with open(CIKTI_DOSYASI, encoding="utf-8") as f:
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
    """TCMB resmî günlük kurlarından (today.xml) güncel döviz kayıtları üretir."""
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
        for satir in (veri[1] or [])[:3]:
            yil = satir.get("date")
            deger = satir.get("value")
            if not yil or deger is None:
                continue
            soru = f"Türkiye'nin {yil} yılı {etiket} ne kadardı?"
            aciklama = (
                f"Türkiye'nin {yil} yılı {etiket} {_sayi_format(deger, '')} olarak "
                "kaydedilmiştir. Kaynak: Dünya Bankası Açık Veri Portalı (World Bank Open Data)."
            )
            kayitlar.append({"soru": soru, "cevap": aciklama})
    return kayitlar


def vikipedi_bilgi_genislet(mevcut_sozluk):
    """Henüz bilgi bankasında olmayan konulardan her gün belirli kotada temiz Türkçe özet ekler."""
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
        if len(ozet) < 40:
            continue
        kaynak_url = ((veri.get("content_urls") or {}).get("desktop") or {}).get("page") or ""
        if kaynak_url.startswith("https://"):
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi — {kaynak_url})"
        else:
            cevap = f"{ozet} (Kaynak: Türkçe Vikipedi Açık Bilgi Ansiklopedisi)"
        kayitlar.append({"soru": soru, "cevap": cevap})
        eklenen += 1
    return kayitlar


def github_acik_llm_bilgileri():
    """Diğer açık kaynak GitHub repolarından güncel ücretsiz LLM araç ve bilgi özetlerini toplar."""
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

    # Güncel popüler açık kaynak / Türkçe LLM depoları taraması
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
                    + ". (Kaynak: GitHub Açık API, otomatik günlük güncelleme.)"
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
    """Hugging Face açık model kataloğundan en çok indirilen ücretsiz Türkçe LLM modellerini toplar."""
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
    print("Otonom Bilgi & Acik Kaynak LLM Toplayicisi Calisiyor...")
    os.makedirs(DATA_DIR, exist_ok=True)

    # 1. Mevcut güvenli kayıtları yükle (kümülatif bellek — kaynak kesintisinde veri kaybı olmaz)
    havuz = mevcut_kayitlari_yukle()
    onceki_sayi = len(havuz)
    print(f" * Mevcut guvenli kayit sayisi: {onceki_sayi}")

    yeni_kayitlar = []
    print(" * TCMB gunluk resmi kurlari taraniyor...")
    yeni_kayitlar += tcmb_kurlari()
    print(" * Frankfurter doviz kurlari taraniyor...")
    yeni_kayitlar += frankfurter_doviz()
    print(" * Dunya Bankasi Turkiye makro gostergeleri taraniyor...")
    yeni_kayitlar += dunya_bankasi_verileri()
    print(" * Turkce Vikipedi uzmanlik mufredati genisletiliyor...")
    yeni_kayitlar += vikipedi_bilgi_genislet(havuz)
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

    # Boyut ve performans sınırı (en güncel MAKS_KAYIT kadar kayıt tutulur)
    liste = [{"soru": s, "cevap": c} for s, c in havuz.items()]
    if len(liste) > MAKS_KAYIT:
        liste = liste[-MAKS_KAYIT:]

    print(f"Toplanan yeni/guncel aday: {len(yeni_kayitlar)}, yeni eklenen: {eklenen}, toplam havuz: {len(liste)}")
    if not liste:
        print("SONUC: Yazilacak veri yok, mevcut dosya korundu.")
        sys.exit(0)

    cikti = {
        "olusturuldu": "otonom",
        "kaynaklar": [
            "TCMB Resmî Döviz Kurları",
            "Frankfurter App",
            "World Bank Open Data",
            "Türkçe Vikipedi Açık REST API",
            "GitHub Açık Kaynak LLM Repoları",
            "Hugging Face Açık Model Kataloğu",
        ],
        "dataset": liste,
    }

    with open(CIKTI_DOSYASI, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cikti, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"SONUC: {len(liste)} guvenli kayit {CIKTI_DOSYASI} dosyasina yazildi.")
    sys.exit(0)


if __name__ == "__main__":
    ana()
