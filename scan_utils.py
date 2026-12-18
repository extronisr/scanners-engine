# -*- coding: utf-8 -*-
"""Pure helpers shared by the scanners (no network code, so they are unit-tested)."""
import datetime as dt
import re

MIN_SESSION_FRACTION = 0.25   # no intraday estimate before 25% of the session has elapsed


# ----------------------------------------------------------------- volume policy
def volume_context(vols, vfrac):
    """Volume readings for one stock. Two separate readings, never mixed:

    CONFIRMED  = the last COMPLETED session's volume / the average of the 20 completed
                 sessions before it (the reference session is never in its own average).
    ESTIMATE   = only while the market is open: today's partial volume scaled up to a full
                 day by the expected intraday volume curve. This is NOT observed volume.
                 It is shown only after MIN_SESSION_FRACTION of the session has elapsed,
                 because intraday volume is not uniform (heavy at open and close) and the
                 projection is unreliable early in the day.

    vols  : daily volumes, oldest first; the last bar is today's bar.
    vfrac : None if the market is closed (last bar is a complete session), otherwise the
            fraction of a normal day's volume expected so far (0-1].

    Returns {"confirmed": float|None, "estimate": float|None} or None if no data.
    """
    vols = [float(v or 0.0) for v in (vols or [])]
    out = {"confirmed": None, "estimate": None}
    if vfrac is None:                      # closed: last bar is complete
        if len(vols) >= 21:
            avg = sum(vols[-21:-1]) / 20.0
            if avg > 0:
                out["confirmed"] = vols[-1] / avg
    else:                                  # open: last bar is partial
        if len(vols) >= 22:
            avg_prev = sum(vols[-22:-2]) / 20.0          # 20 sessions before yesterday
            if avg_prev > 0:
                out["confirmed"] = vols[-2] / avg_prev
            avg_today = sum(vols[-21:-1]) / 20.0         # 20 completed sessions before today
            if avg_today > 0 and vols[-1] > 0 and vfrac >= MIN_SESSION_FRACTION:
                out["estimate"] = vols[-1] / vfrac / avg_today
    if out["confirmed"] is None and out["estimate"] is None:
        return None
    return out


def volume_signal(vc, threshold, strict=True):
    """Apply a volume threshold to a volume_context result.
    Returns (tier, multiple): tier is "confirmed" (completed session passes), "estimate"
    (only the intraday estimate passes) or None. A confirmed pass always wins; the tiers are
    reported separately so the page never presents an estimate as observed volume."""
    if not vc:
        return None, None
    def ok(x):
        return x is not None and (x > threshold if strict else x >= threshold)
    if ok(vc["confirmed"]):
        return "confirmed", vc["confirmed"]
    if ok(vc["estimate"]):
        return "estimate", vc["estimate"]
    return None, None


def volume_text(tier, mult, vfrac):
    """Hebrew label for a volume reading."""
    if tier == "estimate":
        return f"מחזור ×{mult:.1f} (הערכה תוך-יומית, לא נצפה; הסשן עדיין פתוח)"
    if vfrac is None:
        return f"מחזור ×{mult:.1f} מהממוצע (סשן שהושלם)"
    return f"מחזור ×{mult:.1f} מהממוצע (אתמול, סשן שהושלם; המחיר של היום)"


# ----------------------------------------------------------------- market sessions
def market_state(now=None):
    """(state, session_date, fraction) for the NYSE using a real exchange calendar
    (holidays and early closes). state is "OPEN" or "CLOSED"; for CLOSED, session_date is
    the last completed session. Returns None if the calendar library is unavailable."""
    try:
        import exchange_calendars as xc
        import pandas as pd
    except Exception:
        return None
    cal = xc.get_calendar("XNYS")
    now = pd.Timestamp(now if now is not None else dt.datetime.now(dt.timezone.utc))
    now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
    minute = now.floor("min")
    if cal.is_trading_minute(minute):
        sess = cal.minute_to_session(minute)
        o, c = cal.session_open(sess), cal.session_close(sess)
        frac = (now - o).total_seconds() / (c - o).total_seconds()
        return "OPEN", sess.date(), min(max(frac, 0.0), 1.0)
    sess = cal.minute_to_past_session(minute)    # last session that has already closed
    return "CLOSED", sess.date(), 1.0


# ----------------------------------------------------------------- news relevance
def _words(name):
    stop = {"inc", "corp", "corporation", "co", "ltd", "plc", "nv", "n.v.", "the", "holdings",
            "group", "company", "therapeutics", "pharmaceuticals", "pharma", "biosciences",
            "bio", "technologies", "sciences", "medicines", "oncology", "&", "and"}
    toks = [t for t in re.split(r"[^A-Za-z0-9]+", name or "") if t]
    keep = [t for t in toks if t.lower() not in stop and len(t) >= 4]
    return keep or [t for t in toks if len(t) >= 3][:1]


EVERGREEN = re.compile(
    r"historical\s+(quotes?|prices?|data)|price\s+target\s*(&|and)\s*forecast|"
    r"stock\s+price\s*(quote|history|today|forecast|prediction)|equity\s+price\s+and\s+quote|"
    r"stock\s+quote|quotes?\s*(&|and)\s*(history|news)|share\s+price\s+(today|history)",
    re.I)


def is_evergreen(title):
    """Quote / forecast / historical-data pages are reference pages, not event news."""
    return bool(EVERGREEN.search(title or ""))


def parse_pub(pub):
    """RSS pubDate -> aware UTC datetime, or None if missing or unparseable."""
    try:
        from email.utils import parsedate_to_datetime
        d = parsedate_to_datetime(pub)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        return None


