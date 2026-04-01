import csv
import html
import re
from typing import Dict, Iterable, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag


BASE_URL = "https://urbania.pe"
LISTINGS_URL = "https://urbania.pe/buscar/alquiler-de-departamentos-en-lima"
OUTPUT_CSV = "urbania_departamentos_lima.csv"
TIMEOUT = 30

REQUEST_HEADERS = [
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "es-PE,es;q=0.9,en;q=0.8",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Upgrade-Insecure-Requests": "1",
        "Referer": "https://www.google.com/",
    },
    {
        "User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "es-PE,es;q=0.9,en;q=0.8",
    },
]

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


def get_html(url: str) -> str:
    for headers in REQUEST_HEADERS:
        response = requests.get(url, headers=headers, timeout=TIMEOUT)
        if response.status_code != 200:
            continue
        if "postingCardLayout-module__posting-card-layout" in response.text:
            return response.text

    raise RuntimeError(
        "Urbania bloqueó la solicitud o no devolvió tarjetas de avisos. "
        "Prueba otra vez más tarde o cambia los headers."
    )


def extract_title_from_image(img: Optional[Tag]) -> str:
    if img is None:
        return ""
    alt_text = clean_text(img.get("alt", ""))
    if not alt_text:
        return ""

    parts = [part.strip() for part in alt_text.split("·") if part.strip()]
    if parts:
        return clean_text(parts[-1])
    return alt_text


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
    print(f"Tarjetas de propiedades encontradas: {len(cards)}")

    records: List[Dict[str, str]] = []
    for card in cards:
        record = parse_property_card(card)
        if record["url_anuncio"]:
            records.append(record)

    return records


def save_csv(records: List[Dict[str, str]], output_file: str) -> None:
    with open(output_file, "w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(records)


def main() -> None:
    print("Descargando pagina de Urbania...")
    html_text = get_html(LISTINGS_URL)
    soup = BeautifulSoup(html_text, "html.parser")

    print("Extrayendo avisos de departamentos...")
    records = parse_property_cards(soup)

    if not records:
        raise RuntimeError("No se encontraron avisos de propiedades en la página.")

    save_csv(records, OUTPUT_CSV)
    print(f"Se guardaron {len(records)} avisos en {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
