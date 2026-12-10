from datetime import datetime
import io
import json
import os
import re
import tempfile
import pandas as pd
from pypdf import PdfReader
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="Mehmet Akif İnan Ortaokulu - 5-8. Sınıf Deneme Takip Sistemi",
    page_icon="📊",
    layout="wide",
)

# Streamlit arayüz rozet/menü öğelerini gizleme (WebView uyumlu)
st.markdown(
    """
    <style>
    [data-testid="stStatusWidget"],
    .stDeployButton,
    #MainMenu {
        display: none !important;
        visibility: hidden !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Destekleyen WebView / tarayıcılarda ekranı açık tutma denemesi
components.html(
    """
    <script>
    async function keepAwake() {
      try {
        if ('wakeLock' in navigator && document.visibilityState === 'visible') {
          await navigator.wakeLock.request('screen');
        }
      } catch (e) {}
    }
    keepAwake();
    document.addEventListener('visibilitychange', keepAwake);
    </script>
    """,
    height=0,
)

DB_PATH = "deneme_veritabani.json"

# PDF'teki 18 ders sütunu (6 ders x D/Y/Net) ve puan/net sonrası sütun sırası:
# Sınıf Sıra -> Okul Sıra -> İlçe Sıra -> İl Sıra -> Genel Sıra
VARSAYILAN_EK_SUTUN_ADLARI = {
    "sutun_19": "Toplam Doğru",
    "sutun_20": "Toplam Yanlış",
    "sutun_21": "Toplam Net",
    "sutun_22": "Puan",
    "sutun_23": "Sınıf Sıra",
    "sutun_24": "Okul Sıra",
    "sutun_25": "İlçe Sıra",
    "sutun_26": "İl Sıra",
    "sutun_27": "Genel Sıra",
}


# ---------------------------------------------------------
# VERİTABANI İŞLEMLERİ (Atomik JSON Kayıt & Okuma)
# ---------------------------------------------------------
def load_db() -> dict:
  if not os.path.exists(DB_PATH):
    return {"ogrenciler": {}, "denemeler": {}}
  try:
    with open(DB_PATH, "r", encoding="utf-8") as f:
      data = json.load(f)
      data.setdefault("ogrenciler", {})
      data.setdefault("denemeler", {})
      return data
  except Exception:
    return {"ogrenciler": {}, "denemeler": {}}


def save_db(db: dict) -> None:
  dir_name = os.path.dirname(os.path.abspath(DB_PATH))
  with tempfile.NamedTemporaryFile(
      "w", dir=dir_name, delete=False, encoding="utf-8"
  ) as tmp:
    json.dump(db, tmp, ensure_ascii=False, indent=2)
    temp_name = tmp.name
  os.replace(temp_name, DB_PATH)


def deneme_sil(db: dict, deneme_adi: str) -> tuple[dict, int]:
  """Belirtilen denemeyi arşivden ve tüm öğrenci kayıtlarından siler."""
  denemeler = db.setdefault("denemeler", {})
  ogrenciler = db.setdefault("ogrenciler", {})

  silinen_ogrenci_kaydi = 0
  for ogr in ogrenciler.values():
    ogr_denemeleri = ogr.get("denemeler", {})
    if deneme_adi in ogr_denemeleri:
      del ogr_denemeleri[deneme_adi]
      silinen_ogrenci_kaydi += 1

  if deneme_adi in denemeler:
    del denemeler[deneme_adi]

  return db, silinen_ogrenci_kaydi


# ---------------------------------------------------------
# NORMALİZASYON & ANAHTAR OLUŞTURMA (5, 6, 7, 8. SINIFLAR)
# ---------------------------------------------------------
def normalize_sinif(sinif_str: str) -> str:
  s = re.sub(r"\s+", "", (sinif_str or "").upper())
  m = re.match(r"^([5-8])-?([A-ZÇĞİÖŞÜ]+)$", s)
  if m:
    return f"{m.group(1)}-{m.group(2)}"
  m_genel = re.match(r"^(\d{1,2})-?([A-ZÇĞİÖŞÜ]+)$", s)
  if m_genel:
    return f"{m_genel.group(1)}-{m_genel.group(2)}"
  return s


def get_kademe(sinif_str: str) -> str:
  norm = normalize_sinif(sinif_str)
  m = re.match(r"^(\d+)-", norm)
  return f"{m.group(1)}. Sınıf" if m else "Diğer"


def normalize_no(no_val) -> str:
  return str(no_val).strip()


def make_student_key(sinif: str, okul_no: str) -> str:
  return f"{normalize_sinif(sinif)}::{normalize_no(okul_no)}"


def tr_to_float(val_str: str):
  if val_str is None:
    return None
  cleaned = str(val_str).strip().replace(",", ".")
  try:
    return float(cleaned)
  except ValueError:
    return None


def guzel_sutun_adi(ham_anahtar: str) -> str:
  if ham_anahtar in VARSAYILAN_EK_SUTUN_ADLARI:
    return VARSAYILAN_EK_SUTUN_ADLARI[ham_anahtar]
  return ham_anahtar


def detect_header_labels(full_lines: list[str]) -> list[str]:
  header_candidates = []
  for line in full_lines[:25]:
    upper = line.upper()
    if any(
        k in upper
        for k in [
            "PUAN",
            "GENEL",
            "İLÇE",
            "OKUL",
            "SINIF",
            "TOPLAM",
            "SIRA",
            "DERECE",
        ]
    ):
      if not re.match(r"^\d+\s", line):
        header_candidates.append(line)

  if not header_candidates:
    return []

  birlesik_baslik = " ".join(header_candidates).upper()
  bilinen_etiketler = [
      ("TOPLAM DOĞRU", r"TOPLAM\s*(?:DOĞRU|D)\b"),
      ("TOPLAM YANLIŞ", r"TOPLAM\s*(?:YANLIŞ|Y)\b"),
      ("TOPLAM NET", r"TOPLAM\s*NET\b"),
      ("PUAN", r"(?:LGS\s*)?PUAN(?:I)?\b"),
      ("SINIF SIRA", r"SINIF\s*(?:SIRA|DERECE)?\b"),
      ("OKUL SIRA", r"OKUL\s*(?:SIRA|DERECE)?\b"),
      ("İLÇE SIRA", r"İLÇE\s*(?:SIRA|DERECE)?\b"),
      ("İL SIRA", r"\bİL\s*(?:SIRA|DERECE)?\b"),
      ("GENEL SIRA", r"GENEL\s*(?:SIRA|DERECE)?\b"),
      ("YÜZDELİK DİLİM", r"YÜZDELİK(?:\s*DİLİM)?\b"),
  ]

  bulunanlar = []
  for okunur_ad, desen in bilinen_etiketler:
    m = re.search(desen, birlesik_baslik)
    if m:
      bulunanlar.append((m.start(), okunur_ad))

  bulunanlar.sort(key=lambda x: x[0])
  return [ad.title() for _, ad in bulunanlar]


def extract_tum_degerler(
    nums_raw: list[str], detected_headers: list[str] = None
) -> dict:
  ders_adlari = [
      "Türkçe",
      "İnkılap Tarihi",
      "Din Kültürü",
      "Yabancı Dil",
      "Matematik",
      "Fen Bilimleri",
  ]
  dersler = {}
  used_indices = set()

  if len(nums_raw) >= 18:
    for i, ders in enumerate(ders_adlari):
      idx_d, idx_y, idx_n = i * 3, i * 3 + 1, i * 3 + 2
      d_val = tr_to_float(nums_raw[idx_d])
      y_val = tr_to_float(nums_raw[idx_y])
      n_val = tr_to_float(nums_raw[idx_n])

      if d_val is not None and y_val is not None and n_val is not None:
        d_int = int(d_val) if d_val.is_integer() else d_val
        y_int = int(y_val) if y_val.is_integer() else y_val
        n_round = round(n_val, 2)
        toplam_soru = (
            d_int + y_int
            if isinstance(d_int, int) and isinstance(y_int, int)
            else 0
        )
        basari_yuzde = (
            round((n_round / toplam_soru) * 100, 1)
            if toplam_soru > 0
            else None
        )

        dersler[ders] = {
            "D": d_int,
            "Y": y_int,
            "Net": n_round,
            "Basari_Yuzde": basari_yuzde,
        }
        used_indices.update([idx_d, idx_y, idx_n])

  puan = None
  for idx in range(len(nums_raw) - 1, -1, -1):
    if idx in used_indices:
      continue
    raw = nums_raw[idx]
    val = tr_to_float(raw)
    if val is not None and 100.0 <= val <= 500.0 and ("," in raw or "." in raw):
      puan = round(val, 3)
      used_indices.add(idx)
      break

  toplam_net = None
  net_idx = None
  for idx, raw in enumerate(nums_raw):
    if idx in used_indices:
      continue
    val = tr_to_float(raw)
    if val is not None and 0.0 <= val <= 105.0 and ("," in raw or "." in raw):
      if toplam_net is None or val >= toplam_net:
        toplam_net = round(val, 2)
        net_idx = idx

  if net_idx is not None:
    used_indices.add(net_idx)

  toplam_dogru = (
      sum(
          d["D"]
          for d in dersler.values()
          if isinstance(d.get("D"), (int, float))
      )
      if dersler
      else None
  )
  toplam_yanlis = (
      sum(
          d["Y"]
          for d in dersler.values()
          if isinstance(d.get("Y"), (int, float))
      )
      if dersler
      else None
  )

  kalan_basliklar = [
      h
      for h in (detected_headers or [])
      if h.upper() not in {"TOPLAM NET", "PUAN", "PUANI", "LGS PUANI"}
  ]

  diger_sayilar = {}
  kalan_sayac = 0
  for idx, raw in enumerate(nums_raw):
    if idx not in used_indices:
      val = tr_to_float(raw)
      if val is not None and val.is_integer():
        val = int(val)

      varsayilan_key = f"sutun_{idx + 1}"
      if varsayilan_key in VARSAYILAN_EK_SUTUN_ADLARI:
        etiket = VARSAYILAN_EK_SUTUN_ADLARI[varsayilan_key]
      elif kalan_sayac < len(kalan_basliklar):
        etiket = kalan_basliklar[kalan_sayac]
      else:
        etiket = f"Ek Sütun {idx + 1}"

      if etiket in diger_sayilar:
        etiket = f"{etiket} ({idx + 1})"

      diger_sayilar[etiket] = val if val is not None else raw
      kalan_sayac += 1

  return {
      "toplam_dogru": toplam_dogru,
      "toplam_yanlis": toplam_yanlis,
      "toplam_net": toplam_net,
      "puan": puan,
      "dersler": dersler,
      "ek_degerler": diger_sayilar,
      "tum_sayilar_sirali": [tr_to_float(x) for x in nums_raw],
  }


# ---------------------------------------------------------
# ÖNBELLEKLİ PDF AYRIŞTIRICI
# ---------------------------------------------------------
@st.cache_data(show_spinner=False)
def parse_deneme_pdf_cached(file_bytes: bytes, file_name: str):
  reader = PdfReader(io.BytesIO(file_bytes))
  full_lines = []
  detected_exam_name = ""

  for page in reader.pages:
    text = page.extract_text() or ""
    if not text.strip():
      continue
    for raw_line in text.splitlines():
      line = " ".join(raw_line.split()).strip()
      if not line:
        continue
      full_lines.append(line)
      if not detected_exam_name and (
          "İZLEME" in line.upper()
          or "DENEME" in line.upper()
          or "SINAV" in line.upper()
      ):
        if (
            len(line) < 80
            and not re.match(r"^\d+\s", line)
            and "İL İLÇE OKUL" not in line.upper()
        ):
          detected_exam_name = line

  if not detected_exam_name:
    detected_exam_name = os.path.splitext(file_name)[0]

  detected_headers = detect_header_labels(full_lines)
  students_map = {}

  pattern_1 = re.compile(
      r"^(?P<sira>\d{1,3})\s+"
      r"(?P<okul_no>\d{1,6})\s+"
      r"(?P<ad_soyad>[A-ZÇĞİÖŞÜa-zçğıöşü\s\.]+?)\s+"
      r"(?P<sinif>[5-8]\s*-\s*[A-ZÇĞİÖŞÜa-zçğıöşü]{1,3})\s+"
      r"(?P<rest>.+)$"
  )

  pattern_2 = re.compile(
      r"^(?P<sira>\d{1,3})\s+"
      r"(?P<sinif>[5-8]\s*-\s*[A-ZÇĞİÖŞÜa-zçğıöşü]{1,3})\s+"
      r"(?P<okul_no>\d{1,6})\s+"
      r"(?P<ad_soyad>[A-ZÇĞİÖŞÜa-zçğıöşü\s\.]+?)\s+"
      r"(?P<rest>.+)$"
  )

  for line in full_lines:
    m = pattern_1.match(line) or pattern_2.match(line)
    if not m:
      continue

    sinif = normalize_sinif(m.group("sinif"))
    okul_no = normalize_no(m.group("okul_no"))
    ad_soyad = " ".join(m.group("ad_soyad").split()).upper()
    rest = m.group("rest")

    nums_raw = re.findall(r"-?\d+(?:[.,]\d+)?", rest)
    if len(nums_raw) < 2:
      continue

    degerler = extract_tum_degerler(nums_raw, detected_headers)
    key = make_student_key(sinif, okul_no)

    kayit = {
        "sinif": sinif,
        "kademe": get_kademe(sinif),
        "okul_no": okul_no,
        "ad_soyad": ad_soyad,
        "toplam_dogru": degerler["toplam_dogru"],
        "toplam_yanlis": degerler["toplam_yanlis"],
        "toplam_net": degerler["toplam_net"],
        "puan": degerler["puan"],
        "dersler": degerler["dersler"],
        "ek_degerler": degerler["ek_degerler"],
        "tum_sayilar_sirali": degerler["tum_sayilar_sirali"],
        "ham_satir": line,
    }

    if key not in students_map or (
        kayit["puan"] is not None and students_map[key].get("puan") is None
    ):
      students_map[key] = kayit

  return detected_exam_name, list(students_map.values())


def benzersiz_deneme_adi_uret(base_name: str, mevcut_denemeler: dict) -> str:
  if base_name not in mevcut_denemeler:
    return base_name
  sayac = 2
  while f"{base_name} ({sayac})" in mevcut_denemeler:
    sayac += 1
  return f"{base_name} ({sayac})"


# ---------------------------------------------------------
# OTOMATİK ÖĞRENCİ OLUŞTURMA & DENEME AKTARMA MOTORU
# ---------------------------------------------------------
def aktar_deneme_sonuclari(
    db: dict,
    deneme_adi: str,
    deneme_tarihi: str,
    parsed_rows: list[dict],
    mevcut_isim_guncelle: bool = False,
    uzerine_yaz: bool = False,
) -> tuple[dict, dict, str]:
  ogrenciler = db.setdefault("ogrenciler", {})
  denemeler = db.setdefault("denemeler", {})

  kaydedilecek_ad = deneme_adi.strip()
  if not uzerine_yaz and kaydedilecek_ad in denemeler:
    kaydedilecek_ad = benzersiz_deneme_adi_uret(kaydedilecek_ad, denemeler)

  yeni_ogrenci_sayisi = 0
  mevcut_ogrenci_sayisi = 0
  aktarilan_sonuc_sayisi = 0
  hatali_satirlar = []
  kademe_dagilimi = {}

  for idx, row in enumerate(parsed_rows, start=1):
    sinif = normalize_sinif(row.get("sinif", ""))
    okul_no = normalize_no(row.get("okul_no", ""))
    ad_soyad = " ".join((row.get("ad_soyad") or "").split()).upper()

    if not sinif or not okul_no:
      hatali_satirlar.append(
          {"satir": idx, "sebep": "Sınıf veya Okul No eksik", "veri": row}
      )
      continue

    kademe = get_kademe(sinif)
    kademe_dagilimi[kademe] = kademe_dagilimi.get(kademe, 0) + 1
    key = make_student_key(sinif, okul_no)

    if key not in ogrenciler:
      ogrenciler[key] = {
          "sinif": sinif,
          "kademe": kademe,
          "okul_no": okul_no,
          "ad_soyad": ad_soyad if ad_soyad else f"ÖĞRENCİ {okul_no}",
          "olusturulma_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M"),
          "denemeler": {},
      }
      yeni_ogrenci_sayisi += 1
    else:
      mevcut_ogrenci_sayisi += 1
      ogrenciler[key]["kademe"] = kademe
      if mevcut_isim_guncelle and ad_soyad:
        ogrenciler[key]["ad_soyad"] = ad_soyad

    ogrenciler[key]["denemeler"][kaydedilecek_ad] = {
        "deneme_adi": kaydedilecek_ad,
        "tarih": deneme_tarihi,
        "kayit_zamani": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "toplam_dogru": row.get("toplam_dogru"),
        "toplam_yanlis": row.get("toplam_yanlis"),
        "toplam_net": row.get("toplam_net"),
        "puan": row.get("puan"),
        "dersler": row.get("dersler", {}),
        "ek_degerler": row.get("ek_degerler", {}),
        "tum_sayilar_sirali": row.get("tum_sayilar_sirali", []),
        "ham_satir": row.get("ham_satir", ""),
    }
    aktarilan_sonuc_sayisi += 1

  denemeler[kaydedilecek_ad] = {
      "tarih": deneme_tarihi,
      "katilimci_sayisi": aktarilan_sonuc_sayisi,
      "kademe_dagilimi": kademe_dagilimi,
      "aktarim_zamani": datetime.now().strftime("%Y-%m-%d %H:%M"),
  }

  ozet = {
      "yeni_ogrenci": yeni_ogrenci_sayisi,
      "mevcut_ogrenci": mevcut_ogrenci_sayisi,
      "toplam_aktarilan": aktarilan_sonuc_sayisi,
      "kademe_dagilimi": kademe_dagilimi,
      "hatali_sayisi": len(hatali_satirlar),
      "hatali_satirlar": hatali_satirlar,
  }
  return db, ozet, kaydedilecek_ad


# ---------------------------------------------------------
# STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
st.title(
    "📊 Mehmet Akif İnan Ortaokulu — 5-8. Sınıf Deneme Takip Programı"
)
st.caption(
    "5, 6, 7 ve 8. sınıfların tüm deneme kayıtlarını saklayan, sınıf+okul"
    " no ile otomatik kayıt oluşturan ve öğrenci detaylarını tablo halinde"
    " sunan sistem"
)

db = load_db()

tab_aktar, tab_ogrenciler, tab_denemeler, tab_manuel = st.tabs([
    "📥 PDF Deneme Aktar (5-8. Sınıf)",
    "👨‍🎓 Öğrenci İnceleme & Tüm Kayıtları",
    "📚 Kayıtlı Denemeler & Silme",
    "➕ Manuel Öğrenci / Kayıt",
])

# =========================================================
# SEKME 1: PDF DENEME AKTARIMI
# =========================================================
with tab_aktar:
  st.subheader("PDF Sınav Sonuç Belgesini İçe Aktar (5, 6, 7 ve 8. Sınıflar)")
  uploaded_pdf = st.file_uploader(
      "Deneme sınavı sonuç PDF dosyasını seçin", type=["pdf"]
  )

  if uploaded_pdf is not None:
    file_bytes = uploaded_pdf.getvalue()
    with st.spinner("PDF okunuyor ve öğrenci satırları ayrıştırılıyor..."):
      varsayilan_ad, parsed_rows = parse_deneme_pdf_cached(
          file_bytes, uploaded_pdf.name
      )

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
      deneme_adi = st.text_input("Deneme Sınavı Adı", value=varsayilan_ad)
    with col2:
      deneme_tarihi = st.date_input("Sınav Tarihi", value=datetime.today())
    with col3:
      mevcut_isim_guncelle = st.checkbox(
          "Kayıtlı öğrenci adını PDF'ten güncelle", value=False
      )

    ayni_ad_var_mi = deneme_adi.strip() in db.get("denemeler", {})
    uzerine_yaz_onay = False
    if ayni_ad_var_mi and deneme_adi.strip():
      st.warning(
          f"**'{deneme_adi.strip()}'** adında bir deneme zaten kayıtlı. Eski"
          " kaydın silinmemesi için varsayılan olarak **yeni adla (ör. `(2)`)**"
          " kaydedilecektir; isterseniz aşağıdan üzerine yazmayı seçebilirsiniz."
      )
      uzerine_yaz_onay = st.checkbox(
          "Mevcut aynı isimli denemenin üzerine yaz", value=False
      )

    if not parsed_rows:
      st.error(
          "PDF içerisinde 5-8. sınıflara ait standart öğrenci satırı"
          " bulunamadı. Dosya metin tabanlı değil (taranmış görsel) olabilir."
      )
    else:
      kademe_filtre_secenekleri = ["Tümü"] + sorted(
          {get_kademe(r["sinif"]) for r in parsed_rows}
      )
      secilen_onizleme_kademe = st.selectbox(
          "Önizleme Kademe Filtresi", kademe_filtre_secenekleri
      )

      preview_data = []
      yeni_sayac = 0
      mevcut_sayac = 0

      for r in parsed_rows:
        key = make_student_key(r["sinif"], r["okul_no"])
        if key in db["ogrenciler"]:
          mevcut_sayac += 1
          durum = "✅ Mevcut Kayıt (Deneme Eklenecek)"
        else:
          yeni_sayac += 1
          durum = "🆕 Kaydı Yok (Otomatik Oluşturulacak)"

        kademe = get_kademe(r["sinif"])
        if (
            secilen_onizleme_kademe != "Tümü"
            and kademe != secilen_onizleme_kademe
        ):
          continue

        preview_data.append({
            "Kademe": kademe,
            "Kayıt Durumu": durum,
            "Sınıf": r["sinif"],
            "Okul No": (
                int(r["okul_no"]) if r["okul_no"].isdigit() else r["okul_no"]
            ),
            "Ad Soyad": r["ad_soyad"],
            "Toplam D": r.get("toplam_dogru"),
            "Toplam Y": r.get("toplam_yanlis"),
            "Toplam Net": r.get("toplam_net"),
            "Puan": r.get("puan"),
        })

      df_preview = pd.DataFrame(preview_data).sort_values(
          by=["Sınıf", "Okul No"]
      )

      m1, m2, m3 = st.columns(3)
      m1.metric("Toplam Tespit Edilen Öğrenci", len(parsed_rows))
      m2.metric("Otomatik Oluşturulacak Yeni Öğrenci", yeni_sayac)
      m3.metric("Sistemde Kayıtlı Öğrenci", mevcut_sayac)

      st.markdown("#### Aktarım Önizlemesi")
      st.dataframe(df_preview, use_container_width=True, hide_index=True)

      if st.button(
          "🚀 Tüm Sınıfların Sonuçlarını Aktar ve Eksik Öğrencileri Oluştur",
          type="primary",
          use_container_width=True,
      ):
        if not deneme_adi.strip():
          st.warning("Lütfen geçerli bir deneme adı girin.")
        else:
          db, ozet, son_deneme_adi = aktar_deneme_sonuclari(
              db=db,
              deneme_adi=deneme_adi.strip(),
              deneme_tarihi=deneme_tarihi.strftime("%Y-%m-%d"),
              parsed_rows=parsed_rows,
              mevcut_isim_guncelle=mevcut_isim_guncelle,
              uzerine_yaz=uzerine_yaz_onay,
          )
          save_db(db)
          dagilim_metni = ", ".join(
              f"{k}: {v}" for k, v in ozet["kademe_dagilimi"].items()
          )
          st.success(
              f"**'{son_deneme_adi}'** olarak aktarım tamamlandı"
              f" ({dagilim_metni}). **{ozet['yeni_ogrenci']}** yeni öğrenci"
              " eklendi, "
              f"**{ozet['mevcut_ogrenci']}** mevcut öğrenci eşleştirildi,"
              f" toplam **{ozet['toplam_aktarilan']}** sonuç kaydedildi."
          )
          st.rerun()

# =========================================================
# SEKME 2: HER ÖĞRENCİYE BAKMA & TÜM DENEME KAYITLARI
# =========================================================
with tab_ogrenciler:
  st.subheader("Öğrenci Bazlı Deneme Geçmişi İnceleme (5–8. Sınıflar)")
  ogrenciler = db.get("ogrenciler", {})

  if not ogrenciler:
    st.info(
        "Henüz kayıtlı öğrenci bulunmuyor. 'PDF Deneme Aktar' sekmesinden ilk"
        " sınavı yükleyebilirsiniz."
    )
  else:
    f_col1, f_col2, f_col3 = st.columns([1, 1, 2])
    with f_col1:
      kademeler = ["Tümü"] + sorted(
          {get_kademe(v["sinif"]) for v in ogrenciler.values()}
      )
      secilen_kademe = st.selectbox("Kademe Filtrele", kademeler)
    with f_col2:
      sinif_kaynak = [
          v["sinif"]
          for v in ogrenciler.values()
          if secilen_kademe == "Tümü" or get_kademe(v["sinif"]) == secilen_kademe
      ]
      siniflar = sorted(set(sinif_kaynak))
      secilen_sinif = st.selectbox("Şube Filtrele", ["Tümü"] + siniflar)
    with f_col3:
      arama_metni = st.text_input(
          "Öğrenci Ara (Ad Soyad veya Okul No)", placeholder="Örn: 145 veya Ahmet"
      )

    liste_rows = []
    for key, ogr in ogrenciler.items():
      ogr_kademe = get_kademe(ogr["sinif"])
      if secilen_kademe != "Tümü" and ogr_kademe != secilen_kademe:
        continue
      if secilen_sinif != "Tümü" and ogr["sinif"] != secilen_sinif:
        continue
      if arama_metni.strip():
        q = arama_metni.strip().lower()
        if (
            q not in str(ogr["ad_soyad"]).lower()
            and q not in str(ogr["okul_no"]).lower()
        ):
          continue

      deneme_sayisi = len(ogr.get("denemeler", {}))
      son_net = None
      son_puan = None
      if deneme_sayisi > 0:
        son_deneme_adi = list(ogr["denemeler"].keys())[-1]
        son_net = ogr["denemeler"][son_deneme_adi].get("toplam_net")
        son_puan = ogr["denemeler"][son_deneme_adi].get("puan")

      liste_rows.append({
          "Anahtar": key,
          "Kademe": ogr_kademe,
          "Sınıf": ogr["sinif"],
          "Okul No": (
              int(ogr["okul_no"])
              if str(ogr["okul_no"]).isdigit()
              else ogr["okul_no"]
          ),
          "Ad Soyad": ogr["ad_soyad"],
          "Kayıtlı Deneme": deneme_sayisi,
          "Son Net": son_net,
          "Son Puan": son_puan,
      })

    if not liste_rows:
      st.warning("Filtreye uygun öğrenci bulunamadı.")
    else:
      df_ogr = pd.DataFrame(liste_rows).sort_values(by=["Sınıf", "Okul No"])
      st.dataframe(
          df_ogr.drop(columns=["Anahtar"]),
          use_container_width=True,
          hide_index=True,
      )

      st.divider()
      secenekler = {
          f"{row['Sınıf']} | No: {row['Okul No']} | {row['Ad Soyad']} ({row['Kayıtlı Deneme']} Deneme)": (
              row["Anahtar"]
          )
          for _, row in df_ogr.iterrows()
      }
      secilen_etiket = st.selectbox(
          "İncelemek İstediğiniz Öğrenciyi Seçin", list(secenekler.keys())
      )

      if secilen_etiket:
        secilen_ogr = ogrenciler[secenekler[secilen_etiket]]
        ogr_denemeleri = secilen_ogr.get("denemeler", {})

        st.markdown(
            f"### {secilen_ogr['ad_soyad']} — `{secilen_ogr['sinif']}` | Okul"
            f" No: `{secilen_ogr['okul_no']}`"
        )

        if not ogr_denemeleri:
          st.warning("Bu öğrenciye ait kayıtlı deneme bulunmuyor.")
        else:
          gecmis_rows = []
          for d_
