from types import SimpleNamespace

from metrics import is_bot, opted_out, referrer_host


def _req(headers):
    return SimpleNamespace(headers=headers)


def test_referrer_keeps_only_other_hosts():
    assert referrer_host("https://news.ycombinator.com/item?id=1&secret=x", "scholar.example.com") == "news.ycombinator.com"
    assert referrer_host("https://scholar.example.com/#library", "scholar.example.com:443") is None
    assert referrer_host(None, "scholar.example.com") is None
    assert referrer_host("not a url", "scholar.example.com") is None


def test_privacy_signals_and_bots():
    assert opted_out(_req({"dnt": "1"}))
    assert opted_out(_req({"sec-gpc": "1"}))
    assert not opted_out(_req({}))
    assert is_bot(_req({"user-agent": "Googlebot/2.1"}))
    assert is_bot(_req({}))
    assert not is_bot(_req({"user-agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0"}))
