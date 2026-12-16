from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import Error, TimeoutError

from suscine.browser import (
    CINEMA_DRAWER,
    NO_SHOWTIMES,
    PICKER_CINEMA,
    PICKER_CINEMA_LABEL,
    SANTIAGO,
    AccessChallenge,
    BrowserStartError,
    DateUnavailable,
    Forbidden,
    RateLimited,
    collect_schedule,
    launch_browser,
    movie_candidates,
    open_public_page,
    read_movie,
    schedule_result,
    select_date,
    select_picker_cinema,
)

CINEMA = "Cinemark Alto Las Condes"
DAY = date(2026, 12, 23)


@pytest.fixture
def picker_page():
    page = MagicMock()
    page.url = "https://www.cinemark.cl/which-movie?date=2026-12-23"
    drawer = MagicMock()
    trigger = MagicMock()
    selected = trigger.filter.return_value
    selected.is_visible.return_value = False
    page.locator.side_effect = lambda selector: {
        PICKER_CINEMA: MagicMock(filter=MagicMock(return_value=trigger)),
        CINEMA_DRAWER: MagicMock(filter=MagicMock(return_value=drawer)),
    }[selector]
    drawer.is_visible.return_value = False
    return page, drawer, trigger


def test_picker_selects_exact_option_inside_container_then_applies(picker_page):
    page, drawer, trigger = picker_page
    select_picker_cinema(page, CINEMA)
    option = drawer.get_by_test_id.return_value.get_by_text.return_value.filter.return_value
    apply = page.get_by_test_id.return_value.filter.return_value
    drawer.get_by_test_id.assert_called_with("remaining-theaters-container")
    drawer.get_by_test_id.return_value.get_by_text.assert_called_once_with(CINEMA, exact=True)
    page.get_by_test_id.assert_any_call("teather-appply-button")
    trigger.click.assert_called_once_with()
    option.click.assert_called_once_with()
    apply.click.assert_called_once_with()
    drawer.wait_for.assert_called_with(state="hidden")
    page.get_by_text.assert_called_with(PICKER_CINEMA_LABEL, exact=True)


def test_picker_confirms_exact_cinema_through_picker_or_accessible_header(picker_page):
    page, _, trigger = picker_page
    select_picker_cinema(page, CINEMA)
    header = page.get_by_test_id.return_value.and_
    page.get_by_test_id.assert_any_call("header-theater-name")
    page.get_by_label.assert_called_once_with(CINEMA, exact=True)
    header.assert_called_once_with(page.get_by_label.return_value)
    selected = trigger.filter.return_value
    selected.or_.assert_called_once_with(header.return_value.filter.return_value)
    selected.or_.return_value.first.wait_for.assert_called_once_with(state="visible")
    page.get_by_text.return_value.filter.return_value.wait_for.assert_not_called()


def test_picker_identifies_apply_timeout(picker_page):
    page, _, _ = picker_page
    apply = page.get_by_test_id.return_value.filter.return_value
    apply.click.side_effect = TimeoutError("Button never became clickable")
    with pytest.raises(ValueError, match="click Aplicar .*teather-appply-button"):
        select_picker_cinema(page, CINEMA)


def test_picker_can_drop_date_after_applying_cinema(picker_page):
    page, _, _ = picker_page
    page.url = "https://www.cinemark.cl/which-movie"
    select_picker_cinema(page, CINEMA)


def test_missing_day_reports_calendar_without_claiming_empty_schedule():
    page = MagicMock()
    tabs = page.locator.return_value
    tabs.filter.return_value.wait_for.side_effect = TimeoutError("Missing day")
    tabs.all_inner_texts.return_value = ["HOY", "LUN\n14/DIC"]
    day = datetime.now(SANTIAGO).date() + timedelta(days=10)
    with pytest.raises(DateUnavailable, match=f"{day}.*HOY, LUN 14/DIC"):
        select_date(page, day, CINEMA)
    tabs.filter.return_value.click.assert_not_called()


