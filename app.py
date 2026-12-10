from datetime import datetime
import json
import os
import re
import tempfile
import pandas as pd
from pypdf import PdfReader
import streamlit as st

st.set_page_config(
    page_title="Mehmet Akif İnan Ortaokulu - Deneme Takip Sistemi",
    page_icon="📊",
    layout="wide",
)

DB_PATH = "deneme_veritabani.json"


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


# ---------------------------------------------------------
# NORMALİZASYON & ANAHTAR OLUŞTURMA
# ---------------------------------------------------------
def normalize_sinif(sinif_str: str) -> str:
  s = re.sub(r"\s+", "", (sinif_str or "").upper())
  # Örn: 8A -> 8-A standartlaştırması
  m = re.match(r"^(\d+)-?([A-ZÇĞİÖŞÜ]+)$", s)
  if m:
    return f"{m.group(1)}-{m.group(2)}"
  return s


def normalize_no(no_val) -> str:
  return str(no_val).strip()


def make_student_key(sinif: str, okul_no: str) -> str:
  return f"{normalize_sinif(sinif)}::{normalize_no(okul_no)}"


def tr_to_float(val_str: str) -> float:
  if val_str is None:
    return 0.0
  cleaned = str(val_str).strip().replace(",", ".")
  try:
    return float(cleaned)
  except ValueError:
    return 0.0


