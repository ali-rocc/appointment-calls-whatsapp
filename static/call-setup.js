'use strict';
const $ = (id) => document.getElementById(id);
const copy = (node, value) => window.setupCopy(node, value);
let appState, source = 'upload', busy = false, dirty = false, requestId = null;
const labels = { submitting: 'Submitting', submitted: 'Submitted', unknown: 'Check Maqsam', rejected: 'Rejected', 'awaiting-connect': 'Calling', 'awaiting-entry': 'Connected', closing: 'Closing', terminated: 'Ended' };

function notice(message, bad = false) {
  copy($('notice'), message);
  $('notice').className = 'notice' + (bad ? ' bad' : '');
}
async function api(path, options = {}) {
  const headers = { 'X-CSRF-Token': appState?.csrf || '', ...options.headers };
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { ...options, headers });
  let data;
  try { data = await response.json(); } catch { throw new Error('The app could not process the request. Refresh the page and try again.'); }
  if (!response.ok) throw new Error(data.error || 'The request failed.');
  return data;
}
function renderState(fill = false) {
  const config = appState.settings;
  if (fill) {
    $('base-url').value = config.base_url || '';
    $('public-url').value = config.public_url || '';
    $('audio-url').value = config.audio_url || '';
    source = config.source || 'upload';
    $('use-closing').checked = Boolean(config.use_closing);
  }
  $('source-upload').classList.toggle('selected', source === 'upload');
  $('source-url').classList.toggle('selected', source === 'url');
  $('source-upload').setAttribute('aria-pressed',String(source==='upload'));
  $('source-url').setAttribute('aria-pressed',String(source==='url'));
  $('upload-panel').classList.toggle('hidden', source !== 'upload');
  $('url-panel').classList.toggle('hidden', source !== 'url');
  $('audio-preview').classList.toggle('hidden', source !== 'upload' || !config.media_id);
  if (config.media_id) {
    const previewUrl = '/api/audio/preview?v=' + config.media_id;
    if ($('audio-preview').getAttribute('src') !== previewUrl) $('audio-preview').src = previewUrl;
    copy($('upload-label'),config.media_name);
  }
  const callPreview=source==='url'?config.audio_url:config.media_id?'/api/audio/preview?v='+config.media_id:'';
  $('call-audio-preview').classList.toggle('hidden',!callPreview);
  if(callPreview&&$('call-audio-preview').getAttribute('src')!==callPreview)$('call-audio-preview').src=callPreview;
  copy($('selected-recording'),source === 'upload' ? (config.media_name || 'No recording selected') : 'Hosted MP3 recording');
  copy($('recording-detail'),appState.audio_ready ? 'Ready to play when the call connects' : (source === 'upload' && config.media_id ? 'Add a public app URL to make this file reachable' : 'Choose a recording in Recordings.'));
  copy($('readiness'),dirty ? 'Unsaved changes' : appState.ready ? 'Ready to call' : 'Setup needed');
  $('readiness').className = 'pill ' + (appState.ready && !dirty ? 'success' : 'neutral');
  copy($('credential-status'),appState.credentials_ready ? 'Credentials entered' : 'Credentials needed');
  $('credential-status').className = 'pill ' + (appState.credentials_ready ? 'success' : 'neutral');
  const appointment = $('call-mode').value === 'appointment';
  $('appointment-fields').classList.toggle('hidden', !appointment);
  $('review-label').classList.toggle('hidden', !appointment);
  const recordings = config.response_media || {};
  for (const role of Object.keys(responseScripts)) {
    const item = recordings[role];
    copy($('name-' + role),item ? item.name : 'No recording uploaded');
    const player = $('preview-' + role);
    player.classList.toggle('hidden', !item);
    if (item) {
      const url = '/api/audio/preview?role=' + role + '&v=' + item.id;
      if (player.getAttribute('src') !== url) player.src = url;
    }
  }
  const missingClosing = config.use_closing && !['confirm', 'reschedule', 'cancel'].every(role => recordings[role]);
  const menuReady = !appointment || (appState.callbacks_ready && $('menu-reviewed').checked && !missingClosing);
  $('call-button').disabled = !appState.ready || busy || dirty || !menuReady;
  copy($('call-help'),busy ? 'Sending your call request…' : dirty ? 'Save your setup changes before calling.' : !appState.ready ? 'Complete Connection and choose a recording.' : appointment && !appState.callbacks_ready ? 'Add a public app URL to receive appointment responses.' : appointment && missingClosing ? 'Upload all three closing messages, or turn them off and save setup.' : appointment && !$('menu-reviewed').checked ? 'Preview the spoken menu and check the box above.' : 'Places a real call. No automatic redial; standard Maqsam charges apply.');
}
function markDirty() { dirty = true; renderState(); }
['base-url', 'access-key', 'access-secret', 'public-url', 'audio-url'].forEach(id => $(id).addEventListener('input', markDirty));
['upload', 'url'].forEach(value => $('source-' + value).addEventListener('click', () => { source = value; markDirty(); }));
$('use-closing').addEventListener('change', markDirty);
$('call-mode').addEventListener('change', () => renderState());
$('menu-reviewed').addEventListener('change', () => renderState());
$('manual-reminder').addEventListener('change', () => {
  $('manual-reminder-fields').classList.toggle('hidden', !$('manual-reminder').checked);
  for (const id of ['manual-patient', 'manual-doctor', 'manual-date', 'manual-time']) $(id).required = $('manual-reminder').checked && $('call-mode').value === 'appointment';
});
$('call-mode').addEventListener('change', () => {
  for (const id of ['manual-patient', 'manual-doctor', 'manual-date', 'manual-time']) $(id).required = $('manual-reminder').checked && $('call-mode').value === 'appointment';
});
$('audio-url').addEventListener('input', () => { $('menu-reviewed').checked = false; renderState(); });

