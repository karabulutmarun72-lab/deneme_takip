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
    page_title="Mehmet Akif İnan Ortaokulu — Deneme & Dönem Takip",
    page_icon="📈",
    layout="wide",
)

DATA_DIR = os.path.dirname(os.path.abspath(__file__))
DENEME_STORE_PATH = os.path.join(DATA_DIR, "deneme_takip_verileri.json")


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
# 2. DENEME SINAVLARI ANALİZ, UYARI VE RAPOR MOTORU
# ---------------------------------------------------------
def parse_deneme_upload(uploaded_file, deneme_adi: str, uygulama_tarihi: str):
    """CSV, XLSX veya PDF dosyalarından ayrı deneme kayıtları üretir."""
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
        ad_col = next(
            (col_map[k] for k in col_map if "ad" in k or "isim" in k or "öğrenci" in k or "ogrenci" in k),
            None,
        )
        puan_col = next(
            (col_map[k] for k in col_map if "puan" in k or "net" in k or "toplam" in k or "ortalama" in k),
            None,
        )
        deneme_col = next((col_map[k] for k in col_map if "deneme" in k or "sınav" in k), None)

        for _, r in df.iterrows():
            ad_soyad = str(r[ad_col]).strip().upper() if ad_col and pd.notna(r[ad_col]) else ""
            if not ad_soyad:
                continue

            d_adi = (
                str(r[deneme_col]).strip()
                if deneme_col and pd.notna(r[deneme_col]) and str(r[deneme_col]).strip()
                else deneme_adi.strip()
            )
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
                    "deneme_adi": d_adi,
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
                        r"^\s*(\d{1,5})\s+([A-ZÇĞİÖŞÜa-zçğıöşü\s]+?)\s+(-?\d+(?:[.,]\d+)?)\s*$",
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


def analyze_student_series(puanlar: list):
    """Öğrencinin sıralı net/puan serisinden trend, ardışık düşüş/yükseliş ve uyarı üretir."""
    if not puanlar:
        return {
            "ilk": 0.0,
            "son": 0.0,
            "onceki_fark": 0.0,
            "toplam_fark": 0.0,
            "ortalama": 0.0,
            "en_yuksek": 0.0,
            "en_dusuk": 0.0,
            "ardisik_dusus": 0,
            "ardisik_yukselis": 0,
            "egilim": "Veri Yok",
            "uyari": "-",
        }

    ilk = puanlar[0]
    son = puanlar[-1]
    onceki_fark = (son - puanlar[-2]) if len(puanlar) >= 2 else 0.0
    toplam_fark = son - ilk
    ortalama = sum(puanlar) / len(puanlar)
    en_yuksek = max(puanlar)
    en_dusuk = min(puanlar)

    ard_dusus = 0
    for i in range(len(puanlar) - 1, 0, -1):
        if puanlar[i] < puanlar[i - 1]:
            ard_dusus += 1
        else:
            break

    ard_yukselis = 0
    for i in range(len(puanlar) - 1, 0, -1):
        if puanlar[i] > puanlar[i - 1]:
            ard_yukselis += 1
        else:
            break

    if len(puanlar) == 1:
        egilim = "İlk Deneme"
        uyari = "Karşılaştırma için ek deneme bekleniyor"
    elif ard_dusus >= 2:
        egilim = "Ardışık Düşüş"
        uyari = f"UYARI: Son {ard_dusus} denemede üst üste düşüş"
    elif ard_yukselis >= 2:
        egilim = "Ardışık Yükseliş"
        uyari = f"POZİTİF: Son {ard_yukselis} denemede üst üste yükseliş"
    elif toplam_fark > 0.01:
        egilim = "Artan (Gelişim)"
        uyari = "Genel gelişim eğiliminde"
    elif toplam_fark < -0.01:
        egilim = "Azalan (Düşüş)"
        uyari = "DİKKAT: İlk denemeye göre gerileme var"
    else:
        egilim = "Sabit"
        uyari = "Değişim gözlenmedi"

    return {
        "ilk": round(ilk, 2),
        "son": round(son, 2),
        "onceki_fark": round(onceki_fark, 2),
        "toplam_fark": round(toplam_fark, 2),
        "ortalama": round(ortalama, 2),
        "en_yuksek": round(en_yuksek, 2),
        "en_dusuk": round(en_dusuk, 2),
        "ardisik_dusus": ard_dusus,
        "ardisik_yukselis": ard_yukselis,
        "egilim": egilim,
        "uyari": uyari,
    }


