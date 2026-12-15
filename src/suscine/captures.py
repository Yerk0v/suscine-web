"""Validated Cinépolis capture format and conversion to schedule storage."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from suscine.cinepolis import POSTER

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

    def as_capture(self) -> tuple[str, date, datetime, dict]:
        scope = self.capture_scope
        movies = {
            f"https://cinepolis.com/cl#{movie.slug}": {
                **movie.model_dump(mode="json"),
                "cinema_id": scope.cinema_id,
            }
            for movie in self.movies
        }
        return scope.cinema, scope.date, self.observed_at, movies