# ---------------------------------------------------------
# PDF AYRIŞTIRICI (Sempatik / LGS Deneme Listeleri İçin)
# ---------------------------------------------------------
def parse_deneme_pdf(uploaded_file) -> tuple[str, list[dict]]:
  reader = PdfReader(uploaded_file)
  full_lines = []
  detected_exam_name = ""

  for page in reader.pages:
    text = page.extract_text() or ""
    for raw_line in text.splitlines():
      line = " ".join(raw_line.split()).strip()
      if line:
        full_lines.append(line)
        if not detected_exam_name and (
            "İZLEME" in line.upper()
            or "DENEME" in line.upper()
            or "SINAV" in line.upper()
        ):
          if len(line) < 80 and not re.match(r"^\d+\s", line):
            detected_exam_name = line

  if not detected_exam_name:
    detected_exam_name = os.path.splitext(uploaded_file.name)[0]

  # Öğrenci satırlarını yakalama:
  # Örnek yapı: [Sıra No] [Okul No] [Ad Soyad] [Şube/Sınıf (8-A vb.)] [Sayısal D/Y/Net & Puan verileri]
  # Ayrıca şubenin başta olduğu varyasyonları da destekler.
  students_map = {}

  # Desen 1: SıraNo OkulNo AdSoyad Sınıf(8-A) Sayılar...
  pattern_1 = re.compile(
      r"^(?P<sira>\d{1,3})\s+"
      r"(?P<okul_no>\d{1,6})\s+"
      r"(?P<ad_soyad>[A-ZÇĞİÖŞÜa-zçğıöşü\s\.]+?)\s+"
      r"(?P<sinif>\d{1,2}\s*-\s*[A-ZÇĞİÖŞÜa-zçğıöşü]{1,3})\s+"
      r"(?P<rest>.+)$"
  )

  # Desen 2: SıraNo Sınıf(8-A) OkulNo AdSoyad Sayılar...
  pattern_2 = re.compile(
      r"^(?P<sira>\d{1,3})\s+"
      r"(?P<sinif>\d{1,2}\s*-\s*[A-ZÇĞİÖŞÜa-zçğıöşü]{1,3})\s+"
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

    # Satırdaki tüm sayıları (tam sayı ve virgüllü/noktalı ondalık) çek
    nums = re.findall(r"-?\d+(?:[.,]\d+)?", rest)
    if len(nums) < 2:
      continue

    # LGS Puanı genelde 100 ile 500 arasında, 3 ondalıklı sayıdır (örn: 357,970)
    puan = None
    for n in reversed(nums):
      val = tr_to_float(n)
      if 100.0 <= val <= 500.0 and ("," in n or "." in n):
        puan = round(val, 3)
        break

    # Toplam Net: Genellikle puanın hemen solundaki ondalıklı sayı veya 0-90 arası ondalıklı değer
    toplam_net = None
    float_candidates = [
        tr_to_float(n)
        for n in nums
        if ("," in n or "." in n) and tr_to_float(n) <= 90.0
    ]
    if float_candidates:
      # Eğer ders netleri + toplam net varsa en büyük ondalıklı değer (90'a kadar) toplam net olur
      toplam_net = round(max(float_candidates), 2)

    # Ders bazlı D-Y-N bloklarını çıkarmaya çalış (Türkçe, İnkılap, Din, İngilizce, Matematik, Fen)
    dersler = extract_ders_detaylari(nums)

    key = make_student_key(sinif, okul_no)
    # Aynı PDF'te hem okul listesi hem şube listesi varsa tekilleştir (en dolu kaydı tut)
    if key not in students_map or (
        puan is not None and students_map[key].get("puan") is None
    ):
      students_map[key] = {
          "sinif": sinif,
          "okul_no": okul_no,
          "ad_soyad": ad_soyad,
          "toplam_net": toplam_net,
          "puan": puan,
          "dersler": dersler,
          "ham_satir": line,
      }

  return detected_exam_name, list(students_map.values())


def extract_ders_detaylari(nums: list[str]) -> dict:
  """
    LGS sıralı sonuç listelerinde genellikle 6 ders için (D, Y, Net) üçlüleri yer alır:
    Türkçe (20), T.C. İnkılap (10), Din Kültürü (10), Yabancı Dil (10), Matematik (20), Fen Bilimleri (20)
    """
  ders_adlari = [
      "Türkçe",
      "İnkılap Tarihi",
      "Din Kültürü",
      "Yabancı Dil",
      "Matematik",
      "Fen Bilimleri",
  ]
  dersler = {}
  # En az 18 değer varsa (6 ders x 3 sütun: D, Y, N)
  if len(nums) >= 18:
    for i, ders in enumerate(ders_adlari):
      try:
        d = int(float(nums[i * 3].replace(",", ".")))
        y = int(float(nums[i * 3 + 1].replace(",", ".")))
        n = round(tr_to_float(nums[i * 3 + 2]), 2)
        dersler[ders] = {"D": d, "Y": y, "Net": n}
      except Exception:
        pass
  return dersler


# ---------------------------------------------------------
# OTOMATİK ÖĞRENCİ OLUŞTURMA & DENEME AKTARMA MOTORU
# ---------------------------------------------------------
def aktar_deneme_sonuclari(
    db: dict,
    deneme_adi: str,
    deneme_tarihi: str,
    parsed_rows: list[dict],
    mevcut_isim_guncelle: bool = False,
) -> tuple[dict, dict]:
  ogrenciler = db.setdefault("ogrenciler", {})
  denemeler = db.setdefault("denemeler", {})

  yeni_ogrenci_sayisi = 0
  mevcut_ogrenci_sayisi = 0
  aktarilan_sonuc_sayisi = 0
  hatali_satirlar = []

  for idx, row in enumerate(parsed_rows, start=1):
    sinif = normalize_sinif(row.get("sinif", ""))
    okul_no = normalize_no(row.get("okul_no", ""))
    ad_soyad = " ".join((row.get("ad_soyad") or "").split()).upper()

    if not sinif or not okul_no:
      hatali_satirlar.append(
          {"satir": idx, "sebep": "Sınıf veya Okul No eksik", "veri": row}
      )
      continue

    key = make_student_key(sinif, okul_no)

    # 1. Kaydı olmayan öğrenciyi Sınıf + Okul No anahtarıyla otomatik oluştur
    if key not in ogrenciler:
      ogrenciler[key] = {
          "sinif": sinif,
          "okul_no": okul_no,
          "ad_soyad": ad_soyad if ad_soyad else f"ÖĞRENCİ {okul_no}",
          "olusturulma_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M"),
          "denemeler": {},
      }
      yeni_ogrenci_sayisi += 1
    else:
      mevcut_ogrenci_sayisi += 1
      if mevcut_isim_guncelle and ad_soyad:
        ogrenciler[key]["ad_soyad"] = ad_soyad

    # 2. Deneme sonucunu öğrencinin kaydına işle
    ogrenciler[key]["denemeler"][deneme_adi] = {
        "tarih": deneme_tarihi,
        "toplam_net": row.get("toplam_net"),
        "puan": row.get("puan"),
        "dersler": row.get("dersler", {}),
    }
    aktarilan_sonuc_sayisi += 1

  denemeler[deneme_adi] = {
      "tarih": deneme_tarihi,
      "katilimci_sayisi": aktarilan_sonuc_sayisi,
      "aktarim_zamani": datetime.now().strftime("%Y-%m-%d %H:%M"),
  }

  ozet = {
      "yeni_ogrenci": yeni_ogrenci_sayisi,
      "mevcut_ogrenci": mevcut_ogrenci_sayisi,
      "toplam_aktarilan": aktarilan_sonuc_sayisi,
      "hatali_sayisi": len(hatali_satirlar),
      "hatali_satirlar": hatali_satirlar,
  }
  return db, ozet


# ---------------------------------------------------------
# STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
st.title("📊 Mehmet Akif İnan Ortaokulu — Deneme Takip Programı")
st.caption(
    "PDF sonuç belgesinden Sınıf + Okul No eşleştirmesiyle otomatik öğrenci"
    " kaydı ve deneme aktarımı"
)

