import tempfile
import unittest
from pathlib import Path

from santa.errors import SecretSantaError
from santa.messages import EmailTemplate
from tests.helpers import SENDER, make_settings, make_template, write_file


class EmailTemplateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def render(self, body: str = 'Hi $giver,\n\nGift for $receiver ($budget) on $date.\n'):
        template = EmailTemplate.load(make_template(self.dir, body=body))
        return template.render(make_settings(), 'Alice', 'Bob', 'alice@example.com')

    def test_render(self):
        message = self.render()
        self.assertEqual(message['From'], SENDER)
        self.assertEqual(message['To'], 'alice@example.com')
        self.assertEqual(message['Subject'], 'Gift (Party)')
        body = message.get_content()
        for text in ('Alice', 'Bob', '$50', '2026-12-24'):
            self.assertIn(text, body)

    def test_unknown_placeholder(self):
        with self.assertRaises(SecretSantaError):
            self.render('Hi $giver, gift for $receiver and $unknown_key.\n')

    def test_lone_dollar_sign(self):
        with self.assertRaises(SecretSantaError):
            self.render('Hi $giver, gift for $receiver and $.\n')

    def test_double_dollar_sign_is_literal(self):
        self.assertIn('$50', self.render('Cost: $$50 for $giver.\n').get_content())

    def test_missing_subject_line(self):
        with self.assertRaises(SecretSantaError):
            EmailTemplate.load(write_file(self.dir / 'message.txt', 'No subject here\n'))

    def test_empty_body(self):
        with self.assertRaises(SecretSantaError):
            EmailTemplate.load(write_file(self.dir / 'message.txt', 'Subject: Hi\n\n'))
