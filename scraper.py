import os
import io
import math
import re
import json
import glob
import time
import pdfplumber
from urllib.parse import urljoin
from datetime import date, datetime, timezone

import inforce
from notice_shapes import DAMAGED, extract_coordinates, normalize_text, notice_shapes

PDF_DIR = "pdf_cache"
DATA_DIR = "data"
JSON_PATH = os.path.join(DATA_DIR, "tp_notices.json")

# --- S6 indirme katmani ---
# Kaynak: git b64a787 scraper.py (UKHO_BASE/_download_pdf_cached/scrape_single_week/
# scrape_annual) + sorular-cevaplar.md S10(a) koordinator cevabi + Kaptan S6 karari
# (ELLE INDIRME YOK: kod haftalik indirmeleri yapip depolayacak).
# Ag yoksa dry-run raporu verip mevcut cache ile devam eder, parse akisi bozulmaz.
try:
    import requests
    from bs4 import BeautifulSoup
    from html import unescape
    _HAS_NET_LIB = True
except ImportError:
    _HAS_NET_LIB = False

UKHO_BASE = "https://msi.admiralty.co.uk"
UKHO_WEEKLY_URL = f"{UKHO_BASE}/NoticesToMariners/Weekly"
UKHO_ANNUAL_URL = f"{UKHO_BASE}/NoticesToMariners/Annual"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

INFORCE_MAX_AGE_DAYS = 45  # aylik listeler 4-5 hafta arayla cikar

def _get_session():
    s = requests.Session()
    s.headers.update({'User-Agent': USER_AGENT})
    return s

_make_date = inforce.make_date

def weekly_edition(first_page_text):
    """Kapaktan (hafta no, yayin tarihi). Okunamazsa (None, None)."""
    m = re.search(r'Weekly\s+Edition\s+(\d{1,2})\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})', first_page_text or '')
    return (int(m.group(1)), _make_date(*m.groups()[1:])) if m else (None, None)

def _is_expected_weekly(content, year, week):
    """Inen PDF gercekten istenen yil/hafta mi? (Yanlis dosya kalici cache'lenmesin.)"""
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        wk, d = weekly_edition(pdf.pages[0].extract_text())
    return wk == week and d is not None and d.year == year

def _is_expected_annual(content, year):
    """annual_tp_YYYY.pdf bir onceki yilin Aralik listesini tasir (2026 -> 19 Dec 2025).
    Yeni yilda UKHO bir sure eski listeyi yayinda tutar; o dosya kabul edilmez."""
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages[:5]:
            m = _INFORCE_TITLE_RX.search(re.sub(r'\s+', ' ', page.extract_text() or ''))
            if m:
                return int(m.group(3)) == year - 1
    return False

def _download_pdf_cached(session, url, cache_filename, is_expected=None):
    """Mevcut dosya varsa atla (cache), yoksa indirip pdf_cache'e yaz.
    is_expected(content) False donerse dosya yazilmaz; sonraki calismada yeniden denenir."""
    cache_path = os.path.join(PDF_DIR, cache_filename)
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
        return cache_path, False  # indirilmedi, cache kullanildi
    resp = session.get(url, timeout=120)
    resp.raise_for_status()
    if is_expected and not is_expected(resp.content):
        raise ValueError("beklenen yil/hafta degil, kaydedilmedi")
    with open(cache_path, 'wb') as f:
        f.write(resp.content)
    return cache_path, True

def _find_link_in_html(html, pattern):
    soup = BeautifulSoup(html, 'lxml')
    for a in soup.find_all('a', href=True):
        parent_tr = a.find_parent('tr')
        parent_text = parent_tr.get_text() if parent_tr else ""
        anchor_text = a.get_text()
        if re.search(pattern, parent_text, re.IGNORECASE) or re.search(pattern, anchor_text, re.IGNORECASE):
            return unescape(a['href'])
    return None

def _build_full_url(link):
    """Yalniz UKHO'nun kendi adresi: sayfadaki baska bir adresten PDF inmez."""
    url = urljoin(UKHO_BASE + '/', link)
    if not url.startswith(UKHO_BASE + '/'):
        raise ValueError("link UKHO adresinde degil")
    return url

def _disk_max_week(year):
    best = 0
    for p in glob.glob(os.path.join(PDF_DIR, f"week_{year}_*.pdf")):
        m = re.search(r'week_\d{4}_(\d{2})\.pdf$', p)
        if m:
            best = max(best, int(m.group(1)))
    return best

def _inforce_text_path(year, week):
    return os.path.join(PDF_DIR, f"inforce_{year}_{week:02d}.txt")

def _full_bulletin_text(content, year, week):
    """Kapak + Section IA (varsa) metni. Tam bulten 3-5 MB oldugu icin yalniz bu metin saklanir."""
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = [pdf.pages[0].extract_text() or '']
        wk, d = weekly_edition(pages[0])
        if wk != week or d is None or d.year != year:
            raise ValueError("beklenen yil/hafta degil")
        if inforce.has_monthly_list(pages[0]):
            for page in pdf.pages[1:]:
                text = page.extract_text() or ''
                if inforce.is_section_ia(text):
                    pages.append(text)
                elif len(pages) > 1 and re.match(r'\s*(?:IB|II)\s*\n', text):
                    break  # sonraki bolum; arada taninmayan sayfa kalirsa sayfa numaralari eksik cikar
    monthly = inforce.read_monthly('', pages, d)
    if monthly and monthly.problems:
        raise ValueError('; '.join(monthly.problems))
    return '\f'.join(pages)

def read_monthly_lists():
    lists = []
    for path in sorted(glob.glob(os.path.join(PDF_DIR, "inforce_*.txt"))):
        with open(path, encoding='utf-8') as f:
            pages = f.read().split('\f')
        found = inforce.read_monthly(os.path.basename(path), pages, weekly_edition(pages[0])[1])
        if found:
            lists.append(found)
    return lists

