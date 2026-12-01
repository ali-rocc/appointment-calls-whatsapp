"""Real account gates; no auto-login domain-test helper."""
import json
import sqlite3
import time

import pytest

from app import create_app, operator_lan

PASSWORD = 'Secure-test-password'


def post(client, path, payload, **kwargs):
    csrf = client.get('/api/auth/state', **kwargs).json['csrf']
    return client.post(path, json=payload, headers={'X-CSRF-Token': csrf}, **kwargs)


def sign_in(client, username='admin', password=PASSWORD):
    return post(client, '/api/auth/login', {'username': username, 'password': password})


@pytest.fixture
def app(tmp_path):
    result = create_app(tmp_path, transport=lambda *a, **k: pytest.fail('No live call'))
    result.config['TESTING'] = True
    client = result.test_client()
    assert post(client, '/api/auth/bootstrap', {'username': 'admin', 'display_name': 'Clinic Administrator', 'password': PASSWORD}).status_code == 201
    assert sign_in(client).status_code == 200
    return result, client, tmp_path


def staff(app):
    instance, admin, _ = app
    assert post(admin, '/api/users', {'username': 'staff', 'display_name': 'Reception', 'password': PASSWORD}).status_code == 201
    client = instance.test_client()
    assert sign_in(client, 'staff').status_code == 200
    assert client.get('/api/workflow').json['error'] == 'password_change_required'
    assert post(client, '/api/auth/password', {'current_password': PASSWORD, 'password': PASSWORD + '-new'}).status_code == 200
    assert sign_in(client, 'staff', PASSWORD + '-new').status_code == 200
    return client


