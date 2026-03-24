"""
fundinfo.com - Automatischer Fondsprospekt-Downloader
======================================================
Lädt automatisch Fondsprospekte von fundinfo.com herunter.

Voraussetzungen:
    pip install playwright
    playwright install chromium

Verwendung:
    python fundinfo_downloader.py                    # liest ISINs aus isins.txt
    python fundinfo_downloader.py --isins LU0011850392 CH0012221716
    python fundinfo_downloader.py --isin-file meine_liste.txt
    python fundinfo_downloader.py --headless        # ohne sichtbares Browserfenster
"""

import asyncio
import argparse
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

BASE_URL = "https://www.fundinfo.com"
DOWNLOAD_DIR = Path("prospekte")
DEFAULT_ISIN_FILE = Path("isins.txt")

# Investor-Profil: Professioneller Anleger, Schweiz
INVESTOR_TYPE = "professional"
DOMICILE_COUNTRY = "Switzerland"
DOMICILE_CODE = "CH"


def load_isins(file_path: Path) -> list[str]:
    """Liest ISINs aus einer Textdatei (eine ISIN pro Zeile, # = Kommentar)."""
    isins = []
    with open(file_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                isins.append(line.upper())
    return isins


async def accept_cookies(page) -> None:
    """Akzeptiert Cookie-Banner falls vorhanden."""
    selectors = [
        "button:has-text('Accept')",
        "button:has-text('Akzeptieren')",
        "button:has-text('Accept all')",
        "button:has-text('Accept All')",
        "#onetrust-accept-btn-handler",
        "[data-testid='cookie-accept']",
    ]
    for selector in selectors:
        try:
            btn = page.locator(selector).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                print("  [OK] Cookie-Banner akzeptiert")
                await page.wait_for_timeout(1000)
                return
        except PlaywrightTimeout:
            continue


async def select_investor_profile(page) -> bool:
    """
    Wählt den Investor-Typ (Professioneller Anleger) und das Domizilland (Schweiz).
    Gibt True zurück wenn das Modal erschienen und abgearbeitet wurde.
    """
    # Warte auf das Profil-Auswahl-Modal
    modal_selectors = [
        "[data-testid='investor-type-modal']",
        ".investor-type-modal",
        "[class*='InvestorType']",
        "[class*='investor-type']",
        "text=Select your investor type",
        "text=Anlegertyp",
        "text=Investor type",
    ]

    modal_found = False
    for selector in modal_selectors:
        try:
            await page.wait_for_selector(selector, timeout=5000)
            modal_found = True
            break
        except PlaywrightTimeout:
            continue

    if not modal_found:
        print("  [INFO] Kein Investor-Profil-Modal gefunden (bereits gesetzt oder nicht nötig)")
        return False

    # Schweiz / Switzerland auswählen
    country_selectors = [
        f"[data-value='{DOMICILE_CODE}']",
        f"option[value='{DOMICILE_CODE}']",
        f"text={DOMICILE_COUNTRY}",
        f"text=Schweiz",
        "[data-testid='country-select']",
        "select[name='country']",
    ]
    country_selected = False
    for selector in country_selectors:
        try:
            el = page.locator(selector).first
            if await el.is_visible(timeout=2000):
                tag = await el.evaluate("el => el.tagName.toLowerCase()")
                if tag == "select":
                    await el.select_option(value=DOMICILE_CODE)
                else:
                    await el.click()
                country_selected = True
                print(f"  [OK] Land '{DOMICILE_COUNTRY}' ausgewählt")
                await page.wait_for_timeout(500)
                break
        except PlaywrightTimeout:
            continue

    if not country_selected:
        print(f"  [WARN] Land '{DOMICILE_COUNTRY}' konnte nicht automatisch gesetzt werden")

    # Professioneller Anleger auswählen
    prof_selectors = [
        "text=Professional investor",
        "text=Professioneller Anleger",
        "text=Professional Investor",
        "[data-investor-type='professional']",
        "[data-value='professional']",
        "input[value='professional']",
        "button:has-text('Professional')",
        "label:has-text('Professional')",
    ]
    prof_selected = False
    for selector in prof_selectors:
        try:
            el = page.locator(selector).first
            if await el.is_visible(timeout=2000):
                await el.click()
                prof_selected = True
                print("  [OK] 'Professioneller Anleger' ausgewählt")
                await page.wait_for_timeout(500)
                break
        except PlaywrightTimeout:
            continue

    if not prof_selected:
        print("  [WARN] Investor-Typ konnte nicht automatisch gesetzt werden")

    # Bestätigen / Weiter-Button
    confirm_selectors = [
        "button:has-text('Confirm')",
        "button:has-text('Bestätigen')",
        "button:has-text('Continue')",
        "button:has-text('Weiter')",
        "button:has-text('Enter')",
        "button:has-text('Accept')",
        "button[type='submit']",
        "[data-testid='confirm-investor-type']",
    ]
    for selector in confirm_selectors:
        try:
            btn = page.locator(selector).first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                print("  [OK] Investor-Profil bestätigt")
                await page.wait_for_timeout(2000)
                return True
        except PlaywrightTimeout:
            continue

    return True


async def search_isin(page, isin: str) -> bool:
    """Gibt die ISIN in das Suchfeld ein und navigiert zum Fonds."""
    search_selectors = [
        "input[placeholder*='ISIN']",
        "input[placeholder*='isin']",
        "input[placeholder*='Search']",
        "input[placeholder*='Suche']",
        "input[placeholder*='Fund']",
        "input[type='search']",
        "[data-testid='search-input']",
        "[data-testid='finder-input']",
        "#search",
        ".search-input input",
    ]

    search_input = None
    for selector in search_selectors:
        try:
            el = page.locator(selector).first
            if await el.is_visible(timeout=3000):
                search_input = el
                break
        except PlaywrightTimeout:
            continue

    if search_input is None:
        print(f"  [FEHLER] Suchfeld nicht gefunden für ISIN {isin}")
        return False

    await search_input.click()
    await search_input.fill("")
    await search_input.type(isin, delay=80)  # realistisches Tipp-Tempo
    await page.wait_for_timeout(1500)

    # Auf Suchergebnis-Dropdown warten und ersten Treffer klicken
    result_selectors = [
        "[data-testid='search-result-item']",
        ".search-result-item",
        "[class*='SearchResult']",
        "[class*='search-result']",
        ".autocomplete-option",
        f"text={isin}",
    ]
    for selector in result_selectors:
        try:
            first_result = page.locator(selector).first
            if await first_result.is_visible(timeout=4000):
                await first_result.click()
                print(f"  [OK] Fonds für {isin} gefunden und ausgewählt")
                await page.wait_for_load_state("networkidle", timeout=10000)
                return True
        except PlaywrightTimeout:
            continue

    # Fallback: Enter drücken
    await search_input.press("Enter")
    await page.wait_for_load_state("networkidle", timeout=10000)
    print(f"  [INFO] Suche per Enter ausgelöst für {isin}")
    return True


async def download_prospectus(page, context, isin: str, download_dir: Path) -> bool:
    """
    Sucht auf der Fondsseite nach dem Prospekt-Dokument und lädt es herunter.
    Gibt True zurück wenn der Download erfolgreich war.
    """
    # Navigiere zum Dokumente-Tab falls vorhanden
    doc_tab_selectors = [
        "a:has-text('Documents')",
        "a:has-text('Dokumente')",
        "button:has-text('Documents')",
        "[data-tab='documents']",
        "[href*='documents']",
        "[href*='dokumente']",
    ]
    for selector in doc_tab_selectors:
        try:
            tab = page.locator(selector).first
            if await tab.is_visible(timeout=3000):
                await tab.click()
                await page.wait_for_timeout(2000)
                print("  [OK] Dokumente-Tab geöffnet")
                break
        except PlaywrightTimeout:
            continue

    # Prospekt-Link suchen
    prospectus_selectors = [
        "a:has-text('Prospectus')",
        "a:has-text('Prospekt')",
        "a:has-text('Fund Prospectus')",
        "a:has-text('Fondsprospekt')",
        "a:has-text('Sales Prospectus')",
        "a:has-text('Verkaufsprospekt')",
        "[data-document-type='prospectus']",
        "[data-doc-type='prospectus']",
        "a[href*='prospectus']",
        "a[href*='prospekt']",
    ]

    for selector in prospectus_selectors:
        try:
            link = page.locator(selector).first
            if await link.is_visible(timeout=3000):
                print(f"  [OK] Prospekt-Link gefunden")

                # Download starten und abwarten
                async with page.expect_download(timeout=30000) as download_info:
                    await link.click()

                download = await download_info.value
                filename = f"{isin}_Prospekt.pdf"
                save_path = download_dir / filename
                await download.save_as(save_path)
                size_kb = save_path.stat().st_size // 1024
                print(f"  [OK] Gespeichert: {save_path} ({size_kb} KB)")
                return True
        except PlaywrightTimeout:
            continue
        except Exception as e:
            print(f"  [WARN] Download-Fehler: {e}")
            continue

    print(f"  [FEHLER] Kein Prospekt-Link gefunden für {isin}")
    return False


async def process_isin(page, context, isin: str, download_dir: Path, base_url: str) -> bool:
    """Verarbeitet eine einzelne ISIN: Suche + Download."""
    print(f"\n--- Verarbeite ISIN: {isin} ---")

    try:
        # Navigiere zur Startseite mit Finder
        await page.goto(f"{base_url}/en/funds", wait_until="domcontentloaded", timeout=20000)
        await accept_cookies(page)
        await page.wait_for_timeout(1000)

        # ISIN suchen
        found = await search_isin(page, isin)
        if not found:
            return False

        # Prüfen ob wir auf einer Fondsseite gelandet sind
        current_url = page.url
        if isin.lower() not in current_url.lower() and "fund" not in current_url.lower():
            print(f"  [WARN] Unerwartete URL: {current_url}")

        # Prospekt herunterladen
        success = await download_prospectus(page, context, isin, download_dir)
        return success

    except PlaywrightTimeout:
        print(f"  [FEHLER] Timeout bei ISIN {isin}")
        return False
    except Exception as e:
        print(f"  [FEHLER] Unbekannter Fehler bei ISIN {isin}: {e}")
        return False


async def run(isins: list[str], headless: bool, download_dir: Path) -> None:
    """Hauptroutine: Browser starten, Profil setzen, alle ISINs verarbeiten."""
    download_dir.mkdir(parents=True, exist_ok=True)
    print(f"Download-Ordner: {download_dir.resolve()}")
    print(f"ISINs zu verarbeiten: {len(isins)}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(
            locale="de-CH",
            timezone_id="Europe/Zurich",
            accept_downloads=True,
            viewport={"width": 1280, "height": 900},
        )
        page = await context.new_page()

        # Startseite laden und Investor-Profil setzen
        print(f"\nÖffne {BASE_URL} ...")
        await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
        await accept_cookies(page)
        await select_investor_profile(page)

        # Alle ISINs verarbeiten
        results = {"ok": [], "fehler": []}
        for isin in isins:
            success = await process_isin(page, context, isin, download_dir, BASE_URL)
            if success:
                results["ok"].append(isin)
            else:
                results["fehler"].append(isin)
            time.sleep(1)  # kurze Pause zwischen Anfragen

        await browser.close()

    # Abschlussbericht
    print("\n" + "=" * 50)
    print("ABSCHLUSSBERICHT")
    print("=" * 50)
    print(f"Erfolgreich: {len(results['ok'])} / {len(isins)}")
    if results["ok"]:
        for isin in results["ok"]:
            print(f"  [OK] {isin}")
    if results["fehler"]:
        print(f"\nFehlgeschlagen: {len(results['fehler'])}")
        for isin in results["fehler"]:
            print(f"  [FEHLER] {isin}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="fundinfo.com Fondsprospekt-Downloader")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--isins",
        nargs="+",
        metavar="ISIN",
        help="ISINs direkt als Argumente übergeben",
    )
    group.add_argument(
        "--isin-file",
        type=Path,
        default=DEFAULT_ISIN_FILE,
        metavar="DATEI",
        help=f"Pfad zur ISIN-Datei (Standard: {DEFAULT_ISIN_FILE})",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Browser im Hintergrund ausführen (kein sichtbares Fenster)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DOWNLOAD_DIR,
        metavar="ORDNER",
        help=f"Download-Zielordner (Standard: {DOWNLOAD_DIR})",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.isins:
        isins = [i.upper() for i in args.isins]
    else:
        if not args.isin_file.exists():
            print(f"Fehler: ISIN-Datei '{args.isin_file}' nicht gefunden.")
            print("Erstelle eine 'isins.txt' oder nutze --isins ISIN1 ISIN2 ...")
            sys.exit(1)
        isins = load_isins(args.isin_file)

    if not isins:
        print("Keine ISINs gefunden. Bitte isins.txt befüllen oder --isins nutzen.")
        sys.exit(1)

    asyncio.run(run(isins=isins, headless=args.headless, download_dir=args.output))
