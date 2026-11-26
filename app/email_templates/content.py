"""Conservative HTML subset for email. Reject unsupported content, never execute it.

Rebuild accepted markup instead of passing original HTML to the browser. This
is intentionally not a general-purpose sanitizer: new HTML/CSS features require
explicit review. No network requests or template-language execution occur here.
"""
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

VARIABLES = frozenset({'nome', 'sobrenome', 'nome_completo', 'evento', 'cliente'})
TOKEN = re.compile(r'{{\s*([a-z_]+)\s*}}')
TAGS = frozenset('html head body title meta p div span br hr strong b em i u s h1 h2 h3 h4 ul ol li table thead tbody tfoot tr td th a img center font'.split())
VOID = frozenset({'br', 'hr', 'meta', 'img'})
COMMON = frozenset({'style', 'class', 'id', 'title', 'lang', 'dir', 'role'})
ATTRS = {
    'html': {'xmlns'}, 'meta': {'charset', 'name', 'content'},
    'a': {'href'}, 'img': {'src', 'alt', 'width', 'height'},
    'table': {'width', 'height', 'border', 'cellpadding', 'cellspacing', 'align', 'bgcolor'},
    'td': {'width', 'height', 'align', 'valign', 'bgcolor', 'colspan', 'rowspan'},
    'th': {'width', 'height', 'align', 'valign', 'bgcolor', 'colspan', 'rowspan'},
    'body': {'bgcolor'}, 'font': {'face', 'size', 'color'},
}
CSS = frozenset('color background-color font-family font-size font-weight font-style line-height text-align text-decoration letter-spacing width max-width min-width height max-height min-height margin margin-top margin-bottom margin-left margin-right padding padding-top padding-bottom padding-left padding-right border border-top border-bottom border-left border-right border-color border-width border-style border-radius border-collapse border-spacing vertical-align display list-style-type'.split())


def check_variables(value):
    for match in TOKEN.finditer(value):
        if match.group(1) not in VARIABLES:
            raise ValueError('Variável desconhecida. Use apenas as variáveis indicadas no editor.')
    remainder = TOKEN.sub('', value)
    if any(marker in remainder for marker in ('{{', '}}', '{%', '%}', '{#', '#}')):
        raise ValueError('Use somente variáveis simples, sem comandos de template.')


def safe_style(value):
    # No URLs, escapes, functions, comments, at-rules or nested CSS. RGB values
    # may use hex notation. This excludes old IE expression() and CSS fetches.
    if not re.fullmatch(r"[a-zA-Z0-9\s#.,:%;\-'\"]*", value):
        raise ValueError('CSS não suportado. Use estilos inline simples, sem URLs ou funções.')
    for declaration in value.split(';'):
        if not declaration.strip():
            continue
        prop, sep, val = declaration.partition(':')
        if not sep or prop.strip().lower() not in CSS or not val.strip() or ':' in val:
            raise ValueError('Propriedade CSS não suportada. Revise os estilos inline.')
    return value


class EmailHtml(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output = []

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            raise ValueError(f'Elemento <{tag}> não suportado. Use HTML de e-mail com estilos inline.')
        clean = []
        seen = set()
        for key, value in attrs:
            if key in seen or key not in COMMON | ATTRS.get(tag, set()) or value is None:
                raise ValueError(f'Atributo {key} não permitido em <{tag}>.')
            seen.add(key)
            if any(c in value for c in ('{', '}', '\x00', '\r', '\n')):
                raise ValueError('Variáveis são permitidas apenas no texto, não nos atributos.')
            if key == 'style':
                safe_style(value)
            if key in {'src', 'href'}:
                url = urlsplit(value)
                if (url.scheme != 'https' or not url.hostname or url.username or url.password
                        or any(c.isspace() or ord(c) < 32 for c in value) or '\\' in value):
                    raise ValueError('Imagens e links devem usar endereços HTTPS completos.')
            if tag == 'meta' and (key == 'name' and value.lower() != 'viewport'):
                raise ValueError('Somente meta charset e viewport são aceitos.')
            clean.append(f' {key}="{escape(value, quote=True)}"')
        self.output.append('<' + tag + ''.join(clean) + '>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag not in TAGS:
            raise ValueError(f'Elemento </{tag}> não suportado.')
        if tag not in VOID:
            self.output.append(f'</{tag}>')

    def handle_data(self, data):
        check_variables(data)
        self.output.append(escape(data, quote=False))

    def handle_comment(self, data):
        if '[' in data or '<' in data:
            raise ValueError('Comentários condicionais precisam ser adaptados para HTML simples.')
        # Ordinary comments are omitted from the normalized version.

    def handle_decl(self, decl):
        if decl.lower() != 'doctype html':
            raise ValueError('Declaração HTML não suportada.')
        self.output.append('<!doctype html>')

    def handle_pi(self, data):
        raise ValueError('Instruções de processamento não são permitidas.')

    def unknown_decl(self, data):
        raise ValueError('Declaração HTML não suportada.')


def validate_template(subject, body):
    subject = subject.strip(' ')
    if not subject or len(subject) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in subject):
        raise ValueError('Informe um assunto de até 200 caracteres, sem quebras de linha.')
    if not body.strip() or len(body.encode('utf-8')) > 200_000 or '\x00' in body:
        raise ValueError('Informe HTML com até 200 KB.')
    check_variables(subject)
    check_variables(body)
    parser = EmailHtml()
    try:
        parser.feed(body)
        parser.close()
    except (AssertionError, ValueError) as exc:
        raise ValueError(str(exc)) from exc
    result = ''.join(parser.output)
    if not result.strip():
        raise ValueError('O modelo precisa ter conteúdo.')
    return subject, result


def render_email(subject, body, values):
    subject, body = validate_template(subject, body)
    used = {m.group(1) for m in TOKEN.finditer(subject + body)}
    if used - values.keys():
        raise ValueError('Faltam valores para personalizar o modelo.')
    rendered_subject = TOKEN.sub(lambda m: str(values[m.group(1)]), subject)
    if len(rendered_subject) > 998 or any(ord(c) < 32 or ord(c) == 127 for c in rendered_subject):
        raise ValueError('O assunto personalizado é inválido.')
    return rendered_subject, TOKEN.sub(lambda m: escape(str(values[m.group(1)]), quote=True), body)


def preview_document(body):
    return '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;; img-src &#39;none&#39;; form-action &#39;none&#39;">' + body
