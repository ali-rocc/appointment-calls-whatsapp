'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const copy=(node,value)=>globalThis.window?.setupCopy?window.setupCopy(node,value):(node.textContent=value);
  let state, whatsapp, busy = false, requestId = null, lastCall = null;
  async function api(path, body) {
    const options = body === undefined ? {} : {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': state?.csrf || ''}, body: JSON.stringify(body)};
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not reach the app. Check Recent calls before retrying.');
    return data;
  }
  function render() {
    const recordings = state?.settings.response_media || {};
    const missingClosing = state?.settings.use_closing && !['confirm', 'reschedule', 'cancel'].every(key => recordings[key]);
    const configured = state?.ready && state.callbacks_ready && whatsapp?.settings.token_ready && $('cw-language').value && !missingClosing;
    const unsaved = typeof dirty !== 'undefined' && dirty;
    $('cw-create-audio').disabled = busy || !state || unsaved;
    $('cw-button').disabled = busy || !configured || unsaved || !$('cw-reviewed').checked;
    copy($('cw-help'),busy ? 'Submitting your test call…' : unsaved ? 'Save your changes in Connection or Recordings first.' :
      !state?.ready ? 'Complete Connection and the main recording.' : !state.callbacks_ready ? 'Save a public app URL in Connection to receive your keypress.' :
      missingClosing ? 'Upload all three closing recordings, or turn closing messages off and save.' :
      !whatsapp?.settings.token_ready ? 'Save your Karzoun connection in WhatsApp settings.' : !$('cw-language').value ? 'Select and save an approved template in WhatsApp settings.' :
      !$('cw-reviewed').checked ? 'Preview the recording, then check the review box.' : 'Ready: call → press 1 → WhatsApp to the same number.');
    const config = state?.settings || {};
    const recording = config.source === 'url' ? config.audio_url : config.media_id && config.public_url ? `${config.public_url}/media/${config.media_id}.mp3` : '';
    $('cw-audio-url').classList.toggle('hidden', !recording);
    copy($('cw-audio-url-help'),recording ? ' — Maqsam must be able to open this without signing in.' :
      config.media_id ? 'Save a public app URL in Connection so Maqsam can access your recording.' : 'Create a recording and save a public app URL in Connection.');
    if (recording) $('cw-audio-url').href = recording;
    $('cw-check-audio').disabled = busy || !recording || unsaved;
    const preview = config.source === 'url' ? config.audio_url : config.media_id ? '/api/audio/preview?v=' + config.media_id : '';
    $('cw-audio-preview').classList.toggle('hidden', !preview);
    if (preview && $('cw-audio-preview').getAttribute('src') !== preview) $('cw-audio-preview').src = preview;
  }
  function showCall(call) {
    if (!call) return;
    lastCall = call;
    const reminder = call.whatsapp;
    let message = call.detail || 'Call submitted. Answer and press 1.';
    if (reminder) {
      const status = reminder.delivery_status || reminder.state;
      const labels = {waiting_confirmation: 'Waiting for you to answer and press 1.', scheduled: 'Confirmation received. Queued for immediate WhatsApp sending.',
        submitting: 'Confirmation received. Submitting to Karzoun…', sending: 'Karzoun is sending the WhatsApp message.',
        accepted: 'Karzoun accepted the message.', sent: 'WhatsApp message sent.', delivered: 'WhatsApp message delivered.', seen: 'WhatsApp message read.',
        cancelled: 'No WhatsApp sent: the call ended without confirmation.', blocked: 'WhatsApp settings need review.',
        uncertain: 'WhatsApp submission is uncertain. Check Karzoun before another test.', failed: 'WhatsApp delivery failed.'};
      message = labels[status] || status;
      if (reminder.error) message += ' ' + reminder.error;
    }
    copy($('cw-status'),message);
    if (['unknown', 'rejected'].includes(call.status)) copy($('cw-status'),call.detail || message);
  }
  async function refresh(initial = false) {
    [state, whatsapp] = await Promise.all([api('/api/state'), api('/api/whatsapp')]);
    const select = $('cw-language'), selected = select.value;
    const choices = Object.entries(whatsapp.settings.templates || {}).map(([language, template]) => {
      const option = document.createElement('option'); option.value = language;
      option.textContent = `${template.name} · ${template.language}`; return option;
    });
    select.replaceChildren(...choices);
    if (choices.some(option => option.value === selected)) select.value = selected;
    if (initial) $('cw-date').value = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Riyadh', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
    if (lastCall) {
      const history = await api('/api/calls');
      showCall(history.calls.find(call => call.id === lastCall.id));
    }
    render();
  }
  $('cw-reviewed').addEventListener('change', render);
  $('cw-language').addEventListener('change', render);
  $('cw-create-audio').addEventListener('click', async () => {
    if (busy || $('cw-create-audio').disabled) return;
    busy = true; $('cw-reviewed').checked = false; render();
    copy($('cw-audio-status'),'Creating and selecting your test recording…');
    try {
      const arabic = $('cw-audio-language').value === 'ar';
      const generated = await api('/api/speech', {voice: arabic ? 'ar-SA-ZariyahNeural' : 'en-US-JennyNeural', rate: 0,
        text: arabic ? 'مرحباً، هذا اتصال تجريبي بخصوص موعدك. لتأكيد الحضور وإرسال رسالة واتساب تجريبية، اضغط واحد. لطلب تغيير الموعد، اضغط اثنين. للاعتذار عن الحضور، اضغط ثلاثة.' :
          'Hello, this is a test call about your appointment. To confirm attendance and receive a WhatsApp test message, press one. To request rescheduling, press two. To decline the appointment, press three.'});
      state = await api('/api/audio/use-generated', {id: generated.audio.id, role: 'main'});
      // Keep the existing recording and connection controls in sync with this shortcut.
      if (typeof appState !== 'undefined') { appState = state; source = 'upload'; $('menu-reviewed').checked = false; renderState(); }
      copy($('cw-audio-status'),state.callbacks_ready ? 'Recording created and selected. Listen, then check the review box.' :
        'Recording created. Save the public URL in Connection, then preview and review the recording.');
    } catch (error) { copy($('cw-audio-status'),error.message); }
    finally { busy = false; render(); }
  });
  $('cw-check-audio').addEventListener('click', async () => {
    if (busy || $('cw-check-audio').disabled) return;
    busy = true; render(); copy($('cw-audio-status'),'Checking the public recording URL…');
    try { await api('/api/audio/check', {}); copy($('cw-audio-status'),'Public recording URL responds with MP3 audio. Ready for the call test.'); }
    catch (error) { copy($('cw-audio-status'),error.message); }
    finally { busy = false; render(); }
  });
  $('audio-url').addEventListener('input', () => { $('cw-reviewed').checked = false; render(); });
  $('audio-file').addEventListener('change', () => { $('cw-reviewed').checked = false; render(); });
  $('speech-use').addEventListener('click', () => { if ($('speech-role').value === 'main') { $('cw-reviewed').checked = false; render(); } });
  $('call-whatsapp-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || $('cw-button').disabled || !$('call-whatsapp-form').reportValidity()) return;
    busy = true; render(); requestId ||= crypto.randomUUID();
    try {
      copy($('cw-status'),'Checking the public recording URL before calling…');
      await api('/api/audio/check', {});
      const result = await api('/api/calls', {phone: $('cw-phone').value, request_id: requestId, mode: 'appointment',
        menu_reviewed: $('cw-reviewed').checked, whatsapp_confirmation_test: true,
        appointment: {patient_name: $('cw-patient').value, doctor: $('cw-doctor').value,
          date: $('cw-date').value, time: $('cw-time').value, language: $('cw-language').value}});
      requestId = null; showCall(result.call);
    } catch (error) { copy($('cw-status'),error.message); }
    finally { busy = false; render(); }
  });
  async function init() {
    try {
      // Share the operator session created by the main page before concurrent reads.
      if (typeof appReady !== 'undefined') await appReady;
      await refresh(true);
    } catch (error) { copy($('cw-status'),error.message); }
    setInterval(() => { if (!document.hidden && !busy) refresh().catch(error => { copy($('cw-status'),error.message); }); }, 2000);
  }
  init();
})();
