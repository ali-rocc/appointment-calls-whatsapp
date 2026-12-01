import json
import uuid

import pytest
import requests

from helpers import create_app
from test_whatsapp import rig, details, pilot, post, stamp
from waiting_answer_whatsapp import TEMPLATE_ID, TEMPLATE_NAME
from whatsapp_reminders import appointment_details


def setup_waiting(rig, verify=True):
    pilot(rig)
    rig.template.update(template_id=TEMPLATE_ID, name=TEMPLATE_NAME, language='en', components=[
        {'type': 'BODY', 'text': 'أهلاً {{1}} موعدك {{2}} بتاريخ {{3}} مع {{4}}'},
        {'type': 'BUTTONS', 'buttons': [
            {'type': 'QUICK_REPLY', 'text': 'تأكيد الموعد'},
            {'type': 'QUICK_REPLY', 'text': 'تأجيل الموعد'}]}],
        mapping=[{'name': name} for name in ('BODY_{{1}}','BODY_{{2}}','BODY_{{3}}','BODY_{{4}}','BUTTON_1','BUTTON_2')])
    response = post(rig, '/waiting-answer/template', {})
    assert response.status_code == 200, response.json
    assert response.json['settings']['enabled'] is True  # Existing reminders remain enabled.
    if verify:
        response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104',
                                     'appointment': details(), 'message_kind': 'waiting_answer'})
        assert response.status_code == 202 and response.json['reminder']['state'] == 'accepted', response.json
        assert post(rig, '/waiting-answer/enabled', {'enabled': True}).status_code == 200
        rig.sent.clear()


def unanswered(rig, day='2026-10-02', status='terminated', result=None, key=None, patient='مراجع تجريبي'):
    saved = details(date=day, patient_name=patient, phone='+966500000101', status='غير مؤكد')
    canonical = appointment_details(saved, saved['phone'])['appointment_id']
    key = key or canonical
    saved['appointment_id'] = key
    identifier = str(uuid.uuid4())
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES(?,?,?,?,'[]','complete')",
                     (identifier, 'appointments.xlsx', rig.clock[0], day))
        conn.execute("""INSERT INTO calls(id,phone,created,status,result,token_hash,callbacks,mode,appointment_ref)
                        VALUES(?,?,?,?,?,'test',1,'appointment',?)""",
                     (identifier, saved['phone'], rig.clock[0], status, result, key))
        conn.execute("""INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,call_id)
                        VALUES(?,?,?,?,'[]',?)""", (identifier, identifier, key, json.dumps(saved), identifier))
    return identifier, key


def waiting_rows(rig):
    with rig.wa.db() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='waiting_answer'")]


def test_today_calls_send_now_for_upcoming_appointments_and_never_today_bookings(rig):
    unanswered(rig, '2026-10-01')  # Today's handled appointments are excluded.
    report_id, key = unanswered(rig)
    setup_waiting(rig)
    rig.wa.tick(); rig.wa.tick()
    assert len(waiting_rows(rig)) == 1 and len(rig.sent) == 1
    assert waiting_rows(rig)[0]['due'] == rig.clock[0]
    sent = rig.sent[0]
    assert sent['templateName'] == TEMPLATE_NAME and sent['language'] == 'en'
    assert sent['params'] == {'BODY_{{1}}':'مراجع تجريبي','BODY_{{2}}':'الجمعة الساعة 11:00 ص',
                              'BODY_{{3}}':'02/10/2026','BODY_{{4}}':'د. تجريبي',
                              'BUTTON_1':'تأكيد الموعد','BUTTON_2':'تأجيل الموعد'}
    listed = rig.client.get('/api/whatsapp?report='+report_id).json
    assert listed['total'] == 1 and listed['reminders'][0]['purpose'] == 'waiting_answer'
    with rig.wa.db() as conn:
        activity = rig.app.extensions['workflow'].activity.summary(conn, key)
        assert activity['needs_followup'] and len(activity['reminders']) == 1
    rig.clock[0] = stamp('2026-10-02','12:00'); rig.wa.tick()
    assert len(rig.sent) == 1  # No appointment-day repeat.
    unanswered(rig,'2026-10-03',patient='بديل')
    rig.wa.tick()
    assert len(rig.sent) == 2  # New calls continue to qualify on future days.


@pytest.mark.parametrize('status,result,done', [
    ('terminated','1',False),('terminated','2',False),('terminated','3',False),
    ('unknown',None,False),('submitted',None,False),('closing',None,False),('terminated',None,True)])
def test_only_unanswered_open_followups_qualify(rig, status, result, done):
    setup_waiting(rig)
    identifier, _ = unanswered(rig, status=status, result=result)
    if done:
        with rig.wa.db() as conn:
            conn.execute('UPDATE appointment_rows SET followup_done=1 WHERE id=?',(identifier,))
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick()
    assert not waiting_rows(rig) and not rig.sent


