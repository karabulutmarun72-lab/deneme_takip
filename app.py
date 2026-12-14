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


def parse_eokul_pdf(uploaded_bytes: bytes):
    """
    E-Okul Öğretmen Puan Çizelgesi (IOK10006R1) PDF dosyasını ayrıştırır.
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

    cols = list(df_matrix.columns)
    table_data = [[Paragraph(str(c), hdr_style) for c in cols]]

    for _, row in df_matrix.iterrows():
        r_cells = []
        for c in cols:
            st_use = name_style if c == "Adı Soyadı" else cell_style
            r_cells.append(Paragraph(str(row[c]), st_use))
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
# 5. STREAMLIT ARAYÜZÜ
# ---------------------------------------------------------
st.title("📊 E-Okul Puan Çizelgesi ve Öğrenci Raporlama Sistemi")
st.caption(
    "IOK10006R1 PDF çıktısındaki tüm dersleri şube bazında birleştirir; puanı boş/0 olan dersleri atlamadan raporlar."
)

with st.sidebar:
    st.header("⚙️ Kurum ve Dosya Ayarları")
    kurum_adi = st.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")
    uploaded_file = st.file_uploader("E-Okul Puan Çizelgesi PDF Yükle", type=["pdf"])

if not uploaded_file:
    st.info(
        "Soldaki menüden E-Okul'dan indirdiğiniz **Öğretmen Puan Çizelgesi (IOK10006R1)** PDF dosyasını yükleyin."
    )
    st.stop()

egitim_yili, sinif_dersleri, ogrenciler = parse_eokul_pdf(uploaded_file.getvalue())

if not sinif_dersleri or not ogrenciler:
    st.error("PDF içerisinde E-Okul puan çizelgesi formatına uygun ders veya öğrenci kaydı bulunamadı.")
    st.stop()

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
