import asyncio
import csv
import io
from datetime import datetime
import json
import os
import urllib.parse
import flet as ft
import math
from datetime import timezone
from urllib.parse import urlencode
from urllib.request import urlopen
import base64
import zlib

# Inlined ThingSpeak module: Android does not require cloud.py.
FIELD_MAP = {"ph": 1, "n": 2, "p": 3, "k": 4, "m": 5, "t": 6, "ec": 7}
LIMITS = {"ph": (0, 14), "m": (0, 100), "t": (-50, 100),
          "ec": (0, 65535), "n": (0, 65535), "p": (0, 65535), "k": (0, 65535)}

def parse_feed(feed):
    if not isinstance(feed, dict) or not feed.get("entry_id"):
        raise ValueError("No valid ThingSpeak entry")
    readings = {}
    for name, field in FIELD_MAP.items():
        raw = feed.get(f"field{field}")
        if name == "t" and raw in (None, ""):
            readings[name] = None  # older 6-field entry
            continue
        value = float(raw)
        lo, hi = LIMITS[name]
        if not math.isfinite(value) or not lo <= value <= hi:
            raise ValueError(f"Invalid {name} reading")
        readings[name] = value
    stamp = datetime.fromisoformat(feed["created_at"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing feed timezone")
    age = max(0, (datetime.now(timezone.utc) - stamp).total_seconds())
    return readings, stamp, age, str(feed["entry_id"])

def fetch_latest(channel_id, read_key):
    if not str(channel_id).isdigit():
        raise ValueError("Channel ID must be numeric")
    endpoint = f"https://api.thingspeak.com/channels/{channel_id}/feeds/last.json"
    if read_key:
        endpoint += "?" + urlencode({"api_key": read_key})
    with urlopen(endpoint, timeout=8) as response:
        payload = json.load(response)
    return parse_feed(payload)

# ===== LOCAL SENSOR TRANSPORTS =====
"""Transport decoders. No Android hardware libraries imported here."""
import http.client
import ipaddress
import json
import math
import struct
from datetime import datetime, timezone

NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

def checked(vals):
    result = {}
    for k, (lo, hi) in LIMITS.items():
        v = float(vals[k])
        if not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError("Invalid sensor reading: " + k)
        result[k] = v
    return result

def crc16(data):
    c = 0xFFFF
    for byte in data:
        c ^= byte
        for _ in range(8):
            c = (c >> 1) ^ (0xA001 if c & 1 else 0)
    return c

def request(slave, register, count):
    if not 1 <= slave <= 247:
        raise ValueError("Modbus ID must be 1–247")
    frame = struct.pack(">BBHH", slave, 3, register, count)
    return frame + struct.pack("<H", crc16(frame))

def decode(frame, slave, count):
    if len(frame) < 5 or crc16(frame[:-2]) != struct.unpack("<H", frame[-2:])[0]:
        raise ValueError("No valid Modbus CRC")
    if frame[0] != slave:
        raise ValueError("Wrong Modbus address")
    if frame[1] == 0x83:
        raise ValueError("Modbus exception " + str(frame[2]))
    if frame[1] != 3 or frame[2] != count * 2 or len(frame) != 5 + count * 2:
        raise ValueError("Invalid Modbus frame length")
    return struct.unpack(">" + "H" * count, frame[3:-2])

def signed(v):
    return v - 65536 if v >= 32768 else v

def register_plan(profile):
    if profile == "A":
        return [(0x0000, 7)]
    if profile == "B":
        return [(0x0006, 1), (0x0012, 2), (0x0015, 1), (0x001E, 3)]
    raise ValueError("Unknown sensor register profile")

def decode_usb_frames(frames, profile, slave):
    plan = register_plan(profile)
    if len(frames) != len(plan):
        raise ValueError("Incomplete RS485 reading")
    values = [decode(bytes(f), slave, c) for f, (_, c) in zip(frames, plan)]
    if profile == "A":
        m, t, ec, ph, n, p, k = values[0]
        ph /= 10
    else:
        ph = values[0][0] / 100
        m, t = values[1]
        ec = values[2][0]
        n, p, k = values[3]
    return checked({"ph": ph, "n": n, "p": p, "k": k, "m": m / 10,
                    "t": signed(t) / 10, "ec": ec})

def decode_ble(packet):
    if len(packet) != 15 or packet[0] != 0:
        raise ValueError("ESP32 BLE sensor read failed")
    _, ph, n, p, k, m, t, ec = struct.unpack(">B7H", packet)
    return checked({"ph": ph/100, "n": n, "p": p, "k": k,
                    "m": m/10, "t": signed(t)/10, "ec": ec})

def fetch_local(ip, token):
    try:
        address = ipaddress.IPv4Address(ip.strip())
    except ValueError:
        raise ValueError("Enter ESP32's local IPv4 address")
    if not any(address in net for net in NETWORKS):
        raise ValueError("Only private local Wi-Fi IP addresses are allowed")
    if not token or not token.isascii() or not token.isalnum() or len(token) > 64:
        raise ValueError("Enter the local access token (letters/numbers)")
    conn = http.client.HTTPConnection(str(address), 8080, timeout=12)
    try:
        conn.request("GET", "/soil", headers={"X-Matir-Token": token, "Connection": "close"})
        res = conn.getresponse()
        if res.status != 200:
            raise OSError(f"ESP32 HTTP {res.status}")
        data = json.loads(res.read(4096))
        if data.get("ok") is not True:
            raise OSError("ESP32 sensor error")
        return checked(data["readings"])
    finally:
        conn.close()

def packet_with_timestamp(readings, source):
    stamp = datetime.now(timezone.utc)
    return checked(readings), stamp, 0, source + ":" + stamp.isoformat()

try:
    from matir_hardware import MatirHardware
except ImportError:
    MatirHardware = None

try:
    fta = __import__("flet_audio")
except Exception:
    fta = None

# ================= ১. ক্লাউড ও সিস্টেম কনফিগারেশন =================
# Prefer the existing editable cloud_config.json. For APKs that bundle
# only main.py, retain the original channel and read-only credential here.
_DEFAULT_CLOUD_CONFIG = {'channel_id': '3615369', 'read_key': 'RD1M3TOHPYX1CPPP'}

def load_cloud_config():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloud_config.json")
    config = _DEFAULT_CLOUD_CONFIG.copy()
    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict) and str(loaded.get("channel_id", "")).isdigit():
            config = loaded
    except (OSError, ValueError):
        pass
    return str(config["channel_id"]), str(config.get("read_key", ""))

THINGSPEAK_CHANNEL_ID, THINGSPEAK_READ_KEY = load_cloud_config()

PRIMARY_DARK = "#173D34"
PRIMARY_ACCENT = "#247354"
EMERALD_BTN = "#247354"
BG_SURFACE = "#F3F6F4"
CARD_BG = "#FFFFFF"
BORDER_COLOR = "#DBE5E0"
TEXT_MUTED = "#52675F"

HECTARE_TO_SHOTOK = 247.105
BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
ENGLISH_TO_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DB_FILE = os.path.join(APP_DIR, "crops_database.csv")
STATE_FILE = os.path.join(APP_DIR, "soil_state.json")


# Flet resolves assets relative to the explicit assets_dir below.
LOGO_SRC = "icon.png"


def to_bn_digits(val) -> str:
    return str(val).translate(ENGLISH_TO_BN_DIGITS)


def parse_num(raw: str, default: float) -> float:
    try:
        cleaned = (raw or "").strip().translate(BENGALI_DIGITS)
        value = float(cleaned)
        return value if math.isfinite(value) else default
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
_EMBEDDED_CROP_DB = (
    b"eNq1XF9TG1eWf99P0ZUnTZVsaxpJKI9AxnZiY1PAjGv2ZeoitaUOrW5tqzs2ebKzFXtdM6l98BASwizrXSLJAhSKBwK1U/BVqP0C"
    b"+xX23nPuv27JVqsvU0lhkFr6nXvu+X/Ovf/3P1d1EjnNINwq1sOg8yeftJ1ip/WntuvDP+R58VFxpfiguFzcch2v8U/Xvd517/K6"
    b"N4Cf+PuJdd07vO6dX/dOi9e9o+v+n+lr9Cd9uY8PW4XFIAysVbfu/KZYuV0rzt8uFauV4lypWCkVy5Xidf/o9nX/kH5inz5+57p3"
    b"cd1/fd3bvu5/By+dZAB+dd0bMSwNdaFNfIlaKVYpMsWzK8Vyif1PESnqwBT1zXXvLIEad1OgdIW2XZyjC65R0KHxUi/gtdfA7O8Y"
    b"s3tX1713Og33tzZCt5Hi+HyF0VCpIMdHlIyeERnn1/2X170d9gj7FAW/sthXsCdPgaY9+Enpu0wwKAzaJHLraS7RrSlJLr035pJi"
    b"jgK/RfebLp0K5Orq51ajRXy7pokkpQB2q2xzkez9gyj4RafgU42CWnHOlkpxbCyeH6BglKSgplEwXwIKbEXByJACJgKDhAhQCo4p"
    b"vOsTgJ/X1NNOq6eZDFDhpJv9pOWQ6DcUgC7vts22eQ7WN1fi6mjG5GPQg33xkUursEzcr6Xi2cVaick0wqLima3qe6r81iTclaBT"
    b"D0LfSuDjnoLiz90MV0ewp7+Kj1xNpGXtmeNE1hIlR3Bes0BzZUpInzLeWMd+oSJm3bFA0C7B8XyH1ocKGAk9Z0ugg9mzgQC7wg2M"
    b"2b6jpXsDNu1u8Dwirmctu57nRCjQbMUMDVyOzbZ+YMz6XaVOhZUw6AYZEIemCnwJlvwEQR3KVQ0UJZzZbpuJlwQ1sxp7EEXQvf07"
    b"f7OwFoTNVtzWIOkKy0yj7PKNuIu38OS5VXhMoq4SWQwYGFOFVxrdADu34bMvwYnvU0mN65vP0EgJS6i2sVzMoidn4nvPAYN5XgxP"
    b"TikOswwRiQL29dT+3S4Xa6AOn4K4gEc6yonwDl7FnRqJUIDFIhL6M5e0A79hTSVhlJOEbU3z30n9oPA6FUskbFCH400n4zgnGROs"
    b"okRHY6ig2R4Li1zldnmQf5v3GTp7dp/F3YV1Fl8FKMNMlqj9pxENM75VJsP5cXbhQR5OpECXWk4Ybllp7Cq483nF3rzYR/DgDmgN"
    b"yyhC1/+Sbucd63fNZscjPrdGsF7ArFaMJetAylEKfTWIqURzGj4ETBndywl8CECn8MYQnNkSiT33qRc8c8KEP+V4NVzoYW7msldf"
    b"ighNQ93YIE1HIdZKYjtrZis81Vg7GXvVaVhj+POQJ7AwuWZmt0RkzPzMtowYwqBeDzxXUx3J4SpGLPmNFHvkF3hvCO9dCcs1Ynzu"
    b"dN163KbivOh41Eg5nY7YaKHBCS3Ky/Yz+Jv68aWYwm3owlSVUWLNDAMfoYbwhQga1lpBSGPBMchKjScbptxFaXrDCg1R5DnWvSAO"
    b"G5OWVjXTkwk2fhtUdQSu5+9a5LsStzubrq+MA4OH3A6ygAFmHvmsMM+wx6EXui1cOxWkJ+R5mg+KhLKZMd6GnT0FzEU3ipxQhwK7"
    b"L1leMdvaN+B26FM/0U9Q5rYJ1Y/JmEqceHqRd5uH8P4pC5tcP6J2KC1PFX1xBqryN5CnH4GPq26j6XxgSSW5pKP8QnMlfv4Ij++g"
    b"sPpkczpq3piojw4THuwBR9c6gT9hmRADlWvGy9wWzmRbGHeKue6QrjIKQh/HJDSvPv4XPPhSqCFLITZDQjXwIWlsWXddut4wqRg3"
    b"sqNnsJfMedBgJKKh16JDtFx7DpZXrqC56RvFBifwEwxe4Y80kPboHmpwkK/YKbhhfhO7D4hnIDsvBe49iuv41DMStUYb8qSyjQF0"
    b"P789OxTRAH38P+D3XUvWrqC88Df4HNthS2P93dDx6600KyopVrzPzQoeBTLrQBput5U2QVXz7GlH5veQJIVBlJRVCD5M/cWZcFlY"
    b"kFuPQ9/tpP1zVeH08svqFWbU1AWHQaBX/SDKqCoTk5dhb5OB+YOg5YVkw/3I1gyMY2T+PgbFC20S0nynlfDrWDaF0M1AD4Zin77R"
    b"Qdc6NHOutxL7hYVygTfMjcd1/LWOt0w8skFCS+JqBXruJgzzHYz4RxjBSdwnhAUVY6iSu2XbTDqxVrKPtXDF3chpT9hTxeOqmRTh"
    b"nu7rkF/EkWM9dMhTbZFYwavJULxnGIprcHpQzmH1DAB31DAD0Gylri5gNdOYuJ+2seM/F723X1Owy3E3ou7Kuhc6jq8XE0V7I3v9"
    b"+4N27mdYMC+RJrhNolZMUti21oS0zTYYHzzVfWWKgvs05Km3FAlCxsoV3uErcxL6+dV3l9XVmGPGjf8esk3xemGdhAErDTUagdZh"
    b"5IbZPMMdiiIvb3gCKPUM6i8s+55CCemKpYSk3bEYVROoKVfM8sG36CPk4n/nOZ0WNSbWXeoArT+StlagQoduXhkb8WauBnvPZZhi"
    b"jTzGhmiIoRom3ufw24ClgAk7WvgsjNvdyK1v0u1eDkIqeUR1fColPmNg10yrNzyt2BW+g7VCWNWRuD5FBkm3FolP/1MqVwNd/5R3"
    b"M9+byBvPMIbIAPUmZTtAr5AO2SLpymCtJEu++SsrvMT7EjKbh04UxXUnkblpbsogzdgVQw0DHB2wkjUzLMDusTqz6ztdZ0JpUAaR"
    b"VTN9OodHtpMtqDOr8M9xvU7BXbrfa/8SExGNg5zbqYLAwEivziAXYbUdVLARfHAIFCF1+7Im/Q7cTYsGu21Gjy37ccK8ZDT2hzwk"
    b"6n+j5mms/33xVxS3S1GepQ7vv1mE5jcD1XNEUzZfknnY4cxwF5hSCbAdNKBABPUn7S5p0oBwMqxK/4Yzwx4C509lu4bldORrzx2D"
    b"QkNWkVBHM0OdatL8jarZCdiHFDAk1jTOTp8emrSRYgxExvdquQvtkNqOCStOM/dwZuQLmTPD5h7Dnz/qi75PQneD+qpmYuGgUVUB"
    b"b+dl+A7oi1zyMfy5I7HvBXTZG62gObbyMovPNJ6/n3nl0l/8J0/hCl+Q+ubTMHa1Fi9mMzO1/8ZlCqt6zP8+dCNqntLxxXxJcnD2"
    b"r9/Vmrusp3qL8sJKojJzTG7NWWPoENJr+/d+ZnQcJUTZxSbR6xT4YtDeIK6VaeUzbyA4ed0A7uAgAliiD7h6Htq+z2MBz0WpjQeV"
    b"GGSskY3QHYeDVG2myGLC3gq3AgopEZdaNFYlEjI5xFSrScjZxSkZxiBrh8INQgW840yJZIZ5loq4apoEwO7F5CsilN7WcoPMSX4a"
    b"5mcpoxMB11tUVNOoNVGUytwTmmDeBwKFBmgrNDoinY5HA6MyC8940I8cLGcN+tMge5ohuBQF/X2UmivM9lN0YDbwwHlmTaIIzEKN"
    b"N2pyie8BAGHyt8dLN23HC7SGGyZ6onqZC+WIuyzeL7mCWGuT46Sql0p0ZteMd8JBo5kZ4MjQKUtvSDPwrbtjnqMMmpE9r0kjjrhb"
    b"TA/sPQ4J68/QZIp4EZmUO+f2xxDIciNDXW6D+n6f46mZmDGcYR4cZOMe2lJMYY7AYzwgza+pw3DaKCgVrSVTLc3QKpmsIMJXQf7P"
    b"1qkGEw94FjNG0UrAxGmMGOU4R3mk9oQZojuolmiNTmWvmorVAtNH60HM5me+iL+MNxwtacapJJU0H+ZUmzc64uLC7xmeBlPj6xQw"
    b"swuUtDcwSoGLLCwF9cCP5UCkkKga/PwEkyEK2MP/Ee9qAt4nE110/6VwWSc4MeJEjmc9iiPKyIXQqRP2uxZKgukVcxuzx+5iAKmw"
    b"Qrz2Fk0P2L9qaTicWDXJu77HvJqXrAqfUTvKQXCjampKza7mjSPFmQAWz+2JmZdFj4bEGzA0RoWQtGNf8Q0XVlHpVi+3RvJM+pT5"
    b"iOfWAjoiOW8uZD2/tXmVnMC4T/OJFS9ua2sBM42F7pyCjinqkMcXhc/9BvWu1mPP/crRcECVNJ7ltZwj4YlwLmEtovFuygGpNeW2"
    b"mK9QunnZ9Ezo8SGfTsICOt8uEfaOmaY8nlYdTxlx+8w+pOZ20STTXNynuqDslfTydi0ve8+h0czBWGjfCRqu55GkUSyB8c+t0Kfw"
    b"zjYOScY0Juo61j2a4jti5FWz8NnbEBNyMzS3T4KAbxObXSOOpxkOocTCcOQSyJ4GJivbCbmosP4RQ7INTNSByE0OhLlYJ20WoTSU"
    b"ucUDBGxZ1bxWiVfvRLh3pAZqqZ6F5BnYw0Q0pM395VrYK4hf0bqDHHSTneqaWQHtZCzw2RfnvFZJeyOOCJj1Ei4HyqRYS8vJwKFW"
    b"RTvTI+UV0u26E0PlWeNJLELyVuIej95Ye4nlP3oaK/MhmoA89t1ETiDnRm8MFmOBCyExQx5l9l9YHyBpnbScsBOHrjWNuOkFrmnE"
    b"YSImS33beqd7InFrLNdIkVVj1RNtQuPQmGcnImYbwACR59YncSFzjDENTm8TXVrCk7JylejTLLVcz02nqFr80Tem4UiMqb9Tp2eS"
    b"lCwGzZiGktNI6RkLxUAkYilecK87obink/mINDUiK9KAVMFLljMdYZ1G4Svhi+/xKT0BNC8y7Ozjq9OwLvAwCEWEAai2EzJpnAw4"
    b"uAlp7ItemhgSoLlRSAPHhj6CrQ7F1TKdM8ogfldiCORAnjtN0xGz1qneKMYebVk7ImlGhnbymKK1XV/0xiqqNwYnq/pTjwFmU3qZ"
    b"3EhYyG8sAKcS/8htOlqoZzNTp51G7E89p5fBAr+GGiQNJe46ftyk9mZTweEO63BHpnB/EZELhfNV4DdpaYeGng9zVJ4BHSB7yZYc"
    b"YaqkWtHZjm9Pg+2Jc2UvtXOX7FCM6/skUUDiyDwdMvem/y40aBcPrlG0tgrfq4lGtzl7sU92mnISIL3iHIpufyvqZJUx9FBeEAF1"
    b"FDWSJoZV1LjOjcQDGDT19DPpukwtu36UnBNLjDaYm2Qs/PF7Kna0oi+MVlCZYqlat5scy6tIu5gpAXgnp0ZZYn3Ap7WYw6V07BU5"
    b"kWJESTxN4f3I1epzthghl2byyAz2SJXNdBpu4X0MC6ufW8ukG4e3ahoNUAWl7Jc0/GK6dLiyQl/3cuw3N/j8Ng5P2DhYbmc1X1kY"
    b"fglDgttCr18LBaPb3VaG88aRfxKqDX09t77ZccjYFvNT2wzu2AwOi4nn+kZLPoNg4/i+aCn+FtJ2u5bVJ03F/1ZEvRcp4V6h3jfw"
    b"k+i2LZgthGtkhn4oXhro0EvBs46CLWmwN7THySlU7KriCYorvGhDTKOu0+jv1ny6mlYW1bQb1vAEWbcwB+Z6vkZCt9sit35b1ogB"
    b"npRtRYyhqp/IpCLJIFE95Vz5GAWG8nCAoTDLdbuk7SSvLpgl9MuIdA7RyUPX7zoOOwB41yPPx4IyTe4GpnLHajInoh6j5nDpgmM/"
    b"eVRZjGIKYRvcBLyqJ4iDOoW1YGsjcQrKFmdxJGzfDHZXu2DgSLvlgQ0UhexUOO89YQij4CuZLuOYCo/9tHM5HHgoqpVr5Gma5UrM"
    b"yjdjafB8FC/yQBZ/zKtR/dfy6gf0NaQbBaGQ+EmkfFy3vhWC9bM4yfcicYvGAfi1X/UIbp/de9DtEosdbkge3oAsdy7bpS/TkHvw"
    b"kTO0cRL5ScuNHIms+jFwZmSululOlGnI25zLDPLQKjxwfJH8JNGqxSzDVtPQRtyVs0d4cOx0I5Js0YFCy1Tg2AjwFTUezHI0SVgn"
    b"vlbcxws6cAwIrq46NF7cLg7kMLdcZrYJ6y9Y2weU6ZnN9N1if7BsMXj61HFEDdzmBUdxOsxcFV6JvTrRKq8DSzYyYKm/ZzdkNKyl"
    b"IIpUxbWinWMuZcpbp9Ey5CVqbewzRch91/MkGclByApvY5tryolmnU+swmq8AbcOlMEoi6Z8RUtiB4bGiHdN8fTLerBB6vUgPdIy"
    b"ry1vaGr88NDcgSWOb/4E1vhE2KYRC/o83kvSmz0l/fC/ns4mEuFsUsdHtAUBhQWquc+CoKHaPTx5xYIM248BzvVP+PIMkPKekDM5"
    b"VLMjywekvREEyZ57Ra410+jXdHj2kYNx7FUSRYSV+JbAbKVumuRmK2PrDp05OuAEjF6mYTeIsCtouk6ies+bGWU25PKeT7gkBl3O"
    b"5bUVFPeTDHic3z10szLUWKbhezPwJt4rMcPM0sewT8RxnxfJCyaZ1Y6pXMPa5cle2bmAtQ/YHXfGa8dr5FSvES+Weis2gE04eqTh"
    b"Bl7cndRSkpSY7sKeyKlkq5h1K5yQMoGI7a/w1hkWzDjwyBB4V93bwMtUI8GRU+lpWFUh3Oqyk6tOO26PXf9BU6q57IMMHyPnSISj"
    b"V7ooLrCT11T5viDdtusnwz5u7LL1E6ZtgnZMmT2wK7regqbCFAqOM4x+TRGDI+5AN9xuPe4m75URKpg2TtKATQWQ5m+b3yZbeBzW"
    b"W25DlJ1RvfH62FJRK15iNnQh7kI8nwHzwxnkmJF9HLK7if2IeNZYcmmr5JL+ZCN+N2AB9Dkh2bf6jLQ8lyTvScH4aQ4uOWDm6kDr"
    b"CL0QewBIFPOvkLTwm3LfotM948vGXBJ4Qb/sh+v+v/Iv45f8XHKndAc8qLJM2Hk61szDghc41h/AQKROQvJEdJhFH7PTKgO8c8j+"
    b"7wfelrVIui6bLl2Pva6rVSFqop6duemenY4Bn+rSgpJHjqONMmIaWsaJJC0gYd+qYGbClHqzx+cM9Igo/DLWj1DwxWO43fspkW7n"
    b"hEexPU9cm4DTqH8gXbI5Dj7LXSnZydB7oGgVf2Cz1l7babaS57/V5g9vEP9beOM7Pv2QiBcWuq1npEmznxYRJf6aoiRjaSQ7JWeg"
    b"tHxeCYthLRKRr2jMlLBX2FmCqtToBhnxsxhj3OY3L8ER4SCKrQeBRz50D/oN6+EFWiphvl4oE3uhVZBYSWErpMmSR7TJX6WitSIf"
    b"7TJSkFfi0AEQIoq/9wIaQYrZ44W2R1Spio/R2jPMec5iodiHh7pXwSzqBxFVPiId1wmtu0GjwS4407uBNj9/WlEdycHNbtxQy9wv"
    b"dapWSEgUMXh2aR6EuFKStzn0bpaYPe1aV3XdgCSJxsDsev9pRN2waPfhiLp27YU8IHjEjyLJ/hcNF1rE9estoiZI8UrfOcxLmcv4"
    b"N3Z9tfqIip3+H8saBG0="
)

def load_crops_from_csv(csv_path: str):
    categories_list = []
    standards_dict = {}

    # সম্ভাব্য পাথ চেক (Android APK বা Desktop উভয় ক্ষেত্রেই যেন ফাইল খুঁজে পায়)
    possible_paths = [csv_path, "crops_database.csv", os.path.join(APP_DIR, "assets", "crops_database.csv"), os.path.join("assets", "crops_database.csv")]
    target_file = next((p for p in possible_paths if os.path.exists(p)), None)

    # If Android omitted the external CSV, use its byte-identical bundled copy.
    try:
        if target_file:
            csv_handle = open(target_file, mode="r", encoding="utf-8-sig")
        else:
            csv_handle = io.StringIO(
                zlib.decompress(base64.b64decode(_EMBEDDED_CROP_DB)).decode("utf-8-sig")
            )
    except OSError:
        csv_handle = io.StringIO(
            zlib.decompress(base64.b64decode(_EMBEDDED_CROP_DB)).decode("utf-8-sig")
        )

    if csv_handle:
        with csv_handle as f:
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

state = {"ph": 7.0, "n": 20.0, "p": 10.0, "k": 45.0, "m": 15.0, "ec": 320.0, "t": None}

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

    source_mode = {"name": "demo", "entry": None, "stamp": None, "busy": False, "auto": os.environ.get("MATIR_TEST_MODE") != "1"}
    connection = {"mode": "cloud", "generation": 0}
    hardware = None

    async def hardware_transport():
        nonlocal hardware
        if MatirHardware is None or not str(page.platform).lower().endswith("android"):
            raise OSError("USB/Bluetooth requires the Android APK with hardware extension")
        if hardware is None:
            hardware = MatirHardware()
            _attach_service_or_overlay(page, hardware)
            page.update()
            await asyncio.sleep(0.2)
        return hardware

    mode_labels = {"cloud": "ThingSpeak Cloud", "wifi": "Local Wi-Fi",
                   "ble": "Bluetooth (BLE)", "usb": "USB / OTG"}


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

    async def play_voice_async(text: str):
        if not text or voice_player is None or chime_player is None:
            return
        try:
            await chime_player.play()
            encoded = urllib.parse.quote(text[:195])
            voice_player.src = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=bn&q={encoded}"
            page.update()
            await voice_player.play()
        except Exception:
            pass

    def play_mobile_bangla_voice(text: str):
        page.run_task(play_voice_async, text)

    # ================= ১. SPLASH SCREEN ANIMATION =================
    page.title = "মাটির ডাক্তার"
    page.fonts = {"Noto Bengali": "NotoSansBengali-Regular.ttf"}
    page.theme = ft.Theme(font_family="Noto Bengali", color_scheme_seed=PRIMARY_ACCENT)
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
    page.title = "মাটির ডাক্তার — Smart Soil Doctor v3.0"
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
    t_in = make_metric_input("তাপমাত্রা (°C)", "")
    metric_fields = {"ph": ph_in, "n": n_in, "p": p_in, "k": k_in,
                     "m": m_in, "t": t_in, "ec": ec_in}

    def select_manual(e=None):
        source_mode["name"] = "manual"
        connection["generation"] += 1
        source_mode["auto"] = False
        auto_switch.value = False
        tracker_auto_switch.value = False
        status_badge.value = "● ম্যানুয়াল ডেটা · Auto sync বন্ধ"
        last_sync_txt.value = "সেন্সর ডেটা নয়"
        page.update()

    for field in metric_fields.values():
        field.on_change = select_manual

    def validate_manual():
        for name, control in metric_fields.items():
            if name == "t" and not str(control.value or "").strip():
                continue
            val = parse_num(control.value, float("nan"))
            lo, hi = LIMITS[name]
            if not math.isfinite(val) or not lo <= val <= hi:
                control.error_text = "সঠিক মান দিন"
                page.update()
                return False
            control.error_text = None
        return True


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
        if source_mode["name"] == "demo":
            alarm_banner.visible = False
            return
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
        alarm_banner.visible = current_tab_index not in (1, 8)
        if speak and (force_speak or last_spoken_alert["msg"] != spoken_text):
            last_spoken_alert["msg"] = spoken_text
            snack_txt.value = f"🚨 {alert_banner_text}"
            if not snack_bar.open:
                page.show_dialog(snack_bar)
            play_mobile_bangla_voice(spoken_text)
        last_spoken_alert["msg"] = spoken_text
        if alarm_banner.page:
            alarm_banner.update()
        page.update()

    zone_in = ft.TextField(label="জমির অংশের নাম", value="পূর্ব কোণা (Zone D)", bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    lat_in = ft.TextField(label="Latitude", value="23.8618", expand=True, bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    lon_in = ft.TextField(label="Longitude", value="90.0025", expand=True, bgcolor=CARD_BG, border_color=BORDER_COLOR, border_radius=10)
    export_msg = ft.Text("", size=12, color=PRIMARY_ACCENT, weight=ft.FontWeight.BOLD)
    file_picker = ft.FilePicker()
    _attach_service_or_overlay(page, file_picker)
    status_badge = ft.Text(
        "● নমুনা ডেটা · সেন্সর সংযোগ বাকি",
        color="#D8F1E4",
        size=11,
        weight=ft.FontWeight.W_600,
    )
    last_sync_txt = ft.Text("সেন্সর আপডেট: —", color="#CBD5E1", size=10)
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

    async def sync_cloud(e=None):
        # Existing refresh handlers all use the currently chosen transport.
        if source_mode["busy"]:
            return
        source_mode["busy"] = True
        mode = connection["mode"]
        generation = connection["generation"]
        status_badge.value = "● " + mode_labels[mode] + " সংযোগ হচ্ছে…"
        connection_message.value = "সেন্সর রিডিং নেওয়া হচ্ছে…"
        page.update()
        try:
            if mode == "cloud":
                result = await asyncio.to_thread(fetch_latest, THINGSPEAK_CHANNEL_ID, THINGSPEAK_READ_KEY)
            elif mode == "wifi":
                readings = await asyncio.to_thread(fetch_local, ip_field.value, token_field.value)
                result = packet_with_timestamp(readings, "wifi")
            elif mode == "usb":
                bridge = await hardware_transport()
                plan = register_plan(profile_field.value)
                slave = int(slave_field.value)
                frames = [list(request(slave, start, count)) for start, count in plan]
                responses = await bridge.read_usb(frames, int(baud_field.value), parity_field.value, int(stop_field.value))
                result = packet_with_timestamp(decode_usb_frames(responses, profile_field.value, slave), "usb")
            elif mode == "ble":
                bridge = await hardware_transport()
                result = packet_with_timestamp(decode_ble(await bridge.read_ble()), "ble")
            else:
                raise ValueError("Unknown connection mode")
            readings, stamp, age, entry = result
            if connection["generation"] != generation:
                return
            if e is None and not source_mode["auto"]:
                return
            new_entry = source_mode["entry"] != entry or source_mode["name"] != mode
            for key, control in metric_fields.items():
                value = readings[key]
                control.value = "" if value is None else f"{value:g}"
                control.error_text = None
            source_mode.update(name=mode, entry=entry, stamp=stamp)
            if mode == "cloud" and age > 300:
                status_badge.value = "● ক্লাউড · পুরোনো রিডিং"
            else:
                status_badge.value = "● " + mode_labels[mode] + " · সর্বশেষ রিডিং"
            last_sync_txt.value = f"সেন্সর: {stamp.astimezone().strftime('%d/%m %H:%M:%S')}"
            connection_message.value = "রিডিং সফল"
            check_soil_alarm(speak=new_entry and age <= 300)
            if (new_entry or e is not None) and current_tab_index in (0, 1, 2, 3, 6, 7):
                render_tab(current_tab_index)
        except Exception as exc:
            if connection["generation"] == generation:
                status_badge.value = "● সংযোগ ব্যর্থ · আগের ডেটা"
                connection_message.value = str(exc)[:220] or "সেন্সর সংযোগ পরীক্ষা করুন"
        finally:
            source_mode["busy"] = False
            page.update()

    async def toggle_auto(e):
        source_mode["auto"] = bool(e.control.value)
        auto_switch.value = source_mode["auto"]
        tracker_auto_switch.value = source_mode["auto"]
        page.update()
        if source_mode["auto"]:
            await sync_cloud(e)

    auto_switch = ft.Switch(value=source_mode["auto"], on_change=toggle_auto, active_color=PRIMARY_ACCENT)
    tracker_auto_switch = ft.Switch(value=source_mode["auto"], on_change=toggle_auto, active_color=PRIMARY_ACCENT)

    def change_connection(e):
        connection["mode"] = e.control.value
        connection["generation"] += 1
        # Switching modes never silently overwrites previous readings.
        source_mode["auto"] = False
        auto_switch.value = False
        tracker_auto_switch.value = False
        connection_message.value = "সংযোগ নির্বাচন হয়েছে; রিফ্রেশ করুন।"
        status_badge.value = "● " + mode_labels[connection["mode"]] + " · অপেক্ষায়"
        render_tab(current_tab_index)

    connection_dropdown = ft.Dropdown(
        label="সংযোগের ধরন", value="cloud",
        options=[ft.dropdown.Option(key=k, text=v) for k,v in mode_labels.items()],
        on_select=change_connection, border_radius=10,
    )
    ip_field = ft.TextField(label="ESP32 IP address", value="192.168.4.1", border_radius=10)
    token_field = ft.TextField(label="Local access token (ESP32 code)", password=True, can_reveal_password=True, border_radius=10)
    profile_field = ft.Dropdown(label="Modbus register map", value="A",
        options=[ft.dropdown.Option(key="A", text="Profile A"), ft.dropdown.Option(key="B", text="Profile B")])
    baud_field = ft.Dropdown(label="Baud rate", value="4800", expand=True,
        options=[ft.dropdown.Option(key=str(b),text=str(b)) for b in (4800,9600,19200)])
    slave_field = ft.TextField(label="Modbus slave ID",value="1",expand=True,keyboard_type=ft.KeyboardType.NUMBER)
    parity_field = ft.Dropdown(label="Parity",value="N",expand=True,
        options=[ft.dropdown.Option(key="N",text="None"), ft.dropdown.Option(key="E",text="Even"), ft.dropdown.Option(key="O",text="Odd")])
    stop_field = ft.Dropdown(label="Stop bits",value="1",expand=True,
        options=[ft.dropdown.Option(key="1",text="1"), ft.dropdown.Option(key="2",text="2")])
    connection_message = ft.Text("ThingSpeak সংযোগ প্রস্তুত",size=11,color=TEXT_MUTED,selectable=True)

    def connection_fields():
        mode = connection["mode"]
        if mode == "wifi":
            return [ft.Text("ফোনকে MatirDoctor hotspot অথবা একই router-এ যুক্ত করুন। ESP32-এর IP দিন।",size=11,color=TEXT_MUTED),ip_field,token_field]
        if mode == "usb":
            return [ft.Text("USB-to-RS485 OTG adapter এবং সেন্সরের নির্ধারিত পাওয়ার সংযুক্ত করুন।",size=11,color=TEXT_MUTED),
                    profile_field,ft.Row([baud_field,slave_field]),ft.Row([parity_field,stop_field])]
        if mode == "ble":
            return [ft.Text("ESP32-তে BLE চালু করুন এবং ফোনের Bluetooth permission দিন।",size=11,color=TEXT_MUTED)]
        return [ft.Text("ThingSpeak · ইন্টারনেট প্রয়োজন",size=11,color=TEXT_MUTED)]

    async def periodic_cloud():
        # Only phone/PC polling. By default cloud sync remains as before.
        while True:
            if source_mode["auto"]:
                await sync_cloud()
            await asyncio.sleep(20)

    def stat_card(title, value, unit, status, color_hex, icon=None):
        return ft.Container(
            content=ft.Column([
                (ft.Row([
                    ft.Container(
                        content=ft.Icon(icon, size=18, color=color_hex),
                        bgcolor="#EDF4F0", border_radius=10, padding=8),
                    ft.Text(title, size=12, color=TEXT_MUTED, weight=ft.FontWeight.W_600, expand=True),
                ], spacing=8) if icon is not None else
                 ft.Text(title, size=11, color=TEXT_MUTED, weight=ft.FontWeight.W_600)),
                ft.Text(str(value), size=24 if icon is not None else 17, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                ft.Text(unit or " ", size=11, color=TEXT_MUTED),
                ft.Text(status, color=color_hex, size=11, weight=ft.FontWeight.W_600),
            ], spacing=5),
            bgcolor=CARD_BG, padding=12, border_radius=16,
            border=ft.Border.all(1, BORDER_COLOR), expand=True,
        )

    def source_label():
        if source_mode["name"] == "cloud":
            return "ThingSpeak • শেষ সংরক্ষিত সেন্সর রিডিং"
        if source_mode["name"] in ("wifi", "ble", "usb"):
            return mode_labels[source_mode["name"]] + " • সর্বশেষ সেন্সর রিডিং"
        if source_mode["name"] == "manual":
            return "ম্যানুয়ালি দেওয়া মান"
        return "নমুনা ডেটা — প্রকৃত সেন্সর রিডিং নয়"

    def reading_cards():
        ph = parse_num(ph_in.value, 7.0)
        m = parse_num(m_in.value, 15.0)
        ec = parse_num(ec_in.value, 320.0)
        n = parse_num(n_in.value, 20.0)
        p = parse_num(p_in.value, 10.0)
        k = parse_num(k_in.value, 45.0)
        t = parse_num(t_in.value, float("nan"))
        std = CROP_STANDARDS.get(crop_dropdown.value, CROP_STANDARDS[default_crop])
        green, amber, blue = "#247354", "#B56B16", "#267FA2"
        def shown(value):
            return f"{value:g}" if math.isfinite(value) else "—"
        def nutrient(title, v, target, icon, tint):
            return stat_card(title, shown(v), "mg/kg", "ঘাটতি" if v < target else "পর্যাপ্ত",
                             amber if v < target else tint, icon)
        return [
            ft.Row([
                stat_card("আর্দ্রতা", shown(m), "%", "কম" if m < std["M"] else "পর্যাপ্ত",
                          blue, ft.Icons.WATER_DROP),
                stat_card("তাপমাত্রা", shown(t), "°C", "রিডিং নেই" if not math.isfinite(t) else "মাটির তাপমাত্রা",
                          "#C47742", ft.Icons.THERMOSTAT),
            ], spacing=10),
            ft.Row([
                stat_card("pH মাত্রা", shown(ph), "pH", "আদর্শ" if std["ph"][0] <= ph <= std["ph"][1]
                          else ("অম্লীয়" if ph < std["ph"][0] else "ক্ষারীয়"),
                          green if std["ph"][0] <= ph <= std["ph"][1] else amber, ft.Icons.SCIENCE),
                stat_card("পরিবাহিতা", shown(ec), "µS/cm", "EC", "#666BA5", ft.Icons.BOLT),
            ], spacing=10),
            ft.Row([
                nutrient("নাইট্রোজেন · N", n, std["N"], ft.Icons.SPA, green),
                nutrient("ফসফরাস · P", p, std["P"], ft.Icons.SCIENCE, "#A06436"),
            ], spacing=10),
            ft.Row([nutrient("পটাশিয়াম · K", k, std["K"], ft.Icons.GRASS, "#7563A9")], spacing=10),
        ]

    def tool_tile(title, subtitle, icon, idx):
        return ft.Container(
            content=ft.Row([
                ft.Container(content=ft.Icon(icon, color=PRIMARY_ACCENT, size=22),
                             bgcolor="#E4F0E9", padding=10, border_radius=11),
                ft.Column([
                    ft.Text(title, weight=ft.FontWeight.BOLD, size=13, color=PRIMARY_DARK),
                    ft.Text(subtitle, size=10, color=TEXT_MUTED),
                ], spacing=2, expand=True),
                ft.Icon(ft.Icons.CHEVRON_RIGHT, color=TEXT_MUTED, size=16),
            ], spacing=8),
            padding=11, border_radius=14, bgcolor=CARD_BG,
            border=ft.Border.all(1, BORDER_COLOR), on_click=lambda _: switch_tab(idx),
        )

    def build_home_grid():
        return [
            ft.Container(
                content=ft.Column([
                    ft.Text("মাটির বর্তমান অবস্থা", size=21, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                    ft.Text(source_label(), size=12, color=TEXT_MUTED),
                    ft.Row([ft.Icon(ft.Icons.ECO, color=PRIMARY_ACCENT, size=18),
                            ft.Text((crop_dropdown.value or default_crop), size=12, expand=True),
                            ft.TextButton("ফসল বদলান", on_click=lambda _: switch_tab(2))], spacing=6),
                    ft.Row([ft.Text("Auto sensor sync", size=12, expand=True), auto_switch]),
                ], spacing=4),
                padding=14, bgcolor="#FFFFFF", border_radius=17, border=ft.Border.all(1,BORDER_COLOR),
            ),
            ft.Text("৭টি সেন্সর রিডিং", size=16, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
            *reading_cards(),
            ft.Text("কৃষি সহায়িকা", size=17, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
            tool_tile("সেন্সর ট্র্যাকার", "৭টি রিডিং ও ক্লাউড সিঙ্ক", ft.Icons.SHOW_CHART, 1),
            tool_tile("ডিজিটাল প্রেসক্রিপশন", "ফসল ও জমির ভিত্তিতে হিসাব", ft.Icons.MEDICAL_SERVICES, 2),
            tool_tile("সেচ নির্দেশিকা", "আর্দ্রতার ঘাটতি", ft.Icons.WATER_DROP, 3),
            tool_tile("জমির মাপ", "শতাংশ, কাঠা ও বিঘা", ft.Icons.SQUARE_FOOT, 4),
            tool_tile("GPS হিটম্যাপ", "জমির বিভিন্ন জোন", ft.Icons.MAP, 5),
            tool_tile("ফলন ও রিপোর্ট", "আনুমানিক ফলন ও CSV", ft.Icons.ANALYTICS, 6),
            tool_tile("ফসলের আদর্শ মান", f"{len(CROP_STANDARDS)}টি ফসলের ডাটাবেজ", ft.Icons.VERIFIED_USER, 7),
            tool_tile("ম্যানুয়াল ডেটা", "নিজে রিডিং লিখুন", ft.Icons.EDIT_NOTE, 8),
        ]

    # ================= Sensor tracker (read-only) =================
    def build_tracker_view():
        return [
            ft.Container(
                content=ft.Column([
                    ft.Text("সেন্সর ট্র্যাকার", size=22, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                    ft.Text(source_label(), size=12, color=TEXT_MUTED),
                    connection_dropdown,
                    *connection_fields(),
                    connection_message,
                    ft.Row([
                        ft.Text("Auto sensor sync", size=12, color=PRIMARY_DARK, expand=True),
                        tracker_auto_switch,
                    ], spacing=8),
                    ft.Button(
                        "সেন্সর ডেটা রিফ্রেশ করুন",
                        icon=ft.Icons.CLOUD_SYNC,
                        on_click=sync_cloud,
                        bgcolor=PRIMARY_ACCENT, color="white", height=44,
                    ),
                ], spacing=7, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                padding=14, bgcolor=CARD_BG, border_radius=17,
                border=ft.Border.all(1, BORDER_COLOR),
            ),
            ft.Text("৭টি সেন্সর রিডিং", size=16, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
            *reading_cards(),
        ]

    # Manual data entry is independently accessible from More, not in Tracker or Rx.
    def build_manual_input_view():
        def save_manual_readings(_):
            select_manual()
            if not validate_manual():
                return
            check_soil_alarm(speak=True, force_speak=True)
            switch_tab(1)

        return [
            ft.Container(
                content=ft.Column([
                    ft.Text("ম্যানুয়াল ডেটা ইনপুট", size=20, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                    ft.Text("মান বদলালে Auto sync বন্ধ থাকবে। নমুনা থেকে শুরু করলে সব মান বাস্তব রিডিং দিয়ে পূরণ করুন।", size=11, color=TEXT_MUTED),
                    ft.Row([m_in, t_in], spacing=8),
                    ft.Row([ph_in, ec_in], spacing=8),
                    ft.Row([n_in, p_in, k_in], spacing=6),
                    ft.Button("ডেটা আপডেট ও ট্র্যাকার দেখুন", on_click=save_manual_readings,
                              bgcolor=EMERALD_BTN, color="white", height=44),
                ], spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                padding=14, bgcolor=CARD_BG, border_radius=16,
                border=ft.Border.all(1, BORDER_COLOR),
            ),
            ft.Container(content=ft.Column([
                ft.Text("পুরোনো প্রতি শতাংশ রূপান্তর (আনুমানিক)", size=13, weight=ft.FontWeight.W_600, color=PRIMARY_DARK),
                ft.Text("N: %s %s  ·  P: %s %s  ·  K: %s %s" % (
                    *nutrient_mgkg_to_farmer_unit(parse_num(n_in.value, 20)),
                    *nutrient_mgkg_to_farmer_unit(parse_num(p_in.value, 10)),
                    *nutrient_mgkg_to_farmer_unit(parse_num(k_in.value, 45))), size=11, color=TEXT_MUTED),
                ft.Text("মাটির ভর অনুমাননির্ভর; সার ডোজ নয়।", size=10, color=TEXT_MUTED),
            ], spacing=5), bgcolor="#E7F0EB", padding=12, border_radius=12),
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
        return [selector_box, ft.Text(source_label(), size=11, color=TEXT_MUTED), ft.Text("পুরোনো সূত্রভিত্তিক আনুমানিক হিসাব; মাঠে সার প্রয়োগের আগে মাটি পরীক্ষা ও কৃষি বিশেষজ্ঞের পরামর্শ নিন।", size=11, color="#965B15"), ft.Text(f"{crop} ({area} শতাংশ জমির জন্য সুপারিশ):", weight=ft.FontWeight.BOLD, size=12, color="#0F172A"), *cards]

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
                        ft.Text("মূল কোডের আনুমানিক সেচ হিসাব; বাস্তব মাটি ও ফসলের অবস্থা যাচাই করুন। " + source_label(), size=11, color=TEXT_MUTED),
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
                        ft.Text("GPS হিটম্যাপ জোন", size=16, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                        ft.Text("প্রথম ৩টি জোন পুরোনো নমুনা; আপনার GPS স্থানাঙ্ক লিখে বাস্তব রিডিং যোগ করুন।", size=11, color=TEXT_MUTED),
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

    async def export_csv_report(e):
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        area = max(0.1, parse_num(land_area.value, 10.0))
        shotok_yield_txt, _ = yield_str_to_shotok_text(CROP_STANDARDS[crop]["yield"])
        filename = f"matir_doctor_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        try:
            report = io.StringIO(newline="")
            writer = csv.writer(report)
            writer.writerow(["ফসল", "জমি (শতাংশ)", "pH", "আর্দ্রতা (%)", "EC (µS/cm)", "N", "P", "K", "গড় ফলন (প্রতি শতাংশ)", "তাপমাত্রা (°C)", "ডেটার উৎস"])
            writer.writerow([crop, area, parse_num(ph_in.value, 7.0), parse_num(m_in.value, 15.0), parse_num(ec_in.value, 320.0), parse_num(n_in.value, 20.0), parse_num(p_in.value, 10.0), parse_num(k_in.value, 45.0), shotok_yield_txt, t_in.value, source_mode["name"]])
            output = await file_picker.save_file(file_name=filename, src_bytes=report.getvalue().encode("utf-8-sig"))
            export_msg.value = "রিপোর্ট সংরক্ষণের জন্য পাঠানো হয়েছে।" if output or page.web else "সংরক্ষণ বাতিল।"
        except Exception:
            export_msg.value = "এক্সপোর্ট ব্যর্থ। ফাইল সংরক্ষণের অনুমতি পরীক্ষা করুন।"
        page.update()

    def build_yield_view():
        crop = crop_dropdown.value if crop_dropdown.value in CROP_STANDARDS else default_crop
        std = CROP_STANDARDS[crop]
        area = max(0.1, parse_num(land_area.value, 10.0))
        ton_per_ha = parse_num(std["yield"].split()[0], 0.0)
        est_kg = 0.0
        est_unit = ""
        if ton_per_ha > 0 and "টন/হেক্টর" in std["yield"]:
            est_kg = round(ton_per_ha * 1000 / HECTARE_TO_SHOTOK * area, 1)
            est_unit = "কেজি"
        elif ton_per_ha > 0 and "টি/হেক্টর" in std["yield"]:
            est_kg = round(ton_per_ha / HECTARE_TO_SHOTOK * area, 1)
            est_unit = "টি"
        shotok_yield_txt, _ = yield_str_to_shotok_text(std["yield"])
        return [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("📈 আনুমানিক ফলন ও রিপোর্ট", size=14, weight=ft.FontWeight.BOLD, color="#1D4ED8"),
                        ft.Text(f"ফসল: {crop} ({std['cat']})", size=12, weight=ft.FontWeight.BOLD, color="#0F172A"),
                        ft.Row([stat_card("গড় ফলন (শতাংশ)", shotok_yield_txt, "প্রতি শতাংশ", "তথ্যসূত্র", "#1D4ED8"), stat_card(f"{area} শতাংশে ফলন", f"{est_kg}" if est_kg > 0 else shotok_yield_txt, est_unit, "আনুমানিক", "#15803D")], spacing=6),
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
                content=ft.Text("মূল কোডের আনুমানিক প্রতি শতাংশ রূপান্তর (মাটির ভর অনুমাননির্ভর); সরাসরি সার ডোজ নয়।", size=10, color="#065F46"),
                bgcolor="#ECFDF5",
                padding=8,
                border_radius=8,
                border=ft.Border.all(1, "#A7F3D0"),
            ),
            ft.Row([stat_card("নাইট্রোজেন", n_val_txt, n_unit_txt, "আদর্শ মাত্রা", "#16A34A"), stat_card("ফসফরাস", p_val_txt, p_unit_txt, "আদর্শ মাত্রা", "#0284C7"), stat_card("পটাশিয়াম", k_val_txt, k_unit_txt, "আদর্শ মাত্রা", "#7C3AED")], spacing=6),
        ]

    # ================= Native fixed NavigationBar (v2.2) =================
    # Page.navigation_bar installs the bar in the root view's bottomNavigationBar,
    # not in a scrollable Page/Column. No legacy top tabs or custom footer remain.
    more_specs = [
        (4, "জমি মাপা", ft.Icons.SQUARE_FOOT),
        (5, "হিটম্যাপ", ft.Icons.MAP),
        (6, "ফলন ও রিপোর্ট", ft.Icons.ANALYTICS),
        (7, "আদর্শ মান", ft.Icons.VERIFIED_USER),
        (8, "ম্যানুয়াল ডেটা", ft.Icons.EDIT_NOTE),
    ]

    def active_nav_index():
        return current_tab_index if current_tab_index < 4 else 4

    def make_destination(label, icon, selected_icon=None):
        return ft.NavigationBarDestination(
            label=label,
            icon=ft.Icon(icon, size=23, color=TEXT_MUTED),
            selected_icon=ft.Icon(selected_icon or icon, size=24, color=PRIMARY_ACCENT),
        )

    def refresh_navigation():
        native_nav.selected_index = active_nav_index()

    def on_more_dismiss(_=None):
        refresh_navigation()
        page.update()

    more_sheet = None

    def choose_more(idx):
        if more_sheet is not None and more_sheet.open:
            # Close exactly this sheet even if an alert is also present.
            more_sheet.open = False
            more_sheet.update()
        switch_tab(idx)

    def show_more_menu():
        nonlocal more_sheet
        if more_sheet is not None and more_sheet.open:
            return
        items = [
            ft.ListTile(
                leading=ft.Icon(icon, color=PRIMARY_ACCENT, size=23),
                title=ft.Text(label, size=15, color=PRIMARY_DARK,
                              weight=ft.FontWeight.W_600),
                trailing=ft.Icon(
                    ft.Icons.CHECK_CIRCLE if idx == current_tab_index else ft.Icons.CHEVRON_RIGHT,
                    color=PRIMARY_ACCENT if idx == current_tab_index else TEXT_MUTED, size=19),
                bgcolor="#E7F2E9" if idx == current_tab_index else CARD_BG,
                on_click=lambda _, k=idx: choose_more(k),
            )
            for idx, label, icon in more_specs
        ]
        more_sheet = ft.BottomSheet(
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Text("অন্যান্য সুবিধা", size=19, weight=ft.FontWeight.BOLD, color=PRIMARY_DARK),
                        *items,
                    ],
                    tight=True,
                    spacing=3,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                padding=ft.Padding.only(left=14, right=14, top=10, bottom=18),
                bgcolor=CARD_BG,
            ),
            bgcolor=CARD_BG,
            show_drag_handle=True,
            draggable=True,
            dismissible=True,
            use_safe_area=True,
            on_dismiss=on_more_dismiss,
        )
        page.show_dialog(more_sheet)

    def on_native_nav_change(e):
        idx = int(e.control.selected_index)
        if idx == 4:
            refresh_navigation()
            page.update()
            show_more_menu()
        else:
            switch_tab(idx)

    native_nav = ft.NavigationBar(
        selected_index=0,
        label_behavior=ft.NavigationBarLabelBehavior.ALWAYS_SHOW,
        bgcolor=CARD_BG,
        indicator_color="#DCEFE1",
        elevation=8,
        border=ft.Border.only(top=ft.BorderSide(1, BORDER_COLOR)),
        destinations=[
            make_destination("হোম", ft.Icons.HOME_OUTLINED, ft.Icons.HOME),
            make_destination("ট্র্যাকার", ft.Icons.SHOW_CHART),
            make_destination("প্রেসক্রিপশন", ft.Icons.MEDICAL_SERVICES_OUTLINED, ft.Icons.MEDICAL_SERVICES),
            make_destination("সেচ", ft.Icons.WATER_DROP_OUTLINED, ft.Icons.WATER_DROP),
            make_destination("আরও", ft.Icons.MORE_HORIZ),
        ],
        on_change=on_native_nav_change,
    )

    def render_tab(idx: int):
        nonlocal current_tab_index
        current_tab_index = idx
        refresh_navigation()
        # Tracker and data entry are read/entry-only, not prescription screens.
        # The global voice alert and every other feature are retained.
        alarm_banner.visible = (
            idx not in (1, 8) and source_mode["name"] != "demo"
            and bool(alarm_status_txt.value)
        )
        builders = {
            0: build_home_grid,
            1: build_tracker_view,
            2: build_prescription_view,
            3: build_irrigation_view,
            4: build_land_measure_view,
            5: build_heatmap_view,
            6: build_yield_view,
            7: build_ideal_standards_view,
            8: build_manual_input_view,
        }
        tab_content_area.controls = builders.get(idx, build_home_grid)()
        page.update()

    def switch_tab(idx: int):
        if idx != 8 and source_mode["name"] == "manual" and not validate_manual():
            render_tab(8)
            return
        render_tab(idx)

    header = ft.Container(
        content=ft.Row(
            [
                ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Container(
                                    content=make_logo_image(size=48, radius=24, icon_size=30, icon_color="#FBBF24"),
                                    bgcolor="white",
                                    padding=2,
                                    border_radius=26,
                                ),
                                ft.Text("মাটির ডাক্তার · v3.0", size=18, weight=ft.FontWeight.BOLD, color="white", expand=True),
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
        padding=ft.Padding.only(left=16, right=16, top=16, bottom=14),
    )

    page.spacing = 0
    page.theme.navigation_bar_theme = ft.NavigationBarTheme(
        height=76,
        label_text_style={
            ft.ControlState.DEFAULT: ft.TextStyle(size=11, color=TEXT_MUTED),
            ft.ControlState.SELECTED: ft.TextStyle(size=11, color=PRIMARY_ACCENT, weight=ft.FontWeight.BOLD),
        },
    )
    page.navigation_bar = native_nav
    # Android edge-to-edge: keep the logo, title and sync button below
    # the actual system status bar/notch. Do not add a second bottom inset
    # because the native navigation bar already manages its own safe area.
    header_safe = ft.SafeArea(content=header)
    if hasattr(header_safe, "avoid_intrusions_bottom"):
        header_safe.avoid_intrusions_bottom = False
    elif hasattr(header_safe, "bottom"):
        header_safe.bottom = False
    page.add(
        header_safe,
        ft.Container(
            content=ft.Column([alarm_banner, animated_switcher], spacing=8, expand=True),
            padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            margin=ft.Margin.all(0),
            border_radius=0,
            bgcolor=BG_SURFACE,
            expand=True,
        ),
    )
    check_soil_alarm(speak=False)
    render_tab(0)
    asyncio.create_task(periodic_cloud())


if __name__ == "__main__":
    print("Matir Doctor v3.0 - Multi connection:", os.path.abspath(__file__))
    ft.run(main, assets_dir=os.path.join(APP_DIR, "assets"))
