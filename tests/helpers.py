"""Authenticated domain-test app; production always uses the real account gate."""
from app import create_app as real_create_app

PASSWORD = 'Test-password-2026'


def login(client, username='testadmin', password=PASSWORD):
    csrf = client.get('/api/auth/state').json['csrf']
    response = client.post('/api/auth/login', json={'username': username, 'password': password}, headers={'X-CSRF-Token': csrf})
    assert response.status_code == 200, response.json
    return {'X-CSRF-Token': response.json['csrf']}


def create_app(*args, **kwargs):
    app = real_create_app(*args, **kwargs)
    app.config['OPERATOR_IDLE_SECONDS'] = 10 ** 10  # Domain scheduler tests advance hours/days.
    factory = app.test_client
    setup = factory()
    state = setup.get('/api/auth/state').json
    if not state['configured']:
        response = setup.post('/api/auth/bootstrap', json={'username': 'testadmin', 'display_name': 'Test Administrator', 'password': PASSWORD}, headers={'X-CSRF-Token': state['csrf']})
        assert response.status_code == 201
    headers = login(setup)
    # Legacy domain tests exercise provider behavior; dedicated production tests enforce pilot mode.
    setup.post('/api/operator/settings', json={'mode': 'live', 'phones': [], 'reviewed': True}, headers=headers)

    def client(*client_args, **client_kwargs):
        result = factory(*client_args, **client_kwargs)
        login(result)
        return result
    app.test_client = client
    return app