def test_no_default_account_and_local_bootstrap_required(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    assert client.get('/').location == '/login'
    for path in ('/api/state', '/api/workflow', '/api/calls', '/api/workflow/history/export', '/api/whatsapp'):
        assert client.get(path).status_code == 401
    assert client.get('/api/auth/state').json['configured'] is False
    assert client.get('/public/health').status_code == 200
    assert client.get('/api/auth/state', headers={'Host': 'remote.example.com'}).status_code == 403
    assert client.get('/login', headers={'X-Forwarded-For': '127.0.0.1'}).status_code == 403
    assert client.post('/api/auth/bootstrap', json={'username': 'admin', 'password': PASSWORD}).status_code == 403


def test_bootstrap_one_time_passwords_private_and_csrf_rotates(app):
    _, admin, folder = app
    assert post(admin, '/api/auth/bootstrap', {'username': 'another', 'display_name': 'Another', 'password': PASSWORD}).status_code == 409
    assert PASSWORD.encode() not in (folder / 'calls.sqlite3').read_bytes()
    before = admin.get('/api/auth/state').json['csrf']
    assert sign_in(admin).json['csrf'] != before
    assert admin.post('/api/users', json={}, headers={'X-CSRF-Token': before}).status_code == 403
    assert 'password_hash' not in str(admin.get('/api/users').json)


def test_roles_enforced_on_pages_and_direct_apis(app):
    receptionist = staff(app)
    assert receptionist.get('/').status_code == 200
    for path in ('/settings', '/setup', '/api/users', '/api/operator/settings', '/api/whatsapp/templates'):
        assert receptionist.get(path).status_code == 403
    for path in ('/api/settings', '/api/workflow/profile', '/api/workflow/admin', '/api/whatsapp/enabled', '/api/operator/settings', '/api/users',
                 '/api/whatsapp/waiting-answer/template', '/api/whatsapp/waiting-answer/enabled'):
        assert post(receptionist, path, {}).status_code == 403
    assert receptionist.get('/api/workflow').json['admin_unlocked'] is False
    assert app[1].get('/api/workflow').json['admin_unlocked'] is True
    assert post(app[1], '/api/workflow/admin', {'action': 'unlock', 'pin': '123456'}).status_code == 409


def test_call_setup_uses_current_workspace_and_its_own_navigation_tab(app):
    _,admin,_=app
    page=admin.get('/setup')
    assert page.status_code==200
    assert b'/static/call-setup.js' in page.data and b'/static/setup-ui.js' in page.data
    assert b'/static/workflow.css' in page.data and b'/static/app.css' not in page.data
    assert b'class="app-header"' in page.data and b'href="/settings"' in page.data
    assert b'id="call-connection-link" href="/setup#connection" aria-current="page"' in page.data
    assert b'href="/#review"' in page.data and b'Call Lab' not in page.data
    assert admin.get('/static/app.css').status_code==404


def test_disabled_accounts_and_reset_revoke_sessions(app):
    instance, admin, _ = app
    receptionist = staff(app)
    user = next(u for u in admin.get('/api/users').json['users'] if u['username'] == 'staff')
    assert post(admin, '/api/users/' + user['id'], {'password': PASSWORD + '-reset'}).status_code == 200
    assert receptionist.get('/api/calls').status_code == 401
    assert sign_in(receptionist, 'staff', PASSWORD + '-reset').status_code == 200
    assert receptionist.get('/api/calls').status_code == 403
    assert post(admin, '/api/users/' + user['id'], {'active': False}).status_code == 200
    assert receptionist.get('/api/calls').status_code == 401
    assert sign_in(instance.test_client(), 'staff', PASSWORD + '-reset').status_code == 403


def test_last_admin_protected_and_failed_login_lock(app):
    instance, admin, folder = app
    user = admin.get('/api/users').json['users'][0]
    assert post(admin, '/api/users/' + user['id'], {'active': False}).status_code == 400
    other = instance.test_client()
    for _ in range(5):
        assert sign_in(other, password='wrong').status_code == 403
    assert sign_in(other).status_code == 429
    with sqlite3.connect(folder / 'calls.sqlite3') as conn:
        conn.execute('UPDATE operator_users SET blocked_until=0')
    assert sign_in(other).status_code == 200


def test_polling_does_not_extend_idle_session_and_logout_keeps_data(app, monkeypatch):
    _, admin, folder = app
    now = time.time()
    monkeypatch.setattr(time, 'time', lambda: now + 1799)
    assert admin.get('/api/workflow').status_code == 200
    monkeypatch.setattr(time, 'time', lambda: now + 1801)
    assert admin.get('/api/workflow').status_code == 401
    assert sign_in(admin).status_code == 200
    assert post(admin, '/api/auth/logout', {}).status_code == 200
    assert admin.get('/api/workflow').status_code == 401
    with sqlite3.connect(folder / 'calls.sqlite3') as conn:
        assert conn.execute('SELECT count(*) FROM operator_users').fetchone()[0] == 1


def test_audit_attribution_and_cleanup_preserve_users(app):
    _, admin, folder = app
    assert post(admin, '/api/operator/settings', {'mode': 'pilot', 'phones': ['+966500000101']}).status_code == 200
    records = admin.get('/api/operator/settings').json['audit']
    assert any(r['actor'] == 'Clinic Administrator' and r['target'] == '/api/operator/settings' for r in records)
    assert PASSWORD not in str(records)
    from clean_database import clean_database
    clean_database(folder)
    assert admin.get('/api/users').json['users'][0]['username'] == 'admin'
    assert admin.get('/api/operator/settings').json['audit']


def test_invalid_auth_payload_and_public_callback_boundary(app):
    instance, admin, _ = app
    csrf = admin.get('/api/auth/state').json['csrf']
    assert admin.post('/api/users', json=[], headers={'X-CSRF-Token': csrf}).status_code == 400
    assert instance.test_client().post('/hooks/not-real/token', data={}).status_code in (400, 404)


def test_backup_restore_on_separate_copy_preserves_accounts_and_history(app, tmp_path):
    import shutil
    from clean_database import clean_database
    _, admin, folder = app
    with sqlite3.connect(folder / 'calls.sqlite3') as conn:
        conn.execute("INSERT INTO calls(id,phone,created,status,token_hash,callbacks) VALUES('saved-call','+966500000101',0,'terminated','unused',0)")
    backup, _ = clean_database(folder)
    restored_folder = tmp_path / 'restored'
    restored_folder.mkdir()
    shutil.copy2(backup, restored_folder / 'calls.sqlite3')
    restored = create_app(restored_folder, transport=lambda *a, **k: pytest.fail('Restore must not submit calls'))
    client = restored.test_client()
    assert sign_in(client).status_code == 200
    assert client.get('/api/workflow/history').json['total'] == 1
    assert admin.get('/api/workflow/history').json['total'] == 0
    assert client.get('/api/users').json['users'][0]['username'] == 'admin'


def test_new_password_must_differ_from_temporary_password(app):
    assert post(app[1], '/api/auth/password', {'current_password': PASSWORD, 'password': PASSWORD}).json['error'] == 'password_unchanged'


@pytest.fixture
def lan_app(tmp_path):
    (tmp_path / 'network.json').write_text(json.dumps({'lan': '192.168.1.10/24'}))
    instance = create_app(tmp_path, transport=lambda *a, **k: pytest.fail('No live call'))
    client = instance.test_client()
    assert post(client, '/api/auth/bootstrap', {'username': 'admin', 'display_name': 'Administrator', 'password': PASSWORD}).status_code == 201
    assert sign_in(client).status_code == 200
    return instance, client, tmp_path


def test_lan_requires_sign_in_and_keeps_roles_csrf_and_shared_data(lan_app):
    instance, admin, _ = lan_app
    staff(lan_app)
    remote = instance.test_client()
    origin = {'base_url': 'http://192.168.1.10:8787', 'environ_overrides': {'REMOTE_ADDR': '192.168.1.55'}}
    assert remote.get('/login', **origin).status_code == 200
    assert remote.get('/api/workflow', **origin).status_code == 401
    credentials = {'username': 'staff', 'password': PASSWORD + '-new'}
    assert remote.post('/api/auth/login', json=credentials, **origin).status_code == 403
    assert post(remote, '/api/auth/login', credentials, **origin).status_code == 200
    assert remote.get('/api/workflow', **origin).status_code == 200
    assert remote.get('/settings', **origin).status_code == 403
    assert remote.get('/setup', **origin).status_code == 403
    assert post(remote, '/api/operator/settings', {'mode': 'live'}, **origin).status_code == 403
    assert post(remote, '/api/auth/logout', {}, **origin).status_code == 200
    assert remote.get('/api/workflow', **origin).status_code == 401
    assert post(remote, '/api/auth/login', {'username': 'admin', 'password': PASSWORD}, **origin).status_code == 200
    assert remote.get('/settings', **origin).status_code == 200
    assert remote.get('/setup', **origin).status_code == 200
    assert remote.get('/api/users', **origin).json == admin.get('/api/users').json


@pytest.mark.parametrize('peer,host', [
    ('192.168.2.55', '192.168.1.10'), ('8.8.8.8', '192.168.1.10'),
    ('192.168.1.55', 'public.example.com'), ('192.168.1.55', '192.168.1.99'),
    ('192.168.1.55', 'localhost'), ('127.0.0.1', 'public.example.com'),
])
def test_lan_rejects_other_networks_and_unapproved_hosts(lan_app, peer, host):
    client = lan_app[0].test_client()
    origin = {'base_url': 'http://' + host, 'environ_overrides': {'REMOTE_ADDR': peer}}
    assert client.get('/api/auth/state', **origin).status_code == 403
    assert client.get('/public/health', **origin).status_code == 200


@pytest.mark.parametrize('header', ['Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'CF-Connecting-IP'])
def test_lan_rejects_tunnel_headers_even_with_allowed_host(lan_app, header):
    client = lan_app[0].test_client()
    assert client.get('/login', base_url='http://192.168.1.10',
        environ_overrides={'REMOTE_ADDR': '127.0.0.1'}, headers={header: '192.168.1.55'}).status_code == 403


def test_first_admin_still_requires_local_setup(tmp_path):
    (tmp_path / 'network.json').write_text(json.dumps({'lan': '192.168.1.10/24'}))
    instance = create_app(tmp_path)
    client = instance.test_client()
    origin = {'base_url': 'http://192.168.1.10', 'environ_overrides': {'REMOTE_ADDR': '192.168.1.55'}}
    assert client.get('/api/auth/state', **origin).json['bootstrap_allowed'] is False
    identity = {'username': 'admin', 'display_name': 'Administrator', 'password': PASSWORD}
    response = post(client, '/api/auth/bootstrap', identity, **origin)
    assert response.status_code == 403 and response.json['error'] == 'local_setup_required'
    assert client.get('/api/auth/state', **origin).json['configured'] is False
    assert post(client, '/api/auth/bootstrap', identity).status_code == 201


def test_lan_is_opt_in_and_can_be_disabled(tmp_path):
    assert operator_lan(tmp_path) is None
    client = create_app(tmp_path).test_client()
    assert client.get('/login', base_url='http://192.168.1.10',
        environ_overrides={'REMOTE_ADDR': '192.168.1.55'}).status_code == 403
    (tmp_path / 'network.json').write_text('{"lan": null}')
    assert operator_lan(tmp_path) is None


@pytest.mark.parametrize('value', ['0.0.0.0/0', '8.8.8.8/24', '127.0.0.1/8', '192.168.1.10/8', '::1/128', 'invalid'])
def test_invalid_lan_configuration_fails_closed(tmp_path, value):
    (tmp_path / 'network.json').write_text(json.dumps({'lan': value}))
    with pytest.raises(ValueError, match='private LAN'):
        create_app(tmp_path)


def test_workstation_server_preserves_public_tunnel_boundary(app):
    import threading
    import requests
    from app import workstation_server
    server = workstation_server(app[0], 0)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with requests.Session() as http:
            http.trust_env = False
            base = 'http://127.0.0.1:' + str(server.effective_port)
            assert http.get(base + '/public/health', timeout=3).status_code == 200
            assert http.get(base + '/api/auth/state', timeout=3).status_code == 200
            assert http.get(base + '/api/auth/state', headers={'X-Forwarded-For': '203.0.113.1'}, timeout=3).status_code == 403
            assert http.get(base + '/login', headers={'Host': 'public.example.com'}, timeout=3).status_code == 403
    finally:
        server.close()
        server.task_dispatcher.shutdown()
        thread.join(timeout=3)


def test_network_server_listens_on_lan_without_relaxing_login(lan_app):
    import threading
    import requests
    from app import workstation_server
    server = workstation_server(lan_app[0], 0)
    assert server.effective_host == '0.0.0.0'
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with requests.Session() as http:
            http.trust_env = False
            base = 'http://127.0.0.1:' + str(server.effective_port)
            headers = {'Host': '192.168.1.10:' + str(server.effective_port)}
            assert http.get(base + '/login', headers=headers, timeout=3).status_code == 200
            assert http.get(base + '/api/workflow', headers=headers, timeout=3).status_code == 401
            assert http.get(base + '/login', headers={**headers, 'X-Forwarded-For': '192.168.1.55'}, timeout=3).status_code == 403
    finally:
        server.close()
        server.task_dispatcher.shutdown()
        thread.join(timeout=3)
