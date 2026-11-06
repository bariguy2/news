"""Explainable, cost-free interest ranking; broad categories are filtered in SQL."""

from collections import Counter, deque
from datetime import UTC, datetime
from html import unescape
import re

ALIASES = {
    'Artificial intelligence': ['AI', 'LLM', 'LLMs', 'artificial intelligence', 'machine learning', 'large language model', 'generative ai'],
    'Cybersecurity': ['cybersecurity', 'ransomware', 'data breach', 'cyberattack'],
    'Consumer technology': ['smartphone', 'iphone', 'android', 'consumer electronics'],
    'Software & development': ['software', 'programming', 'open source', 'developer tools'],
    'Startups': ['startup', 'startups', 'venture capital'],
    'Gaming': ['gaming', 'video games', 'playstation', 'xbox', 'nintendo'],
    'Space technology': ['satellite', 'spacecraft', 'rocket', 'space launch'],
    'Finance & banking': ['banking', 'bank', 'banks', 'finance', 'interest rates'],
    'Technology': ['technology', 'semiconductor', 'software'],
    'Healthcare': ['healthcare', 'hospital', 'pharmaceutical'],
    'Energy': ['energy', 'oil', 'gas', 'renewables'],
    'Real estate': ['real estate', 'housing', 'mortgage'],
    'Retail & consumer goods': ['retail', 'consumer goods', 'supermarket'],
    'Automotive': ['automotive', 'automaker', 'electric vehicle'],
    'Media & entertainment': ['entertainment', 'film', 'television', 'streaming'],
    'Basketball': ['basketball', 'nba', 'wnba'],
    'Soccer': ['soccer', 'premier league', 'champions league', 'fifa'],
    'American football': ['american football', 'nfl', 'super bowl'],
    'Baseball': ['baseball', 'mlb'],
    'Ice hockey': ['ice hockey', 'nhl'],
    'Tennis': ['tennis', 'wimbledon', 'atp', 'wta'],
    'Motorsport': ['motorsport', 'formula one', 'formula 1', 'nascar', 'indycar'],
    'Golf': ['golf', 'pga', 'lpga'],
    'North America': ['north america', 'united states', 'canada', 'mexico'],
    'Latin America': ['latin america', 'brazil', 'argentina', 'chile', 'colombia', 'peru'],
    'Europe': ['europe', 'european', 'united kingdom', 'france', 'germany', 'ukraine'],
    'Asia': ['asia', 'china', 'india', 'japan', 'south korea', 'indonesia'],
    'Africa': ['africa', 'african', 'nigeria', 'kenya', 'south africa', 'sudan'],
    'Middle East': ['middle east', 'israel', 'palestine', 'gaza', 'iran', 'lebanon'],
    'Oceania': ['oceania', 'australia', 'new zealand', 'fiji', 'pacific islands'],
    'International relations': ['diplomacy', 'diplomatic', 'united nations', 'treaty', 'sanctions'],
    'Space & astronomy': ['astronomy', 'space', 'planet', 'galaxy', 'nasa'],
    'Climate & environment': ['climate', 'environment', 'biodiversity', 'emissions'],
    'Medicine & health': ['medicine', 'health', 'vaccine', 'clinical trial'],
    'Biology': ['biology', 'genetics', 'genome', 'cell', 'species'],
    'Physics': ['physics', 'quantum', 'particle'],
    'Earth science': ['earth science', 'geology', 'earthquake', 'volcano', 'ocean'],
}


def normalized(text):
    return ' '.join(re.findall(r'\w+', unescape(re.sub(r'<[^>]*>', ' ', text)).casefold()))


def ranking_terms(interests):
    """Share exact normalized scoring terms with the PostgreSQL feed query."""
    result = {}
    for category, profile in interests.items():
        if not isinstance(profile, dict):
            continue
        topics = profile.get('topics', [])
        topic_terms = [alias for topic in topics if isinstance(topic, str)
                       for alias in [topic, *ALIASES.get(topic, [])]]
        teams = profile.get('teams', {})
        team_terms = [team for sport, names in teams.items() if sport in topics
                      for team in names if isinstance(team, str)] if isinstance(teams, dict) else []
        def normalize_terms(terms):
            return sorted({normalized(term) for term in terms
                           if len(normalized(term)) >= 3 or normalized(term) == 'ai'})
        result[category] = (normalize_terms(topic_terms), normalize_terms(team_terms))
    return result


def patterns(interests):
    def compile_terms(terms):
        return re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(t) for t in terms) + r')(?!\w)') if terms else None
    return {category: (compile_terms(topics), compile_terms(teams))
            for category, (topics, teams) in ranking_terms(interests).items()}


def rank_articles(rows, interests, limit, now=None):
    now = now or datetime.now(UTC)
    compiled = patterns(interests)
    bands = {}
    for row in rows:
        try:
            stamp = datetime.fromisoformat(row['published_at']) if row['published_at'] else None
            if stamp and stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
        except (ValueError, TypeError):
            stamp = None
        hours = max(0, (now - stamp).total_seconds() / 3600) if stamp else float('inf')
        band = next((i for i, bound in enumerate((2, 6, 24, 48)) if hours < bound), 4 if stamp else 5)
        text = normalized(row['title'] + ' ' + (row.get('raw_excerpt') or ''))
        score = 0
        for category in row.get('categories', [row['category']]):
            topic, team = compiled.get(category, (None, None))
            score = max(score, 2 if team and team.search(text) else 1 if topic and topic.search(text) else 0)
        bands.setdefault(band, []).append((score, stamp.timestamp() if stamp else 0, row['id'], row))
    ordered = {band: [item[3] for item in sorted(items, key=lambda item: item[:3], reverse=True)]
               for band, items in bands.items()}
    return diversify_bands(ordered, limit)


def diversify_bands(bands, limit):
    """Preserve the same ten-story publisher window across recency bands."""
    output = []
    recent_publishers = deque(maxlen=10)
    for band in sorted(bands):
        candidates = list(bands[band])
        while candidates and len(output) < limit:
            counts = Counter(recent_publishers)
            index = next((i for i, row in enumerate(candidates) if counts[row['publisher_key']] < 2), 0)
            row = candidates.pop(index)
            output.append(row)
            recent_publishers.append(row['publisher_key'])
        if len(output) == limit:
            break
    return output
