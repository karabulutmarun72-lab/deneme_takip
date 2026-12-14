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
    page_title="E-Okul Puan Çizelgesi & Öğrenci Raporlama",
    page_icon="📊",
    layout="wide",
)


@st.cache_resource
def register_turkish_font():
    """Sistemdeki Türkçe destekli TTF fontu bir kez kaydeder."""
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
# 2. E-OKUL IOK10006R1 PDF AYRIŞTIRICI (PARSER)
# ---------------------------------------------------------
HEADER_RE = re.compile(
    r"(\d{4}-\d{4})\s+DERS\s+YILI\s+(.+?)\s+DERSİ\s+(\d+)\.\s*Sınıf\s*/\s*([A-ZÇĞİÖŞÜ])\s*Şubesi",
    re.IGNORECASE,
)

ROW_RE = re.compile(
    r"^\s*(?:\d+\s+)?(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\.\-\s]+?)\s+"
    r"(?:(?:\d+(?:[.,]\d+)?|G|M)\s+)*?(\d+[.,]\d{4})\s*$"
)


@st.cache_data(show_spinner=False)
def parse_eokul_pdf(uploaded_bytes: bytes):
    """
    E-Okul Öğretmen Puan Çizelgesi (IOK10006R1) PDF dosyasını ayrıştırır.
    Şubedeki TÜM dersleri kaydeder; puanı 0 veya boş olan derslerin kaybolmasını önler.
    """
    sinif_dersleri = defaultdict(list)
    ogrenciler = {}
    egitim_yili = "2026-2027"

    if not uploaded_bytes:
        return egitim_yili, {}, {}

    try:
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

                if ders_adi not in sinif_dersleri[sinif_key]:
                    sinif_dersleri[sinif_key].append(ders_adi)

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
                    if ogr_key not in ogrenciler:
                        ogrenciler[ogr_key] = {
                            "sinif": sinif,
                            "sube": sube,
                            "okul_no": okul_no,
                            "ad_soyad": ad_soyad,
                            "dersler": {},
                        }
                    else:
                        if len(ad_soyad) > len(ogrenciler[ogr_key]["ad_soyad"]):
                            ogrenciler[ogr_key]["ad_soyad"] = ad_soyad

                    mevcut = ogrenciler[ogr_key]["dersler"].get(ders_adi)
                    if mevcut is None or mevcut["puan_val"] == 0.0:
                        ogrenciler[ogr_key]["dersler"][ders_adi] = {
                            "puan_str": puan_str,
                            "puan_val": puan_val,
                        }
    except Exception:
        return egitim_yili, {}, {}

    return egitim_yili, dict(sinif_dersleri), ogrenciler


# ---------------------------------------------------------
# 3. RAPOR VERİ TABLOLARI OLUŞTURMA
# ---------------------------------------------------------
def get_student_full_table(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    okul_no: str,
) -> pd.DataFrame:
    """Seçilen öğrenci için şubedeki TÜM dersleri içeren tablo döndürür."""
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    ogr = ogrenciler.get((sinif, sube, str(okul_no).strip()))
    if not ogr:
        return pd.DataFrame(columns=["Sıra", "Ders Adı", "Dönem Puanı", "Sayısal Puan", "Durum"])

    rows = []
    for i, ders in enumerate(tum_dersler, start=1):
        kayit = ogr.get("dersler", {}).get(ders)
        if kayit is None:
            puan_gosterim = "-"
            puan_sayisal = None
            durum = "Puan Girilmedi"
        elif kayit["puan_val"] == 0.0:
            puan_gosterim = "0,0000"
            puan_sayisal = 0.0
            durum = "Girilmemiş / G"
        else:
            puan_gosterim = kayit["puan_str"]
            puan_sayisal = kayit["puan_val"]
            durum = "Geçti" if puan_sayisal >= 45.0 else "Geliştirilmeli (<45)"

        rows.append(
            {
                "Sıra": i,
                "Ders Adı": ders,
                "Dönem Puanı": puan_gosterim,
                "Sayısal Puan": puan_sayisal,
                "Durum": durum,
            }
        )

    return pd.DataFrame(rows)


