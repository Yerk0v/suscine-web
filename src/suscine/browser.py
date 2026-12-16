"""Read cinema schedules through Cinemark's public browser UI."""

import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from suscine.limits import AccessBlocked as AccessBlocked
from suscine.limits import (
    AccessChallenge,
    Forbidden,
    RateLimited,
    RequestBudget,
)
from suscine.rendered import ORIGIN, TIME, Picker, rendered_screenings

SANTIAGO = ZoneInfo("America/Santiago")
PICKER_URL = ORIGIN + "/which-movie"
DATE_TAB = '[data-testid="session-filters"] .date-carousel-item'
CINEMA_DRAWER = ".MuiDrawer-paper.MuiDrawer-paperAnchorRight"
CINEMA_APPLY_TEST_ID = "teather-appply-button"
PICKER_CINEMA = ".mui-24w7dq"
PICKER_CINEMA_LABEL = "Estás viendo las películas del cine"
NO_SHOWTIMES = "En este cine no tenemos funciones que cumplan con tu criterio de búsqueda."
MONTHS = "ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC".split()


class DateUnavailable(ValueError):
    """The selected venue does not list this day."""


class BrowserStartError(ValueError):
    """The configured browser could not start."""


def launch_browser(playwright, *, headless: bool):
    from playwright.sync_api import Error

    channel = os.environ.get("SUSCINE_BROWSER", "chrome")
    if channel not in {"chrome", "chromium"}:
        raise ValueError("SUSCINE_BROWSER must be chrome or chromium")
    try:
        return playwright.chromium.launch(channel=channel, headless=headless)
    except Error:
        raise BrowserStartError(
            f"Cannot start {channel} (headless={headless}). Check installation and display."
        ) from None


def open_public_page(page, url: str) -> None:
    response = page.goto(url, wait_until="domcontentloaded")
    if response is not None and response.status in (403, 429):
        error = Forbidden if response.status == 403 else RateLimited
        raise error(f"Navigation stopped at {url} ({response.status})")
    if response is None or response.status >= 400:
        status = response.status if response else "no response"
        raise ValueError(f"Navigation stopped at {url} ({status})")
    if re.search(r"just a moment|access denied|attention required", page.title(), re.I):
        raise AccessChallenge("The browser encountered an access challenge")
    if page.url.split("?", 1)[0].rstrip("/") != url.split("?", 1)[0].rstrip("/"):
        raise ValueError(f"Unexpected navigation from {url}")


def header_theater(page, cinema: str):
    return page.get_by_test_id("header-theater-name").and_(page.get_by_label(cinema, exact=True))


def select_picker_cinema(page, cinema: str) -> None:
    from playwright.sync_api import TimeoutError

    trigger = page.locator(PICKER_CINEMA).filter(visible=True)
    selected = trigger.filter(has_text=re.compile(rf"^\s*{re.escape(cinema)}\s*$"))
    label = page.get_by_text(PICKER_CINEMA_LABEL, exact=True).filter(visible=True)
    drawer = page.locator(CINEMA_DRAWER).filter(
        has=page.get_by_test_id("remaining-theaters-container"), visible=True
    )
    step = "find the cinema selector or open drawer"
    try:
        trigger.or_(drawer).first.wait_for(state="visible")
        if not drawer.is_visible() and not (label.is_visible() and selected.is_visible()):
            step = "open the cinema drawer"
            trigger.click()
        if drawer.is_visible() or not (label.is_visible() and selected.is_visible()):
            step = "wait for the cinema drawer and theater list to appear"
            drawer.wait_for(state="visible")
            step = f"select {cinema} from the theater list"
            option = drawer.get_by_test_id("remaining-theaters-container").get_by_text(
                cinema, exact=True
            )
            option.filter(visible=True).click()
            step = f"click Aplicar ({CINEMA_APPLY_TEST_ID})"
            page.get_by_test_id(CINEMA_APPLY_TEST_ID).filter(visible=True).click()
            step = "wait for the cinema drawer to close after Aplicar"
            drawer.wait_for(state="hidden")
        step = f"confirm {cinema} in the dated movie picker"
        selected.or_(header_theater(page, cinema).filter(visible=True)).first.wait_for(
            state="visible"
        )
    except TimeoutError:
        raise ValueError(f"Timed out trying to {step}") from None


