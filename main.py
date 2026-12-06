import asyncio
import csv
from datetime import datetime
import json
import os
import urllib.parse
import flet as ft
import requests

try:
    fta = __import__("flet_audio")
except Exception:
    fta = None

# ================= ১. ক্লাউড ও সিস্টেম কনফিগারেশন =================
THINGSPEAK_CHANNEL_ID = "YOUR_CHANNEL_ID"
THINGSPEAK_READ_KEY = "YOUR_READ_API_KEY"

PRIMARY_DARK = "#071E14"
PRIMARY_ACCENT = "#15803D"
EMERALD_BTN = "#10B981"
BG_SURFACE = "#EEFBF3"
CARD_BG = "#FFFFFF"
BORDER_COLOR = "#CBD5E1"
TEXT_MUTED = "#475569"

HECTARE_TO_SHOTOK = 247.105
BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
ENGLISH_TO_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DB_FILE = os.path.join(APP_DIR, "crops_database.csv")
STATE_FILE = os.path.join(APP_DIR, "soil_state.json")


def resolve_logo_src() -> str:
    candidates = [
        "asset/icon.png",
        os.path.join(APP_DIR, "asset", "icon.png"),
        "assets/icon.png",
        os.path.join(APP_DIR, "assets", "icon.png"),
        "icon.png",
    ]
    for path in candidates:
        if os.path.exists(path):
            return "asset/icon.png" if path.endswith(os.path.join("asset", "icon.png")) or path == "asset/icon.png" else path
    return "asset/icon.png"


LOGO_SRC = resolve_logo_src()


def to_bn_digits(val) -> str:
    return str(val).translate(ENGLISH_TO_BN_DIGITS)


def parse_num(raw: str, default: float) -> float:
    try:
        cleaned = (raw or "").strip().translate(BENGALI_DIGITS)
        return float(cleaned)
    except ValueError:
        return default


def yield_str_to_shotok_text(yield_raw: str) -> tuple[str, str]:
    cleaned = (yield_raw or "").replace(",", "").strip()
    parts = cleaned.split()
    if not parts:
        return yield_raw, ""
    num = parse_num(parts[0], -1)
    if num <= 0:
        return yield_raw, ""

    if "টন/হেক্টর" in cleaned:
        kg_per_shotok = (num * 1000.0) / HECTARE_TO_SHOTOK
        return f"{to_bn_digits(f'{kg_per_shotok:.1f}')} কেজি", f"({yield_raw})"
    if "টি/হেক্টর" in cleaned:
        count_per_shotok = num / HECTARE_TO_SHOTOK
        return f"{to_bn_digits(f'{count_per_shotok:.1f}')} টি", f"({yield_raw})"
    return yield_raw, ""


def nutrient_mgkg_to_farmer_unit(mg_per_kg: float) -> tuple[str, str]:
    gram_per_shotok = mg_per_kg * 100.0
    if gram_per_shotok >= 1000:
        kg_per_shotok = gram_per_shotok / 1000.0
        return f"{to_bn_digits(f'{kg_per_shotok:.2f}')}", "কেজি/শতাংশ"
    return f"{to_bn_digits(int(round(gram_per_shotok)))}", "গ্রাম/শতাংশ"


