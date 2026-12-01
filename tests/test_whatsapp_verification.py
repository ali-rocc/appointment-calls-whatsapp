import json
import sqlite3
import uuid

from clean_database import clean_database
from helpers import create_app
from test_whatsapp import rig, pilot, post, details, confirm, reminders


def save_template(rig, **changes):
    body = {'language': 'ar', 'template_id': rig.template['template_id'],
            'mappings': {'body:1': 'first_name', 'body:2': 'date', 'body:3': 'time'}}
    body.update(changes)
    return post(rig, '/template', body)


def restart(rig):
    return create_app(rig.folder, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0]).extensions['whatsapp']


def test_successful_verification_survives_history_cleanup_and_restart(rig):
    pilot(rig)
    backup, counts = clean_database(rig.folder)
    assert counts['whatsapp_reminders'] == 1
    assert 'whatsapp_verifications' not in counts
    with sqlite3.connect(backup) as conn:
        assert conn.execute('SELECT count(*) FROM whatsapp_verifications').fetchone()[0] == 1
    assert rig.wa.public_config()['pilot_ready']['ar'] is True
    assert restart(rig).public_config()['pilot_ready']['ar'] is True
    assert not rig.sent


def test_saving_identical_connection_and_token_preserves_templates_enabled_and_verification(rig):
    pilot(rig)
    previous = rig.wa.config()
    response = post(rig, '/settings', {'endpoint': 'https://clinic.karzoun.chat/',
        'integration_id': ' wa-integration ', 'token': ' private-test-token '})
    assert response.status_code == 200
    config = response.json['settings']
    assert config['enabled'] is True and config['pilot_ready']['ar'] is True
    assert config['templates'] == previous['templates']
    assert config['token_revision'] == previous['token_revision']
    assert not rig.sent


def test_same_template_and_equivalent_custom_recipe_reuse_successful_verification(rig):
    pilot(rig)
    response = save_template(rig)
    assert response.status_code == 200
    assert response.json['settings']['enabled'] is True
    assert response.json['settings']['pilot_ready']['ar'] is True
    recipe = rig.wa.config()['templates']['ar']['recipe']
    response = save_template(rig, custom_recipe=True, recipe=recipe, mappings={})
    assert response.status_code == 200
    assert response.json['settings']['enabled'] is True
    assert response.json['settings']['pilot_ready']['ar'] is True
    assert not rig.sent


def test_changed_mapping_and_template_content_require_their_own_verification(rig):
    pilot(rig)
    response = save_template(rig, mappings={'body:1': 'patient_name', 'body:2': 'date', 'body:3': 'time'})
    assert response.json['settings']['enabled'] is False
    assert response.json['settings']['pilot_ready']['ar'] is False
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400
    # Returning to the exact previously verified configuration can reuse its proof.
    assert save_template(rig).json['settings']['pilot_ready']['ar'] is True
    rig.template['components'][0]['text'] += ' Thank you.'
    assert save_template(rig).json['settings']['pilot_ready']['ar'] is False
    assert not rig.sent


def test_new_connection_and_token_still_clear_template_selection(rig):
    pilot(rig)
    response = post(rig, '/settings', {'endpoint': 'https://other.karzoun.chat',
        'integration_id': 'another-sender', 'token': 'different-token'})
    assert response.json['settings']['enabled'] is False
    assert response.json['settings']['templates'] == {}
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400
    assert not rig.sent


def test_upgrade_migrates_only_matching_successful_legacy_tests(rig):
    pilot(rig)
    with rig.wa.db() as conn:
        conn.execute('DELETE FROM whatsapp_verifications')
        conn.execute("UPDATE whatsapp_reminders SET verification_fingerprint='' WHERE purpose='test'")
    assert restart(rig).public_config()['pilot_ready']['ar'] is True
    with rig.wa.db() as conn:
        conn.execute('DELETE FROM whatsapp_verifications')
        conn.execute("UPDATE whatsapp_reminders SET verification_fingerprint='',config_fingerprint='different-config' WHERE purpose='test'")
    assert restart(rig).public_config()['pilot_ready']['ar'] is False
    assert not rig.sent


