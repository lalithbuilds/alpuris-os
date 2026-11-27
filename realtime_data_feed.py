"""
Real-Time Metropolis Data Harvester
Ingests authentic live real-world data from public web endpoints:
1. Live Bangalore Weather & Wind from Open-Meteo (12.9716, 77.5946)
2. Live Currency & Macro Data (USD/INR, exchange rates)
3. Live Hacker News Global Tech News (Firebase API)
4. Live Indian & Karnataka News Headlines (Google News India RSS)
"""

import os
import time
import json
import threading
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, List, Any, Optional

class RealtimeMetropolisDataHarvester:
    def __init__(self, cache_ttl_sec: int = 90):
        self.cache_ttl_sec = cache_ttl_sec
        self.last_harvest_time = 0.0
        self.lock = threading.Lock()
        self.offline = os.environ.get("ALPURIS_OFFLINE", "").lower() in {"1", "true", "yes"}
        self._is_refreshing = False
        self._refresh_lock = threading.Lock()
        self.cached_intel: Dict[str, Any] = {
            "timestamp": None,
            "status": "offline" if self.offline else "waiting",
            "weather": {
                "temperature_c": 28.5,
                "windspeed_kmh": 12.0,
                "is_day": 1,
                "condition": "Pleasant Sunshine",
                "source": "Simulation default"
            },
            "finance": {
                "usd_inr": 86.85,
                "source": "Simulation default"
            },
            "global_tech_news": [],
            "india_civic_news": [],
        }

    def refresh_if_stale(self):
        now = time.time()
        if self.offline or now - self.last_harvest_time < self.cache_ttl_sec:
            return

        updates = {}
        # Weather fetch
        try:
            w_url = "https://api.open-meteo.com/v1/forecast?latitude=12.9716&longitude=77.5946&current_weather=true"
            req = urllib.request.Request(w_url, headers={"User-Agent": "MetropolisOS/1.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = json.loads(resp.read().decode())
                cw = data.get("current_weather", {})
                if cw:
                    temp = cw.get("temperature", 26.0)
                    wcode = cw.get("weathercode", 0)
                    cond = "Clear Skies" if wcode <= 1 else "Partly Cloudy" if wcode <= 3 else "Rain Drizzle" if wcode <= 65 else "Overcast"
                    updates["weather"] = {
                        "temperature_c": temp,
                        "windspeed_kmh": cw.get("windspeed", 10.0),
                        "is_day": cw.get("is_day", 1),
                        "condition": cond,
                        "source": "Open-Meteo Live API (12.97°N, 77.59°E)"
                    }
        except Exception:
            pass

        # USD/INR Forex fetch
        try:
            fx_url = "https://open.er-api.com/v6/latest/USD"
            req = urllib.request.Request(fx_url, headers={"User-Agent": "MetropolisOS/1.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                fdata = json.loads(resp.read().decode())
                rate = fdata.get("rates", {}).get("INR")
                if rate:
                    updates["finance"] = {"usd_inr": round(rate, 2), "source": "ExchangeRate API"}
        except Exception:
            pass

        # Hacker News tech stories
        try:
            hn_url = "https://hacker-news.firebaseio.com/v0/topstories.json"
            req = urllib.request.Request(hn_url, headers={"User-Agent": "MetropolisOS/1.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                top_ids = json.loads(resp.read().decode())[:4]

            hn_items = []
            for tid in top_ids:
                try:
                    item_url = f"https://hacker-news.firebaseio.com/v0/item/{tid}.json"
                    ireq = urllib.request.Request(item_url, headers={"User-Agent": "MetropolisOS/1.0"})
                    with urllib.request.urlopen(ireq, timeout=2.0) as iresp:
                        item_data = json.loads(iresp.read().decode())
                        if item_data and "title" in item_data:
                            hn_items.append({
                                "title": item_data.get("title"),
                                "url": item_data.get("url", f"https://news.ycombinator.com/item?id={tid}")
                            })
                except Exception:
                    continue
            if hn_items:
                updates["global_tech_news"] = hn_items
        except Exception:
            pass

        # India / Bangalore breaking news via Google News RSS
        try:
            rss_url = "https://news.google.com/rss/headlines/section/topic/NATION.IN?hl=en-IN&gl=IN&ceid=IN:en"
            req = urllib.request.Request(rss_url, headers={"User-Agent": "MetropolisOS/1.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                tree = ET.fromstring(resp.read())
                items = tree.findall("./channel/item")[:4]
                parsed_news = []
                for it in items:
                    t = it.find("title")
                    src = it.find("source")
                    if t is not None and t.text:
                        clean_t = t.text.split(" - ")[0]
                        parsed_news.append({
                            "title": clean_t,
                            "source": src.text if (src is not None and src.text) else "National Desk"
                        })
                if parsed_news:
                    updates["india_civic_news"] = parsed_news
        except Exception:
            pass

        with self.lock:
            self.last_harvest_time = time.time()
            if updates:
                self.cached_intel.update(updates, timestamp=self.last_harvest_time)
            self.cached_intel["status"] = "live" if len(updates) == 4 else "partial" if updates else "unavailable"

    def _safe_refresh(self):
        try:
            self.refresh_if_stale()
        finally:
            with self._refresh_lock:
                self._is_refreshing = False

    def get_intel(self) -> Dict[str, Any]:
        now = time.time()
        if not self.offline and now - self.last_harvest_time > self.cache_ttl_sec:
            with self._refresh_lock:
                if not self._is_refreshing:
                    self._is_refreshing = True
                    threading.Thread(target=self._safe_refresh, daemon=True).start()
        with self.lock:
            return dict(self.cached_intel)

HARVESTER = RealtimeMetropolisDataHarvester()
