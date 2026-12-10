import io
import json
import os
import re
from datetime import date, datetime
import pandas as pd
import streamlit as st
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

st.set_page_config(
    page_title="Mehmet Akif İnan Ortaokulu - Deneme İzleme Sistemi",
    page_icon="📊",
    layout="wide",
)

VERI_KLASORU = "data"
VERI_DOSYASI = os.path.join(VERI_KLASORU, "veritabani.json")
YONETICI_SIFRESI = "MAI2026"

DERSLER = [
    "Türkçe",
    "Matematik",
    "Fen Bilimleri",
    "T.C. İnkılap",
    "Din Kültürü",
    "Yabancı Dil",
]

KOD_ESLESME = {
    "TR": "Türkçe",
    "MAT": "Matematik",
    "FEN": "Fen Bilimleri",
    "INK": "T.C. İnkılap",
    "DIN": "Din Kültürü",
    "ING": "Yabancı Dil",
}


# ---------------------------------------------------------
# PDF TÜRKÇE FONT AYARI
# ---------------------------------------------------------
def turkce_font_yukle():
    """Linux (Streamlit Cloud) ve Windows ortamlarında Türkçe destekli TTF fontu kaydeder."""
    aday_fontlar = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
        "DejaVuSans.ttf",
    ]
    aday_kalin = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
        "DejaVuSans-Bold.ttf",
    ]
    normal_yol = next((p for p in aday_fontlar if os.path.exists(p)), None)
    kalin_yol = next((p for p in aday_kalin if os.path.exists(p)), None)

    if normal_yol:
        pdfmetrics.registerFont(TTFont("TRFont", normal_yol))
        pdfmetrics.registerFont(TTFont("TRFont-Bold", kalin_yol or normal_yol))
        return "TRFont", "TRFont-Bold"
    return "Helvetica", "Helvetica-Bold"


