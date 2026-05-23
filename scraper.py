from __future__ import annotations

import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "http://homeoint.org/books/boericmm/"
OUTPUT_FILE = "boericke_remedies.json"
FAILED_FILE = "failed_urls.txt"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    )
}

REQUEST_DELAY = 0.7

session = requests.Session()
session.headers.update(HEADERS)


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def log_failed_url(url: str) -> None:
    with open(FAILED_FILE, "a", encoding="utf-8") as f:
        f.write(url + "\n")


def load_existing_data() -> List[Dict]:
    if not os.path.exists(OUTPUT_FILE):
        return []

    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_output(data: List[Dict]) -> None:
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def fetch_page(url: str) -> Optional[BeautifulSoup]:
    try:
        response = session.get(url, timeout=20)
        response.raise_for_status()

        time.sleep(REQUEST_DELAY)

        return BeautifulSoup(response.text, "lxml")

    except Exception as e:
        print(f"[ERROR] {url}")
        print(e)

        log_failed_url(url)

        return None


def fetch_letter_index(letter: str) -> Optional[BeautifulSoup]:
    url = f"{BASE_URL}{letter.lower()}.htm"
    return fetch_page(url)


def parse_remedy_links(letter: str) -> List[Dict[str, str]]:
    soup = fetch_letter_index(letter)

    if not soup:
        return []

    remedies = []
    seen_urls = set()

    for anchor in soup.find_all("a"):

        href = anchor.get("href")
        abbreviation = clean_text(anchor.get_text())

        if not href:
            continue

        if not href.endswith(".htm"):
            continue

        if not abbreviation:
            continue

        full_url = urljoin(BASE_URL, href)

        if full_url in seen_urls:
            continue

        if f"/{letter.lower()}/" not in full_url:
            continue

        seen_urls.add(full_url)

        remedies.append(
            {
                "abbreviation": abbreviation.upper(),
                "url": full_url,
                "letter": letter.upper(),
            }
        )

    return remedies


def extract_full_name_and_common_name(
    soup: BeautifulSoup,
) -> Tuple[str, Optional[str]]:

    lines = [
        clean_text(line)
        for line in soup.get_text("\n").split("\n")
        if clean_text(line)
    ]

    full_name = ""
    common_name = None

    for line in lines[:25]:

        uppercase_count = sum(1 for c in line if c.isupper())

        ratio = uppercase_count / max(len(line), 1)

        if ratio > 0.5 and len(line) > 5:
            full_name = line
            break

    if not full_name:
        full_name = soup.title.get_text(strip=True) if soup.title else ""

    match = re.search(r"\((.*?)\)", full_name)

    if match:
        common_name = clean_text(match.group(1))

        full_name = clean_text(
            re.sub(r"\(.*?\)", "", full_name)
        )

    else:

        for line in lines[:15]:

            if line == full_name:
                continue

            if ".--" in line:
                continue

            if line.isupper():
                continue

            if 2 < len(line) < 80:
                common_name = line
                break

    return clean_text(full_name), common_name


def is_section_heading(text: str) -> bool:
    text = clean_text(text)

    patterns = [
        r"^[A-Z][A-Za-z\-\s]+\.\--",
        r"^[A-Z][A-Za-z\-\s]+:$",
    ]

    for pattern in patterns:
        if re.match(pattern, text):
            return True

    return False


def normalize_section_title(text: str) -> str:

    text = re.sub(r"\.\--.*$", "", text)

    text = re.sub(r":$", "", text)

    return clean_text(text)


def extract_general_and_sections(
    soup: BeautifulSoup,
) -> Tuple[str, Dict[str, str]]:

    sections: Dict[str, str] = {}

    general_parts: List[str] = []

    current_section = None

    section_started = False

    body = soup.body

    if not body:
        return "", {}

    elements = body.find_all(
        ["p", "blockquote", "font", "b", "div"]
    )

    for element in elements:

        if not isinstance(element, Tag):
            continue

        text = clean_text(
            element.get_text(" ", strip=True)
        )

        if not text:
            continue

        if is_section_heading(text):

            section_started = True

            current_section = normalize_section_title(text)

            if current_section not in sections:
                sections[current_section] = ""

            after_heading = re.sub(
                r"^[A-Z][A-Za-z\-\s]+\.\--",
                "",
                text,
            )

            after_heading = clean_text(after_heading)

            if after_heading:
                sections[current_section] += (
                    after_heading + " "
                )

            continue

        if not section_started:
            general_parts.append(text)

        elif current_section:
            sections[current_section] += text + " "

    general = clean_text(" ".join(general_parts))

    cleaned_sections = {
        key: clean_text(value)
        for key, value in sections.items()
    }

    return general, cleaned_sections


def extract_relationships(
    sections: Dict[str, str],
) -> Optional[str]:

    for key, value in sections.items():

        if key.lower() == "relationships":
            return value

    return None


def scrape_remedy_page(
    abbreviation: str,
    url: str,
    letter: str,
) -> Optional[Dict]:

    soup = fetch_page(url)

    if not soup:
        return None

    full_name, common_name = (
        extract_full_name_and_common_name(soup)
    )

    general, sections = (
        extract_general_and_sections(soup)
    )

    relationships = (
        extract_relationships(sections)
    )

    remedy = {
        "abbreviation": abbreviation,
        "full_name": full_name,
        "common_name": common_name,
        "source_url": url,
        "letter": letter,
        "general": general,
        "sections": sections,
        "relationships": relationships,
    }

    return remedy


def main() -> None:

    print("=" * 60)
    print("Boericke Materia Medica Scraper")
    print("=" * 60)

    existing_data = load_existing_data()

    completed_urls = {
        item.get("source_url")
        for item in existing_data
    }

    all_remedies = existing_data.copy()

    print(f"Already scraped: {len(all_remedies)}")

    for letter in "abcdefghijklmnopqrstuvwxyz":

        print(f"\n[{letter.upper()}] Fetching remedies...")

        remedies = parse_remedy_links(letter)

        total = len(remedies)

        print(
            f"[{letter.upper()}] Found {total} remedies"
        )

        for idx, remedy_info in enumerate(
            remedies,
            start=1,
        ):

            abbreviation = remedy_info["abbreviation"]

            url = remedy_info["url"]

            if url in completed_urls:

                print(
                    f"[{letter.upper()}] "
                    f"Skipping {idx}/{total}"
                )

                continue

            try:

                remedy = scrape_remedy_page(
                    abbreviation=abbreviation,
                    url=url,
                    letter=letter.upper(),
                )

                if remedy:

                    all_remedies.append(remedy)

                    completed_urls.add(url)

                    save_output(all_remedies)

                    print(
                        f"[{letter.upper()}] "
                        f"Scraped {idx}/{total} - "
                        f"{remedy['full_name']}"
                    )

                else:
                    log_failed_url(url)

            except Exception as e:

                print(
                    f"[ERROR] Failed scraping: {url}"
                )

                print(e)

                log_failed_url(url)

    with open(
        "sample_output.json",
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            all_remedies[:5],
            f,
            indent=2,
            ensure_ascii=False,
        )

    print("\n" + "=" * 60)

    print("SCRAPING COMPLETED")

    print(
        f"Total remedies scraped: "
        f"{len(all_remedies)}"
    )

    print(
        f"Output saved to: {OUTPUT_FILE}"
    )

    print("=" * 60)


if __name__ == "__main__":
    main()