"""Match saved detailed interests against headline and RSS description text.

This is a local, explicit alias matcher, not semantic classification. Matching
does not require extraction, generated summaries, or additional model calls.
"""

import json
import logging
import re
import unicodedata
from html.parser import HTMLParser


logger = logging.getLogger(__name__)

# Each topic also matches its own label. Keep these aligned with the choices in
# frontend/src/interests.js; unknown/custom topic names match their full phrase.
TOPIC_ALIASES = {
    "Business": {
        "Finance & banking": "finance|financial|bank|banks|banking|interest rates|wall street",
        "Technology": "technology|tech|software|semiconductor|semiconductors|artificial intelligence",
        "Healthcare": "healthcare|health care|hospital|hospitals|pharmaceutical|pharma|drugmaker",
        "Energy": "energy|oil|gas|renewable|renewables|solar|electricity",
        "Real estate": "real estate|housing|mortgage|mortgages|property market|home prices",
        "Retail & consumer goods": "retail|retailer|retailers|consumer goods|shopping|supermarket",
        "Automotive": "automotive|automaker|automakers|car|cars|electric vehicle|electric vehicles|ev|evs",
        "Media & entertainment": "media|entertainment|film|films|movie|movies|streaming|television|music",
    },
    "Sports": {
        "Basketball": "basketball|nba|wnba|euroleague",
        "Soccer": "soccer|premier league|champions league|la liga|bundesliga|serie a|mls|fifa|uefa",
        "American football": "american football|nfl|college football|super bowl|touchdown|touchdowns",
        "Baseball": "baseball|mlb|world series|home run|home runs",
        "Ice hockey": "ice hockey|hockey|nhl|pwhl|stanley cup",
        "Tennis": "tennis|atp|wta|wimbledon|roland garros",
        "Motorsport": "motorsport|motorsports|formula 1|formula one|f1|nascar|indycar|motogp",
        "Golf": "golf|pga|lpga|ryder cup",
    },
    "Tech": {
        "Artificial intelligence": "artificial intelligence|ai|machine learning|generative ai|llm|llms|openai|chatgpt|anthropic|deepseek",
        "Cybersecurity": "cybersecurity|cyber security|cyberattack|cyberattacks|ransomware|malware|data breach|hacking",
        "Consumer technology": "consumer technology|smartphone|smartphones|iphone|android|gadget|gadgets|laptop|laptops|wearables",
        "Software & development": "software|developer|developers|programming|open source|github|coding",
        "Startups": "startup|startups|start up|start ups|venture capital|seed funding|series a|series b",
        "Gaming": "gaming|video game|video games|playstation|xbox|nintendo|esports",
        "Space technology": "space technology|spacex|blue origin|rocket|rockets|satellite|satellites|spacecraft",
    },
    "World": {
        "North America": "north america|canada|canadian|united states|u.s.|u.s.a.|usa|mexico|mexican",
        "Latin America": "latin america|south america|central america|caribbean|brazil|argentina|chile|colombia|peru|venezuela|cuba|mexico",
        "Europe": "europe|european|eu|united kingdom|u.k.|britain|british|france|french|germany|german|italy|spain|poland|ukraine|russia",
        "Asia": "asia|asian|china|chinese|japan|japanese|india|indian|korea|taiwan|pakistan|indonesia|vietnam|thailand|philippines|bangladesh",
        "Africa": "africa|african|nigeria|kenya|ethiopia|sudan|congo|egypt|morocco|ghana|somalia|sahel",
        "Middle East": "middle east|israel|israeli|palestine|palestinian|gaza|iran|iranian|iraq|syria|lebanon|yemen|saudi arabia|qatar|jordan|uae",
        "Oceania": "oceania|australia|australian|new zealand|fiji|papua new guinea|pacific islands|samoa|tonga",
        "International relations": "international relations|diplomacy|diplomatic|summit|treaty|sanctions|united nations|nato|foreign policy|ceasefire",
    },
    "Science": {
        "Space & astronomy": "space|astronomy|astronomer|astronomers|nasa|galaxy|galaxies|planet|planets|lunar|moon|mars|cosmic|telescope",
        "Climate & environment": "climate|environment|environmental|global warming|emissions|carbon|pollution|biodiversity|conservation",
        "Medicine & health": "medicine|medical|health|vaccine|vaccines|clinical trial|disease|cancer|therapy|therapies",
        "Biology": "biology|biological|genetics|genetic|genome|dna|evolution|species|organism|organisms|cell|cells",
        "Physics": "physics|physicist|physicists|quantum|particle|particles|fusion|relativity|cern",
        "Earth science": "earth science|geology|geological|earthquake|earthquakes|volcano|volcanic|ocean|oceans|tectonic|fossil|fossils",
    },
}