def get_class_matrix_table(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
) -> pd.DataFrame:
    """Şubedeki tüm öğrencileri ve tüm dersleri tek bir geniş tabloda (matris) birleştirir."""
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    sube_ogrencileri = [
        v for k, v in ogrenciler.items() if k[0] == sinif and k[1] == sube
    ]
    sube_ogrencileri.sort(
        key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999
    )

    rows = []
    for ogr in sube_ogrencileri:
        row = {
            "Okul No": ogr["okul_no"],
            "Adı Soyadı": ogr["ad_soyad"],
        }
        valid_scores = []
        for ders in tum_dersler:
            kayit = ogr.get("dersler", {}).get(ders)
            if kayit is None:
                row[ders] = "-"
            elif kayit["puan_val"] == 0.0:
                row[ders] = "0,00"
            else:
                row[ders] = f"{kayit['puan_val']:.2f}".replace(".", ",")
                valid_scores.append(kayit["puan_val"])

        row["Girilen Ders"] = f"{len(valid_scores)} / {len(tum_dersler)}"
        row["Ortalama"] = (
            f"{sum(valid_scores) / len(valid_scores):.2f}".replace(".", ",")
            if valid_scores
            else "-"
        )
        rows.append(row)

    return pd.DataFrame(rows)


# ---------------------------------------------------------
# 4. REPORTLAB YATAY (LANDSCAPE) PDF RAPOR ÜRETİCİLERİ
# ---------------------------------------------------------
@st.cache_data(show_spinner=False)
def create_individual_pdf_cached(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    hedef_nos: tuple,
    kurum_adi: str,
    egitim_yili: str,
    rapor_tarihi: str,
) -> bytes:
    """Seçilen tek öğrenci veya şubedeki tüm öğrenciler için yatay bireysel rapor PDF'i üretir."""
    hedef_ogrencileri = [
        ogrenciler[(sinif, sube, str(no).strip())]
        for no in hedef_nos
        if (sinif, sube, str(no).strip()) in ogrenciler
    ]
    if not hedef_ogrencileri:
        return b""

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=1.2 * cm,
        rightMargin=1.2 * cm,
        topMargin=1.0 * cm,
        bottomMargin=1.0 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TrTitle",
        parent=styles["Heading1"],
        fontName=FONT_BOLD,
        fontSize=13,
        leading=16,
        alignment=1,
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "TrSub",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=9.5,
        leading=12,
        alignment=1,
        spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "TrCell",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=8.5,
        leading=10,
    )
    cell_bold = ParagraphStyle(
        "TrCellBold",
        parent=styles["Normal"],
        fontName=FONT_BOLD,
        fontSize=8.5,
        leading=10,
    )

    elements = []

    for idx, ogr in enumerate(hedef_ogrencileri):
        ogr_no = str(ogr.get("okul_no", "")).strip()
        ogr_ad = str(ogr.get("ad_soyad", "")).strip()

        df_ogr = get_student_full_table(sinif_dersleri, ogrenciler, sinif, sube, ogr_no)
        girilen_puanlar = (
            [p for p in df_ogr["Sayısal Puan"].dropna() if p > 0]
            if not df_ogr.empty
            else []
        )
        ortalama = (
            f"{sum(girilen_puanlar) / len(girilen_puanlar):.2f}".replace(".", ",")
            if girilen_puanlar
            else "-"
        )

        elements.append(Paragraph(str(kurum_adi).upper(), title_style))
        elements.append(
            Paragraph(
                f"{egitim_yili} Eğitim-Öğretim Yılı Bireysel Ders Puanları Raporu | Tarih: {rapor_tarihi}",
                subtitle_style,
            )
        )

        info_data = [
            [
                Paragraph("<b>Öğrenci Adı Soyadı:</b>", cell_bold),
                Paragraph(ogr_ad, cell_style),
                Paragraph("<b>Sınıf / Şube:</b>", cell_bold),
                Paragraph(f"{sinif}. Sınıf / {sube} Şubesi", cell_style),
            ],
            [
                Paragraph("<b>Okul Numarası:</b>", cell_bold),
                Paragraph(ogr_no, cell_style),
                Paragraph("<b>Girilen Ders / Ağırlıksız Ort.:</b>", cell_bold),
                Paragraph(
                    f"{len(girilen_puanlar)} / {len(df_ogr)} Ders  |  Ort: {ortalama}",
                    cell_style,
                ),
            ],
        ]
        info_table = Table(info_data, colWidths=[4.2 * cm, 9.5 * cm, 5.5 * cm, 7.8 * cm])
        info_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                    ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#94A3B8")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(info_table)
        elements.append(Spacer(1, 0.35 * cm))

        table_data = [
            [
                Paragraph("<b>Sıra</b>", cell_bold),
                Paragraph("<b>Ders Adı</b>", cell_bold),
                Paragraph("<b>Dönem Puanı</b>", cell_bold),
                Paragraph("<b>Durum / Değerlendirme</b>", cell_bold),
            ]
        ]

        for _, row in df_ogr.iterrows():
            table_data.append(
                [
                    Paragraph(str(row["Sıra"]), cell_style),
                    Paragraph(str(row["Ders Adı"]), cell_style),
                    Paragraph(str(row["Dönem Puanı"]), cell_bold),
                    Paragraph(str(row["Durum"]), cell_style),
                ]
            )

        ders_table = Table(
            table_data,
            colWidths=[1.6 * cm, 13.4 * cm, 4.5 * cm, 7.5 * cm],
            repeatRows=1,
        )
        ders_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#64748B")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("ALIGN", (0, 0), (0, -1), "CENTER"),
                    ("ALIGN", (2, 0), (2, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(ders_table)

        if idx < len(hedef_ogrencileri) - 1:
            elements.append(PageBreak())

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


@st.cache_data(show_spinner=False)
def create_class_matrix_pdf_cached(
    df_matrix: pd.DataFrame,
    sinif: int,
    sube: str,
    kurum_adi: str,
    egitim_yili: str,
) -> bytes:
    """Şubedeki tüm öğrencileri ve tüm dersleri tek yatay çizelgede PDF olarak üretir."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=0.8 * cm,
        rightMargin=0.8 * cm,
        topMargin=0.8 * cm,
        bottomMargin=0.8 * cm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MatrixTitle",
        parent=styles["Heading1"],
        fontName=FONT_BOLD,
        fontSize=12,
        leading=14,
        alignment=1,
        spaceAfter=6,
    )
    hdr_style = ParagraphStyle(
        "MatrixHdr",
        parent=styles["Normal"],
        fontName=FONT_BOLD,
        fontSize=6.8,
        leading=8,
        textColor=colors.white,
        alignment=1,
    )
    cell_style = ParagraphStyle(
        "MatrixCell",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=7.2,
        leading=8.5,
        alignment=1,
    )
    name_style = ParagraphStyle(
        "MatrixName",
        parent=styles["Normal"],
        fontName=FONT_REGULAR,
        fontSize=7.2,
        leading=8.5,
        alignment=0,
    )

    elements = [
        Paragraph(
            f"{str(kurum_adi).upper()} — {egitim_yili} {sinif}. SINIF / {sube} ŞUBESİ TÜM DERSLER PUAN ÇİZELGESİ",
            title_style,
        )
    ]

    cols = list(df_matrix.columns) if not df_matrix.empty else ["Okul No", "Adı Soyadı"]
    table_data = [[Paragraph(str(c), hdr_style) for c in cols]]

    for _, row in df_matrix.iterrows():
        r_cells = []
        for c in cols:
            st_use = name_style if c == "Adı Soyadı" else cell_style
            r_cells.append(Paragraph(str(row.get(c, "-")), st_use))
        table_data.append(r_cells)

    usable_width = landscape(A4)[0] - 1.6 * cm
    no_w = 1.2 * cm
    name_w = 4.2 * cm
    stat_w = 1.5 * cm
    ders_cols_count = max(1, len(cols) - 4)
    ders_w = max(1.1 * cm, (usable_width - (no_w + name_w + 2 * stat_w)) / ders_cols_count)

    col_widths = []
    for c in cols:
        if c == "Okul No":
            col_widths.append(no_w)
        elif c == "Adı Soyadı":
            col_widths.append(name_w)
        elif c in ("Girilen Ders", "Ortalama"):
            col_widths.append(stat_w)
        else:
            col_widths.append(ders_w)

    matrix_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    matrix_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#475569")),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    elements.append(matrix_table)

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------
# 5. E-OKUL SINAVLARI YARDIMCI FONKSİYONLARI
# ---------------------------------------------------------
if "eokul_sinav_dersleri" not in st.session_state:
    st.session_state["eokul_sinav_dersleri"] = {}
if "eokul_sinav_ogrenciler" not in st.session_state:
    st.session_state["eokul_sinav_ogrenciler"] = {}
if "eokul_sinav_yil" not in st.session_state:
    st.session_state["eokul_sinav_yil"] = "2026-2027"
if "eokul_sinav_durum" not in st.session_state:
    st.session_state["eokul_sinav_durum"] = {}


def merge_eokul_exam_pdf(donem: str, sinav: str, uploaded_bytes: bytes):
    slot_key = f"D{1 if '1.' in donem else 2}_S{1 if '1.' in sinav else 2}"
    yil, parsed_dersler, parsed_ogrenciler = parse_eokul_pdf(uploaded_bytes)
    if not parsed_dersler or not parsed_ogrenciler:
        return False, "PDF içinde uygun E-Okul ders/öğrenci kaydı bulunamadı."

    st.session_state["eokul_sinav_yil"] = yil
    for sinif_key, ders_list in parsed_dersler.items():
        existing = st.session_state["eokul_sinav_dersleri"].setdefault(sinif_key, [])
        for d in ders_list:
            if d not in existing:
                existing.append(d)

    for ogr_key, ogr_info in parsed_ogrenciler.items():
        if ogr_key not in st.session_state["eokul_sinav_ogrenciler"]:
            st.session_state["eokul_sinav_ogrenciler"][ogr_key] = {
                "sinif": ogr_info["sinif"],
                "sube": ogr_info["sube"],
                "okul_no": ogr_info["okul_no"],
                "ad_soyad": ogr_info["ad_soyad"],
                "sinavlar": {"D1_S1": {}, "D1_S2": {}, "D2_S1": {}, "D2_S2": {}},
            }
        elif len(ogr_info["ad_soyad"]) > len(st.session_state["eokul_sinav_ogrenciler"][ogr_key]["ad_soyad"]):
            st.session_state["eokul_sinav_ogrenciler"][ogr_key]["ad_soyad"] = ogr_info["ad_soyad"]

        st.session_state["eokul_sinav_ogrenciler"][ogr_key]["sinavlar"][slot_key] = ogr_info["dersler"]

    st.session_state["eokul_sinav_durum"][slot_key] = {
        "donem": donem,
        "sinav": sinav,
        "ogrenci_sayisi": len(parsed_ogrenciler),
        "saat": datetime.now().strftime("%H:%M:%S"),
    }
    return True, f"{donem} - {sinav} kayıtları eklendi/güncellendi."


def calc_term_avg(s1_dict: dict, s2_dict: dict, ders: str):
    k1, k2 = s1_dict.get(ders), s2_dict.get(ders)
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


def get_student_exams_table(ders_map: dict, ogr_map: dict, sinif: int, sube: str, okul_no: str) -> pd.DataFrame:
    tum_dersler = ders_map.get((sinif, sube), [])
    ogr = ogr_map.get((sinif, sube, str(okul_no).strip()))
    if not ogr:
        return pd.DataFrame(
            columns=[
                "Sıra",
                "Ders Adı",
                "1. Dönem 1. Sınav",
                "1. Dönem 2. Sınav",
                "1. Dönem Ortalama",
                "2. Dönem 1. Sınav",
                "2. Dönem 2. Sınav",
                "2. Dönem Ortalama",
            ]
        )

    s = ogr.get("sinavlar", {})
    d1_s1, d1_s2 = s.get("D1_S1", {}), s.get("D1_S2", {})
    d2_s1, d2_s2 = s.get("D2_S1", {}), s.get("D2_S2", {})

    rows = []
    for i, ders in enumerate(tum_dersler, start=1):
        p_d1_s1 = d1_s1.get(ders)["puan_str"] if d1_s1.get(ders) is not None else "-"
        p_d1_s2 = d1_s2.get(ders)["puan_str"] if d1_s2.get(ders) is not None else "-"
        p_d1_ort, _ = calc_term_avg(d1_s1, d1_s2, ders)

        p_d2_s1 = d2_s1.get(ders)["puan_str"] if d2_s1.get(ders) is not None else "-"
        p_d2_s2 = d2_s2.get(ders)["puan_str"] if d2_s2.get(ders) is not None else "-"
        p_d2_ort, _ = calc_term_avg(d2_s1, d2_s2, ders)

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
            }
        )
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False)
def create_student_exams_pdf_cached(
    df_sinav: pd.DataFrame,
    ogr_no: str,
    ogr_ad: str,
    sinif: int,
    sube: str,
    kurum_adi: str,
    yil: str,
    rapor_tarihi: str,
) -> bytes:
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
    t_style = ParagraphStyle(
        "ExT", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12.5, alignment=1, spaceAfter=3
    )
    s_style = ParagraphStyle(
        "ExS", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=9, alignment=1, spaceAfter=8
    )
    b_style = ParagraphStyle(
        "ExB", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.8, alignment=1
    )
    c_style = ParagraphStyle(
        "ExC", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8, alignment=1
    )
    l_style = ParagraphStyle(
        "ExL", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8, alignment=0
    )

    elements = [
        Paragraph(str(kurum_adi).upper(), t_style),
        Paragraph(
            f"{yil} Eğitim-Öğretim Yılı E-Okul Sınav ve Dönem Ortalama Raporu | Tarih: {rapor_tarihi}",
            s_style,
        ),
        Paragraph(
            f"<b>Öğrenci:</b> {ogr_no} - {ogr_ad}   |   <b>Sınıf / Şube:</b> {sinif}. Sınıf / {sube} Şubesi",
            b_style,
        ),
        Spacer(1, 0.25 * cm),
    ]

    cols = list(df_sinav.columns)
    data = [[Paragraph(f"<b>{c}</b>", b_style) for c in cols]]
    for _, r in df_sinav.iterrows():
        data.append(
            [
                Paragraph(str(r.get(c, "-")), l_style if c == "Ders Adı" else c_style)
                for c in cols
            ]
        )

    col_widths = [1.2 * cm, 8.5 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm]
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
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
    elements.append(tbl)
    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------
# 6. STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
st.title("📊 E-Okul Puan Çizelgesi ve Öğrenci Raporlama Sistemi")
rapor_tarihi = datetime.now().strftime("%d.%m.%Y")

with st.sidebar:
    st.header("⚙️ Kurum ve Dosya Ayarları")
    kurum_adi = st.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")
    uploaded_file = st.file_uploader("E-Okul Puan Çizelgesi PDF Yükle", type=["pdf"])

ana_sekme_cizelge, ana_sekme_sinavlar = st.tabs(
    ["📋 Puan Çizelgesi & Öğrenci Raporlama", "📝 E-Okul Sınavları"]
)

# ---------------------------------------------------------
# SEKME 1: PUAN ÇİZELGESİ & ÖĞRENCİ RAPORLAMA
# ---------------------------------------------------------
with ana_sekme_cizelge:
    st.caption(
        "IOK10006R1 PDF çıktısındaki tüm dersleri şube bazında birleştirir; puanı boş/0 olan dersleri atlamadan raporlar."
    )

    if not uploaded_file:
        st.info(
            "Soldaki menüden E-Okul'dan indirdiğiniz **Öğretmen Puan Çizelgesi (IOK10006R1)** PDF dosyasını yükleyin."
        )
    else:
        egitim_yili, sinif_dersleri, ogrenciler = parse_eokul_pdf(uploaded_file.getvalue())

        if not sinif_dersleri or not ogrenciler:
            st.error("PDF içerisinde E-Okul puan çizelgesi formatına uygun ders veya öğrenci kaydı bulunamadı.")
        else:
            sinif_subeler = sorted(sinif_dersleri.keys(), key=lambda x: (x[0], x[1]))
            secilen_sinif_sube = st.selectbox(
                "Sınıf ve Şube Seçin",
                options=sinif_subeler,
                format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi ({len(sinif_dersleri[x])} Ders Tespit Edildi)",
                key="cizelge_sinif_sube",
            )

            secilen_sinif, secilen_sube = secilen_sinif_sube
            subedeki_dersler = sinif_dersleri.get(secilen_sinif_sube, [])

            with st.expander(
                f"📚 {secilen_sinif}. Sınıf / {secilen_sube} Şubesinde Tespit Edilen Tüm Dersler ({len(subedeki_dersler)} Ders)",
                expanded=False,
            ):
                st.write(", ".join(subedeki_dersler))

            tab_bireysel, tab_sinif = st.tabs(
                ["👤 Bireysel Öğrenci Raporu", "🏫 Şube Geneli Tüm Dersler Matrisi"]
            )

            sube_ogrencileri = [
                v for k, v in ogrenciler.items() if k[0] == secilen_sinif and k[1] == secilen_sube
            ]
            sube_ogrencileri.sort(
                key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999
            )

            with tab_bireysel:
                if not sube_ogrencileri:
                    st.warning("Bu şubeye ait öğrenci kaydı bulunamadı.")
                else:
                    secilen_ogr = st.selectbox(
                        "Öğrenci Seçin",
                        options=sube_ogrencileri,
                        format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}",
                        key="cizelge_secilen_ogr",
                    )

                    df_ogr = get_student_full_table(
                        sinif_dersleri=sinif_dersleri,
                        ogrenciler=ogrenciler,
                        sinif=secilen_sinif,
                        sube=secilen_sube,
                        okul_no=secilen_ogr["okul_no"],
                    )
                    st.dataframe(
                        df_ogr[["Sıra", "Ders Adı", "Dönem Puanı", "Durum"]],
                        use_container_width=True,
                        hide_index=True,
                    )

                    col1, col2 = st.columns(2)

                    with col1:
                        tek_pdf = create_individual_pdf_cached(
                            sinif_dersleri=sinif_dersleri,
                            ogrenciler=ogrenciler,
                            sinif=secilen_sinif,
                            sube=secilen_sube,
                            hedef_nos=(str(secilen_ogr["okul_no"]),),
                            kurum_adi=kurum_adi,
                            egitim_yili=egitim_yili,
                            rapor_tarihi=rapor_tarihi,
                        )
                        st.download_button(
                            label="📄 Seçili Öğrenci Raporunu İndir (Yatay PDF)",
                            data=tek_pdf,
                            file_name=f"{secilen_sinif}{secilen_sube}_{secilen_ogr['okul_no']}_{secilen_ogr['ad_soyad']}.pdf",
                            mime="application/pdf",
                            key=f"tek_pdf_{secilen_sinif}_{secilen_sube}_{secilen_ogr['okul_no']}",
                        )

                    with col2:
                        toplu_key = f"toplu_pdf_bytes_{secilen_sinif}_{secilen_sube}"
                        if st.button(
                            f"📚 Tüm Şube Bireysel PDF'ini Hazırla ({len(sube_ogrencileri)} Öğrenci)",
                            key=f"btn_hazirla_{secilen_sinif}_{secilen_sube}",
                        ):
                            st.session_state[toplu_key] = create_individual_pdf_cached(
                                sinif_dersleri=sinif_dersleri,
                                ogrenciler=ogrenciler,
                                sinif=secilen_sinif,
                                sube=secilen_sube,
                                hedef_nos=tuple(str(o["okul_no"]) for o in sube_ogrencileri),
                                kurum_adi=kurum_adi,
                                egitim_yili=egitim_yili,
                                rapor_tarihi=rapor_tarihi,
                            )

                        if toplu_key in st.session_state:
                            st.download_button(
                                label="⬇️ Hazırlanan Toplu Şube PDF'ini İndir",
                                data=st.session_state[toplu_key],
                                file_name=f"{secilen_sinif}{secilen_sube}_Tum_Ogrenciler_Bireysel_Rapor.pdf",
                                mime="application/pdf",
                                key=f"dl_toplu_{secilen_sinif}_{secilen_sube}",
                            )

            with tab_sinif:
                df_matrix = get_class_matrix_table(
                    sinif_dersleri=sinif_dersleri,
                    ogrenciler=ogrenciler,
                    sinif=secilen_sinif,
                    sube=secilen_sube,
                )
                st.dataframe(df_matrix, use_container_width=True, hide_index=True)

                matrix_pdf = create_class_matrix_pdf_cached(
                    df_matrix=df_matrix,
                    sinif=secilen_sinif,
                    sube=secilen_sube,
                    kurum_adi=kurum_adi,
                    egitim_yili=egitim_yili,
                )
                st.download_button(
                    label="🖨️ Şube Geneli Tüm Dersler Çizelgesini İndir (Yatay PDF)",
                    data=matrix_pdf,
                    file_name=f"{secilen_sinif}{secilen_sube}_Sinif_Puan_Matrisi.pdf",
                    mime="application/pdf",
                    key=f"matrix_pdf_{secilen_sinif}_{secilen_sube}",
                )

# ---------------------------------------------------------
# SEKME 2: E-OKUL SINAVLARI
# ---------------------------------------------------------
with ana_sekme_sinavlar:
    st.caption(
        "1. Dönem (1. Sınav, 2. Sınav, 1. Dönem Ortalama) ve 2. Dönem (1. Sınav, 2. Sınav, 2. Dönem Ortalama) E-Okul sınavlarını birleştirir."
    )

    u_col1, u_col2, u_col3 = st.columns([1.2, 1.2, 2.6])
    with u_col1:
        s_donem = st.selectbox("Dönem Seçin", ["1. Dönem", "2. Dönem"], key="ex_donem")
    with u_col2:
        s_sinav = st.selectbox("Sınav Seçin", ["1. Sınav", "2. Sınav"], key="ex_sinav")
    with u_col3:
        ex_pdf = st.file_uploader(
            f"{s_donem} - {s_sinav} E-Okul PDF Yükle",
            type=["pdf"],
            key=f"ex_uploader_{s_donem}_{s_sinav}",
        )

    if ex_pdf is not None:
        sig = f"{s_donem}_{s_sinav}_{ex_pdf.name}_{ex_pdf.size}"
        if st.session_state.get("last_ex_sig") != sig:
            ok, msg = merge_eokul_exam_pdf(s_donem, s_sinav, ex_pdf.getvalue())
            st.session_state["last_ex_sig"] = sig
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    durum = st.session_state["eokul_sinav_durum"]
    st.write(
        " • ".join(
            [
                f"**1.D1:** {'✅' if 'D1_S1' in durum else '⬜'}",
                f"**1.D2:** {'✅' if 'D1_S2' in durum else '⬜'}",
                f"**2.D1:** {'✅' if 'D2_S1' in durum else '⬜'}",
                f"**2.D2:** {'✅' if 'D2_S2' in durum else '⬜'}",
            ]
        )
    )

    ders_map = st.session_state["eokul_sinav_dersleri"]
    ogr_map = st.session_state["eokul_sinav_ogrenciler"]
    yil = st.session_state["eokul_sinav_yil"]

    if not ders_map or not ogr_map:
        st.info("Yukarıdan dönem ve sınav seçip E-Okul sınav PDF dosyalarını yükleyin.")
    else:
        sube_list = sorted(ders_map.keys(), key=lambda x: (x[0], x[1]))
        sec_ss = st.selectbox(
            "Sınıf ve Şube Seçin",
            options=sube_list,
            format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi",
            key="ex_sube_sec",
        )
        ex_sinif, ex_sube = sec_ss
        ex_ogrenciler = [v for k, v in ogr_map.items() if k[0] == ex_sinif and k[1] == ex_sube]
        ex_ogrenciler.sort(key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999)

        if not ex_ogrenciler:
            st.warning("Bu şubeye ait öğrenci kaydı bulunamadı.")
        else:
            sec_ex_ogr = st.selectbox(
                "Öğrenci Seçin",
                options=ex_ogrenciler,
                format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}",
                key="ex_ogr_sec",
            )

            df_ex = get_student_exams_table(ders_map, ogr_map, ex_sinif, ex_sube, sec_ex_ogr["okul_no"])
            st.dataframe(df_ex, use_container_width=True, hide_index=True)

            ex_pdf_bytes = create_student_exams_pdf_cached(
                df_sinav=df_ex,
                ogr_no=str(sec_ex_ogr.get("okul_no", "")),
                ogr_ad=str(sec_ex_ogr.get("ad_soyad", "")),
                sinif=ex_sinif,
                sube=ex_sube,
                kurum_adi=kurum_adi,
                yil=yil,
                rapor_tarihi=rapor_tarihi,
            )
            st.download_button(
                label="📄 Öğrenci E-Okul Sınav Raporunu İndir (Yatay PDF)",
                data=ex_pdf_bytes,
                file_name=f"{ex_sinif}{ex_sube}_{sec_ex_ogr['okul_no']}_{sec_ex_ogr['ad_soyad']}_Sinavlar.pdf",
                mime="application/pdf",
                key=f"dl_ex_{ex_sinif}_{ex_sube}_{sec_ex_ogr['okul_no']}",
            )
