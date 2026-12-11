from datetime import datetime
import html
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

# Streamlit arayüz rozet/menü öğelerini gizleme ve yatay yazdırma (@media print) düzeni
st.markdown(
    """
    <style>
    [data-testid="stStatusWidget"],
    .stDeployButton,
    #MainMenu {
        display: none !important;
        visibility: hidden !important;
    }

    @media print {
        @page {
            size: A4 landscape;
            margin: 10mm;
        }
        [data-testid="stSidebar"],
        [data-testid="stHeader"],
        [data-testid="stToolbar"],
        [data-testid="stDecoration"],
        [data-testid="stStatusWidget"],
        .stDeployButton,
        #MainMenu,
        button,
        .stButton,
        .stSelectbox,
        .stRadio,
        .stTextInput,
        .stDateInput,
        .stCheckbox,
        [data-testid="stTabs"],
        .no-print {
            display: none !important;
            visibility: hidden !important;
        }
        .main .block-container {
            padding: 0 !important;
            margin: 0 !important;
            max-width: 100% !important;
        }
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

SIRA_SUTUN_SIRASI = [
    "Sınıf Sıra",
    "Okul Sıra",
    "İlçe Sıra",
    "İl Sıra",
    "Genel Sıra",
]

DERS_LISTESI = [
    "Türkçe",
    "İnkılap Tarihi",
    "Din Kültürü",
    "Yabancı Dil",
    "Matematik",
    "Fen Bilimleri",
]


# ---------------------------------------------------------
# YAZDIRMA YARDIMCI FONKSİYONLARI (YATAY A4 DÜZENİ)
# ---------------------------------------------------------
def df_to_html_table(df: pd.DataFrame) -> str:
  if df is None or df.empty:
    return "<p>Kayıt bulunamadı.</p>"
  temiz_df = df.fillna("-")
  headers = []
  for col in temiz_df.columns:
    col_str = str(col)
    cls = (
        ' class="col-uzun"'
        if col_str in {
            "Deneme Adı",
            "Ad Soyad",
            "Düşen Dersler",
            "Yükselen Dersler",
        }
        else ""
    )
    headers.append(f"<th{cls}>{html.escape(col_str)}</th>")

  rows_html = []
  for _, row in temiz_df.iterrows():
    cells = []
    for col in temiz_df.columns:
      col_str = str(col)
      cls = (
          ' class="col-uzun"'
          if col_str in {
              "Deneme Adı",
              "Ad Soyad",
              "Düşen Dersler",
              "Yükselen Dersler",
          }
          else ""
      )
      cells.append(f"<td{cls}>{html.escape(str(row[col]))}</td>")
    rows_html.append(f"<tr>{''.join(cells)}</tr>")

  return (
      '<table class="yazdir-tablo">'
      f"<thead><tr>{''.join(headers)}</tr></thead>"
      f"<tbody>{''.join(rows_html)}</tbody>"
      "</table>"
  )


def rapor_tam_belge_olustur(icerik_html: str) -> str:
  return (
      "<!DOCTYPE html>"
      '<html lang="tr">'
      "<head>"
      '<meta charset="utf-8">'
      "<title>Deneme Raporu</title>"
      "<style>"
      "@page { size: A4 landscape; margin: 10mm; }"
      "body { font-family: Arial, sans-serif; color: #111827; background:"
      " #ffffff; margin: 0; padding: 0; }"
      ".yazdir-baslik-satiri { display: flex; justify-content:"
      " space-between; align-items: baseline; border-bottom: 2px solid"
      " #1f2937; padding-bottom: 6px; margin-bottom: 10px; }"
      ".yazdir-baslik-satiri h3 { margin: 0 0 3px 0; font-size: 16px; }"
      ".yazdir-ozet-grid { display: grid; grid-template-columns:"
      " repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; margin: 10px 0 12px"
      " 0; }"
      ".yazdir-kart { border: 1px solid #d1d5db; border-radius: 6px; padding:"
      " 8px 10px; background-color: #f9fafb; }"
      ".yazdir-kart-baslik { font-size: 10px; color: #4b5563; margin-bottom:"
      " 2px; }"
      ".yazdir-kart-deger { font-size: 15px; font-weight: 700; color:"
      " #111827; }"
      "h4 { margin: 10px 0 5px 0; font-size: 13px; }"
      ".yazdir-tablo { width: 100%; border-collapse: collapse; margin-top:"
      " 4px; margin-bottom: 12px; font-size: 10px; }"
      ".yazdir-tablo th, .yazdir-tablo td { border: 1px solid #d1d5db;"
      " padding: 4px 5px; text-align: left; white-space: nowrap; }"
      ".yazdir-tablo th.col-uzun, .yazdir-tablo td.col-uzun { max-width:"
      " 220px; white-space: normal; word-break: break-word; }"
      ".yazdir-tablo th { background-color: #f3f4f6; font-weight: 600; }"
      "</style>"
      "</head>"
      "<body>"
      f"{icerik_html}"
      "</body>"
      "</html>"
  )


def yazdir_rapor_butonu_goster(
    rapor_icerik_html: str | None = None, anahtar_ek: str = ""
):
  """Seçili raporu yatay A4 düzeninde temiz bir iframe üzerinden yazdırır ve HTML olarak indirir."""
  if not rapor_icerik_html:
    return

  st.markdown('<div class="no-print">', unsafe_allow_html=True)
  tam_belge = rapor_tam_belge_olustur(rapor_icerik_html)
  encoded_doc = json.dumps(tam_belge)

  col_btn, col_dl = st.columns([1, 1])
  with col_btn:
    components.html(
        f"""
            <button id="print_{anahtar_ek}" type="button" style="
                background-color:#2563eb;
                color:#ffffff;
                border:none;
                border-radius:8px;
                padding:8px 14px;
                font-size:13px;
                font-weight:600;
                cursor:pointer;
                width:100%;
            ">🖨️ Yatay Yazdır / PDF Kaydet</button>
            <script>
            (function() {{
                const btn = document.getElementById("print_{anahtar_ek}");
                if (!btn) return;
                btn.addEventListener("click", function() {{
                    const docHtml = {encoded_doc};
                    const iframe = document.createElement("iframe");
                    iframe.style.position = "fixed";
                    iframe.style.right = "0";
                    iframe.style.bottom = "0";
                    iframe.style.width = "0";
                    iframe.style.height = "0";
                    iframe.style.border = "0";
                    document.body.appendChild(iframe);
                    const idoc = iframe.contentWindow.document;
                    idoc.open();
                    idoc.write(docHtml);
                    idoc.close();
                    setTimeout(function() {{
                        iframe.contentWindow.focus();
                        iframe.contentWindow.print();
                        setTimeout(function() {{ iframe.remove(); }}, 1000);
                    }}, 250);
                }});
            }})();
            </script>
            """,
        height=46,
    )

  with col_dl:
    st.download_button(
        label="📄 Yatay HTML Rapor İndir",
        data=tam_belge.encode("utf-8"),
        file_name=f"deneme_raporu_{anahtar_ek}.html",
        mime="text/html",
        key=f"dl_{anahtar_ek}",
        use_container_width=True,
    )
  st.markdown("</div>", unsafe_allow_html=True)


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


def duzenli_ek_degerler(ek_degerler: dict) -> dict[str, object]:
  """
    Hem yeni kayıtları hem de daha önce farklı sıra etiketiyle kaydedilmiş
    5 sıralama değerini PDF'teki gerçek sıraya (Sınıf -> Okul -> İlçe -> İl -> Genel) göre düzenler.
    """
  if not isinstance(ek_degerler, dict) or not ek_degerler:
    return {}

  sira_etiket_seti = {
      "Sınıf Sıra",
      "Okul Sıra",
      "İlçe Sıra",
      "İl Sıra",
      "Genel Sıra",
      "sutun_23",
      "sutun_24",
      "sutun_25",
      "sutun_26",
      "sutun_27",
  }

  sira_degerleri = []
  diger_ogeler = []

  for k, v in ek_degerler.items():
    ad = guzel_sutun_adi(k)
    if ad in sira_etiket_seti:
      sira_degerleri.append(v)
    else:
      diger_ogeler.append((ad, v))

  sonuc: dict[str, object] = {}
  for ad, v in diger_ogeler:
    sonuc[ad] = v

  for idx, val in enumerate(sira_degerleri):
    etiket = (
        SIRA_SUTUN_SIRASI[idx]
        if idx < len(SIRA_SUTUN_SIRASI)
        else f"Sıra {idx + 1}"
    )
    if etiket in sonuc:
      etiket = f"{etiket} ({idx + 1})"
    sonuc[etiket] = val

  return sonuc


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
  dersler = {}
  used_indices = set()

  if len(nums_raw) >= 18:
    for i, ders in enumerate(DERS_LISTESI):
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
    " no ile otomatik kayıt oluşturan ve bireysel/sınıf raporları sunan sistem"
)

db = load_db()

tab_aktar, tab_ogrenciler, tab_denemeler, tab_raporlar, tab_manuel = st.tabs([
    "📥 PDF Deneme Aktar (5-8. Sınıf)",
    "👨‍🎓 Öğrenci İnceleme & Tüm Kayıtları",
    "📚 Kayıtlı Denemeler & Silme",
    "📈 Bireysel & Sınıf Raporları",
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
      kademeler = sorted({get_kademe(v["sinif"]) for v in ogrenciler.values()})
      secilen_kademe = st.selectbox("1. Sınıf Seçin", kademeler)
    with f_col2:
      sinif_kaynak = [
          v["sinif"]
          for v in ogrenciler.values()
          if get_kademe(v["sinif"]) == secilen_kademe
      ]
      siniflar = sorted(set(sinif_kaynak))
      secilen_sinif = st.selectbox("2. Şube Seçin", siniflar)
    with f_col3:
      arama_metni = st.text_input(
          "Öğrenci Ara (Ad Soyad veya Okul No)", placeholder="Örn: 145 veya Ahmet"
      )

    liste_rows = []
    for key, ogr in ogrenciler.items():
      if get_kademe(ogr["sinif"]) != secilen_kademe:
        continue
      if ogr["sinif"] != secilen_sinif:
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
          "Kademe": get_kademe(ogr["sinif"]),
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
          f"No: {row['Okul No']} | {row['Ad Soyad']} ({row['Kayıtlı Deneme']} Deneme)": (
              row["Anahtar"]
          )
          for _, row in df_ogr.iterrows()
      }
      secilen_etiket = st.selectbox(
          f"3. {secilen_sinif} Şubesinden Öğrenci Seçin",
          list(secenekler.keys()),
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
          for d_adi, d_veri in ogr_denemeleri.items():
            satir = {
                "Deneme Adı": d_adi,
                "Sınav Tarihi": d_veri.get("tarih", "-"),
                "Toplam D": d_veri.get("toplam_dogru"),
                "Toplam Y": d_veri.get("toplam_yanlis"),
                "Toplam Net": d_veri.get("toplam_net"),
                "Puan": d_veri.get("puan"),
            }
            for ders_adi, d_detay in d_veri.get("dersler", {}).items():
              satir[f"{ders_adi} D"] = d_detay.get("D")
              satir[f"{ders_adi} Y"] = d_detay.get("Y")
              satir[f"{ders_adi} Net"] = d_detay.get("Net")
              satir[f"{ders_adi} %"] = d_detay.get("Basari_Yuzde")

            for ek_k, ek_v in duzenli_ek_degerler(
                d_veri.get("ek_degerler", {})
            ).items():
              satir[ek_k] = ek_v

            gecmis_rows.append(satir)

          df_gecmis = pd.DataFrame(gecmis_rows)
          st.markdown("#### Girdiği Tüm Denemelerin Tablosu")
          st.dataframe(df_gecmis, use_container_width=True, hide_index=True)

          if len(df_gecmis) >= 1:
            g_col1, g_col2 = st.columns(2)
            with g_col1:
              st.markdown("**Denemelere Göre Toplam Net**")
              st.line_chart(df_gecmis.set_index("Deneme Adı")["Toplam Net"])
            with g_col2:
              st.markdown("**Denemelere Göre Puan**")
              st.line_chart(df_gecmis.set_index("Deneme Adı")["Puan"])

          st.markdown("#### 📋 Seçili Denemenin Ders ve Sıralama Tablosu")
          secilen_d_adi = st.selectbox(
              "Deneme Seçin",
              list(ogr_denemeleri.keys()),
              key="ogrenci_tek_deneme_select",
          )
          if secilen_d_adi:
            d_detay_veri = ogr_denemeleri[secilen_d_adi]

            t_dogru = d_detay_veri.get("toplam_dogru")
            t_yanlis = d_detay_veri.get("toplam_yanlis")
            t_net = d_detay_veri.get("toplam_net")
            t_puan = d_detay_veri.get("puan")

            om1, om2, om3, om4 = st.columns(4)
            om1.metric("Toplam Doğru", t_dogru if t_dogru is not None else "-")
            om2.metric(
                "Toplam Yanlış", t_yanlis if t_yanlis is not None else "-"
            )
            om3.metric("Toplam Net", t_net if t_net is not None else "-")
            om4.metric("Puan", t_puan if t_puan is not None else "-")

            ders_tablo_rows = []
            for ders_adi, bilgi in d_detay_veri.get("dersler", {}).items():
              ders_tablo_rows.append({
                  "Ders": ders_adi,
                  "Doğru (D)": bilgi.get("D"),
                  "Yanlış (Y)": bilgi.get("Y"),
                  "Net": bilgi.get("Net"),
                  "Başarı (%)": bilgi.get("Basari_Yuzde"),
              })

            if ders_tablo_rows:
              st.dataframe(
                  pd.DataFrame(ders_tablo_rows),
                  use_container_width=True,
                  hide_index=True,
              )

            ek_degerler = duzenli_ek_degerler(
                d_detay_veri.get("ek_degerler", {})
            )
            if ek_degerler:
              ek_rows = [
                  {"Sıralama / Alan": k, "Değer": v}
                  for k, v in ek_degerler.items()
              ]
              st.markdown("**Sıralama ve Toplam Değerleri**")
              st.dataframe(
                  pd.DataFrame(ek_rows), use_container_width=True, hide_index=True
              )

# =========================================================
# SEKME 3: KAYITLI DENEMELER ARŞİVİ & DENEME SİLME
# =========================================================
with tab_denemeler:
  st.subheader("Sistemde Kayıtlı Tüm Denemeler")
  denemeler = db.get("denemeler", {})
  ogrenciler = db.get("ogrenciler", {})

  if not denemeler:
    st.info("Henüz kayıtlı deneme bulunmuyor.")
  else:
    deneme_ozet_rows = []
    for d_adi, d_meta in denemeler.items():
      netler = []
      puanlar = []
      for ogr in ogrenciler.values():
        if d_adi in ogr.get("denemeler", {}):
          kayit = ogr["denemeler"][d_adi]
          if kayit.get("toplam_net") is not None:
            netler.append(kayit["toplam_net"])
          if kayit.get("puan") is not None:
            puanlar.append(kayit["puan"])

      k_dag = d_meta.get("kademe_dagilimi", {})
      k_ozet = (
          ", ".join(f"{k}: {v}" for k, v in sorted(k_dag.items()))
          if k_dag
          else "-"
      )

      deneme_ozet_rows.append({
          "Deneme Adı": d_adi,
          "Tarih": d_meta.get("tarih", "-"),
          "Sınıflar": k_ozet,
          "Kayıtlı Öğrenci": len(puanlar) if puanlar else len(netler),
          "Ortalama Net": round(sum(netler) / len(netler), 2) if netler else None,
          "Ortalama Puan": (
              round(sum(puanlar) / len(puanlar), 2) if puanlar else None
          ),
          "Aktarım Zamanı": d_meta.get("aktarim_zamani", "-"),
      })

    st.dataframe(
        pd.DataFrame(deneme_ozet_rows), use_container_width=True, hide_index=True
    )

    st.divider()
    st.markdown("#### 🗑️ Deneme Kaydı Sil")
    silinecek_deneme = st.selectbox(
        "Silmek İstediğiniz Denemeyi Seçin",
        list(denemeler.keys()),
        key="silinecek_deneme_select",
    )
    sil_onay = st.checkbox(
        f"**'{silinecek_deneme}'** denemesini arşivden ve tüm öğrencilerin"
        " kayıtlarından kalıcı olarak silmeyi onaylıyorum.",
        value=False,
    )
    if st.button("🗑️ Seçili Denemeyi Sil", type="secondary"):
      if not sil_onay:
        st.warning("Silme işleminden önce onay kutusunu işaretleyin.")
      else:
        db, silinen_sayi = deneme_sil(db, silinecek_deneme)
        save_db(db)
        st.success(
            f"**'{silinecek_deneme}'** denemesi silindi ({silinen_sayi}"
            " öğrenci kaydından kaldırıldı)."
        )
        st.rerun()

    st.divider()
    secilen_arsiv_deneme = st.selectbox(
        "Deneme Bazında Tüm Öğrenci Sonuçlarını Gör",
        list(denemeler.keys()),
        key="arsiv_deneme_select",
    )
    if secilen_arsiv_deneme:
      arsiv_kademe_sec = st.selectbox(
          "Arşiv Listesi Kademe Filtresi",
          ["Tümü", "5. Sınıf", "6. Sınıf", "7. Sınıf", "8. Sınıf"],
          key="arsiv_kademe_select",
      )
      d_ogrenci_rows = []
      for ogr in ogrenciler.values():
        ogr_kademe = get_kademe(ogr["sinif"])
        if arsiv_kademe_sec != "Tümü" and ogr_kademe != arsiv_kademe_sec:
          continue
        if secilen_arsiv_deneme in ogr.get("denemeler", {}):
          d_veri = ogr["denemeler"][secilen_arsiv_deneme]
          satir = {
              "Kademe": ogr_kademe,
              "Sınıf": ogr["sinif"],
              "Okul No": (
                  int(ogr["okul_no"])
                  if str(ogr["okul_no"]).isdigit()
                  else ogr["okul_no"]
              ),
              "Ad Soyad": ogr["ad_soyad"],
              "Toplam D": d_veri.get("toplam_dogru"),
              "Toplam Y": d_veri.get("toplam_yanlis"),
              "Toplam Net": d_veri.get("toplam_net"),
              "Puan": d_veri.get("puan"),
          }
          for ders_adi, d_detay in d_veri.get("dersler", {}).items():
            satir[f"{ders_adi} Net"] = d_detay.get("Net")
          d_ogrenci_rows.append(satir)

      if d_ogrenci_rows:
        df_d_ogr = pd.DataFrame(d_ogrenci_rows).sort_values(
            by=["Sınıf", "Okul No"]
        )
        st.dataframe(df_d_ogr, use_container_width=True, hide_index=True)

# =========================================================
# SEKME 4: BİREYSEL, SINIF, DÜŞÜŞ & YÜKSELİŞ RAPORLARI
# =========================================================
with tab_raporlar:
  st.subheader("Bireysel, Sınıf, Düşüş ve Yükseliş Deneme Raporları")
  ogrenciler = db.get("ogrenciler", {})
  denemeler = db.get("denemeler", {})

  if not ogrenciler or not denemeler:
    st.info(
        "Rapor oluşturmak için en az bir öğrenci ve deneme kaydı bulunmalıdır."
    )
  else:
    rapor_turu = st.radio(
        "Rapor Türü Seçin",
        [
            "👤 Bireysel Öğrenci Raporu",
            "🏫 Sınıf / Şube Bazlı Rapor",
            "📉 Düşüş Yaşayan Öğrenci Raporu",
            "📈 Yükseliş Gösteren Öğrenci Raporu",
        ],
        horizontal=True,
    )
    st.divider()

    # -----------------------------------------------------
    # A) BİREYSEL ÖĞRENCİ RAPORU (Sınıf -> Şube -> Öğrenci)
    # -----------------------------------------------------
    if rapor_turu == "👤 Bireysel Öğrenci Raporu":
      b_col1, b_col2, b_col3 = st.columns([1, 1, 2])

      with b_col1:
        kademe_secenekleri = sorted(
            {get_kademe(v["sinif"]) for v in ogrenciler.values()}
        )
        sec_b_kademe = st.selectbox(
            "1. Sınıf Seçin", kademe_secenekleri, key="rapor_b_kademe"
        )

      with b_col2:
        sube_secenekleri = sorted({
            v["sinif"]
            for v in ogrenciler.values()
            if get_kademe(v["sinif"]) == sec_b_kademe
        })
        sec_b_sube = st.selectbox(
            "2. Şube Seçin", sube_secenekleri, key="rapor_b_sube"
        )

      with b_col3:
        sube_ogrencileri = [
            (key, ogr)
            for key, ogr in ogrenciler.items()
            if get_kademe(ogr["sinif"]) == sec_b_kademe
            and ogr["sinif"] == sec_b_sube
        ]
        sube_ogrencileri.sort(
            key=lambda item: (
                int(item[1].get("okul_no", "0"))
                if str(item[1].get("okul_no", "")).isdigit()
                else str(item[1].get("okul_no", "")),
                item[1].get("ad_soyad", ""),
            )
        )
        ogr_secenekleri = {
            f"No: {ogr['okul_no']} | {ogr['ad_soyad']} ({len(ogr.get('denemeler', {}))} Deneme)": (
                key
            )
            for key, ogr in sube_ogrencileri
        }
        sec_ogr_etiket = st.selectbox(
            "3. Öğrenci Seçin", list(ogr_secenekleri.keys()), key="rapor_b_ogr"
        )

      sec_ogr = ogrenciler[ogr_secenekleri[sec_ogr_etiket]]
      ogr_denemeleri = sec_ogr.get("denemeler", {})

      if not ogr_denemeleri:
        st.warning("Bu öğrenciye ait kayıtlı deneme bulunmuyor.")
      else:
        net_list = [
            v.get("toplam_net")
            for v in ogr_denemeleri.values()
            if v.get("toplam_net") is not None
        ]
        puan_list = [
            v.get("puan")
            for v in ogr_denemeleri.values()
            if v.get("puan") is not None
        ]

        ort_net = round(sum(net_list) / len(net_list), 2) if net_list else None
        en_yuksek_net = max(net_list) if net_list else None
        ort_puan = (
            round(sum(puan_list) / len(puan_list), 2) if puan_list else None
        )

        degisim_metni = "-"
        if (
            len(net_list) >= 2
            and net_list[-2] is not None
            and net_list[-1] is not None
        ):
          fark = round(net_list[-1] - net_list[-2], 2)
          isaret = "+" if fark > 0 else ""
          degisim_metni = f"{isaret}{fark} Net"

        ders_ozet_rows = []
        son_d_adi = list(ogr_denemeleri.keys())[-1]
        son_d_veri = ogr_denemeleri[son_d_adi]

        for ders in DERS_LISTESI:
          d_netler = []
          d_yuzdeler = []
          for d_veri in ogr_denemeleri.values():
            d_bilgi = d_veri.get("dersler", {}).get(ders, {})
            if d_bilgi.get("Net") is not None:
              d_netler.append(d_bilgi["Net"])
            if d_bilgi.get("Basari_Yuzde") is not None:
              d_yuzdeler.append(d_bilgi["Basari_Yuzde"])

          son_ders = son_d_veri.get("dersler", {}).get(ders, {})
          ders_ozet_rows.append({
              "Ders": ders,
              "Ort. Net": (
                  round(sum(d_netler) / len(d_netler), 2) if d_netler else None
              ),
              "Ort. Başarı %": (
                  round(sum(d_yuzdeler) / len(d_yuzdeler), 1)
                  if d_yuzdeler
                  else None
              ),
              f"Son ({son_d_adi[:18]}) Net": son_ders.get("Net"),
              "Son Başarı %": son_ders.get("Basari_Yuzde"),
          })
        df_ders_ozet = pd.DataFrame(ders_ozet_rows)

        bireysel_tablo = []
        for d_adi, d_veri in ogr_denemeleri.items():
          ek = duzenli_ek_degerler(d_veri.get("ek_degerler", {}))
          satir = {
              "Deneme Adı": d_adi,
              "Tarih": d_veri.get("tarih", "-"),
              "Doğru": d_veri.get("toplam_dogru"),
              "Yanlış": d_veri.get("toplam_yanlis"),
              "Toplam Net": d_veri.get("toplam_net"),
              "Puan": d_veri.get("puan"),
              "Sınıf Sıra": ek.get("Sınıf Sıra"),
              "Okul Sıra": ek.get("Okul Sıra"),
              "İlçe Sıra": ek.get("İlçe Sıra"),
              "İl Sıra": ek.get("İl Sıra"),
              "Genel Sıra": ek.get("Genel Sıra"),
          }
          for ders in DERS_LISTESI:
            satir[f"{ders} Net"] = (
                d_veri.get("dersler", {}).get(ders, {}).get("Net")
            )
          bireysel_tablo.append(satir)
        df_bireysel_tablo = pd.DataFrame(bireysel_tablo)

        rapor_tarihi = datetime.now().strftime("%d.%m.%Y %H:%M")
        bireysel_html = (
            '<div class="yazdir-baslik-satiri">'
            "<div>"
            "<h3>Bireysel Öğrenci Deneme Raporu —"
            f" {html.escape(str(sec_ogr['ad_soyad']))}</h3>"
            f"<div>Sınıf: <strong>{html.escape(str(sec_ogr['sinif']))}</strong>"
            f" ({html.escape(get_kademe(sec_ogr['sinif']))}) | Okul No:"
            f" <strong>{html.escape(str(sec_ogr['okul_no']))}</strong></div>"
            "</div>"
            f'<div style="font-size:12px; color:#4b5563;">Rapor Tarihi: {rapor_tarihi}</div>'
            "</div>"
            '<div class="yazdir-ozet-grid">'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Girdiği'
            ' Deneme</div><div'
            f' class="yazdir-kart-deger">{len(ogr_denemeleri)}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Ortalama'
            ' Net</div><div'
            f' class="yazdir-kart-deger">{ort_net if ort_net is not None else "-"}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">En'
            ' Yüksek Net</div><div'
            f' class="yazdir-kart-deger">{en_yuksek_net if en_yuksek_net is not None else "-"}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Ortalama'
            ' Puan</div><div'
            f' class="yazdir-kart-deger">{ort_puan if ort_puan is not None else "-"}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Son'
            ' Deneme Değişimi</div><div'
            f' class="yazdir-kart-deger">{html.escape(degisim_metni)}</div></div>'
            "</div>"
            "<h4>Ders Bazlı Ortalama ve Son Deneme Raporu</h4>"
            + df_to_html_table(df_ders_ozet)
            + "<h4>Tüm Denemeler Bireysel Rapor Tablosu</h4>"
            + df_to_html_table(df_bireysel_tablo)
        )

        yazdir_rapor_butonu_goster(bireysel_html, "bireysel_ust")

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Girdiği Deneme", len(ogr_denemeleri))
        k2.metric("Ortalama Net", ort_net if ort_net is not None else "-")
        k3.metric(
            "En Yüksek Net", en_yuksek_net if en_yuksek_net is not None else "-"
        )
        k4.metric("Ortalama Puan", ort_puan if ort_puan is not None else "-")
        k5.metric("Son Deneme Değişimi", degisim_metni)

        st.markdown("#### Ders Bazlı Ortalama ve Son Deneme Raporu")
        st.dataframe(df_ders_ozet, use_container_width=True, hide_index=True)

        st.markdown("#### Tüm Denemeler Bireysel Rapor Tablosu")
        st.dataframe(
            df_bireysel_tablo, use_container_width=True, hide_index=True
        )

        yazdir_rapor_butonu_goster(bireysel_html, "bireysel_alt")

    # -----------------------------------------------------
    # B) SINIF / ŞUBE BAZLI RAPOR (Sınıf -> Şube -> Deneme)
    # -----------------------------------------------------
    elif rapor_turu == "🏫 Sınıf / Şube Bazlı Rapor":
      r_col1, r_col2, r_col3 = st.columns([1, 1, 2])
      with r_col1:
        s_kademe_secenekleri = sorted(
            {get_kademe(v["sinif"]) for v in ogrenciler.values()}
        )
        sec_s_kademe = st.selectbox(
            "1. Sınıf Seçin", s_kademe_secenekleri, key="rapor_s_kademe"
        )
      with r_col2:
        mevcut_subeler = sorted({
            v["sinif"]
            for v in ogrenciler.values()
            if get_kademe(v["sinif"]) == sec_s_kademe
        })
        sec_rapor_sube = st.selectbox(
            "2. Şube Seçin",
            [f"Tüm {sec_s_kademe} Şubeleri"] + mevcut_subeler,
            key="rapor_sube_select",
        )
      with r_col3:
        sec_rapor_deneme = st.selectbox(
            "3. Deneme Seçin", list(denemeler.keys()), key="rapor_deneme_select"
        )

      sinif_satirlari = []
      for ogr in ogrenciler.values():
        if get_kademe(ogr["sinif"]) != sec_s_kademe:
          continue
        if (
            not sec_rapor_sube.startswith("Tüm ")
            and ogr["sinif"] != sec_rapor_sube
        ):
          continue
        if sec_rapor_deneme not in ogr.get("denemeler", {}):
          continue

        d_veri = ogr["denemeler"][sec_rapor_deneme]
        ek = duzenli_ek_degerler(d_veri.get("ek_degerler", {}))
        satir = {
            "Sınıf": ogr["sinif"],
            "Okul No": (
                int(ogr["okul_no"])
                if str(ogr["okul_no"]).isdigit()
                else ogr["okul_no"]
            ),
            "Ad Soyad": ogr["ad_soyad"],
            "Doğru": d_veri.get("toplam_dogru"),
            "Yanlış": d_veri.get("toplam_yanlis"),
            "Toplam Net": d_veri.get("toplam_net"),
            "Puan": d_veri.get("puan"),
            "Sınıf Sıra": ek.get("Sınıf Sıra"),
            "Okul Sıra": ek.get("Okul Sıra"),
            "Genel Sıra": ek.get("Genel Sıra"),
        }
        for ders in DERS_LISTESI:
          satir[f"{ders} Net"] = (
              d_veri.get("dersler", {}).get(ders, {}).get("Net")
          )
        sinif_satirlari.append(satir)

      if not sinif_satirlari:
        st.warning("Seçilen deneme ve sınıf için kayıt bulunamadı.")
      else:
        df_sinif = pd.DataFrame(sinif_satirlari)
        if "Toplam Net" in df_sinif.columns:
          df_sinif = df_sinif.sort_values(
              by=["Toplam Net", "Puan"],
              ascending=[False, False],
              na_position="last",
          ).reset_index(drop=True)
          df_sinif.insert(0, "Grup Sırası", df_sinif.index + 1)

        net_ort = (
            round(df_sinif["Toplam Net"].dropna().mean(), 2)
            if "Toplam Net" in df_sinif.columns
            and not df_sinif["Toplam Net"].dropna().empty
            else None
        )
        puan_ort = (
            round(df_sinif["Puan"].dropna().mean(), 2)
            if "Puan" in df_sinif.columns
            and not df_sinif["Puan"].dropna().empty
            else None
        )
        en_yuksek = (
            df_sinif["Toplam Net"].dropna().max()
            if "Toplam Net" in df_sinif.columns
            and not df_sinif["Toplam Net"].dropna().empty
            else None
        )

        ders_ort_rows = []
        for ders in DERS_LISTESI:
          col_name = f"{ders} Net"
          if col_name in df_sinif.columns:
            seri = df_sinif[col_name].dropna()
            ders_ort_rows.append({
                "Ders": ders,
                "Sınıf / Grup Ort. Net": (
                    round(seri.mean(), 2) if not seri.empty else None
                ),
                "En Yüksek Net": seri.max() if not seri.empty else None,
            })
        df_ders_ort = pd.DataFrame(ders_ort_rows)

        rapor_tarihi = datetime.now().strftime("%d.%m.%Y %H:%M")
        sinif_html = (
            '<div class="yazdir-baslik-satiri">'
            "<div>"
            "<h3>Sınıf / Grup Deneme Raporu —"
            f" {html.escape(str(sec_rapor_sube))}</h3>"
            f"<div>Deneme: <strong>{html.escape(str(sec_rapor_deneme))}</strong></div>"
            "</div>"
            f'<div style="font-size:12px; color:#4b5563;">Rapor Tarihi: {rapor_tarihi}</div>'
            "</div>"
            '<div class="yazdir-ozet-grid">'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Sınava'
            ' Giren Öğrenci</div><div'
            f' class="yazdir-kart-deger">{len(df_sinif)}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Ortalama'
            ' Net</div><div'
            f' class="yazdir-kart-deger">{net_ort if net_ort is not None else "-"}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Ortalama'
            ' Puan</div><div'
            f' class="yazdir-kart-deger">{puan_ort if puan_ort is not None else "-"}</div></div>'
            '<div class="yazdir-kart"><div class="yazdir-kart-baslik">En'
            ' Yüksek Net</div><div'
            f' class="yazdir-kart-deger">{en_yuksek if en_yuksek is not None else "-"}</div></div>'
            "</div>"
            "<h4>Ders Bazlı Sınıf / Grup Net Ortalamaları</h4>"
            + df_to_html_table(df_ders_ort)
            + "<h4>Sınıf / Grup Öğrenci Rapor Tablosu</h4>"
            + df_to_html_table(df_sinif)
        )

        yazdir_rapor_butonu_goster(sinif_html, "sinif_ust")

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Sınava Giren Öğrenci", len(df_sinif))
        s2.metric("Ortalama Net", net_ort if net_ort is not None else "-")
        s3.metric("Ortalama Puan", puan_ort if puan_ort is not None else "-")
        s4.metric("En Yüksek Net", en_yuksek if en_yuksek is not None else "-")

        st.markdown("#### Ders Bazlı Sınıf / Grup Net Ortalamaları")
        st.dataframe(df_ders_ort, use_container_width=True, hide_index=True)

        st.markdown("#### Sınıf / Grup Öğrenci Rapor Tablosu")
        st.dataframe(df_sinif, use_container_width=True, hide_index=True)

        yazdir_rapor_butonu_goster(sinif_html, "sinif_alt")

    # -----------------------------------------------------
    # C & D) DÜŞÜŞ YAŞAYAN / YÜKSELİŞ GÖSTEREN ÖĞRENCİ RAPORU
    # -----------------------------------------------------
    else:
      dusus_modu = rapor_turu == "📉 Düşüş Yaşayan Öğrenci Raporu"
      deneme_adlari_sirali = list(denemeler.keys())

      if len(deneme_adlari_sirali) < 2:
        st.info(
            "Düşüş veya yükseliş analizi yapabilmek için sistemde en az **2"
            " farklı deneme** kayıtlı olmalıdır."
        )
      else:
        f1, f2, f3, f4 = st.columns([1, 1, 1.5, 1.5])
        with f1:
          dy_kademeler = ["Tümü"] + sorted(
              {get_kademe(v["sinif"]) for v in ogrenciler.values()}
          )
          sec_dy_kademe = st.selectbox(
              "1. Sınıf Seçin", dy_kademeler, key="dy_kademe"
          )
        with f2:
          if sec_dy_kademe == "Tümü":
            dy_subeler = ["Tüm Şubeler"] + sorted(
                {v["sinif"] for v in ogrenciler.values()}
            )
          else:
            dy_subeler = ["Tüm Şubeler"] + sorted({
                v["sinif"]
                for v in ogrenciler.values()
                if get_kademe(v["sinif"]) == sec_dy_kademe
            })
          sec_dy_sube = st.selectbox("2. Şube Seçin", dy_subeler, key="dy_sube")
        with f3:
          varsayilan_onceki_idx = max(0, len(deneme_adlari_sirali) - 2)
          onceki_deneme = st.selectbox(
              "3. Referans (Önceki) Deneme",
              deneme_adlari_sirali,
              index=varsayilan_onceki_idx,
              key="dy_onceki_deneme",
          )
        with f4:
          varsayilan_sonraki_idx = len(deneme_adlari_sirali) - 1
          sonraki_deneme = st.selectbox(
              "4. Karşılaştırılan (Sonraki) Deneme",
              deneme_adlari_sirali,
              index=varsayilan_sonraki_idx,
              key="dy_sonraki_deneme",
          )

        e_col1, e_col2 = st.columns([1, 2])
        with e_col1:
          min_fark_esigi = st.number_input(
              "En Az Net Değişimi Eşiği (0 = tümü)",
              min_value=0.0,
              max_value=100.0,
              value=0.0,
              step=0.25,
              key="dy_esik",
          )
        with e_col2:
          olcut_secimi = st.selectbox(
              "Değişim Ölçütü",
              ["Toplam Net Değişimi", "Puan Değişimi"],
              key="dy_olcut",
          )

        if onceki_deneme == sonraki_deneme:
          st.warning(
              "Karşılaştırma için birbirinden farklı iki deneme seçin."
          )
        else:
          analiz_satirlari = []
          for ogr in ogrenciler.values():
            if sec_dy_kademe != "Tümü" and get_kademe(ogr["sinif"]) != sec_dy_kademe:
              continue
            if sec_dy_sube != "Tüm Şubeler" and ogr["sinif"] != sec_dy_sube:
              continue

            ogr_den = ogr.get("denemeler", {})
            if onceki_deneme not in ogr_den or sonraki_deneme not in ogr_den:
              continue

            v1 = ogr_den[onceki_deneme]
            v2 = ogr_den[sonraki_deneme]

            net1 = v1.get("toplam_net")
            net2 = v2.get("toplam_net")
            puan1 = v1.get("puan")
            puan2 = v2.get("puan")

            if net1 is None or net2 is None:
              continue

            net_fark = round(float(net2) - float(net1), 2)
            puan_fark = (
                round(float(puan2) - float(puan1), 3)
                if puan1 is not None and puan2 is not None
                else None
            )

            secilen_fark = (
                net_fark if olcut_secimi == "Toplam Net Değişimi" else puan_fark
            )
            if secilen_fark is None:
              continue

            if dusus_modu:
              kosul_saglandi = secilen_fark < 0 and abs(secilen_fark) >= float(
                  min_fark_esigi
              )
            else:
              kosul_saglandi = secilen_fark > 0 and secilen_fark >= float(
                  min_fark_esigi
              )

            if not kosul_saglandi:
              continue

            ders_degisim_notlari = []
            for ders in DERS_LISTESI:
              dn1 = v1.get("dersler", {}).get(ders, {}).get("Net")
              dn2 = v2.get("dersler", {}).get(ders, {}).get("Net")
              if dn1 is not None and dn2 is not None:
                dfark = round(float(dn2) - float(dn1), 2)
                if dusus_modu and dfark < 0:
                  ders_degisim_notlari.append(f"{ders} ({dfark})")
                elif not dusus_modu and dfark > 0:
                  ders_degisim_notlari.append(f"{ders} (+{dfark})")

            satir = {
                "Sınıf": ogr["sinif"],
                "Okul No": (
                    int(ogr["okul_no"])
                    if str(ogr["okul_no"]).isdigit()
                    else ogr["okul_no"]
                ),
                "Ad Soyad": ogr["ad_soyad"],
                f"Önceki Net ({onceki_deneme[:16]})": net1,
                f"Sonraki Net ({sonraki_deneme[:16]})": net2,
                "Net Değişimi": (
                    f"+{net_fark}" if net_fark > 0 else str(net_fark)
                ),
                "Önceki Puan": puan1,
                "Sonraki Puan": puan2,
                "Puan Değişimi": (
                    (f"+{puan_fark}" if puan_fark > 0 else str(puan_fark))
                    if puan_fark is not None
                    else "-"
                ),
                (
                    "Düşen Dersler" if dusus_modu else "Yükselen Dersler"
                ): ", ".join(ders_degisim_notlari) if ders_degisim_notlari else "-",
                "_siralama_fark": secilen_fark,
            }
            analiz_satirlari.append(satir)

          if not analiz_satirlari:
            durum_adi = "düşüş yaşayan" if dusus_modu else "yükseliş gösteren"
            st.warning(
                f"Seçilen kriterlere uygun {durum_adi} öğrenci bulunamadı."
            )
          else:
            df_dy = pd.DataFrame(analiz_satirlari)
            # Düşüşte en çok düşen en üstte (artan fark); yükselişte en çok artan en üstte (azalan fark)
            df_dy = df_dy.sort_values(
                by="_siralama_fark", ascending=dusus_modu
            ).reset_index(drop=True)
            df_dy.insert(0, "Sıra", df_dy.index + 1)
            ortalama_fark = round(df_dy["_siralama_fark"].mean(), 2)
            en_buyuk_fark = (
                df_dy["_siralama_fark"].min()
                if dusus_modu
                else df_dy["_siralama_fark"].max()
            )
            df_dy_gosterim = df_dy.drop(columns=["_siralama_fark"])

            rapor_baslik = (
                "Düşüş Yaşayan Öğrenci Raporu"
                if dusus_modu
                else "Yükseliş Gösteren Öğrenci Raporu"
            )
            en_buyuk_etiket = (
                "En Fazla Düşüş" if dusus_modu else "En Fazla Yükseliş"
            )
            rapor_tarihi = datetime.now().strftime("%d.%m.%Y %H:%M")

            dy_html = (
                '<div class="yazdir-baslik-satiri">'
                "<div>"
                f"<h3>{html.escape(rapor_baslik)} —"
                f" {html.escape(sec_dy_sube)}</h3>"
                f"<div>Karşılaştırma:"
                f" <strong>{html.escape(onceki_deneme)}</strong> →"
                f" <strong>{html.escape(sonraki_deneme)}</strong> |"
                f" Ölçüt: <strong>{html.escape(olcut_secimi)}</strong></div>"
                "</div>"
                f'<div style="font-size:12px; color:#4b5563;">Rapor Tarihi: {rapor_tarihi}</div>'
                "</div>"
                '<div class="yazdir-ozet-grid">'
                '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Listelenen'
                ' Öğrenci</div><div'
                f' class="yazdir-kart-deger">{len(df_dy_gosterim)}</div></div>'
                '<div class="yazdir-kart"><div class="yazdir-kart-baslik">Ortalama'
                ' Fark</div><div'
                f' class="yazdir-kart-deger">{ortalama_fark}</div></div>'
                '<div class="yazdir-kart"><div'
                f' class="yazdir-kart-baslik">{html.escape(en_buyuk_etiket)}</div><div'
                f' class="yazdir-kart-deger">{en_buyuk_fark}</div></div>'
                "</div>"
                f"<h4>{html.escape(rapor_baslik)} Tablosu</h4>"
                + df_to_html_table(df_dy_gosterim)
            )

            yazdir_rapor_butonu_goster(
                dy_html, "dusus_ust" if dusus_modu else "yukselis_ust"
            )

            m1, m2, m3 = st.columns(3)
            m1.metric("Listelenen Öğrenci", len(df_dy_gosterim))
            m2.metric("Ortalama Fark", ortalama_fark)
            m3.metric(en_buyuk_etiket, en_buyuk_fark)

            st.markdown(f"#### {rapor_baslik} Tablosu")
            st.dataframe(
                df_dy_gosterim, use_container_width=True, hide_index=True
            )

            yazdir_rapor_butonu_goster(
                dy_html, "dusus_alt" if dusus_modu else "yukselis_alt"
            )

# =========================================================
# SEKME 5: MANUEL ÖĞRENCİ EKLEME / GÜNCELLEME
# =========================================================
with tab_manuel:
  st.subheader("Manuel Öğrenci Ekle veya Güncelle (5–8. Sınıf)")
  with st.form("manuel_ogrenci_form"):
    c1, c2, c3 = st.columns(3)
    with c1:
      m_sinif = st.text_input("Sınıf / Şube (Örn: 5-A, 6-B, 7-C, 8-A)")
    with c2:
      m_no = st.text_input("Okul No (Örn: 145)")
    with c3:
      m_ad = st.text_input("Ad Soyad")

    kaydet_btn = st.form_submit_button("Öğrenciyi Kaydet")
    if kaydet_btn:
      s_norm = normalize_sinif(m_sinif)
      no_norm = normalize_no(m_no)
      ad_norm = " ".join(m_ad.split()).upper()

      if not s_norm or not no_norm or not ad_norm:
        st.error("Sınıf, Okul No ve Ad Soyad alanlarının tamamı doldurulmalıdır.")
      else:
        key = make_student_key(s_norm, no_norm)
        kademe = get_kademe(s_norm)
        if key in db["ogrenciler"]:
          db["ogrenciler"][key]["ad_soyad"] = ad_norm
          db["ogrenciler"][key]["kademe"] = kademe
          mesaj = f"{s_norm} - {no_norm} kaydı güncellendi."
        else:
          db["ogrenciler"][key] = {
              "sinif": s_norm,
              "kademe": kademe,
              "okul_no": no_norm,
              "ad_soyad": ad_norm,
              "olusturulma_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M"),
              "denemeler": {},
          }
          mesaj = f"{s_norm} - {no_norm} ({ad_norm}) yeni kayıt olarak eklendi."
        save_db(db)
        st.success(mesaj)
