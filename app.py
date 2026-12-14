import io
import json
import os
import re
import tempfile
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
    page_title="Denemeler & E-Okul Sınav Raporlama",
    page_icon="📊",
    layout="wide",
)

DATA_DIR = os.path.join(tempfile.gettempdir(), "deneme_eokul_depo")
os.makedirs(DATA_DIR, exist_ok=True)
PERSIST_PATH = os.path.join(DATA_DIR, "veriler.json")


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
# 2. KALICI DEPO YARDIMCILARI (SEN SİLMEYENE KADAR)
# ---------------------------------------------------------
def empty_store() -> dict:
    return {
        "kurum_adi": "MEHMET AKİF İNAN ORTAOKULU",
        "denemeler": {
            "egitim_yili": "2026-2027",
            "dosyalar": [],
            "sinif_dersleri": {},
            "ogrenciler": {},
        },
        "eokul": {
            "egitim_yili": "2026-2027",
            "dosyalar": [],
            "dersler": {},
            "ogrenciler": {},
        },
    }


def _to_store(raw: dict) -> dict:
    base = empty_store()
    if not isinstance(raw, dict):
        return base

    base["kurum_adi"] = raw.get("kurum_adi", base["kurum_adi"])

    d_raw = raw.get("denemeler", {})
    base["denemeler"]["egitim_yili"] = d_raw.get("egitim_yili", "2026-2027")
    base["denemeler"]["dosyalar"] = list(d_raw.get("dosyalar", []))
    for k_str, d_list in d_raw.get("sinif_dersleri", {}).items():
        if "|" in k_str:
            s_str, sb_str = k_str.split("|", 1)
            if s_str.isdigit():
                base["denemeler"]["sinif_dersleri"][(int(s_str), sb_str)] = list(d_list)
    for k_str, o_val in d_raw.get("ogrenciler", {}).items():
        if "|" in k_str:
            s_str, sb_str, no_str = k_str.split("|", 2)
            if s_str.isdigit():
                base["denemeler"]["ogrenciler"][(int(s_str), sb_str, no_str)] = o_val

    e_raw = raw.get("eokul", {})
    base["eokul"]["egitim_yili"] = e_raw.get("egitim_yili", "2026-2027")
    base["eokul"]["dosyalar"] = list(e_raw.get("dosyalar", []))
    for k_str, d_list in e_raw.get("dersler", {}).items():
        if "|" in k_str:
            s_str, sb_str = k_str.split("|", 1)
            if s_str.isdigit():
                base["eokul"]["dersler"][(int(s_str), sb_str)] = list(d_list)
    for k_str, o_val in e_raw.get("ogrenciler", {}).items():
        if "|" in k_str:
            s_str, sb_str, no_str = k_str.split("|", 2)
            if s_str.isdigit():
                base["eokul"]["ogrenciler"][(int(s_str), sb_str, no_str)] = o_val

    return base


def _from_store(store: dict) -> dict:
    return {
        "kurum_adi": store.get("kurum_adi", "MEHMET AKİF İNAN ORTAOKULU"),
        "denemeler": {
            "egitim_yili": store["denemeler"].get("egitim_yili", "2026-2027"),
            "dosyalar": store["denemeler"].get("dosyalar", []),
            "sinif_dersleri": {
                f"{k[0]}|{k[1]}": v
                for k, v in store["denemeler"].get("sinif_dersleri", {}).items()
            },
            "ogrenciler": {
                f"{k[0]}|{k[1]}|{k[2]}": v
                for k, v in store["denemeler"].get("ogrenciler", {}).items()
            },
        },
        "eokul": {
            "egitim_yili": store["eokul"].get("egitim_yili", "2026-2027"),
            "dosyalar": store["eokul"].get("dosyalar", []),
            "dersler": {
                f"{k[0]}|{k[1]}": v
                for k, v in store["eokul"].get("dersler", {}).items()
            },
            "ogrenciler": {
                f"{k[0]}|{k[1]}|{k[2]}": v
                for k, v in store["eokul"].get("ogrenciler", {}).items()
            },
        },
    }


def load_store() -> dict:
    if not os.path.exists(PERSIST_PATH):
        return empty_store()
    try:
        with open(PERSIST_PATH, "r", encoding="utf-8") as f:
            return _to_store(json.load(f))
    except Exception:
        return empty_store()


