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
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

st.set_page_config(
    page_title="E-Okul Puan Çizelgesi & Öğrenci Raporlama",
    page_icon="📊",
    layout="wide",
)


def register_turkish_font():
    for name, path in [
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("DejaVuSans-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
            except Exception:
                pass
    reg = "DejaVuSans" if "DejaVuSans" in pdfmetrics.getRegisteredFontNames() else "Helvetica"
    bld = "DejaVuSans-Bold" if "DejaVuSans-Bold" in pdfmetrics.getRegisteredFontNames() else "Helvetica-Bold"
    return reg, bld


FONT_REGULAR, FONT_BOLD = register_turkish_font()

HEADER_RE = re.compile(
    r"(\d{4}-\d{4})\s+DERS\s+YILI\s+(.+?)\s+DERSİ\s+(\d+)\.\s*Sınıf\s*/\s*([A-ZÇĞİÖŞÜ])\s*Şubesi",
    re.IGNORECASE,
)
ROW_RE = re.compile(
    r"^\s*(?:\d+\s+)?(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\.\-\s]+?)\s+"
    r"(?:(?:\d+(?:[.,]\d+)?|G|M)\s+)*?(\d+[.,]\d{4})\s*$"
)


def parse_eokul_pdf(uploaded_bytes: bytes):
    sinif_dersleri = defaultdict(list)
    ogrenciler = {}
    egitim_yili = "2026-2027"

    with pdfplumber.open(io.BytesIO(uploaded_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            hm = HEADER_RE.search(text)
            if not hm:
                continue

            egitim_yili = hm.group(1).strip()
            ders_adi = re.sub(r"\s+", " ", hm.group(2)).strip().upper()
            sinif = int(hm.group(3))
            sube = hm.group(4).strip().upper()
            sk = (sinif, sube)

            if ders_adi not in sinif_dersleri[sk]:
                sinif_dersleri[sk].append(ders_adi)

            for raw_line in text.splitlines():
                m = ROW_RE.match(raw_line.strip())
                if not m:
                    continue
                okul_no = m.group(1).strip()
                ad_soyad = re.sub(r"\s+", " ", m.group(2)).strip().upper()
                puan_str = m.group(3).strip().replace(".", ",")
                puan_val = float(puan_str.replace(",", "."))

                ok = (sinif, sube, okul_no)
                if ok not in ogrenciler:
                    ogrenciler[ok] = {
                        "sinif": sinif,
                        "sube": sube,
                        "okul_no": okul_no,
                        "ad_soyad": ad_soyad,
                        "dersler": {},
                    }
                ogrenciler[ok]["dersler"][ders_adi] = {
                    "puan_str": puan_str,
                    "puan_val": puan_val,
                }

    return egitim_yili, dict(sinif_dersleri), ogrenciler


def parse_eokul_excel(file_bytes: bytes, file_name: str, fallback_ders: str = "TÜRKÇE"):
    engine = "xlrd" if file_name.lower().endswith(".xls") else "openpyxl"
    xls = pd.ExcelFile(io.BytesIO(file_bytes), engine=engine)
    sinif_dersleri = defaultdict(list)
    ogrenciler = {}
    egitim_yili = "2026-2027"

    for sheet in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet, header=None)
        if df.empty:
            continue
        cur_sinif, cur_sube, cur_ders = 8, "A", fallback_ders.strip().upper() or "TÜRKÇE"
        col_idx = {}

        for _, row in df.iterrows():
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

            up = [c.upper() for c in cells]
            if any("OKUL NO" in c or c == "NO" for c in up) and any(
                "ADI SOYADI" in c or "AD SOYAD" in c for c in up
            ):
                col_idx = {}
                for i, c in enumerate(up):
                    if "OKUL NO" in c or c == "NO":
                        col_idx["no"] = i
                    elif "ADI SOYADI" in c or "AD SOYAD" in c:
                        col_idx["ad"] = i
                    elif "1. SINAV" in c or "1. YAZILI" in c or c == "S1":
                        col_idx["s1"] = i
                    elif "2. SINAV" in c or "2. YAZILI" in c or c == "S2":
                        col_idx["s2"] = i
                    elif "PUAN" in c or "NOT" in c:
                        col_idx.setdefault("puan", i)
                if cur_ders not in sinif_dersleri[(cur_sinif, cur_sube)]:
                    sinif_dersleri[(cur_sinif, cur_sube)].append(cur_ders)
                continue

            if "no" in col_idx and "ad" in col_idx:
                no_s = re.sub(r"\.0$", "", cells[col_idx["no"]]).strip()
                ad_s = cells[col_idx["ad"]].strip().upper()
                if not no_s.isdigit() or not ad_s:
                    continue

                def num_or_none(key):
                    if key not in col_idx or col_idx[key] >= len(cells):
                        return None
                    val_s = cells[col_idx[key]].replace(",", ".")
                    m = re.search(r"\d+(?:\.\d+)?", val_s)
                    return float(m.group(0)) if m else None

                ok = (cur_sinif, cur_sube, no_s)
                if ok not in ogrenciler:
                    ogrenciler[ok] = {
                        "sinif": cur_sinif,
                        "sube": cur_sube,
                        "okul_no": no_s,
                        "ad_soyad": ad_s,
                        "ders_puanlari": {},
                    }
                ogrenciler[ok]["ders_puanlari"][cur_ders] = {
                    "s1": num_or_none("s1"),
                    "s2": num_or_none("s2"),
                    "puan": num_or_none("puan"),
                }

    return egitim_yili, dict(sinif_dersleri), ogrenciler


def create_simple_pdf(title: str, subtitle: str, headers: list, rows: list) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=1.0 * cm, rightMargin=1.0 * cm, topMargin=0.9 * cm, bottomMargin=0.9 * cm)
    styles = getSampleStyleSheet()
    t_s = ParagraphStyle("T", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12, alignment=1, spaceAfter=4)
    s_s = ParagraphStyle("S", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=8.5, alignment=1, spaceAfter=8)
    h_s = ParagraphStyle("H", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.5, textColor=colors.white, alignment=1)
    c_s = ParagraphStyle("C", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.5, alignment=1)

    data = [[Paragraph(h, h_s) for h in headers]]
    for r in rows:
        data.append([Paragraph(str(x), c_s) for x in r])

    usable = landscape(A4)[0] - 2.0 * cm
    tbl = Table(data, colWidths=[usable / max(1, len(headers))] * len(headers), repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    doc.build([Paragraph(title, t_s), Paragraph(subtitle, s_s), Spacer(1, 0.2 * cm), tbl])
    buf.seek(0)
    return buf.getvalue()


st.title("📊 E-Okul Puan Çizelgesi ve Öğrenci Raporlama Sistemi")
kurum_adi = st.sidebar.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")

tab1, tab2 = st.tabs(["📋 Puan Çizelgesi (PDF)", "📗 E-Okul Sınavları (Excel)"])

with tab1:
    pdf_file = st.file_uploader("E-Okul Puan Çizelgesi PDF Yükle", type=["pdf"], key="pdf_up")
    if pdf_file:
        yil, s_ders, ogrs = parse_eokul_pdf(pdf_file.getvalue())
        if s_ders and ogrs:
            ss = st.selectbox("Sınıf / Şube", sorted(s_ders.keys()), format_func=lambda x: f"{x[0]}. Sınıf / {x[1]}")
            sube_ogrs = sorted([v for k, v in ogrs.items() if k[:2] == ss], key=lambda x: int(x["okul_no"]) if x["okul_no"].isdigit() else 999999)
            ogr = st.selectbox("Öğrenci", sube_ogrs, format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}")
            ders_list = s_ders[ss]
            rows = []
            for idx, d in enumerate(ders_list, start=1):
                rec = ogr["dersler"].get(d)
                p_str = rec["puan_str"] if rec else "-"
                durum = "-" if not rec else ("Geçti" if rec["puan_val"] >= 45.0 else "Geliştirilmeli (<45)")
                rows.append([idx, d, p_str, durum])
            df_view = pd.DataFrame(rows, columns=["Sıra", "Ders Adı", "Dönem Puanı", "Durum"])
            st.dataframe(df_view, use_container_width=True, hide_index=True)
            pdf_bytes = create_simple_pdf(
                f"{kurum_adi} - {yil}",
                f"{ss[0]}. Sınıf / {ss[1]} | {ogr['okul_no']} - {ogr['ad_soyad']} | {datetime.now().strftime('%d.%m.%Y')}",
                list(df_view.columns),
                df_view.values.tolist(),
            )
            st.download_button("📄 Raporu İndir (PDF)", data=pdf_bytes, file_name=f"{ogr['okul_no']}_rapor.pdf", mime="application/pdf")

with tab2:
    xl_file = st.file_uploader("E-Okul Sınav Excel Yükle (.xlsx / .xls)", type=["xlsx", "xls"], key="xl_up")
    if xl_file:
        yil_x, s_ders_x, ogrs_x = parse_eokul_excel(xl_file.getvalue(), xl_file.name)
        if s_ders_x and ogrs_x:
            ss_x = st.selectbox("Sınıf / Şube", sorted(s_ders_x.keys()), format_func=lambda x: f"{x[0]}. Sınıf / {x[1]}", key="xl_ss")
            sube_ogrs_x = sorted([v for k, v in ogrs_x.items() if k[:2] == ss_x], key=lambda x: int(x["okul_no"]) if x["okul_no"].isdigit() else 999999)
            ogr_x = st.selectbox("Öğrenci", sube_ogrs_x, format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}", key="xl_ogr")
            rows_x = []
            for idx, d in enumerate(s_ders_x[ss_x], start=1):
                dp = ogr_x["ders_puanlari"].get(d, {})
                s1, s2 = dp.get("s1"), dp.get("s2")
                ort = f"{(s1 + s2)/2:.2f}".replace(".", ",") if (s1 is not None and s2 is not None) else "-"
                rows_x.append([
                    idx,
                    d,
                    f"{s1:.2f}".replace(".", ",") if s1 is not None else "-",
                    f"{s2:.2f}".replace(".", ",") if s2 is not None else "-",
                    ort,
                ])
            st.dataframe(pd.DataFrame(rows_x, columns=["Sıra", "Ders Adı", "1. Sınav", "2. Sınav", "Ortalama"]), use_container_width=True, hide_index=True)
