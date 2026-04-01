import argparse
import csv
import html
import math
import re
import time
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait


BASE_URL = "https://urbania.pe"
LISTINGS_URL = "https://urbania.pe/buscar/alquiler-de-departamentos-en-lima"
OUTPUT_CSV = "urbania_departamentos_lima_selenium.csv"
TIMEOUT = 30

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "es-PE,es;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Referer": "https://www.google.com/",
}

CSV_COLUMNS = [
    "url_anuncio",
    "imagen_inmueble",
    "titulo",
    "precio",
    "mantenimiento",
    "area_total",
    "dormitorios",
    "banos",
    "estacionamientos",
    "direccion",
    "ubicacion",
    "tipo_publicacion",
    "descripcion",
]


def clean_text(value: Optional[str]) -> str:
    if not value:
        return ""
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def extract_title_from_image(img: Optional[Tag]) -> str:
    if img is None:
        return ""

    alt_text = clean_text(img.get("alt", ""))
    if not alt_text:
        return ""

    parts = [part.strip() for part in alt_text.split("·") if part.strip()]
    return clean_text(parts[-1]) if parts else alt_text


def get_text_from_selector(card: Tag, selector: str) -> str:
    element = card.select_one(selector)
    if element is None:
        return ""
    return clean_text(element.get_text(" ", strip=True))


def extract_feature_value(features: Iterable[str], suffix: str) -> str:
    for feature in features:
        if feature.endswith(suffix):
            return clean_text(feature)
    return ""


def extract_property_url(card: Tag) -> str:
    href = card.get("data-to-posting", "")
    if href:
        return urljoin(BASE_URL, href)

    anchor = card.find("a", href=lambda value: value and "/inmueble/" in value)
    if anchor is None:
        return ""
    return urljoin(BASE_URL, anchor["href"])


def extract_description(card: Tag) -> str:
    description_link = card.select_one("[data-qa='POSTING_CARD_DESCRIPTION'] a")
    if description_link is not None:
        return clean_text(description_link.get_text(" ", strip=True))
    return get_text_from_selector(card, "[data-qa='POSTING_CARD_DESCRIPTION']")


def parse_property_card(card: Tag) -> Dict[str, str]:
    image = card.find("img")
    features = [
        clean_text(span.get_text(" ", strip=True))
        for span in card.select(".postingMainFeatures-module__posting-main-features-span")
    ]

    return {
        "url_anuncio": extract_property_url(card),
        "imagen_inmueble": urljoin(BASE_URL, image["src"]) if image and image.get("src") else "",
        "titulo": extract_title_from_image(image),
        "precio": get_text_from_selector(card, "[data-qa='POSTING_CARD_PRICE']"),
        "mantenimiento": get_text_from_selector(card, "[data-qa='expensas']"),
        "area_total": extract_feature_value(features, "m² tot."),
        "dormitorios": extract_feature_value(features, "dorm."),
        "banos": extract_feature_value(features, "baños"),
        "estacionamientos": extract_feature_value(features, "estac."),
        "direccion": get_text_from_selector(card, ".postingLocations-module__location-address"),
        "ubicacion": get_text_from_selector(card, "[data-qa='POSTING_CARD_LOCATION']"),
        "tipo_publicacion": get_text_from_selector(card, ".postingCard-module__highlight"),
        "descripcion": extract_description(card),
    }


def parse_property_cards(soup: BeautifulSoup) -> List[Dict[str, str]]:
    cards = soup.select(".postingCardLayout-module__posting-card-layout[data-posting-type='PROPERTY']")
    records: List[Dict[str, str]] = []

    for card in cards:
        record = parse_property_card(card)
        if record["url_anuncio"]:
            records.append(record)

    return records


def deduplicate(records: List[Dict[str, str]]) -> List[Dict[str, str]]:
    unique: Dict[str, Dict[str, str]] = {}
    for record in records:
        unique.setdefault(record["url_anuncio"], record)
    return list(unique.values())


