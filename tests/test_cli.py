import json
import sys

import httpx

from suscine.cli import ORIGIN, main, parse_page


def test_verified_homepage_shape_exports_catalog_with_unknown_screenings(monkeypatch, tmp_path):
    html = """
    <script type="application/ld+json">
    {"@type":"ItemList","itemListElement":[{"@type":"ListItem","item":{
      "@type":"Movie","name":"Example Film","url":"/pelicula/example-film"}}]}
    </script>"""
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            text=html,
            headers={"Content-Type": "text/html; charset=utf-8"},
        )

    monkeypatch.setattr(httpx, "get", get)
    output = tmp_path / "movies.json"
    monkeypatch.setattr(sys, "argv", ["suscine", "-o", str(output)])
    assert main() == 0
    assert urls == [ORIGIN + "/"]
    payload = json.loads(output.read_text())
    assert payload["movies"] == [
        {"title": "Example Film", "url": ORIGIN + "/pelicula/example-film"}
    ]
    assert payload["screenings"] is None


def test_explicit_screening_event_keeps_the_offset():
    url = ORIGIN + "/pelicula/example-film"
    result = parse_page(
        """
    <h1>Example Film</h1>
    <script type="application/ld+json">
    {"@type":"ScreeningEvent","name":"Example Film",
     "location":{"name":"Example Cinema"},"startDate":"2026-12-20T21:00:00-03:00"}
    </script>""",
        url,
    )
    assert result["page_title"] == "Example Film"
    assert result["screenings"] == [
        {
            "title": "Example Film",
            "cinema": "Example Cinema",
            "starts_at": "2026-12-20T21:00:00-03:00",
            "source_url": url,
        }
    ]


def test_http_error_leaves_existing_json_intact(monkeypatch, tmp_path, capsys):
    url = ORIGIN + "/pelicula/example-film"
    output = tmp_path / "movie.json"
    output.write_text('{"previous": true}')
    monkeypatch.setattr(
        httpx, "get", lambda *args, **kwargs: httpx.Response(502, request=httpx.Request("GET", url))
    )
    monkeypatch.setattr(sys, "argv", ["suscine", "--movie", "example-film", "-o", str(output)])
    assert main() == 1
    assert "502" in capsys.readouterr().err
    assert json.loads(output.read_text()) == {"previous": True}


def test_picker_keeps_duration_on_the_correct_movie(monkeypatch, capsys):
    url = ORIGIN + "/which-movie"
    html = """
    <a href="/pelicula/example-film"><span>1h 49m</span><h3>Example <b>Film</b></h3></a>
    <a href="/pelicula/unknown"><h3>Unknown Duration</h3></a>
    <a href="/cines"><h3>Cinemas</h3></a>
    """

    def get(request_url, **kwargs):
        assert request_url == url
        return httpx.Response(
            200, text=html, request=httpx.Request("GET", url), headers={"Content-Type": "text/html"}
        )

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(sys, "argv", ["suscine", "--picker"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["movies"] == [
        {
            "title": "Example Film",
            "url": ORIGIN + "/pelicula/example-film",
            "duration_minutes": 109,
        },
        {
            "title": "Unknown Duration",
            "url": ORIGIN + "/pelicula/unknown",
            "duration_minutes": None,
        },
    ]


def test_rendered_schedule_filters_ui_text_and_keeps_rows_separate(monkeypatch, tmp_path, capsys):
    path = tmp_path / "schedule.html"
    path.write_text("""
    <div>Disponibilidad de butacas Alta Media Baja Lleno</div>
    <div class="MuiBox-root mui-13wu688">
      <div><p class="MuiTypography-root mui-1ag1kpk">2D</p>
      <span>+</span><p class="mui-1xj2a7k">· Doblada</p>
      <button><p class="MuiTypography-root mui-aiec9m">16:10hs</p></button></div>
      <div><p class="mui-1ag1kpk">3D</p>
      <p class="mui-1xj2a7k">Subtitulada</p>
      <button><p class="mui-aiec9m">16:50hs</p></button></div>
    </div>
    """)
    monkeypatch.delattr(httpx, "get")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "suscine",
            "--movie",
            "hechizo-bienvenidos-a-hexe",
            "--rendered-html",
            str(path),
            "--cinema",
            "Cinemark Alto Las Condes",
            "--date",
            "2026-12-13",
        ],
    )
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["source_kind"] == "rendered_html"
    assert result["capture_scope"]["date"] == "2026-12-13"
    assert [(r["local_time"], r["format"], r["language"]) for r in result["screenings"]] == [
        ("16:10", "2D", "Doblada"),
        ("16:50", "3D", "Subtitulada"),
    ]
    assert all(r["availability"] is None for r in result["screenings"])


