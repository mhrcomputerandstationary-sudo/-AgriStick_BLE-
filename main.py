import csv
import random
from datetime import datetime
import flet as ft
import requests

# ================= ১. ক্লাউড ও সিস্টেম কনফিগারেশন =================
THINGSPEAK_CHANNEL_ID = "YOUR_CHANNEL_ID"
THINGSPEAK_READ_KEY = "YOUR_READ_API_KEY"

PRIMARY_DARK = "#0F291E"
PRIMARY_ACCENT = "#1B5E20"
EMERALD_BTN = "#10B981"
BG_SURFACE = "#F4F7F5"
CARD_BG = "#FFFFFF"
BORDER_COLOR = "#E2E8F0"
TEXT_MUTED = "#64748B"

# ================= ২. বাংলাদেশের ৪০+ ফসল, সবজি, মসলা ও ফলমূলের ডেটাবেস (BARC স্ট্যান্ডার্ড) =================
CROP_STANDARDS = {
    # --- দানাদার ফসল (Cereals) ---
    "বোরো ধান (Boro Rice)": {"cat": "দানাদার ফসল", "ph": (5.8, 7.0), "N": 65, "P": 30, "K": 50, "M": 45, "yield": "৬.৫ টন/হেক্টর"},
    "আমন ধান (Aman Rice)": {"cat": "দানাদার ফসল", "ph": (5.5, 6.8), "N": 50, "P": 25, "K": 40, "M": 40, "yield": "৫.২ টন/হেক্টর"},
    "আউশ ধান (Aus Rice)": {"cat": "দানাদার ফসল", "ph": (5.5, 6.8), "N": 45, "P": 22, "K": 35, "M": 38, "yield": "৪.৫ টন/হেক্টর"},
    "গম (Wheat)": {"cat": "দানাদার ফসল", "ph": (6.0, 7.2), "N": 60, "P": 32, "K": 45, "M": 30, "yield": "৪.২ টন/হেক্টর"},
    "ভুট্টা (Maize)": {"cat": "দানাদার ফসল", "ph": (5.8, 7.2), "N": 80, "P": 38, "K": 60, "M": 32, "yield": "৮.৫ টন/হেক্টর"},
    "যব / বার্লি (Barley)": {"cat": "দানাদার ফসল", "ph": (6.0, 7.5), "N": 45, "P": 25, "K": 35, "M": 25, "yield": "৩.২ টন/হেক্টর"},

    # --- অর্থকরী ও তেল-ডাল ফসল (Cash, Oil & Pulses) ---
    "পাট (Jute)": {"cat": "অর্থকরী ফসল", "ph": (5.8, 7.0), "N": 55, "P": 20, "K": 45, "M": 35, "yield": "৩.০ টন/হেক্টর"},
    "আখ (Sugarcane)": {"cat": "অর্থকরী ফসল", "ph": (6.0, 7.5), "N": 85, "P": 45, "K": 75, "M": 40, "yield": "৮৫.০ টন/হেক্টর"},
    "চা (Tea)": {"cat": "অর্থকরী ফসল", "ph": (4.5, 5.5), "N": 70, "P": 25, "K": 50, "M": 40, "yield": "২.৫ টন/হেক্টর"},
    "তুলা (Cotton)": {"cat": "অর্থকরী ফসল", "ph": (6.0, 7.5), "N": 65, "P": 35, "K": 55, "M": 30, "yield": "৩.৫ টন/হেক্টর"},
    "সরিষা (Mustard)": {"cat": "তেলবীজ", "ph": (6.0, 7.2), "N": 55, "P": 30, "K": 40, "M": 28, "yield": "১.৮ টন/হেক্টর"},
    "সূর্যমুখী (Sunflower)": {"cat": "তেলবীজ", "ph": (6.0, 7.5), "N": 50, "P": 30, "K": 40, "M": 28, "yield": "২.২ টন/হেক্টর"},
    "চিনাবাদাম (Groundnut)": {"cat": "তেলবীজ", "ph": (5.8, 6.8), "N": 25, "P": 35, "K": 45, "M": 25, "yield": "২.৪ টন/হেক্টর"},
    "মসুর ডাল (Lentil)": {"cat": "ডাল জাতীয়", "ph": (6.0, 7.5), "N": 20, "P": 30, "K": 35, "M": 24, "yield": "১.৬ টন/হেক্টর"},
    "মুগ ডাল (Mungbean)": {"cat": "ডাল জাতীয়", "ph": (6.2, 7.2), "N": 20, "P": 28, "K": 32, "M": 25, "yield": "১.৫ টন/হেক্টর"},
    "ছোলা (Chickpea)": {"cat": "ডাল জাতীয়", "ph": (6.0, 7.5), "N": 20, "P": 30, "K": 30, "M": 22, "yield": "১.৭ টন/হেক্টর"},

    # --- শাকসবজি (Vegetables) ---
    "আলু (Potato)": {"cat": "শাকসবজি", "ph": (5.2, 6.4), "N": 85, "P": 45, "K": 90, "M": 35, "yield": "২৬.০ টন/হেক্টর"},
    "মিষ্টি আলু (Sweet Potato)": {"cat": "শাকসবজি", "ph": (5.5, 6.5), "N": 55, "P": 30, "K": 65, "M": 30, "yield": "২২.০ টন/হেক্টর"},
    "টমেটো (Tomato)": {"cat": "শাকসবজি", "ph": (6.0, 6.8), "N": 70, "P": 42, "K": 75, "M": 36, "yield": "৩২.০ টন/হেক্টর"},
    "বেগুন (Brinjal / Eggplant)": {"cat": "শাকসবজি", "ph": (5.8, 6.8), "N": 75, "P": 40, "K": 65, "M": 35, "yield": "২৮.০ টন/হেক্টর"},
    "ফুলকপি (Cauliflower)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 75, "P": 40, "K": 65, "M": 38, "yield": "২৫.০ টন/হেক্টর"},
    "বাঁধাকপি (Cabbage)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 80, "P": 40, "K": 70, "M": 38, "yield": "৩০.০ টন/হেক্টর"},
    "শসা (Cucumber)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 60, "P": 35, "K": 55, "M": 38, "yield": "২০.০ টন/হেক্টর"},
    "লাউ (Bottle Gourd)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 60, "P": 35, "K": 55, "M": 36, "yield": "২৫.০ টন/হেক্টর"},
    "মিষ্টি কুমড়া (Sweet Pumpkin)": {"cat": "শাকসবজি", "ph": (5.8, 6.8), "N": 55, "P": 32, "K": 50, "M": 32, "yield": "২৪.০ টন/হেক্টর"},
    "করলা (Bitter Gourd)": {"cat": "শাকসবজি", "ph": (6.0, 6.8), "N": 60, "P": 35, "K": 55, "M": 35, "yield": "১৮.০ টন/হেক্টর"},
    "পটল (Pointed Gourd)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 65, "P": 35, "K": 55, "M": 35, "yield": "২০.০ টন/হেক্টর"},
    "ঢেঁড়স (Okra / Lady Finger)": {"cat": "শাকসবজি", "ph": (6.0, 6.8), "N": 60, "P": 32, "K": 50, "M": 34, "yield": "১৬.০ টন/হেক্টর"},
    "শিম (Country Bean)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 30, "P": 35, "K": 45, "M": 32, "yield": "১৫.০ টন/হেক্টর"},
    "মুলা (Radish)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 65, "P": 35, "K": 60, "M": 35, "yield": "২৮.০ টন/হেক্টর"},
    "গাজর (Carrot)": {"cat": "শাকসবজি", "ph": (6.0, 6.8), "N": 60, "P": 38, "K": 70, "M": 34, "yield": "২২.০ টন/হেক্টর"},
    "লাল শাক ও পালং শাক (Leafy Veg)": {"cat": "শাকসবজি", "ph": (6.0, 7.0), "N": 55, "P": 25, "K": 40, "M": 38, "yield": "১২.০ টন/হেক্টর"},

    # --- মসলা জাতীয় ফসল (Spices) ---
    "পেঁয়াজ (Onion)": {"cat": "মসলা জাতীয়", "ph": (6.0, 7.0), "N": 65, "P": 40, "K": 65, "M": 32, "yield": "১৪.০ টন/হেক্টর"},
    "রসুন (Garlic)": {"cat": "মসলা জাতীয়", "ph": (6.0, 7.0), "N": 65, "P": 40, "K": 65, "M": 30, "yield": "১০.০ টন/হেক্টর"},
    "মরিচ (Chili)": {"cat": "মসলা জাতীয়", "ph": (5.8, 6.8), "N": 65, "P": 38, "K": 60, "M": 32, "yield": "১১.০ টন/হেক্টর"},
    "আদা (Ginger)": {"cat": "মসলা জাতীয়", "ph": (5.5, 6.5), "N": 70, "P": 40, "K": 75, "M": 35, "yield": "১৮.০ টন/হেক্টর"},
    "হলুদ (Turmeric)": {"cat": "মসলা জাতীয়", "ph": (5.5, 6.5), "N": 70, "P": 40, "K": 75, "M": 35, "yield": "২০.০ টন/হেক্টর"},
    "ধনিয়া (Coriander)": {"cat": "মসলা জাতীয়", "ph": (6.0, 7.0), "N": 45, "P": 25, "K": 35, "M": 28, "yield": "২.০ টন/হেক্টর"},

    # --- ফলমূল (Fruits) ---
    "আম (Mango)": {"cat": "ফলমূল", "ph": (5.5, 7.0), "N": 65, "P": 35, "K": 70, "M": 30, "yield": "১৫.০ টন/হেক্টর"},
    "কাঁঠাল (Jackfruit)": {"cat": "ফলমূল", "ph": (5.5, 6.8), "N": 60, "P": 30, "K": 65, "M": 30, "yield": "২২.০ টন/হেক্টর"},
    "লিচু (Litchi)": {"cat": "ফলমূল", "ph": (5.5, 6.8), "N": 65, "P": 35, "K": 70, "M": 32, "yield": "১২.০ টন/হেক্টর"},
    "কলা (Banana)": {"cat": "ফলমূল", "ph": (6.0, 7.2), "N": 85, "P": 40, "K": 95, "M": 42, "yield": "৩৫.০ টন/হেক্টর"},
    "পেঁপে (Papaya)": {"cat": "ফলমূল", "ph": (6.0, 7.0), "N": 75, "P": 40, "K": 80, "M": 36, "yield": "৪০.০ টন/হেক্টর"},
    "পেয়ারা (Guava)": {"cat": "ফলমূল", "ph": (5.5, 7.2), "N": 65, "P": 35, "K": 65, "M": 32, "yield": "২০.০ টন/হেক্টর"},
    "আনারস (Pineapple)": {"cat": "ফলমূল", "ph": (4.8, 5.8), "N": 70, "P": 30, "K": 80, "M": 34, "yield": "২৮.০ টন/হেক্টর"},
    "তরমুজ (Watermelon)": {"cat": "ফলমূল", "ph": (5.8, 6.8), "N": 65, "P": 38, "K": 70, "M": 34, "yield": "৩০.০ টন/হেক্টর"},
    "ড্রাগন ফল (Dragon Fruit)": {"cat": "ফলমূল", "ph": (5.5, 6.8), "N": 60, "P": 40, "K": 75, "M": 28, "yield": "১৮.০ টন/হেক্টর"},
    "মাল্টা ও লেবু (Citrus / Lemon)": {"cat": "ফলমূল", "ph": (5.5, 6.8), "N": 65, "P": 35, "K": 65, "M": 32, "yield": "১৬.০ টন/হেক্টর"},
    "বরই / কুল (Jujube / Boroi)": {"cat": "ফলমূল", "ph": (6.0, 7.5), "N": 55, "P": 30, "K": 60, "M": 28, "yield": "১৫.০ টন/হেক্টর"},
}