@pytest.mark.parametrize('change', ['confirmation','cancel','reschedule','followup','active','changed','confirmed_report'])
def test_recheck_after_template_preflight(rig, change):
    setup_waiting(rig)
    identifier, key = unanswered(rig)
    rig.clock[0] = stamp('2026-10-01',clock='12:00')
    def update():
        with rig.wa.db() as conn:
            if change in ('confirmation','cancel','reschedule'):
                conn.execute('UPDATE calls SET result=? WHERE id=?', ({'confirmation':'1','cancel':'3','reschedule':'2'}[change],identifier))
            elif change == 'followup':
                conn.execute('UPDATE appointment_rows SET followup_done=1 WHERE id=?',(identifier,))
            elif change == 'active':
                conn.execute("UPDATE calls SET status='submitted' WHERE id=?",(identifier,))
            elif change == 'changed':
                conn.execute("UPDATE appointment_rows SET snapshot=json_set(snapshot,'$.time','18:00') WHERE id=?",(identifier,))
            else:
                saved = details(status='مؤكد', appointment_id=key)
                conn.execute("INSERT INTO confirmed_whatsapp_rows VALUES('confirmed','batch',?,'[]',?)", (json.dumps(saved),key))
    rig.provider['on_detail'] = update
    rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['state'] == 'cancelled'


def test_immediate_on_call_day_even_before_noon_after_five_and_for_saturday(rig):
    setup_waiting(rig)
    rig.clock[0] = stamp('2026-10-02','09:15')
    unanswered(rig,'2026-10-03');rig.wa.tick()
    assert len(rig.sent) == 1 and waiting_rows(rig)[0]['due'] == rig.clock[0]
    rig.clock[0] = stamp('2026-10-02','18:00')
    unanswered(rig,'2026-10-03',patient='بديل');rig.wa.tick()
    assert len(rig.sent) == 2


def test_paused_requests_expire_at_midnight_and_old_calls_are_not_backfilled(rig):
    setup_waiting(rig)
    post(rig,'/waiting-answer/enabled',{'enabled':False})
    unanswered(rig,'2026-10-03');rig.wa.tick()
    assert not rig.sent and len(waiting_rows(rig)) == 1
    rig.clock[0] = stamp('2026-10-02','00:00')
    post(rig,'/waiting-answer/enabled',{'enabled':True});rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['state'] == 'expired'
    # This upcoming appointment has only yesterday's calls, so no fresh job appears.
    assert len(waiting_rows(rig)) == 1


def test_separate_verification_preview_and_pause(rig):
    setup_waiting(rig,verify=False)
    assert post(rig,'/waiting-answer/enabled',{'enabled':True}).status_code == 400
    preview = post(rig,'/preview',{'appointment':details(),'message_kind':'waiting_answer'})
    assert preview.json['template'] == TEMPLATE_NAME and len(preview.json['buttons']) == 2
    assert not rig.sent
    unanswered(rig)
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick()
    assert not rig.sent


def test_duplicate_booking_aliases_restart_and_uncertain_submission(rig):
    setup_waiting(rig)
    _, key = unanswered(rig)
    unanswered(rig,key='booking-1')
    rig.provider['send_error'] = requests.Timeout()
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick(); rig.wa.tick()
    assert len(waiting_rows(rig)) == 1 and len(rig.sent) == 1
    assert waiting_rows(rig)[0]['state'] == 'uncertain'
    app = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport,
                     whatsapp_clock=lambda:rig.clock[0])
    app.extensions['whatsapp'].tick()
    assert len(rig.sent) == 1


def test_staff_cancellation_survives_repeated_ticks(rig):
    setup_waiting(rig); unanswered(rig)
    post(rig,'/waiting-answer/enabled',{'enabled':False})
    rig.clock[0] = stamp('2026-10-01',clock='11:59'); rig.wa.tick()
    row = waiting_rows(rig)[0]
    assert post(rig,'/'+row['id']+'/cancel',{'note':'Staff cancelled follow-up message'}).status_code == 200
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick(); rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['staff_cancelled']


def test_structured_manual_calls_qualify_but_call_tests_do_not(rig):
    setup_waiting(rig)
    identifier, _ = unanswered(rig)
    with rig.wa.db() as conn:
        snapshot = conn.execute('SELECT snapshot FROM appointment_rows WHERE id=?',(identifier,)).fetchone()[0]
        conn.execute('INSERT INTO manual_appointments VALUES(?,?)',(identifier,snapshot))
        conn.execute('DELETE FROM appointment_rows WHERE id=?',(identifier,))
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick()
    assert len(rig.sent) == 1
    test_id, _ = unanswered(rig,patient='اختبار')
    with rig.wa.db() as conn:
        conn.execute("""INSERT INTO whatsapp_reminders(id,appointment_key,purpose,call_id,snapshot,due,created,updated,state)
            VALUES('call-test','call-test','test',?,?,0,0,0,'cancelled')""",(test_id,snapshot))
    rig.wa.tick()
    assert len(rig.sent) == 1


