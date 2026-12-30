"""Local production-build smoke tests with synthetic admin data and no real credentials."""

import os
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("FARSIGHT_TEST_URL", "http://127.0.0.1:3000").rstrip("/")
TOKEN = "fixture-only-" + "x" * 36
NOW = 1_800_000_000


def test_operations(page):
    totals = {"profiles": 4, "matches": 8, "success": 12, "failure": 0, "retry": 1, "blocked": 0}
    report = {
        "at": NOW,
        "limit_mb": 900,
        "schedule": {"enabled": True, "hours": 6, "batch": 4},
        "database": {
            "at": NOW,
            "bytes": 730_000_000,
            "matches": 8951,
            "players": 1392,
            "due": 210,
            "failed": 0,
            "tables": [],
            "ping_ms": 4,
        },
        "redis": {
            "ping_ms": 1,
            "denied": 0,
            "cooldown": 0,
            "storage": [],
            "short": {"used": 10, "limit": 20, "reserve": 4},
            "long": {"used": 55, "limit": 100, "reserve": 15},
            "scheduler": {"at": NOW, "reason": "dispatched", "dispatched": 4},
            "collector": None,
            "interactive": {"at": NOW},
            "background": {"at": NOW},
            "queues": {"ingestion": 2, "priority_ingestion": 0, "refresh": 0},
            "totals": totals,
            "hourly": [dict(at=NOW, **totals)],
        },
        "api": {
            "requests": 10,
            "errors": 0,
            "p95_ms": 14,
            "cache": {"hit": 8, "miss": 2, "error": 0, "joined": 1},
        },
    }
    status = 200
    calls = []

    def respond(route):
        calls.append(route.request.url)
        assert route.request.url == BASE + "/api/v1/admin/overview"
        if route.request.headers.get("authorization") != "Bearer " + TOKEN:
            route.fulfill(status=401, json={})
        else:
            route.fulfill(status=status, json=report if status == 200 else {})

    page.route("**/api/v1/admin/overview*", respond)
    page.goto(BASE + "/admin", wait_until="networkidle")
    field = page.get_by_label("Admin token")
    title = page.get_by_role("heading", name="Database storage")
    alert = page.locator('p[role="alert"]')

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def login(value=TOKEN):
        field.fill(value)
        click("Open dashboard")

    expect(field).to_be_visible()
    expect(title).to_have_count(0)
    assert not calls
    login("invalid")
    expect(alert).to_contain_text("Access denied")
    expect(field).to_have_value("")
    login()
    expect(title).to_be_visible()
    expect(page.get_by_text("1,392", exact=True)).to_be_visible()
    expect(page.get_by_role("meter")).to_have_attribute("aria-valuenow", "81")
    assert TOKEN not in page.content() + page.url
    assert TOKEN not in page.evaluate(
        "JSON.stringify([localStorage, sessionStorage, document.cookie])"
    )
    click("Pause updates")
    expect(page.get_by_text("Display paused", exact=False)).to_be_visible()
    for width in (320, 768, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    click("Resume updates")
    report["database"]["bytes"] = 900_000_000
    click("Refresh dashboard")
    expect(alert).to_contain_text("Storage cutoff reached")
    report["database"] = None
    click("Refresh dashboard")
    expect(alert).to_contain_text("Database checks failed")
    status = 503
    click("Refresh dashboard")
    expect(alert.filter(has_text="previous snapshot")).to_be_visible()
    status = 401
    click("Refresh dashboard")
    expect(field).to_be_visible()
    expect(alert).to_contain_text("Access denied")
    status = 200
    login()
    click("Lock")
    expect(field).to_be_visible()
    expect(page.get_by_text("1,392", exact=True)).to_have_count(0)
    login()
    expect(page.get_by_role("heading", name="Operations", exact=True)).to_be_visible()
    page.reload(wait_until="networkidle")
    expect(field).to_have_value("")
    expect(page.get_by_role("heading", name="Operations", exact=True)).to_have_count(0)


def test_rankings(page):
    row = {
        "champion": 266,
        "games": 100,
        "wins": 56,
        "winrate": 56,
        "score": 54.3,
        "grade": "S",
        "pickrate": 10,
        "kda": 3,
        "change": 2.4,
        "history": [],
    }
    result = {
        "matches": 1000,
        "rows": [row],
        "trend_patches": ["16.1", "16.2"],
        "filters": {"patches": ["16.2"], "regions": ["na1"], "total": 1000, "estimated": 900},
    }
    page.route("https://ddragon.leagueoflegends.com/**", lambda route: route.abort())
    page.route("**/api/versions.json", lambda route: route.fulfill(json=["16.2.1"]))
    page.route(
        "**/champion.json",
        lambda route: route.fulfill(json={"data": {"Aatrox": {"name": "Aatrox", "key": "266"}}}),
    )
    page.route("**/api/v1/champions*", lambda route: route.fulfill(json=result))
    page.goto(BASE + "/champions", wait_until="networkidle")
    search = page.get_by_label("Find champion")
    expect(page.get_by_text("Aatrox", exact=True)).to_be_visible()
    search.fill("unknown")
    expect(page.get_by_text("No champions match this search.", exact=False)).to_be_visible()
    search.fill("aat")
    expect(page.get_by_text("56.0%", exact=True)).to_be_visible()
    page.get_by_role("button", name="Tier board").click()
    expect(page.get_by_text("Aatrox", exact=True)).to_be_visible()
    with page.expect_request("**/api/v1/champions?*region=na1*"):
        page.get_by_label("Region", exact=True).select_option("na1")
    assert "region=na1" in page.url
    expect(page.locator('a[href="/champions/266?region=na1"]')).to_be_visible()
    page.get_by_role("button", name="Reset filters").click()
    expect(page).to_have_url(BASE + "/champions")


if __name__ == "__main__":
    assert urlparse(BASE).hostname in {"127.0.0.1", "localhost", "::1"}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None)
        page = browser.new_page(service_workers="block")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        test_operations(page)
        test_rankings(page)
        browser.close()
        assert not errors, errors
    print("Admin access, health, storage, mobile layout, locking and champion rankings passed.")
