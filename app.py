import io
import os
import re
import traceback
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

st.set_page_config(
    page_title="E-Okul Puan Çizelgesi & Öğrenci Raporlama",
    page_icon="📊",
    layout="wide",
)


def register_turkish_font():
    font_candidates = [
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("DejaVuSans-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("LiberationSans", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        ("LiberationSans-Bold", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ]
    regular_font = "Helvetica"
    bold_font = "Helvetica-Bold"
    for name, path in font_candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                if "Bold" in name:
                    bold_font = name
                else:
                    regular_font = name
            except Exception:
                pass
    return regular_font, bold_font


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

            for raw_line in text.splitlines():
                line = raw_line.strip()
                m = ROW_RE.match(line)
                if not m:
                    continue
                okul_no = m.group(1).strip()
                ad_soyad = re.sub(r"\s+", " ", m.group(2)).strip().upper()
                puan_str = m.group(3).strip().replace(".", ",")
                puan_val = float(puan_str.replace(",", "."))

                ogr_key = (sinif, sube, okul_no)
                if ogr_key not in ogrenciler:
                    ogrenciler[ogr_key] = {
                        "sinif": sinif,
                        "sube": sube,
                        "okul_no": okul_no,
                        "ad_soyad": ad_soyad,
                        "dersler": {},
                        "sinavlar": {"D1_S1": {}, "D1_S2": {}, "D2_S1": {}, "D2_S2": {}},
                    }
                ogrenciler[ogr_key]["dersler"][ders_adi] = {
                    "puan_str": puan_str,
                    "puan_val": puan_val,
                }

    return egitim_yili, dict(sinif_dersleri), ogrenciler


def get_student_full_table(sinif_dersleri: dict, ogrenciler: dict, sinif: int, sube: str, okul_no: str) -> pd.DataFrame:
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    ogr = ogrenciler.get((sinif, sube, str(okul_no).strip()))
    if not ogr:
        return pd.DataFrame(columns=["Sıra", "Ders Adı", "Dönem Puanı", "Sayısal Puan", "Durum"])

    rows = []
    for i, ders in enumerate(tum_dersler, start=1):
        kayit = ogr.get("dersler", {}).get(ders)
        if kayit is None:
            puan_gosterim, puan_sayisal, durum = "-", None, "Puan Girilmedi"
        elif kayit["puan_val"] == 0.0:
            puan_gosterim, puan_sayisal, durum = "0,0000", 0.0, "Girilmemiş / G"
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


def get_class_matrix_table(sinif_dersleri: dict, ogrenciler: dict, sinif: int, sube: str) -> pd.DataFrame:
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    sube_ogrencileri = [v for k, v in ogrenciler.items() if k[0] == sinif and k[1] == sube]
    sube_ogrencileri.sort(key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999)

    rows = []
    for ogr in sube_ogrencileri:
        row = {"Okul No": ogr["okul_no"], "Adı Soyadı": ogr["ad_soyad"]}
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
        row["Ortalama"] = f"{sum(valid_scores)/len(valid_scores):.2f}".replace(".", ",") if valid_scores else "-"
        rows.append(row)
    return pd.DataFrame(rows)


def create_individual_pdf(sinif_dersleri: dict, ogrenciler: dict, sinif: int, sube: str, hedef_ogrencileri: list, kurum_adi: str, egitim_yili: str) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=1.0 * cm, rightMargin=1.0 * cm, topMargin=0.9 * cm, bottomMargin=0.9 * cm)
    styles = getSampleStyleSheet()
    t_style = ParagraphStyle("T", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12.5, alignment=1, spaceAfter=4)
    s_style = ParagraphStyle("S", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=9, alignment=1, spaceAfter=8)
    b_style = ParagraphStyle("B", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=8, alignment=1)
    c_style = ParagraphStyle("C", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=8)

    elements = []
    for idx, ogr in enumerate(hedef_ogrencileri):
        df_ogr = get_student_full_table(sinif_dersleri, ogrenciler, sinif, sube, ogr["okul_no"])
        elements.append(Paragraph(str(kurum_adi).upper(), t_style))
        elements.append(Paragraph(f"{egitim_yili} | {ogr['okul_no']} - {ogr['ad_soyad']} | {sinif}. Sınıf / {sube}", s_style))
        data = [[Paragraph("<b>Sıra</b>", b_style), Paragraph("<b>Ders Adı</b>", b_style), Paragraph("<b>Dönem Puanı</b>", b_style), Paragraph("<b>Durum</b>", b_style)]]
        for _, r in df_ogr.iterrows():
            data.append([Paragraph(str(r["Sıra"]), b_style), Paragraph(str(r["Ders Adı"]), c_style), Paragraph(str(r["Dönem Puanı"]), b_style), Paragraph(str(r["Durum"]), c_style)])
        tbl = Table(data, colWidths=[1.5 * cm, 14.0 * cm, 4.5 * cm, 7.5 * cm], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        elements.extend([tbl, Spacer(1, 0.2 * cm)])
        if idx < len(hedef_ogrencileri) - 1:
            elements.append(PageBreak())

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


def create_class_matrix_pdf(df_matrix: pd.DataFrame, sinif: int, sube: str, kurum_adi: str, egitim_yili: str) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=0.8 * cm, rightMargin=0.8 * cm, topMargin=0.8 * cm, bottomMargin=0.8 * cm)
    styles = getSampleStyleSheet()
    t_style = ParagraphStyle("MT", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=11.5, alignment=1, spaceAfter=6)
    h_style = ParagraphStyle("MH", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=6.8, textColor=colors.white, alignment=1)
    c_style = ParagraphStyle("MC", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7, alignment=1)

    elements = [Paragraph(f"{str(kurum_adi).upper()} — {egitim_yili} {sinif}. SINIF / {sube} ŞUBESİ PUAN ÇİZELGESİ", t_style)]
    cols = list(df_matrix.columns) if not df_matrix.empty else ["Okul No", "Adı Soyadı"]
    data = [[Paragraph(str(c), h_style) for c in cols]]
    for _, r in df_matrix.iterrows():
        data.append([Paragraph(str(r.get(c, "-")), c_style) for c in cols])

    usable = landscape(A4)[0] - 1.6 * cm
    col_w = usable / max(1, len(cols))
    tbl = Table(data, colWidths=[col_w] * len(cols), repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(tbl)
    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


try:
    st.title("📊 E-Okul Puan Çizelgesi ve Öğrenci Raporlama Sistemi")

    with st.sidebar:
        st.header("⚙️ Kurum ve Dosya Ayarları")
        kurum_adi = st.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")
        uploaded_file = st.file_uploader("E-Okul Puan Çizelgesi PDF Yükle", type=["pdf"])

    sekme_cizelge, sekme_sinavlar = st.tabs(
        ["📋 Puan Çizelgesi & Öğrenci Raporlama", "📝 E-Okul Sınavları"]
    )

    with sekme_cizelge:
        if not uploaded_file:
            st.info("Soldaki menüden E-Okul puan çizelgesi PDF dosyasını yükleyin.")
        else:
            egitim_yili, sinif_dersleri, ogrenciler = parse_eokul_pdf(uploaded_file.getvalue())
            if not sinif_dersleri or not ogrenciler:
                st.warning("PDF içinde uygun kayıt bulunamadı.")
            else:
                subeler = sorted(sinif_dersleri.keys(), key=lambda x: (x[0], x[1]))
                sec_sinif, sec_sube = st.selectbox(
                    "Sınıf ve Şube Seçin",
                    options=subeler,
                    format_func=lambda x: f"{x[0]}. Sınıf / {x[1]} Şubesi",
                )
                sube_ogr = [v for k, v in ogrenciler.items() if k[0] == sec_sinif and k[1] == sec_sube]
                sube_ogr.sort(key=lambda x: int(x["okul_no"]) if str(x["okul_no"]).isdigit() else 999999)

                alt1, alt2 = st.tabs(["👤 Bireysel Öğrenci Raporu", "🏫 Şube Geneli Matris"])
                with alt1:
                    if sube_ogr:
                        ogr = st.selectbox(
                            "Öğrenci Seçin",
                            options=sube_ogr,
                            format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}",
                        )
                        df_ogr = get_student_full_table(sinif_dersleri, ogrenciler, sec_sinif, sec_sube, ogr["okul_no"])
                        st.dataframe(df_ogr[["Sıra", "Ders Adı", "Dönem Puanı", "Durum"]], use_container_width=True, hide_index=True)

                        c1, c2 = st.columns(2)
                        with c1:
                            st.download_button(
                                "📄 Seçili Öğrenci Raporunu İndir (Yatay PDF)",
                                data=create_individual_pdf(sinif_dersleri, ogrenciler, sec_sinif, sec_sube, [ogr], kurum_adi, egitim_yili),
                                file_name=f"{sec_sinif}{sec_sube}_{ogr['okul_no']}_{ogr['ad_soyad']}.pdf",
                                mime="application/pdf",
                            )
                        with c2:
                            if st.button(f"📚 Tüm Şube Bireysel PDF'ini Hazırla ({len(sube_ogr)} Öğrenci)"):
                                st.session_state["toplu_pdf_hazir"] = create_individual_pdf(
                                    sinif_dersleri, ogrenciler, sec_sinif, sec_sube, sube_ogr, kurum_adi, egitim_yili
                                )
                            if "toplu_pdf_hazir" in st.session_state:
                                st.download_button(
                                    "⬇️ Hazırlanan Toplu Şube PDF'ini İndir",
                                    data=st.session_state["toplu_pdf_hazir"],
                                    file_name=f"{sec_sinif}{sec_sube}_Tum_Ogrenciler.pdf",
                                    mime="application/pdf",
                                )

                with alt2:
                    df_mat = get_class_matrix_table(sinif_dersleri, ogrenciler, sec_sinif, sec_sube)
                    st.dataframe(df_mat, use_container_width=True, hide_index=True)
                    st.download_button(
                        "🖨️ Şube Matrisini İndir (Yatay PDF)",
                        data=create_class_matrix_pdf(df_mat, sec_sinif, sec_sube, kurum_adi, egitim_yili),
                        file_name=f"{sec_sinif}{sec_sube}_Matris.pdf",
                        mime="application/pdf",
                    )

    with sekme_sinavlar:
        st.caption("1. Dönem (1. Sınav, 2. Sınav, Ortalama) ve 2. Dönem (1. Sınav, 2. Sınav, Ortalama) E-Okul sınav takibi.")
        if "ex_store" not in st.session_state:
            st.session_state["ex_store"] = {}

        d_col, s_col, u_col = st.columns([1.2, 1.2, 2.6])
        with d_col:
            ex_donem = st.selectbox("Dönem", ["1. Dönem", "2. Dönem"], key="ex_d")
        with s_col:
            ex_sinav = st.selectbox("Sınav", ["1. Sınav", "2. Sınav"], key="ex_s")
        with u_col:
            ex_up = st.file_uploader(f"{ex_donem} - {ex_sinav} PDF", type=["pdf"], key=f"ex_u_{ex_donem}_{ex_sinav}")

        if ex_up is not None:
            slot = f"D{1 if '1.' in ex_donem else 2}_S{1 if '1.' in ex_sinav else 2}"
            yil_e, ders_e, ogr_e = parse_eokul_pdf(ex_up.getvalue())
            for k, v in ogr_e.items():
                base = st.session_state["ex_store"].setdefault(
                    k,
                    {
                        "sinif": v["sinif"],
                        "sube": v["sube"],
                        "okul_no": v["okul_no"],
                        "ad_soyad": v["ad_soyad"],
                        "dersler": ders_e.get((v["sinif"], v["sube"]), []),
                        "sinavlar": {"D1_S1": {}, "D1_S2": {}, "D2_S1": {}, "D2_S2": {}},
                    },
                )
                base["sinavlar"][slot] = v["dersler"]

        if not st.session_state["ex_store"]:
            st.info("Sınav kayıtlarını birleştirmek için yukarıdan dönem/sınav seçip PDF yükleyin.")
        else:
            all_ex = list(st.session_state["ex_store"].values())
            ex_subeler = sorted({(x["sinif"], x["sube"]) for x in all_ex})
            es_sinif, es_sube = st.selectbox("Sınav Şubesi", ex_subeler, format_func=lambda x: f"{x[0]}. Sınıf / {x[1]}", key="es_ss")
            es_ogrs = [x for x in all_ex if x["sinif"] == es_sinif and x["sube"] == es_sube]
            es_ogr = st.selectbox("Sınav Öğrencisi", es_ogrs, format_func=lambda o: f"{o['okul_no']} - {o['ad_soyad']}", key="es_o")

            dersler = es_ogr.get("dersler", [])
            s = es_ogr["sinavlar"]
            rows_ex = []
            for i, d in enumerate(dersler, start=1):
                d1s1 = s["D1_S1"].get(d, {}).get("puan_str", "-")
                d1s2 = s["D1_S2"].get(d, {}).get("puan_str", "-")
                v1_1 = s["D1_S1"].get(d, {}).get("puan_val")
                v1_2 = s["D1_S2"].get(d, {}).get("puan_val")
                if v1_1 is not None and v1_2 is not None:
                    d1_ort = f"{(v1_1 + v1_2)/2:.2f}".replace(".", ",")
                elif v1_1 is not None:
                    d1_ort = f"{v1_1:.2f}".replace(".", ",")
                elif v1_2 is not None:
                    d1_ort = f"{v1_2:.2f}".replace(".", ",")
                else:
                    d1_ort = "-"

                d2s1 = s["D2_S1"].get(d, {}).get("puan_str", "-")
                d2s2 = s["D2_S2"].get(d, {}).get("puan_str", "-")
                v2_1 = s["D2_S1"].get(d, {}).get("puan_val")
                v2_2 = s["D2_S2"].get(d, {}).get("puan_val")
                if v2_1 is not None and v2_2 is not None:
                    d2_ort = f"{(v2_1 + v2_2)/2:.2f}".replace(".", ",")
                elif v2_1 is not None:
                    d2_ort = f"{v2_1:.2f}".replace(".", ",")
                elif v2_2 is not None:
                    d2_ort = f"{v2_2:.2f}".replace(".", ",")
                else:
                    d2_ort = "-"

                rows_ex.append({
                    "Sıra": i,
                    "Ders Adı": d,
                    "1. Dönem 1. Sınav": d1s1,
                    "1. Dönem 2. Sınav": d1s2,
                    "1. Dönem Ortalama": d1_ort,
                    "2. Dönem 1. Sınav": d2s1,
                    "2. Dönem 2. Sınav": d2s2,
                    "2. Dönem Ortalama": d2_ort,
                })
            st.dataframe(pd.DataFrame(rows_ex), use_container_width=True, hide_index=True)

except Exception:
    st.error("Uygulama çalışırken hata yakalandı:")
    st.code(traceback.format_exc())