# ---------------------------------------------------------
# VERİ İŞLEMLERİ & ANALİZ
# ---------------------------------------------------------
def veri_yukle():
    os.makedirs(VERI_KLASORU, exist_ok=True)
    if not os.path.exists(VERI_DOSYASI):
        baslangic = {"ogrenciler": [], "denemeler": []}
        with open(VERI_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(baslangic, f, ensure_ascii=False, indent=2)
        return baslangic
    with open(VERI_DOSYASI, "r", encoding="utf-8") as f:
        return json.load(f)


def veri_kaydet(veri):
    os.makedirs(VERI_KLASORU, exist_ok=True)
    with open(VERI_DOSYASI, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=2)


def net_hesapla(dogru: int, yanlis: int) -> float:
    return round(float(dogru) - (float(yanlis) / 3.0), 2)


def durum_etiketi_uret(ogrenci_denemeleri: pd.DataFrame) -> tuple[str, str]:
    if len(ogrenci_denemeleri) < 2:
        return "Yetersiz Veri", "İlk deneme kaydı mevcut; trend analizi için en az 2 deneme gerekir."

    son_netler = ogrenci_denemeleri["toplam_net"].tolist()
    fark_son = round(son_netler[-1] - son_netler[-2], 2)

    if len(son_netler) >= 3 and son_netler[-1] < son_netler[-2] < son_netler[-3]:
        return "Ardışık Düşüş", f"Son 2 denemede üst üste düşüş var (Son değişim: {fark_son:+} net)."
    if fark_son <= -5.0:
        return "Ani Gerileme", f"Önceki denemeye göre belirgin düşüş ({fark_son:+} net)."
    if fark_son >= 3.0:
        return "Yükseliş Eğilimi", f"Önceki denemeye göre güçlü artış ({fark_son:+} net)."
    return "Dengeli Seyir", f"Önceki denemeye göre değişim: {fark_son:+} net."


# ---------------------------------------------------------
# ÖĞRENCİ BAZLI PDF GELİŞİM KARNESİ
# ---------------------------------------------------------
def pdf_karne_olustur(ogrenci: dict, df_ogr: pd.DataFrame, durum_baslik: str, durum_aciklama: str) -> bytes:
    font_norm, font_bold = turkce_font_yukle()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    )

    styles = getSampleStyleSheet()
    baslik_stil = ParagraphStyle(
        "Baslik",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=14,
        alignment=1,
        spaceAfter=4,
    )
    alt_baslik_stil = ParagraphStyle(
        "AltBaslik",
        parent=styles["Normal"],
        fontName=font_norm,
        fontSize=10,
        alignment=1,
        textColor=colors.HexColor("#444444"),
        spaceAfter=14,
    )
    metin_stil = ParagraphStyle(
        "Metin",
        parent=styles["Normal"],
        fontName=font_norm,
        fontSize=9.5,
        leading=13,
    )
    bolum_stil = ParagraphStyle(
        "Bolum",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=11,
        spaceBefore=10,
        spaceAfter=6,
        textColor=colors.HexColor("#1B365D"),
    )

    elemanlar = []
    elemanlar.append(Paragraph("MEHMET AKİF İNAN ORTAOKULU", baslik_stil))
    elemanlar.append(Paragraph("BİREYSEL DENEME SINAVI GELİŞİM VE İZLEME RAPORU", alt_baslik_stil))

    ilk_net = df_ogr.iloc[0]["toplam_net"]
    son_net = df_ogr.iloc[-1]["toplam_net"]
    en_yuksek = df_ogr["toplam_net"].max()
    degisim = round(son_net - ilk_net, 2)

    bilgi_tablosu = [
        ["Öğrenci Adı Soyadı:", ogrenci["ad_soyad"], "Sınıf / Şube:", ogrenci["sinif"]],
        ["Öğrenci No / ID:", ogrenci["ogrenci_id"], "Rapor Tarihi:", date.today().strftime("%d.%m.%Y")],
        ["Hedef Toplam Net:", f"{ogrenci['hedef_net']:.2f}", "Son Deneme Neti:", f"{son_net:.2f}"],
        ["En Yüksek Net:", f"{en_yuksek:.2f}", "İlk Denemeye Göre Fark:", f"{degisim:+} net"],
        ["Güncel Durum:", durum_baslik, "Katıldığı Deneme:", f"{len(df_ogr)} sınav"],
    ]

    t_bilgi = Table(bilgi_tablosu, colWidths=[4.2 * cm, 4.8 * cm, 4.2 * cm, 4.8 * cm])
    t_bilgi.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), font_norm),
                ("FONTNAME", (0, 0), (0, -1), font_bold),
                ("FONTNAME", (2, 0), (2, -1), font_bold),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F0F4F8")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F0F4F8")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elemanlar.append(t_bilgi)
    elemanlar.append(Spacer(1, 10))
    elemanlar.append(Paragraph(f"<b>Akademik Durum Değerlendirmesi:</b> {durum_aciklama}", metin_stil))

    elemanlar.append(Paragraph("Deneme Sınavı Geçmişi ve Ders Bazlı Net Tablosu", bolum_stil))

    tablo_baslik = ["Tarih", "Deneme Adı", "TR", "MAT", "FEN", "İNK", "DİN", "İNG", "TOPLAM"]
    tablo_verisi = [tablo_baslik]

    for _, satir in df_ogr.iterrows():
        d = satir["dersler"]
        tablo_verisi.append(
            [
                satir["tarih"],
                satir["deneme_adi"][:22],
                f"{d.get('Türkçe', {}).get('Net', 0):.2f}",
                f"{d.get('Matematik', {}).get('Net', 0):.2f}",
                f"{d.get('Fen Bilimleri', {}).get('Net', 0):.2f}",
                f"{d.get('T.C. İnkılap', {}).get('Net', 0):.2f}",
                f"{d.get('Din Kültürü', {}).get('Net', 0):.2f}",
                f"{d.get('Yabancı Dil', {}).get('Net', 0):.2f}",
                f"{satir['toplam_net']:.2f}",
            ]
        )

    t_denemeler = Table(
        tablo_verisi,
        colWidths=[2.1 * cm, 4.3 * cm, 1.5 * cm, 1.5 * cm, 1.5 * cm, 1.5 * cm, 1.5 * cm, 1.5 * cm, 2.6 * cm],
    )
    t_denemeler.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), font_bold),
                ("FONTNAME", (0, 1), (-1, -1), font_norm),
                ("FONTNAME", (-1, 1), (-1, -1), font_bold),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B365D")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (2, 0), (-1, -1), "CENTER"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elemanlar.append(t_denemeler)

    notlu_satirlar = [s for _, s in df_ogr.iterrows() if s.get("ogretmen_notu")]
    if notlu_satirlar:
        elemanlar.append(Paragraph("Öğretmen ve Rehberlik Gözlem Notları", bolum_stil))
        for s in notlu_satirlar[-4:]:
            elemanlar.append(
                Paragraph(f"• <b>{s['tarih']} ({s['deneme_adi']}):</b> {s['ogretmen_notu']}", metin_stil)
            )
            elemanlar.append(Spacer(1, 4))

    elemanlar.append(Spacer(1, 22))
    imza_tablosu = [
        ["Danışman / Rehber Öğretmen", "Okul İdaresi", "Veli Bilgilendirme İmzası"],
        ["İmza: ..............................", "İmza: ..............................", "İmza: .............................."],
    ]
    t_imza = Table(imza_tablosu, colWidths=[6 * cm, 6 * cm, 6 * cm])
    t_imza.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), font_bold),
                ("FONTNAME", (0, 1), (-1, 1), font_norm),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 1), (-1, 1), 16),
            ]
        )
    )
    elemanlar.append(t_imza)

    doc.build(elemanlar)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