def save_csv(records: List[Dict[str, str]], output_file: str) -> None:
    with open(output_file, "w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(records)


def create_driver(headless: bool = True) -> webdriver.Chrome:
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1440,2200")
    options.add_argument(f"--user-agent={BROWSER_HEADERS['User-Agent']}")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"},
    )
    driver.set_page_load_timeout(60)
    return driver


def dismiss_cookie_banner(driver: webdriver.Chrome) -> None:
    try:
        button = driver.find_element(By.XPATH, "//button[normalize-space(text())='Acepto']")
    except Exception:
        return

    driver.execute_script("arguments[0].click();", button)
    time.sleep(1)


def bootstrap_session(headless: bool) -> Tuple[str, requests.Session]:
    driver = create_driver(headless=headless)
    try:
        driver.get(LISTINGS_URL)
        wait = WebDriverWait(driver, TIMEOUT)
        wait.until(
            lambda browser: len(
                browser.find_elements(
                    By.CSS_SELECTOR,
                    ".postingCardLayout-module__posting-card-layout[data-posting-type='PROPERTY']",
                )
            )
            >= 1
        )
        time.sleep(4)
        dismiss_cookie_banner(driver)
        html_text = driver.page_source

        session = requests.Session()
        session.headers.update(BROWSER_HEADERS)
        for cookie in driver.get_cookies():
            session.cookies.set(cookie["name"], cookie["value"])

        return html_text, session
    finally:
        driver.quit()


def get_total_pages(first_page_soup: BeautifulSoup, first_page_records: List[Dict[str, str]]) -> int:
    title = first_page_soup.title.string if first_page_soup.title else ""
    match = re.search(r"([\d.,]+)\s+Departamentos en alquiler", title)
    if not match or not first_page_records:
        return 1

    total_results = int(match.group(1).replace(",", "").replace(".", ""))
    per_page = max(len(first_page_records), 1)
    return max(1, math.ceil(total_results / per_page))


def fetch_page_html(session: requests.Session, page_number: int) -> str:
    page_url = LISTINGS_URL if page_number == 1 else f"{LISTINGS_URL}?page={page_number}"
    response = session.get(page_url, timeout=TIMEOUT)
    if response.status_code == 200:
        return response.text

    # Urbania a veces bloquea la navegación paginada de la sesión del navegador.
    fallback_response = requests.get(page_url, headers=BROWSER_HEADERS, timeout=TIMEOUT)
    fallback_response.raise_for_status()
    return fallback_response.text


def scrape_all_pages(max_pages: Optional[int], headless: bool) -> List[Dict[str, str]]:
    print("Abriendo Urbania con Selenium para iniciar la sesion...")
    first_page_html, session = bootstrap_session(headless=headless)

    first_page_soup = BeautifulSoup(first_page_html, "html.parser")
    first_page_records = parse_property_cards(first_page_soup)
    print(f"Pagina 1: {len(first_page_records)} propiedades")

    estimated_total_pages = get_total_pages(first_page_soup, first_page_records)
    pages_to_scrape = min(estimated_total_pages, max_pages) if max_pages else estimated_total_pages
    print(f"Paginas estimadas: {estimated_total_pages}. Se procesaran: {pages_to_scrape}")

    all_records = list(first_page_records)
    for page_number in range(2, pages_to_scrape + 1):
        html_text = fetch_page_html(session, page_number)
        soup = BeautifulSoup(html_text, "html.parser")
        page_records = parse_property_cards(soup)
        print(f"Pagina {page_number}: {len(page_records)} propiedades")
        if not page_records:
            break
        all_records.extend(page_records)

    return deduplicate(all_records)


def main() -> None:
    parser = argparse.ArgumentParser(description="Scraper de Urbania con Selenium.")
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Cantidad maxima de paginas a procesar. Por defecto procesa todas.",
    )
    parser.add_argument(
        "--headful",
        action="store_true",
        help="Abre el navegador con interfaz en lugar de usar modo headless.",
    )
    args = parser.parse_args()

    records = scrape_all_pages(max_pages=args.max_pages, headless=not args.headful)
    if not records:
        raise RuntimeError("No se encontraron propiedades en Urbania.")

    save_csv(records, OUTPUT_CSV)
    print(f"Se guardaron {len(records)} propiedades en {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
