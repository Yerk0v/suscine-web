"""Run explicitly with uv run pytest -q tests/viewer_chrome.py on a Chrome host."""

from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from suscine.server import local_server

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
def viewer(tmp_path):
    with local_server(tmp_path / "test.db", 0, None, []) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def page(viewer):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 320, "height": 568}, locale="es-CL")
        page.route("**/cartelera.json", lambda route: route.fulfill(json=[MOVIE]))
        page.set_default_timeout(2500)
        page.clock.install()
        page.goto(viewer)
        page.fill("#search", "angel")
        page.click(".poster")
        yield page
        browser.close()


def test_edit_all_cinemas_and_validate_inclusive_range(page):
    page.click("#save")
    expect(page.locator("#email:invalid")).to_have_count(1)
    page.fill("#email", "demo@example.cl")
    page.click("#save")
    page.get_by_role("button", name="Editar", exact=True).click()
    page.click("#venueSummary")
    all_cinemas = page.get_by_label("Todos", exact=True)
    expect(all_cinemas).to_have_count(1)
    all_cinemas.uncheck()
    save = page.locator("#save")
    expect(save).to_be_disabled()
    all_cinemas.check()
    page.click("#done")
    page.get_by_text("Rango", exact=True).click()
    expect(page.locator("#end")).to_have_value("2026-12-15")
    expect(save).to_be_enabled()
    for invalid in ["", "2026-12-14", "2026-12-28"]:
        page.fill("#end", invalid)
        expect(save).to_be_disabled()
    page.fill("#end", "2026-12-27")
    with page.expect_response(lambda r: r.request.method == "PUT") as response:
        save.click()
    assert response.value.status == 200
    expect(page.locator(".watch")).to_have_count(1)


def test_refresh_recovers_and_updates_filters_without_resetting_draft(page):
    page.click("#schedule summary")
    page.fill("#email", "demo@example.cl")
    page.select_option("#language", "Doblada")
    page.click("#venueSummary")
    page.get_by_label("Cine Norte").check()
    page.route("**/cartelera.json", lambda route: route.fulfill(status=503))
    page.clock.fast_forward(15000)
    expect(page.locator("#status")).to_contain_text("No pudimos actualizar")
    expect(page.locator("#times")).to_contain_text("18:00")

    updated = {**MOVIE, "times": [["19:00", "2D", "Doblada"]]}
    other = {**MOVIE, "cinema": "Cine Sur", "times": [["20:00", "XD 3D", "Doblada"]]}
    page.route("**/cartelera.json", lambda route: route.fulfill(json=[updated, other]))
    page.clock.fast_forward(15000)
    expect(page.locator("#status")).to_be_empty()
    expect(page.locator("#email")).to_have_value("demo@example.cl")
    expect(page.locator("#language")).to_have_value("Doblada")
    expect(page.get_by_label("Cine Norte")).to_be_checked()
    expect(page.locator("#times b")).to_have_text(["19:00"])
    page.get_by_label("Cine Sur").check()
    page.select_option("#format", "XD 3D")
    expect(page.locator("#times b")).to_have_text(["20:00"])


def test_public_viewer_keeps_draft_and_chain_filters_separate(page):
    expect(page.locator('input[type="password"]')).to_have_count(0)
    page.fill("#email", "demo@example.cl")
    other = {
        **MOVIE,
        "chain": "cinepolis",
        "url": "https://cinepolis.com/cl#angel",
        "cinema": "La Reina",
        "times": [["00:00", None, "Español"]],
    }
    page.route("**/cartelera.json", lambda route: route.fulfill(json=[MOVIE, other]))
    page.clock.fast_forward(15000)
    expect(page.locator("#chains")).to_be_visible()
    expect(page.locator("#email")).to_have_value("demo@example.cl")
    expect(page.locator("#venues")).not_to_contain_text("La Reina")
    page.click("#close")
    expect(page.locator(".poster")).to_have_count(2)
    page.click("[data-chain=cinepolis]")
    page.click(".poster")
    page.fill("#email", "demo@example.cl")
    expect(page.locator("#venues")).not_to_contain_text("Cine Norte")
    page.click("#schedule summary")
    expect(page.locator("#times")).to_contain_text("00:00 · Formato sin informar · Español")
    page.click("#save")
    expect(page.locator(".watch")).to_contain_text("Cinépolis")


def test_search_and_manage_from_another_browser(page, viewer):
    records = [{**MOVIE, "cinema": f"Cine Ñuñoa {i:02}"} for i in range(18)]
    page.route("**/cartelera.json", lambda route: route.fulfill(json=records))
    page.clock.fast_forward(15000)
    page.click("#venueSummary")
    page.fill("#venueSearch", "nunoa 15")
    expect(page.locator("#venues label:visible")).to_have_count(1)
    page.get_by_label("Cine Ñuñoa 15").check()
    page.fill("#venueSearch", "07")
    page.get_by_label("Cine Ñuñoa 07").check()
    page.click("#done")
    expect(page.locator("#venueSummary")).to_contain_text("2 cines")
    page.fill("#email", "demo@example.cl")
    page.click("#save")
    expect(page.locator(".watch")).to_contain_text("Ñuñoa 15")
    page.reload()
    page.click("#saved")
    expect(page.locator(".watch")).to_contain_text("Ñuñoa 07")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.click(".link")
    expect(page.locator("#notice")).to_contain_text("copiado")
    link = page.evaluate("navigator.clipboard.readText()")
    assert link.startswith(viewer + "#alerta=")
    other = page.context.browser.new_page()
    other.route("**/cartelera.json", lambda route: route.fulfill(json=records))
    other.goto(viewer)
    other.click("#saved")
    expect(other.locator(".watch")).to_have_count(0)
    other.goto(link)
    expect(other.locator(".watch")).to_have_count(1)
    other.get_by_text("Cancelar alerta").click()
    expect(other.locator(".watch")).to_have_count(0)
    page.reload()
    page.click("#saved")
    expect(page.locator("#alerts")).to_contain_text("Aún no")
    other.close()