def is_recent(pub_dt, now=None, max_age_days=3):
    """Within the window (default 3 days, same as the SEC 8-K window); undated -> False."""
    if pub_dt is None:
        return False
    now = now or dt.datetime.now(dt.timezone.utc)
    age = now - pub_dt
    return dt.timedelta(days=-1) <= age <= dt.timedelta(days=max_age_days)


def headline_matches(title, ticker, name=None):
    """True if a news headline is plausibly about this US-listed issuer.
    With a company name: the headline must contain the name's first distinctive word, or carry
    the ticker as '(TICKER)' / 'NASDAQ:TICKER' / 'NYSE:TICKER' WITHOUT naming a different issuer
    right before it (so "PHAROS ENERGY PLC (PHAR)" is rejected for Pharming).
    Without a name: only the exchange-style ticker form is accepted. A bare ticker word never is."""
    t = title or ""
    tick = re.escape(ticker)
    words = _words(name) if name else []
    if words and re.search(rf"\b{re.escape(words[0])}", t, re.I):
        return True
    m = re.search(rf"\(\s*{tick}\s*\)|\b(?:NASDAQ|NYSE|NYSEARCA|AMEX)\s*:\s*{tick}\b", t)
    if not m:
        return False
    if not words:
        return True
    before = re.sub(r"[^\w\s&.\-]", " ", t[:m.start()]).split()[-4:]
    # some other issuer name stands right before the ticker -> reject; nothing before it -> accept
    return not before


# ---------------------------------------------------------------- new sections (live site)
MATERIAL_8K_ITEMS = {"1.01", "1.02", "7.01", "8.01"}

# form -> (severity, Hebrew label). severities: 3 = material, 2 = dilution warning, 1 = info
SEC_FORM_SEVERITY = {
    "8-K": (3, "8-K"),
    "424B5": (2, "הנפקה 424B5"),
    "S-3": (2, "מדף S-3"),
    "S-3ASR": (2, "מדף S-3"),
    "S-1": (2, "רישום S-1"),
    "4": (1, "Form 4 · insiders"),
    "10-Q": (1, "דוח רבעוני 10-Q"),
    "10-K": (1, "דוח שנתי 10-K"),
}


def sec_form_severity(form, items=""):
    """(severity, label) for an EDGAR form. An 8-K is material only when it
    carries one of the material item numbers; otherwise it is informational."""
    form = (form or "").strip()
    if form == "8-K":
        nums = {p.strip().rstrip(",") for p in (items or "").split() if p.strip()}
        if nums & MATERIAL_8K_ITEMS:
            return 3, "8-K מהותי"
        return 1, "8-K"
    return SEC_FORM_SEVERITY.get(form, (1, form or "דיווח"))


def is_pullback_uptrend(closes, rsi_val, dd_min=10.0, dd_max=30.0, rsi_max=40.0):
    """Pullback-in-uptrend category (observation, not a bottom signal):
    10-30% below the 52-week high, still above the 200-day average, RSI below 40."""
    if len(closes) < 210 or rsi_val is None:
        return None
    last = closes[-1]
    high52 = max(closes[-252:])
    sma200 = sum(closes[-200:]) / 200.0
    low126 = min(closes[-126:])
    if high52 <= 0 or low126 <= 0:
        return None
    dd = (1.0 - last / high52) * 100.0
    # small tolerance: binary floats put exact boundaries (e.g. 10%) a hair below the limit
    if not (dd_min - 0.05 <= dd <= dd_max + 0.05):
        return None
    if last <= sma200 or rsi_val >= rsi_max:
        return None
    return {"dd": round(dd, 1), "above200": round((last / sma200 - 1.0) * 100.0, 1),
            "above_low": round((last / low126 - 1.0) * 100.0, 1)}


def catalyst_bucket(days, approx=False):
    """Countdown tier: 'imminent' (<=7d), 'approaching' (<=21d), else 'watch'.
    Approx (quarter-window) events never rank above 'approaching'."""
    if days is None:
        return "watch"
    if days <= 7 and not approx:
        return "imminent"
    if days <= 21:
        return "approaching"
    return "watch"


# ----------------------------------------------------------------- biotech breakthroughs (market-wide)
# Pure logic for the "פריצות דרך ביוטק" layer: classification, severity, ticker
# extraction and event clustering. No network code here, so it is unit-tested.

# Recognition-only lexicon: helps tag well-known companies in headlines.
# It never limits which stories surface (the scanner scans everything).
BT_COMPANY_ALIASES = {
    "moderna": "MRNA", "merck": "MRK", "merck sharp": "MRK", "pfizer": "PFE",
    "eli lilly": "LLY", "lilly": "LLY", "abbvie": "ABBV",
    "bristol-myers": "BMY", "bristol myers": "BMY", "bms": "BMY",
    "amgen": "AMGN", "gilead": "GILD", "vertex": "VRTX", "regeneron": "REGN",
    "biogen": "BIIB", "biomarin": "BMRN", "novartis": "NVS", "roche": "RHHBY",
    "hoffmann-la roche": "RHHBY", "genentech": "RHHBY", "astrazeneca": "AZN",
    "gsk": "GSK", "glaxosmithkline": "GSK", "sanofi": "SNY",
    "johnson & johnson": "JNJ", "j&j": "JNJ", "novo nordisk": "NVO", "novo": "NVO", "novo nodrisk": "NVO",
    "biontech": "BNTX", "crispr therapeutics": "CRSP", "intellia": "NTLA",
    "editas": "EDIT", "sarepta": "SRPT", "alnylam": "ALNY", "ionis": "IONS",
    "ultragenyx": "RARE", "argenx": "ARGX", "takeda": "TAK", "bayer": "BAYRY",
    "daiichi sankyo": "DSNKY", "incyte": "INCY", "neurocrine": "NBIX",
    "seagen": "PFE", "immunogen": "ABBV", "mirati": "BMY", "karuna": "BMY",
    "cerevel": "ABBV", "prometheus": "MRK", "chiasma": "ENTA",
    "acadia": "ACAD", "disc medicine": "IRON", "veradermics": "",
}