def test_unknown_rendered_markup_does_not_claim_empty_schedule():
    from datetime import date

    from suscine.rendered import rendered_screenings

    assert rendered_screenings("<p>16:10hs</p>", "Example Cinema", date(2026, 12, 13)) is None


def test_browser_batch_passes_cinema_and_limit_to_collector(monkeypatch, capsys):
    def collect(cinema, limit, day, slug):
        assert (cinema, limit) == ("Cinemark Alto Las Condes", 2)
        assert day.isoformat() == "2099-12-23"
        assert slug == "avengers-doomsday"
        return {
            "movies": [
                {"title": "First", "status": "observed", "screenings": [{"local_time": "16:50"}]},
                {"title": "Second", "status": "unknown", "screenings": None},
            ]
        }

    monkeypatch.setattr("suscine.cli.collect_schedule", collect)
    monkeypatch.delattr(httpx, "get")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "suscine",
            "--browser",
            "--date",
            "2099-12-23",
            "--movie",
            "avengers-doomsday",
            "--limit",
            "2",
            "--cinema",
            "Cinemark Alto Las Condes",
        ],
    )
    assert main() == 0
    output = capsys.readouterr()
    assert "collection=partial confirmed=1/2 showtimes=1" in output.err
    movies = json.loads(output.out)["movies"]
    assert [movie["title"] for movie in movies] == ["First", "Second"]
    assert movies[1]["screenings"] is None


def test_picker_associates_only_validated_poster_links():
    from suscine.rendered import Picker

    picker = Picker()
    prefix = "/_next/image?url=https%3A%2F%2Fcdn.cinemark.cl%2Fcontent%2Fposters%2F"
    picker.feed(f"""
        <a href="/pelicula/first"><img src="/icon.png">
        <img srcset="{prefix}HO123.jpg&amp;w=640&amp;q=75 640w,
        {prefix}HO123.jpg&amp;w=3840&amp;q=75 3840w">
        <h3>First</h3></a>
        <a href="/pelicula/second"><img src="https://cdn.cinemark.cl/content/posters/HO456.jpg">
        <h3>Second</h3></a>
        <a href="/pelicula/third"><img src="/_next/image?url=https://example.org/a.jpg&w=640&q=75">
        <h3>Third</h3></a>
    """)
    picker.close()
    first, second, third = picker.movies
    assert first["poster_url"].startswith(ORIGIN + "/_next/image?")
    assert first["poster_url"].endswith("HO123.jpg&w=640&q=75")
    assert second["poster_url"] == "https://cdn.cinemark.cl/content/posters/HO456.jpg"
    assert "poster_url" not in third


def test_discovery_skips_cinemark_and_preserves_cache(tmp_path, monkeypatch):
    from unittest.mock import MagicMock, Mock

    from suscine import venues

    cache = tmp_path / "cinemark.venues.json"
    cache.write_text('["Saved"]')
    monkeypatch.setattr(venues, "sync_playwright", MagicMock())
    monkeypatch.setattr(venues, "launch_browser", MagicMock())
    monkeypatch.setattr(venues, "cinepolis_names", lambda page: ["La Reina"])
    monkeypatch.setattr(venues, "cinemark_names", Mock(return_value=["Updated"]))
    monkeypatch.setattr(sys, "argv", ["suscine", "discover", "--db", str(tmp_path / "test.db")])
    assert main() == 0
    venues.cinemark_names.assert_not_called()
    assert venues.saved_venues(tmp_path) == {"cinepolis": ["La Reina"], "cinemark": ["Saved"]}
    sys.argv.append("--include-cinemark")
    assert main() == 0
    assert venues.saved_venues(tmp_path)["cinemark"] == ["Updated"]
