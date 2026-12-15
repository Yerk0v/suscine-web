"""Run explicitly with uv run pytest -q tests/viewer_chrome.py on a Chrome host."""

import pytest
from playwright.sync_api import expect, sync_playwright

from suscine.server import render_page

MOVIE = {
    "chain": "cinemark",
    "url": "https://www.cinemark.cl/pelicula/angel",
    "title": "Ángel",
    "date": "2026-12-14",
    "observed_at": "2026-12-14T12:00:00Z",
    "cinema": "Cine Norte",
    "times": [["18:00", "2D", "Doblada"]],
}


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 320, "height": 568}, locale="es-CL")
        page.route(
            "http://localhost/",
            lambda route: route.fulfill(content_type="text/html", body=render_page()),
        )
        page.route("**/api/schedules", lambda route: route.fulfill(json=[MOVIE]))
        page.route("**/api/token", lambda route: route.fulfill(json={"access_token": "test"}))
        page.clock.install()
        page.goto("http://localhost/")
        page.fill("#password", "test")
        page.click("#signin button")
        page.fill("#search", "angel")
        page.click(".poster")
        yield page
        browser.close()


def test_edit_all_cinemas_and_validate_inclusive_range(page):
    page.click("#save")
    page.get_by_text("Editar").click()
    all_cinemas = page.get_by_label("Todos", exact=True)
    expect(all_cinemas).to_have_count(1)
    all_cinemas.uncheck()
    save = page.locator("#save")
    expect(save).to_be_disabled()
    all_cinemas.check()
    page.get_by_text("Rango", exact=True).click()
    expect(page.locator("#end")).to_have_value("2026-12-15")
    expect(save).to_be_enabled()
    for invalid in ["", "2026-12-14", "2026-12-28"]:
        page.fill("#end", invalid)
        expect(save).to_be_disabled()
    page.fill("#end", "2026-12-27")
    save.click()
    expect(page.locator(".watch")).to_have_count(1)


def test_refresh_recovers_and_updates_filters_without_resetting_draft(page):
    page.click("summary")
    page.fill("#email", "demo@example.cl")
    page.select_option("#language", "Doblada")
    page.get_by_label("Cine Norte").check()
    page.route("**/api/schedules", lambda route: route.fulfill(status=503))
    page.clock.fast_forward(15000)
    expect(page.locator("#status")).to_contain_text("No pudimos actualizar")
    expect(page.locator("#times")).to_contain_text("18:00")

    updated = {**MOVIE, "times": [["19:00", "2D", "Doblada"]]}
    other = {**MOVIE, "cinema": "Cine Sur", "times": [["20:00", "XD 3D", "Doblada"]]}
    page.route("**/api/schedules", lambda route: route.fulfill(json=[updated, other]))
    page.clock.fast_forward(15000)
    expect(page.locator("#status")).to_be_empty()
    expect(page.locator("#email")).to_have_value("demo@example.cl")
    expect(page.locator("#language")).to_have_value("Doblada")
    expect(page.get_by_label("Cine Norte")).to_be_checked()
    expect(page.locator("#times b")).to_have_text(["19:00"])
    page.get_by_label("Cine Sur").check()
    page.select_option("#format", "XD 3D")
    expect(page.locator("#times b")).to_have_text(["20:00"])


def test_expired_session_keeps_draft_and_chain_filters_separate(page):
    page.fill("#email", "demo@example.cl")
    page.route("**/api/schedules", lambda route: route.fulfill(status=401), times=1)
    page.clock.fast_forward(15000)
    expect(page.locator("#login")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#login")).to_be_visible()
    other = {
        **MOVIE,
        "chain": "cinepolis",
        "url": "https://cinepolis.com/cl#angel",
        "cinema": "La Reina",
        "times": [["00:00", None, "Español"]],
    }
    page.route("**/api/schedules", lambda route: route.fulfill(json=[MOVIE, other]))
    page.fill("#password", "test")
    page.click("#signin button")
    expect(page.locator("#email")).to_have_value("demo@example.cl")
    expect(page.locator("#venues")).not_to_contain_text("La Reina")
    page.click("#close")
    expect(page.locator(".poster")).to_have_count(2)
    page.click("[data-chain=cinepolis]")
    page.click(".poster")
    expect(page.locator("#venues")).not_to_contain_text("Cine Norte")
    page.click("summary")
    expect(page.locator("#times")).to_contain_text("00:00 · Formato sin informar · Español")
    page.click("#save")
    expect(page.locator(".watch")).to_contain_text("Cinépolis")
    page.click("#logout")
    expect(page.locator("#login")).to_be_visible()