# Never infer a team from its city alone. Custom teams match their full name.
TEAM_ALIASES = {
    "Basketball": {
        "Toronto Raptors": "Raptors", "Los Angeles Lakers": "Lakers",
        "Boston Celtics": "Celtics", "Golden State Warriors": "Warriors",
    },
    "Soccer": {
        "Toronto FC": "Toronto F.C.", "Liverpool": "Liverpool FC",
        "Manchester United": "Man United|Man Utd", "Real Madrid": "",
        "FC Barcelona": "Barcelona|Barca|Barça|F.C. Barcelona",
    },
    "American football": {
        "Buffalo Bills": "Bills", "Kansas City Chiefs": "Chiefs",
        "Dallas Cowboys": "Cowboys", "San Francisco 49ers": "49ers",
    },
    "Baseball": {
        "Toronto Blue Jays": "Blue Jays", "New York Yankees": "Yankees",
        "Los Angeles Dodgers": "Dodgers", "Boston Red Sox": "Red Sox",
    },
    "Ice hockey": {
        "Toronto Maple Leafs": "Maple Leafs", "Montreal Canadiens": "Canadiens",
        "Edmonton Oilers": "Oilers", "Vancouver Canucks": "Canucks",
    },
    "Motorsport": {
        "Ferrari": "", "McLaren": "", "Mercedes": "", "Red Bull Racing": "Red Bull",
    },
}


def normalize(text: str) -> str:
    """Pad normalized words so AI cannot match inside 'said', for example."""
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    return " " + " ".join(words) + " "


# Start with commonly covered countries. Omit ambiguous stand-alone names
# such as Georgia, Jordan, and Turkey, and abbreviations such as CA and IN.
COUNTRY_NAMES = (
    "Argentina", "Australia", "Austria", "Bangladesh", "Belgium", "Brazil",
    "Canada", "Chile", "China", "Colombia", "Costa Rica", "Cuba", "Czechia",
    "Denmark", "Egypt", "Ethiopia", "Finland", "France", "Germany", "Ghana",
    "Greece", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq",
    "Ireland", "Israel", "Italy", "Japan", "Kenya", "Lebanon", "Malaysia",
    "Mexico", "Morocco", "Netherlands", "New Zealand", "Nigeria", "North Korea",
    "Norway", "Pakistan", "Palestine", "Peru", "Philippines", "Poland", "Portugal", "Qatar",
    "Romania", "Russia", "Saudi Arabia", "Singapore", "Somalia", "South Africa",
    "South Korea", "South Sudan", "Spain", "Sudan", "Sweden", "Switzerland",
    "Syria", "Taiwan", "Thailand", "Tunisia", "Türkiye", "Ukraine", "United Arab Emirates",
    "United Kingdom", "United States", "Venezuela", "Vietnam", "Yemen",
)
COUNTRY_LABELS = {normalize(name).strip(): name for name in COUNTRY_NAMES}
COUNTRY_LABELS.update({
    "britain": "United Kingdom", "great britain": "United Kingdom",
    "u k": "United Kingdom", "uk": "United Kingdom",
    "u s": "United States", "u s a": "United States", "usa": "United States",
    "uae": "United Arab Emirates", "u a e": "United Arab Emirates",
    "czech republic": "Czechia", "republic of korea": "South Korea",
    "turkiye": "Türkiye", "republic of turkey": "Türkiye", "viet nam": "Vietnam",
})
# Longer phrases win at the same position (South Sudan must not also tag Sudan).
COUNTRY_PATTERN = re.compile(
    r"\b(?:" + "|".join(map(re.escape, sorted(COUNTRY_LABELS, key=len, reverse=True))) + r")\b"
)
UPPERCASE_US = re.compile(r"\bUS\b")