db = load_db()

tab_aktar, tab_ogrenciler, tab_karsilastirma, tab_manuel = st.tabs([
    "📥 PDF Deneme Aktar",
    "👨‍🎓 Öğrenci Kayıtları",
    "📈 Deneme & Şube Analizi",
    "➕ Manuel Öğrenci / Kayıt",
])

# =========================================================
# SEKME 1: PDF DENEME AKTARIMI
# =========================================================
with tab_aktar:
  st.subheader("PDF Sınav Sonuç Belgesini İçe Aktar")
  uploaded_pdf = st.file_uploader(
      "Deneme sınavı sonuç PDF dosyasını seçin", type=["pdf"]
  )

  if uploaded_pdf is not None:
    with st.spinner("PDF okunuyor ve öğrenci satırları ayrıştırılıyor..."):
      varsayilan_ad, parsed_rows = parse_deneme_pdf(uploaded_pdf)

    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
      deneme_adi = st.text_input("Deneme Sınavı Adı", value=varsayilan_ad)
    with col2:
      deneme_tarihi = st.date_input("Sınav Tarihi", value=datetime.today())
    with col3:
      mevcut_isim_guncelle = st.checkbox(
          "Kayıtlı öğrenci adını PDF'ten güncelle", value=False
      )

    if not parsed_rows:
      st.error(
          "PDF içerisinde standart öğrenci satırı bulunamadı. Dosya metin"
          " tabanlı değil (taranmış görsel) olabilir."
      )
    else:
      # Önizleme tablosu hazırla (Kayıt durumu: Yeni Kayıt / Mevcut Kayıt)
      preview_data = []
      yeni_sayac = 0
      mevcut_sayac = 0

      for r in parsed_rows:
        key = make_student_key(r["sinif"], r["okul_no"])
        kayitli_mi = key in db["ogrenciler"]
        if kayitli_mi:
          mevcut_sayac += 1
          durum = "✅ Mevcut Kayıt (Deneme Eklenecek)"
        else:
          yeni_sayac += 1
          durum = "🆕 Kaydı Yok (Otomatik Oluşturulacak)"

        preview_data.append({
            "Kayıt Durumu": durum,
            "Sınıf": r["sinif"],
            "Okul No": (
                int(r["okul_no"]) if r["okul_no"].isdigit() else r["okul_no"]
            ),
            "Ad Soyad": r["ad_soyad"],
            "Toplam Net": r["toplam_net"],
            "LGS Puanı": r["puan"],
        })

      df_preview = pd.DataFrame(preview_data).sort_values(
          by=["Sınıf", "Okul No"]
      )

      m1, m2, m3 = st.columns(3)
      m1.metric("Tespit Edilen Öğrenci", len(df_preview))
      m2.metric("Otomatik Oluşturulacak Yeni Öğrenci", yeni_sayac)
      m3.metric("Sistemde Kayıtlı Öğrenci", mevcut_sayac)

      st.markdown("#### Aktarım Önizlemesi")
      st.dataframe(df_preview, use_container_width=True, hide_index=True)

      if st.button(
          "🚀 Tüm Sonuçları Aktar ve Eksik Öğrencileri Oluştur",
          type="primary",
          use_container_width=True,
      ):
        if not deneme_adi.strip():
          st.warning("Lütfen geçerli bir deneme adı girin.")
        else:
          db, ozet = aktar_deneme_sonuclari(
              db=db,
              deneme_adi=deneme_adi.strip(),
              deneme_tarihi=deneme_tarihi.strftime("%Y-%m-%d"),
              parsed_rows=parsed_rows,
              mevcut_isim_guncelle=mevcut_isim_guncelle,
          )
          save_db(db)
          st.success(
              f"Aktarım tamamlandı! **{ozet['yeni_ogrenci']}** yeni öğrenci"
              " kaydı oluşturuldu, "
              f"**{ozet['mevcut_ogrenci']}** mevcut öğrenci eşleştirildi,"
              f" toplam **{ozet['toplam_aktarilan']}** sonuç kaydedildi."
          )
          st.rerun()

