import json
import unittest

from app.interests import build_interest_filters, matches_interests, subcategory_tags


class InterestTests(unittest.TestCase):
    def matches(self, category, topics, text, *, teams=None, excerpt=''):
        filters = build_interest_filters(json.dumps({category: {'topics': topics, 'teams': teams or {}}}))
        return matches_interests({'category': category, 'title': text, 'raw_excerpt': excerpt}, filters)

    def test_topics_in_every_category_match_source_aliases_and_exclude_other_topics(self):
        cases = [
            ('Business', 'Finance & banking', 'Banks announce lending rules', 'Movie studio announces sequel'),
            ('Business', 'Real estate', 'Mortgage rates fall', 'Oil prices rise'),
            ('Sports', 'Soccer', 'Premier League season begins', 'NFL season begins'),
            ('Sports', 'Tennis', 'Wimbledon final decided', 'NBA final decided'),
            ('Tech', 'Artificial intelligence', 'New machine-learning model released', 'Company said its phones are faster'),
            ('Tech', 'Cybersecurity', 'Malware hits computers', 'New Xbox announced'),
            ('World', 'Asia', 'Japan holds elections', 'France holds elections'),
            ('World', 'Latin America', 'Brazil holds elections', 'Japan holds elections'),
            ('Science', 'Space & astronomy', 'NASA announces lunar mission', 'Cancer therapy trial begins'),
            ('Science', 'Climate & environment', 'Carbon emissions fall', 'Quantum experiment announced'),
        ]
        for category, topic, included, excluded in cases:
            with self.subTest(category=category, topic=topic):
                self.assertTrue(self.matches(category, [topic], included))
                self.assertFalse(self.matches(category, [topic], excluded))

    def test_team_choices_narrow_parent_sport_and_allow_matchup_opponents(self):
        teams = {'Basketball': ['Toronto Raptors']}
        for headline in ('TORONTO RAPTORS win', 'Raptors beat the Lakers', "Raptors’ season starts"):
            self.assertTrue(self.matches('Sports', ['Basketball'], headline, teams=teams))
        for headline in ('Lakers win NBA game', 'Toronto Maple Leafs win', 'Raptorsaurus discovered', 'NBA expands'):
            self.assertFalse(self.matches('Sports', ['Basketball'], headline, teams=teams))
        self.assertTrue(self.matches('Sports', ['Basketball'], 'Celtics win NBA game'))

    def test_multiple_sports_and_teams_are_or_choices(self):
        teams = {'Basketball': ['Toronto Raptors', 'Boston Celtics']}
        for headline in ('Raptors win', 'Celtics win', 'Wimbledon opens'):
            self.assertTrue(self.matches('Sports', ['Basketball', 'Tennis'], headline, teams=teams))
        self.assertFalse(self.matches('Sports', ['Basketball', 'Tennis'], 'Lakers win NBA game', teams=teams))

    def test_custom_teams_use_the_complete_name_and_punctuation_is_normalized(self):
        teams = {'Basketball': ['Ottawa BlackJacks']}
        self.assertTrue(self.matches('Sports', ['Basketball'], 'OTTAWA—BLACKJACKS win', teams=teams))
        self.assertFalse(self.matches('Sports', ['Basketball'], 'Ottawa Senators win', teams=teams))
        self.assertTrue(self.matches('Sports', ['Soccer'], 'Man Utd win', teams={'Soccer': ['Manchester United']}))

    def test_description_html_is_text_not_tags_links_scripts_or_styles(self):
        self.assertTrue(self.matches('Business', ['Finance & banking'], 'Report', excerpt='<p>Finance &amp; banking update</p>'))
        self.assertFalse(self.matches('Tech', ['Artificial intelligence'], 'Report', excerpt='<a href="https://example.com/ai">Phone update</a><script>AI</script><style>AI</style>'))

    def test_missing_empty_and_malformed_preferences_keep_broad_categories(self):
        for raw in ('{}', '{"Sports":{"topics":[],"teams":{}}}', 'null', '[]', '{', '{"Sports":null}'):
            with self.subTest(raw=raw):
                self.assertTrue(matches_interests({'category': 'Sports', 'title': 'Any story', 'raw_excerpt': None}, build_interest_filters(raw)))

    def test_topics_are_scoped_to_their_category_and_custom_topics_match_full_phrases(self):
        filters = build_interest_filters('{"Tech":{"topics":["Gaming"]}}')
        self.assertTrue(matches_interests({'category': 'World', 'title': 'Any story', 'raw_excerpt': ''}, filters))
        self.assertTrue(self.matches('Tech', ['Quantum computing'], 'Quantum-computing breakthrough'))
        self.assertFalse(self.matches('Tech', ['Quantum computing'], 'Computing announcement'))

    def test_badges_recognize_teams_and_parent_sport_without_preferences(self):
        article = {'category': 'Sports', 'title': 'Raptors beat the Celtics', 'raw_excerpt': 'Toronto Raptors win again'}
        self.assertEqual([
            {'kind': 'topic', 'label': 'Basketball', 'parent': None},
            {'kind': 'team', 'label': 'Toronto Raptors', 'parent': 'Basketball'},
            {'kind': 'team', 'label': 'Boston Celtics', 'parent': 'Basketball'},
        ], subcategory_tags(article))

    def test_country_badges_use_visible_names_and_aliases_across_categories(self):
        for category, headline, excerpt, countries in (
            ('Business', 'Canada and Japan announce trade talks', '<p>Japan responds.</p>', ['Canada', 'Japan']),
            ('Tech', 'US chipmakers announce a deal', '<p>The announcement was made in Taiwan.</p>', ['United States', 'Taiwan']),
            ('Tech', 'U.S. chipmakers announce a deal', '<p>United States officials respond.</p>', ['United States']),
            ('World', 'Aid arrives in South Sudan', 'The UK pledged support.', ['South Sudan', 'United Kingdom']),
            ('Science', 'Researchers tell us more', '<a href="/france">Read more</a><script>Japan</script>', []),
            ('Sports', 'Jordan wins after a late comeback', '<style>Canada</style>', []),
        ):
            with self.subTest(category=category):
                article = {'category': category, 'title': headline, 'raw_excerpt': excerpt,
                           'source': 'Germany News', 'summary_facts': 'Australia announced a response.'}
                tags = subcategory_tags(article)
                self.assertCountEqual(
                    [{'kind': 'country', 'label': country, 'parent': None} for country in countries],
                    [tag for tag in tags if tag['kind'] == 'country'],
                )

    def test_saved_country_topic_and_country_badge_do_not_duplicate_each_other(self):
        article = {'category': 'Business', 'title': 'Canada announces new tariffs', 'raw_excerpt': ''}
        interests = {'Business': {'topics': ['canada']}}
        self.assertEqual([{'kind': 'country', 'label': 'Canada', 'parent': None}],
                         subcategory_tags(article, interests))

    def test_badges_use_source_mentions_not_selected_interests_or_generated_text(self):
        interests = {'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Toronto Raptors']}}}
        article = {'category': 'Sports', 'title': 'Wimbledon opens', 'raw_excerpt': '', 'summary_facts': 'Toronto Raptors'}
        self.assertEqual([{'kind': 'topic', 'label': 'Tennis', 'parent': None}], subcategory_tags(article, interests))
        article.update(title='Team news', raw_excerpt='<a href="/Raptors">Update</a><script>NBA</script>')
        self.assertEqual([], subcategory_tags(article, interests))

    def test_badges_support_all_categories_and_custom_teams_as_plain_labels(self):
        for category, text, topic in [
            ('Business', 'Mortgage rates fall', 'Real estate'),
            ('Tech', 'Ransomware attack', 'Cybersecurity'),
            ('World', 'Japan holds an election', 'Asia'),
            ('Science', 'Quantum physics discovery', 'Physics'),
        ]:
            with self.subTest(category=category):
                tags = subcategory_tags({'category': category, 'title': text, 'raw_excerpt': ''})
                self.assertIn({'kind': 'topic', 'label': topic, 'parent': None}, tags)
        interests = {'Sports': {'topics': ['Basketball'], 'teams': {'Basketball': ['Ottawa BlackJacks']}}}
        tags = subcategory_tags({'category': 'Sports', 'title': 'Ottawa BlackJacks win', 'raw_excerpt': ''}, interests)
        self.assertIn({'kind': 'team', 'label': 'Ottawa BlackJacks', 'parent': 'Basketball'}, tags)
        self.assertEqual([], subcategory_tags({'category': 'Tech', 'title': 'Raptors win', 'raw_excerpt': ''}))