$('settings-form').addEventListener('submit', async event => {
  event.preventDefault();
  $('save-button').disabled = true;
  try {
    appState = await api('/api/settings', { method: 'POST', body: JSON.stringify({
      base_url: $('base-url').value, access_key: $('access-key').value, access_secret: $('access-secret').value,
      public_url: $('public-url').value, audio_url: $('audio-url').value, source, use_closing: $('use-closing').checked
    }) });
    $('access-key').value = ''; $('access-secret').value = ''; dirty = false;
    renderState(true);
    notice(appState.ready ? 'Setup saved. You can now place a test call. Credentials will be checked by Maqsam when you call.' : 'Setup saved. Add your recording and a reachable audio address to enable calling.');
  } catch (error) { notice(error.message, true); }
  finally { $('save-button').disabled = false; }
});
$('audio-file').addEventListener('change', async () => {
  const file = $('audio-file').files[0];
  if (!file) return;
  if (file.size > 25 * 1024 * 1024) { notice('Choose a file smaller than 25 MB.', true); return; }
  const form = new FormData(); form.append('audio', file);
  $('audio-file').disabled = true; copy($('upload-label'),'Preparing your recording…');
  try {
    appState = await api('/api/audio', { method: 'POST', body: form });
    $('menu-reviewed').checked = false;
    renderState();
    notice('Recording uploaded and converted to MP3. Use the player to preview it.');
  } catch (error) { notice(error.message, true); copy($('upload-label'),'Choose your recording'); }
  finally { $('audio-file').disabled = false; $('audio-file').value = ''; }
});
$('call-form').addEventListener('submit', async event => {
  event.preventDefault(); if (busy || !appState.ready || dirty) return;
  busy = true; renderState();
  // Reuse this identifier if our local request is interrupted, preventing a second provider call.
  requestId ||= crypto.randomUUID();
  try {
    const data = await api('/api/calls', { method: 'POST', body: JSON.stringify({ phone: $('phone').value, timeout: Number($('timeout').value), request_id: requestId,
      mode: $('call-mode').value, appointment_ref: $('appointment-ref').value, menu_reviewed: $('menu-reviewed').checked,
      appointment: $('manual-reminder').checked && $('call-mode').value === 'appointment' ? {
        patient_name: $('manual-patient').value, doctor: $('manual-doctor').value, date: $('manual-date').value,
        time: $('manual-time').value, language: $('manual-language').value
      } : undefined }) });
    requestId = null;
    const call = data.call;
    notice(call.detail || 'Call request sent.', ['unknown', 'rejected'].includes(call.status));
    await refreshCalls();
  } catch (error) { notice(error.message, true); }
  finally { busy = false; renderState(); }
});
function cell(text) { const td = document.createElement('td'); copy(td,text); return td; }
async function refreshCalls() {
  const { calls } = await api('/api/calls');
  $('empty-history').classList.toggle('hidden', calls.length !== 0);
  const rows = calls.map(call => {
    const row = document.createElement('tr');
    const phone = cell(call.phone);
    if (call.appointment_ref) { const ref = document.createElement('small'); ref.textContent = 'Appointment ' + call.appointment_ref; phone.append(ref); }
    if (call.inquiry_id) { const id = document.createElement('small'); id.textContent = 'ID ' + call.inquiry_id; phone.append(id); }
    const status = document.createElement('td'), badge = document.createElement('span');
    badge.className = 'pill ' + (['unknown', 'rejected'].includes(call.status) ? 'error' : call.result ? 'success' : 'neutral');
    copy(badge,labels[call.status] || call.status); status.append(badge);
    const details = cell('');
    const responseLabel = document.createElement('strong'); copy(responseLabel,call.response_label || 'Greeting test'); details.append(responseLabel);
    const detail = document.createElement('div'); copy(detail,call.detail || 'Waiting for a response…'); details.append(detail);
    if (call.whatsapp) { const wa = document.createElement('small'); wa.textContent = 'WhatsApp: ' + (call.whatsapp.delivery_status || call.whatsapp.state) + ' · ' + new Date(call.whatsapp.due * 1000).toLocaleString('en-GB', {timeZone: 'Asia/Riyadh'}); details.append(wa); }
    row.append(phone, cell(new Date(call.created * 1000).toLocaleString('en-GB', { timeZone:'Asia/Riyadh',month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })), status, details);
    return row;
  });
  $('call-rows').replaceChildren(...rows);
}
$('refresh').addEventListener('click', () => refreshCalls().catch(error => notice(error.message, true)));
async function start() {
  try {
    appState = await api('/api/state'); renderState(true); await refreshCalls();
    const data = await api('/api/speech/voices'); speechVoices = data.voices; renderSpeechVoices();
    setInterval(() => { if (!document.hidden) refreshCalls().catch(() => {}); }, 4000);
  } catch (error) { notice('Could not connect to the local server. ' + error.message, true); }
}
const responseScripts = {
  confirm: ['1 · Attendance confirmed', 'شكراً، تم تسجيل تأكيد حضوركم.', 'Thank you. We have recorded your confirmation.'],
  reschedule: ['2 · Rescheduling requested', 'تم استلام طلب تغيير موعدكم، وسيتواصل معكم فريقنا.', 'We have received your rescheduling request. Our team will contact you.'],
  cancel: ['3 · Appointment declined', 'تم تسجيل اعتذاركم عن الحضور.', 'We have recorded that you cannot attend.'],
  invalid: ['Invalid key · optional', 'الخيار غير صحيح. لتأكيد الحضور اضغط 1. لطلب تغيير الموعد اضغط 2. للاعتذار عن الحضور اضغط 3.', 'Invalid choice. Press 1 to confirm, 2 to request rescheduling, or 3 to decline the appointment.'],
  timeout: ['No response · optional', 'لم نتلق اختياركم. يرجى التواصل مع العيادة. شكراً لكم.', 'We did not receive your response. Please contact the clinic. Thank you.']
};
for (const [role, [title, arabic, english]] of Object.entries(responseScripts)) {
  const panel = document.createElement('div'); panel.className = 'response-panel';
  const label = document.createElement('label'); label.htmlFor = 'upload-' + role; copy(label,title);
  const script = document.createElement('p'); script.lang = 'ar'; script.dir = 'rtl'; script.textContent = arabic;
  const translation = document.createElement('small'); translation.textContent = english;translation.lang='en';translation.dir='ltr';
  const input = document.createElement('input'); input.type = 'file'; input.accept = '.mp3,.wav'; input.id = 'upload-' + role;
  const filename = document.createElement('small'); filename.id = 'name-' + role;
  const preview = document.createElement('audio'); preview.id = 'preview-' + role; preview.controls = true; preview.preload = 'none'; preview.className = 'hidden';
  input.addEventListener('change', async () => {
    if (!input.files[0]) return;
    const form = new FormData(); form.append('audio', input.files[0]); form.append('role', role);
    input.disabled = true;
    try { appState = await api('/api/audio', { method: 'POST', body: form }); renderState(); notice('Response recording saved.'); }
    catch (error) { notice(error.message, true); }
    finally { input.disabled = false; input.value = ''; }
  });
  const details=document.createElement('details'),summary=document.createElement('summary');
  summary.dataset.ar='نص التسجيل';summary.textContent='Recording script';summary.dataset.en=summary.textContent;
  if(document.documentElement.lang==='ar')summary.textContent=summary.dataset.ar;
  details.append(summary,script,translation);
  panel.append(label, input, filename, preview,details); $('response-uploads').append(panel);
}
let speechVoices = [], generatedAudio = null, generatedInput = '', speechBusy = false;
function speechInput() { return JSON.stringify({ text: $('speech-text').value, voice: $('speech-voice').value, rate: Number($('speech-rate').value) }); }
function speechChanged() {
  $('speech-count').textContent = $('speech-text').value.length.toLocaleString() + ' / 3,000';
  $('speech-generate').disabled = speechBusy || !$('speech-text').value.trim() || !$('speech-voice').value;
  $('speech-use').disabled = speechBusy || !generatedAudio || generatedInput !== speechInput();
}
function renderSpeechVoices() {
  const voices = speechVoices.filter(voice => voice.language === $('speech-language').value);
  $('speech-voice').replaceChildren(...voices.map(voice => {
    const option = document.createElement('option'); option.value = voice.id; option.textContent = voice.label; return option;
  }));
  $('speech-text').placeholder = $('speech-language').value === 'ar' ? 'اكتب النص الذي تريد تحويله إلى صوت هنا…' : 'Type the words you want the recipient to hear…';
  speechChanged();
}
$('speech-language').addEventListener('change', renderSpeechVoices);
['speech-text', 'speech-voice', 'speech-rate'].forEach(id => $(id).addEventListener('input', speechChanged));
$('speech-template').addEventListener('click', () => {
  const role = $('speech-role').value, arabic = $('speech-language').value === 'ar';
  $('speech-text').value = role === 'main' ? (arabic
    ? 'مرحباً، هذا اتصال تجريبي بخصوص موعدكم. لتأكيد الحضور اضغط واحد. لطلب تغيير الموعد اضغط اثنين. للاعتذار عن الحضور اضغط ثلاثة.'
    : 'Hello, this is a test call about your appointment. To confirm attendance, press one. To request rescheduling, press two. To decline the appointment, press three.') : responseScripts[role][arabic ? 1 : 2];
  speechChanged();
});
$('speech-form').addEventListener('submit', async event => {
  event.preventDefault(); if (speechBusy) return;
  const snapshot = speechInput();
  speechBusy = true; speechChanged(); copy($('speech-status'),'Generating your MP3… This can take up to a minute.');
  try {
    const result = await api('/api/speech', { method: 'POST', body: snapshot });
    generatedAudio = result.audio; generatedInput = snapshot;
    $('speech-result').classList.remove('hidden'); $('speech-filename').textContent = generatedAudio.name;
    $('speech-preview').src = generatedAudio.preview_url; $('speech-download').href = generatedAudio.download_url;
    copy($('speech-status'),generatedInput === speechInput() ? 'Audio ready. Listen, then use it for the selected part of your call.' : 'Audio generated from the earlier text. Generate again to include your latest edits.');
  } catch (error) { copy($('speech-status'),error.message); }
  finally { speechBusy = false; speechChanged(); }
});
$('speech-use').addEventListener('click', async () => {
  if (!generatedAudio || generatedInput !== speechInput() || speechBusy) return;
  const role = $('speech-role').value;
  $('speech-use').disabled = true;
  try {
    appState = await api('/api/audio/use-generated', { method: 'POST', body: JSON.stringify({ id: generatedAudio.id, role }) });
    if (role === 'main') { source = 'upload'; $('menu-reviewed').checked = false; }
    renderState();
    copy($('speech-status'),'Recording assigned. No call has been placed.');
    notice(role === 'main' ? 'Your generated MP3 is now the main recording. Preview it and check the menu review box before calling.' : 'Generated response recording saved. Enable closing messages once all three are ready.');
  } catch (error) { copy($('speech-status'),error.message); }
  finally { speechChanged(); }
});
const appReady = start();
