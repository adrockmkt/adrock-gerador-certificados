import unittest
from app.imports.parser import clean_email, review_rows


class EmailValidationTests(unittest.TestCase):
    def test_invalid_email_row_does_not_count_as_duplicate_participant(self):
        valid, invalid, duplicates = review_rows(
            ['Nome', 'Sobrenome', 'Email'],
            [['Ana', 'Silva', 'invalid'], ['Ana', 'Silva', 'ana@example.com']],
            'Nome', 'Sobrenome', 'Email')
        self.assertEqual(len(valid), 1)
        self.assertEqual(len(invalid), 1)
        self.assertEqual(duplicates, 0)

    def test_rejects_header_injection_display_names_and_malformed_mailboxes(self):
        for value in ['a@example.com\r\nBcc: b@example.com', 'a@example.com\n',
                      'Name <a@example.com>', 'a..b@example.com', '.a@example.com',
                      'a@-example.com', 'a@example..com', 'a@localhost', 'a b@example.com',
                      'a@example.com,b@example.com', 'a' * 65 + '@example.com']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                clean_email(value)

    def test_optional_address_and_domain_normalization_preserve_local_part(self):
        self.assertIsNone(clean_email('  '))
        self.assertEqual(clean_email(' Ana+curso@EXAMPLE.COM '), 'Ana+curso@example.com')
        self.assertEqual(review_rows(['Nome', 'Sobrenome'], [['Ana', 'Silva']], 'Nome', 'Sobrenome')[0],
                         [(2, 'Ana', 'Silva', None)])