def test_explicit_no_functions_is_empty_after_scope_confirmation(monkeypatch):
    page = MagicMock()
    confirmed_day = MagicMock()
    confirmed_day.is_visible.return_value = True
    monkeypatch.setattr("suscine.browser.select_date", lambda *_: confirmed_day)
    panel = page.get_by_test_id.return_value.locator.return_value.filter.return_value
    panel.locator.return_value.first.is_visible.return_value = False
    empty = page.get_by_text.return_value.filter.return_value
    empty.is_visible.return_value = True
    result = read_movie(page, {"title": "Example Movie"}, CINEMA, DAY)
    page.get_by_text.assert_called_once_with(NO_SHOWTIMES, exact=True)
    assert result["status"] == "no_screenings"
    assert result["screenings"] == []
    confirmed_day.is_visible.return_value = False
    with pytest.raises(ValueError, match="selected date"):
        read_movie(page, {"title": "Example Movie"}, CINEMA, DAY)


def test_changing_date_waits_for_schedule_refresh():
    page = MagicMock()
    target = page.locator.return_value.filter.return_value
    page.locator.return_value.and_.return_value.count.side_effect = [0, 1]
    selected = target.and_.return_value
    selected.is_visible.return_value = False
    tomorrow = datetime.now(SANTIAGO).date() + timedelta(days=1)
    assert select_date(page, tomorrow, CINEMA) is selected
    target.click.assert_called_once_with()
    selected.wait_for.assert_called_once_with(state="visible")
    page.wait_for_function.assert_called_once()
    assert page.evaluate_handle.call_args.args[1]["heading"] == f"Horarios en {CINEMA}"
    changed = page.evaluate_handle.return_value
    assert page.wait_for_function.call_args.kwargs["arg"] is changed
    changed.dispose.assert_called_once_with()


def test_single_movie_missing_from_picker_still_has_a_direct_lookup():
    page = MagicMock()
    page.content.return_value = "<main></main>"
    movies = movie_candidates(page, "avengers-doomsday", None)
    assert len(movies) == 1
    assert movies[0]["url"] == "https://www.cinemark.cl/pelicula/avengers-doomsday"
    assert movies[0]["title"] is None


def test_four_movie_batch_keeps_results_independent(monkeypatch):
    playwright = MagicMock()
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: playwright)
    browser = playwright.__enter__.return_value.chromium.launch.return_value
    page = browser.new_page.return_value
    page.content.return_value = "".join(
        f'<a href="/pelicula/{slug}"><h2>{slug}</h2></a>'
        for slug in ["one", "two", "target", "three", "four"]
    )
    monkeypatch.setattr("suscine.browser.open_public_page", MagicMock())
    monkeypatch.setattr("suscine.browser.select_picker_cinema", MagicMock())
    read = MagicMock(
        side_effect=[
            ValueError("Missing date"),
            {"status": "observed", "screenings": [{"local_time": "16:10"}]},
            {"status": "no_screenings", "screenings": []},
            TimeoutError("Calendar timeout"),
        ]
    )
    monkeypatch.setattr("suscine.browser.read_movie", read)
    result = collect_schedule(CINEMA, 4, DAY, "target")
    assert [call.args[1]["title"] for call in read.call_args_list] == [
        "target",
        "one",
        "two",
        "three",
    ]
    assert all(call.args[2:] == (CINEMA, DAY) for call in read.call_args_list)
    assert [movie["screenings"] for movie in result["movies"]] == [
        None,
        [{"local_time": "16:10"}],
        [],
        None,
    ]


def test_movie_cinema_timeout_includes_calendar():
    page = MagicMock()
    heading = page.get_by_role.return_value.filter.return_value
    heading.or_.return_value.first.wait_for.side_effect = TimeoutError("No header")
    page.locator.return_value.all_inner_texts.return_value = ["HOY", "MIÉ\n23/DIC"]
    with pytest.raises(ValueError, match="confirm Cinemark Alto Las Condes.*MIÉ 23/DIC"):
        read_movie(page, {}, CINEMA, DAY)


def test_unchanged_schedule_reports_refresh_timeout():
    page = MagicMock()
    target = page.locator.return_value.filter.return_value
    target.and_.return_value.is_visible.return_value = False
    page.wait_for_function.side_effect = TimeoutError("Unchanged")
    tomorrow = datetime.now(SANTIAGO).date() + timedelta(days=1)
    with pytest.raises(ValueError, match=f"schedule refresh after selecting {tomorrow}"):
        select_date(page, tomorrow, CINEMA)
    page.evaluate_handle.return_value.dispose.assert_called_once_with()


