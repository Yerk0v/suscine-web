"""Run an isolated offline catalog with 18 fictional cinemas per chain."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import mkdtemp

from suscine.browser import SANTIAGO
from suscine.server import serve
from suscine.storage import save_capture

TITLES = [
    "Horizonte",
    "Tierra de nadie",
    "Bajo la lluvia",
    "El regreso",
    "La última estación",
    "En órbita",
    "Marea alta",
    "Luz de invierno",
    "El viaje",
    "Entre cerros",
    "Puerto secreto",
    "Camino al sur",
]


def seed(database: Path) -> None:
    now = datetime.now(SANTIAGO)
    for chain, prefix in [
        ("Cinemark", "https://www.cinemark.cl/pelicula/"),
        ("Cinépolis", "https://cinepolis.com/cl#"),
    ]:
        for number in range(1, 19):
            cinema = f"{chain} Demo {number:02}"
            for offset in range(1, 8):
                day = now.date() + timedelta(days=offset)
                movies = {}
                for index, title in enumerate(TITLES):
                    movie = {
                        "status": "observed",
                        "title": f"Demo · {title}",
                        "screenings": [
                            {
                                "cinema": cinema,
                                "local_date": day.isoformat(),
                                "local_time": f"{hour}:{15 * ((index + number) % 4):02}",
                                "timezone": SANTIAGO.key,
                                "language": "Subtitulada" if hour >= 18 else "Doblada",
                                "format": "2D" if hour != 21 else "3D",
                            }
                            for hour in (12, 15, 18, 21)
                        ],
                    }
                    if chain == "Cinépolis":
                        movie["cinema_id"] = f"demo-{number}"
                    movies[f"{prefix}demo-{index}"] = movie
                save_capture(database, cinema, day, now, movies)


if __name__ == "__main__":
    path = Path(mkdtemp(prefix="suscine-demo-")) / "demo.db"
    seed(path)
    print(f"Fictional schedules in {path}", flush=True)
    serve(path, 8081, None, [])