BT_CATEGORY_HE = {
    "fda": "אישור FDA לשיווק",
    "device": "החלטת FDA על בדיקה או מכשיר",
    "trial_auth": "אישור להתחלת ניסוי",
    "trial_filing": "הוגשה בקשה לניסוי",
    "reg_report": "דיווח רגולטורי לא מסווג",
    "spec": "ציפייה לאישור FDA",
    "crl": "דחיית FDA",
    "phase3": "תוצאות שלב 3",
    "phase2": "תוצאות שלב 2",
    "btd": "אירוע רגולטורי",
    "hold": "עצירה קלינית",
    "readout": "תוצאות קליניות",
}

_BT_SKIP = re.compile(
    r"price\s+target|\banalyst|upgrad|downgrad|initiates?\s+coverage|\betf\b|"
    r"stocks?\s+to\s+(buy|watch)|top\s+\d+\s+biotech|earnings?\s+(preview|recap|call)|"
    r"short\s+interest|insider\s+(buying|selling)|\b13f\b|hedge\s+fund|"
    r"historical prices|\b\d+\.\d{2,4}\s*(?:call|put)\b|options?\s+chain|"
    r"interactive stock chart|stock price,\s*quote",
    re.I)

_BT_OPS = re.compile(
    r"\b(?:doses?|dosing)\s+(?:the\s+)?first\s+patient|first\s+patient\s+dosed|"
    r"\b(?:initiates?|launches?|begins?|starts?|opens?)\s+(?:a\s+|its\s+|the\s+)?(?:phase|pivotal|clinical)|"
    r"\b(?:enrol?s?|enrolling|enrollment)\s+(?:of|in|begins)|"
    r"\b(?:expands?|expansion of)\s+(?:its\s+)?(?:phase|trial|study)\b|"
    r"\b(?:to|will|set\s+to)\s+present\b|\bto\s+be\s+presented\b",
    re.I)

_BT_READOUT = re.compile(
    r"results?|data|readout|top[\s-]?line|meets?|\bmet\b|fails?|misses?|wins?\b|"
    r"endpoint|reduces?|reduced|reduction|"
    r"overall survival|progression-free|recurrence-free|\bpfs\b|\borr\b|\bos\b|"
    r"response rate|efficacy",
    re.I)

_BT_APPROVAL = re.compile(
    r"\bfda\s+(?:approves?|oks?|okay?s?|clears?|authorizes?|"
    r"grants?\s+(?:accelerated\s+|full\s+|traditional\s+)?(?:approval|clearance|authorization))\b|"
    r"\b(?:wins?|gets?|receives?|secures?|earns?|lands?|snags?)\s+(?:the\s+)?(?:fda|u\.?s\.?)\s*(?:regulatory\s+)?approval|"
    r"\bfda\s+(?:green\s*light|greenlight)|\bapproved\s+by\s+(?:the\s+)?fda\b",
    re.I)

_BT_CRL = re.compile(
    r"complete\s+response\s+letter|\bcrl\b|"
    r"\bfda\s+(?:rejects?|rejection|turns?\s+down|snubs?|refuses?|denies|declines)\b|"
    r"\brejected\s+by\s+(?:the\s+)?fda\b",
    re.I)

_BT_HOLD = re.compile(
    r"clinical\s+hold|(?:placed|put)\s+on\s+(?:clinical\s+)?hold|"
    r"\bhalts?\s+(?:the\s+|its\s+)?(?:trial|study|phase)\b|\bdiscontinues?\s+(?:the\s+)?(?:trial|study|program)\b",
    re.I)

_BT_PHASE3 = re.compile(r"\bphase\s*(?:3|iii)\b|\bpivotal\s+(?:trial|study|data|results|win)", re.I)

# A major readout whose headline does not say the phase ("Demonstrates Overall
# Survival Superiority in First-Line Biliary Tract Cancer"). Requires a strong
# efficacy term AND a biotech context word, so sports/business headlines stay out.
_BT_STRONG_READOUT = re.compile(
    r"overall survival|progression-free|event-free|recurrence-free|disease-free|"
    r"pathologic complete response|complete response rate|overall response|"
    r"primary endpoint|superiority|\bsuperior\b|statistically significant|"
    r"survival\s+(?:win|wins|benefit|advantage|improvement)",
    re.I)

_BT_BIO_CONTEXT = re.compile(
    r"cancer|tumou?r|carcinoma|leukemi[ao]|lymphoma|myeloma|melanoma|oncolog|"
    r"\btrial\b|\bstudy\b|\bpatients?\b|\btherapy\b|\btherapeutic|\bdrug\b|"
    r"\bdose[sd]?\b|dosing|antibod|vaccine|biotech|pharma|clinical",
    re.I)
_BT_PHASE2 = re.compile(r"\bphase\s*(?:2|ii)\b(?!i)", re.I)

_BT_BTD = re.compile(
    r"breakthrough\s+therapy\s+designation|priority\s+review|"
    r"fast[\s-]?track\s+(?:designation|status)|\brmat\b|"
    r"regenerative\s+medicine\s+advanced\s+therapy|orphan\s+drug\s+designation|"
    r"\bpdufa\b|advisory\s+committee|\badcom\b",
    re.I)