def test_status_poll_saves_proof_only_after_sent_and_revokes_a_failed_test(rig):
    rig.provider['status'] = 'sending'
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    identifier = response.json['reminder']['id']
    assert rig.wa.public_config()['pilot_ready']['ar'] is False
    rig.provider['status'] = 'delivered'
    assert post(rig, '/' + identifier + '/check', {}).status_code == 200
    assert rig.wa.public_config()['pilot_ready']['ar'] is True
    rig.provider['status'] = 'failed'
    assert post(rig, '/' + identifier + '/check', {}).status_code == 200
    assert rig.wa.public_config()['pilot_ready']['ar'] is False


def test_delivery_lookup_failure_does_not_erase_an_already_successful_test(rig):
    import requests
    result = pilot(rig)
    rig.provider['query_error'] = requests.Timeout()
    assert post(rig, '/' + result['id'] + '/check', {}).status_code == 200
    assert rig.wa.public_config()['pilot_ready']['ar'] is True
    assert not rig.sent


def test_changing_only_connection_revision_does_not_erase_verification(rig):
    pilot(rig)
    with rig.wa.db() as conn:
        config = rig.wa.settings()
        config['whatsapp']['token_revision'] = str(uuid.uuid4())
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(config),))
    assert rig.wa.public_config()['pilot_ready']['ar'] is True


def shared_template(rig):
    """Arabic text registered with the provider as English, saved for both languages."""
    rig.template['language'] = 'en'
    with rig.wa.db() as conn:
        settings = rig.wa.settings()
        saved = settings['whatsapp']['templates']['ar']
        saved.update(language='en', value_language='ar')
        settings['whatsapp']['templates']['en'] = json.loads(json.dumps(saved))
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(settings),))


def test_refresh_shared_template_updates_pending_arabic_preview_and_keeps_sent_history(rig):
    shared_template(rig)
    test_message = pilot(rig)
    confirm(rig)
    pending = reminders(rig)[0]
    rig.template['components'][0]['text'] += ' النص الجديد'
    response = save_template(rig, language='en', mappings={
        'body:1': 'patient_name', 'body:2': 'date', 'body:3': 'time'})
    assert response.status_code == 200, response.json
    saved = response.json['settings']['templates']
    assert saved['ar']['components'] == saved['en']['components'] == rig.template['components']
    assert saved['ar']['recipe']['BODY_{{1}}'] == '{{first_name}}'
    assert saved['en']['recipe']['BODY_{{1}}'] == '{{patient_name}}'
    assert saved['ar']['value_language'] == 'ar'
    preview = post(rig, '/preview', {'appointment': pending['appointment']})
    assert preview.json['text'].endswith('النص الجديد')
    assert preview.json['params']['BODY_{{1}}'] == 'مراجع'
    assert response.json['settings']['enabled'] is False
    assert response.json['settings']['pilot_ready'] == {'ar': False, 'en': False}
    assert reminders(rig)[0] == pending
    with rig.wa.db() as conn:
        history = json.loads(conn.execute('SELECT template_snapshot FROM whatsapp_reminders WHERE id=?',
                                         (test_message['id'],)).fetchone()[0])
    assert 'النص الجديد' not in history['components'][0]['text']
    assert not rig.sent


def test_existing_cross_locale_assignment_can_be_refreshed_but_new_mismatch_is_rejected(rig):
    shared_template(rig)
    rig.template['components'][0]['text'] += ' النص الجديد'
    response = save_template(rig, language='ar')
    assert response.status_code == 200, response.json
    assert response.json['settings']['templates']['ar']['components'] == rig.template['components']
    rig.template['template_id'] = 'another-template'
    assert save_template(rig, language='ar').status_code == 400
    assert not rig.sent


def test_resaving_current_copy_also_refreshes_stale_shared_copy(rig):
    shared_template(rig)
    pilot(rig)
    rig.template['components'][0]['text'] += ' النص الجديد'
    with rig.wa.db() as conn:
        settings = rig.wa.settings()
        settings['whatsapp']['templates']['en']['components'] = rig.template['components']
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(settings),))
    response = save_template(rig, language='en')
    assert response.status_code == 200, response.json
    assert response.json['settings']['templates']['ar']['components'] == rig.template['components']
    assert response.json['settings']['enabled'] is False


def test_refresh_does_not_replace_a_different_template_in_another_language(rig):
    shared_template(rig)
    with rig.wa.db() as conn:
        settings = rig.wa.settings()
        other = settings['whatsapp']['templates']['en']
        other['template_id'] = 'different-template'
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(settings),))
    rig.template['components'][0]['text'] += ' النص الجديد'
    response = save_template(rig)
    assert response.status_code == 200, response.json
    assert response.json['settings']['templates']['en'] == other