def build_deneme_summary_df(df_scope: pd.DataFrame) -> pd.DataFrame:
    """Seçili kapsam (sınıf/şube/öğrenci) için trend, gelişim/düşüş ve uyarı tablosu üretir."""
    if df_scope.empty:
        return pd.DataFrame()

    deneme_sirasi = list(dict.fromkeys(df_scope["deneme_adi"].tolist()))
    order_map = {d: i for i, d in enumerate(deneme_sirasi)}

    rows = []
    for (sinif, sube, okul_no, ad_soyad), grp in df_scope.groupby(
        ["sinif", "sube", "okul_no", "ad_soyad"], dropna=False
    ):
        g_sorted = grp.copy()
        g_sorted["_ord"] = g_sorted["deneme_adi"].map(order_map).fillna(999)
        g_sorted = g_sorted.sort_values(["tarih", "_ord"])
        puanlar = [float(x) for x in g_sorted["puan"].tolist()]
        stats = analyze_student_series(puanlar)

        rows.append(
            {
                "Sınıf": sinif,
                "Şube": sube,
                "Okul No": okul_no,
                "Adı Soyadı": ad_soyad,
                "Deneme Sayısı": len(puanlar),
                "İlk Puan": stats["ilk"],
                "Son Puan": stats["son"],
                "Son Fark": stats["onceki_fark"],
                "Toplam Fark": stats["toplam_fark"],
                "Ortalama": stats["ortalama"],
                "En Yüksek": stats["en_yuksek"],
                "En Düşük": stats["en_dusuk"],
                "Eğilim": stats["egilim"],
                "Erken Uyarı": stats["uyari"],
            }
        )

    return pd.DataFrame(rows)


def build_deneme_pivot_df(df_scope: pd.DataFrame) -> pd.DataFrame:
    """Öğrencilerin tüm denemelerdeki puanlarını satır/sütun matrisi halinde gösterir."""
    if df_scope.empty:
        return pd.DataFrame()

    deneme_sirasi = list(dict.fromkeys(df_scope["deneme_adi"].tolist()))
    order_map = {d: i for i, d in enumerate(deneme_sirasi)}

    rows = []
    for (sinif, sube, okul_no, ad_soyad), grp in df_scope.groupby(
        ["sinif", "sube", "okul_no", "ad_soyad"], dropna=False
    ):
        g_sorted = grp.copy()
        g_sorted["_ord"] = g_sorted["deneme_adi"].map(order_map).fillna(999)
        g_sorted = g_sorted.sort_values(["tarih", "_ord"])

        puan_map = {}
        for _, r in g_sorted.iterrows():
            puan_map[r["deneme_adi"]] = float(r["puan"])

        vals = [float(x) for x in g_sorted["puan"].tolist()]
        stats = analyze_student_series(vals)

        row = {
            "Sınıf": sinif,
            "Şube": sube,
            "Okul No": okul_no,
            "Adı Soyadı": ad_soyad,
        }
        for d in deneme_sirasi:
            row[d] = round(puan_map[d], 2) if d in puan_map else "-"
        row["Ortalama"] = stats["ortalama"]
        row["Toplam Fark"] = stats["toplam_fark"]
        row["Eğilim"] = stats["egilim"]
        rows.append(row)

    return pd.DataFrame(rows)


