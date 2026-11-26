import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.auth.service import create_admin


class EmailTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test',
            'DATABASE_URL': f"sqlite:///{Path(self.temp.name) / 'test.sqlite3'}"})
        create_admin(self.app, 'admin', 'test-password-123')
        self.client = self.app.test_client()
        self.client.get('/login')
        with self.client.session_transaction() as session:
            token = session['csrf_token']
        self.client.post('/login', data={'csrf_token': token, 'username': 'admin', 'password': 'test-password-123'})
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.token = session['csrf_token']
        self.client.post('/clients', data={'csrf_token': self.token, 'name': 'Cliente A'})
        self.client.post('/clients', data={'csrf_token': self.token, 'name': 'Cliente B'})

    def tearDown(self):
        self.app.extensions['db_engine'].dispose()
        self.temp.cleanup()

    def form(self, **changes):
        data = {'csrf_token': self.token, 'name': 'Certificado',
                'subject': 'Certificado de {{evento}}',
                'html': '<p>Olá, {{nome_completo}}! {{cliente}}</p>'}
        data.update(changes)
        return data

    def test_create_edit_preview_and_client_scoping(self):
        response = self.client.post('/clients/1/email-templates', data=self.form())
        self.assertEqual(response.status_code, 302)
        edit = self.client.get(response.location)
        self.assertIn(b'{{nome_completo}}', edit.data)
        preview = self.client.post('/clients/1/email-templates/1/preview', data=self.form())
        self.assertEqual(preview.status_code, 200)
        self.assertIn(b'Maria Silva', preview.data)
        self.assertIn(b'Cliente A', preview.data)
        self.assertIn(b'sandbox=""', preview.data)
        self.assertIn("img-src 'self'", preview.headers['Content-Security-Policy'])
        self.assertEqual(self.client.get('/clients/2/email-templates/1/edit').status_code, 404)
        self.assertEqual(self.client.post('/clients/2/email-templates/1/edit', data=self.form()).status_code, 404)
        self.assertEqual(self.client.post('/clients/2/email-templates/1/preview', data=self.form()).status_code, 404)
        self.assertEqual(self.client.post('/clients/1/email-templates/1/edit', data=self.form(subject='Novo assunto')).status_code, 302)
        self.assertIn(b'Novo assunto', self.client.get('/clients/1/email-templates/1/edit').data)

    def test_preview_does_not_save_and_invalid_edit_preserves_saved_template(self):
        self.client.post('/clients/1/email-templates', data=self.form())
        self.client.post('/clients/1/email-templates/1/preview', data=self.form(subject='Rascunho'))
        self.assertNotIn(b'value="Rascunho"', self.client.get('/clients/1/email-templates/1/edit').data)
        response = self.client.post('/clients/1/email-templates/1/edit', data=self.form(html='<script>x()</script>'))
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'&lt;script&gt;x()&lt;/script&gt;', response.data)
        from app.models import EmailTemplate
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.get(EmailTemplate, 1).subject, 'Certificado de {{evento}}')
            self.assertEqual(db.get(EmailTemplate, 1).html, '<p>Olá, {{nome_completo}}! {{cliente}}</p>')

    def test_invalid_html_and_subject_are_not_saved_and_input_is_retained(self):
        for changes in [{'html': '<script>alert(1)</script>'}, {'html': '<img src="https://example.com/a.png" onerror="alert(1)">'},
                        {'html': '<p>{{desconhecido}}</p>'}, {'subject': 'a\r\nBcc: other@example.com'}]:
            with self.subTest(changes=changes):
                response = self.client.post('/clients/1/email-templates', data=self.form(**changes))
                self.assertEqual(response.status_code, 400)
                self.assertIn(b'Certificado', response.data)
        self.assertNotIn(b'/email-templates/1/edit', self.client.get('/clients/1/email-templates').data)

    def test_delete_requires_confirmation_csrf_and_removes_from_listing(self):
        self.client.post('/clients/1/email-templates', data=self.form())
        url = '/clients/1/email-templates/1/delete'
        self.assertEqual(self.client.post(url, data={'csrf_token': self.token}).status_code, 400)
        self.assertEqual(self.client.post(url, data={'confirm': 'yes'}).status_code, 400)
        self.assertEqual(self.client.post(url, data={'csrf_token': self.token, 'confirm': 'yes'}).status_code, 302)
        self.assertEqual(self.client.get('/clients/1/email-templates/1/edit').status_code, 404)

    def test_routes_require_login_and_preview_requires_csrf(self):
        self.client.post('/clients/1/email-templates', data=self.form())
        self.assertEqual(self.client.post('/clients/1/email-templates/1/preview', data={'html': '<p>hello</p>'}).status_code, 400)
        self.client.post('/logout', data={'csrf_token': self.token})
        self.assertEqual(self.client.get('/clients/1/email-templates').status_code, 302)
        self.assertEqual(self.client.post('/clients/1/email-templates', data=self.form()).status_code, 302)

    def test_client_deletion_removes_owned_templates(self):
        self.client.post('/clients/1/email-templates', data=self.form())
        self.client.post('/clients/1/delete', data={'csrf_token': self.token, 'confirm': 'yes'})
        from app.models import EmailTemplate
        with self.app.extensions['db_sessionmaker']() as db:
            self.assertEqual(db.query(EmailTemplate).count(), 0)


class HtmlSafetyTests(unittest.TestCase):
    def test_personalized_subject_rejects_header_controls_and_missing_values(self):
        from app.email_templates.content import render_email
        for values in [{}, {'nome': 'Ana\r\nBcc: other@example.com'}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                render_email('Olá {{nome}}', '<p>{{nome}}</p>', values)

    def test_preserves_email_layout_and_escapes_personal_values(self):
        from app.email_templates.content import render_email
        subject, body = render_email('Olá {{nome}}', '<table width="600"><tr><td style="color:#333; padding:20px"><img src="https://certificados.example.com/logo.png" alt="Logo"><p>{{nome}}</p></td></tr></table>', {'nome': '<script>x</script>'})
        self.assertEqual(subject, 'Olá <script>x</script>')
        self.assertIn('&lt;script&gt;x&lt;/script&gt;', body)
        self.assertIn('padding:20px', body)

    def test_rejects_active_markup_css_unsafe_urls_and_template_execution(self):
        from app.email_templates.content import validate_template
        for body in ['<svg onload="x()"></svg>', '<iframe src="https://example.com"></iframe>',
                     '<img src="javascript:alert(1)">', '<img src="imagens/logo.png">',
                     '<a href="&#106;avascript:alert(1)">x</a>', '<p style="background:url(https://example.com)">x</p>',
                     '<p style="width:expression(alert(1))">x</p>', '<style>@import "https://example.com";</style>',
                     '<p>{{ config }}</p>', '{% for x in y %}x{% endfor %}', '<a href="{{nome}}">x</a>',
                     '<!--[if mso]><script>x()</script><![endif]-->', '<form>submit</form>']:
            with self.subTest(body=body), self.assertRaises(ValueError):
                validate_template('Certificado', body)