def ensure_inforce_lists(session, pause=3, max_back=8):
    """UKHO aylik "T&P Notices in Force" listesi: yalniz tam haftalik bultende (NNwknmYY.pdf), Section IA.

    Son listeden sonraki her hafta icin bir bulten iner (haftada bir). Son listenin yerini aldigi onceki
    liste yoksa, dogrulama icin en cok max_back hafta geriye gidilir. Hata haftalik akisi durdurmaz.
    Doner: uyarilar.
    """
    weeks = sorted((int(m[1]), int(m[2])) for p in glob.glob(os.path.join(PDF_DIR, "week_*.pdf"))
                   if (m := re.search(r'week_(\d{4})_(\d{2})\.pdf$', p)))
    warnings, tried = [], 0
    for back, (year, week) in enumerate(reversed(weeks)):
        dated = {x.date: x for x in read_monthly_lists() if x.date and not x.problems}
        newest = dated.get(max(dated, default=None))
        path = _inforce_text_path(year, week)
        if newest and newest.name >= os.path.basename(path) and newest.former in dated or back > max_back:
            break
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                pages = f.read().split('\f')
            kept = inforce.read_monthly('', pages, weekly_edition(pages[0])[1])
            if weekly_edition(pages[0])[0] == week and not (kept and kept.problems):
                continue  # saglam; bozuksa yeniden indirilir
        try:
            if tried:
                time.sleep(pause)
            tried += 1
            resp = session.post(UKHO_WEEKLY_URL, data={'year': str(year), 'week': str(week)}, timeout=30)
            resp.raise_for_status()
            link = _find_link_in_html(resp.text, r'\d+wknm\d+')
            if not link:
                raise ValueError("link bulunamadi")
            resp = session.get(_build_full_url(link), timeout=180)
            resp.raise_for_status()
            text = _full_bulletin_text(resp.content, year, week)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        except Exception as e:
            warnings.append(f"Full bulletin {week:02d}/{year % 100} not read ({e}); it may contain a newer in-force list")
    print(f"[S5] Tam bulten: {tried} denendi, {len(warnings)} alinamadi.")
    return warnings


SITE_NOT_READ = "UKHO's site could not be read; newer bulletins may be missing"


def _not_downloaded(week, year):
    return f"Weekly bulletin {week:02d}/{year % 100:02d} could not be downloaded; its notices and cancellations are missing"


def ensure_pdfs_cached(year=None, target_week=None, backfill_years=()):
    """Weekly (week_YYYY_WW.pdf) + annual (annual_tp_YYYY.pdf) indirme katmani.

    In-force/annual listesi S5 ile birlesik: bu katman sadece dosyayi indirir,
    parse/status karari S5'e aittir (liste kaydi haftalikta yoksa EKLEMEZ).
    Ag yoksa ya da kutuphane eksikse dry-run raporu verip cache ile devam eder.

    backfill_years: gecmis yil haftaliklari icin tedarik listesi (orn. (2024, 2025)).
    Kaynak: scraper-denetim.md "47 KAYIP INCELEMESI" devir-1 (2026-11-25) + Kaptan S6.
    Gecmis yillar icin hedef hafta sabiti 52'dir (tam yil haftalik seti); annual
    dali SADECE ana yil (year) icin calisir, gecmis yillara dokunmaz. 2026 akisi
    (cache-atlama + dry-run + parse) aynen korunur.
    """
    os.makedirs(PDF_DIR, exist_ok=True)
    if year is None:
        year = datetime.now(timezone.utc).year
    # Gecmis-yil tedariki (devir-1): sadece gecerli yil no'lari kabul et, ana yili tekrarlama.
    backfill_years = tuple(y for y in (backfill_years or ()) if isinstance(y, int) and 2000 <= y <= year - 1 and y != year)
    if not _HAS_NET_LIB:
        print("[S6] requests/bs4 yok (dry-run): indirme atlandi, cache ile devam.")
        return {"downloaded": [], "skipped_cache": [], "dry_run": True, "warnings": [SITE_NOT_READ]}
    session = _get_session()
    warnings = []  # ekranda gosterilir: eksik bulten sessiz kalmaz
    # Hedef hafta: UKHO sayfasindaki hdnWeek/hdnYear, ulasilamazsa diskteki max hafta
    if target_week is None:
        try:
            resp = session.get(UKHO_WEEKLY_URL, timeout=15)
            resp.raise_for_status()
            html = resp.text
            wk = re.search(r'hdnWeek.*?value="(\d+)"', html)
            yr = re.search(r'hdnYear.*?value="(\d+)"', html)
            if yr:
                site_year = int(yr.group(1))
                # Gecmis-yil cagrisinda site yilinin ana yili ezmesine izin verme.
                if target_week is None and not backfill_years and year == datetime.now(timezone.utc).year:
                    year = site_year
            target_week = int(wk.group(1)) if wk else _disk_max_week(year)
            if not wk:
                warnings.append(SITE_NOT_READ)
        except Exception as e:
            print(f"[S6] UKHO'ya ulasilamadi ({e}) (dry-run): indirme atlandi, cache ile devam.")
            return {"downloaded": [], "skipped_cache": [], "dry_run": True, "warnings": [SITE_NOT_READ]}
    if not target_week:
        target_week = _disk_max_week(year)
    # Yil -> hedef hafta: ana yil dinamik, gecmis yillar tam set (52).
    year_targets = [(year, target_week)] + [(y, 52) for y in backfill_years]
    # Yil donusu: UKHO sitesi yeni yila ~2 hafta erken gecer. Onceki yilin eksik son
    # haftalari (2026'da 53 hafta var) tamamlanmazsa kalici olarak kacirilir.
    prev_max = _disk_max_week(year - 1)
    if prev_max and year - 1 not in backfill_years:
        year_targets.append((year - 1, 53))
    downloaded, skipped = [], []
    try:
        # 1. Annual ozet SADECE ana yil icin (in-force sayisal indeksini icerir; S10(b) formati).
        # Gecmis-yil tedarikine (backfill_years) annual dali KAPALI — S5 listesi tek yillidir.
        annual_name = f"annual_tp_{year}.pdf"
        annual_path = os.path.join(PDF_DIR, annual_name)
        if os.path.exists(annual_path) and os.path.getsize(annual_path) > 0:
            skipped.append(annual_name)
        else:
            # Annual hatasi haftalik indirmeyi durdurmamali.
            try:
                resp = session.get(UKHO_ANNUAL_URL, timeout=30)
                resp.raise_for_status()
                link = _find_link_in_html(resp.text, r'Temporary\s+and\s+Preliminary\s+Notices')
                if link:
                    _, is_new = _download_pdf_cached(
                        session, _build_full_url(link), annual_name,
                        lambda c: _is_expected_annual(c, year))
                    (downloaded if is_new else skipped).append(annual_name)
                else:
                    print("[S6] Annual T&P linki bulunamadi, haftaliklarla devam.")
            except Exception as e:
                print(f"[S6] {annual_name} alinamadi ({e}), sonraki calismada yeniden denenecek.")
        # 2. Haftalik bultenler: ana yil 1..hedef hafta, gecmis yillar 1..52
        # (yil+hafta -> week_YYYY_WW.pdf). Mevcut dosya varsa atla (cache).
        for y, last_week in year_targets:
            for week in range(1, (last_week or 0) + 1):
                cache_name = f"week_{y}_{week:02d}.pdf"
                cache_path = os.path.join(PDF_DIR, cache_name)
                if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
                    skipped.append(cache_name)
                    continue
                try:
                    resp = session.post(UKHO_WEEKLY_URL, data={'year': str(y), 'week': str(week)}, timeout=30)
                    resp.raise_for_status()
                    link = _find_link_in_html(resp.text, r'snii')
                    if not link:
                        print(f"[S6] Hafta {week}/{y}: link bulunamadi, atlandi.")
                        if week < 53 or date(y, 12, 28).isocalendar()[1] == 53:  # her yilda 53. hafta yoktur
                            warnings.append(_not_downloaded(week, y))
                        continue
                    _, is_new = _download_pdf_cached(
                        session, _build_full_url(link), cache_name,
                        lambda c, y=y, week=week: _is_expected_weekly(c, y, week))
                    (downloaded if is_new else skipped).append(cache_name)
                except Exception as e:
                    print(f"[S6] Hafta {week}/{y} indirilemedi ({e}), cache ile devam.")
                    warnings.append(_not_downloaded(week, y))
    except Exception as e:
        print(f"[S6] Indirme katmani hatasi ({e}): mevcut cache ile devam.")
        warnings.append(SITE_NOT_READ)
    print(f"[S6] Indirme ozeti: {len(downloaded)} yeni, {len(skipped)} cache'ten.")
    return {"downloaded": downloaded, "skipped_cache": skipped, "dry_run": False,
            "warnings": warnings + ensure_inforce_lists(session)}


