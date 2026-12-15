"""Validate Cinépolis exports and combine them with read-only Cinemark schedules."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    model_validator,
)

from suscine.cinepolis import POSTER
from suscine.storage import read_schedules

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
Hour = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class Scope(BaseModel):
    cinema: Text
    cinema_id: Slug
    date: date


class Screening(BaseModel):
    cinema: Text
    local_date: date
    local_time: Hour
    timezone: Literal["America/Santiago"]
    language: Text
    format: Text | None
    availability: None


class Movie(BaseModel):
    slug: Slug
    title: Text
    poster_url: Annotated[str, Field(pattern=rf"^{POSTER.pattern}$")] | None = None
    status: Literal["observed"]
    screenings: list[Screening] = Field(min_length=1)


class CinepolisCapture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_kind: Literal["cinepolis"]
    source_url: str
    observed_at: AwareDatetime
    capture_scope: Scope
    movies: list[Movie] = Field(min_length=1)

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        scope = self.capture_scope
        if self.source_url != f"https://cinepolis.com/cl?cinema={scope.cinema_id}":
            raise ValueError("Cinema URL mismatch")
        if len({m.slug for m in self.movies}) != len(self.movies):
            raise ValueError("Duplicate movie")
        for movie in self.movies:
            for row in movie.screenings:
                if row.cinema != scope.cinema or row.local_date != scope.date:
                    raise ValueError("Screening outside capture scope")
        return self


class Schedule(BaseModel):
    chain: Literal["cinemark", "cinepolis"]
    cinema: Text
    date: date
    observed_at: AwareDatetime
    title: Text
    url: Text
    poster_url: str | None = None
    times: list[tuple[Hour, Text | None, Text]] | None

    @field_serializer("observed_at")
    def serialize_time(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat()


def read_feed(database: Path, exports: list[Path]) -> list[dict]:
    latest = {}
    for path in exports:
        capture = CinepolisCapture.model_validate_json(path.read_bytes(), strict=True)
        scope = capture.capture_scope
        for movie in capture.movies:
            key = (scope.date, scope.cinema_id, movie.slug)
            if key in latest and latest[key].observed_at >= capture.observed_at:
                continue
            latest[key] = Schedule(
                chain="cinepolis",
                cinema=scope.cinema,
                date=scope.date,
                observed_at=capture.observed_at,
                title=movie.title,
                poster_url=movie.poster_url,
                # A stable movie key across cinemas, not a booking link.
                url=f"https://cinepolis.com/cl#{movie.slug}",
                times=[(r.local_time, r.format, r.language) for r in movie.screenings],
            )
    records = []
    if database.exists() or not latest:
        records = [Schedule(chain="cinemark", **row) for row in read_schedules(database)]
    records.extend(latest[key] for key in sorted(latest))
    return [record.model_dump(mode="json") for record in records]
