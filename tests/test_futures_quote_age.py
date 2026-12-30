from datetime import datetime, timedelta
import re

import generate as g
import market_lib as m


NOW = datetime.fromisoformat('2026-12-30T21:06:00+02:00')
QUOTE = NOW - timedelta(minutes=1)


def _health(monkeypatch):
    data = {'chart': {'result': [{
        'meta': {'symbol': '^GSPC', 'instrumentType': 'INDEX',
                 'regularMarketPrice': 7319.22, 'regularMarketTime': int(QUOTE.timestamp())},
        'timestamp': [int((QUOTE - timedelta(days=x)).timestamp()) for x in reversed(range(201))],
        'indicators': {'quote': [{'close': [7100.0] * 200 + [7319.22]}]},
    }]}}
    monkeypatch.setattr(m, 'http_get_json', lambda url: data)
    monkeypatch.setattr(m, 'yahoo_close_series', lambda *_: [20.0] * 6)
    monkeypatch.setattr(m, 'get_breadth', lambda: {'s5fi': 41, 's5th': 54, 'n': 500})
    monkeypatch.setattr(g, 'spark_closes', lambda *a, **k: {})
    monkeypatch.setattr(g, 'fx_quotes', lambda: [])
    return g.market_health_section(m.spx_snapshot())


def _pm(quote_time):
    ts = int(quote_time.timestamp())
    rows = [{'sym': 'ES=F', 'name': 'S&P 500', 'price': 7392.25, 'chg': -0.84,
             'ts': ts, 'venue': 'CME', 'stale': False}]
    return {'rows': rows, 'latest': ts, 'session': 'במהלך המסחר הרגיל',
            'venues': ['CME'], 'read': None}


def _futures_block(monkeypatch, quote_time):
    page = g.build_html(_health(monkeypatch), None, [], None, NOW, {'pm': _pm(quote_time)})
    head = page.index('חוזים עתידיים ·')
    return page[head:page.index('קריאה:', head) if 'קריאה:' in page[head:] else head + 4000]


def test_hour_old_futures_quote_shows_its_age(monkeypatch):
    # Yahoo hands out futures quotes about once an hour; the card must say how old
    # the quote is instead of leaving "ציטוט 20:04" to read as a broken refresh.
    block = _futures_block(monkeypatch, datetime.fromisoformat('2026-12-30T20:04:00+02:00'))
    assert 'ציטוט 20:04' in block
    assert 'לפני שעה ו-2 דק׳' in block
    assert 'פעם בשעה' in block


def test_fresh_futures_quote_has_no_age_note(monkeypatch):
    block = _futures_block(monkeypatch, datetime.fromisoformat('2026-12-30T21:00:00+02:00'))
    assert 'ציטוט 21:00' in block
    assert 'לפני' not in block


def test_futures_grid_survives_so_the_wide_layout_keeps_working(monkeypatch):
    # The wide desktop dashboard is assembled by the host from these classes; an
    # age note must not change the card/grid structure.
    block = _futures_block(monkeypatch, datetime.fromisoformat('2026-12-30T20:04:00+02:00'))
    assert '<div class="idxgrid">' in block
    assert block.count('<div class="idxcard">') == 1
    assert re.search(r'<small>מול הסגירה הקודמת · ציטוט 20:04 · לפני שעה ו-2 דק׳</small>', block)


def test_quote_from_an_earlier_day_keeps_its_date_and_no_age(monkeypatch):
    block = _futures_block(monkeypatch, datetime.fromisoformat('2026-12-29T23:00:00+02:00'))
    assert 'ציטוט 29.12, 23:00' in block
    assert 'לפני' not in block
