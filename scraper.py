#!/usr/bin/env python3

"""
Scrape Numista's paginated catalogue and extract coin metadata.

The scraper emits tab-separated rows with the columns:
start, end, Ag, g, N, country, denomination, currency
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Iterator, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup
from bs4.element import Tag

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
COLUMNS = ["start", "end", "Ag", "g", "N", "country", "denomination", "currency"]
YEAR_PATTERN = re.compile(r"\d{3,4}")
N_PATTERN = re.compile(r"N#\s*([\d]+)")
SILVER_PATTERN = re.compile(r"silver\s*\(([\d.,]+)")
WEIGHT_PATTERN = re.compile(r"([\d.,]+)\s*g\b", re.IGNORECASE)
SECTION_SPLIT_PATTERN = re.compile(r"\s*[\u2022\u00b7\u2027\ufffd]\s*")


@dataclass
class CoinRow:
    start: Optional[str]
    end: Optional[str]
    ag: Optional[str]
    grams: Optional[str]
    n_number: Optional[str]
    country: str
    denomination: str
    currency: str

    def as_list(self) -> list[str]:
        return [
            self.start or "",
            self.end or "",
            self.ag or "",
            self.grams or "",
            self.n_number or "",
            self.country,
            self.denomination,
            self.currency,
        ]


def build_page_url(base_url: str, page_number: int) -> str:
    parsed = list(urlparse(base_url))
    query = parse_qs(parsed[4], keep_blank_values=True)
    query["p"] = [str(page_number)]
    parsed[4] = urlencode(query, doseq=True)
    return urlunparse(parsed)


def find_last_page(soup: BeautifulSoup) -> int:
    nav = soup.select_one(".catalogue_navigation nav")
    if not nav:
        return 1
    pages = []
    for link in nav.find_all("a"):
        href = link.get("href", "")
        match = re.search(r"[?&]p=(\d+)", href)
        if match:
            pages.append(int(match.group(1)))
    return max(pages) if pages else 1


def parse_section_header(header: Tag) -> tuple[str, str]:
    title = header.find("h2")
    if not title:
        return "", ""
    text = " ".join(title.stripped_strings)
    parts = SECTION_SPLIT_PATTERN.split(text, maxsplit=1)
    if len(parts) == 2:
        country_raw, currency_raw = parts
    else:
        country_raw, currency_raw = text, ""
    country = simplify_text(country_raw, lower=True)
    currency = simplify_text(strip_parenthetical(currency_raw), lower=True)
    return country, currency


def normalize_space(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").strip().split())


def strip_parenthetical(text: str) -> str:
    return re.sub(r"\s*\(.*\)$", "", text).strip()


def simplify_text(text: str, lower: bool = False) -> str:
    text = normalize_space(text)
    replacements = {
        "›": ">",
        "\u203a": ">",
        "•": "-",
        "\u2022": "-",
        "½": "1/2",
        "¼": "1/4",
        "¾": "3/4",
        "⅓": "1/3",
        "⅔": "2/3",
        "⅛": "1/8",
        "⅜": "3/8",
        "⅝": "5/8",
        "⅞": "7/8",
    }
    for original, replacement in replacements.items():
        text = text.replace(original, replacement)
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_text = normalize_space(ascii_text)
    return ascii_text.lower() if lower else ascii_text


def parse_year_range(year_text: str) -> tuple[Optional[str], Optional[str]]:
    numbers = YEAR_PATTERN.findall(year_text)
    if not numbers:
        return None, None
    return numbers[0], numbers[-1]


def parse_weight(composition_line: str) -> Optional[str]:
    match = WEIGHT_PATTERN.search(composition_line)
    if not match:
        return None
    return normalize_number(match.group(1))


def parse_silver_fineness(composition_line: str) -> Optional[str]:
    match = SILVER_PATTERN.search(composition_line.lower())
    if not match:
        return None
    return normalize_number(match.group(1))


def normalize_number(value: str) -> str:
    value = value.replace("\xa0", "").replace(",", ".").strip()
    if value.startswith("."):
        value = "0" + value
    return value


def parse_n_number(reference_line: str) -> Optional[str]:
    match = N_PATTERN.search(reference_line.replace("\u202f", " "))
    if not match:
        return None
    return match.group(1)


def extract_coin_rows(soup: BeautifulSoup) -> Iterable[CoinRow]:
    for header in soup.select("header[id^=e_]"):
        country, currency = parse_section_header(header)
        if not country and not currency:
            continue
        for sibling in header.find_next_siblings():
            if isinstance(sibling, Tag) and sibling.name == "header":
                break
            if not isinstance(sibling, Tag):
                continue
            if sibling.name != "div" or "resultat_recherche" not in sibling.get("class", []):
                continue
            desc = sibling.select_one("div.description_piece")
            if not desc:
                continue
            strings = list(desc.stripped_strings)
            if len(strings) < 2:
                continue
            denomination = simplify_text(strings[0])
            year_text = strings[1]
            composition = next(
                (s for s in strings if "g" in s.lower() and "mm" in s.lower()), ""
            )
            references = next((s for s in strings if "N#" in s), "")
            start_year, end_year = parse_year_range(year_text)
            yield CoinRow(
                start=start_year,
                end=end_year,
                ag=parse_silver_fineness(composition),
                grams=parse_weight(composition),
                n_number=parse_n_number(references),
                country=country,
                denomination=denomination,
                currency=currency,
            )


def iter_page_rows(base_url: str, max_pages: Optional[int], delay: float) -> Iterator[CoinRow]:
    session = requests.Session()
    session.headers.update({"User-Agent": DEFAULT_USER_AGENT})
    first_response = session.get(build_page_url(base_url, 1))
    first_response.raise_for_status()
    first_soup = BeautifulSoup(first_response.text, "html.parser")
    last_page = find_last_page(first_soup)
    if max_pages is not None:
        last_page = min(last_page, max_pages)
    current_page = 1
    while current_page <= last_page:
        if current_page == 1:
            soup = first_soup
        else:
            time.sleep(delay)
            response = session.get(build_page_url(base_url, current_page))
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
        for row in extract_coin_rows(soup):
            yield row
        current_page += 1


def write_rows(rows: Iterable[CoinRow], output_path: Optional[str]) -> None:
    if output_path:
        fh = open(output_path, "w", newline="", encoding="utf-8")
    else:
        fh = sys.stdout
    writer = csv.writer(fh)
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow(row.as_list())
    if output_path:
        fh.close()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape Numista catalogue pages.")
    parser.add_argument(
        "url",
        help="Numista search URL (include the desired query parameters).",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Optional path for the TSV output. Defaults to stdout.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Maximum number of pages to scrape (useful for testing).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Delay in seconds between page requests.",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        rows = iter_page_rows(args.url, args.max_pages, args.delay)
        write_rows(rows, args.output)
    except requests.HTTPError as exc:
        print(f"HTTP error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
