import unittest

from app.templating import fill_template


class FillTemplateTest(unittest.TestCase):
    def test_keeps_braces_in_document(self):
        result = fill_template(
            "Context:\n{context}\nQuestion:\n{user_input}",
            "Example JSON: {\"name\": \"Ada\"}",
            "Who is named?",
        )

        self.assertIn('{"name": "Ada"}', result)
        self.assertIn("Who is named?", result)

    def test_does_not_replace_user_input_placeholder_inside_document(self):
        result = fill_template(
            "Context:\n{context}\nQuestion:\n{user_input}",
            "This document literally says {user_input}.",
            "What does it say?",
        )

        self.assertIn("This document literally says {user_input}.", result)
        self.assertIn("Question:\nWhat does it say?", result)

    def test_template_missing_placeholder_raises(self):
        with self.assertRaises(ValueError):
            fill_template("Context only: {context}", "doc", "question")


if __name__ == "__main__":
    unittest.main()