# --- Devir-2/v2: yabanci-otorite atif eslemesi (karsilastirma yardimcisi, JSON'a YAZMAZ) ---
# Kaynak: scraper-denetim.md "47 DEVIR DOGRULAMA" (2026-11-25, tp-scraper-denetci; kaptan onayli v2).
# (a) ciplak kalip: "Notice NNN(T/P)/YY" (seri oneeksiz, örn. "Portuguese Notice 9/264" DEGIL,
#     seri varsa yakalanir) | (b) cogul + virgullu liste: "Notices 245(T)/25, 250(T)/25"
#     (devam eden her "NNN(T/P)/YY" ayni otorite altinda toplanir) | (c) otorite anahtarli
#     map: {"Indonesian 164(T)/26": "3491(T)/26", ...} — 164 cift otoriteli
#     (Indonesian 25/164->3491 + Spanish 28/164->3897), anahtarsiz eslesme YANILTICI.
# JSON'a kayit EKLENMEZ (atif != UKHO notice); sadece test/karsilastirma ciktisi.
SOURCE_AUTH_RE = re.compile(r'([A-Z][\w\-]*(?:\s+[A-Z][\w\-.&]*)*)\s+Notice[s]?\b')
SOURCE_CITATION_RE = re.compile(
    r'(?:(?P<serial>\d{1,3})/)?(?P<num>\d{1,5})\((?P<tp>[TP])\)/(?P<yr>\d{2})\b'
)

def _authority_key(raw):
    """Source otorite adini tek anahtar kelimeye indirger (örn. 'Marine Department, Malaysia' -> 'Malaysia')."""
    raw = (raw or "").replace(",", " ").replace(".", " ").replace("&", " ")
    toks = [t for t in raw.split() if t and t[0].isupper()]
    return toks[-1] if toks else (raw.strip().split() or ["?"])[-1]

def _source_segments_for(text):
    """tek Source satiri -> [(otorite, atif_bolgesi)] listesi ('and' ile bolunur)."""
    m = re.search(r'Source:(.*?)(?=\n\s*\d+\.\s)', text or "", re.S)
    if not m:
        return []
    out = []
    for seg in re.split(r'\band\b', m.group(1).replace("\n", " "), flags=re.I):
        am = SOURCE_AUTH_RE.search(seg)
        if am:
            out.append((_authority_key(am.group(1)), seg[am.end():]))
        elif out:
            out.append((out[-1][0], seg))  # otoritesiz devam: onceki otorite
    return out

def build_source_citation_map(notices):
    """ADC-no -> UKHO-baslik esleme tablosu (test karsilastirmasi icin).

    Girdi: JSON notices listesi (id/text alanli).
    Cikti: {"Indonesian 164(T)/26": "3491(T)/26", "Malaysia 245(T)/25": "854(P)/26", ...}.
    JSON'a kayit EKLENMEZ; sadece karsilastirma betisine verilir.
    Not: seri oneeksiz ciplak "Notice NNN(T/P)/YY" da eslesir (Portekiz 9/xxx dahil).
    """
    mapping = {}
    for n in notices or []:
        nid = n.get("id")
        for auth, zone in _source_segments_for(n.get("text") or ""):
            for m in SOURCE_CITATION_RE.finditer(zone):
                key = f"{auth} {int(m.group('num'))}({m.group('tp')})/{m.group('yr')}"
                prev = mapping.get(key)
                if prev is None:
                    mapping[key] = nid
                elif prev != nid:
                    # Ayni atif birden cok UKHO basliginda: en dusuk numarali baslik
                    # kazanir (orijinal tasiyici; örn. 854<2559, 3512<5685). Statüye
                    # baglanmaz; sadece test/karsilastirma ciktisidir.
                    try:
                        if int(str(nid).split("(")[0]) < int(str(prev).split("(")[0]):
                            mapping[key] = nid
                    except (ValueError, IndexError):
                        pass
    return mapping

def coord_distance_nm(c1, c2):
    """İki koordinat arasındaki yaklaşık mesafe (deniz mili)."""
    import math
    dlat = (c2[0] - c1[0]) * 60.0
    avg_lat = math.radians((c1[0] + c2[0]) / 2.0)
    dlon = (c2[1] - c1[1]) * 60.0 * math.cos(avg_lat)
    return math.sqrt(dlat**2 + dlon**2)

