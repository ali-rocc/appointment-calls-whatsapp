"""Workstation accounts, server-side sessions, pilot boundaries and action audit."""
import hashlib
import re
import secrets
import time
import uuid

from flask import g, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash


class OperatorAccess:
    def __init__(self, app, db, lock, settings, save_settings):
        self.app, self.db, self.lock = app, db, lock
        self.settings, self.save_settings = settings, save_settings
        with db() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS operator_users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
                    role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, password_hash TEXT NOT NULL,
                    must_change INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
                    blocked_until REAL NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS operator_sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, last_seen REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS operator_audit (
                    id INTEGER PRIMARY KEY, at REAL NOT NULL, user_id TEXT, actor TEXT NOT NULL,
                    action TEXT NOT NULL, target TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS login_throttle (
                    id INTEGER PRIMARY KEY, failures INTEGER NOT NULL DEFAULT 0,
                    blocked_until REAL NOT NULL DEFAULT 0);
                INSERT OR IGNORE INTO login_throttle(id) VALUES(1);
            ''')
            # Sessions deliberately end at restart, independently of approved queues.
            conn.execute('DELETE FROM operator_sessions')
        app.extensions['operators'] = self
        self.routes()

    def configured(self):
        with self.db() as conn:
            return bool(conn.execute('SELECT 1 FROM operator_users LIMIT 1').fetchone())

    @staticmethod
    def public_user(row):
        return {k: row[k] for k in ('id', 'username', 'display_name', 'role', 'active', 'must_change')}

    def current(self):
        token = session.get('operator_token', '')
        if not token:
            return None
        key = hashlib.sha256(token.encode()).hexdigest()
        with self.lock, self.db() as conn:
            row = conn.execute('''SELECT u.*,s.last_seen FROM operator_sessions s
                JOIN operator_users u ON u.id=s.user_id WHERE s.token_hash=?''', (key,)).fetchone()
            if not row or not row['active'] or time.time() - row['last_seen'] > self.app.config.get('OPERATOR_IDLE_SECONDS', 1800):
                conn.execute('DELETE FROM operator_sessions WHERE token_hash=?', (key,))
                session.pop('operator_token', None)
                return None
            if request.method == 'POST' or not request.path.startswith('/api/'):
                conn.execute('UPDATE operator_sessions SET last_seen=? WHERE token_hash=?', (time.time(), key))
            return self.public_user(row)

    def protect(self):
        g.operator = self.current()
        if request.path.startswith(('/api/auth/', '/api/users', '/api/operator/')) and request.method == 'POST':
            request.max_content_length = 16 * 1024
            if not request.is_json or not isinstance(request.get_json(), dict):
                return jsonify(error='json_object_required'), 400
        if request.path.startswith('/static/') or request.path in ('/login', '/api/auth/state', '/api/auth/login', '/api/auth/bootstrap'):
            return
        if not g.operator:
            if request.path.startswith('/api/'):
                return jsonify(error='sign_in_required'), 401
            return redirect('/login')
        if g.operator['must_change'] and request.path not in ('/account', '/api/auth/password', '/api/auth/logout'):
            if request.path.startswith('/api/'):
                return jsonify(error='password_change_required'), 403
            return redirect('/account')
        admin_path = request.path == '/setup' or request.path == '/settings' or request.path.startswith(('/api/users', '/api/operator/', '/api/audio', '/api/speech'))
        admin_path |= request.path in ('/api/settings', '/api/workflow/profile', '/api/workflow/admin', '/api/workflow/call-schedule') and request.method == 'POST'
        admin_path |= request.path == '/api/calls' and request.method == 'POST'
        admin_path |= request.path == '/api/saturday-calls/settings'
        admin_path |= request.path in ('/api/whatsapp/settings', '/api/whatsapp/template', '/api/whatsapp/templates',
            '/api/whatsapp/connection-test', '/api/whatsapp/enabled', '/api/whatsapp/enrollment', '/api/whatsapp/test', '/api/whatsapp/preview')
        admin_path |= request.path.startswith('/api/whatsapp/waiting-answer/')
        if admin_path and g.operator['role'] != 'admin':
            return jsonify(error='admin_required'), 403

    def audit(self, action, target='', actor=None):
        who = actor or getattr(g, 'operator', None)
        with self.db() as conn:
            conn.execute('INSERT INTO operator_audit(at,user_id,actor,action,target) VALUES(?,?,?,?,?)',
                (time.time(), who['id'] if who else None, who['display_name'] if who else 'Worker', action, target))

    def after_request(self, response):
        if request.method == 'POST' and request.path != '/api/auth/activity' and response.status_code < 400 and getattr(g, 'operator', None):
            # Record route/action, never request bodies containing passwords or patient notes.
            self.audit(request.endpoint or 'change', request.path)
        return response

    def pilot(self):
        return self.settings().get('operation', {'mode': 'pilot', 'phones': [], 'batch_cap': 5})

    def check_destination(self, phone):
        config = self.pilot()
        if config['mode'] == 'pilot' and phone not in config['phones']:
            raise ValueError('pilot_number_required')

    @staticmethod
    def password(value):
        if not isinstance(value, str) or not 12 <= len(value) <= 128:
            raise ValueError('password_length')
        return generate_password_hash(value)

    def identity(self, payload):
        username = payload.get('username', '')
        name = payload.get('display_name', '')
        role = payload.get('role', 'staff')
        if not isinstance(username, str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{3,64}', username):
            raise ValueError('invalid_username')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or role not in ('staff', 'admin'):
            raise ValueError('invalid_user')
        return username.lower(), name.strip(), role

    def routes(self):
        app = self.app

        @app.get('/login')
        @app.get('/account')
        def account_page():
            return render_template('account.html')

        @app.get('/settings')
        def operator_settings():
            return render_template('operator_settings.html')

        @app.get('/api/auth/state')
        def auth_state():
            return jsonify(configured=self.configured(), bootstrap_allowed=g.operator_local,
                user=getattr(g, 'operator', None), csrf=session.get('csrf'),
                operation=self.pilot() if getattr(g, 'operator', None) else None)

        @app.post('/api/auth/bootstrap')
        def bootstrap():
            if not g.operator_local:
                return jsonify(error='local_setup_required'), 403
            payload = request.get_json()
            username, name, _ = self.identity(payload)
            password_hash = self.password(payload.get('password'))
            with self.lock, self.db() as conn:
                if conn.execute('SELECT 1 FROM operator_users LIMIT 1').fetchone():
                    return jsonify(error='admin_already_created'), 409
                conn.execute('INSERT INTO operator_users(id,username,display_name,role,password_hash) VALUES(?,?,?,?,?)',
                    (str(uuid.uuid4()), username, name, 'admin', password_hash))
            self.audit('administrator_created', username)
            return jsonify(ok=True), 201

        @app.post('/api/auth/login')
        def login():
            payload = request.get_json()
            username, password = payload.get('username', ''), payload.get('password', '')
            if not isinstance(username, str) or not isinstance(password, str) or len(password) > 128:
                return jsonify(error='invalid_login'), 403
            with self.lock, self.db() as conn:
                throttle = conn.execute('SELECT * FROM login_throttle WHERE id=1').fetchone()
                user = conn.execute('SELECT * FROM operator_users WHERE username=?', (username.lower(),)).fetchone()
                if throttle['blocked_until'] > time.time() or (user and user['blocked_until'] > time.time()):
                    return jsonify(error='login_locked'), 429
                if not user or not user['active'] or not check_password_hash(user['password_hash'], password):
                    failures = throttle['failures'] + 1
                    conn.execute('UPDATE login_throttle SET failures=?,blocked_until=? WHERE id=1',
                        (0 if failures >= 10 else failures, time.time() + 300 if failures >= 10 else 0))
                    if user:
                        failures = user['failures'] + 1
                        conn.execute('UPDATE operator_users SET failures=?,blocked_until=? WHERE id=?',
                            (0 if failures >= 5 else failures, time.time() + 300 if failures >= 5 else 0, user['id']))
                    return jsonify(error='invalid_login'), 403
                conn.execute('UPDATE operator_users SET failures=0,blocked_until=0 WHERE id=?', (user['id'],))
                conn.execute('UPDATE login_throttle SET failures=0,blocked_until=0 WHERE id=1')
                token = secrets.token_urlsafe(32)
                conn.execute('INSERT INTO operator_sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), user['id'], time.time()))
            session.clear()
            session.update(operator_token=token, csrf=secrets.token_urlsafe(32))
            g.operator = self.public_user(user)
            return jsonify(user=g.operator, csrf=session['csrf'])

        @app.post('/api/auth/logout')
        def logout():
            with self.db() as conn:
                conn.execute('DELETE FROM operator_sessions WHERE token_hash=?', (hashlib.sha256(session.get('operator_token', '').encode()).hexdigest(),))
            session.clear()
            return jsonify(ok=True)

        @app.post('/api/auth/activity')
        def activity():
            return jsonify(ok=True)

        @app.post('/api/auth/password')
        def change_password():
            payload = request.get_json()
            password_hash = self.password(payload.get('password'))
            with self.lock, self.db() as conn:
                user = conn.execute('SELECT * FROM operator_users WHERE id=?', (g.operator['id'],)).fetchone()
                current = payload.get('current_password', '')
                if not isinstance(current, str) or not check_password_hash(user['password_hash'], current):
                    return jsonify(error='invalid_login'), 403
                if check_password_hash(user['password_hash'], payload['password']):
                    raise ValueError('password_unchanged')
                conn.execute('UPDATE operator_users SET password_hash=?,must_change=0 WHERE id=?', (password_hash, user['id']))
                conn.execute('DELETE FROM operator_sessions WHERE user_id=?', (user['id'],))
            session.clear()
            return jsonify(ok=True)

        @app.get('/api/users')
        def users():
            with self.db() as conn:
                return jsonify(users=[self.public_user(r) for r in conn.execute('SELECT * FROM operator_users ORDER BY username')])

        @app.post('/api/users')
        def add_user():
            payload = request.get_json()
            username, name, role = self.identity(payload)
            password_hash = self.password(payload.get('password'))
            with self.lock, self.db() as conn:
                if conn.execute('SELECT 1 FROM operator_users WHERE username=?', (username,)).fetchone():
                    raise ValueError('username_exists')
                conn.execute('INSERT INTO operator_users(id,username,display_name,role,password_hash,must_change) VALUES(?,?,?,?,?,1)',
                    (str(uuid.uuid4()), username, name, role, password_hash))
            return jsonify(ok=True), 201

        @app.post('/api/users/<identifier>')
        def edit_user(identifier):
            payload = request.get_json()
            with self.lock, self.db() as conn:
                user = conn.execute('SELECT * FROM operator_users WHERE id=?', (identifier,)).fetchone()
                if not user:
                    return jsonify(error='user_not_found'), 404
                role = payload.get('role', user['role'])
                active = payload.get('active', bool(user['active']))
                if role not in ('staff', 'admin') or type(active) is not bool:
                    raise ValueError('invalid_user')
                if user['role'] == 'admin' and user['active'] and (not active or role != 'admin'):
                    if conn.execute("SELECT count(*) FROM operator_users WHERE active=1 AND role='admin'").fetchone()[0] <= 1:
                        raise ValueError('last_admin_required')
                conn.execute('UPDATE operator_users SET role=?,active=? WHERE id=?', (role, active, identifier))
                if 'password' in payload:
                    conn.execute('UPDATE operator_users SET password_hash=?,must_change=1,failures=0,blocked_until=0 WHERE id=?', (self.password(payload['password']), identifier))
                if role != user['role'] or active != bool(user['active']) or 'password' in payload:
                    conn.execute('DELETE FROM operator_sessions WHERE user_id=?', (identifier,))
            return jsonify(ok=True)

        @app.get('/api/operator/settings')
        def operation_state():
            with self.db() as conn:
                audit = [dict(r) for r in conn.execute('SELECT * FROM operator_audit ORDER BY id DESC LIMIT 100')]
            return jsonify(operation=self.pilot(), audit=audit)

        @app.post('/api/operator/settings')
        def operation_save():
            from app import phone_number
            payload = request.get_json()
            mode, phones = payload.get('mode'), payload.get('phones', [])
            if mode not in ('pilot', 'live') or not isinstance(phones, list) or len(phones) > 20 or not all(isinstance(p, str) for p in phones):
                raise ValueError('invalid_operation')
            if mode == 'live' and payload.get('reviewed') is not True:
                raise ValueError('live_review_required')
            with self.lock:
                config = self.settings()
                config['operation'] = {'mode': mode, 'phones': sorted(set(phone_number(p) for p in phones)), 'batch_cap': 5}
                self.save_settings(config)
            return jsonify(ok=True)
