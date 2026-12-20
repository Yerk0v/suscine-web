"""Run inside the built image with no mounts, credentials or external network."""

from subprocess import Popen
from time import sleep
from urllib.request import urlopen


def main() -> None:
    with Popen(["suscine", "serve", "--cloud", "--bind", "0.0.0.0", "--port", "8080"]) as server:
        try:
            for _ in range(50):
                if server.poll() is not None:
                    raise RuntimeError("Viewer exited during startup")
                try:
                    with urlopen("http://127.0.0.1:8080/healthz", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                sleep(0.2)
            else:
                raise RuntimeError("Viewer did not start within the retry window")

            for path, expected in [
                ("/readyz", b'"ready"'),
                ("/cartelera.json", b"[]"),
                ("/", b"Suscine"),
            ]:
                with urlopen(f"http://127.0.0.1:8080{path}", timeout=3) as response:
                    if response.status != 200 or expected not in response.read():
                        raise RuntimeError(f"Unexpected response from {path}")
        finally:
            server.terminate()


if __name__ == "__main__":
    main()
