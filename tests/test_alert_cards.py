import unittest

from app.alertas import MAX_ALERT_CARDS, build_opportunity_cards


def matches(count):
    return [(i, f"sam-{i}", "Navy", f"Title-{i}.", None, f"https://sam.gov/{i}") for i in range(count)]


class TestOpportunityCards(unittest.TestCase):
    def test_all_shown_up_to_the_limit(self):
        html = build_opportunity_cards(matches(MAX_ALERT_CARDS))
        self.assertEqual(html.count("View opportunity"), MAX_ALERT_CARDS)
        self.assertNotIn("Showing", html)

    def test_long_list_is_cut_and_says_so(self):
        html = build_opportunity_cards(matches(1564))
        self.assertEqual(html.count("View opportunity"), MAX_ALERT_CARDS)
        self.assertIn(f"Showing {MAX_ALERT_CARDS} of 1564", html)

    def test_best_scores_come_first_then_the_given_order(self):
        html = build_opportunity_cards(matches(100), {99: 9.0, 50: 4.0})
        positions = [html.index(f"Title-{i}.") for i in (99, 50, 0, 1)]
        self.assertEqual(positions, sorted(positions))


if __name__ == "__main__":
    unittest.main()