def split_into_segments(text, coords, gap_nm=30.0):
    """
    Evrensel Zabit Mantığı:
    1. Hiyerarşik Ana Rota Kontrolü:
       Eğer bülten 'A - Country to Country', 'B - Country to Country' gibi ana kablo/boru
       güzergahlarına ayrılmışsa, önce ana hatları bağımsız güzergahlar (routes) olarak ayırır.
       Böylece İtalya hattı, Fransa hattı ve İspanya hattı asla birbirine bağlanmaz!
    2. Derin Su vs Kıyı Sığlık Ayrımı:
       Aynı hat içinde bile aradaki derin deniz boşluğu (>80 NM) boyunca UKHO koordinat
       vermemişse, harita üzerinde boydan boya sahte deniz aşırı düz çizgi çekilmez.
       Her sığlık geçiş etabı (etap 1, etap 2...) nizami olarak gösterilir.
    3. Çoklu Alan (HPMAs / Protected Areas):
       'Dolphin Head', 'Allonby Bay' gibi farklı isimli sahalar kendi içinde bağımsız
       poligonlar olarak ayrılır.
    """
    if not coords:
        return []
        
    clean = normalize_text(text)
    
    # 1. KADEME: Çok Hatlı Büyük Kablo Güzergahları (A - Italy..., B - France...)
    major_routes = re.split(r'(?m)^\s*(?:\d+\.\s*)?([A-Z])\s*[\-–]\s+([^\n\[]+)', clean)
    if len(major_routes) > 1:
        route_segments = []
        for idx in range(1, len(major_routes), 3):
            content = major_routes[idx+2]
            r_coords = extract_coordinates(content)
            if not r_coords:
                continue
            # Bu ana hat içindeki derin su sıçramalarını (>80 NM) bölerek etapları oluştur:
            cur_patch = [r_coords[0]]
            for c in r_coords[1:]:
                dist = coord_distance_nm(cur_patch[-1], c)
                if dist > 80.0:  # Derin deniz boşluğunda yeni etaba geç
                    if len(cur_patch) >= 1:
                        route_segments.append(cur_patch)
                    cur_patch = [c]
                else:
                    cur_patch.append(c)
            if cur_patch:
                route_segments.append(cur_patch)
        if route_segments:
            return route_segments

    # 2. KADEME: İsimli Alanlar veya Madde Ayrımı (Dolphin Head, Allonby Bay, 1., 2. and...)
    split_pattern = r'(?m)(?:^\s*(?:\d+\.\s*(?:and\b|[A-Z])|[A-Z]\s*[\-–]\s+[A-Za-z]|\band\b|Area\s+[A-Z]\b|[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}\s*$))'
    sub_blocks = re.split(split_pattern, clean)
    
    raw_segments = []
    for sb in sub_blocks:
        sb_coords = extract_coordinates(sb)
        if sb_coords:
            raw_segments.append(sb_coords)
            
    if not raw_segments:
        raw_segments = [coords]

    # Her segment içindeki 80 NM'den büyük sıçramaları koru
    final_segments = []
    for seg in raw_segments:
        if len(seg) <= 1:
            final_segments.append(seg)
            continue
        cur = [seg[0]]
        for c in seg[1:]:
            dist = coord_distance_nm(cur[-1], c)
            if dist > 80.0:
                if len(cur) >= 1:
                    final_segments.append(cur)
                cur = [c]
            else:
                cur.append(c)
        if cur:
            final_segments.append(cur)
            
    return final_segments

def detect_geometry_type(text, coords):
    c_count = len(coords)
    if c_count < 2:
        return 'POINT'
        
    txt_low = text.lower()
    
    # Zabit Kuralı: Tablo halinde pafta veya fener/saha listesi içeren ilanlar (örn: 4233(P)/26)
    # Her satırda ayrı bir sahanın tekil mevkisi verilmişse bu kapalı poligon değildir, POINT listesidir.
    is_tabular_reference = any(k in txt_low for k in [
        'largest scale chart', 'new designation', 'details of the areas are included in the list',
        'legends', 'changes to certain charted'
    ])
    if is_tabular_reference:
        return 'POINT'

    # Açıkça geometrik sınır çizen UKHO kalıpları (geniş kapsam)
    # "bounded by the following positions", "bounded by lines joining",
    # "within an area bounded", "enclosed by", "limits defined by" vb.
    # + Zabit Kuralı: Yasak/Atış/Kısıtlı Sahalar (Restricted, Prohibited, Firing, Danger Area)
    has_restricted_area_kw = any(k in txt_low for k in [
        'restricted area', 'prohibited area', 'firing practice', 'firing exercise',
        'danger area', 'exercise area', 'spoil ground', 'dredging area', 'foul area',
        'works area', 'anchorage prohibited'
    ])

    has_explicit_area = (
        'bounded by' in txt_low or
        'within an area' in txt_low or
        'enclosed by' in txt_low or
        'limits defined by' in txt_low or
        'within an area defined' in txt_low or
        has_restricted_area_kw
    ) and c_count >= 3

    # 1. Müstakil derinlik, sığlık ve ölçüm cihazı listeleri: Kesinlikle POINT
    # Açıkça sınırlı bir alan tanımı yoksa bu tip ilanlar poligon değil nokta listesidir
    is_discrete_list = any(k in txt_low for k in [
        'scientific instruments', 'measuring instruments', 'instruments have been established',
        'depths less than charted', 'drying heights', 'numerous depths', 'shoal'
    ])
    if is_discrete_list and not has_explicit_area:
        return 'POINT'

    # 2. Hat/Çizgi Geometrisi: Kablo ve boru hatları
    # Asla koordinat sayısı veya mesafeden dolayı noktaya çevrilmez
    is_line = any(k in txt_low for k in [
        'cable', 'pipeline', 'along a line joining', 'line joining', 'track joining', 'route joining'
    ])
    if is_line and not has_explicit_area:
        return 'LINE'
        
    # 3. Alan/Poligon Geometrisi: Açıkça geometrik sınır çizen ilanlar
    if has_explicit_area:
        return 'AREA'
        
    # 4. Açık sınır içermeyen şamandıra ve fener listeleri: POINT
    if any(k in txt_low for k in ['buoy', 'light-buoy', 'light buoy', 'beacon', 'light unlit', 'fl.y', 'fl.g', 'fl.r']):
        return 'POINT'
        
    if is_line:
        return 'LINE'
        
    return 'POINT'

