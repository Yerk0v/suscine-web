"""Exercise real Chromium request interception against a loopback server."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import sync_playwright

from suscine.limits import BudgetExceeded, Forbidden, RateLimited, RequestBudget


@pytest.mark.parametrize(
    "status, error", [(200, BudgetExceeded), (429, RateLimited), (403, Forbidden)]
)
def test_subrequest_stops_browser_traffic(status, error):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_response(status if self.path == "/one" else 200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Retry-After", "7200")
            self.end_headers()
            self.wfile.write(b'<link rel="icon" href="data:,">')

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as pw:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with pw.chromium.launch(channel="chrome") as browser:
                page = browser.new_page(service_workers="block")
                budget = RequestBudget(2 if status == 200 else 10)
                budget.attach(page, "127.0.0.1")
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.evaluate("fetch('/one').then(r => r.text())")
                assert page.evaluate("fetch('/two').catch(() => 'stopped')") == "stopped"
                assert received == ["/", "/one"]
                assert budget.used == 2
                with pytest.raises(error):
                    budget.check()
                if status in (403, 429):
                    expected = f"http={status} host=127.0.0.1 resource=fetch"
                    if status == 403:
                        expected += " retry_after=present"
                    assert budget.error.response_summary == expected
                    assert str(budget.error) == expected
                if status == 429:
                    assert budget.error.retry_after_values == ["7200"]
        finally:
            server.shutdown()
            thread.join()