def test_confirm_and_cancel_by_email(tmp_path):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import Mock

    from suscine.notify import notify
    from suscine.storage import save_capture

    mail = Mock()
    database = tmp_path / "test.db"
    day = datetime.now(UTC).date() + timedelta(days=2)

    def capture(*hours):
        rows = [
            dict(
                cinema=MOVIE["cinema"],
                local_date=str(day),
                local_time=hour,
                timezone="America/Santiago",
                language="Doblada",
                format="2D",
            )
            for hour in hours
        ]
        movie = dict(title=MOVIE["title"], status="observed", screenings=rows)
        save_capture(database, MOVIE["cinema"], day, datetime.now(UTC), {MOVIE["url"]: movie})

    capture("15:00")
    with local_server(tmp_path / "test.db", 0, None, [], mail) as server, sync_playwright() as pw:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page()
            page.set_default_timeout(3500)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.click(".poster")
            page.fill("#email", "demo@example.cl")
            page.click("#save")
            expect(page.locator(".watch")).to_contain_text("Pendiente")
            body = mail.send.call_args.args[2]
            link = next(line for line in body.splitlines() if "&confirmar=" in line)
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(link)
            expect(page.locator(".watch")).to_contain_text("Correo confirmado")
            assert "#" not in page.url
            page.get_by_role("button", name="Editar", exact=True).click()
            assert not page.locator("#email").is_editable()
            page.click("#close")
            capture("15:00", "19:00", "21:00")
            assert notify(database, server.server_port, mail) == 1
            assert notify(database, server.server_port, mail) == 0
            page.goto("about:blank")
            page.set_content(mail.send.call_args.kwargs["html"])
            expect(page.locator("body")).to_contain_text("2 nuevas funciones")
            expect(page.locator("body")).to_contain_text("19:00 · 21:00")
            page.set_viewport_size({"width": 360, "height": 760})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_text("Editar o cancelar mi alerta").click()
            expect(page.locator(".watch")).to_have_count(1)
            page.get_by_role("button", name="Cancelar alerta").click()
            expect(page.locator(".watch")).to_have_count(0)
            browser.close()
        finally:
            server.shutdown()
            thread.join()


def test_paused_chain_keeps_cancellation_available(tmp_path, monkeypatch):
    from suscine.repository import repository_for
    from suscine.subscriptions import Subscription

    store = repository_for(tmp_path / "alerts.db")
    watch = Subscription.model_validate(
        {
            "email": "demo@example.cl",
            "chain": "cinepolis",
            "title": "Ejemplo",
            "url": "https://cinepolis.com/cl#ejemplo",
            "mode": "any",
            "from": "",
            "to": "",
            "language": "",
            "format": "",
            "cinemas": [""],
        }
    )
    token = store.change_alert("POST", "", watch)["token"]
    monkeypatch.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
    with local_server(store, 0, None, []) as server, sync_playwright() as playwright:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with playwright.chromium.launch(channel="chrome") as browser:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/#alerta={token}")
                expect(page.locator(".watch")).to_contain_text("Alertas en pausa")
                expect(page.get_by_text("Editar", exact=True)).to_have_count(0)
                page.get_by_text("Cancelar alerta").click()
                expect(page.locator(".watch")).to_have_count(0)
                assert store.change_alert("GET", token, None) is None
        finally:
            server.shutdown()
            thread.join()


def test_cloud_catalog_pauses_and_resumes(page, viewer):
    from suscine.server import render_page

    page.route(
        viewer, lambda route: route.fulfill(content_type="text/html", body=render_page(cloud=True))
    )
    requests = []

    def catalog(route):
        requests.append(route.request.headers.get("if-none-match"))
        if len(requests) == 1:
            route.fulfill(json=[MOVIE], headers={"ETag": '"current"'})
        else:
            route.fulfill(status=304)

    page.route("**/cartelera.json", catalog)
    page.goto(viewer)
    expect(page.locator(".poster")).to_have_count(1)
    page.clock.fast_forward(290_000)
    assert requests == [None]
    with page.expect_response("**/cartelera.json"):
        page.clock.fast_forward(10_000)
    page.wait_for_function("!refreshing")

    def visibility(hidden):
        page.evaluate(
            """hidden => {
            Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
            document.dispatchEvent(new Event('visibilitychange'));
        }""",
            hidden,
        )

    visibility(True)
    page.clock.fast_forward(900_000)
    assert requests == [None, '"current"']
    with page.expect_response("**/cartelera.json"):
        visibility(False)
    page.wait_for_function("!refreshing")
    with page.expect_response("**/cartelera.json"):
        page.clock.fast_forward(300_000)
    assert requests == [None, '"current"', '"current"', '"current"']


def test_cloud_catalog_without_mail(tmp_path):
    from wsgiref.simple_server import make_server

    from suscine.server import cloud_app

    server = make_server("127.0.0.1", 0, cloud_app(tmp_path / "test.db", []))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 320, "height": 568}, locale="es-CL")
            page.route("**/cartelera.json", lambda route: route.fulfill(json=[MOVIE]))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.click(".poster", timeout=5000)
            expect(page.locator("#email")).to_be_hidden()
            expect(page.locator("#save")).to_be_hidden()
            expect(page.locator("#times")).to_contain_text("18:00")
            expect(page.locator("#mailHint")).to_contain_text("en pausa")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