# K2/S1 + KAPTAN S9 (2026-11-24): iki-durumlu iptal mantigi.
# DURUM 1 (yenileme): "Former Notice NUM(T/P)/YR is/are cancelled" -> referans
# verilen eski notice iptal olur, iceren kayit AKTIF kalir.
# DURUM 2 (self-cancel): notice'in kendisi cancel mesajiysa ("this notice ...
# cancelled" vb.) iceren kayit kendisi CANCELLED olur (cancelled_by:"self").
_FORMER_RX = re.compile(
    r'[Ff]ormer [Nn]otices?\s+(.+?)\s+(?:is|are|was|has been)\s+cancell?ed')
_REF_RX = re.compile(r'(\d{1,5})\s*/?\(?\s*([TPtp])\s*\)?\s*/?\s*(\d{2,4})')
_SELF_RX = re.compile(
    r'[Tt]his notice[^.]{0,150}[Cc]ancell?ed|'
    r'[Tt]his notice and [Ff]ormer [Nn]otice[^.]{0,150}[Cc]ancell?ed')

def extract_cancel_info(text):
    """Metinden (cancels_list, is_self_cancelled) dondurur.

    Supheli/parse edilemeyen varyant S1 tutucu ilkeye gore aktif varsayilir.
    """
    flat = re.sub(r'\s+', ' ', text or '')
    # DURUM 2 oncelikli: kendisinin iptal edildigi acikca yaziyorsa
    is_self = bool(_SELF_RX.search(flat))
    cancels = []
    for m in _FORMER_RX.finditer(flat):
        for num, ntype, yr in _REF_RX.findall(m.group(1)):
            ref = f"{int(num)}({ntype.upper()})/{yr[-2:]}"
            if ref not in cancels:
                cancels.append(ref)
    return cancels, is_self

# Kaptan karari 2026-12-27 (2): UKHO T&P iptalini yalniz (T)/(P) metninde degil, normal
# chart duzeltmesinde ("Note:Former Notice 1436(P)/24 is cancelled"), New Edition ve chart
# withdrawal duyurularinda da yazar. Yazim farklari: "GB2206(T)/26", "1064 (P)/25", "921(P)25".
_ANY_REF = r'(?:GB)?\d{1,5}\s*\([TP]\)\s*/?\s*\d{2}\b'
_BULLETIN_CANCEL_RX = re.compile(
    r'(?P<why>\bOn (?:publication|withdrawal) of [^.]{0,60}?)?\b(?:former )?notices?\s+'
    r'(?P<refs>' + _ANY_REF + r'(?:(?:\s*[,;&]\s*|\s+and\s+|\s*,\s*and\s+)' + _ANY_REF + r')*)\s+'
    r'(?:is|are|was|were|has been|have been)\s+(?:also\s+|hereby\s+)?cancell?ed', re.IGNORECASE)
_DATE_RX = re.compile(r'(\d{1,2})(?:st|nd|rd|th)?\s+([A-Z][a-z]+)\s+(20\d{2})')

def bulletin_cancellations(page_text, bulletin_date):
    """Bir bulten sayfasindaki tum iptaller: [(notice id, "withdrawal"|"edition"|"notice", yururluk tarihi)]."""
    flat = re.sub(r'\s+', ' ', page_text or '')
    found = []
    for m in _BULLETIN_CANCEL_RX.finditer(flat):
        why = (m.group('why') or '').lower()
        kind = 'withdrawal' if 'withdrawal' in why else 'edition' if why else 'notice'
        effective = bulletin_date
        if kind == 'withdrawal':  # tablo satiri: "JP54 Nippon, ... 30th July 2026 On withdrawal of ..."
            dates = [d for d in (_make_date(*x) for x in _DATE_RX.findall(flat[:m.start()])) if d]
            if dates and bulletin_date:
                effective = max(dates[-1], bulletin_date)
        for num, ntype, yr in re.findall(r'(\d{1,5})\s*\(([TP])\)\s*/?\s*(\d{2})', m.group('refs'), re.IGNORECASE):
            found.append((f"{int(num)}({ntype.upper()})/{yr}", kind, effective))
    return found

def apply_bulletin_cancellations(notices, found, today):
    """found: [(id, kind, yururluk, kaynak)]. Yalniz withdrawal ile iptal olanlar ayrica isaretlenir:
    UKHO chart'i biraktigi icin iptal etmistir, sahadaki tehlike suruyor olabilir."""
    by_id = {}
    for ref, kind, effective, source in found:
        if effective is None or effective <= today:
            by_id.setdefault(ref, []).append((kind, source))
    changed = 0
    for n in notices:
        hits = by_id.get(_norm_notice_id(n["id"]))
        if not hits or n.get("cancelled_by") == "self":
            continue
        others = [h for h in hits if h[0] != 'withdrawal']
        if n["status"] == "active":
            n["status"] = "cancelled"
            n["cancelled_by"] = (others or hits)[0][1]
            changed += 1
            if not others:
                n["cancel_reason"] = "chart-withdrawn"
    return changed

# In-force listesi (okuma ve dogrulama: inforce.py).
_INFORCE_TITLE_RX = inforce._ANNUAL_TITLE

def _norm_notice_id(nid):
    m = re.match(r'(\d+)\(([TPtp])\)/(\d{2,4})', nid or '')
    if not m:
        return nid
    return f"{int(m.group(1))}({m.group(2).upper()})/{m.group(3)[-2:]}"

def apply_inforce(notices, published, inforce_ids, list_date, covers=None, withdrawn=()):
    """Listede olmayan aktif kayitlari dusurur; (dusen, muaf) dondurur.

    covers: listenin kapsadigi son bultenin kapak tarihi. Daha sonra yayimlanan veya yayin tarihi
    bilinmeyen kayit aktif kalir. withdrawn: listenin kapsadigi bultenlerde yalniz chart birakildigi icin
    iptal edilenler (kapak tarihi henuz gelmemis olabilir).
    """
    dropped = exempt = 0
    for n in notices:
        if n.get("status") != "active":
            continue
        d = published.get(n["id"])
        if d is None or d > (covers or list_date):
            exempt += 1
        elif _norm_notice_id(n["id"]) not in inforce_ids:
            n["status"] = "cancelled"
            n["cancelled_by"] = f"Not in UKHO in-force list of {list_date.day} {list_date.strftime('%B')} {list_date.year}"
            if _norm_notice_id(n["id"]) in withdrawn:
                n["cancel_reason"] = "chart-withdrawn"
            dropped += 1
    return dropped, exempt