@contextmanager
def movie_step(page, action: str, *, missing_date: bool = False) -> Iterator[None]:
    from playwright.sync_api import TimeoutError

    try:
        yield
    except TimeoutError:
        tabs = page.locator(DATE_TAB)
        dates = [" ".join(text.split()) for text in tabs.all_inner_texts()]
        styles = tabs.evaluate_all(
            """tabs => tabs.map(tab => [...tab.classList].find(c => c.startsWith('mui-')))"""
        )
        for index, style in enumerate(styles[: len(dates)]):
            if style:
                dates[index] += f" ({style})"
        offered = ", ".join(dates) or "no date tabs found"
        error = DateUnavailable if missing_date and dates else ValueError
        raise error(f"Timed out trying to {action}. Calendar: {offered}") from None


# Keep node references in the page so consecutive days can share identical times.
SCHEDULE_CHANGED = """({heading, message}) => {
    const visible = node => node.getClientRects().length > 0;
    function snapshot() {
        const panels = document.querySelectorAll('[data-testid="sessions"] > div');
        const panel = [...panels].find(el => visible(el) &&
            [...el.querySelectorAll('h2')].some(h => h.textContent.trim() === heading));
        const cards = panel
            ? [...panel.querySelectorAll('.showtime-card-item')].filter(visible) : [];
        const empty = [...document.querySelectorAll('.mui-17h4bc')]
            .find(el => visible(el) && el.textContent.trim() === message);
        return {cards, empty, text: cards.map(card => card.innerText).join("|")};
    }
    const before = snapshot();
    return () => {
        const after = snapshot();
        if (after.cards.length) {
            return !after.empty && (before.text !== after.text ||
                before.cards.every(card => !card.isConnected));
        }
        return Boolean(after.empty && after.empty !== before.empty);
    };
}"""


def select_date(page, day: date, cinema: str):
    today = datetime.now(SANTIAGO).date()
    if day < today:
        raise ValueError("The requested day has passed in Santiago")
    tabs = page.locator(DATE_TAB)
    # Around midnight Cinemark can display today's weekday and date instead of HOY.
    label = rf"(?<!\d)0?{day.day}/{MONTHS[day.month - 1]}\b"
    if day == today:
        label += r"|^\s*HOY\s*$"
    target = tabs.filter(has_text=re.compile(label, re.IGNORECASE))

    with movie_step(page, f"find {day} on the movie page", missing_date=True):
        target.wait_for(state="visible")
    active = page.locator('[aria-selected="true"], [aria-pressed="true"]')
    if not tabs.and_(active).count():
        # In the saved calendar HOY uses h3, while dated tabs use paragraphs.
        # Match the selected tab's container style independently of its text.
        active = active.or_(page.locator(".mui-14kdikd"))
    selected = target.and_(active)
    if not selected.is_visible():
        # A selected tab can update before the screening list finishes reloading.
        changed = page.evaluate_handle(
            SCHEDULE_CHANGED, {"heading": f"Horarios en {cinema}", "message": NO_SHOWTIMES}
        )
        try:
            with movie_step(page, f"click the date tab for {day}"):
                target.click()
            with movie_step(page, f"confirm the selected tab for {day}"):
                selected.wait_for(state="visible")
            with movie_step(page, f"verify a schedule refresh after selecting {day}"):
                page.wait_for_function("changed => changed()", arg=changed)
        finally:
            changed.dispose()
    if tabs.and_(active).count() != 1:
        raise ValueError(f"Could not identify one active date for {day}")
    return selected


def read_movie(page, movie, cinema: str, day: date) -> dict:
    heading = page.get_by_role("heading", name=f"Horarios en {cinema}", exact=True)
    header_name = header_theater(page, cinema)
    with movie_step(page, f"confirm {cinema} in the movie header or schedule"):
        heading.filter(visible=True).or_(header_name.filter(visible=True)).first.wait_for(
            state="visible"
        )
    selected_day = select_date(page, day, cinema)

    panel = (
        page.get_by_test_id("sessions").locator(":scope > div").filter(has=heading, visible=True)
    )
    cards = panel.locator(".showtime-card-item:visible")
    empty = page.get_by_text(NO_SHOWTIMES, exact=True).filter(visible=True)
    with movie_step(page, f"find showtimes or an explicit empty message for {cinema} on {day}"):
        cards.first.or_(empty).first.wait_for(state="visible")

    if not selected_day.is_visible():
        raise ValueError("Could not confirm the selected date on the movie page")
    if empty.is_visible() and not cards.first.is_visible():
        if not header_name.is_visible() and not heading.is_visible():
            raise ValueError("Could not confirm the cinema for the empty schedule")
        return {
            **movie,
            "screenings": [],
            "status": "no_screenings",
            "reason": "Película sin funciones para esa fecha y cine",
        }
    if panel.get_by_role("heading", name=re.compile(r"^Horarios en ")).count() != 1:
        raise ValueError("Could not isolate this cinema's schedule")
    with movie_step(page, f"read the schedule panel for {cinema} on {day}"):
        html = panel.evaluate("(element) => element.outerHTML")
        visible = cards.all_inner_texts()
    return schedule_result(movie, html, visible, cinema, day)


