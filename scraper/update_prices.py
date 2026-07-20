#!/usr/bin/env python3
from __future__ import annotations

import concurrent.futures
import gzip
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

from shops import SHOPS

DATA_FILE = Path("data/products.json")
TIMEOUT = 18
WORKERS = 10
MAX_SITEMAPS = 80
MAX_SEARCH_PAGES = 30
MAX_CATEGORY_PAGES = 80
MAX_URLS_PER_SHOP = 5000

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

ALIASES = {
    "30th celebration": "30th Celebration",
    "30th anniversary": "30th Celebration",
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
    "scarlet violet base": "Scarlet & Violet",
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

SEARCH_QUERIES = tuple(dict.fromkeys(ALIASES.keys()))

SEARCH_PATHS = (
    "/search/?q={q}",
    "/search?q={q}",
    "/vyhledavani/?string={q}",
    "/vyhledavani/?q={q}",
    "/vyhledavani?search={q}",
    "/hledat/?q={q}",
    "/hledat?search={q}",
    "/?s={q}&post_type=product",
)

CATEGORY_HINTS = (
    "pokemon", "pokémon", "pokemon-karty", "pokemon-tcg",
    "boostery", "booster-box", "elite-trainer", "pokemon-karetní",
)

PRODUCT_URL_HINTS = (
    "/produkt", "/produkty/", "/product/", "/products/",
    "/zbozi/", "/detail/", "/pokemon-",
)

EXCLUDES = (
    "blister", "checklane", "check lane", "collection",
    "premium collection", "ultra premium", "tin", "mini tin",
    "case", "display case", "bundle display", "enhanced",
    "album", "sleeve", "obal", "deck", "theme deck",
    "japanese", "japonsk", "korean", "korejsk", "chinese", "cinsk",
)

def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()

def same_host(url: str, base: str) -> bool:
    return urlparse(url).netloc.lower().removeprefix("www.") == urlparse(base).netloc.lower().removeprefix("www.")

def clean_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", parsed.query, ""))

def fetch(session: requests.Session, url: str) -> requests.Response:
    response = session.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    response.raise_for_status()
    return response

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
    return [node.text.strip() for node in root.iter() if node.tag.endswith("loc") and node.text]

def sitemap_seeds(base: str) -> list[str]:
    return [
        urljoin(base, "/sitemap.xml"),
        urljoin(base, "/sitemap_index.xml"),
        urljoin(base, "/sitemap-index.xml"),
        urljoin(base, "/product-sitemap.xml"),
        urljoin(base, "/product-sitemap1.xml"),
        urljoin(base, "/sitemap_products_1.xml"),
        urljoin(base, "/sitemap_products_1.xml?from=1&to=999999999"),
    ]

def likely_product_url(url: str, sitemap_url: str = "") -> bool:
    n = norm(url)
    sm = norm(sitemap_url)
    if any(x in sm for x in ("product sitemap", "products sitemap", "produkty sitemap")):
        return True
    if any(hint in url.lower() for hint in PRODUCT_URL_HINTS):
        return True
    return (
        ("pokemon" in n or "pokémon" in n)
        and any(x in n for x in ("booster", "bundle", "elite trainer", " etb ", "display"))
    )

def discover_sitemaps(session: requests.Session, base: str) -> set[str]:
    queue = deque(sitemap_seeds(base))
    seen: set[str] = set()
    found: set[str] = set()

    while queue and len(seen) < MAX_SITEMAPS and len(found) < MAX_URLS_PER_SHOP:
        sm_url = queue.popleft()
        if sm_url in seen:
            continue
        seen.add(sm_url)
        try:
            links = parse_sitemap(fetch(session, sm_url).content, sm_url)
        except requests.RequestException:
            continue

        for link in links:
            if link.endswith((".xml", ".xml.gz")) or "sitemap" in link.lower():
                if link not in seen:
                    queue.append(link)
            elif same_host(link, base) and likely_product_url(link, sm_url):
                found.add(clean_url(link))
                if len(found) >= MAX_URLS_PER_SHOP:
                    break
    return found

def page_links(soup: BeautifulSoup, current_url: str, base: str) -> set[str]:
    result = set()
    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = clean_url(urljoin(current_url, href))
        if same_host(url, base):
            result.add(url)
    return result

def product_links_from_page(soup: BeautifulSoup, current_url: str, base: str) -> set[str]:
    result = set()
    selectors = (
        '[itemtype*="Product"] a[href]',
        ".product a[href]",
        ".products a[href]",
        ".product-item a[href]",
        ".product-card a[href]",
        ".p-item a[href]",
        "[data-product-id] a[href]",
        "a[href]",
    )
    for selector in selectors:
        for a in soup.select(selector):
            url = clean_url(urljoin(current_url, a.get("href", "")))
            if not same_host(url, base):
                continue
            n = norm(url + " " + a.get_text(" ", strip=True))
            if (
                any(hint in url.lower() for hint in PRODUCT_URL_HINTS)
                or (
                    ("pokemon" in n or any(alias in n for alias in ALIASES))
                    and any(x in n for x in ("booster", "bundle", "elite trainer", " etb ", "display"))
                )
            ):
                result.add(url)
        if result and selector != "a[href]":
            break
    return result

def pagination_links(soup: BeautifulSoup, current_url: str, base: str) -> set[str]:
    result = set()
    for a in soup.select(
        'a[rel="next"], .pagination a[href], .paging a[href], '
        '.pager a[href], a.next[href], a[aria-label*="Další"], '
        'a[aria-label*="Next"]'
    ):
        url = clean_url(urljoin(current_url, a.get("href", "")))
        if same_host(url, base):
            result.add(url)
    return result

def add_page_parameter(url: str, page: int) -> list[str]:
    parsed = urlparse(url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    variants = []
    for key in ("page", "p", "pg", "strana"):
        new_params = dict(params)
        new_params[key] = str(page)
        variants.append(urlunparse(parsed._replace(query=urlencode(new_params))))
    return variants

def discover_search(session: requests.Session, base: str) -> set[str]:
    found: set[str] = set()

    for query in SEARCH_QUERIES:
        successful_template = None

        for template in SEARCH_PATHS:
            start_url = urljoin(base, template.format(q=quote_plus(query)))
            try:
                response = fetch(session, start_url)
            except requests.RequestException:
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            products = product_links_from_page(soup, response.url, base)
            if products:
                successful_template = response.url
                found.update(products)

                visited_pages = {clean_url(response.url)}
                queue = deque(pagination_links(soup, response.url, base))

                # Pokud web nemá normální next odkazy, zkusíme číslované stránky.
                if not queue:
                    for page in range(2, MAX_SEARCH_PAGES + 1):
                        queue.extend(add_page_parameter(response.url, page))

                pages_read = 1
                empty_pages = 0

                while queue and pages_read < MAX_SEARCH_PAGES and len(found) < MAX_URLS_PER_SHOP:
                    page_url = clean_url(queue.popleft())
                    if page_url in visited_pages:
                        continue
                    visited_pages.add(page_url)

                    try:
                        page_response = fetch(session, page_url)
                    except requests.RequestException:
                        continue

                    page_soup = BeautifulSoup(page_response.text, "html.parser")
                    page_products = product_links_from_page(page_soup, page_response.url, base)

                    if not page_products:
                        empty_pages += 1
                        if empty_pages >= 4:
                            break
                    else:
                        empty_pages = 0
                        found.update(page_products)

                    for next_url in pagination_links(page_soup, page_response.url, base):
                        if next_url not in visited_pages:
                            queue.append(next_url)

                    pages_read += 1
                break

        if len(found) >= MAX_URLS_PER_SHOP:
            break

    return found

def discover_categories(session: requests.Session, base: str) -> set[str]:
    found: set[str] = set()
    try:
        response = fetch(session, base)
    except requests.RequestException:
        return found

    soup = BeautifulSoup(response.text, "html.parser")
    category_urls = {
        url for url in page_links(soup, response.url, base)
        if any(hint in norm(url) for hint in CATEGORY_HINTS)
    }

    for category_url in category_urls:
        queue = deque([category_url])
        visited = set()
        pages = 0
        empty_pages = 0

        while queue and pages < MAX_CATEGORY_PAGES and len(found) < MAX_URLS_PER_SHOP:
            page_url = clean_url(queue.popleft())
            if page_url in visited:
                continue
            visited.add(page_url)

            try:
                page_response = fetch(session, page_url)
            except requests.RequestException:
                continue

            page_soup = BeautifulSoup(page_response.text, "html.parser")
            products = product_links_from_page(page_soup, page_response.url, base)
            found.update(products)

            if not products:
                empty_pages += 1
                if empty_pages >= 4:
                    break
            else:
                empty_pages = 0

            next_links = pagination_links(page_soup, page_response.url, base)
            if next_links:
                queue.extend(next_links)
            elif pages == 0:
                for page in range(2, MAX_CATEGORY_PAGES + 1):
                    queue.extend(add_page_parameter(page_response.url, page))

            pages += 1

    return found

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
    text = str(value).replace("\xa0", " ")
    match = re.search(r"\d[\d\s]*(?:[.,]\d{1,2})?", text)
    if not match:
        return None
    raw = match.group(0).replace(" ", "").replace(",", ".")
    try:
        price = round(float(raw))
    except ValueError:
        return None
    return price if 20 <= price <= 200000 else None

def fallback_price(soup: BeautifulSoup, text: str) -> int | None:
    selectors = (
        '[itemprop="price"]',
        'meta[property="product:price:amount"]',
        'meta[name="twitter:data1"]',
        ".price-final", ".product-price", ".price-value",
        ".price", "[data-price]", "[data-testid*=price]",
    )
    candidates = []
    for selector in selectors:
        for el in soup.select(selector):
            value = (
                el.get("content")
                or el.get("data-price")
                or el.get_text(" ", strip=True)
            )
            price = number(value)
            if price:
                candidates.append(price)
    if candidates:
        return min(candidates)

    candidates = []
    for match in re.finditer(r"([\d\s]{2,}(?:[.,]\d{1,2})?)\s*Kč", text, re.I):
        price = number(match.group(1))
        if price:
            candidates.append(price)
    return min(candidates) if candidates else None

def edition_for(title: str) -> str | None:
    n = norm(title)
    for alias in sorted(ALIASES, key=len, reverse=True):
        if alias in n:
            return ALIASES[alias]
    return None

def type_for(title: str) -> str | None:
    n = f" {norm(title)} "
    if any(norm(item) in n for item in EXCLUDES):
        return None
    if "elite trainer box" in n or re.search(r"\betb\b", n):
        return "etb"
    if "booster bundle" in n:
        return "bundle"
    if "booster box" in n or "booster display" in n or "display box" in n:
        return "box"
    if "booster pack" in n or re.search(r"\bbooster\b", n):
        return "booster"
    return None

def status_for(availability: str, text: str) -> str:
    n = norm(f"{availability} {text[:3500]}")
    negatives = (
        "outofstock", "out of stock", "vyprodano", "vyprodane",
        "neni skladem", "nedostupne", "momentálně nedostup",
        "momentalne nedostup", "nelze objednat",
    )
    positives = (
        "instock", "in stock", "skladem", "lze objednat",
        "ihned k odeslani", "predobjednav", "preorder",
    )
    if any(norm(x) in n for x in negatives):
        return "out_of_stock"
    if any(norm(x) in n for x in positives):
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
    canonical = response.url
    price = None
    availability = ""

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

    if not title:
        return None

    edition = edition_for(title)
    product_type = type_for(title)
    price = price or fallback_price(soup, text)

    if not edition or not product_type or not price:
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

def scan_shop(shop: dict[str, str]) -> tuple[dict[tuple[str, str], dict[str, Any]], bool]:
    print(f"\n=== {shop['name']} ===", flush=True)

    with requests.Session() as session:
        sitemap_urls = discover_sitemaps(session, shop["base"])
        print(f"Ze sitemap: {len(sitemap_urls)}", flush=True)

        search_urls = discover_search(session, shop["base"])
        print(f"Z vyhledávání a všech stránek: {len(search_urls)}", flush=True)

        category_urls = discover_categories(session, shop["base"])
        print(f"Z kategorií a všech stránek: {len(category_urls)}", flush=True)

    candidates = sitemap_urls | search_urls | category_urls
    print(f"Celkem unikátních kandidátů: {len(candidates)}", flush=True)

    if not candidates:
        print("Obchod nelze automaticky načíst; stará data zůstávají.", flush=True)
        return {}, False

    found: dict[tuple[str, str], dict[str, Any]] = {}
    parsed = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = {
            executor.submit(parse_product, url, shop["name"]): url
            for url in candidates
        }
        for future in concurrent.futures.as_completed(futures):
            product = future.result()
            parsed += 1
            if parsed % 100 == 0:
                print(f"Přečteno produktových stránek: {parsed}/{len(candidates)}", flush=True)
            if not product:
                continue
            key = (product["edition"], product["type"])
            found[key] = choose(found.get(key), product)

    print(f"Použitelné aktuální nabídky: {len(found)}", flush=True)
    return found, True

def main() -> None:
    if not DATA_FILE.exists():
        raise SystemExit(f"Chybí {DATA_FILE}")

    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    editions = {item["name"]: item for item in data["editions"]}
    valid_shop_ids = {item["id"] for item in data["shops"]}
    checked = datetime.now().astimezone().strftime("%d. %m. %Y %H:%M")

    successful = 0
    total = 0

    for shop in SHOPS:
        if shop["id"] not in valid_shop_ids:
            print(f"Přeskakuji {shop['name']}: ID není v products.json", flush=True)
            continue

        offers, success = scan_shop(shop)
        if not success:
            continue

        successful += 1

        # Tento obchod přepisujeme až po úspěšném načtení kandidátních stránek.
        for edition in editions.values():
            edition.setdefault("offers", {})[shop["id"]] = {}

        for (edition_name, product_type), offer in offers.items():
            edition = editions.get(edition_name)
            if not edition:
                continue
            clean = dict(offer)
            clean.pop("edition", None)
            clean.pop("type", None)
            clean["last_checked"] = checked
            edition["offers"][shop["id"]][product_type] = clean
            total += 1

    if successful == 0:
        raise SystemExit("Ani jeden obchod nebylo možné načíst.")

    data["updated_at"] = f"{checked} – zkontrolováno {successful}/{len(SHOPS)} obchodů"
    DATA_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nHOTOVO: {total} buněk s aktuální nabídkou.", flush=True)

if __name__ == "__main__":
    main()
