"""Server-side Karzoun GraphQL adapter. No patient data in exception messages."""
import hashlib
import json
import re
from urllib.parse import urlparse

import requests


class ProviderError(Exception):
    def __init__(self, code, uncertain=False, retryable_read=False):
        super().__init__(code)
        self.code, self.uncertain = code, uncertain
        self.retryable_read = retryable_read


def endpoint(value):
    value = str(value).strip().rstrip('/')
    parsed = urlparse(value if '://' in value else 'https://' + value)
    host = parsed.hostname or ''
    match = re.fullmatch(r'([a-z0-9][a-z0-9-]*)\.(?:api\.)?karzoun\.chat', host)
    if (not match or parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.port not in (None, 443) or parsed.query or parsed.fragment
            or parsed.path not in ('', '/graphql')):
        raise ValueError('Use your Karzoun tenant URL, for example https://clinic.karzoun.chat.')
    return f'https://{match[1]}.api.karzoun.chat/graphql'


def fingerprint(config, template, token=''):
    credential_digest = hashlib.sha256(token.encode()).hexdigest()
    return hashlib.sha256(json.dumps([config['endpoint'], config['integration_id'], config.get('token_revision'), credential_digest, template],
                                    sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def verification_fingerprint(config, template, token=''):
    """Identify the connection and message that were tested, without UI metadata."""
    fields = ('template_id', 'name', 'language', 'components', 'parameter_format', 'recipe')
    message = {key: template.get(key) for key in fields}
    message['value_language'] = template.get('value_language') or template.get('language', '').split('_')[0].split('-')[0]
    message['parameter_names'] = sorted({item['name'] for item in template.get('mapping', [])
                                        if isinstance(item, dict) and item.get('name')})
    return hashlib.sha256(json.dumps([endpoint(config['endpoint']), config['integration_id'].strip(),
        hashlib.sha256(token.encode()).hexdigest(), message], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


FIELDS = ('patient_name', 'first_name', 'doctor', 'date', 'time', 'weekday', 'weekday_time', 'clinic')


def render_params(recipe, values):
    """Expand only explicit {{field}} bindings; never evaluate arbitrary strings."""
    if isinstance(recipe, str):
        def replace(match):
            field = match[1]
            if field not in FIELDS or not values.get(field):
                raise ValueError('Complete all template variable mappings and appointment details.')
            return str(values[field])
        return re.sub(r'\{\{([^{}]+)\}\}', replace, recipe)
    if isinstance(recipe, list):
        return [render_params(item, values) for item in recipe]
    if isinstance(recipe, dict):
        return {key: render_params(value, values) for key, value in recipe.items()}
    if recipe is None or type(recipe) in (int, float, bool):
        return recipe
    raise ValueError('Template parameters must be valid JSON.')


def parameter_slots(template):
    """Text-template placeholders; unsupported media/buttons require an explicit recipe."""
    components = template.get('components', [])
    if not isinstance(components, list):
        raise ValueError('Karzoun returned an unsupported template component structure.')
    slots, advanced = [], False
    for component in components:
        kind = str(component.get('type', '')).lower()
        if kind in ('body', 'header'):
            if kind == 'header' and component.get('format', 'TEXT').upper() != 'TEXT':
                advanced = True
            for key in dict.fromkeys(re.findall(r'\{\{([^{}]+)\}\}', component.get('text', ''))):
                slots.append({'component': kind, 'key': key})
        elif kind != 'footer':
            advanced = True
    return slots, advanced


def text_recipe(template, mappings):
    """Karzoun params are values keyed by the template's mapping[].name."""
    slots, advanced = parameter_slots(template)
    if advanced:
        raise ValueError('This template requires a custom parameter JSON recipe in Advanced settings.')
    result = {}
    for slot in slots:
        field = mappings.get(slot['component'] + ':' + slot['key'])
        if field not in FIELDS:
            raise ValueError('Choose an appointment field for every template variable.')
        result[parameter_name(template, slot)] = '{{' + field + '}}'
    return result


def parameter_name(template, slot):
    candidate = slot['component'].upper() + '_{{' + slot['key'] + '}}'
    names = {item.get('name') for item in template.get('mapping', []) if isinstance(item, dict)}
    if candidate in names or slot['component'] == 'body':
        return candidate
    if slot['component'] == 'header' and (not names or 'HEADER_TEXT' in names):
        return 'HEADER_TEXT'
    raise ValueError('Reload the template to obtain its Karzoun variable keys.')


def template_params(template, recipe, values=None):
    """Convert legacy text component recipes, then validate before any submission."""
    slots, advanced = parameter_slots(template)
    if isinstance(recipe, list):
        converted = {}
        for component in recipe:
            if not isinstance(component, dict) or component.get('type') not in ('header', 'body'):
                raise ValueError('Use a JSON object with Karzoun variable keys, such as BODY_{{1}}.')
            selected = [s for s in slots if s['component'] == component['type']]
            parameters = component.get('parameters')
            if not isinstance(parameters, list) or len(parameters) != len(selected):
                raise ValueError('Supply one non-empty text value for every template variable.')
            for slot, item in zip(selected, parameters):
                if not isinstance(item, dict) or item.get('type') != 'text':
                    raise ValueError('Use a JSON object with Karzoun variable keys for this template.')
                key = parameter_name(template, slot)
                if key in converted:
                    raise ValueError('Each template component must appear only once.')
                converted[key] = item.get('text')
        recipe = converted
    if not isinstance(recipe, dict):
        raise ValueError('Use a JSON object with Karzoun variable keys, such as BODY_{{1}}.')
    params = render_params(recipe, values) if values is not None else recipe
    for slot in slots:
        value = params.get(parameter_name(template, slot))
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Supply one non-empty text value for every template variable.')
    # A simple template cannot silently receive misspelled or extra variable keys.
    names = {parameter_name(template, slot) for slot in slots}
    if not advanced and set(params) != names:
        raise ValueError('Template parameters do not match its variables. Reload and save the mappings.')
    if advanced:
        for item in template.get('mapping', []):
            key = item.get('name') if isinstance(item, dict) else None
            if key and (key not in params or params[key] in (None, '', [], {})):
                raise ValueError('Complete all Karzoun template parameters, including media and buttons.')
    return params


class Karzoun:
    def __init__(self, config, token, transport=None):
        self.config, self.token = config, token
        self.post = transport or requests.post

    def query(self, operation, variables=None, sending=False):
        if not self.token:
            raise ProviderError('Karzoun token is missing.')
        if not self.config.get('endpoint'):
            raise ProviderError('Save your Karzoun connection settings first.')
        try:
            response = self.post(endpoint(self.config['endpoint']),
                json={'query': operation, 'variables': variables or {}},
                headers={'x-app-token': self.token, 'Content-Type': 'application/json'},
                timeout=(5, 20), allow_redirects=False)
        except requests.exceptions.ProxyError:
            raise ProviderError('Karzoun connection blocked by the app network proxy. Restart the app with normal network access or check proxy settings.', sending, not sending)
        except requests.exceptions.SSLError:
            raise ProviderError('Karzoun TLS certificate verification failed. Check the computer clock and trusted certificates.', sending)
        except requests.Timeout:
            raise ProviderError('Karzoun connection timed out. Check network access and provider availability before retrying.', sending, not sending)
        except requests.ConnectionError:
            raise ProviderError('Could not connect to the Karzoun API. Check DNS, network access and provider availability.', sending, not sending)
        except requests.RequestException:
            raise ProviderError('Karzoun connection interrupted. Check the provider before retrying.', sending, not sending)
        if response.status_code != 200:
            code = {401: 'Karzoun rejected the token.', 403: 'Karzoun permission denied.',
                    429: 'Karzoun rate limit reached.'}.get(response.status_code,
                    f'Karzoun HTTP error {response.status_code}.')
            raise ProviderError(code, sending and response.status_code not in (400, 401, 403, 404, 422, 429),
                                not sending and (response.status_code == 429 or response.status_code >= 500))
        try:
            body = response.json()
        except (ValueError, TypeError):
            raise ProviderError('Unexpected Karzoun response. Check the provider before retrying.', sending)
        if not isinstance(body, dict):
            raise ProviderError('Unexpected Karzoun response.', sending)
        if body.get('errors'):
            # Only pre-execution/auth errors prove that no outbound message was created.
            errors = body['errors']
            codes = [e.get('extensions', {}).get('code', '') for e in errors if isinstance(e, dict)] if isinstance(errors, list) else []
            safe = bool(codes) and all(c in ('GRAPHQL_VALIDATION_FAILED', 'GRAPHQL_PARSE_FAILED',
                        'UNAUTHENTICATED', 'FORBIDDEN') for c in codes) and not body.get('data')
            missing_text = isinstance(errors, list) and any(
                re.search(r'(?:\(#131008\)|\b131008\b)', str(e.get('message', '')))
                for e in errors if isinstance(e, dict))
            message = ('Karzoun reports missing template text (131008). Reload and save the template mappings. Check Karzoun before retrying.'
                       if missing_text else 'Karzoun GraphQL error. Check token permissions and template parameters.')
            raise ProviderError(message, sending and not safe)
        if not isinstance(body.get('data'), dict):
            raise ProviderError('Karzoun response has no data.', sending)
        return body['data']

    def check(self):
        user = self.query('query { currentUser { _id } }').get('currentUser')
        if not isinstance(user, dict) or not user.get('_id'):
            raise ProviderError('Karzoun did not confirm authentication.')

    def templates(self, name=''):
        result = []
        for page in range(1, 21):
            data = self.query('''query($integrationId: String!, $name: String, $page: Int!) {
                whatsappGetTemplates(integrationId: $integrationId, name: $name,
                    status: "APPROVED", page: $page, perPage: 100) {
                    data { _id template_id name language status parameter_format components }
                    pagination { hasNextPage }
                } }''', {'integrationId': self.config['integration_id'], 'name': name or None, 'page': page})
            rows = data.get('whatsappGetTemplates')
            if not isinstance(rows, dict) or not isinstance(rows.get('data'), list):
                raise ProviderError('Karzoun returned an invalid template list.')
            result.extend(rows['data'])
            if not rows.get('pagination', {}).get('hasNextPage'):
                return result
        raise ProviderError('Too many templates. Search by exact template name.')

    def detail(self, template_id):
        item = self.query('''query($integrationId: String!, $templateId: String!) {
            whatsappGetMessageTemplateDetail(integrationId: $integrationId, templateId: $templateId) {
                template_id name language status parameter_format components mapping { name }
            } }''', {'integrationId': self.config['integration_id'], 'templateId': template_id}).get('whatsappGetMessageTemplateDetail')
        if not isinstance(item, dict) or item.get('status') != 'APPROVED':
            raise ProviderError('The selected template is not approved or is unavailable.')
        return item

    def send(self, number, name, template, params):
        params = template_params(template, params)
        data = self.query('''mutation($integrationId: String!, $recipient: String!,
            $recipientName: String, $templateName: String!, $language: String!, $params: JSON) {
            whatsappSendTemplateMessage(integrationId: $integrationId, recipient: $recipient,
                recipientName: $recipientName, templateName: $templateName, language: $language, params: $params) {
                _id conversationId origin { externalId } delivery { status error } createdAt
            } }''', {'integrationId': self.config['integration_id'], 'recipient': number,
                'recipientName': name, 'templateName': template['name'], 'language': template['language'],
                'params': params}, sending=True)
        rows = data.get('whatsappSendTemplateMessage')
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or not isinstance(rows[0].get('_id'), str) or not rows[0]['_id'] or len(rows[0]['_id']) > 300):
            raise ProviderError('Karzoun returned no single message ID. Check the provider before retrying.', True)
        return rows[0]

    def delivery(self, message_id):
        item = self.query('''query($_id: String!) {
            conversationMessage(_id: $_id) { _id delivery { status error } }
        }''', {'_id': message_id}).get('conversationMessage')
        if not isinstance(item, dict) or item.get('_id') != message_id:
            raise ProviderError('Karzoun message status is unavailable.')
        return item