class DescriptionText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_interests(raw: str) -> dict:
    """Read the validated saved choices, tolerating malformed legacy storage."""
    try:
        selections = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("Invalid stored focused interests; using category filters")
        return {}
    if not isinstance(selections, dict):
        return {}
    return selections


def build_interest_filters(raw: str) -> dict[str, tuple[str, ...]]:
    """Compile OR alternatives per category; selected teams narrow their sport."""
    selections = read_interests(raw)
    filters = {}
    for category, selection in selections.items():
        if not isinstance(selection, dict) or not isinstance(selection.get("topics"), list):
            continue
        topics = [topic for topic in selection["topics"] if isinstance(topic, str) and topic.strip()]
        if not topics:
            continue
        teams = selection.get("teams", {})
        if not isinstance(teams, dict):
            teams = {}
        terms = []
        for topic in topics:
            chosen = teams.get(topic) if category == "Sports" else None
            chosen = [team for team in chosen if isinstance(team, str) and team.strip()] if isinstance(chosen, list) else []
            catalog = TEAM_ALIASES.get(topic, {})
            if chosen:
                for team in chosen:
                    terms.append(team)
                    canonical = next((name for name in catalog if normalize(name) == normalize(team)), None)
                    terms.extend(catalog.get(canonical, "").split("|"))
            else:
                terms.extend((topic, *TOPIC_ALIASES.get(category, {}).get(topic, "").split("|")))
                if category == "Sports":
                    for name, aliases in catalog.items():
                        terms.extend((name, *aliases.split("|")))
        filters[category] = tuple(dict.fromkeys(normalize(term) for term in terms if term.strip()))
    return filters


def _visible_source_text(article) -> str:
    description = DescriptionText()
    description.feed(article["raw_excerpt"] or "")
    return article["title"] + " " + " ".join(description.parts)


def source_text(article) -> str:
    """Normalize only the headline and visible RSS description text."""
    return normalize(_visible_source_text(article))


def matches_interests(article, filters: dict[str, tuple[str, ...]], *, text: str | None = None) -> bool:
    alternatives = filters.get(article["category"])
    if alternatives is None:
        return True
    text = text if text is not None else source_text(article)
    return any(term in text for term in alternatives)


def subcategory_tags(article, interests: dict | None = None) -> list[dict]:
    """Label source mentions, independent of which interests the reader chose.

    Catalog teams (including opponents) and countries are recognized in broad feeds too.
    Saved custom topics/teams are also recognized by their full names. Badges
    never come from preferences alone, generated output, or publisher names.
    """
    visible = _visible_source_text(article)
    text = normalize(visible)
    countries = dict.fromkeys(COUNTRY_LABELS[match.group()] for match in COUNTRY_PATTERN.finditer(text))
    if UPPERCASE_US.search(visible):
        countries.setdefault("United States", None)
    country_keys = {normalize(country) for country in countries}
    category = article["category"]
    selection = (interests or {}).get(category, {})
    selection = selection if isinstance(selection, dict) else {}
    topics = dict(TOPIC_ALIASES.get(category, {}))
    custom_topics = selection.get("topics", [])
    if isinstance(custom_topics, list):
        for topic in custom_topics:
            if isinstance(topic, str) and topic.strip():
                topics.setdefault(topic, "")
    selected_teams = selection.get("teams", {})
    selected_teams = selected_teams if isinstance(selected_teams, dict) else {}
    tags = []
    for topic, aliases in topics.items():
        teams = dict(TEAM_ALIASES.get(topic, {})) if category == "Sports" else {}
        custom_teams = selected_teams.get(topic, []) if category == "Sports" else []
        if isinstance(custom_teams, list):
            for team in custom_teams:
                if isinstance(team, str) and team.strip():
                    canonical = next((name for name in teams if normalize(name) == normalize(team)), None)
                    if canonical is None:
                        teams[team] = ""
        matched_teams = [team for team, variants in teams.items()
                         if any(normalize(term) in text for term in (team, *variants.split("|")) if term.strip())]
        if normalize(topic) not in country_keys and (
            matched_teams or any(normalize(term) in text for term in (topic, *aliases.split("|")) if term.strip())
        ):
            tags.append({"kind": "topic", "label": topic, "parent": None})
        tags.extend({"kind": "team", "label": team, "parent": topic} for team in matched_teams)
    return tags + [{"kind": "country", "label": country, "parent": None} for country in countries]
