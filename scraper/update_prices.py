#!/usr/bin/env python3
"""Aktualizuje pouze aktuální nabídky Veselého draka v data/products.json."""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.vesely-drak.cz"
DATA_FILE = Path("data/products.json")
SHOP_ID = "vesely-drak"

CATEGORY_URLS = (
    f"{BASE_URL}/produkty/boostery/",
    f"{BASE_URL}/produkty/booster-boxy/",
    f"{BASE_URL}/produkty/pokemon-elite-trainer-box/",
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; PokemonPriceTracker/1.0; "
        "+https://github.com/danololik/pokemon)"
    ),
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

# Hodnoty z pole „Edice“ na Veselém drakovi -> názvy v products.json.
EDITION_ALIASES = {
    "30th celebration": "30th Celebration",
    "me5 pitch black": "Mega Evolution—Pitch Black",
    "pitch black": "Mega Evolution—Pitch Black",
    "me4 chaos rising": "Mega Evolution—Chaos Rising",
    "chaos rising": "Mega Evolution—Chaos Rising",
    "me3 perfect order": "Mega Evolution—Perfect Order",
    "perfect order": "Mega Evolution—Perfect Order",
    "me25 ascended heroes": "Mega Evolution—Ascended Heroes",
    "ascended heroes": "Mega Evolution—Ascended Heroes",
    "me2 phantasmal flames": "Mega Evolution—Phantasmal Flames",
    "phantasmal flames": "Mega Evolution—Phantasmal Flames",
    "me1 mega evolution": "Mega Evolution",
    "mega evolution": "Mega Evolution",
    "sv105 black bolt and white flare": None,  # rozhodne název produktu
    "black bolt": "Scarlet & Violet—Black Bolt",
    "white flare": "Scarlet & Violet—White Flare",
    "sv10 destined rivals": "Scarlet & Violet—Destined Rivals",
    "destined rivals": "Scarlet & Violet—Destined Rivals",
    "sv9 journey together": "Scarlet & Violet—Journey Together",
    "journey together": "Scarlet & Violet—Journey Together",
    "sv85 prismatic evolution": "Scarlet & Violet—Prismatic Evolutions",
    "prismatic evolution": "Scarlet & Violet—Prismatic Evolutions",
    "prismatic evolutions": "Scarlet & Violet—Prismatic Evolutions",
    "sv8 surging sparks": "Scarlet & Violet—Surging Sparks",
    "surging sparks": "Scarlet & Violet—Surging Sparks",
    "sv7 stellar crown": "Scarlet & Violet—Stellar Crown",
    "stellar crown": "Scarlet & Violet—Stellar Crown",
    "sv65 shrouded fable": "Scarlet & Violet—Shrouded Fable",
    "shrouded fable": "Scarlet & Violet—Shrouded Fable",
    "sv6 twilight masquerade": "Scarlet & Violet—Twilight Masquerade",
    "twilight masquerade": "Scarlet & Violet—Twilight Masquerade",
    "sv5 temporal forces": "Scarlet & Violet—Temporal Forces",
    "temporal forces": "Scarlet & Violet—Temporal Forces",
    "sv45 paldean fates": "Scarlet & Violet—Paldean Fates",
    "paldean fates": "Scarlet & Violet—Paldean Fates",
    "sv4 paradox rift": "Scarlet & Violet—Paradox Rift",
    "paradox rift": "Scarlet & Violet—Paradox Rift",
    "sv35 pokemon 151": "Scarlet & Violet—151",
    "pokemon 151": "Scarlet & Violet—151",
    "scarlet violet 151": "Scarlet & Violet—151",
    "sv3 obsidian flames": "Scarlet & Violet—Obsidian Flames",
    "obsidian flames": "Scarlet & Violet—Obsidian Flames",
    "sv2 paldea evolved": "Scarlet & Violet—Paldea Evolved",
    "paldea evolved": "Scarlet & Violet—Paldea Evolved",
    "sv1 scarlet violet": "Scarlet & Violet",
    "scarlet violet": "Scarlet & Violet",
    "ss125 crown zenith": "Crown Zenith",
    "crown zenith": "Crown Zenith",
    "ss12 silver tempest": "Silver Tempest",
    "silver tempest": "Silver Tempest",
    "ss11 lost origin": "Lost Origin",
    "lost origin": "Lost Origin",
    "ss105 pokemon go": "Pokémon GO",
    "pokemon go": "Pokémon GO",
    "ss10 astral radiance": "Astral Radiance",
    "astral radiance": "Astral Radiance",
    "ss9 brilliant stars": "Brilliant Stars",
    "brilliant stars": "Brilliant Stars",
    "ss8 fusion strike": "Fusion Strike",
    "fusion strike": "Fusion Strike",
    "celebrations": "Celebrations",
    "ss7 evolving skies": "Evolving Skies",
    "evolving skies": "Evolving Skies",
    "ss6 chilling reign": "Chilling Reign",
    "chilling reign": "Chilling Reign",
    "ss5 battle styles": "Battle Styles",
    "battle styles": "Battle Styles",
    "shining fates": "Shining Fates",
    "ss4 vivid voltage": "Vivid Voltage",
    "vivid voltage": "Vivid Voltage",
    "champions path": "Champion's Path",
    "ss3 darkness ablaze": "Darkness Ablaze",
    "darkness ablaze": "Darkness Ablaze",
    "ss2 rebel clash": "Rebel Clash",
    "rebel clash": "Rebel Clash",
    "ss1 sword and shield": "Sword & Shield",
    "sword shield": "Sword & Shield",
}

