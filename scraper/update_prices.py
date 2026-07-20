#!/usr/bin/env python3
from __future__ import annotations

import concurrent.futures
import gzip
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from shops import SHOPS

DATA_FILE = Path("data/products.json")
TIMEOUT = 15
MAX_SITEMAPS = 25
MAX_PRODUCTS = 250
WORKERS = 8

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131 Safari/537.36"
    ),
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

ALIASES = {
    "30th celebration": "30th Celebration",
    "pitch black": "Mega Evolution—Pitch Black",
    "chaos rising": "Mega Evolution—Chaos Rising",
    "perfect order": "Mega Evolution—Perfect Order",
    "ascended heroes": "Mega Evolution—Ascended Heroes",
    "phantasmal flames": "Mega Evolution—Phantasmal Flames",
    "mega evolution": "Mega Evolution",
    "black bolt": "Scarlet & Violet—Black Bolt",
    "white flare": "Scarlet & Violet—White Flare",
    "destined rivals": "Scarlet & Violet—Destined Rivals",
    "journey together": "Scarlet & Violet—Journey Together",
    "prismatic evolutions": "Scarlet & Violet—Prismatic Evolutions",
    "prismatic evolution": "Scarlet & Violet—Prismatic Evolutions",
    "surging sparks": "Scarlet & Violet—Surging Sparks",
    "stellar crown": "Scarlet & Violet—Stellar Crown",
    "shrouded fable": "Scarlet & Violet—Shrouded Fable",
    "twilight masquerade": "Scarlet & Violet—Twilight Masquerade",
    "temporal forces": "Scarlet & Violet—Temporal Forces",
    "paldean fates": "Scarlet & Violet—Paldean Fates",
    "paradox rift": "Scarlet & Violet—Paradox Rift",
    "pokemon 151": "Scarlet & Violet—151",
    "scarlet violet 151": "Scarlet & Violet—151",
    "obsidian flames": "Scarlet & Violet—Obsidian Flames",
    "paldea evolved": "Scarlet & Violet—Paldea Evolved",
    "scarlet violet": "Scarlet & Violet",
    "crown zenith": "Crown Zenith",
    "silver tempest": "Silver Tempest",
    "lost origin": "Lost Origin",
    "pokemon go": "Pokémon GO",
    "astral radiance": "Astral Radiance",
    "brilliant stars": "Brilliant Stars",
    "fusion strike": "Fusion Strike",
    "celebrations": "Celebrations",
    "evolving skies": "Evolving Skies",
    "chilling reign": "Chilling Reign",
    "battle styles": "Battle Styles",
    "shining fates": "Shining Fates",
    "vivid voltage": "Vivid Voltage",
    "champions path": "Champion's Path",
    "darkness ablaze": "Darkness Ablaze",
    "rebel clash": "Rebel Clash",
    "sword shield": "Sword & Shield",
}

EXCLUDES = (
    "blister", "collection", "premium collection", "ultra premium",
    "tin", "case", "display case", "bundle display", "enhanced",
    "album", "sleeve", "obal", "deck",
    "japanese", "japonsk", "korean", "korejsk", "chinese", "cinsk",
)

def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()

def fetch(session: requests.Session, url: str) -> requests.Response:
    response = session.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response

def sitemap_urls(base: str) -> list[str]:
    return [
        urljoin(base, "/sitemap.xml"),
        urljoin(base, "/sitemap_index.xml"),
        urljoin(base, "/sitemap-index.xml"),
        urljoin(base, "/product-sitemap.xml"),
        urljoin(base, "/sitemap_products_1.xml"),
    ]

def parse_sitemap(content: bytes, url: str) -> list[str]:
    if url.endswith(".gz"):
        try:
            content = gzip.decompress(content)
        except OSError:
            pass
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []
    return [x.text.strip() for x in root.iter() if x.tag.endswith("loc") and x.text]

def looks_relevant(url: str) -> bool:
    n = norm(url)
    return (
        any(alias in n for alias in ALIASES)
        and any(x in n for x in ("booster", "bundle", "elite trainer", "etb", "display"))
        and not any(norm(x) in n for x in EXCLUDES)
    )

def discover(base: str) -> set[str]:
    queue = sitemap_urls(base)
    seen: set[str] = set()
    products: set[str] = set()

    with requests.Session() as session:
        while queue and len(seen) < MAX_SITEMAPS:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                links = parse_sitemap(fetch(session, url).content, url)
            except requests.RequestException:
                continue

            for link in links:
                if "sitemap" in link.lower() or link.endswith((".xml", ".xml.gz")):
                    if len(queue) + len(seen) < MAX_SITEMAPS:
                        queue.append(link)
                elif looks_relevant(link):
                    products.add(link)
                    if len(products) >= MAX_PRODUCTS:
                        return products
    return products

def flatten_jsonld(value: Any):
    if isinstance(value, list):
        for item in value:
            yield from flatten_jsonld(item)
    elif isinstance(value, dict):
        if "@graph" in value:
            yield from flatten_jsonld(value["@graph"])
        yield value

def product_jsonld(soup: BeautifulSoup) -> dict[str, Any] | None:
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            raw = json.loads(script.get_text(strip=True))
        except Exception:
            continue
        for item in flatten_jsonld(raw):
            item_type = item.get("@type")
            types = item_type if isinstance(item_type, list) else [item_type]
            if "Product" in types:
                return item
    return None