# ---------------------------------------------------------
# TOPLU SINIF / DENEME PDF RAPORU
# ---------------------------------------------------------
def toplu_pdf_olustur(baslik_etiketi: str, df_ozet: pd.DataFrame) -> bytes:
    font_norm, font_bold = turkce_font_yukle()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=1.2 * cm,
        leftMargin=1.2 * cm,
        topMargin=1.2 * cm,
        bottomMargin=1.2 * cm,
    )

    styles = getSampleStyleSheet()
    baslik_stil = ParagraphStyle(
        "BaslikYatay",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=13,
        alignment=1,
        spaceAfter=3,
    )
    alt_stil = ParagraphStyle(
        "AltYatay",
        parent=styles["Normal"],
        fontName=font_norm,
        fontSize=9.5,
        alignment=1,
        textColor=colors.HexColor("#444444"),
        spaceAfter=10,
    )
    ozet_stil = ParagraphStyle(
        "OzetYatay",
        parent=styles["Normal"],
        fontName=font_norm,
        fontSize=9,
        spaceAfter=8,
    )

    elemanlar = []
    elemanlar.append(Paragraph("MEHMET AKİF İNAN ORTAOKULU - TOPLU DENEME İZLEME RAPORU", baslik_stil))
    elemanlar.append(
        Paragraph(f"Kapsam: {baslik_etiketi} | Rapor Tarihi: {date.today().strftime('%d.%m.%Y')}", alt_stil)
    )

    ort_son = df_ozet["Son Net"].mean() if not df_ozet.empty else 0.0
    uyari_sayisi = (
        df_ozet["Durum"].isin(["Ardışık Düşüş", "Ani Gerileme"]).sum() if not df_ozet.empty else 0
    )
    elemanlar.append(
        Paragraph(
            f"<b>İzlenen Öğrenci Sayısı:</b> {len(df_ozet)} | "
            f"<b>Ortalama Son Net:</b> {ort_son:.2f} | "
            f"<b>Yakın Takip / Uyarı Gerektiren Öğrenci:</b> {uyari_sayisi}",
            ozet_stil,
        )
    )

    kolonlar = ["Sınıf", "Öğrenci", "Deneme Sayısı", "İlk Net", "Son Net", "Değişim", "Durum", "Açıklama"]
    tablo_verisi = [kolonlar]
    for _, r in df_ozet.iterrows():
        tablo_verisi.append(
            [
                str(r["Sınıf"]),
                str(r["Öğrenci"]),
                str(r["Deneme Sayısı"]),
                f"{float(r['İlk Net']):.2f}",
                f"{float(r['Son Net']):.2f}",
                f"{float(r['Değişim']):+.2f}",
                str(r["Durum"]),
                str(r["Açıklama"])[:48],
            ]
        )

    t_toplu = Table(
        tablo_verisi,
        colWidths=[1.8 * cm, 4.5 * cm, 2.3 * cm, 2.0 * cm, 2.0 * cm, 2.1 * cm, 3.2 * cm, 9.5 * cm],
    )
    t_toplu.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), font_bold),
                ("FONTNAME", (0, 1), (-1, -1), font_norm),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B365D")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (2, 0), (5, -1), "CENTER"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elemanlar.append(t_toplu)

    doc.build(elemanlar)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def df_to_excel_bytes(df: pd.DataFrame, sayfa_adi: str = "Rapor") -> bytes:
    cikti = io.BytesIO()
    with pd.ExcelWriter(cikti, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sayfa_adi[:31])
    return cikti.getvalue()


