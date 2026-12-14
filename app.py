import io
import json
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
# 1. SAYFA, KALICILIK VE TÜRKÇE FONT AYARLARI
# ---------------------------------------------------------
st.set_page_config(
    page_title="Mehmet Akif İnan Ortaokulu — Dönem & Deneme Raporlama",
    page_icon="📊",
    layout="wide",
)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
DENEME_STORE_PATH = os.path.join(DATA_DIR, "deneme_verileri.json")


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


def load_deneme_store() -> dict:
    """Kaydedilmiş deneme sınavı kayıtlarını JSON dosyasından yükler."""
    if os.path.exists(DENEME_STORE_PATH):
        try:
            with open(DENEME_STORE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "records" in data:
                    return data
        except Exception:
            pass
    return {"records": []}


def save_deneme_store(store: dict):
    """Deneme sınavı kayıtlarını JSON dosyasına yazar."""
    try:
        with open(DENEME_STORE_PATH, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ---------------------------------------------------------
# 2. E-OKUL IOK10006R1 PDF AYRIŞTIRICI VE BİRLEŞTİRİCİ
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
    """Tek bir E-Okul PDF dosyasından şube derslerini ve öğrenci puanlarını çıkarır."""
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
    """Yüklenen PDF'i seçilen dönem ve sınava ('D1_S1', 'D1_S2', 'D2_S1', 'D2_S2') işler."""
    slot_key = f"D{1 if '1.' in donem else 2}_S{1 if '1.' in sinav else 2}"
    egitim_yili, parsed_dersler, parsed_ogrenciler = parse_single_pdf(uploaded_bytes)

    if not parsed_dersler or not parsed_ogrenciler:
        return False, "PDF içinde uygun E-Okul ders/öğrenci kaydı bulunamadı."

    st.session_state["egitim_yili"] = egitim_yili

    for sinif_key, ders_list in parsed_dersler.items():
        existing_dersler = st.session_state["sinif_dersleri"].setdefault(sinif_key, [])
        for d in ders_list:
            if d not in existing_dersler:
                existing_dersler.append(d)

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
        elif len(ogr_info["ad_soyad"]) > len(st.session_state["ogrenciler"][ogr_key]["ad_soyad"]):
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


def calc_term_average(sinav1_dict: dict, sinav2_dict: dict, ders: str):
    """1. ve 2. sınav puanlarına göre ders dönem ortalamasını hesaplar."""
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
    """Öğrenci için şubedeki TÜM dersleri ve dönem sınav/ortalama sütunlarını üretir."""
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
    """Şubedeki tüm öğrencileri ve tüm dersleri seçilen sütun tipine göre matrisler."""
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
                kayit = s_data.get(slot_map[secilen_sutun_tipi], {}).get(ders)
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
# 3. DENEME SINAVLARI YARDIMCI FONKSİYONLARI
# ---------------------------------------------------------
def parse_deneme_upload(uploaded_file, deneme_adi: str, uygulama_tarihi: str):
    """CSV, XLSX veya PDF deneme dosyasından standart deneme kayıtları üretir."""
    records = []
    fname = uploaded_file.name.lower()

    if fname.endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    elif fname.endswith((".xlsx", ".xls")):
        df = pd.read_excel(uploaded_file)
    else:
        df = pd.DataFrame()

    if not df.empty:
        col_map = {c.strip().lower(): c for c in df.columns}
        sinif_col = next((col_map[k] for k in col_map if "sınıf" in k or "sinif" in k), None)
        sube_col = next((col_map[k] for k in col_map if "şube" in k or "sube" in k), None)
        no_col = next((col_map[k] for k in col_map if "no" in k), None)
        ad_col = next((col_map[k] for k in col_map if "ad" in k or "isim" in k or "öğrenci" in k), None)
        puan_col = next(
            (col_map[k] for k in col_map if "puan" in k or "net" in k or "toplam" in k or "ortalama" in k),
            None,
        )

        for _, r in df.iterrows():
            ad_soyad = str(r[ad_col]).strip().upper() if ad_col and pd.notna(r[ad_col]) else ""
            if not ad_soyad:
                continue
            sinif_val = str(r[sinif_col]).strip() if sinif_col and pd.notna(r[sinif_col]) else "8"
            sube_val = str(r[sube_col]).strip().upper() if sube_col and pd.notna(r[sube_col]) else "A"
            okul_no = str(r[no_col]).strip() if no_col and pd.notna(r[no_col]) else "-"

            raw_puan = str(r[puan_col]).replace(",", ".") if puan_col and pd.notna(r[puan_col]) else "0"
            try:
                puan = float(re.findall(r"-?\d+(?:\.\d+)?", raw_puan)[0])
            except Exception:
                puan = 0.0

            records.append(
                {
                    "deneme_adi": deneme_adi.strip(),
                    "tarih": uygulama_tarihi,
                    "sinif": sinif_val,
                    "sube": sube_val,
                    "okul_no": okul_no,
                    "ad_soyad": ad_soyad,
                    "puan": puan,
                }
            )
    elif fname.endswith(".pdf"):
        with pdfplumber.open(io.BytesIO(uploaded_file.getvalue())) as pdf:
            for page in pdf.pages:
                for line in (page.extract_text() or "").splitlines():
                    m = re.match(
                        r"^\s*(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\s]+?)\s+(\d+(?:[.,]\d+)?)\s*$",
                        line.strip(),
                    )
                    if m:
                        records.append(
                            {
                                "deneme_adi": deneme_adi.strip(),
                                "tarih": uygulama_tarihi,
                                "sinif": "8",
                                "sube": "A",
                                "okul_no": m.group(1).strip(),
                                "ad_soyad": re.sub(r"\s+", " ", m.group(2)).strip().upper(),
                                "puan": float(m.group(3).replace(",", ".")),
                            }
                        )

    return records


def build_deneme_progress_df(df_sube: pd.DataFrame) -> pd.DataFrame:
    """Şube/filtredeki öğrencilerin denemeler arası gelişim ve düşüş durumunu hesaplar."""
    if df_sube.empty:
        return pd.DataFrame()

    deneme_sirasi = list(dict.fromkeys(df_sube["deneme_adi"].tolist()))
    rows = []

    for (sinif, sube, okul_no, ad_soyad), grp in df_sube.groupby(
        ["sinif", "sube", "okul_no", "ad_soyad"], dropna=False
    ):
        grp_sorted = grp.copy()
        grp_sorted["_order"] = grp_sorted["deneme_adi"].map(
            {d: i for i, d in enumerate(deneme_sirasi)}
        )
        grp_sorted = grp_sorted.sort_values(["tarih", "_order"])

        puanlar = grp_sorted["puan"].tolist()
        if not puanlar:
            continue

        ilk_puan = puanlar[0]
        son_puan = puanlar[-1]
        fark = son_puan - ilk_puan

        if len(puanlar) == 1:
            durum = "Tek Deneme"
        elif fark > 0.01:
            durum = "Artan (Gelişim)"
        elif fark < -0.01:
            durum = "Azalan (Düşüş)"
        else:
            durum = "Sabit"

        rows.append(
            {
                "Sınıf": sinif,
                "Şube": sube,
                "Okul No": okul_no,
                "Adı Soyadı": ad_soyad,
                "Deneme Sayısı": len(puanlar),
                "İlk Puan": round(ilk_puan, 2),
                "Son Puan": round(son_puan, 2),
                "Fark": round(fark, 2),
                "Ortalama": round(sum(puanlar) / len(puanlar), 2),
                "Gelişim Durumu": durum,
            }
        )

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
    """Bireysel dönem sınav ve ortalama raporunu yatay PDF üretir."""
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


def create_landscape_df_pdf(df: pd.DataFrame, baslik: str, alt_baslik: str) -> bytes:
    """Herhangi bir tabloyu (deneme gelişim/listesi vb.) yatay PDF olarak üretir."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=0.9 * cm,
        rightMargin=0.9 * cm,
        topMargin=0.9 * cm,
        bottomMargin=0.9 * cm,
    )
    styles = getSampleStyleSheet()
    t_style = ParagraphStyle(
        "LdTitle", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12, alignment=1, spaceAfter=3
    )
    s_style = ParagraphStyle(
        "LdSub", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=8.5, alignment=1, spaceAfter=8
    )
    h_style = ParagraphStyle(
        "LdHdr", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.5, textColor=colors.white, alignment=1
    )
    c_style = ParagraphStyle(
        "LdCell", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.5, alignment=1
    )

    elements = [Paragraph(baslik, t_style), Paragraph(alt_baslik, s_style)]
    cols = list(df.columns)
    data = [[Paragraph(str(c), h_style) for c in cols]]
    for _, r in df.iterrows():
        data.append([Paragraph(str(r[c]), c_style) for c in cols])

    usable = landscape(A4)[0] - 1.8 * cm
    col_w = usable / max(1, len(cols))
    tbl = Table(data, colWidths=[col_w] * len(cols), repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#64748B")),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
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
# 5. SESSION STATE VE ANA NAVİGASYON
# ---------------------------------------------------------
if "sinif_dersleri" not in st.session_state:
    st.session_state["sinif_dersleri"] = {}
if "ogrenciler" not in st.session_state:
    st.session_state["ogrenciler"] = {}
if "yuklenen_dosyalar" not in st.session_state:
    st.session_state["yuklenen_dosyalar"] = {}
if "egitim_yili" not in st.session_state:
    st.session_state["egitim_yili"] = "2026-2027"
if "deneme_store" not in st.session_state:
    st.session_state["deneme_store"] = load_deneme_store()

with st.sidebar:
    st.header("⚙️ Kurum ve Modül Ayarları")
    kurum_adi = st.text_input("Okul / Kurum Adı", value="MEHMET AKİF İNAN ORTAOKULU")
    ana_modul = st.radio(
        "Çalışma Alanı Seçin",
        options=["📘 E-Okul Dönem Sınavları", "📝 Deneme Sınavları"],
    )

st.title("📊 Mehmet Akif İnan Ortaokulu — Sınav ve Deneme Raporlama")

# =========================================================
# BÖLÜM A: E-OKUL DÖNEM SINAVLARI (IOK10006R1)
# =========================================================
if ana_modul == "📘 E-Okul Dönem Sınavları":
    st.caption(
        "Düzen: 1. Dönem (1. Sınav, 2. Sınav, 1. Dönem Ortalama) → 2. Dönem (1. Sınav, 2. Sınav, 2. Dönem Ortalama)"
    )

    with st.sidebar:
        st.divider()
        st.subheader("📥 Dönem Sınav PDF'i Ekle")
        sec_donem = st.selectbox("Dönem Seçin", ["1. Dönem", "2. Dönem"], key="d_sec")
        sec_sinav = st.selectbox("Sınav Seçin", ["1. Sınav", "2. Sınav"], key="s_sec")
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
        for s_key, s_label in [
            ("D1_S1", "1. Dönem • 1. Sınav"),
            ("D1_S2", "1. Dönem • 2. Sınav"),
            ("D2_S1", "2. Dönem • 1. Sınav"),
            ("D2_S2", "2. Dönem • 2. Sınav"),
        ]:
            info = st.session_state["yuklenen_dosyalar"].get(s_key)
            if info:
                st.write(f"✅ **{s_label}:** {info['ogrenci_sayisi']} öğrenci ({info['guncelleme']})")
            else:
                st.write(f"⬜ **{s_label}:** Henüz yüklenmedi")

        if st.button("🗑️ Dönem Verilerini Sıfırla"):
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
            "Sol menüden **Dönem** ve **Sınav** seçip (örneğin **1. Dönem** ve **1. Sınav**) E-Okul `IOK10006R1` PDF dosyanızı yükleyin."
        )
    else:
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
                sinif_dersleri, ogrenciler, secilen_sinif, secilen_sube, secilen_ogr["okul_no"]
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
                    sinif_dersleri,
                    ogrenciler,
                    secilen_sinif,
                    secilen_sube,
                    [secilen_ogr],
                    kurum_adi,
                    egitim_yili,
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
                        sinif_dersleri,
                        ogrenciler,
                        secilen_sinif,
                        secilen_sube,
                        sube_ogrencileri,
                        kurum_adi,
                        egitim_yili,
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
                sinif_dersleri, ogrenciler, secilen_sinif, secilen_sube, secilen_gorunum
            )
            st.dataframe(df_matrix, use_container_width=True, hide_index=True)


# =========================================================
# BÖLÜM B: DENEME SINAVLARI RAPORLAMA
# =========================================================
else:
    st.caption("Deneme sınavı sonuçlarını yükleyin; sınıf, şube ve öğrenci bazında gelişim/düşüş raporları alın.")

    with st.sidebar:
        st.divider()
        st.subheader("📥 Deneme Sonucu Yükle")
        deneme_adi = st.text_input("Deneme Adı", value="Deneme-1")
        deneme_tarihi = st.text_input("Uygulama Tarihi", value=datetime.now().strftime("%Y-%m-%d"))
        deneme_file = st.file_uploader(
            "Deneme Dosyası (CSV, XLSX, PDF)",
            type=["csv", "xlsx", "xls", "pdf"],
            key="deneme_uploader",
        )

        if deneme_file is not None and st.button("➕ Deneme Kayıtlarını Ekle"):
            new_recs = parse_deneme_upload(deneme_file, deneme_adi, deneme_tarihi)
            if new_recs:
                st.session_state["deneme_store"]["records"].extend(new_recs)
                save_deneme_store(st.session_state["deneme_store"])
                st.success(f"{len(new_recs)} öğrenci kaydı '{deneme_adi}' için eklendi.")
            else:
                st.warning("Dosyadan geçerli öğrenci/puan satırı çıkarılamadı.")

        with st.expander("✍️ Tek Öğrenci Deneme Puanı Gir"):
            m_sinif = st.text_input("Sınıf", value="8", key="m_sinif")
            m_sube = st.text_input("Şube", value="A", key="m_sube")
            m_no = st.text_input("Okul No", value="", key="m_no")
            m_ad = st.text_input("Adı Soyadı", value="", key="m_ad")
            m_puan = st.number_input("Puan", min_value=0.0, max_value=500.0, value=0.0, step=0.5, key="m_puan")
            if st.button("Kaydet", key="m_save"):
                if m_ad.strip():
                    st.session_state["deneme_store"]["records"].append(
                        {
                            "deneme_adi": deneme_adi.strip(),
                            "tarih": deneme_tarihi,
                            "sinif": m_sinif.strip(),
                            "sube": m_sube.strip().upper(),
                            "okul_no": m_no.strip() or "-",
                            "ad_soyad": m_ad.strip().upper(),
                            "puan": float(m_puan),
                        }
                    )
                    save_deneme_store(st.session_state["deneme_store"])
                    st.success("Öğrenci deneme puanı kaydedildi.")

        if st.button("🗑️ Tüm Deneme Verilerini Temizle"):
            st.session_state["deneme_store"] = {"records": []}
            save_deneme_store(st.session_state["deneme_store"])
            st.rerun()

    records = st.session_state["deneme_store"].get("records", [])
    if not records:
        st.info(
            "Henüz kayıtlı deneme sınavı yok. Sol menüden **CSV / XLSX / PDF** yükleyebilir veya tek öğrenci puanı girebilirsin."
        )
    else:
        df_all = pd.DataFrame(records)

        f_col1, f_col2, f_col3 = st.columns(3)
        sinif_opts = ["Tümü"] + sorted(df_all["sinif"].astype(str).unique().tolist())
        f_sinif = f_col1.selectbox("Sınıf Filtresi", sinif_opts)

        df_f = df_all if f_sinif == "Tümü" else df_all[df_all["sinif"].astype(str) == f_sinif]
        sube_opts = ["Tümü"] + sorted(df_f["sube"].astype(str).unique().tolist())
        f_sube = f_col2.selectbox("Şube Filtresi", sube_opts)

        df_f = df_f if f_sube == "Tümü" else df_f[df_f["sube"].astype(str) == f_sube]
        ogr_opts = ["Tümü"] + sorted(df_f["ad_soyad"].astype(str).unique().tolist())
        f_ogr = f_col3.selectbox("Öğrenci Filtresi", ogr_opts)

        df_view = df_f if f_ogr == "Tümü" else df_f[df_f["ad_soyad"].astype(str) == f_ogr]

        t1, t2 = st.tabs(["📈 Gelişim / Düşüş Raporu", "📋 Tüm Deneme Kayıtları"])

        with t1:
            df_prog = build_deneme_progress_df(df_f if f_ogr == "Tümü" else df_view)
            if not df_prog.empty:
                durum_filtre = st.selectbox(
                    "Gelişim Durumuna Göre Filtrele",
                    ["Tümü", "Artan (Gelişim)", "Azalan (Düşüş)", "Sabit", "Tek Deneme"],
                )
                df_prog_show = (
                    df_prog
                    if durum_filtre == "Tümü"
                    else df_prog[df_prog["Gelişim Durumu"] == durum_filtre]
                )
                st.dataframe(df_prog_show, use_container_width=True, hide_index=True)

                prog_pdf = create_landscape_df_pdf(
                    df_prog_show,
                    f"{kurum_adi.upper()} — DENEME GELİŞİM RAPORU",
                    f"Sınıf: {f_sinif} | Şube: {f_sube} | Filtre: {durum_filtre}",
                )
                st.download_button(
                    label="📄 Gelişim Raporunu İndir (Yatay PDF)",
                    data=prog_pdf,
                    file_name="Deneme_Gelisim_Raporu.pdf",
                    mime="application/pdf",
                )

        with t2:
            st.dataframe(df_view, use_container_width=True, hide_index=True)
