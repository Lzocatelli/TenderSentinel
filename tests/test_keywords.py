import unittest

from app.keywords import keyword_matches, keyword_patterns

# keyword, titles it should find, titles it should not
CASES = [
    ("IT", ["IT Support Services", "Enterprise (IT) help desk", "SOLICITATION_IT_SUPPORT", "it/ot network"],
     ["BEARING UNIT,ROLLER", "59--SWITCH,ROTARY", "REPLACE PERIMETER SECURITY FENCE",
      "Dayton National Cemetery Janitorial Services", "Signal Conditioner", "Solicitation: Tactical Manuals"]),
    ("AI", ["AI-enabled analytics"], ["Aircraft repair", "Training"]),
    ("port", ["Portable generator", "PORT security"], ["Technical support", "Transport"]),
    ("cyber", ["Cybersecurity services"], ["Navy ship"]),
    ("security", ["Cybersecurity services", "SECURITY FENCE"], ["Navy ship"]),
    ("IT support", ["IT Support Services", "IT-support"], ["AUDIT SUPPORT", "IT hardware"]),
    ("services IT", ["Managed Services, IT"], ["Services item"]),
    (".NET", ["ASP.NET developer"], ["Network switch", ".NETWORK"]),
    ("C++", ["C++ developer"], ["C developer"]),
    ("R&D", ["Navy R&D program"], ["R and D"]),
    ("100%", ["100% small business"], ["100 units"]),
    ("  cloud  ", ["Cloud hosting"], ["McLoud"]),
]


class TestKeywords(unittest.TestCase):
    def test_cases(self):
        for keyword, found, not_found in CASES:
            for title in found + not_found:
                with self.subTest(keyword=keyword, title=title):
                    self.assertEqual(keyword_matches(keyword, title), title in found)

    def test_blank_keyword_or_title_matches_nothing(self):
        self.assertFalse(keyword_matches("  ", "anything"))
        self.assertFalse(keyword_matches("IT", None))
        self.assertEqual(keyword_patterns(["", " "]), [])


if __name__ == "__main__":
    unittest.main()