# ================= ২. আলাদা CSV ফাইল থেকে ফসলের ডেটাবেস লোড করা =================
def load_crops_from_csv(csv_path: str):
    categories_list = []
    standards_dict = {}

    # সম্ভাব্য পাথ চেক (Android APK বা Desktop উভয় ক্ষেত্রেই যেন ফাইল খুঁজে পায়)
    possible_paths = [csv_path, "crops_database.csv", os.path.join("assets", "crops_database.csv")]
    target_file = next((p for p in possible_paths if os.path.exists(p)), None)

    if target_file:
        with open(target_file, mode="r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                cat = (row.get("category") or "").strip()
                name = (row.get("crop_name") or "").strip()
                if not name:
                    continue
                if cat and cat not in categories_list:
                    categories_list.append(cat)
                standards_dict[name] = {
                    "cat": cat,
                    "ph": (float(row.get("ph_min", 5.8)), float(row.get("ph_max", 7.0))),
                    "N": float(row.get("N", 60)),
                    "P": float(row.get("P", 30)),
                    "K": float(row.get("K", 50)),
                    "M": float(row.get("M", 40)),
                    "yield": (row.get("yield") or "৬.৫ টন/হেক্টর").strip(),
                }

    # যদি কোনো কারণে CSV ফাইল মিসিং থাকে তবে ফলব্যাক হিসেবে ১টি ডিফল্ট ফসল রাখবে
    if not standards_dict:
        categories_list = ["দানাদার ফসল"]
        standards_dict["বোরো ধান (Boro Rice)"] = {
            "cat": "দানাদার ফসল",
            "ph": (5.8, 7.0),
            "N": 65,
            "P": 30,
            "K": 50,
            "M": 45,
            "yield": "৬.৫ টন/হেক্টর",
        }

    return categories_list, standards_dict


CATEGORY_NAMES, CROP_STANDARDS = load_crops_from_csv(CSV_DB_FILE)

state = {"ph": 7.0, "n": 20.0, "p": 10.0, "k": 45.0, "m": 15.0, "ec": 320.0}

gps_points = [
    {"zone": "উত্তর কোণা (Zone A)", "lat": 23.8612, "lon": 90.0014, "ph": 5.3, "n": 24, "status": "অম্লীয়/ঘাটতি", "color": "#EF4444"},
    {"zone": "মাঝের জমি (Zone B)", "lat": 23.8615, "lon": 90.0018, "ph": 6.4, "n": 58, "status": "উর্বর মাটি", "color": "#10B981"},
    {"zone": "দক্ষিণ কোণা (Zone C)", "lat": 23.8610, "lon": 90.0021, "ph": 5.9, "n": 42, "status": "মাঝারি", "color": "#F59E0B"},
]


def _attach_service_or_overlay(page: ft.Page, control):
    services = getattr(page, "services", None)
    if services is not None:
        try:
            services.append(control)
            return
        except Exception:
            pass
    try:
        page.overlay.append(control)
    except Exception:
        pass


def make_logo_image(size: int, radius: float, icon_size: int, icon_color: str) -> ft.Image:
    return ft.Image(
        src=LOGO_SRC,
        width=size,
        height=size,
        fit=getattr(getattr(ft, "BoxFit", None), "COVER", None)
        or getattr(getattr(ft, "ImageFit", None), "COVER", None),
        border_radius=radius,
        error_content=ft.Icon(ft.Icons.ECO, size=icon_size, color=icon_color),
    )


async def main(flet_page: ft.Page):
    page = flet_page

    # ================= Android ভয়েস ও অ্যালার্ম অডিও প্লেয়ার =================
    voice_player = None
    chime_player = None
    if fta is not None and hasattr(fta, "Audio"):
        try:
            voice_player = fta.Audio(autoplay=True, volume=1.0)
            chime_player = fta.Audio(
                src="https://actions.google.com/sounds/v1/alarms/beep_short.ogg",
                autoplay=False,
                volume=1.0,
            )
            _attach_service_or_overlay(page, voice_player)
            _attach_service_or_overlay(page, chime_player)
        except Exception:
            voice_player = None
            chime_player = None

    def play_mobile_bangla_voice(text: str):
        if not text or not text.strip() or voice_player is None or chime_player is None:
            return
        try:
            chime_player.play()
            encoded = urllib.parse.quote(text[:195])
            tts_url = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=bn&q={encoded}"
            voice_player.src = tts_url
            voice_player.play()
            page.update()
        except Exception:
            pass

    # ================= ১. SPLASH SCREEN ANIMATION =================
    page.title = "মাটির ডাক্তার"
    page.bgcolor = "#041A10"
    page.padding = 0
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.vertical_alignment = ft.MainAxisAlignment.CENTER

    glow_shadow = ft.BoxShadow(
        blur_radius=18,
        spread_radius=1,
        color="#16803D",
        offset=ft.Offset(0, 0),
    )

    logo_widget = make_logo_image(size=210, radius=105, icon_size=120, icon_color="#16A34A")

    logo_frame = ft.Container(
        width=230,
        height=230,
        alignment=ft.Alignment(0, 0),
        border_radius=115,
        bgcolor="#0B3520",
        border=ft.Border.all(3, "#4ADE80"),
        shadow=glow_shadow,
        opacity=0.0,
        scale=0.55,
        animate_opacity=ft.Animation(800),
        animate_scale=ft.Animation(1000),
        content=ft.Container(
            width=210,
            height=210,
            border_radius=105,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            bgcolor="#FFFFFF",
            alignment=ft.Alignment(0, 0),
            content=logo_widget,
        ),
    )

    app_title = ft.Text(
        "মাটির ডাক্তার",
        size=30,
        weight=ft.FontWeight.BOLD,
        color="#FFFFFF",
        opacity=0.0,
        animate_opacity=ft.Animation(900),
    )
    tagline = ft.Text(
        "সুস্থ মাটি, সমৃদ্ধ কৃষি",
        size=15,
        color="#BBF7D0",
        opacity=0.0,
        animate_opacity=ft.Animation(1000),
    )
    loading_text = ft.Text(
        "CSV ডেটাবেস লোড হচ্ছে...",
        size=12,
        color="#A7F3D0",
        opacity=0.0,
        animate_opacity=ft.Animation(700),
    )
    loading_percent = ft.Text("০%", size=12, color="#86EFAC")
    loading_bar = ft.ProgressBar(
        value=0,
        width=220,
        color="#4ADE80",
        bgcolor="#17452D",
    )

    splash = ft.Container(
        expand=True,
        alignment=ft.Alignment(0, 0),
        bgcolor="#041A10",
        content=ft.Column(
            [
                logo_frame,
                ft.Container(height=8),
                app_title,
                tagline,
                ft.Container(height=12),
                ft.Container(content=loading_bar, width=220),
                loading_text,
                loading_percent,
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=8,
        ),
    )

    page.add(splash)
    page.update()

    await asyncio.sleep(0.15)
    logo_frame.opacity = 1.0
    logo_frame.scale = 1.0
    page.update()

    await asyncio.sleep(0.5)
    app_title.opacity = 1.0
    tagline.opacity = 1.0
    loading_text.opacity = 1.0
    page.update()

    total_steps = 20
    for step in range(total_steps + 1):
        progress = step / total_steps
        loading_bar.value = progress
        loading_percent.value = f"{to_bn_digits(int(progress * 100))}%"

        pulse = step % 8
        blur = 20 + (pulse * 6 if pulse < 4 else (7 - pulse) * 6)
        spread = 1 + (pulse if pulse < 4 else (7 - pulse))

        logo_frame.shadow = ft.BoxShadow(
            blur_radius=blur,
            spread_radius=spread,
            color="#22C55E",
            offset=ft.Offset(0, 0),
        )
        page.update()
        await asyncio.sleep(0.06)

    await asyncio.sleep(0.2)
    page.clean()

    # ================= মূল অ্যাপ শুরু =================
    page.title = "মাটির ডাক্তার — Smart Soil Doctor"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 0
    page.bgcolor = BG_SURFACE
    page.horizontal_alignment = ft.CrossAxisAlignment.STRETCH
    page.vertical_alignment = ft.MainAxisAlignment.START

    all_categories = ["সব ক্যাটাগরি (All)"] + CATEGORY_NAMES
    default_crop = "বোরো ধান (Boro Rice)" if "বোরো ধান (Boro Rice)" in CROP_STANDARDS else list(CROP_STANDARDS.keys())[0]

    alarm_status_txt = ft.Text("", size=11, weight=ft.FontWeight.BOLD, color="#991B1B")
    alarm_meta_txt = ft.Text("", size=10, color="#7F1D1D")
    last_spoken_alert = {"msg": ""}

    def on_crop_selected(e=None):
        check_soil_alarm(speak=True, force_speak=True)
        if current_tab_index in (2, 3, 6, 7):
            render_tab(current_tab_index)

    crop_dropdown = ft.Dropdown(
        label="ফসল / সবজি / ফল নির্বাচন করুন",
        options=[ft.dropdown.Option(c) for c in CROP_STANDARDS.keys()],
        value=default_crop,
        on_select=on_crop_selected,
        bgcolor=CARD_BG,
        border_color=BORDER_COLOR,
        border_radius=10,
        expand=True,
    )

    def update_crop_list(e=None):
        selected_cat = category_dropdown.value
        query = (crop_search.value or "").strip().lower()
        filtered = [
            name
            for name, info in CROP_STANDARDS.items()
            if ((selected_cat == "সব ক্যাটাগরি (All)") or (info["cat"] == selected_cat))
            and ((query in name.lower()) or (query in info["cat"].lower()))
        ]
        if filtered:
            crop_dropdown.options = [ft.dropdown.Option(c) for c in filtered]
            if crop_dropdown.value not in filtered:
                crop_dropdown.value = filtered[0]
        else:
            crop_dropdown.options = [ft.dropdown.Option("কোনো ফসল পাওয়া যায়নি")]
            crop_dropdown.value = "কোনো ফসল পাওয়া যায়নি"
        if crop_dropdown.page:
            crop_dropdown.update()
        check_soil_alarm(speak=True)

    category_dropdown = ft.Dropdown(
        label="📂 ফসলের ক্যাটাগরি বেছে নিন",
        options=[ft.dropdown.Option(cat) for cat in all_categories],
        value="সব ক্যাটাগরি (All)",
        on_select=update_crop_list,
        bgcolor="#ECFDF5",
        border_color=EMERALD_BTN,
        border_radius=10,
        expand=True,
    )

    crop_search = ft.TextField(
        label="🔍 ফসল বা ফলের নাম লিখুন",
        on_change=update_crop_list,
        bgcolor=CARD_BG,
        border_color=EMERALD_BTN,
        border_radius=10,
        text_size=13,
    )

    land_area = ft.TextField(
        label="জমির পরিমাণ (শতাংশ)",
        value="10",
        keyboard_type=ft.KeyboardType.NUMBER,
        bgcolor=CARD_BG,
        border_color=BORDER_COLOR,
        border_radius=10,
    )

    land_length_in = ft.TextField(
        label="দৈর্ঘ্য (ফুট)",
        value="66",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        bgcolor=CARD_BG,
        border_color=BORDER_COLOR,
        border_radius=10,
    )

    land_width_in = ft.TextField(
        label="প্রস্থ (ফুট)",
        value="66",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        bgcolor=CARD_BG,
        border_color=BORDER_COLOR,
        border_radius=10,
    )

    land_measure_result = ft.Column()

    def make_metric_input(label, val):
        return ft.TextField(
            label=label,
            value=str(val),
            expand=True,
            bgcolor=CARD_BG,
            border_color=BORDER_COLOR,
            border_radius=10,
            text_size=12,
            content_padding=8,
        )

    ph_in = make_metric_input("pH মাত্রা", state["ph"])
    m_in = make_metric_input("আর্দ্রতা (%)", state["m"])
    ec_in = make_metric_input("EC (µS)", state["ec"])
    n_in = make_metric_input("N (mg/kg)", state["n"])
    p_in = make_metric_input("P (mg/kg)", state["p"])
    k_in = make_metric_input("K (mg/kg)", state["k"])

    def calculate_missing_details(std: dict) -> list[dict]:
        n_val = parse_num(n_in.value, 20.0)
        p_val = parse_num(p_in.value, 10.0)
        k_val = parse_num(k_in.value, 45.0)
        m_val = parse_num(m_in.value, 15.0)
        ph_val = parse_num(ph_in.value, 7.0)
        area = max(0.1, parse_num(land_area.value, 10.0))
        deficits = []
        if n_val < std["N"]:
            diff_n = round(std["N"] - n_val, 1)
            total_gram_n = diff_n * 100.0 * area
            amt_txt = (
                f"{to_bn_digits(f'{total_gram_n / 1000.0:.2f}')} কেজি"
                if total_gram_n >= 1000
                else f"{to_bn_digits(int(round(total_gram_n)))} গ্রাম"
            )
            deficits.append({"name": "নাইট্রোজেন (N)", "detail": amt_txt})
        if p_val < std["P"]:
            diff_p = round(std["P"] - p_val, 1)
            total_gram_p = diff_p * 100.0 * area
            amt_txt = (
                f"{to_bn_digits(f'{total_gram_p / 1000.0:.2f}')} কেজি"
                if total_gram_p >= 1000
                else f"{to_bn_digits(int(round(total_gram_p)))} গ্রাম"
            )
            deficits.append({"name": "ফসফরাস (P)", "detail": amt_txt})
        if k_val < std["K"]:
            diff_k = round(std["K"] - k_val, 1)
            total_gram_k = diff_k * 100.0 * area
            amt_txt = (
                f"{to_bn_digits(f'{total_gram_k / 1000.0:.2f}')} কেজি"
                if total_gram_k >= 1000
                else f"{to_bn_digits(int(round(total_gram_k)))} গ্রাম"
            )
            deficits.append({"name": "পটাশিয়াম (K)", "detail": amt_txt})
        if m_val < std["M"]:
            diff_m = round(std["M"] - m_val, 1)
            deficits.append({"name": "আর্দ্রতা", "detail": f"{to_bn_digits(diff_m)}% কম"})
        if ph_val < std["ph"][0]:
            diff_ph = round(std["ph"][0] - ph_val, 2)
            deficits.append({"name": "মাটির pH", "detail": f"{to_bn_digits(diff_ph)} কম"})
        return deficits

    snack_txt = ft.Text("", color="white", weight=ft.FontWeight.BOLD, size=12)
    snack_bar = ft.SnackBar(
        content=ft.Row(
            [
                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color="#FDE047", size=20),
                ft.Container(content=snack_txt, expand=True),
            ],
            spacing=8,
        ),
        bgcolor="#991B1B",
        duration=5000,
    )
    _attach_service_or_overlay(page, snack_bar)

    alarm_banner = ft.Container(
        content=ft.Row(
            [
                ft.Icon(ft.Icons.CAMPAIGN, color="#DC2626", size=20),
                ft.Container(
                    content=ft.Column([alarm_status_txt, alarm_meta_txt], spacing=2),
                    expand=True,
                ),
                ft.IconButton(
                    icon=ft.Icons.VOLUME_UP,
                    icon_color="#DC2626",
                    tooltip="ভয়েস অ্যালার্ট শুনুন",
                    on_click=lambda _: play_mobile_bangla_voice(last_spoken_alert["msg"]),
                ),
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor="#FEF2F2",
        border=ft.Border.all(1.5, "#F87171"),
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=8, vertical=6),
        visible=False,
    )

    def check_soil_alarm(speak: bool = True, force_speak: bool = False):
        selected_crop = (
            crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        )
        selected_std = CROP_STANDARDS[selected_crop]
        deficits = calculate_missing_details(selected_std)
        if not deficits:
            alarm_banner.visible = False
            alarm_status_txt.value = ""
            alarm_meta_txt.value = ""
            last_spoken_alert["msg"] = ""
            if alarm_banner.page:
                alarm_banner.update()
            return
        crop_short = selected_crop.split(" (")[0]
        area_bn = to_bn_digits(max(0.1, parse_num(land_area.value, 10.0)))
        deficit_summary = " | ".join([f"{d['name']}: {d['detail']}" for d in deficits])
        spoken_summary = " এবং ".join([f"{d['name']} {d['detail']}" for d in deficits])
        alert_banner_text = f"{crop_short} ({area_bn} শতাংশ) — ঘাটতি: {deficit_summary}"
        spoken_text = f"সতর্কতা! {crop_short} ফসলের জন্য জমিতে {spoken_summary} ঘাটতি রয়েছে।"
        now_str = datetime.now().strftime("%I:%M:%S %p")
        alarm_status_txt.value = alert_banner_text
        alarm_meta_txt.value = f"সতর্কতা নোটিফিকেশন • {to_bn_digits(now_str)}"
        alarm_banner.visible = True
        if speak and (force_speak or last_spoken_alert["msg"] != spoken_text):
            last_spoken_alert["msg"] = spoken_text
            snack_txt.value = f"🚨 {alert_banner_text}"
            snack_bar.open = True
            play_mobile_bangla_voice(spoken_text)
        if alarm_banner.page:
            alarm_banner.update()
        page.update()

    async def periodic_alarm_watcher():
        while True:
            await asyncio.sleep(15)
            check_soil_alarm(speak=False)

    zone_in = ft.TextField(label="জমির অংশের নাম", value="পূর্ব কোণা (Zone D)", bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    lat_in = ft.TextField(label="Latitude", value="23.8618", expand=True, bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    lon_in = ft.TextField(label="Longitude", value="90.0025", expand=True, bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    export_msg = ft.Text("", size=12, color=PRIMARY_ACCENT, weight=ft.FontWeight.BOLD)
    status_badge = ft.Text(
        f"● অফলাইন BLE ({len(CROP_STANDARDS)} টি ফসল CSV থেকে লোড)",
        color="#A7F3D0",
        size=10,
        weight=ft.FontWeight.W_600,
    )
    last_sync_txt = ft.Text(f"আপডেট: {datetime.now().strftime('%I:%M %p')}", color="#CBD5E1", size=10)
    current_tab_index = 0
    tab_content_area = ft.Column(scroll=ft.ScrollMode.AUTO, spacing=10, expand=True)
    animated_switcher = ft.AnimatedSwitcher(
        content=tab_content_area,
        transition=ft.AnimatedSwitcherTransition.FADE,
        duration=200,
        reverse_duration=120,
        expand=True,
    )

    def calculate_land_area(e=None):
        length_ft = parse_num(land_length_in.value, -1)
        width_ft = parse_num(land_width_in.value, -1)
        if length_ft <= 0 or width_ft <= 0:
            land_measure_result.controls = [ft.Text("⚠️ দয়া করে দৈর্ঘ্য ও প্রস্থের ঘরে সঠিক সংখ্যা দিন।", color="#DC2626")]
            land_measure_result.update()
            return
        area_sqft = length_ft * width_ft
        decimals = round(area_sqft / 435.6, 2)
        bigha = round(decimals / 33.0, 2)
        katha = round(area_sqft / 720.0, 2)

        def apply_to_rx(ev):
            land_area.value = str(decimals)
            check_soil_alarm(speak=True, force_speak=True)
            switch_tab(2)

        land_measure_result.controls = [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("📐 জমির পরিমাপের ফলাফল", size=14, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                        ft.Divider(),
                        ft.Row(
                            [
                                ft.Container(
                                    content=ft.Column(
                                        [
                                            ft.Text("মোট শতাংশ", size=11, color=TEXT_MUTED),
                                            ft.Text(f"{decimals} শতাংশ", size=15, weight=ft.FontWeight.BOLD, color="#15803D"),
                                        ]
                                    ),
                                    expand=True,
                                    padding=8,
                                    bgcolor="#F0FDF4",
                                    border_radius=8,
                                ),
                                ft.Container(
                                    content=ft.Column(
                                        [
                                            ft.Text("মোট বিঘা", size=11, color=TEXT_MUTED),
                                            ft.Text(f"{bigha} বিঘা", size=15, weight=ft.FontWeight.BOLD, color="#0369A1"),
                                        ]
                                    ),
                                    expand=True,
                                    padding=8,
                                    bgcolor="#F0F9FF",
                                    border_radius=8,
                                ),
                            ],
                            spacing=8,
                        ),
                        ft.Text(f"• মোট কাঠা: {katha} কাঠা | ক্ষেত্রফল: {int(area_sqft)} বর্গফুট", size=11, color=TEXT_MUTED),
                        ft.Button("✅ এই মাপ প্রেসক্রিপশনে ব্যবহার করুন", on_click=apply_to_rx, bgcolor=EMERALD_BTN, color="white", height=42),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.5, EMERALD_BTN),
            )
        ]
        land_measure_result.update()

    def sync_cloud(e):
        status_badge.value = "● ক্লাউড সিঙ্ক হচ্ছে..."
        page.update()
        try:
            url = f"https://api.thingspeak.com/channels/{THINGSPEAK_CHANNEL_ID}/feeds/last.json?api_key={THINGSPEAK_READ_KEY}"
            res = requests.get(url, timeout=5).json()
            ph_in.value = str(res.get("field1", state["ph"]))
            n_in.value = str(res.get("field2", state["n"]))
            p_in.value = str(res.get("field3", state["p"]))
            k_in.value = str(res.get("field4", state["k"]))
            m_in.value = str(res.get("field5", state["m"]))
            ec_in.value = str(res.get("field7", state["ec"]))
            status_badge.value = "● ক্লাউড সিঙ্ক সম্পন্ন (Live)"
            last_sync_txt.value = f"আপডেট: {datetime.now().strftime('%I:%M %p')}"
        except Exception:
            status_badge.value = f"● অফলাইন মোড ({len(CROP_STANDARDS)} টি ফসল)"
            last_sync_txt.value = f"আপডেট: {datetime.now().strftime('%I:%M %p')}"
        check_soil_alarm(speak=True, force_speak=True)
        render_tab(current_tab_index)

    def stat_card(title, value, unit, status, color_hex):
        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        title,
                        size=10,
                        color=TEXT_MUTED,
                        weight=ft.FontWeight.W_600,
                        max_lines=1,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        str(value),
                        size=14,
                        weight=ft.FontWeight.BOLD,
                        color="#0F172A",
                        max_lines=1,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    (
                        ft.Text(
                            unit,
                            size=9,
                            color=TEXT_MUTED,
                            max_lines=1,
                            no_wrap=True,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        )
                        if unit
                        else ft.Container(height=0)
                    ),
                    ft.Container(
                        content=ft.Text(
                            status,
                            size=9,
                            color=color_hex,
                            weight=ft.FontWeight.BOLD,
                            max_lines=1,
                            no_wrap=True,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        bgcolor=f"{color_hex}18",
                        padding=ft.Padding.symmetric(horizontal=5, vertical=2),
                        border_radius=5,
                    ),
                ],
                spacing=2,
            ),
            expand=True,
            padding=7,
            bgcolor=CARD_BG,
            border_radius=12,
            border=ft.Border.all(1.2, BORDER_COLOR),
        )

    def build_home_grid():
        ph_val = parse_num(ph_in.value, 7.0)
        m_val = parse_num(m_in.value, 15.0)
        crop_short = (crop_dropdown.value or "বোরো ধান").split(" (")[0]
        quick_strip = ft.Container(
            content=ft.Row(
                [
                    ft.Text(f"🌱 {crop_short}", size=11, weight=ft.FontWeight.BOLD, color="#065F46", max_lines=1, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(f"pH: {ph_val}", size=11, weight=ft.FontWeight.BOLD, color="#0F172A", max_lines=1, no_wrap=True),
                    ft.Text(f"আর্দ্রতা: {m_val}%", size=11, weight=ft.FontWeight.BOLD, color="#0369A1", max_lines=1, no_wrap=True),
                ],
                alignment=ft.MainAxisAlignment.SPACE_AROUND,
            ),
            bgcolor="#DCFCE7",
            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
            border_radius=10,
            border=ft.Border.all(1, "#86EFAC"),
        )
        sky_tile_style = {
            "gradient": ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=["#38BDF8", "#BAE6FD", "#E0F2FE"],
            ),
            "border": ft.Border.all(1.8, "#0C4A6E"),
        }

        def sky_grid_tile(title, icon_data, tab_idx, icon_color="#0C4A6E"):
            return ft.Container(
                content=ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(icon_data, size=16, color=icon_color),
                            ft.Text(
                                title,
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                color="#0F172A",
                                max_lines=1,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                        spacing=4,
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                    bgcolor="#E6FFFFFF",
                    padding=ft.Padding.symmetric(horizontal=4, vertical=6),
                    border_radius=14,
                    alignment=ft.Alignment(0, 0),
                ),
                height=96,
                expand=True,
                padding=6,
                border_radius=12,
                on_click=lambda _, idx=tab_idx: switch_tab(idx),
                **sky_tile_style,
            )

        return [
            quick_strip,
            ft.Row([sky_grid_tile("ট্র্যাকার", ft.Icons.SHOW_CHART, 1, "#0369A1"), sky_grid_tile("প্রেসক্রিপশন", ft.Icons.MEDICAL_SERVICES, 2, "#0F766E")], spacing=8),
            ft.Row([sky_grid_tile("সেচ", ft.Icons.WATER_DROP, 3, "#0284C7"), sky_grid_tile("জমি মাপা", ft.Icons.SQUARE_FOOT, 4, "#0C4A6E")], spacing=8),
            ft.Row([sky_grid_tile("হিটম্যাপ", ft.Icons.MAP, 5, "#0369A1"), sky_grid_tile("ফলন", ft.Icons.ANALYTICS, 6, "#1D4ED8")], spacing=8),
            ft.Container(
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.VERIFIED_USER, size=20, color="#0C4A6E"),
                        ft.Text("আদর্শ মান", size=17, weight=ft.FontWeight.BOLD, color="#0F172A", max_lines=1, no_wrap=True),
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                    spacing=6,
                ),
                height=50,
                border_radius=12,
                on_click=lambda _: switch_tab(7),
                **sky_tile_style,
            ),
        ]

    def build_tracker_view():
        ph = parse_num(ph_in.value, 7.0)
        n = parse_num(n_in.value, 20.0)
        p = parse_num(p_in.value, 10.0)
        k = parse_num(k_in.value, 45.0)
        m = parse_num(m_in.value, 15.0)
        ec = parse_num(ec_in.value, 320.0)
        ph_stat = "অম্লীয়" if ph < 5.8 else ("ক্ষারীয়" if ph > 7.2 else "আদর্শ")
        ph_col = "#DC2626" if ph < 5.8 or ph > 7.2 else "#16A34A"
        n_val_txt, n_unit_txt = nutrient_mgkg_to_farmer_unit(n)
        p_val_txt, p_unit_txt = nutrient_mgkg_to_farmer_unit(p)
        k_val_txt, k_unit_txt = nutrient_mgkg_to_farmer_unit(k)

        def on_tracker_save(_):
            check_soil_alarm(speak=True, force_speak=True)
            switch_tab(2)

        return [
            ft.Text("লাইভ মৃত্তিকা প্যারামিটার (7-in-1 Probe)", size=13, weight=ft.FontWeight.BOLD, color="#1E293B"),
            ft.Row([stat_card("মাটির pH", ph, "pH", ph_stat, ph_col), stat_card("আর্দ্রতা", m, "%", "সেচ জরুরি" if m < 30 else "স্বাভাবিক", "#D97706" if m < 30 else "#16A34A"), stat_card("লবণাক্ততা", ec, "µS", "নিরাপদ" if ec < 2000 else "বেশি", "#16A34A")], spacing=6),
            ft.Row([stat_card("নাইট্রোজেন", n_val_txt, n_unit_txt, "ঘাটতি" if n < 50 else "পর্যাপ্ত", "#DC2626" if n < 50 else "#16A34A"), stat_card("ফসফরাস", p_val_txt, p_unit_txt, "ঘাটতি" if p < 25 else "পর্যাপ্ত", "#DC2626" if p < 25 else "#16A34A"), stat_card("পটাশিয়াম", k_val_txt, k_unit_txt, "ঘাটতি" if k < 45 else "পর্যাপ্ত", "#D97706" if k < 45 else "#16A34A")], spacing=6),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("ম্যানুয়াল / ব্লুটুথ ডেটা ইনপুট", size=13, weight=ft.FontWeight.BOLD, color="#0F172A"),
                        ft.Row([ph_in, m_in, ec_in], spacing=6),
                        ft.Row([n_in, p_in, k_in], spacing=6),
                        ft.Button("ডেটা আপডেট ও প্রেসক্রিপশন দেখুন", on_click=on_tracker_save, bgcolor=EMERALD_BTN, color="white", height=44),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.2, BORDER_COLOR),
            ),
        ]

    def build_prescription_view():
        crop = crop_dropdown.value
        selector_box = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("🩺 ডিজিটাল প্রেসক্রিপশন", size=14, weight=ft.FontWeight.BOLD, color=PRIMARY_ACCENT),
                            ft.Container(
                                content=ft.Text(CROP_STANDARDS[crop]["cat"] if crop in CROP_STANDARDS else "ফসল", size=10, color="white", weight=ft.FontWeight.BOLD),
                                bgcolor=PRIMARY_ACCENT,
                                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                                border_radius=6,
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    category_dropdown,
                    crop_search,
                    crop_dropdown,
                    ft.Row([ft.Container(content=land_area, expand=True), ft.Button("📐 জমি মাপুন", on_click=lambda _: switch_tab(4), bgcolor="#0284C7", color="white", height=46)], spacing=8),
                    ft.Button("প্রেসক্রিপশন আপডেট করুন", on_click=lambda _: (check_soil_alarm(speak=True, force_speak=True), render_tab(2)), bgcolor=PRIMARY_DARK, color="white", height=42),
                ],
                spacing=8,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            padding=12,
            bgcolor=CARD_BG,
            border_radius=12,
            border=ft.Border.all(1.2, BORDER_COLOR),
        )
        if crop not in CROP_STANDARDS:
            return [selector_box, ft.Text("⚠️ অনুগ্রহ করে তালিকা থেকে একটি সঠিক ফসল নির্বাচন করুন।", color="#DC2626")]
        area = max(0.1, parse_num(land_area.value, 10.0))
        ph = parse_num(ph_in.value, 7.0)
        n = parse_num(n_in.value, 20.0)
        p = parse_num(p_in.value, 10.0)
        k = parse_num(k_in.value, 45.0)
        std = CROP_STANDARDS[crop]
        rx_items = []
        if ph < std["ph"][0]:
            lime = round(0.8 * area, 2)
            rx_items.append(("ডলোমাইট চুন", f"{lime} কেজি", f"আদর্শ pH ({std['ph'][0]}-{std['ph'][1]}) আনতে জমি তৈরির ৭ দিন আগে দিন।", "#DC2626"))
        elif ph > std["ph"][1]:
            gyp = round(1.0 * area, 2)
            rx_items.append(("জিপসাম সার", f"{gyp} কেজি", "মাটির অতিরিক্ত ক্ষারত্ব কমাতে প্রয়োগ করুন।", "#D97706"))
        if n < std["N"]:
            urea = round((std["N"] - n) * 0.045 * area, 2)
            rx_items.append(("ইউরিয়া সার (N)", f"{urea} কেজি", "সমান ৩ কিস্তিতে জমিতে প্রয়োগ করুন।", "#16A34A"))
        if p < std["P"]:
            tsp = round((std["P"] - p) * 0.04 * area, 2)
            rx_items.append(("টিএসপি সার (P)", f"{tsp} কেজি", "শেষ চাষের সময় মাটিতে মিশিয়ে দিন।", "#0284C7"))
        if k < std["K"]:
            mop = round((std["K"] - k) * 0.035 * area, 2)
            rx_items.append(("এমওপি সার (K)", f"{mop} কেজি", "দানা/ফল পুষ্ট ও রোগ প্রতিরোধ বাড়াতে প্রয়োগ করুন।", "#7C3AED"))
        if not rx_items:
            rx_items.append(("সুষম মাটি", "০ কেজি", "মাটিতে সব পুষ্টি উপাদান পর্যাপ্ত রয়েছে।", "#16A34A"))
        cards = [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(title, weight=ft.FontWeight.BOLD, size=13, color="#0F172A"),
                                ft.Container(
                                    content=ft.Text(qty, weight=ft.FontWeight.BOLD, size=11, color="white"),
                                    bgcolor=accent,
                                    padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                                    border_radius=8,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Text(desc, size=11, color=TEXT_MUTED),
                    ],
                    spacing=5,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.5, accent),
            )
            for title, qty, desc, accent in rx_items
        ]
        return [selector_box, ft.Text(f"{crop} ({area} শতাংশ জমির জন্য সুপারিশ):", weight=ft.FontWeight.BOLD, size=12, color="#0F172A"), *cards]

    def build_irrigation_view():
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        std = CROP_STANDARDS[crop]
        current_m = parse_num(m_in.value, 15.0)
        area = max(0.1, parse_num(land_area.value, 10.0))
        target_m = std["M"]
        if current_m < target_m * 0.75:
            status, color, liters = "জরুরি সেচ", "#DC2626", int(round((target_m - current_m) * 18 * area))
            advice = f"মাটির আর্দ্রতা ({current_m}%) ফসলের আদর্শ ({target_m}%) মাত্রার নিচে। আজই পরিমিত সেচ দিন।"
        elif current_m < target_m:
            status, color, liters = "স্বল্প সেচ", "#D97706", int(round((target_m - current_m) * 12 * area))
            advice = "আগামী ২৪-৪৮ ঘণ্টার মধ্যে সেচ দিলে গাছের বৃদ্ধি ভালো থাকবে।"
        else:
            status, color, liters = "যথেষ্ট", "#16A34A", 0
            advice = "বর্তমানে অতিরিক্ত সেচের প্রয়োজন নেই; জলাবদ্ধতা এড়িয়ে চলুন।"
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text("💧 স্মার্ট সেচ নির্দেশিকা", size=14, weight=ft.FontWeight.BOLD, color="#0369A1"),
                                ft.Container(content=ft.Text(status, size=10, color="white", weight=ft.FontWeight.BOLD), bgcolor=color, padding=ft.Padding.symmetric(horizontal=8, vertical=3), border_radius=8),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Text(f"ফসল: {crop} | জমি: {area} শতাংশ", size=11, color=TEXT_MUTED),
                        ft.Row([stat_card("বর্তমান আর্দ্রতা", current_m, "%", "সেন্সর মান", color), stat_card("আদর্শ আর্দ্রতা", target_m, "%", "ফসলের মান", "#0284C7"), stat_card("প্রয়োজনীয় পানি", liters, "লিটার", f"{area} শতাংশে", "#0369A1")], spacing=6),
                        ft.Text(advice, size=12, color="#0F172A"),
                    ],
                    spacing=8,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.5, color),
            )
        ]

    def build_land_measure_view():
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("📐 জমির মাপ ক্যালকুলেটর (শতাংশ, কাঠা ও বিঘা)", size=13, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                        ft.Row([land_length_in, land_width_in], spacing=8),
                        ft.Button("হিসাব করুন", on_click=calculate_land_area, bgcolor=EMERALD_BTN, color="white", height=42),
                    ],
                    spacing=10,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.2, BORDER_COLOR),
            ),
            land_measure_result,
        ]

    def add_gps_zone(e):
        ph_val = parse_num(ph_in.value, 6.5)
        n_val = parse_num(n_in.value, 45.0)
        lat_val = parse_num(lat_in.value, 23.8618)
        lon_val = parse_num(lon_in.value, 90.0025)
        name_val = (zone_in.value or "").strip() or f"নতুন জোন ({len(gps_points) + 1})"
        if ph_val < 5.6 or n_val < 30:
            st_txt, col_hex = "অম্লীয়/ঘাটতি", "#EF4444"
        elif n_val >= 50 and 5.8 <= ph_val <= 7.2:
            st_txt, col_hex = "উর্বর মাটি", "#10B981"
        else:
            st_txt, col_hex = "মাঝারি", "#F59E0B"
        gps_points.append({"zone": name_val, "lat": lat_val, "lon": lon_val, "ph": ph_val, "n": n_val, "status": st_txt, "color": col_hex})
        render_tab(5)

    def build_heatmap_view():
        zone_cards = [
            ft.Container(
                content=ft.Row(
                    [
                        ft.Column([ft.Text(pt["zone"], size=12, weight=ft.FontWeight.BOLD, color="#0F172A"), ft.Text(f"GPS: {pt['lat']:.4f}, {pt['lon']:.4f} | pH: {pt['ph']}", size=10, color=TEXT_MUTED)], spacing=2, expand=True),
                        ft.Container(content=ft.Text(pt["status"], size=10, color="white", weight=ft.FontWeight.BOLD), bgcolor=pt["color"], padding=ft.Padding.symmetric(horizontal=8, vertical=4), border_radius=8),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                padding=10,
                bgcolor=CARD_BG,
                border_radius=10,
                border=ft.Border.all(1.2, pt["color"]),
            )
            for pt in gps_points
        ]
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("🗺️ জমির GPS হিটম্যাপ জোন", size=14, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                        zone_in,
                        ft.Row([lat_in, lon_in], spacing=8),
                        ft.Button("+ বর্তমান সেন্সর ডেটা দিয়ে জোন যুক্ত করুন", on_click=add_gps_zone, bgcolor=PRIMARY_ACCENT, color="white", height=40),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.2, BORDER_COLOR),
            ),
            *zone_cards,
        ]

    def export_csv_report(e):
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        area = max(0.1, parse_num(land_area.value, 10.0))
        shotok_yield_txt, _ = yield_str_to_shotok_text(CROP_STANDARDS[crop]["yield"])
        filename = f"matir_doctor_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["ফসল", "জমি (শতাংশ)", "pH", "আর্দ্রতা (%)", "EC (µS)", "N", "P", "K", "গড় ফলন (প্রতি শতাংশ)"])
                writer.writerow([crop, area, parse_num(ph_in.value, 7.0), parse_num(m_in.value, 15.0), parse_num(ec_in.value, 320.0), parse_num(n_in.value, 20.0), parse_num(p_in.value, 10.0), parse_num(k_in.value, 45.0), shotok_yield_txt])
            export_msg.value = f"✅ রিপোর্ট সংরক্ষিত হয়েছে: {filename}"
        except Exception as ex:
            export_msg.value = f"⚠️ এক্সপোর্ট ব্যর্থ: {ex}"
        export_msg.update()

    def build_yield_view():
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        std = CROP_STANDARDS[crop]
        area = max(0.1, parse_num(land_area.value, 10.0))
        ton_per_ha = parse_num(std["yield"].split()[0], 0.0)
        est_kg = round((ton_per_ha * 1000.0 / HECTARE_TO_SHOTOK) * area, 1) if ton_per_ha > 0 else 0.0
        shotok_yield_txt, _ = yield_str_to_shotok_text(std["yield"])
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("📈 আনুমানিক ফলন ও রিপোর্ট", size=14, weight=ft.FontWeight.BOLD, color="#1D4ED8"),
                        ft.Text(f"ফসল: {crop} ({std['cat']})", size=12, weight=ft.FontWeight.BOLD, color="#0F172A"),
                        ft.Row([stat_card("গড় ফলন (শতাংশ)", shotok_yield_txt, "প্রতি শতাংশ", "তথ্যসূত্র", "#1D4ED8"), stat_card(f"{area} শতাংশে ফলন", f"{est_kg}" if est_kg > 0 else shotok_yield_txt, "কেজি" if est_kg > 0 else "", "আনুমানিক", "#15803D")], spacing=6),
                        ft.Button("💾 CSV রিপোর্ট সেভ করুন", on_click=export_csv_report, bgcolor=PRIMARY_DARK, color="white", height=42),
                        export_msg,
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.2, BORDER_COLOR),
            )
        ]

    def build_ideal_standards_view():
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        std = CROP_STANDARDS[crop]
        n_val_txt, n_unit_txt = nutrient_mgkg_to_farmer_unit(std["N"])
        p_val_txt, p_unit_txt = nutrient_mgkg_to_farmer_unit(std["P"])
        k_val_txt, k_unit_txt = nutrient_mgkg_to_farmer_unit(std["K"])
        shotok_yield_txt, hectare_ref_txt = yield_str_to_shotok_text(std["yield"])
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("🎯 ফসলের আদর্শ মৃত্তিকা মান", size=14, weight=ft.FontWeight.BOLD, color="#0369A1"),
                        category_dropdown,
                        crop_search,
                        crop_dropdown,
                        ft.Button("নির্বাচিত ফসলের মান দেখুন", on_click=lambda _: (check_soil_alarm(speak=True, force_speak=True), render_tab(7)), bgcolor="#0284C7", color="white", height=40),
                    ],
                    spacing=8,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=12,
                bgcolor=CARD_BG,
                border_radius=12,
                border=ft.Border.all(1.2, BORDER_COLOR),
            ),
            ft.Row([stat_card("আদর্শ pH", f"{std['ph'][0]}–{std['ph'][1]}", "", crop.split(" (")[0], "#0284C7"), stat_card("আদর্শ আর্দ্রতা", std["M"], "%", "মাটির মান", "#0D9488"), stat_card("গড় ফলন", shotok_yield_txt, "প্রতি শতাংশ", hectare_ref_txt or "গড়", "#15803D")], spacing=6),
            ft.Container(
                content=ft.Text("💡 কৃষকের সুবিধার জন্য প্রতি শতাংশ জমিতে প্রয়োজনীয় পুষ্টি উপাদানের পরিমাণ (গ্রাম ও কেজি/শতাংশ) দেখানো হয়েছে।", size=10, color="#065F46"),
                bgcolor="#ECFDF5",
                padding=8,
                border_radius=8,
                border=ft.Border.all(1, "#A7F3D0"),
            ),
            ft.Row([stat_card("নাইট্রোজেন", n_val_txt, n_unit_txt, "আদর্শ মাত্রা", "#16A34A"), stat_card("ফসফরাস", p_val_txt, p_unit_txt, "আদর্শ মাত্রা", "#0284C7"), stat_card("পটাশিয়াম", k_val_txt, k_unit_txt, "আদর্শ মাত্রা", "#7C3AED")], spacing=6),
        ]

    sub_nav_bar = ft.Container(
        content=ft.Row(
            [
                ft.TextButton("« হোম", on_click=lambda _: switch_tab(0)),
                ft.TextButton("ট্র্যাকার", on_click=lambda _: switch_tab(1)),
                ft.TextButton("প্রেসক্রিপশন", on_click=lambda _: switch_tab(2)),
                ft.TextButton("সেচ", on_click=lambda _: switch_tab(3)),
                ft.TextButton("জমি মাপা", on_click=lambda _: switch_tab(4)),
                ft.TextButton("হিটম্যাপ", on_click=lambda _: switch_tab(5)),
                ft.TextButton("ফলন", on_click=lambda _: switch_tab(6)),
                ft.TextButton("আদর্শ মান", on_click=lambda _: switch_tab(7)),
            ],
            scroll=ft.ScrollMode.AUTO,
            spacing=0,
        ),
        bgcolor="#E6F7EC",
        padding=ft.Padding.symmetric(horizontal=4, vertical=2),
        border=ft.Border.only(bottom=ft.BorderSide(1, BORDER_COLOR)),
        visible=False,
    )

    def render_tab(idx: int):
        nonlocal current_tab_index
        current_tab_index = idx
        sub_nav_bar.visible = idx != 0
        builders = {
            0: build_home_grid,
            1: build_tracker_view,
            2: build_prescription_view,
            3: build_irrigation_view,
            4: build_land_measure_view,
            5: build_heatmap_view,
            6: build_yield_view,
            7: build_ideal_standards_view,
        }
        tab_content_area.controls = builders.get(idx, build_home_grid)()
        page.update()

    def switch_tab(idx: int):
        render_tab(idx)

    header = ft.Container(
        content=ft.Row(
            [
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Container(
                                    content=make_logo_image(size=24, radius=12, icon_size=20, icon_color="#FBBF24"),
                                    bgcolor="white",
                                    padding=2,
                                    border_radius=14,
                                ),
                                ft.Text("মাটির ডাক্তার", size=19, weight=ft.FontWeight.BOLD, color="white"),
                            ],
                            spacing=6,
                        ),
                        status_badge,
                        last_sync_txt,
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Container(
                    content=ft.Row([ft.Icon(ft.Icons.CLOUD_SYNC, color="white", size=15), ft.Text("সিঙ্ক", color="white", size=12, weight=ft.FontWeight.BOLD)], spacing=4),
                    bgcolor=EMERALD_BTN,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                    border_radius=20,
                    on_click=sync_cloud,
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=PRIMARY_DARK,
        padding=ft.Padding.only(left=14, right=14, top=36, bottom=10),
    )

    page. add(
        header,
        sub_nav_bar,
        ft.Container(
            content=ft.Column([alarm_banner, animated_switcher], spacing=8, expand=True),
            padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            margin=ft.Margin.all(5),
            border_radius=14,
            border=ft.Border.all(1.5, BORDER_COLOR),
            bgcolor=BG_SURFACE,
            expand=True,
        ),
    )
    check_soil_alarm(speak=True, force_speak=True)
    asyncio.create_task(periodic_alarm_watcher())
    render_tab(0)


if __name__ == "__main__":
    ft.run(main)
