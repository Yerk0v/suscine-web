"""Read cinema names from public pickers without opening every schedule."""

import json
import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from suscine.browser import PICKER_CINEMA, PICKER_URL, SANTIAGO, launch_browser, open_public_page
from suscine.cinepolis import HOME


def cinemark_names(page: Page) -> list[str]:
    open_public_page(page, PICKER_URL)
    drawer = page.get_by_test_id("remaining-theaters-container").filter(visible=True)
    trigger = page.locator(PICKER_CINEMA).filter(visible=True)
    drawer.or_(trigger).first.wait_for()
    if not drawer.count():
        trigger.first.click()
    items = drawer.get_by_test_id("theater-item-clickable").filter(visible=True)
    items.first.wait_for()
    return [text.splitlines()[0].strip() for text in items.all_inner_texts()]


def cinepolis_names(page: Page) -> list[str]:
    open_public_page(page, HOME)
    panel = page.locator("#primary-selector-container")
    panel.get_by_text("Horarios", exact=True).click()
    panel.get_by_text("Elige tu cine", exact=True).click()
    groups = page.locator("button:has(span.mf-locations-flex-1):visible")
    groups.first.wait_for()
    names = []
    for region in groups.all_inner_texts():
        groups.get_by_text(region, exact=True).click()
        count = page.get_by_text(re.compile(r"^\d+ cines? encontrados?$")).filter(visible=True)
        expected = int(count.inner_text().split()[0])
        cinemas = page.locator("p.mf-locations-font-bold:visible")
        cinemas.first.wait_for()
        venues = cinemas.all_inner_texts()
        if len(venues) != expected:
            raise ValueError("Incomplete cinema list")
        names.extend(venues)
        page.get_by_label("Seleccionar otra ciudad", exact=True).click()
    return names


def discover(directory: Path, *, include_cinemark: bool = False) -> None:
    pickers = [("cinepolis", cinepolis_names)]
    if include_cinemark:
        pickers.append(("cinemark", cinemark_names))
    directory.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        with launch_browser(playwright, headless=False) as browser:
            for chain, read in pickers:
                page = browser.new_page(locale="es-CL", timezone_id=SANTIAGO.key)
                page.set_default_timeout(12000)
                names = sorted(set(read(page)))
                page.close()
                if not names or not all(names):
                    raise ValueError("Empty cinema list")
                cache = directory / f"{chain}.venues.json"
                temporary = cache.with_suffix(".tmp")
                temporary.write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
                temporary.replace(cache)
                print(f"{chain} venues={len(names)}", flush=True)


def saved_venues(directory: Path) -> dict[str, list[str]]:
    result = {}
    for chain in ("cinemark", "cinepolis"):
        try:
            names = json.loads((directory / f"{chain}.venues.json").read_bytes())
        except (ValueError, OSError):
            continue
        if isinstance(names, list) and all(isinstance(name, str) and name for name in names):
            result[chain] = names
    return result