def df_to_excel_bytes(sheets_dict: dict) -> bytes:
    """Birden fazla sayfayı (sheet) tek bir Excel (.xlsx) dosyasına çevirir."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for sheet_name, df_item in sheets_dict.items():
            safe_name = sheet_name[:31] if sheet_name else "Sayfa"
            if df_item is not None and not df_item.empty:
                df_item.to_excel(writer, sheet_name=safe_name, index=False)
            else:
                pd.DataFrame({"Bilgi": ["Kayıt bulunamadı"]}).to_excel(
                    writer, sheet_name=safe_name, index=False
                )
    output.seek(0)
    return output.getvalue()


# ---------------------------------------------------------
# 3. REPORTLAB YATAY PDF ÜRETİCİLERİ
# ---------------------------------------------------------
def create_landscape_df_pdf(df: pd.DataFrame, baslik: str, alt_baslik: str) -> bytes:
    """Herhangi bir tabloyu yatay (landscape) PDF olarak üretir."""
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
        "LdHdr", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.2, textColor=colors.white, alignment=1
    )
    c_style = ParagraphStyle(
        "LdCell", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.2, alignment=1
    )

    elements = [Paragraph(baslik, t_style), Paragraph(alt_baslik, s_style)]
    if df is None or df.empty:
        elements.append(Paragraph("Gösterilecek kayıt bulunamadı.", c_style))
    else:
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


def create_student_deneme_karne_pdf(
    ogr_records: list,
    kurum_adi: str,
    ad_soyad: str,
    sinif: str,
    sube: str,
    okul_no: str,
) -> bytes:
    """Seçilen öğrenci için bireysel deneme gelişim karnesini yatay PDF üretir."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=1.0 * cm,
        rightMargin=1.0 * cm,
        topMargin=1.0 * cm,
        bottomMargin=1.0 * cm,
    )
    styles = getSampleStyleSheet()
    t_style = ParagraphStyle(
        "KarneT", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12.5, alignment=1, spaceAfter=3
    )
    s_style = ParagraphStyle(
        "KarneS", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=9, alignment=1, spaceAfter=8
    )
    b_style = ParagraphStyle(
        "KarneB", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=8.5, alignment=1
    )
    c_style = ParagraphStyle(
        "KarneC", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=8.5, alignment=1
    )

    puanlar = [float(x["puan"]) for x in ogr_records]
    stats = analyze_student_series(puanlar)

    elements = [
        Paragraph(f"{kurum_adi.upper()} — BİREYSEL DENEME GELİŞİM KARNESİ", t_style),
        Paragraph(f"Düzenlenme Tarihi: {datetime.now().strftime('%d.%m.%Y')}", s_style),
    ]

    info_data = [
        [
            Paragraph("<b>Öğrenci Adı Soyadı:</b>", b_style),
            Paragraph(ad_soyad, c_style),
            Paragraph("<b>Sınıf / Şube / No:</b>", b_style),
            Paragraph(f"{sinif} / {sube} / {okul_no}", c_style),
        ],
        [
            Paragraph("<b>Ortalama / En Yüksek:</b>", b_style),
            Paragraph(f"{stats['ortalama']}  |  {stats['en_yuksek']}", c_style),
            Paragraph("<b>Toplam Fark / Eğilim:</b>", b_style),
            Paragraph(f"{stats['toplam_fark']}  |  {stats['egilim']}", c_style),
        ],
    ]
    info_tbl = Table(info_data, colWidths=[4.5 * cm, 9.5 * cm, 5.2 * cm, 8.5 * cm])
    info_tbl.setStyle(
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
    elements.extend([info_tbl, Spacer(1, 0.35 * cm)])

    rows = [
        [
            Paragraph("<b>Sıra</b>", b_style),
            Paragraph("<b>Deneme Adı</b>", b_style),
            Paragraph("<b>Tarih</b>", b_style),
            Paragraph("<b>Puan / Net</b>", b_style),
            Paragraph("<b>Önceki Denemeye Göre Fark</b>", b_style),
        ]
    ]
    prev_p = None
    for idx, rec in enumerate(ogr_records, start=1):
        cur_p = float(rec["puan"])
        fark_txt = "-" if prev_p is None else f"{cur_p - prev_p:+.2f}".replace(".", ",")
        rows.append(
            [
                Paragraph(str(idx), c_style),
                Paragraph(str(rec["deneme_adi"]), c_style),
                Paragraph(str(rec["tarih"]), c_style),
                Paragraph(f"{cur_p:.2f}".replace(".", ","), b_style),
                Paragraph(fark_txt, c_style),
            ]
        )
        prev_p = cur_p

    tbl = Table(rows, colWidths=[1.8 * cm, 11.5 * cm, 4.2 * cm, 4.5 * cm, 5.7 * cm], repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#64748B")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(tbl)
    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------
# 4. E-OKUL DÖNEM SINAVLARI YARDIMCI FONKSİYONLARI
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
                if not line or any(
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
                    m = ROW_RE.match(f"{lines[idx - 1].strip()} {line}")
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
    slot_key = f"D{1 if '1.' in donem else 2}_S{1 if '1.' in sinav else 2}"
    egitim_yili, parsed_dersler, parsed_ogrenciler = parse_single_pdf(uploaded_bytes)
    if not parsed_dersler or not parsed_ogrenciler:
        return False, "PDF içinde uygun E-Okul ders/öğrenci kaydı bulunamadı."

    st.session_state["egitim_yili"] = egitim_yili
    for sinif_key, ders_list in parsed_dersler.items():
        existing = st.session_state["sinif_dersleri"].setdefault(sinif_key, [])
        for d in ders_list:
            if d not in existing:
                existing.append(d)

    for ogr_key, ogr_info in parsed_ogrenciler.items():
        if ogr_key not in st.session_state["ogrenciler"]:
            st.session_state["ogrenciler"][ogr_key] = {
                "sinif": ogr_info["sinif"],
                "sube": ogr_info["sube"],
                "okul_no": ogr_info["okul_no"],
                "ad_soyad": ogr_info["ad_soyad"],
                "sinavlar": {"D1_S1": {}, "D1_S2": {}, "D2_S1": {}, "D2_S2": {}},
            }
        elif len(ogr_info["ad_soyad"]) > len(st.session_state["ogrenciler"][ogr_key]["ad_soyad"]):
            st.session_state["ogrenciler"][ogr_key]["ad_soyad"] = ogr_info["ad_soyad"]

        st.session_state["ogrenciler"][ogr_key]["sinavlar"][slot_key] = ogr_info["puanlar"]

    st.session_state["yuklenen_dosyalar"][slot_key] = {
        "donem": donem,
        "sinav": sinav,
        "ogrenci_sayisi": len(parsed_ogrenciler),
        "guncelleme": datetime.now().strftime("%H:%M:%S"),
    }
    return True, f"{donem} - {sinav} verileri başarıyla eklendi/güncellendi."


def calc_term_average(s1: dict, s2: dict, ders: str):
    k1, k2 = s1.get(ders), s2.get(ders)
    v1 = k1["puan_val"] if k1 is not None else None
    v2 = k2["puan_val"] if k2 is not None else None
    if v1 is not None and v2 is not None:
        val = (v1 + v2) / 2.0
        return f"{val:.2f}".replace(".", ","), val
    if v1 is not None:
        return f"{v1:.2f}".replace(".", ","), v1
    if v2 is not None:
        return f"{v2:.2f}".replace(".", ","), v2
    return "-", None


def get_student_full_table(sinif_dersleri: dict, ogrenciler: dict, sinif: int, sube: str, okul_no: str) -> pd.DataFrame:
    tum_dersler = sinif_dersleri.get((sinif, sube), [])
    ogr = ogrenciler.get((sinif, sube, str(okul_no).strip()))
    if not ogr:
        return pd.DataFrame()

    s_data = ogr.get("sinavlar", {})
    d1_s1, d1_s2 = s_data.get("D1_S1", {}), s_data.get("D1_S2", {})
    d2_s1, d2_s2 = s_data.get("D2_S1", {}), s_data.get("D2_S2", {})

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


def create_individual_pdf(sinif_dersleri: dict, ogrenciler: dict, sinif: int, sube: str, hedef_ogrencileri: list, kurum_adi: str, egitim_yili: str) -> bytes:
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
    title_style = ParagraphStyle("TrTitle", parent=styles["Heading1"], fontName=FONT_BOLD, fontSize=12.5, alignment=1, spaceAfter=3)
    subtitle_style = ParagraphStyle("TrSub", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=9, alignment=1, spaceAfter=8)
    cell_style = ParagraphStyle("TrCell", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8)
    cell_center = ParagraphStyle("TrCellCenter", parent=styles["Normal"], fontName=FONT_REGULAR, fontSize=7.8, alignment=1)
    cell_bold_center = ParagraphStyle("TrCellBoldCenter", parent=styles["Normal"], fontName=FONT_BOLD, fontSize=7.8, alignment=1)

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
        info_tbl = Table(info_data, colWidths=[4.4 * cm, 9.6 * cm, 5.6 * cm, 8.1 * cm])
        info_tbl.setStyle(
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
        elements.extend([info_tbl, Spacer(1, 0.3 * cm)])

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

        ders_tbl = Table(table_data, colWidths=[1.2 * cm, 8.5 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm], repeatRows=1)
        ders_tbl.setStyle(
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
        elements.append(ders_tbl)
        if idx < len(hedef_ogrencileri) - 1:
            elements.append(PageBreak())

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------
# 5. SESSION STATE VE ANA ARAYÜZ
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
        "Modül Seçin",
        options=["📈 Deneme Takip Sistemi", "📘 E-Okul Dönem Sınavları"],
    )

st.title("📊 Mehmet Akif İnan Ortaokulu — Sınav ve Deneme Takip")

# =========================================================
# MODÜL 1: DENEME TAKİP SİSTEMİ
# =========================================================
if ana_modul == "📈 Deneme Takip Sistemi":
    st.caption(
        "Ayrı deneme kayıtları, net/puan trendleri, ardışık düşüş/yükseliş erken uyarıları, bireysel gelişim karneleri, sınıf özetleri ve PDF/Excel çıktıları"
    )

    with st.sidebar:
        st.divider()
        st.subheader("📥 Deneme Kaydı Ekle")
        deneme_adi = st.text_input("Deneme Adı", value="Deneme-1")
        deneme_tarihi = st.text_input("Uygulama Tarihi", value=datetime.now().strftime("%Y-%m-%d"))
        deneme_file = st.file_uploader(
            "Deneme Dosyası (CSV, XLSX, PDF)",
            type=["csv", "xlsx", "xls", "pdf"],
            key="deneme_uploader",
        )
        if deneme_file is not None and st.button("➕ Dosyadaki Kayıtları Ekle"):
            new_recs = parse_deneme_upload(deneme_file, deneme_adi, deneme_tarihi)
            if new_recs:
                st.session_state["deneme_store"]["records"].extend(new_recs)
                save_deneme_store(st.session_state["deneme_store"])
                st.success(f"{len(new_recs)} kayıt eklendi.")
            else:
                st.warning("Dosyadan geçerli satır çıkarılamadı.")

        with st.expander("✍️ Tek Öğrenci Kaydı Gir"):
            m_sinif = st.text_input("Sınıf", value="8", key="m_sinif")
            m_sube = st.text_input("Şube", value="A", key="m_sube")
            m_no = st.text_input("Okul No", value="", key="m_no")
            m_ad = st.text_input("Adı Soyadı", value="", key="m_ad")
            m_puan = st.number_input("Puan / Net", min_value=-100.0, max_value=500.0, value=0.0, step=0.25, key="m_puan")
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
                    st.success("Öğrenci kaydı eklendi.")

        if st.button("🗑️ Tüm Deneme Verilerini Temizle"):
            st.session_state["deneme_store"] = {"records": []}
            save_deneme_store(st.session_state["deneme_store"])
            st.rerun()

    records = st.session_state["deneme_store"].get("records", [])
    if not records:
        st.info(
            "Henüz kayıtlı deneme verisi yok. Sol menüden **CSV / XLSX / PDF** yükleyebilir veya tek öğrenci kaydı ekleyebilirsin."
        )
    else:
        df_all = pd.DataFrame(records)

        f1, f2, f3, f4 = st.columns(4)
        deneme_opts = ["Tümü"] + list(dict.fromkeys(df_all["deneme_adi"].astype(str).tolist()))
        f_deneme = f1.selectbox("Deneme Filtresi", deneme_opts)

        sinif_opts = ["Tümü"] + sorted(df_all["sinif"].astype(str).unique().tolist())
        f_sinif = f2.selectbox("Sınıf Filtresi", sinif_opts)

        df_s = df_all if f_sinif == "Tümü" else df_all[df_all["sinif"].astype(str) == f_sinif]
        sube_opts = ["Tümü"] + sorted(df_s["sube"].astype(str).unique().tolist())
        f_sube = f3.selectbox("Şube Filtresi", sube_opts)

        df_sb = df_s if f_sube == "Tümü" else df_s[df_s["sube"].astype(str) == f_sube]
        ogr_opts = ["Tümü"] + sorted(df_sb["ad_soyad"].astype(str).unique().tolist())
        f_ogr = f4.selectbox("Öğrenci Filtresi", ogr_opts)

        df_trend_base = df_sb if f_ogr == "Tümü" else df_sb[df_sb["ad_soyad"].astype(str) == f_ogr]
        df_deneme_view = (
            df_trend_base
            if f_deneme == "Tümü"
            else df_trend_base[df_trend_base["deneme_adi"].astype(str) == f_deneme]
        )

        df_summary = build_deneme_summary_df(df_trend_base)
        df_pivot = build_deneme_pivot_df(df_trend_base)

        t_ozet, t_karne, t_matris, t_kayit = st.tabs(
            [
                "🚨 Gelişim, Düşüş & Erken Uyarılar",
                "👤 Bireysel Gelişim Karnesi",
                "🏫 Sınıf / Şube Deneme Matrisi",
                "📋 Tüm Ayrı Kayıtlar & Dışa Aktar",
            ]
        )

        with t_ozet:
            if not df_summary.empty:
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("İncelenen Öğrenci", len(df_summary))
                m2.metric("Artan / Yükseliş", int((df_summary["Eğilim"].isin(["Artan (Gelişim)", "Ardışık Yükseliş"])).sum()))
                m3.metric("Azalan / Düşüş", int((df_summary["Eğilim"].isin(["Azalan (Düşüş)", "Ardışık Düşüş"])).sum()))
                m4.metric("Ardışık Düşüş Uyarısı", int((df_summary["ardisik_dusus"] >= 2 if "ardisik_dusus" in df_summary.columns else df_summary["Eğilim"] == "Ardışık Düşüş").sum()))

                egilim_filtre = st.selectbox(
                    "Eğilim / Uyarı Filtresi",
                    ["Tümü", "Ardışık Düşüş", "Azalan (Düşüş)", "Ardışık Yükseliş", "Artan (Gelişim)", "Sabit", "İlk Deneme"],
                )
                df_sum_show = (
                    df_summary
                    if egilim_filtre == "Tümü"
                    else df_summary[df_summary["Eğilim"] == egilim_filtre]
                )
                st.dataframe(df_sum_show, use_container_width=True, hide_index=True)

                e_col1, e_col2 = st.columns(2)
                with e_col1:
                    pdf_ozet = create_landscape_df_pdf(
                        df_sum_show,
                        f"{kurum_adi.upper()} — DENEME GELİŞİM VE ERKEN UYARI RAPORU",
                        f"Sınıf: {f_sinif} | Şube: {f_sube} | Filtre: {egilim_filtre}",
                    )
                    st.download_button(
                        label="📄 Özet / Uyarı Raporunu İndir (Yatay PDF)",
                        data=pdf_ozet,
                        file_name="Deneme_Gelisim_Uyari_Raporu.pdf",
                        mime="application/pdf",
                    )
                with e_col2:
                    xlsx_bytes = df_to_excel_bytes(
                        {
                            "Gelisim_ve_Uyarilar": df_sum_show,
                            "Deneme_Matrisi": df_pivot,
                            "Ayri_Kayitlar": df_deneme_view,
                        }
                    )
                    st.download_button(
                        label="📊 Tüm Raporları İndir (Excel .xlsx)",
                        data=xlsx_bytes,
                        file_name="Deneme_Takip_Raporlari.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )

        with t_karne:
            ogr_listesi = sorted(df_sb["ad_soyad"].astype(str).unique().tolist())
            default_idx = ogr_listesi.index(f_ogr) if f_ogr in ogr_listesi else 0
            sec_karne_ogr = st.selectbox("Karne Görüntülenecek Öğrenci", ogr_listesi, index=default_idx)

            df_karne_rec = df_sb[df_sb["ad_soyad"].astype(str) == sec_karne_ogr].copy()
            deneme_sirasi = list(dict.fromkeys(df_all["deneme_adi"].tolist()))
            df_karne_rec["_ord"] = df_karne_rec["deneme_adi"].map({d: i for i, d in enumerate(deneme_sirasi)}).fillna(999)
            df_karne_rec = df_karne_rec.sort_values(["tarih", "_ord"])

            karne_recs = df_karne_rec.to_dict("records")
            stats_k = analyze_student_series([float(x["puan"]) for x in karne_recs])

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("İlk Puan / Net", stats_k["ilk"])
            k2.metric("Son Puan / Net", stats_k["son"])
            k3.metric("Ortalama", stats_k["ortalama"])
            k4.metric("Toplam Fark", f"{stats_k['toplam_fark']:+.2f}")

            st.info(f"**Trend ve Uyarı Durumu:** {stats_k['egilim']} — {stats_k['uyari']}")

            chart_df = df_karne_rec[["deneme_adi", "puan"]].set_index("deneme_adi")
            st.line_chart(chart_df)

            st.dataframe(
                df_karne_rec[["deneme_adi", "tarih", "sinif", "sube", "okul_no", "ad_soyad", "puan"]],
                use_container_width=True,
                hide_index=True,
            )

            first_r = karne_recs[0] if karne_recs else {}
            karne_pdf = create_student_deneme_karne_pdf(
                ogr_records=karne_recs,
                kurum_adi=kurum_adi,
                ad_soyad=sec_karne_ogr,
                sinif=str(first_r.get("sinif", f_sinif)),
                sube=str(first_r.get("sube", f_sube)),
                okul_no=str(first_r.get("okul_no", "-")),
            )
            st.download_button(
                label="📄 Bireysel Gelişim Karnesini İndir (Yatay PDF)",
                data=karne_pdf,
                file_name=f"{sec_karne_ogr}_Deneme_Karnesi.pdf",
                mime="application/pdf",
            )

        with t_matris:
            st.dataframe(df_pivot, use_container_width=True, hide_index=True)
            matris_pdf = create_landscape_df_pdf(
                df_pivot,
                f"{kurum_adi.upper()} — SINIF / ŞUBE DENEME PUAN MATRİSİ",
                f"Sınıf: {f_sinif} | Şube: {f_sube}",
            )
            st.download_button(
                label="🖨️ Şube Deneme Matrisini İndir (Yatay PDF)",
                data=matris_pdf,
                file_name="Sube_Deneme_Matrisi.pdf",
                mime="application/pdf",
            )

        with t_kayit:
            st.dataframe(df_deneme_view, use_container_width=True, hide_index=True)


# =========================================================
# MODÜL 2: E-OKUL DÖNEM SINAVLARI (IOK10006R1)
# =========================================================
else:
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
