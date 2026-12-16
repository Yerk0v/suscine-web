"""Exercise the Cinépolis selectors in Chrome with no external requests."""

from datetime import date, datetime
from unittest.mock import patch

import pytest
from playwright.sync_api import sync_playwright

from suscine.cinepolis import HOME, read_schedule

# The active tab changes before the movie list. Keep the previous day visible
# briefly to catch accidental reads of stale times.
PAGE = """
<meta charset="utf-8">
<div id="primary-selector-container">
  <button>Horarios</button>
  <button><span id="selected">Elige tu cine</span></button>
  <input type="text">
  <button onclick="choose(this)">Norte Premium</button>
  <button onclick="choose(this)">Norte</button>
  <button onclick="apply()">Aplicar selección</button>
  <div class="mf-schedules-date-item mf-schedules-sm:bg-light-blue"><label>15 Dic</label></div>
  <div class="mf-schedules-date-item" onclick="tomorrow(this)"><label>16 Dic</label></div>
  <div id="movies-list-content">
    <div class="mf-locations-movie-card-horizontal" data-id="test"
         data-item_category2="2026-12-15T19:00:00" data-item_category4="2D">
      <img src="https://example.org/Tickets/Movies/icon.jpg">
      <img src="https://pimcore-content.cinepolis.com/assets/Chile/Tickets/Movies/Test/Es/720.jpg">
      <h2>Example</h2>
      <div id="north">
        <div class="mf-schedules-schedule-section">
          <div>
            <div><label>Subtitulada</label></div>
            <div class="mf-schedules-schedules-item">
              <img alt="icono de capacidad"><img alt="4DX"><img alt="3D">
              <label id="hour">19:00</label>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>
<script>
let choice;
function choose(button) { choice = button; }
function apply() {
    document.querySelector('#selected').textContent = choice.textContent;
    choice.remove();
    history.pushState(null, '', '?cinema=north');
}
function tomorrow(tab) {
    tab.previousElementSibling.classList.remove('mf-schedules-sm:bg-light-blue');
    tab.classList.add('mf-schedules-sm:bg-light-blue');
    setTimeout(() => {
        document.querySelector('[data-id]').dataset.item_category2 = '2026-12-16T00:00:00';
        document.querySelector('#hour').textContent = '00:00';
    }, 150);
}
</script>
"""


def test_multiple_dates_and_empty_venue_on_one_page():
    from suscine.cinepolis import EmptyListing, read_day, select_cinema

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.route("**/*", lambda route: route.abort())
        page.route(HOME, lambda route: route.fulfill(content_type="text/html", body=PAGE))
        source = select_cinema(page, "Norte")
        for day, hour in [(15, "19:00"), (16, "00:00")]:
            result = read_day(page, "Norte", source, date(2026, 12, day))
            assert result["movies"][0]["screenings"][0]["local_time"] == hour
        empty = PAGE.replace(
            'class="mf-schedules-date-item', 'hidden class="mf-schedules-date-item'
        )
        empty = empty.replace(
            '<div id="movies-list-content">',
            '<p>¡Ups! No encontramos funciones disponibles</p><div id="movies-list-content">',
        )
        page.route(HOME, lambda route: route.fulfill(content_type="text/html", body=empty))
        with pytest.raises(EmptyListing):
            select_cinema(page, "Norte")
        browser.close()


def test_cinema_selection_and_date_refresh():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.route("**/*", lambda route: route.abort())
        page.route(HOME, lambda route: route.fulfill(content_type="text/html", body=PAGE))
        result = read_schedule(page, "Norte", date(2026, 12, 16))
        assert result["capture_scope"]["cinema_id"] == "north"
        assert result["movies"][0]["poster_url"] == (
            "https://pimcore-content.cinepolis.com/assets/Chile/Tickets/Movies/Test/Es/720.jpg"
        )
        (row,) = result["movies"][0]["screenings"]
        assert row["local_time"] == "00:00"
        assert row["format"] == "4DX + 3D"
        with patch("suscine.cinepolis.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 16, 0, 10)
            automatic = read_schedule(page, "Norte", None)
            assert automatic["capture_scope"]["date"] == "2026-12-16"
        with pytest.raises(ValueError, match="unavailable"):
            read_schedule(page, "Norte", date(2026, 12, 17))
        browser.close()


def test_directory_reads_both_pickers_without_opening_schedules():
    from suscine.browser import PICKER_URL
    from suscine.venues import cinemark_names, cinepolis_names

    html = """
    <div id="primary-selector-container"><button>Horarios</button>
    <button>Elige tu cine</button></div>
    <button onclick="venues.hidden=false"><span class="mf-locations-flex-1">Sur</span></button>
    <section id="venues" hidden>
      <div>2 cines encontrados</div>
      <p class="mf-locations-font-bold">Sur</p>
      <p class="mf-locations-font-bold">Sur Premium</p>
      <button aria-label="Seleccionar otra ciudad" onclick="venues.hidden=true">Volver</button>
    </section>
    <div data-testid="remaining-theaters-container">
      <div data-testid="theater-item-clickable"><p>Cinemark Norte</p><p>City</p></div>
    </div>
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.route("**/*", lambda route: route.abort())
        for url in [HOME, PICKER_URL]:
            page.route(url, lambda route: route.fulfill(content_type="text/html", body=html))
        assert cinepolis_names(page) == ["Sur", "Sur Premium"]
        assert cinemark_names(page) == ["Cinemark Norte"]
        browser.close()