_BT_POSITIVE = re.compile(
    r"\bapproves?|approved|approval|meets?|met\b|positive|overwhelmingly|"
    r"\bwins?\b|succeeds?|successful|success\b|cuts?\b|reduces?|reduction|pathologic complete response|no evidence of disease|"
    r"superior(?:ity)?|statistically\s+significant|significant(?:ly)?\s+(?:improve|benefit)|"
    r"stops?\s+trial\s+early|breakthrough\s+data|\bhits?\b|\bbeats?\b",
    re.I)

_BT_NEGATIVE = re.compile(
    r"\bfails?|failed|flunks?|misses?|missed|rejects?|rejection|"
    r"complete\s+response\s+letter|\bcrl\b|disappoint|setback|\bhalts?\b|\bpauses?\b|"
    r"falls?\s+short|\bdents?\b|safety\s+(?:concern|issue|signal)|\bstumbles?\b",
    re.I)

# Rejection framed as overcome background ("spins past FDA rejection",
# "bounces back from CRL", "despite FDA rejection"): the rejection is history,
# not the current event - it must not count as negative evidence.
_BT_HISTORICAL_REJECTION = re.compile(
    r"(?:spins?\s+past|bounces?\s+back\s+(?:from|after)|overcomes?|despite|"
    r"after|following|moves?\s+past|shrugs?\s+off)"
    r"[^.]{0,45}?(?:rejection|rejects|complete\s+response\s+letter|\bcrl\b)",
    re.I)

# Tickers that are also ordinary English words (from the user's desktop monitor):
# exchange-style mentions stay valid, but a bare "(EDIT)" is treated as prose.
BT_COMMON_WORD_TICKERS = {"IRON", "HELP", "VIR", "CURE", "EDIT", "BEAM", "FATE", "BLUE",
                          "GOLD", "ARROW", "FOLD", "WAVE", "TIDE", "RARE", "AURA"}

# Acronyms that look like parenthesized tickers but are not
_BT_TICKER_STOP = {
    "FDA", "EMA", "MHRA", "CRL", "BTD", "RMAT", "PDUFA", "NDA", "BLA", "ANDA",
    "ESMO", "ASCO", "ASH", "AHA", "EHA", "AACR", "NYSE", "NASDAQ", "AMEX",
    "CEO", "CFO", "COO", "CMO", "USA", "ETF", "IPO", "HIV", "DNA", "RNA",
    "MRNA", "EBITDA", "ADHD", "PTSD", "NASH", "MASH", "NSCLC", "SMA", "RSI",
    "IT", "US", "UK", "EU", "PH", "II", "III", "IV",
}


_BT_SPECULATIVE = re.compile(
    r"\bcould\s+(?:get|win|receive|gain|secure|land)|\bmight\s+(?:get|win|receive)|"
    r"\bmay\s+(?:get|win|receive)|poised\s+to\s+(?:win|get|receive)|"
    r"expected\s+to\s+(?:win|get|receive)|seeks?\s+(?:fda\s+)?(?:approval|clearance)|"
    r"files?\s+for\s+(?:fda\s+)?(?:approval|clearance)",
    re.I)

_BT_FAIL_MEET = re.compile(
    r"(?:fails?|does\s+not|did\s+not|do\s+not)\s+(?:to\s+)?meet|"
    r"miss(?:es|ed)?\s+(?:the\s+|its\s+)?(?:key\s+|primary\s+|main\s+)?endpoint|"
    r"f(?:ails?|ell)\s+(?:its\s+|the\s+)?(?:primary\s+)?endpoint|fell\s+short",
    re.I)


def breakthrough_direction(title):
    """1 = positive readout/approval, -1 = failure/rejection, 0 = unclear."""
    t = title or ""
    # 'HER2-positive' / 'PD-L1-negative' name the disease subtype, not the
    # readout direction; drop hyphenated subtype mentions before scoring words.
    t = re.sub(r"\b[A-Za-z0-9]+-(?:positive|negative)\b", " ", t, flags=re.I)
    t2 = _BT_FAIL_MEET.sub(" ", t)        # 'fails to meet' is not a positive 'meet'
    th = _BT_HISTORICAL_REJECTION.sub(" ", t2)   # drop overcome-history rejections
    pos = bool(_BT_POSITIVE.search(th))
    neg = bool(_BT_NEGATIVE.search(th)) or t2 != t
    if pos and not neg:
        return 1
    if neg and not pos:
        return -1
    return 0


_BT_TRIAL_REG = re.compile(
    r"\bIND\b|investigational new drug|(?:clinical trial|phase\s*[1-3iv]+)\s+application|"
    r"(?:to|for)\s+(?:initiat(?:e|ion)|begin|start|conduct|commence).{0,65}(?:trial|study|phase)|"
    r"(?:clears?|clearance|authoriz\w*|approval)\s+(?:of|for)\s+(?:its\s+|the\s+|a\s+)?(?:first\s+|new\s+)?(?:clinical\s+)?(?:trial|study)\b", re.I)
_BT_FILING = re.compile(r"\b(?:files?|filed|filing|submits?|submitted|submission|applies|application accepted)\b", re.I)
_BT_DEVICE = re.compile(r"\b(?:blood test|diagnostic(?: test)?|medical device|multi.cancer (?:detection|blood)|in vitro diagnostic)\b", re.I)
_BT_MARKET_CONTEXT = re.compile(r"\b(?:indication|prescri\w+|sNDA|NDA|BLA|treat\w*|drug|therapy|vaccine|"
                                r"tablet|injection|label expansion|marketing|brand|obesity|weight[ -](?:loss|management|reduction))\b", re.I)