# ---------------------------------------------------------
# PDF'TEN TOPLU KAYIT AYRIŞTIRMA
# ---------------------------------------------------------
def pdf_satirlarini_ayristir(yuklenen_pdf) -> list[dict]:
    """Metin tabanlı PDF satırlarını ayrıştırır.
    Örnek satır: 8A-101 | Ahmet Yılmaz | 8-A | TR:16/3 MAT:14/4 FEN:17/2 INK:9/1 DIN:9/0 ING:8/2
    """
    okuyucu = PdfReader(yuklenen_pdf)
    satirlar = []

    for sayfa in okuyucu.pages:
        metin = sayfa.extract_text() or ""
        for ham_satir in metin.splitlines():
            satir = ham_satir.strip()
            if not satir or "|" not in satir:
                continue

            parcalar = [p.strip() for p in satir.split("|")]
            if len(parcalar) < 4:
                continue

            ogr_id, ad_soyad, sinif = parcalar[0], parcalar[1], parcalar[2]
            ders_metni = " ".join(parcalar[3:])

            kayit = {
                "ogrenci_id": ogr_id,
                "ad_soyad": ad_soyad,
                "sinif": sinif,
                "hedef_net": 65.0,
                "ogretmen_notu": "",
            }
            for kod, ders_adi in KOD_ESLESME.items():
                eslesme = re.search(rf"{kod}\s*:\s*(\d+)\s*/\s*(\d+)", ders_metni, re.IGNORECASE)
                kayit[f"{ders_adi}_D"] = int(eslesme.group(1)) if eslesme else 0
                kayit[f"{ders_adi}_Y"] = int(eslesme.group(2)) if eslesme else 0

            satirlar.append(kayit)

    return satirlar


# ---------------------------------------------------------
# TOPLU EXCEL / CSV ŞABLON ÜRETİMİ
# ---------------------------------------------------------
def sablon_excel_uret() -> bytes:
    ornek_veri = [
        {
            "ogrenci_id": "8A-101",
            "ad_soyad": "Ahmet Yılmaz",
            "sinif": "8-A",
            "hedef_net": 75,
            "Türkçe_D": 16,
            "Türkçe_Y": 3,
            "Matematik_D": 14,
            "Matematik_Y": 4,
            "Fen Bilimleri_D": 17,
            "Fen Bilimleri_Y": 2,
            "T.C. İnkılap_D": 9,
            "T.C. İnkılap_Y": 1,
            "Din Kültürü_D": 9,
            "Din Kültürü_Y": 0,
            "Yabancı Dil_D": 8,
            "Yabancı Dil_Y": 2,
            "ogretmen_notu": "Matematik işlem hızı artırılmalı.",
        }
    ]
    df_sablon = pd.DataFrame(ornek_veri)
    return df_to_excel_bytes(df_sablon, "Deneme_Sonuclari")


# ---------------------------------------------------------
# ARAYÜZ
# ---------------------------------------------------------
veri = veri_yukle()

st.title("📊 Öğrenci Deneme Sınavı İzleme ve Gelişim Paneli")
st.caption("Mehmet Akif İnan Ortaokulu • Bireysel & Toplu Akademik Raporlama Sistemi")

with st.sidebar:
    st.header("Yetkili Erişimi")
    girilen_sifre = st.text_input("Yönetici / Öğretmen Parolası", type="password")
    yetkili_mi = girilen_sifre == YONETICI_SIFRESI
    if girilen_sifre and not yetkili_mi:
        st.error("Parola hatalı.")
    elif yetkili_mi:
        st.success("Kayıt ve toplu aktarım modu aktif.")

sekme_izleme, sekme_sinif, sekme_kayit, sekme_toplu = st.tabs(
    [
        "👤 Öğrenci Gelişim Kartı & PDF",
        "🏫 Sınıf & Toplu Raporlar",
        "➕ Tekli Kayıt Ekle",
        "📥 Excel / CSV / PDF Toplu Aktarım",
    ]
)

