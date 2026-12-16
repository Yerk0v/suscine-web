"""Check Cinemark date changes with a local fixture in real Chrome."""

from datetime import datetime, timedelta

from playwright.sync_api import Browser

from suscine.browser import MONTHS, PICKER_URL, SANTIAGO, movie_session

PICKER = """
<meta charset="utf-8">
<div>Estás viendo las películas del cine</div>
<div class="mui-24w7dq">Norte</div>
<a href="/pelicula/example"><h2>Example</h2></a>
"""
MOVIE = """
<div data-testid="session-filters">
    <button class="date-carousel-item" aria-selected="true">HOY</button>
    <button class="date-carousel-item" onclick="changeDay(this)">TOMORROW</button>
</div>
<div data-testid="sessions"><div>
    <h2>Horarios en Norte</h2>
    <p class="mui-1ag1kpk">2D</p><p class="mui-1xj2a7k">Doblada</p>
    <p class="showtime-card-item mui-aiec9m">16:00hs</p>
</div></div>
<script>
function changeDay(tab) {
    tab.previousElementSibling.setAttribute("aria-selected", "false");
    tab.setAttribute("aria-selected", "true");
    setTimeout(() => document.querySelector(".showtime-card-item").innerText = "19:30hs", 250);
}
</script>
"""


def test_two_dates_share_one_movie_navigation(monkeypatch):
    today = datetime.now(SANTIAGO).date()
    tomorrow = today + timedelta(days=1)
    movie = MOVIE.replace("TOMORROW", f"{tomorrow.day}/{MONTHS[tomorrow.month - 1]}")
    requests = []
    new_page = Browser.new_page

    def respond(route):
        requests.append(route.request.url)
        route.fulfill(content_type="text/html", body=PICKER if len(requests) == 1 else movie)

    def offline_page(browser, **kwargs):
        page = new_page(browser, **kwargs)
        page.route("**/*", respond)
        return page

    monkeypatch.setattr(Browser, "new_page", offline_page)
    with movie_session("Norte", "example", today) as read:
        for day, expected in [(today, "16:00"), (tomorrow, "19:30")]:
            result = read(day)
            assert result["capture_scope"] == {"cinema": "Norte", "date": str(day)}
            (row,) = result["movies"][0]["screenings"]
            assert (row["local_date"], row["local_time"]) == (str(day), expected)
    assert requests == [f"{PICKER_URL}?date={today}", "https://www.cinemark.cl/pelicula/example"]