_BT_ADMIN = re.compile(r"\b(?:layoffs?|staff cuts?|cuts? .{0,20}staff|reduces? .{0,24}(?:headcount|workforce)|"
                       r"ahead of|gears up for|plans? to (?:start|launch))\b", re.I)


def _bt_title_only(title):
    # The RSS source element is removed by the feed parser when possible.
    # This fallback handles older cached headlines and comparison fixtures.
    return re.sub(r"\s+[-–—|]\s+[^-–—|]{1,55}$", "", title or "").strip()


def classify_breakthrough(title):
    """Classify one headline as a biotech breakthrough event.
    Returns {"cat", "sev", "dir"} or None when the headline is not a serious
    event (early phase, trial ops, analyst noise, evergreen).

    Severity: 4 = practice-changing (FDA approval, positive phase 3),
              3 = major (phase 3 readout of any direction, CRL),
              2 = notable (positive phase 2, regulatory designations),
              1 = minor (phase 2 readout without a clear positive result)."""
    t = _bt_title_only(title)
    if not t or is_evergreen(t) or _BT_SKIP.search(t) or _BT_ADMIN.search(t):
        return None
    if _BT_HOLD.search(t):
        return {"cat": "hold", "sev": 3, "dir": -1}
    if _BT_TRIAL_REG.search(t):
        if _BT_SPECULATIVE.search(t) or _BT_FILING.search(t) and not _BT_APPROVAL.search(t):
            return {"cat": "trial_filing", "sev": 1, "dir": 0}
        if _BT_APPROVAL.search(t) or re.search(r"\b(?:IND|CTA)\s+(?:clearance|authorization|approval)\b", t, re.I):
            return {"cat": "trial_auth", "sev": 2, "dir": 0}
    if _BT_APPROVAL.search(t):
        if _BT_SPECULATIVE.search(t):
            # expecting a future approval is not an approval event
            return {"cat": "spec", "sev": 2, "dir": 0}
        if _BT_DEVICE.search(t):
            return {"cat": "device", "sev": 3, "dir": 0}
        if not _BT_MARKET_CONTEXT.search(t):
            return {"cat": "reg_report", "sev": 2, "dir": 0}
        if re.search(r"\bgeneric\b", t, re.I):
            # a generic approval is a real approval, just lower-impact
            return {"cat": "fda", "sev": 2, "dir": 1}
        return {"cat": "fda", "sev": 4, "dir": 1}
    # A fresh readout with a clear direction outranks a historical CRL mention
    # ("spins past FDA rejection with positive phase 3 data"). A real new
    # rejection headline carries no positive readout, so it still falls to CRL.
    if _BT_PHASE3.search(t) and _BT_READOUT.search(t) and not _BT_OPS.search(t):
        d = breakthrough_direction(t)
        if d:
            return {"cat": "phase3", "sev": 4 if d == 1 else 3, "dir": d}
    if _BT_PHASE2.search(t) and _BT_READOUT.search(t) and not _BT_OPS.search(t):
        d = breakthrough_direction(t)
        if d:
            return {"cat": "phase2", "sev": 2 if d == 1 else 1, "dir": d}
    if _BT_CRL.search(t):
        return {"cat": "crl", "sev": 3, "dir": -1}
    if _BT_PHASE3.search(t) and _BT_READOUT.search(t) and not _BT_OPS.search(t):
        return {"cat": "phase3", "sev": 3, "dir": 0}
    if _BT_PHASE2.search(t) and _BT_READOUT.search(t) and not _BT_OPS.search(t):
        return {"cat": "phase2", "sev": 1, "dir": 0}
    if _BT_STRONG_READOUT.search(t) and _BT_BIO_CONTEXT.search(t) and not _BT_OPS.search(t):
        # the phase is unknown from the headline, so this can rank "major"
        # (3) at most - never the proven-phase-3/approval tier (4)
        d = breakthrough_direction(t)
        return {"cat": "readout", "sev": 3 if d else 2, "dir": d}
    if _BT_BTD.search(t):
        return {"cat": "btd", "sev": 2, "dir": 1}
    return None


def extract_tickers(text):
    """Exchange-style tickers from a headline: '(NASDAQ: MRNA)', '(NYSE: MRK)'
    or a bare parenthesized '(MRNA)'. Acronyms (FDA, ESMO, ...) never match."""
    t = text or ""
    out = []
    # Exchange-prefixed mentions are always tickers, even when the symbol is
    # also an acronym or common word ("NASDAQ: MRNA" is Moderna, not mRNA).
    for m in re.finditer(
            r"(?:\(\s*)?(?i:NASDAQ|NYSE\s*American|NYSEARCA|NYSE|AMEX|ENXT[A-Z]{2}|EPA|ETR|LSE|SWX|TSE|TSX)\s*:\s*([A-Z][A-Z0-9.\-]{0,6})(?:\s*\))?", t):
        if m.group(1) not in out:
            out.append(m.group(1))
    for m in re.finditer(r"\(\s*([A-Z]{2,5})\s*\)", t):
        tk = m.group(1)
        if tk not in _BT_TICKER_STOP and tk not in BT_COMMON_WORD_TICKERS and tk not in out:
            out.append(tk)
    return out


