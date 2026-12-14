import io
import os
import re
from collections import defaultdict
from datetime import datetime

import pandas as pd
import pdfplumber
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ---------------------------------------------------------
# 1. SAYFA VE TÜRKÇE FONT YAPILANDIRMASI
# ---------------------------------------------------------
st.set_page_config(
    page_title="E-Okul Dönem Sınavları & Öğrenci Raporlama",
    page_icon="📊",
    layout="wide",
)


def register_turkish_font():
    """Sistemdeki Türkçe destekli TTF fontu kaydeder."""
    font_candidates = [
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("DejaVuSans-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("LiberationSans", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        ("LiberationSans-Bold", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ("Arial", "C:/Windows/Fonts/arial.ttf"),
        ("Arial-Bold", "C:/Windows/Fonts/arialbd.ttf"),
    ]
    regular_font = "Helvetica"
    bold_font = "Helvetica-Bold"

    for name, path in font_candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                if "Bold" in name or "bd" in path.lower():
                    bold_font = name
                else:
                    regular_font = name
            except Exception:
                pass

    return regular_font, bold_font


FONT_REGULAR, FONT_BOLD = register_turkish_font()


# ---------------------------------------------------------
# 2. E-OKUL IOK10006R1 PDF AYRIŞTIRICI
# ---------------------------------------------------------
HEADER_RE = re.compile(
    r"(\d{4}-\d{4})\s+DERS\s+YILI\s+(.+?)\s+DERSİ\s+(\d+)\.\s*Sınıf\s*/\s*([A-ZÇĞİÖŞÜ])\s*Şubesi",
    re.IGNORECASE,
)

ROW_RE = re.compile(
    r"^\s*(?:\d+\s+)?(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\.\-\s]+?)\s+"
    r"(?:(?:\d+(?:[.,]\d+)?|G|M)\s+)*?(\d+[.,]\d{4})\s*$"
)


def parse_single_pdf(uploaded_bytes: bytes):
    """Tek bir E-Okul PDF dosyasından sınıf dersleri ve öğrenci puanlarını çıkarır."""
    ders_listesi_by_sinif = defaultdict(list)
    ogrenci_puanlari = {}
    egitim_yili = "2026-2027"

    with pdfplumber.open(io.BytesIO(uploaded_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if not text.strip():
                continue

            header_match = HEADER_RE.search(text)
            if not header_match:
                continue

            egitim_yili = header_match.group(1).strip()
            ders_adi = re.sub(r"\s+", " ", header_match.group(2)).strip().upper()
            sinif = int(header_match.group(3))
            sube = header_match.group(4).strip().upper()
            sinif_key = (sinif, sube)

            if ders_adi not in ders_listesi_by_sinif[sinif_key]:
                ders_listesi_by_sinif[sinif_key].append(ders_adi)

            lines = text.splitlines()
            for idx, raw_line in enumerate(lines):
                line = raw_line.strip()
                if not line:
                    continue

                if any(
                    skip in line.upper()
                    for skip in [
                        "SIRA",
                        "OKUL NO",
                        "ADI SOYADI",
                        "DERS YILI",
                        "ÖĞRETMEN PUAN",
                        "IOK10006",
                        "DERS ÖĞRETMENİ",
                        "OKUL MÜDÜRÜ",
                    ]
                ):
                    continue

                m = ROW_RE.match(line)
                if not m and idx > 0:
                    combined = f"{lines[idx - 1].strip()} {line}"
                    m = ROW_RE.match(combined)

                if not m:
                    continue

                okul_no = m.group(1).strip()
                ad_soyad = re.sub(r"\s+", " ", m.group(2)).strip().upper()
                puan_str = m.group(3).strip().replace(".", ",")

                try:
                    puan_val = float(puan_str.replace(",", "."))
                except ValueError:
                    puan_val = 0.0

                ogr_key = (sinif, sube, okul_no)
                if ogr_key not in ogrenci_puanlari:
                    ogrenci_puanlari[ogr_key] = {
                        "sinif": sinif,
                        "sube": sube,
                        "okul_no": okul_no,
                        "ad_soyad": ad_soyad,
                        "puanlar": {},
                    }
                elif len(ad_soyad) > len(ogrenci_puanlari[ogr_key]["ad_soyad"]):
                    ogrenci_puanlari[ogr_key]["ad_soyad"] = ad_soyad

                mevcut = ogrenci_puanlari[ogr_key]["puanlar"].get(ders_adi)
                if mevcut is None or mevcut["puan_val"] == 0.0:
                    ogrenci_puanlari[ogr_key]["puanlar"][ders_adi] = {
                        "puan_str": puan_str,
                        "puan_val": puan_val,
                    }

    return egitim_yili, dict(ders_listesi_by_sinif), ogrenci_puanlari


def merge_exam_into_state(donem: str, sinav: str, uploaded_bytes: bytes):
    """
    Yüklenen PDF'i seçilen döneme (1. Dönem / 2. Dönem) ve sınava (1. Sınav / 2. Sınav) işler.
    slot_key örneği: 'D1_S1', 'D1_S2', 'D2_S1', 'D2_S2'
    """
    slot_key = f"D{1 if '1.' in donem else 2}_S{1 if '1.' in sinav else 2}"
    egitim_yili, parsed_dersler, parsed_ogrenciler = parse_single_pdf(uploaded_bytes)

    if not parsed_dersler or not parsed_ogrenciler:
        return False, "PDF içinde uygun E-Okul ders/öğrenci kaydı bulunamadı."

    st.session_state["egitim_yili"] = egitim_yili

    # Şube ders listelerini birleştir
    for sinif_key, ders_list in parsed_dersler.items():
        existing_dersler = st.session_state["sinif_dersleri"].setdefault(sinif_key, [])
        for d in ders_list:
            if d not in existing_dersler:
                existing_dersler.append(d)

    # Öğrenci verilerini ve ilgili sınav slotunu birleştir
    for ogr_key, ogr_info in parsed_ogrenciler.items():
        if ogr_key not in st.session_state["ogrenciler"]:
            st.session_state["ogrenciler"][ogr_key] = {
                "sinif": ogr_info["sinif"],
                "sube": ogr_info["sube"],
                "okul_no": ogr_info["okul_no"],
                "ad_soyad": ogr_info["ad_soyad"],
                "sinavlar": {
                    "D1_S1": {},
                    "D1_S2": {},
                    "D2_S1": {},
                    "D2_S2": {},
                },
            }
        else:
            if len(ogr_info["ad_soyad"]) > len(st.session_state["ogrenciler"][ogr_key]["ad_soyad"]):
                st.session_state["ogrenciler"][ogr_key]["ad_soyad"] = ogr_info["ad_soyad"]

        st.session_state["ogrenciler"][ogr_key]["sinavlar"][slot_key] = ogr_info["puanlar"]

    st.session_state["yuklenen_dosyalar"][slot_key] = {
        "donem": donem,
        "sinav": sinav,
        "ders_sayisi": sum(len(v) for v in parsed_dersler.values()),
        "ogrenci_sayisi": len(parsed_ogrenciler),
        "guncelleme": datetime.now().strftime("%H:%M:%S"),
    }
    return True, f"{donem} - {sinav} verileri başarıyla eklendi/güncellendi."


# ---------------------------------------------------------
# 3. ORTALAMA VE RAPOR TABLOLARI
# ---------------------------------------------------------
def calc_term_average(sinav1_dict: dict, sinav2_dict: dict, ders: str):
    """
    1. Sınav ve 2. Sınav puanlarına göre ders ortalamasını hesaplar.
    İki sınav da varsa (s1 + s2) / 2; yalnızca biri girildiyse girilen sınav puanı döner.
    """
    k1 = sinav1_dict.get(ders)
    k2 = sinav2_dict.get(ders)

    v1 = k1["puan_val"] if k1 is not None else None
    v2 = k2["puan_val"] if k2 is not None else None

    if v1 is not None and v2 is not None:
        avg_val = (v1 + v2) / 2.0
        return f"{avg_val:.2f}".replace(".", ","), avg_val
    if v1 is not None:
        return f"{v1:.2f}".replace(".", ","), v1
    if v2 is not None:
        return f"{v2:.2f}".replace(".", ","), v2
    return "-", None


def get_student_full_table(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    okul_no: str,
) -> pd.DataFrame:
    """
    Seçilen öğrenci için şubedeki TÜM dersleri içeren detaylı tablo oluşturur.
    Başlık düzeni:
    Ders Adı | 1. Dönem 1. Sınav | 1. Dönem 2. Sınav | 1. Dönem Ortalama |
               2. Dönem 1. Sınav | 2. Dönem 2. Sınav | 2. Dönem Ortalama
    """
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    ogr = ogrenciler.get((sinif, sube, str(okul_no).strip()))
    if not ogr:
        return pd.DataFrame()

    s_data = ogr.get("sinavlar", {})
    d1_s1 = s_data.get("D1_S1", {})
    d1_s2 = s_data.get("D1_S2", {})
    d2_s1 = s_data.get("D2_S1", {})
    d2_s2 = s_data.get("D2_S2", {})

    rows = []
    for i, ders in enumerate(tum_dersler, start=1):
        p_d1_s1 = d1_s1.get(ders)["puan_str"] if d1_s1.get(ders) is not None else "-"
        p_d1_s2 = d1_s2.get(ders)["puan_str"] if d1_s2.get(ders) is not None else "-"
        p_d1_ort, v_d1_ort = calc_term_average(d1_s1, d1_s2, ders)

        p_d2_s1 = d2_s1.get(ders)["puan_str"] if d2_s1.get(ders) is not None else "-"
        p_d2_s2 = d2_s2.get(ders)["puan_str"] if d2_s2.get(ders) is not None else "-"
        p_d2_ort, v_d2_ort = calc_term_average(d2_s1, d2_s2, ders)

        rows.append(
            {
                "Sıra": i,
                "Ders Adı": ders,
                "1. Dönem 1. Sınav": p_d1_s1,
                "1. Dönem 2. Sınav": p_d1_s2,
                "1. Dönem Ortalama": p_d1_ort,
                "2. Dönem 1. Sınav": p_d2_s1,
                "2. Dönem 2. Sınav": p_d2_s2,
                "2. Dönem Ortalama": p_d2_ort,
                "_d1_ort_val": v_d1_ort,
                "_d2_ort_val": v_d2_ort,
            }
        )

    return pd.DataFrame(rows)


def get_class_matrix_table(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    secilen_sutun_tipi: str,
) -> pd.DataFrame:
    """
    Şubedeki tüm öğrencileri ve tüm dersleri seçilen sınav/ortalama sütununa göre tablo yapar.
    """
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    sube_ogrencileri = [
        v for k, v in ogrenciler.items() if k[0] == sinif and k[1] == sube
    ]
    sube_ogrencileri.sort(
        key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999
    )

    slot_map = {
        "1. Dönem 1. Sınav": "D1_S1",
        "1. Dönem 2. Sınav": "D1_S2",
        "2. Dönem 1. Sınav": "D2_S1",
        "2. Dönem 2. Sınav": "D2_S2",
    }

    rows = []
    for ogr in sube_ogrencileri:
        row = {
            "Okul No": ogr["okul_no"],
            "Adı Soyadı": ogr["ad_soyad"],
        }
        s_data = ogr.get("sinavlar", {})
        nums = []

        for ders in tum_dersler:
            if secilen_sutun_tipi in slot_map:
                slot = slot_map[secilen_sutun_tipi]
                kayit = s_data.get(slot, {}).get(ders)
                if kayit is None:
                    row[ders] = "-"
                else:
                    row[ders] = f"{kayit['puan_val']:.2f}".replace(".", ",")
                    nums.append(kayit["puan_val"])
            elif secilen_sutun_tipi == "1. Dönem Ortalama":
                txt, val = calc_term_average(s_data.get("D1_S1", {}), s_data.get("D1_S2", {}), ders)
                row[ders] = txt
                if val is not None:
                    nums.append(val)
            elif secilen_sutun_tipi == "2. Dönem Ortalama":
                txt, val = calc_term_average(s_data.get("D2_S1", {}), s_data.get("D2_S2", {}), ders)
                row[ders] = txt
                if val is not None:
                    nums.append(val)

        row["Genel Ort."] = (
            f"{sum(nums) / len(nums):.2f}".replace(".", ",") if nums else "-"
        )
        rows.append(row)

    return pd.DataFrame(rows)


# ---------------------------------------------------------
# 4. REPORTLAB YATAY PDF ÜRETİCİLERİ
# ---------------------------------------------------------
def create_individual_pdf(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    hedef_ogrencileri: list,
    kurum_adi: str,
    egitim_yili: str,
) -> bytes:
    """Bireysel öğrenci raporlarını (1. ve 2. dönem sınav + ortalamalarıyla) yatay PDF üretir."""
    if not hedef_ogrencileri:
        hedef_ogrencileri = []
    elif isinstance(hedef_ogrencileri, dict):
        hedef_ogrencileri = [hedef_ogrencileri]

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=1.0 * cm,
        rightMargin=1.0 * cm,
        topMargin=0.9 * cm,
        bottomMargin=0.9 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TrTitle",
        parent=styles["Heading1"],
        fontName=FONT_BOLD,
        fontSize=12.5,
        leading=15,
        alignment=1,
        spaceAfter=3,
    )
    subtitle_style = ParagraphStyle(
        "TrSub",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=9,
        leading=11,
        alignment=1,
        spaceAfter=8,
    )
    cell_style = ParagraphStyle(
        "TrCell",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=7.8,
        leading=9.5,
    )
    cell_center = ParagraphStyle(
        "TrCellCenter",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=7.8,
        leading=9.5,
        alignment=1,
    )
    cell_bold_center = ParagraphStyle(
        "TrCellBoldCenter",
        parent=styles["Normal"],
        fontName=FONT_BOLD,
        fontSize=7.8,
        leading=9.5,
        alignment=1,
    )

    elements = []
    display_cols = [
        "Sıra",
        "Ders Adı",
        "1. Dönem 1. Sınav",
        "1. Dönem 2. Sınav",
        "1. Dönem Ortalama",
        "2. Dönem 1. Sınav",
        "2. Dönem 2. Sınav",
        "2. Dönem Ortalama",
    ]

    for idx, ogr in enumerate(hedef_ogrencileri):
        ogr_no = str(ogr.get("okul_no", "")).strip()
        ogr_ad = str(ogr.get("ad_soyad", "")).strip()
        df_ogr = get_student_full_table(sinif_dersleri, ogrenciler, sinif, sube, ogr_no)

        d1_vals = [x for x in df_ogr["_d1_ort_val"].dropna()] if not df_ogr.empty else []
        d2_vals = [x for x in df_ogr["_d2_ort_val"].dropna()] if not df_ogr.empty else []
        d1_genel = f"{sum(d1_vals)/len(d1_vals):.2f}".replace(".", ",") if d1_vals else "-"
        d2_genel = f"{sum(d2_vals)/len(d2_vals):.2f}".replace(".", ",") if d2_vals else "-"

        elements.append(Paragraph(str(kurum_adi).upper(), title_style))
        elements.append(
            Paragraph(
                f"{egitim_yili} Eğitim-Öğretim Yılı Bireysel Sınav ve Ortalama Raporu | Tarih: {datetime.now().strftime('%d.%m.%Y')}",
                subtitle_style,
            )
        )

        info_data = [
            [
                Paragraph("<b>Öğrenci Adı Soyadı:</b>", cell_bold_center),
                Paragraph(ogr_ad, cell_style),
                Paragraph("<b>Sınıf / Şube:</b>", cell_bold_center),
                Paragraph(f"{sinif}. Sınıf / {sube} Şubesi", cell_style),
            ],
            [
                Paragraph("<b>Okul Numarası:</b>", cell_bold_center),
                Paragraph(ogr_no, cell_style),
                Paragraph("<b>1. Dönem / 2. Dönem Ort.:</b>", cell_bold_center),
                Paragraph(f"1. Dönem: {d1_genel}   |   2. Dönem: {d2_genel}", cell_style),
            ],
        ]
        info_table = Table(info_data, colWidths=[4.4 * cm, 9.6 * cm, 5.6 * cm, 8.1 * cm])
        info_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                    ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#94A3B8")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(info_table)
        elements.append(Spacer(1, 0.3 * cm))

        table_data = [[Paragraph(f"<b>{c}</b>", cell_bold_center) for c in display_cols]]
        for _, row in df_ogr.iterrows():
            table_data.append(
                [
                    Paragraph(str(row["Sıra"]), cell_center),
                    Paragraph(str(row["Ders Adı"]), cell_style),
                    Paragraph(str(row["1. Dönem 1. Sınav"]), cell_center),
                    Paragraph(str(row["1. Dönem 2. Sınav"]), cell_center),
                    Paragraph(str(row["1. Dönem Ortalama"]), cell_bold_center),
                    Paragraph(str(row["2. Dönem 1. Sınav"]), cell_center),
                    Paragraph(str(row["2. Dönem 2. Sınav"]), cell_center),
                    Paragraph(str(row["2. Dönem Ortalama"]), cell_bold_center),
                ]
            )

        col_widths = [1.2 * cm, 8.5 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm]
        ders_table = Table(table_data, colWidths=col_widths, repeatRows=1)
        ders_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("BACKGROUND", (4, 1), (4, -1), colors.HexColor("#EFF6FF")),
                    ("BACKGROUND", (7, 1), (7, -1), colors.HexColor("#F0FDF4")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#64748B")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        elements.append(ders_table)

        if idx < len(hedef_ogrencileri) - 1:
            elements.append(PageBreak())

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------
# 5. SESSION STATE VE STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
if "sinif_dersleri" not in st.session_state:
    st.session_state["sinif_dersleri"] = {}
if "ogrenciler" not in st.session_state:
    st.session_state["ogrenciler"] = {}
if "yuklenen_dosyalar" not in st.session_state:
    st.session_state["yuklenen_dosyalar"] = {}
if "egitim_yili" not in st.session_state:
    st.session_state["egitim_yili"] = "2026-2027"

st.title("📊 Dönem Sınavları ve Ortalamalar Raporlama Sistemi")
st.caption(
    "Düzen: 1. Dönem (1. Sınav, 2. Sınav, 1. Dönem Ortalama) → 2. Dönem (1. Sınav, 2. Sınav, 2. Dönem Ortalama)"
)

with st.sidebar:
    st.header("⚙️ Kurum ve Sınav Yükleme")
    kurum_adi = st.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")

    st.divider()
    st.subheader("📥 Sınav PDF'i Ekle")
    sec_donem = st.selectbox("Dönem Seçin", ["1. Dönem", "2. Dönem"])
    sec_sinav = st.selectbox("Sınav Seçin", ["1. Sınav", "2. Sınav"])
    uploaded_pdf = st.file_uploader(
        f"{sec_donem} - {sec_sinav} PDF Dosyası",
        type=["pdf"],
        key=f"uploader_{sec_donem}_{sec_sinav}",
    )

    if uploaded_pdf is not None:
        file_sig = f"{sec_donem}_{sec_sinav}_{uploaded_pdf.name}_{uploaded_pdf.size}"
        if st.session_state.get("last_processed_sig") != file_sig:
            ok, msg = merge_exam_into_state(sec_donem, sec_sinav, uploaded_pdf.getvalue())
            st.session_state["last_processed_sig"] = file_sig
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    st.divider()
    st.subheader("🗂️ Yüklenen Sınav Durumu")
    slot_labels = [
        ("D1_S1", "1. Dönem • 1. Sınav"),
        ("D1_S2", "1. Dönem • 2. Sınav"),
        ("D2_S1", "2. Dönem • 1. Sınav"),
        ("D2_S2", "2. Dönem • 2. Sınav"),
    ]
    for s_key, s_label in slot_labels:
        info = st.session_state["yuklenen_dosyalar"].get(s_key)
        if info:
            st.write(f"✅ **{s_label}:** {info['ogrenci_sayisi']} öğrenci ({info['guncelleme']})")
        else:
            st.write(f"⬜ **{s_label}:** Henüz yüklenmedi")

    if st.button("🗑️ Tüm Verileri Sıfırla"):
        st.session_state["sinif_dersleri"] = {}
        st.session_state["ogrenciler"] = {}
        st.session_state["yuklenen_dosyalar"] = {}
        st.session_state["last_processed_sig"] = None
        st.rerun()

sinif_dersleri = st.session_state["sinif_dersleri"]
ogrenciler = st.session_state["ogrenciler"]
egitim_yili = st.session_state["egitim_yili"]

if not sinif_dersleri or not ogrenciler:
    st.info(
        "Sol menüden **Dönem** ve **Sınav** seçip (örneğin **1. Dönem** ve **1. Sınav**) E-Okul PDF dosyanızı yükleyin."
    )
    st.stop()

sinif_subeler = sorted(sinif_dersleri.keys(), key=lambda x: (x[0], x[1]))
secilen_sinif_sube = st.selectbox(
    "Sınıf ve Şube Seçin",
    options=sinif_subeler,
    format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi ({len(sinif_dersleri[x])} Ders)",
)

secilen_sinif, secilen_sube = secilen_sinif_sube
sube_ogrencileri = [
    v for k, v in ogrenciler.items() if k[0] == secilen_sinif and k[1] == secilen_sube
]
sube_ogrencileri.sort(
    key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999
)

tab_ogr, tab_sube = st.tabs(
    ["👤 Bireysel Öğrenci Raporu", "🏫 Şube Geneli Sınav ve Ortalama Tablosu"]
)

with tab_ogr:
    secilen_ogr = st.selectbox(
        "Öğrenci Seçin",
        options=sube_ogrencileri,
        format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}",
    )

    df_ogr = get_student_full_table(
        sinif_dersleri=sinif_dersleri,
        ogrenciler=ogrenciler,
        sinif=secilen_sinif,
        sube=secilen_sube,
        okul_no=secilen_ogr["okul_no"],
    )

    gosterim_sutunlari = [
        "Sıra",
        "Ders Adı",
        "1. Dönem 1. Sınav",
        "1. Dönem 2. Sınav",
        "1. Dönem Ortalama",
        "2. Dönem 1. Sınav",
        "2. Dönem 2. Sınav",
        "2. Dönem Ortalama",
    ]
    st.dataframe(df_ogr[gosterim_sutunlari], use_container_width=True, hide_index=True)

    col1, col2 = st.columns(2)
    with col1:
        tek_pdf = create_individual_pdf(
            sinif_dersleri=sinif_dersleri,
            ogrenciler=ogrenciler,
            sinif=secilen_sinif,
            sube=secilen_sube,
            hedef_ogrencileri=[secilen_ogr],
            kurum_adi=kurum_adi,
            egitim_yili=egitim_yili,
        )
        st.download_button(
            label="📄 Seçili Öğrenci Raporunu İndir (Yatay PDF)",
            data=tek_pdf,
            file_name=f"{secilen_sinif}{secilen_sube}_{secilen_ogr['okul_no']}_{secilen_ogr['ad_soyad']}.pdf",
            mime="application/pdf",
            key=f"dl_tek_{secilen_sinif}_{secilen_sube}_{secilen_ogr['okul_no']}",
        )

    with col2:
        toplu_key = f"toplu_pdf_{secilen_sinif}_{secilen_sube}"
        if st.button(
            f"📚 Tüm Şube Bireysel PDF'ini Hazırla ({len(sube_ogrencileri)} Öğrenci)",
            key=f"prep_toplu_{secilen_sinif}_{secilen_sube}",
        ):
            st.session_state[toplu_key] = create_individual_pdf(
                sinif_dersleri=sinif_dersleri,
                ogrenciler=ogrenciler,
                sinif=secilen_sinif,
                sube=secilen_sube,
                hedef_ogrencileri=sube_ogrencileri,
                kurum_adi=kurum_adi,
                egitim_yili=egitim_yili,
            )

        if toplu_key in st.session_state:
            st.download_button(
                label="⬇️ Hazırlanan Toplu Şube PDF'ini İndir",
                data=st.session_state[toplu_key],
                file_name=f"{secilen_sinif}{secilen_sube}_Tum_Ogrenciler_Donem_Raporu.pdf",
                mime="application/pdf",
                key=f"dl_toplu_{secilen_sinif}_{secilen_sube}",
            )

with tab_sube:
    secilen_gorunum = st.selectbox(
        "Görüntülenecek Sınav veya Ortalama",
        options=[
            "1. Dönem 1. Sınav",
            "1. Dönem 2. Sınav",
            "1. Dönem Ortalama",
            "2. Dönem 1. Sınav",
            "2. Dönem 2. Sınav",
            "2. Dönem Ortalama",
        ],
    )
    df_matrix = get_class_matrix_table(
        sinif_dersleri=sinif_dersleri,
        ogrenciler=ogrenciler,
        sinif=secilen_sinif,
        sube=secilen_sube,
        secilen_sutun_tipi=secilen_gorunum,
    )
    st.dataframe(df_matrix, use_container_width=True, hide_index=True)