def is_valid_page(pdf_path, text):
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if not lines:
        return False
    # Haftalık bültenlerde sadece Section II (Seyir Duyuruları) taranır
    if "week_" in pdf_path:
        if lines[0] == "II" or any("SECTION II" in l for l in lines[:3]):
            return True
        return False
    # Yıllık bültende fihrist/indeks sayfaları atlanır
    if "annual" in pdf_path:
        if any("INDEX OF NOTICES" in l for l in lines[:3]):
            return False
        return True
    return True

def add_shapes(notices):
    """Her ilanin sekilleri, metnindeki cumlelerden (alanlar: .claude/shared-memory/veri-sozlesmesi.md)."""
    def charts(n):
        m = re.search(r'Chart(?:s|\(s\))?\s+affected([\s\S]*?)(?:\n2\.\d|\nW+k|$)', n["text"], re.I)
        listed = re.split(r'\s[-–—]\s|[\n—]', re.sub(r'\([^)]*\)', '', m[1])) if m else []
        return {c.strip() for c in listed if re.search(r'\d', c)}

    for n in notices:
        parsed = notice_shapes(n["title"], n["text"])
        if DAMAGED in parsed["check"]:
            # Yon harfi basilmamis boylam: harf uydurulmaz, ayni haritayi kullanan ilanlarin yerine bakilir.
            own = charts(n)
            near = [c for m in notices if m is not n and own & charts(m) for c in m["coordinates"]]
            parsed = notice_shapes(n["title"], n["text"], near)
            for c in extract_coordinates(n["text"], near):
                if c not in n["coordinates"]:
                    n["coordinates"].append(c)
            n["has_coordinates"] = bool(n["coordinates"])
            if n["coordinates"] and n["center_lat"] is None:
                n["center_lat"], n["center_lon"] = n["coordinates"][0]
        for key in ("shapes", "gaps", "shelf_only", "check", "prohibited"):
            if parsed[key]:
                n[key] = parsed[key]


def _replace_broken(paths):
    """Bozuk PDF'leri yeniden indirir; inmezse eskisi yerinde kalir."""
    for p in paths:
        os.replace(p, p + ".broken")
    ensure_pdfs_cached()
    for p in paths:
        if os.path.exists(p):
            os.remove(p + ".broken")
        else:
            os.replace(p + ".broken", p)

