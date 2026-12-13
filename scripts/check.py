import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)


def run():
    skip = {"selftest", "check"}
    names = sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "scripts")) if f.endswith(".py") and f[:-3] not in skip)
    for n in names:
        importlib.import_module(n)
    import settings
    from jobs import wanted_location, wanted_title
    import discover
    title = settings.get("role_title")
    if title:
        assert wanted_title(title.title())
        if "senior" in settings.get("titles_exclude"):
            assert not wanted_title("Senior " + title.title())
    assert settings.get("sources")
    saved = discover.TOP_CITIES
    discover.TOP_CITIES = {"Austin": discover.CITY_LIBRARY["Austin"]}
    try:
        assert discover.top_cities("Austin, TX") == ["Austin"]
        assert not wanted_location("Remote in USA")
        discover.TOP_CITIES = {"Austin": discover.CITY_LIBRARY["Austin"], "Remote": discover.CITY_LIBRARY["Remote"]}
        assert wanted_location("Remote in USA")
        assert wanted_location("Round Rock, TX")
        assert not wanted_location("Remote in Canada")
        assert not discover.top_cities("Miami, FL")
        top = {"location": "Austin, TX", "url": "u"}
        other = {"location": "Miami, FL", "url": "u"}
        hi, mid = settings.get("pay_tier_high"), settings.get("pay_tier_mid")
        assert discover.role_tier(dict(top, pay_low=str(hi), pay_high=str(hi + 20000)), {}) == 1
        assert discover.role_tier(dict(top, pay_low=str(mid), pay_high=str(mid + 10000)), {}) == 2
        assert discover.role_tier(dict(other, pay_low=str(hi), pay_high=str(hi + 20000)), {}) == 3
        assert discover.role_tier(dict(other, pay_low=str(mid), pay_high=str(mid + 10000)), {}) == 4
        assert discover.role_tier(top, {}) == 5
    finally:
        discover.TOP_CITIES = saved
    print("check ok")


if __name__ == "__main__":
    run()