# ---------------------------------------------------------
# 1. SEKME: ÖĞRENCİ GELİŞİM KARTI & PDF RAPORU
# ---------------------------------------------------------
with sekme_izleme:
    if not veri["ogrenciler"]:
        st.info("Henüz kayıtlı öğrenci bulunmuyor.")
    else:
        ogrenci_secenekleri = {
            f"{o['sinif']} | {o['ad_soyad']} ({o['ogrenci_id']})": o for o in veri["ogrenciler"]
        }
        secilen_etiket = st.selectbox("İzlenecek Öğrenciyi Seçin", list(ogrenci_secenekleri.keys()))
        secilen_ogr = ogrenci_secenekleri[secilen_etiket]

        ogr_denemeler = [d for d in veri["denemeler"] if d["ogrenci_id"] == secilen_ogr["ogrenci_id"]]

        if not ogr_denemeler:
            st.warning(f"{secilen_ogr['ad_soyad']} için henüz deneme kaydı girilmemiş.")
        else:
            df_ogr = pd.DataFrame(ogr_denemeler).sort_values("tarih").reset_index(drop=True)
            durum_baslik, durum_aciklama = durum_etiketi_uret(df_ogr)

            ilk_net = df_ogr.iloc[0]["toplam_net"]
            son_net = df_ogr.iloc[-1]["toplam_net"]
            en_yuksek = df_ogr["toplam_net"].max()
            genel_degisim = round(son_net - ilk_net, 2)

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Son Deneme Neti", f"{son_net:.2f}", f"{genel_degisim:+} (İlk denemeye göre)")
            c2.metric("En Yüksek Net", f"{en_yuksek:.2f}")
            c3.metric("Hedef Net Farkı", f"{round(son_net - secilen_ogr['hedef_net'], 2):+}")
            c4.metric("Durum Sinyali", durum_baslik)

            st.info(f"**Değerlendirme:** {durum_aciklama}")

            ders_satirlari = []
            for _, satir in df_ogr.iterrows():
                kayit = {
                    "Tarih": satir["tarih"],
                    "Deneme": satir["deneme_adi"],
                    "Toplam Net": satir["toplam_net"],
                    "Öğretmen Notu": satir.get("ogretmen_notu", ""),
                }
                for ders in DERSLER:
                    kayit[ders] = satir["dersler"].get(ders, {}).get("Net", 0.0)
                ders_satirlari.append(kayit)
            df_detay = pd.DataFrame(ders_satirlari)

            col_dl1, col_dl2 = st.columns(2)
            with col_dl1:
                pdf_verisi = pdf_karne_olustur(secilen_ogr, df_ogr, durum_baslik, durum_aciklama)
                st.download_button(
                    label="📄 Öğrenci PDF Gelişim Karnesi İndir",
                    data=pdf_verisi,
                    file_name=f"{secilen_ogr['sinif']}_{secilen_ogr['ogrenci_id']}_Gelisim_Raporu.pdf",
                    mime="application/pdf",
                )
            with col_dl2:
                ogr_excel = df_to_excel_bytes(df_detay, "Ogrenci_Denemeleri")
                st.download_button(
                    label="📊 Öğrenci Deneme Geçmişini Excel İndir (.xlsx)",
                    data=ogr_excel,
                    file_name=f"{secilen_ogr['sinif']}_{secilen_ogr['ogrenci_id']}_Denemeler.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            st.subheader("Toplam Net Gelişim Grafiği")
            st.line_chart(df_ogr.set_index("deneme_adi")[["toplam_net"]])

            st.subheader("Deneme Bazlı Ders Netleri")
            st.dataframe(df_detay, use_container_width=True, hide_index=True)

            st.subheader("Ders Bazlı Trend Karşılaştırması")
            st.line_chart(df_detay.set_index("Deneme")[DERSLER])

# ---------------------------------------------------------
# 2. SEKME: SINIF & TOPLU RAPORLAR
# ---------------------------------------------------------
with sekme_sinif:
    if not veri["ogrenciler"] or not veri["denemeler"]:
        st.info("Toplu rapor için önce öğrenci ve deneme kayıtları oluşturulmalıdır.")
    else:
        f_col1, f_col2 = st.columns(2)
        siniflar = ["Tümü"] + sorted({o["sinif"] for o in veri["ogrenciler"]})
        secilen_sinif = f_col1.selectbox("Sınıf Filtresi", siniflar)

        deneme_adlari = ["Tüm Denemeler (Genel Trend)"] + sorted(
            {d["deneme_adi"] for d in veri["denemeler"]}
        )
        secilen_deneme = f_col2.selectbox("Deneme Filtresi", deneme_adlari)

        ozet_listesi = []
        for ogr in veri["ogrenciler"]:
            if secilen_sinif != "Tümü" and ogr["sinif"] != secilen_sinif:
                continue

            tum_ogr_d = sorted(
                [d for d in veri["denemeler"] if d["ogrenci_id"] == ogr["ogrenci_id"]],
                key=lambda x: x["tarih"],
            )
            if not tum_ogr_d:
                continue

            if secilen_deneme == "Tüm Denemeler (Genel Trend)":
                df_tmp = pd.DataFrame(tum_ogr_d)
                durum, aciklama = durum_etiketi_uret(df_tmp)
                ozet_listesi.append(
                    {
                        "Sınıf": ogr["sinif"],
                        "Öğrenci": ogr["ad_soyad"],
                        "Deneme Sayısı": len(df_tmp),
                        "İlk Net": df_tmp.iloc[0]["toplam_net"],
                        "Son Net": df_tmp.iloc[-1]["toplam_net"],
                        "Değişim": round(df_tmp.iloc[-1]["toplam_net"] - df_tmp.iloc[0]["toplam_net"], 2),
                        "Durum": durum,
                        "Açıklama": aciklama,
                    }
                )
            else:
                secili_kayitlar = [d for d in tum_ogr_d if d["deneme_adi"] == secilen_deneme]
                if not secili_kayitlar:
                    continue
                son_kayit = secili_kayitlar[-1]
                idx_k = tum_ogr_d.index(son_kayit)
                onceki_net = tum_ogr_d[idx_k - 1]["toplam_net"] if idx_k > 0 else son_kayit["toplam_net"]
                fark = round(son_kayit["toplam_net"] - onceki_net, 2) if idx_k > 0 else 0.0
                ozet_listesi.append(
                    {
                        "Sınıf": ogr["sinif"],
                        "Öğrenci": ogr["ad_soyad"],
                        "Deneme": secilen_deneme,
                        "Tarih": son_kayit["tarih"],
                        "Net": son_kayit["toplam_net"],
                        "Öncekine Göre": fark,
                        "Hedef Farkı": round(son_kayit["toplam_net"] - ogr["hedef_net"], 2),
                        "Not": son_kayit.get("ogretmen_notu", ""),
                    }
                )

        if ozet_listesi:
            df_ozet = pd.DataFrame(ozet_listesi)
            st.dataframe(df_ozet, use_container_width=True, hide_index=True)

            kapsam_metni = f"Sınıf: {secilen_sinif} | {secilen_deneme}"
            t_col1, t_col2 = st.columns(2)

            if "Durum" in df_ozet.columns:
                with t_col1:
                    toplu_pdf = toplu_pdf_olustur(kapsam_metni, df_ozet)
                    st.download_button(
                        label="📄 Toplu Sınıf / Trend PDF Raporu İndir",
                        data=toplu_pdf,
                        file_name=f"Toplu_Trend_Raporu_{secilen_sinif}.pdf",
                        mime="application/pdf",
                    )
            else:
                with t_col1:
                    st.caption("Belirli bir deneme seçildiğinde Excel çıktısı üzerinden tüm detayları alabilirsiniz.")

            with t_col2:
                toplu_xlsx = df_to_excel_bytes(df_ozet, "Toplu_Rapor")
                st.download_button(
                    label="📊 Toplu Raporu Excel Olarak İndir (.xlsx)",
                    data=toplu_xlsx,
                    file_name=f"Toplu_Rapor_{secilen_sinif}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
        else:
            st.warning("Seçilen filtreye ait deneme kaydı bulunamadı.")

# ---------------------------------------------------------
# 3. SEKME: TEKLİ KAYIT EKLEME
# ---------------------------------------------------------
with sekme_kayit:
    if not yetkili_mi:
        st.warning("Kayıt eklemek için sol menüden yönetici parolasını girin.")
    else:
        col_ogr, col_dnm = st.columns([1, 2])

        with col_ogr:
            st.subheader("Yeni Öğrenci Tanımla")
            with st.form("ogrenci_formu", clear_on_submit=True):
                ogr_id = st.text_input("Öğrenci No / ID", placeholder="Örn: 8A-104")
                ad_soyad = st.text_input("Ad Soyad")
                sinif = st.selectbox("Sınıf / Şube", ["5-A", "5-B", "6-A", "6-B", "7-A", "7-B", "8-A", "8-B"])
                hedef_net = st.number_input("Hedef Toplam Net", min_value=0.0, max_value=90.0, value=65.0, step=1.0)
                ogr_kaydet = st.form_submit_button("Öğrenciyi Kaydet")

                if ogr_kaydet:
                    if not ogr_id.strip() or not ad_soyad.strip():
                        st.error("Öğrenci ID ve Ad Soyad zorunludur.")
                    elif any(o["ogrenci_id"] == ogr_id.strip() for o in veri["ogrenciler"]):
                        st.error("Bu Öğrenci ID zaten kayıtlı.")
                    else:
                        veri["ogrenciler"].append(
                            {
                                "ogrenci_id": ogr_id.strip(),
                                "ad_soyad": ad_soyad.strip(),
                                "sinif": sinif,
                                "hedef_net": hedef_net,
                            }
                        )
                        veri_kaydet(veri)
                        st.success(f"{ad_soyad} sisteme eklendi.")
                        st.rerun()

        with col_dnm:
            st.subheader("Deneme Sınavı Sonucu Gir")
            if not veri["ogrenciler"]:
                st.info("Deneme sonucu girmek için önce soldan en az bir öğrenci ekleyin.")
            else:
                with st.form("deneme_formu", clear_on_submit=True):
                    ogr_map = {
                        f"{o['sinif']} - {o['ad_soyad']} ({o['ogrenci_id']})": o["ogrenci_id"]
                        for o in veri["ogrenciler"]
                    }
                    secili_ogr_label = st.selectbox("Öğrenci", list(ogr_map.keys()))
                    c_ad, c_tar = st.columns(2)
                    deneme_adi = c_ad.text_input("Deneme Adı", placeholder="Örn: Ekim Kurumsal Deneme - 1")
                    deneme_tarihi = c_tar.date_input("Sınav Tarihi", value=date.today())

                    ders_girdileri = {}
                    for ders in DERSLER:
                        d_col1, d_col2, d_col3 = st.columns([2, 1, 1])
                        d_col1.markdown(f"**{ders}**")
                        dogru = d_col2.number_input(f"{ders} Doğru", min_value=0, max_value=20, value=0, key=f"d_{ders}")
                        yanlis = d_col3.number_input(f"{ders} Yanlış", min_value=0, max_value=20, value=0, key=f"y_{ders}")
                        ders_girdileri[ders] = {"D": dogru, "Y": yanlis}

                    ogretmen_notu = st.text_area("Rehberlik / Ders Öğretmeni Gözlem Notu", height=70)
                    dnm_kaydet = st.form_submit_button("Deneme Sonucunu Kaydet")

                    if dnm_kaydet:
                        if not deneme_adi.strip():
                            st.error("Deneme adını giriniz.")
                        else:
                            ders_sonuclari = {}
                            toplam_net = 0.0
                            for ders, dy in ders_girdileri.items():
                                net = net_hesapla(dy["D"], dy["Y"])
                                ders_sonuclari[ders] = {"D": dy["D"], "Y": dy["Y"], "Net": net}
                                toplam_net += net

                            veri["denemeler"].append(
                                {
                                    "kayit_id": f"DNM-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                                    "ogrenci_id": ogr_map[secili_ogr_label],
                                    "deneme_adi": deneme_adi.strip(),
                                    "tarih": str(deneme_tarihi),
                                    "dersler": ders_sonuclari,
                                    "toplam_net": round(toplam_net, 2),
                                    "ogretmen_notu": ogretmen_notu.strip(),
                                }
                            )
                            veri_kaydet(veri)
                            st.success(f"Kayıt eklendi! Hesaplanan Toplam Net: {round(toplam_net, 2)}")
                            st.rerun()

# ---------------------------------------------------------
# 4. SEKME: EXCEL / CSV / PDF TOPLU AKTARIM
# ---------------------------------------------------------
with sekme_toplu:
    if not yetkili_mi:
        st.warning("Toplu Excel/CSV/PDF yüklemesi için sol menüden yönetici parolasını girin.")
    else:
        st.subheader("Toplu Deneme Sonucu Yükleme (Excel / CSV / Metin Tabanlı PDF)")
        st.markdown(
            "Excel/CSV şablonuyla veya metin tabanlı PDF satırlarıyla (`8A-101 | Ad Soyad | 8-A | TR:16/3 MAT:14/4 ...`) "
            "tüm sınıfı tek seferde aktarabilirsin. Sistemde olmayan öğrenciler otomatik oluşturulur."
        )

        st.download_button(
            label="📥 Örnek Excel Şablonunu İndir (.xlsx)",
            data=sablon_excel_uret(),
            file_name="Ornek_Deneme_Yukleme_Sablonu.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        st.divider()
        c_t1, c_t2 = st.columns(2)
        toplu_deneme_adi = c_t1.text_input("Yüklenecek Deneme Adı", placeholder="Örn: Kasım Kurumsal Deneme - 2")
        toplu_tarih = c_t2.date_input("Sınav Tarihi ", value=date.today())
        yuklenen_dosya = st.file_uploader(
            "Excel (.xlsx), CSV (.csv) veya PDF (.pdf) Dosyasını Seçin",
            type=["xlsx", "csv", "pdf"],
        )

        if yuklenen_dosya is not None:
            try:
                dosya_adi = yuklenen_dosya.name.lower()
                if dosya_adi.endswith(".csv"):
                    df_yukle = pd.read_csv(yuklenen_dosya)
                elif dosya_adi.endswith(".pdf"):
                    ayristirilan = pdf_satirlarini_ayristir(yuklenen_dosya)
                    df_yukle = pd.DataFrame(ayristirilan)
                else:
                    df_yukle = pd.read_excel(yuklenen_dosya)

                if df_yukle.empty:
                    st.warning("Dosyadan aktarılabilir satır okunamadı; PDF formatını veya sütun başlıklarını kontrol edin.")
                else:
                    st.write("**Dosya Önizlemesi:**")
                    st.dataframe(df_yukle.head(15), use_container_width=True)

                    if st.button("Tüm Kayıtları Sisteme Aktar"):
                        if not toplu_deneme_adi.strip():
                            st.error("Lütfen deneme adını girin.")
                        else:
                            mevcut_idler = {o["ogrenci_id"] for o in veri["ogrenciler"]}
                            eklenen_sayisi = 0

                            for idx, satir in df_yukle.iterrows():
                                o_id = str(satir["ogrenci_id"]).strip()
                                if not o_id or o_id == "nan":
                                    continue

                                if o_id not in mevcut_idler:
                                    veri["ogrenciler"].append(
                                        {
                                            "ogrenci_id": o_id,
                                            "ad_soyad": str(satir.get("ad_soyad", f"Öğrenci {o_id}")).strip(),
                                            "sinif": str(satir.get("sinif", "8-A")).strip(),
                                            "hedef_net": float(satir.get("hedef_net", 65.0) or 65.0),
                                        }
                                    )
                                    mevcut_idler.add(o_id)

                                ders_sonuclari = {}
                                toplam_net = 0.0
                                for ders in DERSLER:
                                    d_val = int(satir.get(f"{ders}_D", 0) or 0)
                                    y_val = int(satir.get(f"{ders}_Y", 0) or 0)
                                    net = net_hesapla(d_val, y_val)
                                    ders_sonuclari[ders] = {"D": d_val, "Y": y_val, "Net": net}
                                    toplam_net += net

                                not_metni = str(satir.get("ogretmen_notu", "")).strip()
                                if not_metni == "nan":
                                    not_metni = ""

                                veri["denemeler"].append(
                                    {
                                        "kayit_id": f"DNM-{datetime.now().strftime('%Y%m%d%H%M%S')}-{idx}",
                                        "ogrenci_id": o_id,
                                        "deneme_adi": toplu_deneme_adi.strip(),
                                        "tarih": str(toplu_tarih),
                                        "dersler": ders_sonuclari,
                                        "toplam_net": round(toplam_net, 2),
                                        "ogretmen_notu": not_metni,
                                    }
                                )
                                eklenen_sayisi += 1

                            veri_kaydet(veri)
                            st.success(f"{eklenen_sayisi} öğrencinin '{toplu_deneme_adi}' sonucu başarıyla aktarıldı!")
            except Exception as hata:
                st.error(f"Dosya okunurken bir hata oluştu: {hata}")