def save_store(store: dict):
    try:
        with open(PERSIST_PATH, "w", encoding="utf-8") as f:
            json.dump(_from_store(store), f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------
# 3. DENEMELER (IOK10006R1 PDF) AYRIŞTIRICI VE TABLOLARI
# ---------------------------------------------------------
HEADER_RE = re.compile(
    r"(\d{4}-\d{4})\s+DERS\s+YILI\s+(.+?)\s+DERSİ\s+(\d+)\.\s*Sınıf\s*/\s*([A-ZÇĞİÖŞÜ])\s*Şubesi",
    re.IGNORECASE,
)

ROW_RE = re.compile(
    r"^\s*(?:\d+\s+)?(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\.\-\s]+?)\s+"
    r"(?:(?:\d+(?:[.,]\d+)?|G|M)\s+)*?(\d+[.,]\d{4})\s*$"
)


def parse_eokul_pdf(uploaded_bytes: bytes):
    """
    Öğretmen Puan Çizelgesi (IOK10006R1) PDF dosyasını ayrıştırır.
    Şubedeki TÜM dersleri kaydeder; puanı 0 veya boş olan derslerin kaybolmasını önler.
    """
    sinif_dersleri = defaultdict(list)
    ogrenciler = {}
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

    return egitim_yili, dict(sinif_dersleri), ogrenciler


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


def create_individual_pdf(
    sinif_dersleri: dict,
    ogrenciler: dict,
    sinif: int,
    sube: str,
    hedef_ogrencileri: list,
    kurum_adi: str,
    egitim_yili: str,
) -> bytes:
    """Seçilen tek öğrenci veya şubedeki tüm öğrenciler için yatay bireysel rapor PDF'i üretir."""
    if not hedef_ogrencileri:
        hedef_ogrencileri = []
    elif isinstance(hedef_ogrencileri, dict):
        hedef_ogrencileri = [hedef_ogrencileri]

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
                f"{egitim_yili} Eğitim-Öğretim Yılı Bireysel Ders Puanları Raporu | Tarih: {datetime.now().strftime('%d.%m.%Y')}",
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


def create_class_matrix_pdf(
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
# 4. E-OKUL SINAVLARI (EXCEL) AYRIŞTIRICI VE PDF
# ---------------------------------------------------------
def parse_eokul_excel(
    file_bytes: bytes,
    file_name: str,
    fallback_sinif: int = 8,
    fallback_sube: str = "A",
    fallback_ders: str = "TÜRKÇE",
):
    engine = "xlrd" if file_name.lower().endswith(".xls") else "openpyxl"
    xls = pd.ExcelFile(io.BytesIO(file_bytes), engine=engine)
    sinif_dersleri = defaultdict(list)
    ogrenciler = {}
    egitim_yili = "2026-2027"

    for sheet_name in xls.sheet_names:
        raw_df = pd.read_excel(xls, sheet_name=sheet_name, header=None)
        if raw_df.empty:
            continue

        cur_sinif = fallback_sinif
        cur_sube = fallback_sube.strip().upper() or "A"
        cur_ders = fallback_ders.strip().upper() or sheet_name.strip().upper()
        col_idx = {}

        for _, row in raw_df.iterrows():
            cells = [str(x).strip() if pd.notna(x) else "" for x in row.tolist()]
            joined = " ".join(c for c in cells if c)
            if not joined:
                continue

            hm = HEADER_RE.search(joined)
            if hm:
                egitim_yili = hm.group(1).strip()
                cur_ders = re.sub(r"\s+", " ", hm.group(2)).strip().upper()
                cur_sinif = int(hm.group(3))
                cur_sube = hm.group(4).strip().upper()
                if cur_ders not in sinif_dersleri[(cur_sinif, cur_sube)]:
                    sinif_dersleri[(cur_sinif, cur_sube)].append(cur_ders)
                continue

            upper_cells = [c.upper() for c in cells]
            if any("OKUL NO" in c or c == "NO" for c in upper_cells) and any(
                "ADI SOYADI" in c or "AD SOYAD" in c or "ÖĞRENCİ" in c for c in upper_cells
            ):
                col_idx = {}
                for i, c in enumerate(upper_cells):
                    if "OKUL NO" in c or c == "NO":
                        col_idx["no"] = i
                    elif "ADI SOYADI" in c or "AD SOYAD" in c or "ÖĞRENCİ" in c:
                        col_idx["ad"] = i
                    elif "DERS" in c and "YILI" not in c:
                        col_idx["ders"] = i
                    elif "SINIF" in c:
                        col_idx["sinif"] = i
                    elif "ŞUBE" in c or "SUBE" in c:
                        col_idx["sube"] = i
                    elif "1. SINAV" in c or "1. YAZILI" in c or c == "S1":
                        col_idx["s1"] = i
                    elif "2. SINAV" in c or "2. YAZILI" in c or c == "S2":
                        col_idx["s2"] = i
                    elif "PUAN" in c or "NOT" in c or "ORT" in c:
                        col_idx.setdefault("puan", i)
                if cur_ders not in sinif_dersleri[(cur_sinif, cur_sube)] and "ders" not in col_idx:
                    sinif_dersleri[(cur_sinif, cur_sube)].append(cur_ders)
                continue

            if "no" in col_idx and "ad" in col_idx:
                no_val = cells[col_idx["no"]] if col_idx["no"] < len(cells) else ""
                ad_val = cells[col_idx["ad"]] if col_idx["ad"] < len(cells) else ""
                no_clean = re.sub(r"\.0$", "", no_val).strip()
                if not no_clean.isdigit() or not ad_val:
                    continue

                row_sinif = cur_sinif
                row_sube = cur_sube
                if "sinif" in col_idx and col_idx["sinif"] < len(cells) and cells[col_idx["sinif"]]:
                    m_s = re.search(r"\d+", cells[col_idx["sinif"]])
                    if m_s:
                        row_sinif = int(m_s.group(0))
                if "sube" in col_idx and col_idx["sube"] < len(cells) and cells[col_idx["sube"]]:
                    row_sube = cells[col_idx["sube"]].strip().upper()

                row_ders = cur_ders
                if "ders" in col_idx and col_idx["ders"] < len(cells) and cells[col_idx["ders"]]:
                    row_ders = cells[col_idx["ders"]].strip().upper()

                if row_ders not in sinif_dersleri[(row_sinif, row_sube)]:
                    sinif_dersleri[(row_sinif, row_sube)].append(row_ders)

                ogr_key = (row_sinif, row_sube, no_clean)
                if ogr_key not in ogrenciler:
                    ogrenciler[ogr_key] = {
                        "sinif": row_sinif,
                        "sube": row_sube,
                        "okul_no": no_clean,
                        "ad_soyad": re.sub(r"\s+", " ", ad_val).strip().upper(),
                        "ders_puanlari": {},
                    }

                def parse_score(cell_str: str):
                    if not cell_str or cell_str.upper() in ("G", "M", "-", "NAN", "NONE"):
                        return None
                    m_num = re.search(r"\d+(?:[.,]\d+)?", cell_str.replace(",", "."))
                    return float(m_num.group(0)) if m_num else None

                s1_val = parse_score(cells[col_idx["s1"]]) if "s1" in col_idx and col_idx["s1"] < len(cells) else None
                s2_val = parse_score(cells[col_idx["s2"]]) if "s2" in col_idx and col_idx["s2"] < len(cells) else None
                p_val = parse_score(cells[col_idx["puan"]]) if "puan" in col_idx and col_idx["puan"] < len(cells) else None

                ogrenciler[ogr_key]["ders_puanlari"][row_ders] = {
                    "s1": s1_val,
                    "s2": s2_val,
                    "puan": p_val,
                }

    return egitim_yili, dict(sinif_dersleri), ogrenciler


def create_eokul_exams_pdf(df_sinav: pd.DataFrame, ogr: dict, sinif: int, sube: str, kurum_adi: str, yil: str) -> bytes:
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
    t_style = ParagraphStyle("ExT", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12.5, alignment=1, spaceAfter=3)
    s_style = ParagraphStyle("ExS", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=9, alignment=1, spaceAfter=8)
    b_style = ParagraphStyle("ExB", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.8, alignment=1)
    c_style = ParagraphStyle("ExC", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8, alignment=1)
    l_style = ParagraphStyle("ExL", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8, alignment=0)

    elements = [
        Paragraph(str(kurum_adi).upper(), t_style),
        Paragraph(
            f"{yil} Eğitim-Öğretim Yılı E-Okul Sınav ve Dönem Ortalama Raporu | Tarih: {datetime.now().strftime('%d.%m.%Y')}",
            s_style,
        ),
        Paragraph(
            f"<b>Öğrenci:</b> {ogr['okul_no']} - {ogr['ad_soyad']}   |   <b>Sınıf / Şube:</b> {sinif}. Sınıf / {sube} Şubesi",
            b_style,
        ),
        Spacer(1, 0.25 * cm),
    ]

    cols = list(df_sinav.columns)
    data = [[Paragraph(f"<b>{c}</b>", b_style) for c in cols]]
    for _, r in df_sinav.iterrows():
        data.append([Paragraph(str(r[c]), l_style if c == "Ders Adı" else c_style) for c in cols])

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
# 5. STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
if "depo" not in st.session_state:
    st.session_state["depo"] = load_store()

depo = st.session_state["depo"]
st.title("📊 Denemeler ve E-Okul Sınav Raporlama Sistemi")

with st.sidebar:
    st.header("⚙️ Kurum ve Dosya Ayarları")
    yeni_kurum = st.text_input("Okul / Kurum Adı", value=depo.get("kurum_adi", "MEHMET AKİF İNAN ORTAOKULU"))
    if yeni_kurum != depo.get("kurum_adi"):
        depo["kurum_adi"] = yeni_kurum
        save_store(depo)
    kurum_adi = depo["kurum_adi"]

    uploaded_file = st.file_uploader("Deneme / Puan Çizelgesi PDF Yükle", type=["pdf"])
    if uploaded_file is not None:
        pdf_sig = f"{uploaded_file.name}_{uploaded_file.size}"
        if st.session_state.get("last_deneme_pdf_sig") != pdf_sig:
            yil_d, ders_d, ogr_d = parse_eokul_pdf(uploaded_file.getvalue())
            st.session_state["last_deneme_pdf_sig"] = pdf_sig
            if ders_d and ogr_d:
                depo["denemeler"]["egitim_yili"] = yil_d
                for sk, d_list in ders_d.items():
                    mevcut = depo["denemeler"]["sinif_dersleri"].setdefault(sk, [])
                    for d in d_list:
                        if d not in mevcut:
                            mevcut.append(d)
                for ok, ov in ogr_d.items():
                    kayit = depo["denemeler"]["ogrenciler"].setdefault(
                        ok,
                        {
                            "sinif": ov["sinif"],
                            "sube": ov["sube"],
                            "okul_no": ov["okul_no"],
                            "ad_soyad": ov["ad_soyad"],
                            "dersler": {},
                        },
                    )
                    if len(ov["ad_soyad"]) > len(kayit["ad_soyad"]):
                        kayit["ad_soyad"] = ov["ad_soyad"]
                    for d_ad, p_val in ov["dersler"].items():
                        eski = kayit["dersler"].get(d_ad)
                        if eski is None or eski["puan_val"] == 0.0:
                            kayit["dersler"][d_ad] = p_val
                if uploaded_file.name not in depo["denemeler"]["dosyalar"]:
                    depo["denemeler"]["dosyalar"].append(uploaded_file.name)
                save_store(depo)

    if depo["denemeler"]["dosyalar"]:
        st.caption("Kayıtlı Deneme PDF'ler: " + ", ".join(depo["denemeler"]["dosyalar"]))
        if st.button("🗑️ Deneme Kayıtlarını Sil", key="sil_denemeler"):
            depo["denemeler"] = {
                "egitim_yili": "2026-2027",
                "dosyalar": [],
                "sinif_dersleri": {},
                "ogrenciler": {},
            }
            save_store(depo)
            st.rerun()

ana_sekme_denemeler, ana_sekme_eokul = st.tabs(
    ["📋 Denemeler", "📗 E-Okul Sınavları"]
)

# ---------------------------------------------------------
# SEKME 1: DENEMELER (ÖNCEKİ YAPI AYNEN KORUNDU)
# ---------------------------------------------------------
with ana_sekme_denemeler:
    st.caption(
        "IOK10006R1 PDF çıktısındaki tüm dersleri şube bazında birleştirir; puanı boş/0 olan dersleri atlamadan raporlar."
    )

    egitim_yili = depo["denemeler"]["egitim_yili"]
    sinif_dersleri = depo["denemeler"]["sinif_dersleri"]
    ogrenciler = depo["denemeler"]["ogrenciler"]

    if not sinif_dersleri or not ogrenciler:
        st.info(
            "Soldaki menüden **Öğretmen Puan Çizelgesi (IOK10006R1)** PDF dosyasını yükleyin."
        )
    else:
        sinif_subeler = sorted(sinif_dersleri.keys(), key=lambda x: (x[0], x[1]))
        secilen_sinif_sube = st.selectbox(
            "Sınıf ve Şube Seçin",
            options=sinif_subeler,
            format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi ({len(sinif_dersleri[x])} Ders Tespit Edildi)",
        )

        secilen_sinif, secilen_sube = secilen_sinif_sube
        subedeki_dersler = sinif_dersleri[secilen_sinif_sube]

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
                        key=f"tek_pdf_{secilen_sinif}_{secilen_sube}_{secilen_ogr['okul_no']}",
                    )

                with col2:
                    toplu_key = f"toplu_pdf_bytes_{secilen_sinif}_{secilen_sube}"
                    if st.button(
                        f"📚 Tüm Şube Bireysel PDF'ini Hazırla ({len(sube_ogrencileri)} Öğrenci)",
                        key=f"btn_hazirla_{secilen_sinif}_{secilen_sube}",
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

            matrix_pdf = create_class_matrix_pdf(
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
# SEKME 2: E-OKUL SINAVLARI (EXCEL)
# ---------------------------------------------------------
with ana_sekme_eokul:
    st.caption(
        "E-Okul Excel (.xlsx / .xls) dosyalarından 1. Dönem (1. Sınav, 2. Sınav, Ortalama) ve 2. Dönem (1. Sınav, 2. Sınav, Ortalama) kayıtlarını birleştirir."
    )

    c1, c2, c3, c4 = st.columns([1.2, 1.3, 1.2, 2.3])
    with c1:
        ex_donem = st.selectbox("Dönem", ["1. Dönem", "2. Dönem"], key="eokul_donem")
    with c2:
        ex_sinav = st.selectbox("Sınav", ["Tümü (Dosyadan)", "1. Sınav", "2. Sınav"], key="eokul_sinav")
    with c3:
        ex_ders_varsayilan = st.text_input("Ders Adı", value="TÜRKÇE", key="eokul_ders_adi")
    with c4:
        ex_file = st.file_uploader("E-Okul Sınav Excel Yükle (.xlsx / .xls)", type=["xlsx", "xls"], key="eokul_xl_up")

    if ex_file is not None:
        xl_sig = f"{ex_donem}_{ex_sinav}_{ex_ders_varsayilan}_{ex_file.name}_{ex_file.size}"
        if st.session_state.get("last_eokul_xl_sig") != xl_sig:
            yil_e, ders_e, ogr_e = parse_eokul_excel(
                ex_file.getvalue(),
                ex_file.name,
                fallback_ders=ex_ders_varsayilan,
            )
            st.session_state["last_eokul_xl_sig"] = xl_sig
            if ogr_e:
                depo["eokul"]["egitim_yili"] = yil_e
                for sk, d_list in ders_e.items():
                    mevcut = depo["eokul"]["dersler"].setdefault(sk, [])
                    for d in d_list:
                        if d not in mevcut:
                            mevcut.append(d)

                d_prefix = "D1" if "1." in ex_donem else "D2"
                for ok, ov in ogr_e.items():
                    kayit = depo["eokul"]["ogrenciler"].setdefault(
                        ok,
                        {
                            "sinif": ov["sinif"],
                            "sube": ov["sube"],
                            "okul_no": ov["okul_no"],
                            "ad_soyad": ov["ad_soyad"],
                            "sinavlar": {"D1_S1": {}, "D1_S2": {}, "D2_S1": {}, "D2_S2": {}},
                        },
                    )
                    for d_ad, p_info in ov["ders_puanlari"].items():
                        if ex_sinav == "1. Sınav":
                            val = p_info["s1"] if p_info["s1"] is not None else p_info["puan"]
                            if val is not None:
                                kayit["sinavlar"][f"{d_prefix}_S1"][d_ad] = val
                        elif ex_sinav == "2. Sınav":
                            val = p_info["s2"] if p_info["s2"] is not None else p_info["puan"]
                            if val is not None:
                                kayit["sinavlar"][f"{d_prefix}_S2"][d_ad] = val
                        else:
                            if p_info["s1"] is not None:
                                kayit["sinavlar"][f"{d_prefix}_S1"][d_ad] = p_info["s1"]
                            if p_info["s2"] is not None:
                                kayit["sinavlar"][f"{d_prefix}_S2"][d_ad] = p_info["s2"]
                            if p_info["s1"] is None and p_info["s2"] is None and p_info["puan"] is not None:
                                kayit["sinavlar"][f"{d_prefix}_S1"][d_ad] = p_info["puan"]

                if ex_file.name not in depo["eokul"]["dosyalar"]:
                    depo["eokul"]["dosyalar"].append(ex_file.name)
                save_store(depo)
                st.success(f"{ex_file.name} ({len(ogr_e)} öğrenci) kalıcı kayıtlara eklendi.")
            else:
                st.warning("Excel dosyasında öğrenci puan satırı bulunamadı.")

    if depo["eokul"]["dosyalar"]:
        st.caption("Kayıtlı Sınav Excel'ler: " + ", ".join(depo["eokul"]["dosyalar"]))
        if st.button("🗑️ E-Okul Sınav Kayıtlarını Sil", key="sil_eokul"):
            depo["eokul"] = {
                "egitim_yili": "2026-2027",
                "dosyalar": [],
                "dersler": {},
                "ogrenciler": {},
            }
            save_store(depo)
            st.rerun()

    e_dersler = depo["eokul"]["dersler"]
    e_ogrenciler = depo["eokul"]["ogrenciler"]

    if not e_dersler or not e_ogrenciler:
        st.info("Yukarıdan E-Okul sınav Excel dosyasını (.xlsx veya .xls) yükleyin.")
    else:
        e_subeler = sorted(e_dersler.keys(), key=lambda x: (x[0], x[1]))
        e_sinif, e_sube = st.selectbox(
            "Sınıf ve Şube Seçin",
            options=e_subeler,
            format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi",
            key="eokul_ss_sec",
        )
        e_sube_ogrs = sorted(
            [v for k, v in e_ogrenciler.items() if k[0] == e_sinif and k[1] == e_sube],
            key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999,
        )
        e_ogr = st.selectbox(
            "Öğrenci Seçin",
            options=e_sube_ogrs,
            format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}",
            key="eokul_ogr_sec",
        )

        s_map = e_ogr["sinavlar"]
        rows_e = []
        for idx, d_ad in enumerate(e_dersler.get((e_sinif, e_sube), []), start=1):
            v1_1 = s_map["D1_S1"].get(d_ad)
            v1_2 = s_map["D1_S2"].get(d_ad)
            if v1_1 is not None and v1_2 is not None:
                ort1 = f"{(v1_1 + v1_2) / 2.0:.2f}".replace(".", ",")
            elif v1_1 is not None:
                ort1 = f"{v1_1:.2f}".replace(".", ",")
            elif v1_2 is not None:
                ort1 = f"{v1_2:.2f}".replace(".", ",")
            else:
                ort1 = "-"

            v2_1 = s_map["D2_S1"].get(d_ad)
            v2_2 = s_map["D2_S2"].get(d_ad)
            if v2_1 is not None and v2_2 is not None:
                ort2 = f"{(v2_1 + v2_2) / 2.0:.2f}".replace(".", ",")
            elif v2_1 is not None:
                ort2 = f"{v2_1:.2f}".replace(".", ",")
            elif v2_2 is not None:
                ort2 = f"{v2_2:.2f}".replace(".", ",")
            else:
                ort2 = "-"

            rows_e.append(
                {
                    "Sıra": idx,
                    "Ders Adı": d_ad,
                    "1. Dönem 1. Sınav": f"{v1_1:.2f}".replace(".", ",") if v1_1 is not None else "-",
                    "1. Dönem 2. Sınav": f"{v1_2:.2f}".replace(".", ",") if v1_2 is not None else "-",
                    "1. Dönem Ortalama": ort1,
                    "2. Dönem 1. Sınav": f"{v2_1:.2f}".replace(".", ",") if v2_1 is not None else "-",
                    "2. Dönem 2. Sınav": f"{v2_2:.2f}".replace(".", ",") if v2_2 is not None else "-",
                    "2. Dönem Ortalama": ort2,
                }
            )

        df_eokul = pd.DataFrame(rows_e)
        st.dataframe(df_eokul, use_container_width=True, hide_index=True)

        e_pdf_key = f"eokul_pdf_{e_sinif}_{e_sube}_{e_ogr['okul_no']}"
        if st.button("📄 Sınav PDF'ini Hazırla", key=f"prep_{e_pdf_key}"):
            st.session_state[e_pdf_key] = create_eokul_exams_pdf(
                df_sinav=df_eokul,
                ogr=e_ogr,
                sinif=e_sinif,
                sube=e_sube,
                kurum_adi=kurum_adi,
                yil=depo["eokul"]["egitim_yili"],
            )
        if e_pdf_key in st.session_state:
            st.download_button(
                label="⬇️ Öğrenci Sınav Raporunu İndir (Yatay PDF)",
                data=st.session_state[e_pdf_key],
                file_name=f"{e_sinif}{e_sube}_{e_ogr['okul_no']}_{e_ogr['ad_soyad']}_EOkul_Sinav.pdf",
                mime="application/pdf",
                key=f"dl_{e_pdf_key}",
            )
