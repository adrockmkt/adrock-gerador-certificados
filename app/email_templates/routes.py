from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for
from sqlalchemy import select

from app.auth.routes import login_required, require_csrf
from app.email_templates.content import VARIABLES, render_email, validate_template
from app.models import Client, EmailTemplate

email_templates_bp = Blueprint('email_templates', __name__)
DEFAULT_HTML = '<p>Olá, {{nome_completo}}!</p>\n<p>Seu certificado de {{evento}} está anexado a este e-mail.</p>\n<p>{{cliente}}</p>'


def load_client(db, client_id):
    client = db.get(Client, client_id)
    if client is None:
        abort(404)
    return client


def load_template(db, client_id, template_id):
    template = db.get(EmailTemplate, template_id)
    if template is None or template.client_id != client_id:
        abort(404)
    return template


def editor(client, template=None, error=None, status=200):
    data = request.form if request.method == 'POST' else {
        'name': template.name if template else 'Certificado de participação',
        'subject': template.subject if template else 'Seu certificado de {{evento}}',
        'html': template.html if template else DEFAULT_HTML,
    }
    return render_template('email_templates/editor.html', client=client, template=template,
                           data=data, error=error, variables=sorted(VARIABLES)), status


@email_templates_bp.get('/clients/<int:client_id>/email-templates')
@login_required
def index(client_id):
    with current_app.extensions['db_sessionmaker']() as db:
        client = load_client(db, client_id)
        templates = db.scalars(select(EmailTemplate).where(EmailTemplate.client_id == client_id).order_by(EmailTemplate.id.desc())).all()
    return render_template('email_templates/index.html', client=client, templates=templates)


@email_templates_bp.route('/clients/<int:client_id>/email-templates/new', methods=['GET'])
@email_templates_bp.route('/clients/<int:client_id>/email-templates', methods=['POST'])
@email_templates_bp.route('/clients/<int:client_id>/email-templates/<int:template_id>/edit', methods=['GET', 'POST'])
@login_required
def edit(client_id, template_id=None):
    if request.method == 'POST':
        require_csrf()
    with current_app.extensions['db_sessionmaker']() as db:
        client = load_client(db, client_id)
        template = load_template(db, client_id, template_id) if template_id else None
        if request.method == 'GET':
            return editor(client, template)
        try:
            name = request.form.get('name', '').strip()
            if not name or len(name) > 200:
                raise ValueError('Informe um nome de modelo com até 200 caracteres.')
            subject, html = validate_template(request.form.get('subject', ''), request.form.get('html', ''))
        except ValueError as exc:
            return editor(client, template, str(exc), 400)
        if template is None:
            template = EmailTemplate(client_id=client_id)
            db.add(template)
        template.name, template.subject, template.html = name, subject, html
        db.commit()
        return redirect(url_for('email_templates.edit', client_id=client_id, template_id=template.id))


@email_templates_bp.post('/clients/<int:client_id>/email-templates/preview')
@email_templates_bp.post('/clients/<int:client_id>/email-templates/<int:template_id>/preview')
@login_required
def preview(client_id, template_id=None):
    require_csrf()
    with current_app.extensions['db_sessionmaker']() as db:
        client = load_client(db, client_id)
        template = load_template(db, client_id, template_id) if template_id else None
        try:
            subject, body = render_email(request.form.get('subject', ''), request.form.get('html', ''), {
                'nome': 'Maria', 'sobrenome': 'Silva', 'nome_completo': 'Maria Silva',
                'evento': 'Curso demonstrativo', 'cliente': client.name})
        except ValueError as exc:
            return editor(client, template, str(exc), 400)
    # CSP inside srcdoc also prevents remote image tracking during preview.
    document = '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;; img-src &#39;none&#39;; form-action &#39;none&#39;">' + body
    return render_template('email_templates/preview.html', client=client, template=template,
                           subject=subject, document=document)


@email_templates_bp.route('/clients/<int:client_id>/email-templates/<int:template_id>/delete', methods=['GET', 'POST'])
@login_required
def delete(client_id, template_id):
    if request.method == 'POST':
        require_csrf()
    with current_app.extensions['db_sessionmaker']() as db:
        client = load_client(db, client_id)
        template = load_template(db, client_id, template_id)
        if request.method == 'GET':
            return render_template('email_templates/delete.html', client=client, template=template)
        if request.form.get('confirm') != 'yes':
            abort(400, description='Confirme a exclusão do modelo.')
        db.delete(template)
        db.commit()
    return redirect(url_for('email_templates.index', client_id=client_id))