EXCLUDED_WORDS = (
    "blister", "checklane", "check lane", "3-pack", "3 pack", "2-pack", "2 pack",
    "mini album", "collector chest", "collection", "premium", "ultra premium",
    "enhanced", "japonsky", "japonské", "korejsky", "korejské", "čínsky", "čínské",
    "japanese", "korean", "chinese",
)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def get(session: requests.Session, url: str) -> requests.Response:
    response = session.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    time.sleep(0.35)
    return response


def discover_product_urls(session: requests.Session) -> set[str]:
    urls: set[str] = set()
    for category_url in CATEGORY_URLS:
        for page in range(1, 20):
            url = category_url if page == 1 else f"{category_url}?page={page}"
            soup = BeautifulSoup(get(session, url).text, "html.parser")
            page_urls = {
                urljoin(BASE_URL, a["href"].split("#")[0])
                for a in soup.select('a[href*="/produkty/"]')
                if re.search(r"/produkty/[^/]+/\d+-[^/]+/?$", a.get("href", ""))
            }
            new_urls = page_urls - urls
            urls.update(page_urls)
            if page > 1 and not new_urls:
                break
    return urls


def text_after_label(text: str, label: str) -> str | None:
    match = re.search(
        rf"{re.escape(label)}\s*:\s*(.+?)(?=\s+(?:Dostupnost|Cena s DPH|Edice|"
        rf"Typ hráče|Jazyk|Druh produktu|Výrobce|Záruční lhůta)\s*:|$)",
        text,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else None


def parse_price(text: str) -> int | None:
    match = re.search(r"Cena s DPH\s*:\s*([\d\s\u00a0]+)\s*Kč", text, re.I)
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(1))
    return int(digits) if digits else None


def map_edition(edition_raw: str | None, title: str) -> str | None:
    title_n = normalize(title)
    edition_n = normalize(edition_raw or "")

    if "black bolt" in title_n:
        return "Scarlet & Violet—Black Bolt"
    if "white flare" in title_n:
        return "Scarlet & Violet—White Flare"

    # Nejprve přesná hodnota z parametru Edice.
    if edition_n in EDITION_ALIASES:
        return EDITION_ALIASES[edition_n]

    # Potom hledání nejdelšího aliasu v názvu produktu.
    for alias in sorted(EDITION_ALIASES, key=len, reverse=True):
        mapped = EDITION_ALIASES[alias]
        if mapped and alias in title_n:
            return mapped
    return None