def test_calendar_accepts_selected_style_without_a_heading():
    page = MagicMock()
    tabs = page.locator.return_value
    tabs.and_.return_value.count.side_effect = [0, 1]
    target = tabs.filter.return_value
    selected = select_date(page, datetime.now(SANTIAGO).date(), CINEMA)
    page.locator.assert_any_call(".mui-14kdikd")
    target.and_.assert_called_once_with(tabs.or_.return_value)
    assert selected is target.and_.return_value
    target.click.assert_not_called()


def test_calendar_rejects_ambiguous_selected_styles():
    page = MagicMock()
    page.locator.return_value.and_.return_value.count.side_effect = [0, 2]
    with pytest.raises(ValueError, match="one active date"):
        select_date(page, datetime.now(SANTIAGO).date(), CINEMA)


def test_grouped_times_and_duplicate_hours_across_formats():
    html = """
    <section>
      <div><p class="mui-1ag1kpk">2D</p><p class="mui-1xj2a7k">Doblada</p>
        <div><p class="mui-aiec9m">19:30hs</p><p class="mui-aiec9m">16:00hs</p></div>
      </div>
      <div><p class="mui-1ag1kpk">3D</p><p class="mui-1xj2a7k">Subtitulada</p>
        <p class="mui-aiec9m">19:30hs</p>
      </div>
    </section>
    """
    cards = ["19:30hs", "16:00hs", "19:30hs"]
    result = schedule_result({}, html, cards, CINEMA, DAY)
    assert result["status"] == "observed"
    assert [(row["local_time"], row["format"]) for row in result["screenings"]] == [
        ("16:00", "2D"),
        ("19:30", "2D"),
        ("19:30", "3D"),
    ]
    for visible in [cards + ["20:00hs"], ["18:00hs", "16:00hs", "19:30hs"]]:
        result = schedule_result({}, html, visible, CINEMA, DAY)
        assert result["status"] == "unknown"
        assert result["screenings"] is None
        assert result["visible_cards"] == len(visible)
        assert result["parsed_rows"] == 3


def test_midnight_calendar_accepts_explicit_today_and_hoy(monkeypatch):
    clock = MagicMock()
    clock.now.return_value.date.return_value = date(2026, 12, 14)
    monkeypatch.setattr("suscine.browser.datetime", clock)
    page = MagicMock()
    tabs = page.locator.return_value
    tabs.and_.return_value.count.return_value = 1
    select_date(page, date(2026, 12, 14), CINEMA)
    today = tabs.filter.call_args.kwargs["has_text"]
    assert today.search("HOY")
    assert today.search("LUN 14/DIC")
    assert today.search("LUN14/DIC")
    assert not today.search("MAR 15/DIC")
    select_date(page, date(2026, 12, 15), CINEMA)
    tomorrow = tabs.filter.call_args.kwargs["has_text"]
    assert tomorrow.search("MAR 15/DIC")
    assert not tomorrow.search("HOY")


@pytest.mark.parametrize(
    ("status", "title", "error"),
    [(403, "", Forbidden), (429, "", RateLimited), (200, "Just a moment...", AccessChallenge)],
)
def test_block_diagnostics(status, title, error):
    page = MagicMock()
    page.url = "https://cinepolis.com/cl"
    page.goto.return_value.status = status
    page.title.return_value = title
    with pytest.raises(error):
        open_public_page(page, page.url)
    page.goto.assert_called_once()


def test_browser_channel_and_startup_error(monkeypatch):
    playwright = MagicMock()
    launch = playwright.chromium.launch
    monkeypatch.delenv("SUSCINE_BROWSER", raising=False)
    launch_browser(playwright, headless=False)
    launch.assert_called_once_with(channel="chrome", headless=False)
    monkeypatch.setenv("SUSCINE_BROWSER", "chromium")
    launch_browser(playwright, headless=True)
    launch.assert_called_with(channel="chromium", headless=True)
    launch.side_effect = Error("internal details")
    with pytest.raises(BrowserStartError, match="Cannot start chromium"):
        launch_browser(playwright, headless=False)
    monkeypatch.setenv("SUSCINE_BROWSER", "invalid")
    with pytest.raises(ValueError, match="SUSCINE_BROWSER"):
        launch_browser(playwright, headless=False)
