"""Verify the install without touching any job portal or your accounts.

Checks that the modules import, that the text toggle is reversible, that the
config parses, and that Chromium actually launches from the project folder.
"""

from __future__ import annotations

import sys

from refresher import browser, util


def check_toggle() -> None:
    original = "Java Backend Engineer | Spring Boot, Microservices"

    once, action_a = util.toggle_text(original)
    assert once == original + ".", once
    assert "added" in action_a

    twice, action_b = util.toggle_text(once)
    assert twice == original, twice
    assert "removed" in action_b

    try:
        util.toggle_text("   ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty text should be rejected")

    print(f"  toggle      OK  ({original!r} -> {once!r} -> {twice!r})")


def check_config() -> dict:
    config = util.load_config()
    sites = config["sites"]
    for name, site in sites.items():
        for key in ("label", "login_url", "profile_url", "selectors"):
            assert key in site, f"{name} is missing {key}"
        for key in ("edit_button", "text_field", "save_button"):
            assert site["selectors"].get(key), f"{name}.{key} has no selectors"
    enabled = [s["label"] for s in sites.values() if s.get("enabled")]
    print(f"  config      OK  (enabled: {', '.join(enabled)})")
    return config


def check_browser(config: dict) -> None:
    with browser.browser_context(config, headed=False) as context:
        page = browser.blank_page(context)
        page.goto("https://example.com", wait_until="domcontentloaded")
        title = page.title()
        assert "Example" in title, title
        fields = util.discover_fields(page)
    print(f"  browser     OK  (loaded {title!r}, field scan returned {len(fields)})")


def main() -> int:
    print("\nProfile Refresher self-test\n")
    try:
        check_toggle()
        config = check_config()
        check_browser(config)
    except Exception as exc:
        print(f"\nFAILED: {exc!r}\n")
        return 1

    print("\nAll checks passed.")
    if util.has_signed_in():
        print("Sign-in already recorded. You can run run_refresh.py.")
    else:
        print("Not signed in yet. Next: .venv\\Scripts\\python.exe login_setup.py")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