def map_product_type(raw_type: str | None, title: str) -> str | None:
    combined = normalize(f"{raw_type or ''} {title}")
    title_n = normalize(title)

    if any(normalize(word) in title_n for word in EXCLUDED_WORDS):
        return None
    if "elite trainer box" in combined:
        return "etb"
    if "booster bundle" in combined:
        return "bundle"
    if "booster box" in combined:
        return "box"
    if re.search(r"\bbooster\b", combined):
        return "booster"
    return None


def parse_product(session: requests.Session, url: str) -> dict[str, Any] | None:
    soup = BeautifulSoup(get(session, url).text, "html.parser")
    title_el = soup.select_one("h1")
    if not title_el:
        return None

    title = title_el.get_text(" ", strip=True)
    page_text = soup.get_text(" ", strip=True)
    language = text_after_label(page_text, "Jazyk")

    # U produktů bez vyplněného jazyka povolíme pouze názvy bez označení cizího jazyka.
    if language and "anglictina" not in normalize(language):
        return None
    if any(word in normalize(title) for word in ("japonsky", "korejsky", "cinsky")):
        return None

    raw_type = text_after_label(page_text, "Druh produktu")
    product_type = map_product_type(raw_type, title)
    if not product_type:
        return None

    edition_raw = text_after_label(page_text, "Edice")
    edition = map_edition(edition_raw, title)
    if not edition:
        return None

    price = parse_price(page_text)
    if price is None or price <= 0:
        return None

    availability = text_after_label(page_text, "Dostupnost") or ""
    availability_n = normalize(availability + " " + page_text[:1500])
    in_stock = (
        "skladem" in availability_n
        or "predobjednavka" in availability_n
        or "lze objednat" in availability_n
    ) and "docasne nedostupne" not in availability_n and "neni momentalne dostupny" not in availability_n

    return {
        "edition": edition,
        "type": product_type,
        "price": price,
        "status": "in_stock" if in_stock else "out_of_stock",
        "url": url,
        "title": title,
        "source_name": "Veselý drak",
    }


def choose_better(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    if old is None:
        return new
    # Preferuj skladovou nabídku; jinak levnější standardní produkt.
    if old["status"] != new["status"]:
        return new if new["status"] == "in_stock" else old
    return new if new["price"] < old["price"] else old


def main() -> None:
    if not DATA_FILE.exists():
        raise SystemExit(f"Chybí {DATA_FILE}")

    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    known_editions = {edition["name"] for edition in data["editions"]}
    found: dict[tuple[str, str], dict[str, Any]] = {}

    with requests.Session() as session:
        urls = sorted(discover_product_urls(session))
        print(f"Nalezeno {len(urls)} produktových URL.")

        for index, url in enumerate(urls, start=1):
            try:
                product = parse_product(session, url)
                if not product or product["edition"] not in known_editions:
                    continue
                key = (product["edition"], product["type"])
                found[key] = choose_better(found.get(key), product)
                print(f"[{index}/{len(urls)}] {product['edition']} / {product['type']} / {product['price']} Kč")
            except requests.RequestException as exc:
                print(f"VAROVÁNÍ: {url}: {exc}")

    checked_at = datetime.now().astimezone().strftime("%-d. %-m. %Y %H:%M")
    for edition in data["editions"]:
        # Veselého draka vždy přepiš aktuálním výsledkem; ostatních obchodů se nedotýkej.
        current: dict[str, Any] = {}
        for product_type in ("booster", "bundle", "box", "etb"):
            product = found.get((edition["name"], product_type))
            if product:
                product.pop("edition", None)
                product.pop("type", None)
                product["last_checked"] = checked_at
                current[product_type] = product
        edition.setdefault("offers", {})[SHOP_ID] = current

    data["updated_at"] = checked_at
    DATA_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Hotovo. Aktualizováno {len(found)} kombinací edice/produkt.")


if __name__ == "__main__":
    main()
