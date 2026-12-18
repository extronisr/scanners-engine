from datetime import datetime, timedelta
import math
import re

import generate as g
import market_lib as m


NOW = datetime.fromisoformat('2026-12-18T17:04:00+02:00')
QUOTE = datetime.fromisoformat('2026-12-18T17:03:22+02:00')
BAR = datetime.fromisoformat('2026-12-18T16:30:00+02:00')


def payload(price=7421.51, when=QUOTE, sym='^GSPC', kind='INDEX'):
    return {'chart': {'result': [{
        'meta': {'symbol': sym, 'instrumentType': kind, 'regularMarketPrice': price,
                 'regularMarketTime': int(when.timestamp())},
        'timestamp': [int((BAR - timedelta(days=x)).timestamp()) for x in reversed(range(201))],
        'indicators': {'quote': [{'close': [7100.0] * 199 + [7400.0, 7421.509765625]}]},
    }]}}


def prepare(monkeypatch, data):
    monkeypatch.setattr(m, 'http_get_json', lambda url: data)
    monkeypatch.setattr(m, 'yahoo_close_series', lambda *_: [20.0] * 6)
    monkeypatch.setattr(m, 'get_breadth', lambda: {'s5fi': 37, 's5th': 48, 'n': 500})
    # Deliberately divergent Spark price; it must never leak into the cash-index displays.
    monkeypatch.setattr(g, 'spark_closes', lambda *a, **k: {'^GSPC': ([9999] * 250, {'regularMarketTime': 1})})
    monkeypatch.setattr(g, 'fx_quotes', lambda: [])
    snap = m.spx_snapshot()
    return snap, g.market_health_section(snap), g.market_overview_section(snap)


def test_both_rendered_blocks_share_cash_index_snapshot(monkeypatch):
    snap, health, overview = prepare(monkeypatch, payload())
    ix = overview['indices'][0]
    assert ix['sym'] == '^GSPC'
    assert health['spx'] == ix['value'] == snap['closes'][-1] == 7421.51
    assert health['spx_ts'] == ix['ts'] == int(QUOTE.timestamp())
    assert health['spx_chg'] == ix['day_pct']
    assert math.isclose(ix['day_pct'], (7421.51 / 7400.0 - 1) * 100)
    assert health['checks'][2]['value'].startswith('7,422 / ')
    page = g.build_html(health, None, [], None, NOW, {'overview': overview})
    hero = re.search(r'<div class="chk spxrow">.*?</div></div>', page).group()
    row = re.search(r'<div class="idxcard">.*?</div>', page).group()
    assert '7,422' in hero and '7,421.51' in row
    assert all('+0.29%' in node and '17:03' in node for node in (hero, row))


def test_refuses_quote_time_if_price_or_session_date_disagrees(monkeypatch):
    for data in (payload(price=7425), payload(when=QUOTE - timedelta(days=1))):
        snap, health, overview = prepare(monkeypatch, data)
        assert snap['ts'] is health['spx_ts'] is overview['indices'][0]['ts'] is None
        assert health['spx'] == overview['indices'][0]['value']
    assert g.index_quote_asof(int((QUOTE - timedelta(days=1)).timestamp()), NOW) == 'סגירה 17.12'
    assert g.index_quote_asof(int(QUOTE.timestamp()), NOW + timedelta(hours=7)) == 'סגירה 18.12'


def test_no_substitution_with_etf_or_spark_when_cash_quote_is_unavailable(monkeypatch):
    for data in (payload(sym='SPY', kind='ETF'), {}, {'chart': {'result': []}}):
        snap, health, overview = prepare(monkeypatch, data)
        assert snap is health['spx'] is overview is None
        assert health['checks'][2]['state'] == 'na'
