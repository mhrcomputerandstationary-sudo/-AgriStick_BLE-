"""ThingSpeak reader; never converts absent values to demo readings."""
import json
import math
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import urlopen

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
