"""Usage summary for the admin homepage and the UserAction list."""
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from django.utils import timezone

from .models import Treatment

# Explorer filter key -> label, as the Explorer names them.
FILTERS = {
    'crops': 'Crop', 'management': 'Tillage / land use', 'system': 'Farming system',
    'fertilizer': 'Fertilizer form', 'controls': 'Zero-N controls',
    'environment': 'Env covariates', 'soil': 'Soil measurements',
    'instruments': 'Flux instrument', 'continent': 'Continent', 'country': 'Country',
    'years': 'Experiment duration',
}
TOP = 8


def chosen(filters):
    """{key: [values]} for the filters actually set. The log holds whatever the browser
    posted, so anything that isn't a list of text (or a pair of years) is ignored."""
    out = {}
    for key in FILTERS:
        values = filters.get(key) if isinstance(filters, dict) else None
        if not isinstance(values, list):
            continue
        if key == 'years':
            if len(values) == 2 and all(isinstance(v, (int, float)) for v in values):
                out[key] = [f'{values[0]}–{values[1]} years']
        else:
            values = sorted({v for v in values if isinstance(v, str) and v})
            if values:
                out[key] = values
    return out


def describe_filters(filters):
    return '; '.join(f"{FILTERS[k]}: {', '.join(v)}" for k, v in chosen(filters).items()) or 'No filters'


def _bars(counts, total=None, top=TOP):
    """Rows for a bar list, largest first. Bars are scaled to total, or to the largest."""
    rows = sorted(counts.items(), key=lambda r: (-r[1], str(r[0])))[:top]
    scale = total or (rows[0][1] if rows else 1)
    return [{'label': label, 'n': n, 'width': round(100 * n / scale, 1),
             'pct': round(100 * n / total) if total else None} for label, n in rows]


def _sessions(pairs, total=None, top=TOP):
    """Bars counting distinct sessions, so one person re-running a search counts once."""
    seen = defaultdict(set)
    for label, session in pairs:
        seen[label].add(session)
    return _bars({label: len(s) for label, s in seen.items()}, total, top)


def _timeline(rows, since):
    """Sessions and downloads from since (or the first action) through today: per day up to a month,
    per week up to half a year, then per month."""
    days = [r['timestamp'].date() for r in rows]
    first, last = min(days + ([since.date()] if since else [])), timezone.now().date()
    span = (last - first).days
    unit = 'day' if span <= 31 else 'week' if span <= 26 * 7 else 'month'

    def start(day):
        return {'day': day, 'week': day - timedelta(days=day.weekday()), 'month': day.replace(day=1)}[unit]

    sessions, downloads = defaultdict(set), Counter()
    for r, day in zip(rows, days):
        sessions[start(day)].add(r['session_key'])
        downloads[start(day)] += r['action_type'] == 'DOWNLOAD_CART'
    points, day = [], start(first)
    while day <= last:
        points.append({'label': day.strftime('%b %Y' if unit == 'month' else '%-d %b'),
                       'sessions': len(sessions[day]), 'downloads': downloads[day]})
        day = start(day + timedelta(days={'day': 1, 'week': 7, 'month': 32}[unit]))
    return {'unit': unit, 'points': points}


def summarize(queryset, since=None):
    """Totals for the queryset; since is the start of the period it was filtered to, if any."""
    # ponytail: totals up in Python on every page view; fine to ~100k rows, then
    # default the date filter to the past year.
    rows = list(queryset.order_by().values(
        'session_key', 'action_type', 'filters', 'download_ids', 'result_count', 'timestamp'))
    if not rows:
        return None
    everyone = {r['session_key'] for r in rows}
    searches = [(r, chosen(r['filters'])) for r in rows if r['action_type'] == 'EXPLORE']
    downloads = [r for r in rows if r['action_type'] == 'DOWNLOAD_CART']
    filtered = [(r, f) for r, f in searches if f]
    empty = [(r, f) for r, f in filtered if r['result_count'] == 0]
    downloaders = {r['session_key'] for r in downloads}

    # What the downloaded treatments were. Ids no longer in the database are skipped.
    ids = {r['pk']: r for r in Treatment.objects.filter(
        pk__in={i for r in downloads for i in r['download_ids'] or []}).values(
        'pk', 'PrimaryCrop', 'ExperimentID__SiteID__Country', 'ExperimentID__PubID',
        'ExperimentID__PubID__LeadAuthor', 'ExperimentID__PubID__PubYear',
        'ExperimentID__PubID__PubTitle')}
    crops, countries, studies, titles = Counter(), Counter(), Counter(), {}
    for r in downloads:
        got = [ids[i] for i in r['download_ids'] or [] if i in ids]
        crops.update({t['PrimaryCrop'] for t in got if t['PrimaryCrop']})
        countries.update({t['ExperimentID__SiteID__Country'] for t in got} - {None, ''})
        studies.update({t['ExperimentID__PubID'] for t in got})
        for t in got:
            titles[t['ExperimentID__PubID']] = (
                f"{t['ExperimentID__PubID__LeadAuthor'] or 'Unknown'} {t['ExperimentID__PubID__PubYear'] or ''}".strip(),
                t['ExperimentID__PubID__PubTitle'] or '')
    study_bars = _bars(studies)
    for bar in study_bars:
        bar['label'], bar['title'] = titles[bar['label']]

    return {
        'tiles': [
            ('Sessions', len(everyone)),
            ('Searches', len(searches)),
            ('Downloads', len(downloads)),
            ('Typical download', f"{median(r['result_count'] or 0 for r in downloads):g} treatments" if downloads else '–'),
        ],
        'timeline': _timeline(rows, since),
        'steps': [{'label': label, 'n': len(s), 'pct': round(100 * len(s) / len(everyone)),
                   'width': round(100 * len(s) / len(everyone), 1)} for label, s in (
            ('Searched the map', {r['session_key'] for r, _ in searches}),
            ('Used at least one filter', {r['session_key'] for r, _ in filtered}),
            ('Hit a search with no results', {r['session_key'] for r, _ in empty}),
            ('Downloaded data', downloaders))],
        'filters': _sessions(((FILTERS[k], r['session_key']) for r, f in filtered for k in f),
                             len(everyone), len(FILTERS)),
        'values': [{'title': FILTERS[k], 'bars': bars} for k in FILTERS if (bars := _sessions(
            (v, r['session_key']) for r, f in filtered for v in f.get(k, [])))],
        'empty': _sessions((describe_filters(r['filters']), r['session_key']) for r, _ in empty),
        'downloaded': [{'title': t, 'bars': b} for t, b in (
            ('Crop', _bars(crops)), ('Country', _bars(countries)), ('Study', study_bars)) if b],
    }
