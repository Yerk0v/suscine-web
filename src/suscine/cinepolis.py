"""Read one Cinépolis Chile cinema and day from the public Horarios view."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import partial
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error, Page, TimeoutError, sync_playwright

from suscine.browser import MONTHS, SANTIAGO, DateUnavailable, launch_browser, open_public_page
from suscine.limits import RequestBudget

HOME = "https://cinepolis.com/cl"
DATES = ".mf-schedules-date-item"
ACTIVE = DATES + '[class~="mf-schedules-sm:bg-light-blue"]'
CARD = ".mf-locations-movie-card-horizontal"
POSTER = re.compile(
    r"https://pimcore-content\.cinepolis\.com/assets/Chile/Tickets/Movies/"
    r"[A-Za-z0-9_-]+/Es/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)"
)

# Take one snapshot so a rerender cannot mix groups from different days.
# The card's category4 describes only one session. Read each time's own badges.
SNAPSHOT = """list => {
    const visible = e => e.checkVisibility();
    const cards = [...list.querySelectorAll('.mf-locations-movie-card-horizontal')];
    return {
        text: list.innerText,
        movies: cards.filter(visible).map(card => ({
            slug: card.dataset.id,
            title: card.querySelector('h2')?.innerText.trim(),
            stamp: card.dataset.item_category2,
            images: [...card.querySelectorAll('img[src*="/Tickets/Movies/"]')].map(img => img.src),
            groups: [...card.querySelectorAll('.mf-schedules-schedule-section > div')]
                .filter(visible).map(group => ({
                    cinema: group.parentElement.parentElement.id,
                    language: group.querySelector(':scope > :first-child label')?.innerText.trim(),
                    slots: [...group.querySelectorAll('.mf-schedules-schedules-item')]
                        .filter(visible).map(slot => ({
                            time: slot.innerText.trim(),
                            badges: [...slot.querySelectorAll('img')]
                                .filter(img => img.alt !== 'icono de capacidad')
                                .map(img => img.alt.trim())
                        }))
                }))
        }))
    };
}"""


def parse_movies(snapshot: dict, cinema: str, cinema_id: str, day: date) -> list[dict]:
    movies = []
    seen = set()
    hours = []
    for card in snapshot["movies"]:
        slug = card.get("slug")
        if not slug or slug in seen or not card.get("title"):
            raise ValueError("Missing or duplicate movie identity")
        seen.add(slug)
        if not card.get("stamp", "").startswith(day.isoformat() + "T"):
            raise ValueError(f"Cannot confirm the date for {slug}")
        rows = []
        for group in card["groups"]:
            language = group.get("language")
            if (
                group["cinema"] != cinema_id
                or language not in {"Español", "Original", "Subtitulada"}
                or not group["slots"]
            ):
                raise ValueError(f"Unverified cinema or language group for {slug}")
            for slot in group["slots"]:
                hour = slot["time"]
                badges = slot["badges"]
                if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", hour) or "" in badges:
                    raise ValueError(f"Unrecognized showtime for {slug}")
                hours.append(hour)
                rows.append(
                    {
                        "cinema": cinema,
                        "local_date": day.isoformat(),
                        "local_time": hour,
                        "timezone": SANTIAGO.key,
                        "language": language,
                        "format": " + ".join(badges) or None,
                        "availability": None,
                    }
                )
        if not rows:
            raise ValueError(f"No verified showtimes for {slug}")
        movie = {"slug": slug, "title": card["title"], "status": "observed", "screenings": rows}
        for image in card.get("images", []):
            if POSTER.fullmatch(image):
                movie["poster_url"] = image
                break
        movies.append(movie)
    visible = re.findall(r"(?m)^\s*(\d{1,2}:\d{2})\s*$", snapshot["text"])
    if not hours or hours != visible:
        raise ValueError(f"Cannot reconcile {len(hours)} parsed times with {len(visible)} visible")
    return movies


def first_listed_day(labels: list[str], today: date) -> date:
    """The date tabs omit the year. Movie timestamps verify the chosen year below."""
    candidates = []
    for label in labels:
        match = re.search(r"\b(\d{1,2})\s+([a-z]{3})$", label.strip(), re.I)
        if not match or match[2].upper() not in MONTHS:
            continue
        month = MONTHS.index(match[2].upper()) + 1
        number = int(match[1])
        year = today.year + int((month, number) < (today.month, today.day))
        try:
            candidates.append(date(year, month, number))
        except ValueError:
            continue
    if not candidates:
        raise ValueError("No recognizable Cinépolis dates")
    return min(candidates)


class EmptyListing(ValueError):
    """No date tabs were available. This is not a confirmed empty day."""


def select_cinema(page: Page, cinema: str) -> str:
    open_public_page(page, HOME)
    panel = page.locator("#primary-selector-container")
    # The initial schedule controls can load well after DOMContentLoaded.
    panel.get_by_text("Horarios", exact=True).click(timeout=25_000)
    panel.get_by_text("Elige tu cine", exact=True).click()
    page.locator('input[type="text"]:visible').fill(cinema)
    page.get_by_text(cinema, exact=True).filter(visible=True).click()
    page.get_by_text("Aplicar selección", exact=True).click()
    selected = panel.locator("button").get_by_text(cinema, exact=True).filter(visible=True)
    selected.wait_for()
    page.wait_for_url("**?cinema=*")
    source = page.url
    ids = parse_qs(urlsplit(source).query).get("cinema", [])
    if len(ids) != 1 or not ids[0] or "," in ids[0]:
        raise ValueError("Cannot confirm a single cinema")

    tabs = panel.locator(DATES).filter(visible=True)
    empty = panel.get_by_text("No encontramos funciones disponibles", exact=False).filter(
        visible=True
    )
    tabs.or_(empty).first.wait_for()
    if not tabs.count():
        raise EmptyListing("No date tabs available for this cinema")
    return source


def read_schedule(page: Page, cinema: str, day: date | None) -> dict:
    return read_day(page, cinema, select_cinema(page, cinema), day)


def read_day(page: Page, cinema: str, source: str, day: date | None) -> dict:
    panel = page.locator("#primary-selector-container")
    selected = panel.locator("button").get_by_text(cinema, exact=True).filter(visible=True)
    if page.url != source or not selected.is_visible():
        raise ValueError("Cinema changed before date selection")
    cinema_id = parse_qs(urlsplit(source).query)["cinema"][0]
    tabs = panel.locator(DATES).filter(visible=True)
    if day is None:
        day = first_listed_day(tabs.all_inner_texts(), datetime.now(SANTIAGO).date())
    label = re.compile(rf"^0?{day.day}\s+{MONTHS[day.month - 1]}$", re.I)
    target = tabs.filter(has=page.get_by_text(label))
    if target.count() != 1:
        offered = ", ".join(s.strip().split("\n")[-1] for s in tabs.all_inner_texts())
        raise DateUnavailable(f"Date {day} unavailable. Visible dates: {offered}")
    active = panel.locator(ACTIVE).filter(visible=True)
    if not target.and_(active).count():
        target.click()
    target.and_(active).wait_for()
    # Selection changes before the old movie cards disappear.
    page.wait_for_function(
        """([selector, day]) => {
            const cards = [...document.querySelectorAll(selector)].filter(e => e.checkVisibility());
            return cards.length && cards.every(c => c.dataset.item_category2?.startsWith(day));
        }""",
        arg=["#movies-list-content " + CARD, day.isoformat() + "T"],
    )
    snapshot = panel.locator("#movies-list-content").evaluate(SNAPSHOT)
    if (
        not selected.is_visible()
        or page.url != source
        or active.count() != 1
        or not target.and_(active).count()
    ):
        raise ValueError("Cinema or date changed during capture")
    movies = parse_movies(snapshot, cinema, cinema_id, day)
    return {
        "source_kind": "cinepolis",
        "source_url": source,
        "observed_at": datetime.now(UTC).isoformat(),
        "capture_scope": {"cinema": cinema, "cinema_id": cinema_id, "date": day.isoformat()},
        "movies": movies,
    }


class ScheduleTimeout(ValueError):
    """The visible schedule could not be verified in time."""


@contextmanager
def cinema_session(
    cinema: str, *, budget: RequestBudget | None = None
) -> Iterator[Callable[[date | None], dict]]:
    """Select a venue once and keep its page open across date checks."""
    try:
        with sync_playwright() as playwright:
            with launch_browser(playwright, headless=False) as browser:
                page = browser.new_page(
                    locale="es-CL",
                    timezone_id=SANTIAGO.key,
                    service_workers="block" if budget else "allow",
                )
                if budget:
                    budget.attach(page, "cinepolis.com")
                page.set_default_timeout(12000)
                source = select_cinema(page, cinema)
                yield partial(read_day, page, cinema, source)
    except TimeoutError as exc:
        raise ScheduleTimeout(f"Could not verify {cinema}: {exc.message[:240]}") from None
    except Error as exc:
        raise ValueError(f"Browser: {exc.message.splitlines()[0]}") from None


def collect(cinema: str, day: date | None) -> dict:
    if not cinema or (day is not None and day < datetime.now(SANTIAGO).date()):
        raise ValueError("Provide a cinema and a current or future Santiago date")
    with cinema_session(cinema) as read:
        return read(day)