def main(page: ft.Page):
    page.title = "MHR Soil Tester — AgriStick-BLE"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.window.width = 450
    page.window.height = 860
    page.padding = 0
    page.bgcolor = BG_SURFACE

    state = {"ph": 5.4, "n": 25.0, "p": 15.0, "k": 45.0, "m": 22.0, "ec": 320.0}

    gps_points = [
        {"zone": "উত্তর কোণা (Zone A)", "lat": 23.8612, "lon": 90.0014, "ph": 5.3, "n": 24, "status": "অম্লীয়/ঘাটতি", "color": "#EF4444"},
        {"zone": "মাঝের জমি (Zone B)", "lat": 23.8615, "lon": 90.0018, "ph": 6.4, "n": 58, "status": "উর্বর মাটি", "color": "#10B981"},
        {"zone": "দক্ষিণ কোণা (Zone C)", "lat": 23.8610, "lon": 90.0021, "ph": 5.9, "n": 42, "status": "মাঝারি", "color": "#F59E0B"},
    ]

    # --- স্মার্ট লাইভ ফসল সার্চ ও ড্রপডাউন ---
    crop_dropdown = ft.Dropdown(
        label="ফসল / সবজি / ফল নির্বাচন করুন",
        options=[ft.dropdown.Option(c) for c in CROP_STANDARDS.keys()],
        value="বোরো ধান (Boro Rice)",
        bgcolor=CARD_BG,
        border_color=BORDER_COLOR,
        border_radius=10,
    )

    def filter_crops(e):
        query = e.control.value.strip().lower()
        filtered = [c for c in CROP_STANDARDS.keys() if query in c.lower() or query in CROP_STANDARDS[c]["cat"].lower()]
        if filtered:
            crop_dropdown.options = [ft.dropdown.Option(c) for c in filtered]
            crop_dropdown.value = filtered
        else:
            crop_dropdown.options = [ft.dropdown.Option("কোনো ফসল পাওয়া যায়নি")]
            crop_dropdown.value = "কোনো ফসল পাওয়া যায়নি"
        page.update()

    crop_search = ft.TextField(
        label="🔍 ফসল বা ফলের নাম খুঁজুন (যেমন: আম, আলু, Rice, ধান)",
        on_change=filter_crops,
        bgcolor=CARD_BG,
        border_color=EMERALD_BTN,
        border_radius=10,
        text_size=13
    )

    land_area = ft.TextField(
        label="জমির পরিমাণ (শতাংশ)", value="10",
        keyboard_type=ft.KeyboardType.NUMBER,
        bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10
    )

    def make_metric_input(label, val, unit):
        return ft.TextField(
            label=f"{label} ({unit})", value=str(val),
            width=128, bgcolor=CARD_BG, border_color=BORDER_COLOR,
            border_radius=10, text_size=14
        )

    ph_in = make_metric_input("pH মাত্রা", state["ph"], "pH")
    m_in  = make_metric_input("আর্দ্রতা", state["m"], "%")
    ec_in = make_metric_input("লবণাক্ততা", state["ec"], "µS")
    n_in  = make_metric_input("নাইট্রোজেন", state["n"], "mg/kg")
    p_in  = make_metric_input("ফসফরাস", state["p"], "mg/kg")
    k_in  = make_metric_input("পটাশিয়াম", state["k"], "mg/kg")

    zone_in = ft.TextField(label="জমির অংশের নাম (যেমন: পূর্ব কোণা)", value="পূর্ব কোণা (Zone D)", bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    lat_in = ft.TextField(
        label="Latitude (অক্ষাংশ)", value="23.8618", width=185,
        bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10
    )
    lon_in = ft.TextField(
        label="Longitude (দ্রাঘিমাংশ)", value="90.0025", width=185,
        bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10
    )
    export_msg = ft.Text("", size=12, color=PRIMARY_ACCENT, weight=ft.FontWeight.BOLD)
    status_badge = ft.Text(
        f"● অফলাইন BLE সক্রিয় ({len(CROP_STANDARDS)} টি ফসল যুক্ত)",
        color="#A7F3D0", size=11, weight=ft.FontWeight.W_600
    )
    last_sync_txt = ft.Text(
        f"আপডেট: {datetime.now().strftime('%I:%M %p')}",
        color="#CBD5E1", size=11
    )
    tab_content_area = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=14)
    current_tab_index = 0

    def stat_card(title, value, unit, status, color_hex):
        return ft.Container(
            content=ft.Column([
                ft.Text(title, size=12, color=TEXT_MUTED, weight=ft.FontWeight.W_500),
                ft.Row([
                    ft.Text(str(value), size=20, weight=ft.FontWeight.BOLD, color="#0F172A"),
                    ft.Text(unit, size=11, color=TEXT_MUTED)
                ], alignment=ft.MainAxisAlignment.START,
                   vertical_alignment=ft.CrossAxisAlignment.END),
                ft.Container(
                    content=ft.Text(status, size=10, color=color_hex,
                                   weight=ft.FontWeight.BOLD),
                    bgcolor=f"{color_hex}18",
                    padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                    border_radius=6
                )
            ], spacing=4),
            width=128, padding=12, bgcolor=CARD_BG,
            border_radius=12, border=ft.Border.all(1, BORDER_COLOR)
        )

    def sync_cloud(e):
        status_badge.value = "● ক্লাউড সার্ভার থেকে ডেটা আনা হচ্ছে..."
        page.update()
        try:
            url = (
                f"https://api.thingspeak.com/channels/{THINGSPEAK_CHANNEL_ID}"
                f"/feeds/last.json?api_key={THINGSPEAK_READ_KEY}"
            )
            res = requests.get(url, timeout=5).json()
            ph_in.value = str(res.get("field1", state["ph"]))
            n_in.value = str(res.get("field2", state["n"]))
            p_in.value = str(res.get("field3", state["p"]))
            k_in.value = str(res.get("field4", state["k"]))
            m_in.value = str(res.get("field5", state["m"]))
            ec_in.value = str(res.get("field7", state["ec"]))
            status_badge.value = "● গ্লোবাল ক্লাউড সিঙ্ক সম্পন্ন (Live)"
            last_sync_txt.value = f"আপডেট: {datetime.now().strftime('%I:%M %p')}"
        except Exception:
            status_badge.value = "● অফলাইন মোড (ক্লাউড সংযোগ পাওয়া যায়নি)"
        page.update()

    # ================= ট্যাব ১: Soil Tracker =================
    def build_tracker_view():
        try:
            ph = float(ph_in.value)
            n = float(n_in.value)
            p = float(p_in.value)
            k = float(k_in.value)
            m = float(m_in.value)
            ec = float(ec_in.value)
        except (AttributeError, TypeError, ValueError):
            return [ft.Text("⚠️ অনুগ্রহ করে সঠিক মৃত্তিকা ডেটা ইনপুট দিন।", color="red")]

        ph_stat = "অম্লীয়" if ph < 5.8 else ("ক্ষারীয়" if ph > 7.2 else "আদর্শ")
        ph_col = "#DC2626" if ph < 5.8 or ph > 7.2 else "#16A34A"
        return [
        ft.Text("লাইভ মৃত্তিকা প্যারামিটার (7-in-1 Probe)", size=15, weight=ft.FontWeight.BOLD, color="#1E293B"),
        ft.Row([
            stat_card("মাটির pH", ph, "pH", ph_stat, ph_col),
            stat_card("আর্দ্রতা", m, "%", "সেচ প্রয়োজন" if m < 30 else "স্বাভাবিক", "#D97706" if m < 30 else "#16A34A"),
            stat_card("লবণাক্ততা", ec, "µS/cm", "নিরাপদ" if ec < 2000 else "উচ্চ লবণ", "#16A34A"),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ft.Row([
            stat_card("নাইট্রোজেন (N)", n, "mg/kg", "ঘাটতি" if n < 50 else "পর্যাপ্ত", "#DC2626" if n < 50 else "#16A34A"),
            stat_card("ফসফরাস (P)", p, "mg/kg", "ঘাটতি" if p < 25 else "পর্যাপ্ত", "#DC2626" if p < 25 else "#16A34A"),
            stat_card("পটাশিয়াম (K)", k, "mg/kg", "ঘাটতি" if k < 45 else "পর্যাপ্ত", "#D97706" if k < 45 else "#16A34A"),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ft.Container(
            content=ft.Column([
                ft.Text("ম্যানুয়াল / ব্লুটুথ ডেটা ইনপুট", size=14, weight=ft.FontWeight.BOLD, color="#0F172A"),
                ft.Row([ph_in, m_in, ec_in], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Row([n_in, p_in, k_in], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Button(
                    "ডেটা আপডেট ও প্রেসক্রিপশন দেখুন",
                    on_click=lambda _: switch_tab(1),
                    bgcolor=EMERALD_BTN, color="white", width=410, height=44
                )
            ], spacing=10),
            padding=14, bgcolor=CARD_BG, border_radius=12,
            border=ft.Border.all(1, BORDER_COLOR)
        )
    ]
# ================= ট্যাব ২: Fertilizer Prescription =================
    def build_prescription_view():
        try:
            crop = crop_dropdown.value
            if crop not in CROP_STANDARDS:
                return [
                    ft.Container(
                        content=ft.Column([crop_search, crop_dropdown]),
                        padding=14, bgcolor=CARD_BG, border_radius=12
                    ),
                    ft.Text("⚠️ অনুগ্রহ করে তালিকা থেকে একটি সঠিক ফসল নির্বাচন করুন।", color="red")
                ]
            area = float(land_area.value)
            ph = float(ph_in.value)
            n = float(n_in.value)
            p = float(p_in.value)
            k = float(k_in.value)
            std = CROP_STANDARDS[crop]
            ph_min, ph_max = std["ph"]
            rx_items = []
            if ph < ph_min:
                lime = round(0.8 * area, 2)
                rx_items.append(("ডলোমাইট চুন", f"{lime} কেজি", f"এই ফসলের আদর্শ pH ({ph_min}-{ph_max}) আনতে জমি তৈরির ৭ দিন আগে দিন।", "#DC2626"))
            elif ph > ph_max:
                gyp = round(1.0 * area, 2)
                rx_items.append(("জিপসাম সার", f"{gyp} কেজি", "মাটির অতিরিক্ত ক্ষারত্ব কমাতে প্রয়োগ করুন।", "#D97706"))
            if n < std["N"]:
                urea = round((std["N"] - n) * 0.045 * area, 2)
                rx_items.append(("ইউরিয়া সার (N)", f"{urea} কেজি", "সমান ৩ কিস্তিতে জমিতে প্রয়োগ করুন।", "#16A34A"))
            if p < std["P"]:
                tsp = round((std["P"] - p) * 0.04 * area, 2)
                rx_items.append(("টিএসপি সার (P)", f"{tsp} কেজি", "শেষ চাষের সময় মাটিতে মিশিয়ে দিন।", "#0284C7"))
            if k < std["K"]:
                mop = round((std["K"] - k) * 0.035 * area, 2)
                rx_items.append(("এমওপি সার (K)", f"{mop} কেজি", "দানা/ফল পুষ্ট ও রোগ প্রতিরোধ বাড়াতে প্রয়োগ করুন।", "#7C3AED"))
            if not rx_items:
                rx_items.append(("সুষম মাটি", "০ কেজি", "মাটিতে সব পুষ্টি উপাদান পর্যাপ্ত রয়েছে।", "#16A34A"))
            cards = []
            for title, qty, desc, accent in rx_items:
                cards.append(
                    ft.Container(
                        content=ft.Column([
                            ft.Row([
                                ft.Text(title, weight=ft.FontWeight.BOLD, size=14, color="#0F172A"),
                                ft.Container(
                                    content=ft.Text(qty, weight=ft.FontWeight.BOLD, size=13, color="white"),
                                    bgcolor=accent,
                                    padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                                    border_radius=8
                                )
                            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                            ft.Text(desc, size=12, color=TEXT_MUTED)
                        ], spacing=6),
                        padding=14, bgcolor=CARD_BG, border_radius=12,
                        border=ft.Border.all(1.5, accent)
                    )
                )
            return [
                ft.Container(
                    content=ft.Column([
                        ft.Row([
                            ft.Text("🩺 ডিজিটাল প্রেসক্রিপশন (BARC)", size=15, weight=ft.FontWeight.BOLD, color=PRIMARY_ACCENT),
                            ft.Container(
                                content=ft.Text(std["cat"], size=11, color="white", weight=ft.FontWeight.BOLD),
                                bgcolor=PRIMARY_ACCENT, padding=ft.Padding.symmetric(horizontal=8, vertical=2), border_radius=6
                            )
                        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                        crop_search,
                        crop_dropdown,
                        land_area,
                        ft.Button("প্রেসক্রিপশন আপডেট করুন", on_click=lambda _: render_tab(1), bgcolor=PRIMARY_DARK, color="white", width=410)
                    ], spacing=10),
                    padding=14, bgcolor=CARD_BG, border_radius=12, border=ft.Border.all(1, BORDER_COLOR)
                ),
                ft.Text(f"{crop} ({area} শতাংশ জমির জন্য):", weight=ft.FontWeight.BOLD, size=14),
                *cards
            ]
        except ValueError:
            return [ft.Text("⚠️ অনুগ্রহ করে সঠিক সংখ্যা ইনপুট দিন।", color="red")]
# ================= ট্যাব ৩: Smart Irrigation =================
    def build_irrigation_view():
        try:
            crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else "বোরো ধান (Boro Rice)"
            m = float(m_in.value)
            area = float(land_area.value)
            std_m = CROP_STANDARDS[crop]["M"]
            deficit_m = max(0.0, std_m - m)
            water_liters = int(round(deficit_m * 40.5 * area, 0))
            need_water = m < std_m
            return [
                ft.Container(
                    content=ft.Column([
                        ft.Text("💧 স্মার্ট সেচ ব্যবস্থাপনা কনসোল", size=16, weight=ft.FontWeight.BOLD, color="#0369A1"),
                        ft.Text(f"নির্বাচিত ফসল: {crop}", size=13, color=TEXT_MUTED),
                        ft.Divider(),
                        ft.Text(f"বর্তমান আর্দ্রতা: {m}% (এই ফসলের আদর্শ: {std_m}%)", size=14, weight=ft.FontWeight.W_600),
                        ft.Container(
                            content=ft.Column([
                                ft.Text(
                                    "জরুরি সেচ প্রয়োজন!" if need_water else "সেচের প্রয়োজন নেই",
                                    size=16, weight=ft.FontWeight.BOLD,
                                    color="#B91C1C" if need_water else "#15803D"
                                ),
                                ft.Text(
                                    f"আগামী ২৪ ঘণ্টার মধ্যে {area} শতাংশ জমিতে আনুমানিক {water_liters} লিটার পানি সেচ দিন।"
                                    if need_water else "মাটিতে পর্যাপ্ত রস জমা আছে, অতিরিক্ত পানি দেবেন না।",
                                    size=13
                                )
                            ], spacing=6),
                            padding=14,
                            bgcolor="#FEF2F2" if need_water else "#F0FDF4",
                            border_radius=10
                        )
                    ], spacing=10),
                    padding=16, bgcolor=CARD_BG, border_radius=12, border=ft.Border.all(1, BORDER_COLOR)
                )
            ]
        except ValueError:
            return [ft.Text("⚠️ সঠিক আর্দ্রতার মান দিন।", color="red")]

    # ================= ট্যাব ৪: GPS Spatial Heatmap =================
    def add_gps_point(e):
        try:
            ph = float(ph_in.value)
            n = float(n_in.value)
            lat = float(lat_in.value)
            lon = float(lon_in.value)
            zone = zone_in.value.strip() or f"Zone {len(gps_points) + 1}"
            if ph < 5.8 or n < 35:
                st, col = "অম্লীয়/ঘাটতি (লাল)", "#EF4444"
            elif ph <= 7.0 and n >= 50:
                st, col = "উর্বর মাটি (সবুজ)", "#10B981"
            else:
                st, col = "মাঝারি (হলুদ)", "#F59E0B"
            gps_points.append({"zone": zone, "lat": lat, "lon": lon, "ph": ph, "n": n, "status": st, "color": col})
            lat_in.value = str(round(lat + random.uniform(0.0002, 0.0005), 4))
            lon_in.value = str(round(lon + random.uniform(0.0002, 0.0005), 4))
            zone_in.value = f"Zone {chr(65 + len(gps_points))}"
            export_msg.value = f"✅ '{zone}' পয়েন্টটি হিটম্যাপে যুক্ত হয়েছে!"
            render_tab(3)
        except ValueError:
            export_msg.value = "⚠️ Latitude ও Longitude ঘরে সঠিক সংখ্যা দিন!"
            page.update()

    def export_csv_data(e):
        filename = "soil_heatmap_data.csv"
        with open(filename, mode="w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Zone", "Latitude", "Longitude", "pH", "Nitrogen (mg/kg)", "Soil Status"])
            for pt in gps_points:
                writer.writerow([pt["zone"], pt["lat"], pt["lon"], pt["ph"], pt["n"], pt["status"]])
        export_msg.value = f"📥 ডেটা '{filename}' ফাইলে সেভ হয়েছে!"
        page.update()

    def build_heatmap_view():
        grid_tiles = []
        for pt in gps_points:
            grid_tiles.append(
                ft.Container(
                    content=ft.Column([
                        ft.Text(pt["zone"], size=12, weight=ft.FontWeight.BOLD, color="white"),
                        ft.Text(f"pH: {pt['ph']} | N: {pt['n']}", size=11, color="white"),
                        ft.Text(f"{pt['lat']}, {pt['lon']}", size=9, color="#F8FAFC"),
                        ft.Text(pt["status"], size=10, weight=ft.FontWeight.BOLD, color="white"),
                    ], spacing=2),
                    width=185, padding=10, bgcolor=pt["color"], border_radius=10
                )
            )
        return [
            ft.Container(
                content=ft.Column([
                    ft.Text("🗺️ জিপিএস সয়েল ফার্টিলিটি হিটম্যাপ", size=15, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                    ft.Text("জমির বিভিন্ন কোণায় স্টিক পুঁতে পয়েন্ট সেভ করলে নিচে কালার-কোডেড ম্যাপ তৈরি হবে:", size=12, color=TEXT_MUTED),
                    zone_in,
                    ft.Row([lat_in, lon_in], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                    ft.Row([
                        ft.Button("📍 GPS পয়েন্ট সেভ", on_click=add_gps_point, bgcolor=EMERALD_BTN, color="white"),
                        ft.Button("📥 CSV এক্সপোর্ট", on_click=export_csv_data, bgcolor="#0284C7", color="white"),
                    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                    export_msg
                ], spacing=8),
                padding=14, bgcolor=CARD_BG, border_radius=12, border=ft.Border.all(1, BORDER_COLOR)
            ),
            ft.Text("জমির লাইভ হিটম্যাপ গ্রিড:", size=13, weight=ft.FontWeight.BOLD),
            ft.Row(grid_tiles, wrap=True, spacing=10, run_spacing=10)
        ]

    # ================= ট্যাব ৫: Yield & Analytics =================
    def build_yield_view():
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else "বোরো ধান (Boro Rice)"
        std = CROP_STANDARDS[crop]
        return [
            ft.Container(
                content=ft.Column([
                    ft.Text("📈 সম্ভাব্য ফলন ও মৃত্তিকা স্বাস্থ্য সূচক", size=16, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                    ft.Divider(),
                    ft.Text(f"নির্বাচিত ফসল: {crop} ({std['cat']})", size=14, weight=ft.FontWeight.BOLD),
                    ft.Text(f"সুষম সার প্রয়োগে সম্ভাব্য ফলন: {std['yield']}", size=14, color="#15803D", weight=ft.FontWeight.W_600),
                    ft.Text(f"• আদর্শ pH সীমা: {std['ph']} থেকে {std['ph']}", size=13),
                    ft.Text(f"• মোট সংগৃহীত GPS পয়েন্ট: {len(gps_points)} টি", size=13),
                    ft.Text(f"• ডেটাবেসে মোট ফসল/ফল: {len(CROP_STANDARDS)} প্রজাতি", size=13, color=TEXT_MUTED),
                ], spacing=8),
                padding=16, bgcolor=CARD_BG, border_radius=12, border=ft.Border.all(1, BORDER_COLOR)
            )
        ]

    def render_tab(idx):
        tab_content_area.controls.clear()
        if idx == 0:
            tab_content_area.controls.extend(build_tracker_view())
        elif idx == 1:
            tab_content_area.controls.extend(build_prescription_view())
        elif idx == 2:
            tab_content_area.controls.extend(build_irrigation_view())
        elif idx == 3:
            tab_content_area.controls.extend(build_heatmap_view())
        elif idx == 4:
            tab_content_area.controls.extend(build_yield_view())
        page.update()

    def switch_tab(idx):
        nonlocal current_tab_index
        current_tab_index = idx
        render_tab(idx)

    header = ft.Container(
        content=ft.Column([
            ft.Row([
                ft.Column([
                    ft.Text("🌱 MHR Soil Tester", size=20, weight=ft.FontWeight.BOLD, color="white"),
                    ft.Text("AgriStick-BLE • মাটির ডাক্তার প্রোব", size=12, color="#94A3B8"),
                ], spacing=2),
                ft.Button("☁️ সিঙ্ক", on_click=sync_cloud, bgcolor=EMERALD_BTN, color="white")
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Row([status_badge, last_sync_txt], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        ], spacing=8),
        bgcolor=PRIMARY_DARK,
        padding=ft.Padding.only(left=16, right=16, top=16, bottom=14),
    )
    nav_bar = ft.Container(
        content=ft.Row([
            ft.Button("📊 ট্র্যাকার", on_click=lambda _: switch_tab(0), bgcolor="#E2E8F0", color="#0F172A"),
            ft.Button("🩺 প্রেসক্রিপশন", on_click=lambda _: switch_tab(1), bgcolor="#E2E8F0", color="#0F172A"),
            ft.Button("💧 সেচ", on_click=lambda _: switch_tab(2), bgcolor="#E2E8F0", color="#0F172A"),
            ft.Button("🗺️ হিটম্যাপ", on_click=lambda _: switch_tab(3), bgcolor="#E2E8F0", color="#0F172A"),
            ft.Button("📈 ফলন", on_click=lambda _: switch_tab(4), bgcolor="#E2E8F0", color="#0F172A"),
        ], scroll=ft.ScrollMode.AUTO, spacing=6),
        padding=8, bgcolor=CARD_BG,
        border=ft.Border.only(bottom=ft.BorderSide(1, BORDER_COLOR))
    )
    page.add(
        header,
        nav_bar,
        ft.Container(content=tab_content_area, padding=14, expand=True)
    )
    render_tab(0)

ft.run(main)