"""Read movie cards and the schedule markup observed in the browser."""

import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

ORIGIN = "https://www.cinemark.cl"


def poster_url(value: object) -> str | None:
    """Accept only Cinemark poster files or their same-site Next.js image URLs."""
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(urljoin(ORIGIN, value))
    except ValueError:
        return None
    if url.scheme != "https" or url.fragment:
        return None
    source = url.geturl()
    if url.netloc == "www.cinemark.cl" and url.path == "/_next/image":
        params = parse_qs(url.query, keep_blank_values=True)
        if set(params) != {"url", "w", "q"} or any(len(v) != 1 for v in params.values()):
            return None
        if not params["w"][0].isdigit() or not params["q"][0].isdigit():
            return None
        source = params["url"][0]
    if re.fullmatch(r"https://cdn\.cinemark\.cl/content/posters/HO[0-9]+\.jpe?g", source):
        return url.geturl()
    return None


def card_poster(attrs: dict[str, str | None]) -> str | None:
    candidates = (attrs.get("srcset") or "").split(",")
    for candidate in candidates:
        parts = candidate.split()
        if parts and (image := poster_url(parts[0])):
            return image
    return poster_url(attrs.get("src"))


class Picker(HTMLParser):
    """Read movie links, using the heading for title and card text for duration."""

    def __init__(self) -> None:
        super().__init__()
        self.movies: list[dict[str, object]] = []
        self._url: str | None = None
        self._poster: str | None = None
        self._text: list[str] = []
        self._title: list[str] = []
        self._in_heading = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._url = None
            self._poster = None
            href = dict(attrs).get("href")
            if href:
                try:
                    url = urlsplit(urljoin(ORIGIN + "/which-movie", href))
                except ValueError:
                    return
                if (
                    url.scheme == "https"
                    and url.netloc == "www.cinemark.cl"
                    and re.fullmatch(r"/pelicula/[a-z0-9-]+/?", url.path)
                ):
                    self._url = ORIGIN + url.path.rstrip("/")
                    self._text, self._title = [], []
                    self._in_heading = False
        elif self._url and tag == "img" and not self._poster:
            self._poster = card_poster(dict(attrs))
        elif self._url and tag in ("h2", "h3", "h4", "h5", "h6"):
            self._in_heading = True

    def handle_data(self, data: str) -> None:
        if self._url and data.strip():
            self._text.append(data.strip())
            if self._in_heading:
                self._title.append(data.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag in ("h2", "h3", "h4", "h5", "h6"):
            self._in_heading = False
        if tag == "a" and self._url:
            title = " ".join(self._title)
            # Duration is shown before the title on the observed cards.
            duration = re.match(r"(?:(\d+)\s*h\s*)?(?:(\d+)\s*m)?", " ".join(self._text))
            minutes = None
            if duration and any(duration.groups()):
                hours, minute_part = duration.groups()
                minutes = int(hours or 0) * 60 + int(minute_part or 0)
            if title and not any(movie["url"] == self._url for movie in self.movies):
                movie = {"title": title, "url": self._url, "duration_minutes": minutes}
                if self._poster:
                    movie["poster_url"] = self._poster
                self.movies.append(movie)
            self._url = None


FIELD_CLASSES = {
    "mui-aiec9m": "time",
    "mui-1ag1kpk": "format",
    "mui-1xj2a7k": "language",
}
VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())
TIME = re.compile(r"((?:[01]\d|2[0-3]):[0-5]\d)\s*(?:hs\.?)?", re.IGNORECASE)


@dataclass
class Element:
    tag: str
    field_name: str | None = None
    text: list[str] = field(default_factory=list)
    values: list[tuple[str, str]] = field(default_factory=list)


class Schedule(HTMLParser):
    """Collect times under a single format and language within a schedule group."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, str]] = []
        self.stack: list[Element] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in VOID_TAGS:
            classes = (dict(attrs).get("class") or "").split()
            name = next((FIELD_CLASSES[token] for token in classes if token in FIELD_CLASSES), None)
            self.stack.append(Element(tag, name))

    def handle_data(self, data: str) -> None:
        for element in reversed(self.stack):
            if element.field_name:
                element.text.append(data)
                break

    def handle_endtag(self, tag: str) -> None:
        match = next(
            (i for i in reversed(range(len(self.stack))) if self.stack[i].tag == tag), None
        )
        if match is None:
            return
        while len(self.stack) > match:
            element = self.stack.pop()
            values = element.values
            if element.field_name:
                value = " ".join("".join(element.text).split()).lstrip("· ").strip()
                values.append((element.field_name, value))
            times = [value for key, value in values if key == "time"]
            labels = {key: value for key, value in values if key != "time"}
            if (
                times
                and len(values) == len(times) + 2
                and labels.get("format")
                and labels.get("language")
            ):
                for value in times:
                    if time := TIME.fullmatch(value):
                        self.rows.append({**labels, "time": time[1]})
                # Keep parent panels from reusing labels across schedule groups.
                values = [("screening", "")]
            if self.stack:
                self.stack[-1].values.extend(values)


def rendered_screenings(html: str, cinema: str, day: date) -> list[dict[str, object]] | None:
    parser = Schedule()
    parser.feed(html)
    parser.close()
    return [
        {
            "cinema": cinema,
            "local_date": day.isoformat(),
            "local_time": row["time"],
            "timezone": "America/Santiago",
            "format": row["format"],
            "language": row["language"],
            "availability": None,
        }
        for row in sorted(parser.rows, key=lambda row: row["time"])
    ] or None