def _present_data():
    """Eldeki veri dosyasi; yoksa None."""
    try:
        with open(JSON_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None

def _known_ids():
    """Eldeki veri dosyasindaki notice numaralari."""
    return {n["id"] for n in (_present_data() or {"notices": []})["notices"]}

def full_title(n):
    """Uzun baslik bultende ikinci satira tasar; "Source:" satirina kadar olan kisim basliktir. Emin degilse baslik aynen kalir."""
    lines = n["text"].split("\n")
    source = next((i for i, l in enumerate(lines[:4]) if l.startswith("Source:")), 0)
    if source < 2 or lines[0].strip() != f'{n["id"]} {n["title"]}':
        return n["title"]
    return " ".join([n["title"], *(l.strip() for l in lines[1:source])])

def old_bulletin(newest_weekly, today):
    """UKHO bir bulteni kapak tarihinden 1-2 hafta once yayimlar. Kapak tarihi gecmisse yenisi cikmis olmali:
    site eski haftayi gosteriyorsa indirme hata vermez, bu uyari olmadan eski veri yeni gorunurdu."""
    if newest_weekly is None or newest_weekly[0] >= today:
        return []
    d, week = newest_weekly
    return [f"The newest weekly bulletin read is {week:02d}/{d.year % 100:02d} ({d}); newer bulletins may be missing"]

def build_result(notices, newest_weekly, list_date, warnings):
    """Tarih ve hafta en basta: telefonun yeni hafta uyarisi dosyanin yalniz ilk 1 KB'ini okur (mobile/src/alerts/newWeek.ts)."""
    for n in notices:  # sekiller okunduktan sonra: baslik yalniz ekranda gosterilir, okumayi degistirmez
        n["title"] = full_title(n)
    result = {"last_updated": datetime.now(timezone.utc).isoformat()}
    if newest_weekly:
        d, week = newest_weekly
        result["latest_bulletin"] = f"{week:02d}/{d.year % 100:02d}"
    if list_date:
        result["in_force_list_date"] = list_date.isoformat()
    if warnings:  # ekranda gosterilir
        result["data_warnings"] = warnings
    return {**result, "total_notices": len(notices), "notices": notices}

def check_result(result, before=None):
    """Yazmadan onceki son kapi. Doner: sorunlar (bos liste: yazilabilir).

    Telefon uygulamasi ve web sayfasi bu bicime uymayan veriyi hic acmaz (mobile/src/data/notice.ts, parseNoticeSet).
    before: eldeki veri; yururlukteki notice sayisinda ani dusus okuma hatasidir."""
    problems, seen = [], set()
    def position(c):
        return len(c) == 2 and all(isinstance(x, (int, float)) and math.isfinite(x) for x in c) and abs(c[0]) <= 90 and abs(c[1]) <= 180
    def number(x):
        return x is None or isinstance(x, (int, float)) and math.isfinite(x) and x >= 0
    for n in result["notices"]:
        ok = (re.fullmatch(r'\d{1,5}\([TP]\)/\d{2,4}', n["id"]) and n["id"] not in seen and n["status"] in ("active", "cancelled")
              and isinstance(n["title"], str) and isinstance(n["text"], str) and n["has_coordinates"] == bool(n["coordinates"])
              and all(map(position, n["coordinates"]))
              and all(s["points"] and all(map(position, s["points"])) and all(number(s.get(k)) for k in ("width_nm", "radius_nm", "advice_nm"))
                      for s in n.get("shapes", []))
              and all(len(g) == 2 and all(map(position, g)) for g in n.get("gaps", [])))
        seen.add(n["id"])
        if not ok:
            problems.append(f"{n['id']} is malformed")
    if not result["notices"] or result["total_notices"] != len(result["notices"]):
        problems.append("the number of notices is wrong")
    active = sum(n["status"] == "active" for n in result["notices"])
    was = sum(n["status"] == "active" for n in (before or {}).get("notices", []))
    if active < was * 0.6:
        problems.append(f"only {active} notices in force, the present data has {was}")
    return problems

def same_content(result, before, now):
    """Haftanin ikinci calismasi yeni bir sey bulmadiysa telefonlar ayni 10 MB'i yeniden indirmesin.
    Eldeki veri 5 gunden eskiyse yine yazilir: tarih, UKHO'ya en son ne zaman bakildigini da gosterir."""
    if not before or (now - datetime.fromisoformat(before["last_updated"])).days >= 5:
        return False
    # before JSON'dan gelir: tuple ve liste farki kalmasin
    return {**json.loads(json.dumps(result)), "last_updated": None} == {**before, "last_updated": None}

def process_pdfs(run_download=True, repair=True):
    """Veri dosyasini yazar. Bir PDF okunamiyorsa veya eldeki bir notice kayboluyorsa hicbir sey yazmaz, hata ile biter:
    eski veri, eksik veriden iyidir. (Iptal edilen notice'ler veride kalir, sayi azalmaz.)"""
    os.makedirs(DATA_DIR, exist_ok=True)
    warnings, broken = [], {}
    if run_download:
        warnings += ensure_pdfs_cached().get("warnings", [])  # S6: once indir/depola, sonra mevcut parse akisi
    pdf_files = sorted(glob.glob(os.path.join(PDF_DIR, "*.pdf")))
    
    notices = []
    seen_ids = {}  # id -> index in notices list
    source_pdf = {}  # id -> ilk goruldugu PDF
    published = {}   # id -> annual liste tarihi (haftalikta basilmadiysa)
    bulletin_ids = {}  # id -> basildigi ilk haftaligin kapak tarihi (sonradan annual'da yeniden basilsa da)
    bulletin_cancels = []  # (id, tur, yururluk tarihi, kaynak)
    inforce_lists = read_monthly_lists()
    newest_weekly = None  # (kapak tarihi, hafta no): okunan en yeni haftalik bulten

    # Satır başında başlayan gerçek T&P başlık deseni (Örn: 52(T)/26 IRELAND - East Coast - Buoy.)
    header_pattern = re.compile(r'(?m)^(\d{1,5})\(([TP])\)/(\d{2,4})\s+(.+)$')

    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] PDF dosyaları taranıyor...")

    for pdf_path in pdf_files:
        try:
            with pdfplumber.open(pdf_path) as pdf:
                if not pdf.pages:  # yarim dosya hata vermeden "0 sayfa" diye acilir
                    raise ValueError("no pages")
                pdf_date = None
                annual_pages, annual_ids = [], []
                if "week_" in pdf_path:
                    week_no, pdf_date = weekly_edition(pdf.pages[0].extract_text())
                    if pdf_date is None:
                        raise ValueError("cover not readable")
                    if pdf_date and (newest_weekly is None or (pdf_date, week_no) > newest_weekly):
                        newest_weekly = (pdf_date, week_no)
                for page in pdf.pages:
                    raw_text = page.extract_text() or ""
                    raw_text = re.sub(r'(?m)^C\s+hart(s?\s+affected)', r'Chart\1', raw_text)  # genis basilmis C harfi
                    if "week_" in pdf_path and pdf_date:
                        labels = {"withdrawal": "chart withdrawn", "edition": "New Edition", "notice": "NtM"}
                        for ref, kind, effective in bulletin_cancellations(raw_text, pdf_date):
                            bulletin_cancels.append(
                                (ref, kind, effective, f"{labels[kind]}, Wk {week_no:02d}/{pdf_date.year % 100}"))
                    if "annual" in pdf_path:
                        annual_pages.append(raw_text)
                        mt = _INFORCE_TITLE_RX.search(re.sub(r'\s+', ' ', raw_text))
                        if mt and pdf_date is None:
                            pdf_date = _make_date(*mt.groups())
                    if not is_valid_page(pdf_path, raw_text):
                        continue
                        
                    # İlanları satır başındaki resmi başlıklardan böl
                    matches = list(header_pattern.finditer(raw_text))
                    if not matches:
                        continue
                        
                    for i, m in enumerate(matches):
                        start_pos = m.start()
                        end_pos = matches[i+1].start() if i + 1 < len(matches) else len(raw_text)
                        clean_block = raw_text[start_pos:end_pos].strip()
                        
                        num = m.group(1)
                        ntype = m.group(2)
                        yr = m.group(3)
                        subject = m.group(4).strip()
                        notice_id = f"{num}({ntype})/{yr}"
                        if "week_" in pdf_path:
                            bulletin_ids.setdefault(_norm_notice_id(notice_id), pdf_date)
                        elif "annual" in pdf_path:
                            annual_ids.append(_norm_notice_id(notice_id))
                        
                        if notice_id in seen_ids:
                            # Baska PDF'teki tekrar basim (or. yeni annual) ayni ilandir, birlestirilmez.
                            if source_pdf[notice_id] != pdf_path:
                                continue
                            # Devam sayfasi: metin HER ZAMAN eklenir. Koordinatsiz devam sayfasi
                            # "Former Notice ... is cancelled" cumlesini tasiyabilir.
                            existing = notices[seen_ids[notice_id]]
                            existing["text"] += "\n" + clean_block
                            mc, ms = extract_cancel_info(existing["text"])
                            for r in mc:
                                if r not in existing["cancels"]:
                                    existing["cancels"].append(r)
                            if ms:
                                existing["status"] = "cancelled"
                                existing["cancelled_by"] = "self"
                            extra_coords = extract_coordinates(clean_block)
                            if extra_coords:
                                existing_set = {tuple(c) for c in existing["coordinates"]}
                                for c in extra_coords:
                                    if tuple(c) not in existing_set:
                                        existing["coordinates"].append(c)
                                        existing_set.add(tuple(c))
                                existing["has_coordinates"] = True
                                if existing["center_lat"] is None:
                                    existing["center_lat"], existing["center_lon"] = existing["coordinates"][0][:2]
                                existing["geometry_type"] = detect_geometry_type(existing["text"], existing["coordinates"])
                                existing["segments"] = split_into_segments(existing["text"], existing["coordinates"]) if existing["geometry_type"] in ['LINE', 'AREA'] else []
                            continue
                        
                        coords = extract_coordinates(clean_block)
                        gtype = detect_geometry_type(clean_block, coords)
                        segments = split_into_segments(clean_block, coords) if gtype in ['LINE', 'AREA'] else []
                        
                        c_lat = coords[0][0] if coords else None
                        c_lon = coords[0][1] if coords else None
                        
                        cancels, is_self = extract_cancel_info(clean_block)
                        notice_obj = {
                            "id": notice_id,
                            "number": int(num),
                            "type": ntype,
                            "year": int(yr) if len(yr)==4 else int("20"+yr),
                            "status": "cancelled" if is_self else "active",
                            "cancelled_by": "self" if is_self else None,
                            "cancels": cancels,
                            "title": subject.replace(" (continued)", "").replace(" (Continued)", "").strip() or "T&P Notice",
                            "region": subject.split('-')[0].strip() if '-' in subject else "UKHO",
                            "subject": subject,
                            "text": clean_block,
                            "coordinates": coords,
                            "segments": segments,
                            "center_lat": c_lat,
                            "center_lon": c_lon,
                            "geometry_type": gtype,
                            "has_coordinates": len(coords) > 0
                        }
                        seen_ids[notice_id] = len(notices)
                        source_pdf[notice_id] = pdf_path
                        published[notice_id] = pdf_date
                        notices.append(notice_obj)
                if "annual" in pdf_path:
                    annual_list = inforce.read_annual(os.path.basename(pdf_path), annual_pages, annual_ids)
                    if annual_list:
                        inforce_lists.append(annual_list)
        except Exception as e:
            broken[pdf_path] = e
            continue

    if broken and run_download and repair:
        print(f"UYARI: okunamadi, yeniden indiriliyor: {', '.join(broken)}")
        _replace_broken(broken)
        return process_pdfs(run_download, repair=False)
    if broken:
        raise SystemExit("::error::Data not written, unreadable PDF: " + "; ".join(f"{p} ({e})" for p, e in broken.items()))
    lost = _known_ids() - set(seen_ids)
    if lost:
        raise SystemExit(f"::error::Data not written: {len(lost)} notices of the present data were not found again, "
                         f"for example {', '.join(sorted(lost)[:5])}. Check pdf_cache.")

    # Yururlukteki T&P'ler: en yeni, eksiksizligi kanitlanmis tek liste (annual veya aylik).
    current, rejected = inforce.choose(inforce_lists, bulletin_ids)
    warnings += rejected
    published = {n["id"]: bulletin_ids.get(_norm_notice_id(n["id"]), published.get(n["id"])) for n in notices}
    if current is None:
        warnings.append("No complete in-force list: notices that are no longer in force may be shown")
    else:
        if newest_weekly and (newest_weekly[0] - current.date).days > INFORCE_MAX_AGE_DAYS:
            warnings.append(f"The in-force list in use is old ({current.date}); UKHO publishes one each month")
        unknown = current.ids - {_norm_notice_id(n["id"]) for n in notices}
        if unknown:
            warnings.append(f"{len(unknown)} notices of the in-force list are not in the data: {', '.join(sorted(unknown)[:10])}")

    # Liste, kapsadigi bultenlerdeki iptal cumlelerinden ustundur: listede olan notice yururluktedir.
    def overruled(ref, when):
        return current is not None and ref in current.ids and when is not None and when <= current.covers
    kept = {c[0] for c in bulletin_cancels if overruled(c[0], c[2])}
    bulletin_cancels = [c for c in bulletin_cancels if not overruled(c[0], c[2])]

    # DURUM 1 cozumu (2. tur): cancels referansi JSON'da mevcutsa o kayit
    # status:"cancelled" + cancelled_by:"<bu notice id>" olur. (K2/S1 + S9)
    by_id = {n["id"]: n for n in notices}
    for n in notices:
        for ref in n.get("cancels", []):
            tgt = by_id.get(ref)
            if overruled(ref, published[n["id"]]):
                kept.add(ref)
            elif tgt is not None and tgt.get("cancelled_by") != "self":
                tgt["status"] = "cancelled"
                tgt["cancelled_by"] = n["id"]
    if kept:
        warnings.append(f"Kept, on the in-force list although a bulletin cancels them: {', '.join(sorted(kept))}")

    # Son sozu T&P'nin kendi iptal zinciri soyler (hangi notice'in yeniledigi bilgisi korunur).
    n_bulletin = apply_bulletin_cancellations(notices, bulletin_cancels, datetime.now(timezone.utc).date())
    print(f"Bultenlerdeki diger iptaller: {n_bulletin}")

    # Liste en son uygulanir: once bilinen iptal nedeni (yenileyen notice, chart withdrawn) yazilmis olsun.
    n_inforce_drop = n_inforce_exempt = 0
    if current:
        kinds = {}
        for ref, kind, effective, _ in bulletin_cancels:
            if effective and effective <= current.covers:
                kinds.setdefault(ref, set()).add(kind)
        withdrawn = {ref for ref, k in kinds.items() if k == {'withdrawal'}}
        n_inforce_drop, n_inforce_exempt = apply_inforce(
            notices, published, current.ids, current.date, current.covers, withdrawn)

    add_shapes(notices)

    warnings += old_bulletin(newest_weekly, datetime.now(timezone.utc).date())
    result = build_result(notices, newest_weekly, current.date if current else None, warnings)

    before = _present_data()
    problems = check_result(result, before)
    if problems:
        raise SystemExit(f"::error::Data not written: {'; '.join(problems[:5])}")
    if same_content(result, before, datetime.now(timezone.utc)):
        print("Yeni bir sey yok, veri dosyasi degismedi.")
    else:
        with open(JSON_PATH + ".new", "w", encoding="utf-8") as f:  # yarim yazilmis dosya yerine gecmesin
            json.dump(result, f, ensure_ascii=False, indent=2)
        os.replace(JSON_PATH + ".new", JSON_PATH)

    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] İŞLEM TAMAMLANDI!")
    print(f"Toplam T&P İlanı: {len(notices)}")
    with_c = sum(1 for n in notices if n['has_coordinates'])
    print(f"Haritada Gösterilebilecek İlanlar: {with_c}")
    n_act = sum(1 for n in notices if n.get('status') == 'active')
    n_can = sum(1 for n in notices if n.get('status') == 'cancelled')
    n_cancels = sum(1 for n in notices if n.get('cancels'))
    print(f"Aktif: {n_act} / Iptal: {n_can} / cancels dolu: {n_cancels}")
    if current:
        print(f"In-force ({current.date}, {current.name}): listede {len(current.ids)}, dusen: {n_inforce_drop}, muaf: {n_inforce_exempt}")
    for w in warnings:
        print(f"::warning::{w}")  # GitHub Actions bunu isin ozetinde sari uyari olarak gosterir

if __name__ == "__main__":
    process_pdfs()