def schedule_result(movie: dict, html: str, visible: list[str], cinema: str, day: date) -> dict:
    rows = rendered_screenings(html, cinema, day) or []
    times = sorted(match[1] for text in visible if (match := TIME.fullmatch(text.strip())))
    result = {**movie, "visible_cards": len(visible), "parsed_rows": len(rows)}
    if not rows or len(times) != len(visible) or times != [row["local_time"] for row in rows]:
        return {
            **result,
            "status": "unknown",
            "screenings": None,
            "reason": f"Could not reconcile parsed rows with visible cards. Times read: {times}",
        }
    return {**result, "status": "observed", "screenings": rows}


def movie_candidates(page, slug: str | None, limit: int | None) -> list[dict]:
    picker = Picker()
    picker.feed(page.content())
    picker.close()
    movies = picker.movies
    if slug:
        url = f"{ORIGIN}/pelicula/{slug}"
        requested = next((movie for movie in movies if movie["url"] == url), None)
        if requested is None:
            # Applying the cinema can remove a movie from the picker.
            requested = {"url": url, "title": None, "duration_minutes": None}
        movies = [requested] + [movie for movie in movies if movie["url"] != url]
        return movies[: limit or 1]
    if not movies:
        raise ValueError("Could not read any titled movie cards from the picker")
    return movies[:limit]


@contextmanager
def picker_session(cinema: str, day: date, *, headless: bool, budget: RequestBudget | None = None):
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as playwright:
            browser = launch_browser(playwright, headless=headless)
            try:
                page = browser.new_page(
                    timezone_id=SANTIAGO.key, service_workers="block" if budget else "allow"
                )
                if budget:
                    budget.attach(page, "cinemark.cl")
                page.set_default_timeout(8_000)
                open_public_page(page, f"{PICKER_URL}?date={day.isoformat()}")
                select_picker_cinema(page, cinema)
                yield page
            finally:
                browser.close()
    except Error as exc:
        raise ValueError(f"Browser run stopped: {exc.message.splitlines()[0]}") from None


def open_movie(page, movie: dict) -> None:
    open_public_page(page, movie["url"])
    if movie["title"] is None:
        headings = page.locator("h1:visible").all_inner_texts()
        if len(headings) == 1:
            movie["title"] = headings[0].strip() or None


def capture(cinema: str, day: date, results: list[dict], source_url: str) -> dict:
    return {
        "source_url": source_url,
        "observed_at": datetime.now(UTC).isoformat(),
        "capture_scope": {"cinema": cinema, "date": day.isoformat()},
        "source_kind": "browser",
        "movies": results,
    }


@contextmanager
def movie_session(
    cinema: str, slug: str, first_day: date, *, budget: RequestBudget | None = None
) -> Iterator[Callable[[date], dict]]:
    """Keep one movie page open while the worker checks its date tabs."""
    with picker_session(cinema, first_day, headless=True, budget=budget) as page:
        movie = movie_candidates(page, slug, 1)[0]
        open_movie(page, movie)

        def read(day: date) -> dict:
            result = read_movie(page, movie, cinema, day)
            return capture(cinema, day, [result], movie["url"])

        yield read


def collect_schedule(
    cinema: str, limit: int | None, day: date, slug: str | None = None, *, headless: bool = False
) -> dict:
    from playwright.sync_api import TimeoutError

    results = []
    with picker_session(cinema, day, headless=headless) as page:
        if not slug or (limit and limit > 1):
            try:
                page.locator('a[href*="/pelicula/"]').first.wait_for(state="visible")
            except TimeoutError:
                if not slug:
                    raise ValueError("No movie links appeared in the picker") from None
        movies = movie_candidates(page, slug, limit)
        for index, movie in enumerate(movies):
            open_movie(page, movie)
            name = movie["title"] or slug
            if not headless:
                print(f"[{index + 1}/{len(movies)}] {name}", file=sys.stderr)
            try:
                results.append(read_movie(page, movie, cinema, day))
            except (TimeoutError, ValueError) as exc:
                reason = (
                    "Movie page timed out outside the schedule checks"
                    if isinstance(exc, TimeoutError)
                    else str(exc)
                )
                results.append({**movie, "screenings": None, "status": "unknown", "reason": reason})
    return capture(cinema, day, results, f"{PICKER_URL}?date={day.isoformat()}")