# =========================================================
# SEKME 2: ÖĞRENCİ KAYITLARI LİSTESİ & DETAYI
# =========================================================
with tab_ogrenciler:
  st.subheader("Kayıtlı Öğrenciler (Sınıf + Okul No Bazlı)")
  ogrenciler = db.get("ogrenciler", {})

  if not ogrenciler:
    st.info(
        "Henüz kayıtlı öğrenci bulunmuyor. 'PDF Deneme Aktar' sekmesinden ilk"
        " sınavı yükleyebilirsiniz."
    )
  else:
    siniflar = sorted({v["sinif"] for v in ogrenciler.values()})
    secilen_sinif = st.selectbox("Şube Filtrele", ["Tümü"] + siniflar)

    liste_rows = []
    for key, ogr in ogrenciler.items():
      if secilen_sinif != "Tümü" and ogr["sinif"] != secilen_sinif:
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
          "Sınıf": ogr["sinif"],
          "Okul No": (
              int(ogr["okul_no"])
              if str(ogr["okul_no"]).isdigit()
              else ogr["okul_no"]
          ),
          "Ad Soyad": ogr["ad_soyad"],
          "Girdiği Deneme": deneme_sayisi,
          "Son Net": son_net,
          "Son Puan": son_puan,
      })

    df_ogr = pd.DataFrame(liste_rows).sort_values(by=["Sınıf", "Okul No"])
    st.dataframe(
        df_ogr.drop(columns=["Anahtar"]),
        use_container_width=True,
        hide_index=True,
    )

    st.divider()
    st.markdown("#### Öğrenci Karne / Deneme Geçmişi İncele")
    secenekler = {
        f"{row['Sınıf']} - {row['Okul No']} | {row['Ad Soyad']}": row["Anahtar"]
        for _, row in df_ogr.iterrows()
    }
    secilen_etiket = st.selectbox("Öğrenci Seçin", list(secenekler.keys()))
    if secilen_etiket:
      secilen_ogr = ogrenciler[secenekler[secilen_etiket]]
      ogr_denemeleri = secilen_ogr.get("denemeler", {})
      if not ogr_denemeleri:
        st.warning("Bu öğrencinin henüz deneme kaydı yok.")
      else:
        gecmis_rows = []
        for d_adi, d_veri in ogr_denemeleri.items():
          satir = {
              "Deneme Adı": d_adi,
              "Tarih": d_veri.get("tarih", "-"),
              "Toplam Net": d_veri.get("toplam_net"),
              "LGS Puanı": d_veri.get("puan"),
          }
          for ders_adi, d_detay in d_veri.get("dersler", {}).items():
            satir[f"{ders_adi} (Net)"] = d_detay.get("Net")
          gecmis_rows.append(satir)

        st.dataframe(
            pd.DataFrame(gecmis_rows), use_container_width=True, hide_index=True
        )

# =========================================================
# SEKME 3: DENEME & ŞUBE ANALİZİ
# =========================================================
with tab_karsilastirma:
  st.subheader("Deneme Bazlı Şube Ortalamaları")
  denemeler = db.get("denemeler", {})
  ogrenciler = db.get("ogrenciler", {})

  if not denemeler:
    st.info("Analiz için önce en az bir deneme sınavı aktarın.")
  else:
    secilen_deneme = st.selectbox(
        "İncelenecek Deneme", list(denemeler.keys())
    )
    analiz_rows = []
    for ogr in ogrenciler.values():
      if secilen_deneme in ogr.get("denemeler", {}):
        d_veri = ogr["denemeler"][secilen_deneme]
        analiz_rows.append({
            "Sınıf": ogr["sinif"],
            "Okul No": ogr["okul_no"],
            "Ad Soyad": ogr["ad_soyad"],
            "Toplam Net": d_veri.get("toplam_net"),
            "LGS Puanı": d_veri.get("puan"),
        })

    if analiz_rows:
      df_analiz = pd.DataFrame(analiz_rows)
      sube_ozet = (
          df_analiz.groupby("Sınıf", as_index=False)
          .agg(
              Öğrenci_Sayısı=("Okul No", "count"),
              Ortalama_Net=("Toplam Net", "mean"),
              Ortalama_Puan=("LGS Puanı", "mean"),
              En_Yüksek_Puan=("LGS Puanı", "max"),
          )
          .round(2)
      )
      st.dataframe(sube_ozet, use_container_width=True, hide_index=True)

# =========================================================
# SEKME 4: MANUEL ÖĞRENCİ EKLEME / GÜNCELLEME
# =========================================================
with tab_manuel:
  st.subheader("Manuel Öğrenci Ekle veya Güncelle")
  with st.form("manuel_ogrenci_form"):
    c1, c2, c3 = st.columns(3)
    with c1:
      m_sinif = st.text_input("Sınıf / Şube (Örn: 8-A)")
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
        if key in db["ogrenciler"]:
          db["ogrenciler"][key]["ad_soyad"] = ad_norm
          mesaj = f"{s_norm} - {no_norm} kaydı güncellendi."
        else:
          db["ogrenciler"][key] = {
              "sinif": s_norm,
              "okul_no": no_norm,
              "ad_soyad": ad_norm,
              "olusturulma_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M"),
              "denemeler": {},
          }
          mesaj = f"{s_norm} - {no_norm} ({ad_norm}) yeni kayıt olarak eklendi."
        save_db(db)
        st.success(mesaj)
