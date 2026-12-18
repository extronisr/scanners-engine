import re
import generate as g


def test_breakout_chart_uses_scanner_close_and_threshold():
    out=g.threshold_chart([170.21,173.55,177.15],175.56,status='BREAKOUT',intraday=True)
    assert '$175.56' in out and '$177.15' in out
    assert '3 נקודות יומיות' in out and 'נר אחרון עשוי להיות חלקי' in out
    level=float(re.search(r'<line x1="4" x2="236" y1="([\d.]+)',out)[1])
    price=float(re.search(r'<line x1="236" x2="236" y1="([\d.]+)',out)[1])
    assert price<level  # y-axis grows downward; price is over the threshold


def test_dip_chart_shows_actual_reference_band_and_missing_values_do_not_invent_plot():
    out=g.threshold_chart([43.81,40.58,40.09,40.48,40.625],40.43,status='DIP',top=40.43*1.03)
    assert '$40.43–$41.64' in out and '$40.625' in out
    assert '10%–30%' in out and 'RSI מתחת' in out
    assert '<rect' in out and out.count('stroke-dasharray')==2
    assert not g.threshold_chart([1.0,float('nan')],1.2,status='DIP',top=1.3)
    assert not g.threshold_chart([1.0,1.1],None,status='SETUP')