def number(value: Any) -> int | None:
    if value is None:
        return None
    match = re.search(r"\d[\d\s.,]*", str(value))
    if not match:
        return None
    text = match.group(0).replace("\xa0", "").replace(" ", "").replace(",", ".")
    text = re.sub(r"[^\d.]", "", text)
    try:
        result = round(float(text))
        return result if 20 <= result <= 200000 else None
    except ValueError:
        return None

def fallback_price(soup: BeautifulSoup, text: str) -> int | None:
    selectors = (
        '[itemprop="price"]', 'meta[property="product:price:amount"]',
        ".price-final", ".product-price", ".price", "[data-price]",
    )
    for selector in selectors:
        for el in soup.select(selector):
            value = el.get("content") or el.get("data-price") or el.get_text(" ", strip=True)
            result = number(value)
            if result:
                return result
    for match in re.finditer(r"([\d\s]{2,})\s*Kč", text, re.I):
        result = number(match.group(1))
        if result:
            return result
    return None

def edition_for(title: str) -> str | None:
    n = norm(title)
    for alias in sorted(ALIASES, key=len, reverse=True):
        if alias in n:
            return ALIASES[alias]
    return None

def type_for(title: str) -> str | None:
    n = f" {norm(title)} "
    if any(norm(x) in n for x in EXCLUDES):
        return None
    if "elite trainer box" in n or re.search(r"\betb\b", n):
        return "etb"
    if "booster bundle" in n:
        return "bundle"
    if "booster box" in n or "booster display" in n:
        return "box"
    if "booster pack" in n or re.search(r"\bbooster\b", n):
        return "booster"
    return None

def status_for(availability: str, page_text: str) -> str:
    n = norm(f"{availability} {page_text[:2500]}")
    if any(x in n for x in (
        "out of stock", "outofstock", "vyprodano", "neni skladem",
        "nedostupne", "momentálně nedostup", "momentalne nedostup",
    )):
        return "out_of_stock"
    if any(x in n for x in (
        "in stock", "instock", "skladem", "lze objednat",
        "predobjednav", "preorder",
    )):
        return "in_stock"
    return "out_of_stock"

def parse_product(url: str, shop_name: str) -> dict[str, Any] | None:
    with requests.Session() as session:
        try:
            response = fetch(session, url)
        except requests.RequestException:
            return None

    soup = BeautifulSoup(response.text, "html.parser")
    text = soup.get_text(" ", strip=True)
    title_el = soup.select_one("h1")
    title = title_el.get_text(" ", strip=True) if title_el else ""
    price = None
    availability = ""
    canonical = response.url

    product = product_jsonld(soup)
    if product:
        title = product.get("name") or title
        offers = product.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        if isinstance(offers, dict):
            price = number(offers.get("price") or offers.get("lowPrice"))
            availability = str(offers.get("availability") or "")
            canonical = offers.get("url") or product.get("url") or canonical

    edition = edition_for(title)
    product_type = type_for(title)
    price = price or fallback_price(soup, text)

    if not title or not edition or not product_type or not price:
        return None

    return {
        "edition": edition,
        "type": product_type,
        "price": price,
        "status": status_for(availability, text),
        "url": canonical,
        "title": title,
        "source_name": shop_name,
    }

def choose(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    if old is None:
        return new
    if old["status"] != new["status"]:
        return new if new["status"] == "in_stock" else old
    return new if new["price"] < old["price"] else old

def main() -> None:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    editions = {item["name"]: item for item in data["editions"]}
    shop_ids = {item["id"] for item in data["shops"]}
    checked = datetime.now().astimezone().strftime("%d. %m. %Y %H:%M")

    successful = 0
    total = 0

    for shop_id, shop_name, base in SHOPS:
        if shop_id not in shop_ids:
            continue

        print(f"\n=== {shop_name} ===", flush=True)
        candidates = discover(base)
        print(f"Kandidátní stránky: {len(candidates)}", flush=True)

        if not candidates:
            print("Obchod nebylo možné načíst; stará data zůstávají.", flush=True)
            continue

        found: dict[tuple[str, str], dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as executor:
            futures = [
                executor.submit(parse_product, url, shop_name)
                for url in candidates
            ]
            for future in concurrent.futures.as_completed(futures):
                product = future.result()
                if not product:
                    continue
                key = (product["edition"], product["type"])
                found[key] = choose(found.get(key), product)

        print(f"Použitelné nabídky: {len(found)}", flush=True)
        successful += 1

        for edition in editions.values():
            edition.setdefault("offers", {})[shop_id] = {}

        for (edition_name, product_type), offer in found.items():
            if edition_name not in editions:
                continue
            clean = dict(offer)
            clean.pop("edition", None)
            clean.pop("type", None)
            clean["last_checked"] = checked
            editions[edition_name]["offers"][shop_id][product_type] = clean
            total += 1

    if successful == 0:
        raise SystemExit("Ani jeden obchod nebylo možné zkontrolovat.")

    data["updated_at"] = f"{checked} – zkontrolováno {successful}/{len(SHOPS)} obchodů"
    DATA_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nHotovo: {total} aktuálních nabídek.", flush=True)

if __name__ == "__main__":
    main()