def _bt_norm_name(name):
    n = re.sub(r"[^a-z0-9 &\-]+", " ", (name or "").lower())
    n = re.sub(r"\b(inc|corp|corporation|co|ltd|plc|llc|lp|sa|ag|nv|se|spa|asa|ab|oyj)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _bt_first_word(name):
    toks = [t for t in re.split(r"[^A-Za-z0-9&\-]+", name or "") if t]
    skip = {"the", "inc", "corp", "ltd", "plc", "llc"}
    for t in toks:
        if t.lower() not in skip:
            return t.lower()
    return ""


def build_bt_lexicon(ticker_names=None):
    """alias(lowercase) -> ticker. Curated aliases first; then each {ticker: name}
    map (S&P 500 cache, biotech watchlist) contributes its normalized full name
    and its first distinctive word. Tickers with an empty-string alias are known
    to be private/unlisted and resolve to nothing on purpose."""
    lex = {k: v for k, v in BT_COMPANY_ALIASES.items() if v}
    for ticker, name in (ticker_names or {}).items():
        norm = _bt_norm_name(name)
        if norm and len(norm) >= 4:
            lex.setdefault(norm, ticker.upper())
        first = _bt_first_word(name)
        if len(first) >= 5 and first not in BT_ALIAS_STOP:
            lex.setdefault(first, ticker.upper())
    return lex


# Ordinary-English words that appear as the first word of a company name in the
# full-biotech universe (~750 names). A bare-word alias for these would tag
# everyday headlines ("climate summit"), so universe aliases skip them. The
# 37-name watchlist lexicon keeps its existing behavior.
BT_ALIAS_STOP_UNIVERSE = {
    "acumen", "actuate", "adaptive", "arrowhead", "assembly", "atrium", "bicycle",
    "boundless", "bright", "cardio", "century", "champions", "compass", "connect",
    "context", "creative", "crescent", "denali", "design", "dogwood", "electra",
    "emergent", "foghorn", "fortress", "fulcrum", "generate", "generation",
    "gossamer", "greenland", "harmony", "impact", "insight", "integer",
    "intensity", "jaguar", "journey", "jupiter", "lantern", "legend", "lexicon",
    "milestone", "molecular", "mustang", "nature", "obsidian", "ocular",
    "odyssey", "outlook", "outset", "passage", "perspective", "prelude",
    "prestige", "protagonist", "purple", "quantum", "revelation", "revolution",
    "rhythm", "rocket", "royalty", "scholar", "serina", "silence", "solana",
    "spruce", "stablecoin", "structure", "summit", "sunshine", "tectonic",
    "tempest", "trinity", "universe", "upstream", "viking", "voyager", "werewolf",
}


def add_bt_name_aliases(lexicon, ticker_names):
    """Extend a breakthrough lexicon with a large company universe. Full
    normalized names always; first-word aliases only when long and not a common
    English word - with ~750 companies, bare-word matches must stay conservative."""
    for ticker, name in (ticker_names or {}).items():
        norm = _bt_norm_name(name)
        if norm and len(norm) >= 4:
            lexicon.setdefault(norm, ticker.upper())
        first = _bt_first_word(name)
        if (len(first) >= 6 and first not in BT_ALIAS_STOP
                and first not in BT_ALIAS_STOP_UNIVERSE):
            lexicon.setdefault(first, ticker.upper())
    return lexicon


def biotech_universe_from_screener(rows):
    """Nasdaq screener rows -> {ticker: company name} for US biotech common
    equity (Health Care sector, Biotechnology industry, positive market cap).
    Units, warrants, rights and preferred shares are not scannable equity."""
    out = {}
    for r in rows or []:
        try:
            if (r.get("sector") or "") != "Health Care":
                continue
            if not (r.get("industry") or "").startswith("Biotechnology"):
                continue
            if float(r.get("marketCap") or 0) <= 0:
                continue
            sym = (r.get("symbol") or "").strip().upper().replace("/", "-")
            if not sym or not sym.replace("-", "").isalpha() or len(sym) > 6:
                continue
            raw_name = (r.get("name") or "").strip()
            if re.search(r"\b(warrants?|units?|rights?|preferred)\b|%|notes? due",
                         raw_name, re.I):
                continue
            name = re.sub(
                r"\s+(Common Stock|Ordinary Shares|American Depositary.*|Class [A-Z].*)$",
                "", raw_name)
            out[sym] = name
        except Exception:
            continue
    return out


def companies_in_text(text, lexicon):
    """Tickers of lexicon companies mentioned in text, longest aliases first."""
    t = " " + re.sub(r"[^A-Za-z0-9&\- ]+", " ", (text or "").lower()) + " "
    found = []
    for alias in sorted(lexicon, key=len, reverse=True):
        if not alias or len(alias) < 3:
            continue
        if re.search(r"(?<![a-z0-9&\-])" + re.escape(alias) + r"(?![a-z0-9\-])", t):
            tk = lexicon[alias]
            if tk and tk not in found:
                found.append(tk)
    return found


_BT_COMMON_NEWS = {"fda", "approval", "approves", "approved", "treatment", "hepatitis",
                   "cancer", "results", "announces", "patients", "therapy",
                   "chronic", "disease", "receives", "positive", "negative",
                   "melanoma", "prostate", "leukemia", "lymphoma", "myeloma",
                   "diabetes", "alzheimers", "oncology", "vaccine", "antibody",
                   "phase", "trial", "study", "data"}

# Generic English words that are also the first word of a company name
# ("First Solar" -> "first"): never a reliable company mention on their own.
BT_ALIAS_STOP = {"first", "global", "general", "united", "american", "national",
                 "advanced", "modern", "central", "western", "eastern", "southern",
                 "northern", "group", "holdings", "capital", "royal", "pacific"}


_BT_TITLE_STOP = {"the", "a", "an", "and", "or", "of", "in", "on", "for", "to",
                  "with", "by", "as", "at", "from", "after", "over", "its", "his",
                  "says", "new", "early", "posts", "post", "amid", "what", "why",
                  "how", "first", "early", "leak"}


def _bt_title_tokens(title):
    t = (title or "").lower()
    t = re.sub(r"^\s*[^:]{0,25}:\s", " ", t)          # drop outlet prefix like "ESMO:"
    # drop outlet suffix like " - Pharmaceutical Executive": Google News appends
    # the source name, and those tokens otherwise dominate the overlap rule and
    # merge different events from the same outlet.
    t = re.sub(r"\s+[-–—|]\s+\S[^-–—|]{0,50}$", " ", t)
    toks = set(re.findall(r"[a-z0-9]{3,}", t))
    return {x for x in toks if x not in _BT_TITLE_STOP}


def _bt_norm_title(t):
    """Lowercase, collapse non-alnum: identifies the same article across
    republishes, independent of batch composition."""
    return re.sub(r"\W+", " ", (t or "").lower()).strip()


# A small list of observed names, not a classifier or a source of FDA claims.
# A named asset still cannot override a conflicting explicit sponsor.
_BT_ASSET_ALIASES = {
    'glemway': 'glemway', 'cagrisema': 'glemway', 'azetukalner': 'azetukalner', 'x-nova2': 'x-nova2',
    'galleri': 'galleri', 'khondaya': 'ianalumab', 'ianalumab': 'ianalumab',
    'tulisokibart': 'tulisokibart',
}
_BT_COMPETITOR = re.compile(r"\b(?:in (?:the |a )?race with|competes? with|against rival|unlike|compared (?:with|to)|amid competition (?:from|with)|rivalry with)\b", re.I)
_BT_ACTION = re.compile(r"\b(?:wins?|gets?|receives?|secures?|announces?|reports?|obtains?|shows?|posts?|meets?|misses?|gets?|approves?|approved|clears?|authorizes?|rejects?)\b", re.I)
_BT_REG_LEAD = re.compile(r"^(?:(?:U\.?S\.?|the)\s+)?FDA\s+(?:approves?|clears?|authorizes?|rejects?|oks?|o\.k\.s)\b", re.I)
_BT_PRODUCT_AFTER = re.compile(r"\b(?i:approves?|clears?|authorizes?|rejects?|oks?)\s+(?i:the\s+)?(?!(?i:first|new|expanded|generic|of)\b)([A-Z][a-z][A-Za-z0-9-]{3,})(?=\s+(?:for|as)\b)")
_BT_DRUG_CODE = re.compile(r"\b(?:[A-Z]{2,7}-?\d{2,5}[A-Z]?|[A-Z]{2,10}[-‑]\d{1,5})\b")
_BT_BIO_OBESITY = re.compile(r"obesity|weight[ -](?:loss|management|reduction)", re.I)
_BT_BIO_COMBO = re.compile(r"combination.{0,22}glp[ -]?1|next[ -]gen(?:eration)?", re.I)
_BT_ID_NOISE = re.compile(r"^(?:GLP|F[AD]A|CDKL|HER|SARS|COVID|AT|PD|TYPE|ASCO|ESMO)\d*$", re.I)


def breakthrough_identity(item, lexicon):
    """Return conservative sponsor and event aliases; the rest are mentions, not owners."""
    title = _bt_title_only(item.get('title'))
    core = _BT_COMPETITOR.split(title, maxsplit=1)[0]
    # FDA-leading headlines name a recipient or the asset's possessive sponsor.
    # Actor-leading headlines name the actor before the event verb. A generic
    # post-verb company mention cannot take over the ticker.
    action = _BT_ACTION.search(core)
    if item.get('sponsors'):
        subject = item['sponsors'][0]
    elif item.get('sponsor'):
        subject = item['sponsor']
    elif _BT_REG_LEAD.match(core):
        obj = _BT_REG_LEAD.sub('', core).strip()
        possessive = re.match(r"([A-Za-z0-9 .&+-]{2,65})['’]s\b", obj, re.I)
        byline = re.search(r"\b(?:produced by|developed by|made by|manufactured by|from)\s+([A-Za-z0-9&.-]+(?:\s+[A-Za-z0-9&.-]+){0,3})(?=$|[,;:])", obj, re.I)
        subject = possessive[1] if possessive else byline[1] if byline else re.split(r"\s+(?:for|as|to treat|in|after)\s+", obj, maxsplit=1, flags=re.I)[0]
        if not possessive and not byline and len(subject.split()) > 3:
            subject = ''
    else:
        subject = core[:action.start()] if action else core
        subject = re.split(r"\s+(?:stock|shares|after|following|amid)\b", subject, maxsplit=1, flags=re.I)[0]
    names = companies_in_text(subject, lexicon)
    explicit = extract_tickers(subject)
    actors = sorted(set(names + explicit))
    owner = actors[0] if len(actors) == 1 else ''
    low = core.lower().replace('‑','-')
    assets = {norm for alias,norm in _BT_ASSET_ALIASES.items()
              if re.search(r'(?<![\w-])'+re.escape(alias)+r'(?![\w-])', low)}
    if item.get('asset'):
        assets.add(item['asset'].lower().strip())
    assets.update(m[0].lower().replace('‑','-') for m in _BT_DRUG_CODE.finditer(core)
                  if not m[0].startswith('NCT') and not _BT_ID_NOISE.match(m[0].replace("-", "")))
    m=_BT_PRODUCT_AFTER.search(core)
    if m:
        word=m[1].lower()
        if word not in lexicon and word not in {'fda','treatment','primary','combination','clinical','late-onset','marketing','expanded'}:
            assets.add(_BT_ASSET_ALIASES.get(word,word))
    if item.get('nct'):
        assets.add(item['nct'].lower())
    # Narrow description bridge when the named Novo event lacks its brand in a
    # second headline. Never infer a company from an anonymous obesity headline.
    bridge = bool(item.get('cat') == 'fda' and _BT_BIO_OBESITY.search(core)
                  and ((owner == 'NVO' and _BT_BIO_COMBO.search(core)) or 'glemway' in assets
                       or (owner == 'NVO' and bool(re.search(r'\b(?:brand )?new (?:weekly |combination )?weight[ -]loss drug\b',core,re.I)))
                       or (not owner and re.search(r"combination.{0,22}glp[ -]?1", core, re.I))))
    return owner, sorted(assets), 'combination-glp1-obesity' if bridge else ''


def cluster_breakthroughs(items):
    """Group by milestone and sponsor/asset evidence. Never union unrelated tickers.

    Exact syndicated headlines, matching product/trial IDs and a narrow
    descriptive bridge can corroborate an event. Shared sponsor words, general
    terms and neighboring tickers are not proof that two milestones are one.
    """
    def ts(it): return it.get('pub_ts') or 0
    def weight(it): return (bool(it.get('official')), bool(it.get('owner')), bool(it.get('assets')), it['sev'], ts(it))
    def category(it): return it.get('cat') == 'fda' and it.get('variant') or ''
    def matches(c,it):
        a=c['articles'][0]
        if c['cat'] != it['cat'] or (c['dir'] and it['dir'] and c['dir'] != it['dir']): return False
        if c['owner'] and it.get('owner') and c['owner'] != it['owner']: return False
        if category(a) != category(it):return False
        nct=it.get('nct'); ncts=c['ncts']
        if nct and ncts and nct not in ncts:return False
        if _bt_norm_title(_bt_title_only(it['title'])) in c['_titles']:return True
        if not ts(it) or not ts(a) or abs(ts(a)-ts(it)) > 5*86400:return False
        if set(it.get('assets') or []) & c['_assets']:return True
        return bool(it.get('bridge') and it['bridge']==c['_bridge'] and (it.get('owner') or c['owner'])
                    and abs(ts(a)-ts(it)) <= 2*86400
                    and (not it.get('assets') or not c['_assets'] or 'glemway' in c['_assets'] and 'glemway' in it['assets']))
    valid=[it for it in items if it.get('title') and it.get('cat')]
    clusters=[]
    for it in sorted(valid,key=weight,reverse=True):
        possible=[c for c in clusters if matches(c,it)]
        c=possible[0] if len(possible)==1 else None
        if c is None:
            c={'cat':it['cat'],'dir':it['dir'],'owner':it.get('owner',''),'articles':[],
               '_titles':set(),'_assets':set(),'_bridge':'','ncts':[]}
            clusters.append(c)
        c['_titles'].add(_bt_norm_title(_bt_title_only(it['title'])))
        c['_assets'].update(it.get('assets') or [])
        c['_bridge']=c['_bridge'] or it.get('bridge','')
        c['owner']=c['owner'] or it.get('owner','')
        c['dir']=c['dir'] or it['dir']
        if it.get('nct') and it['nct'] not in c['ncts']:c['ncts'].append(it['nct'])
        if it.get('link') not in {a.get('link') for a in c['articles']} and len(c['articles'])<10:
            c['articles'].append(it)
    out=[]
    for c in clusters:
        a=max(c['articles'],key=weight)
        sources=[]; seen=set()
        for it in sorted(c['articles'],key=lambda x:(bool(x.get('official')), bool(x.get('issuer')), {'Reuters':2,'NBC News':1}.get(x.get('source'),0), weight(x)),reverse=True):
            href=it.get('link'); source=it.get('source') or 'מקור הדיווח'
            stamp=source.casefold()
            if href and stamp not in seen:
                seen.add(stamp);sources.append({'source':source,'link':href})
        label={k:a.get(k) for k in ('title','link','date','pub_ts')}
        out.append({**label,'cat':c['cat'],'dir':c['dir'],'sev':max(x['sev'] for x in c['articles']),
                    'tickers':[c['owner']] if c['owner'] else [],'companies':[],
                    'sources':sources[:6],'ncts':c['ncts'],'official':any(x.get('official') for x in c['articles']),
                    'articles':c['articles']})
    out.sort(key=lambda c:(c['sev']>=3 and c['official'],c['sev'],c['official'],c['pub_ts'] or 0),reverse=True)
    return out


def three_day_marker(closes, window=15, crash_thresh=-4.0, exclude_last=False):
    """'3-day rule' timing marker for dip candidates.

    Trader heuristic: after a crash/extreme down day, wait 3 full trading
    sessions before considering entry. We anchor on the MOST RECENT session in
    the window whose daily drop was at least crash_thresh percent, and count
    full sessions since it. Pass split-ADJUSTED closes so a split is not
    mistaken for a crash. exclude_last=True drops the final bar (a partial,
    still-forming live session): only completed sessions count.

    Returns None when no crash day exists in the window (rule not triggered),
    else {"days_since": int, "drop_pct": float, "ok": days_since >= 3}.
    Informational timing signal only - not a buy signal.
    """
    if not closes or len(closes) < 6:
        return None
    if exclude_last:
        closes = closes[:-1]
    if len(closes) < 6:
        return None
    seg = closes[-(window + 1):]
    last_i, last_r = None, 0.0
    for i in range(1, len(seg)):
        prev = seg[i - 1]
        if prev <= 0:
            continue
        r = (seg[i] - prev) / prev * 100.0
        if r <= crash_thresh:
            last_i, last_r = i, r
    if last_i is None:
        return None
    days_since = len(seg) - 1 - last_i
    return {"days_since": days_since, "drop_pct": last_r, "ok": days_since >= 3}
