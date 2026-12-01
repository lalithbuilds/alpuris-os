"""Browser-level safety checks for user-controlled dashboard text."""

import threading

import pytest

import server


def test_social_feed_renders_user_html_as_text():
    playwright = pytest.importorskip("playwright.sync_api")
    httpd = server.MetropolisServer(("127.0.0.1", 0), server.WorldHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    browser = None
    try:
        with playwright.sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception as exc:
                pytest.skip(f"Playwright Chromium is not installed: {exc}")
            page = browser.new_page()
            # Keep the test deterministic and avoid relying on external CDN availability.
            page.route("https://**/*", lambda route: route.abort())
            page.goto(f"http://127.0.0.1:{httpd.server_port}/", wait_until="domcontentloaded", timeout=15000)
            attack = '<img src=x onerror="window.__xss=1">'
            page.evaluate(
                """(attack) => renderSocialPulse({
                    tweets: [{name: attack, handle: '@test', badge: 'user', time: 'now', text: attack, likes: 0, retweets: 0}],
                    trending_hashtags: [], community_groups: [], reddit_threads: []
                })""",
                attack,
            )
            assert page.locator("#social-tweets-feed img").count() == 0
            assert page.locator("#social-tweets-feed").inner_text().count(attack) == 2
            assert page.evaluate("window.__xss || 0") == 0
    finally:
        if browser:
            browser.close()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=3)