def test_independent_toggle_and_master_switch_pause_then_resume(rig):
    setup_waiting(rig); unanswered(rig)
    assert post(rig,'/waiting-answer/enabled',{'enabled':False}).status_code == 200
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['state'] == 'scheduled'
    assert post(rig,'/waiting-answer/enabled',{'enabled':True}).status_code == 200
    assert post(rig,'/enabled',{'enabled':False}).status_code == 200
    rig.wa.tick(); assert not rig.sent
    with rig.wa.db() as conn:
        config=rig.wa.settings();config['whatsapp']['enabled']=True
        conn.execute('UPDATE settings SET value=? WHERE id=1',(json.dumps(config),))
    rig.wa.tick(); assert len(rig.sent) == 1


def test_pending_no_response_messages_do_not_starve_other_work_when_paused(rig):
    setup_waiting(rig)
    post(rig,'/waiting-answer/enabled',{'enabled':False})
    for index in range(21):
        unanswered(rig,patient='Patient '+str(index))
    rig.wa.tick()
    config=rig.wa.settings()
    config['whatsapp']['templates']['ar']=config['whatsapp']['waiting_answer']['template']
    rig.wa.save_settings(config)
    with rig.wa.db() as conn:
        snapshot=details(phone='+966500000104')
        conn.execute("""INSERT INTO whatsapp_reminders(id,appointment_key,purpose,snapshot,due,created,updated)
            VALUES('regular-reminder','regular-reminder','reminder',?,?,?,?)""",
            (json.dumps(snapshot),rig.clock[0]+1,rig.clock[0],rig.clock[0]))
    rig.clock[0] += 2; rig.wa.tick()
    assert len(rig.sent) == 1


def test_retry_call_pauses_message_then_no_response_restores_same_row(rig):
    setup_waiting(rig); identifier, _ = unanswered(rig)
    post(rig,'/waiting-answer/enabled',{'enabled':False})
    rig.clock[0] = stamp('2026-10-01',clock='11:59'); rig.wa.tick()
    first = waiting_rows(rig)[0]['id']
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET status='submitted' WHERE id=?",(identifier,))
    rig.clock[0] = stamp('2026-10-01',clock='12:00'); rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['state'] == 'cancelled'
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET status='terminated' WHERE id=?",(identifier,))
    post(rig,'/waiting-answer/enabled',{'enabled':True})
    rig.wa.tick()
    assert len(rig.sent) == 1 and waiting_rows(rig)[0]['id'] == first


def test_waits_for_configured_retry_limit_before_requesting_confirmation(rig):
    setup_waiting(rig)
    rig.app.extensions['workflow'].scheduler.enabled=True
    identifier, key=unanswered(rig)
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO retry_plans(root_id,last_id,max_retries,attempts,state) VALUES(?,?,1,0,'scheduled')",
                     (identifier,identifier))
    rig.wa.tick()
    assert not waiting_rows(rig) and not rig.sent
    rig.clock[0] += 3600
    final_id,_=unanswered(rig,key=key)
    with rig.wa.db() as conn:
        conn.execute("UPDATE retry_plans SET last_id=?,attempts=1,state='watching' WHERE root_id=?",(final_id,identifier))
    rig.wa.tick();rig.wa.tick()
    assert len(rig.sent)==1 and waiting_rows(rig)[0]['call_id']==final_id


def test_prepared_manual_callback_delays_confirmation_request(rig):
    setup_waiting(rig)
    identifier,key=unanswered(rig)
    with rig.wa.db() as conn:
        snapshot=conn.execute('SELECT snapshot FROM appointment_rows WHERE id=?',(identifier,)).fetchone()[0]
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES('callback','Callback',?,'2026-10-02','[]','review')",(rig.clock[0],))
        conn.execute("""INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,retry_kind)
            VALUES('callback','callback',?,?,'[]','no_response')""",(key,snapshot))
    rig.wa.tick();assert not rig.sent
    with rig.wa.db() as conn:
        conn.execute("UPDATE batches SET state='archived' WHERE id='callback'")
    rig.wa.tick();assert len(rig.sent)==1


def test_midnight_during_provider_preflight_expires_without_submission(rig):
    setup_waiting(rig);unanswered(rig,'2026-10-03')
    rig.provider['on_detail']=lambda:rig.clock.__setitem__(0,stamp('2026-10-02','00:00'))
    rig.wa.tick()
    assert not rig.sent and waiting_rows(rig)[0]['state']=='expired'
