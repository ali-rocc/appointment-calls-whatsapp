'use strict';
(() => {
  const dictionary = {
    scheduler:['جدولة التذكيرات','Reminder scheduler'], messages:['رسائل واتساب','WhatsApp messages'],
    friday:['اتصالات الجمعة','Friday calls'], setupTab:['الإعدادات','Setup'], manual:['إضافة موعد','Add appointment'],
    fridayExport:['تصدير قائمة الجمعة · Excel','Export Friday list · Excel'],
    fridayExportHint:['يُصدّر جميع نتائج البحث والتصفية، بما فيها الصفحات الأخرى. ارفع الملف في واتساب المؤكد؛ تُقبل المواعيد المؤكدة فقط بعد المراجعة.','Exports every matching row, including other pages. Upload the file in Confirmed WhatsApp; only confirmed appointments can be selected after review.'],
    openConfirmed:['فتح واتساب المؤكد','Open Confirmed WhatsApp'],
    search:['بحث بالاسم أو الجوال أو الطبيب أو التاريخ','Search name, phone, doctor or date'], find:['بحث','Search'], clear:['مسح البحث','Clear search'],
    all:['الكل','All'], upcoming:['القادمة','Upcoming'], attention:['تحتاج متابعة','Needs follow-up'], finished:['المكتملة','Finished'],
    noMatches:['لا توجد نتائج لهذا البحث.','No matching appointments.'], callDue:['موعد الاتصال','Call due'],
    confirmed:['أكد الموعد','Confirmed'], cancelRequested:['طلب إلغاء الموعد','Cancellation requested'], rescheduleRequested:['طلب تغيير الموعد','Reschedule requested'],
    noResponse:['لم يرد على المكالمة','No response'], unknownResult:['تحقق من نتيجة المكالمة','Check call outcome'],
    fridayTiming:['الجمعة · ٢ مساءً بتوقيت السعودية · لمواعيد السبت التي لم يرد أصحابها','Friday · 2 PM Riyadh · Saturday patients who have not responded'],
    callStatus:['حالة الاتصال','Call status'],
    callDateFrom:['تاريخ الاتصال من','Call date from'], callDateTo:['تاريخ الاتصال إلى','Call date to'],
    callDateHint:['حسب تاريخ الاتصال المجدول بتوقيت السعودية. اختر التاريخ نفسه في الحقلين لعرض جمعة واحدة، أو اتركهما فارغين لعرض جميع التواريخ.','Uses the scheduled call date in Riyadh time. Choose the same date in both fields for one Friday, or leave them blank for all dates.'],
    applyFilters:['تطبيق التصفية','Apply filters'], clearFilters:['مسح التصفية','Clear filters'],
    invalidDateRange:['يجب أن يكون تاريخ البداية قبل تاريخ النهاية أو مساوياً له.','The start call date must be on or before the end date.'],
    followupDone:['تمت المتابعة بواسطة الموظف','Staff follow-up completed'],
    report:['الكشف المرفوع','Submitted report'],allMessages:['جميع الرسائل','All messages'],
    noReport:['رسائل بدون كشف','Messages without a report'],reportEmpty:['لا توجد رسائل واتساب لهذا الكشف بعد.','No WhatsApp messages for this report yet.'],
    saturdayTitle:['اتصال الجمعة لمواعيد السبت','Friday calls for Saturday appointments'],
    saturdayEnabled:['اتصل يوم الجمعة الساعة ٢ مساءً بأصحاب مواعيد السبت الذين لم يردوا','Call unanswered Saturday appointments on Friday at 2 PM'],
    saturdayHint:['اتصال متابعة واحد لمن لم يسجل رداً في الاتصالات السابقة. يُستبعد من أكد أو طلب الإلغاء أو تغيير الموعد، أو أكمل الموظف متابعته. تتوقف الاتصالات المتأخرة عند ٥ مساءً يوم الجمعة. هذا المفتاح مستقل عن رسائل واتساب.','One follow-up call for patients with no response to earlier calls. Confirmation, cancellation, rescheduling, or completed staff follow-up stops the call. Delayed calls stop at 5 PM Friday. This switch is separate from WhatsApp messages.'],
    saturdayOn:['اتصال الجمعة الإضافي مفعّل','Extra Friday calls enabled'],
    saturdayOff:['اتصال الجمعة الإضافي متوقف','Extra Friday calls off'],
    saturdayEmpty:['لا توجد اتصالات إضافية محفوظة لمواعيد السبت.','No saved extra calls for Saturday appointments.'],
    saturdayCancel:['إلغاء اتصال الجمعة فقط','Cancel Friday call only'],
    saturdayRecordings:['عرض التسجيل ونتيجة الاتصال','View recording and call result'],
    saturday_scheduled:['مجدول ليوم الجمعة الساعة ٢ مساءً','Scheduled for Friday at 2 PM'],
    saturday_preparing:['جارٍ تجهيز تسجيل اتصال الجمعة','Preparing Friday call recording'],
    saturday_queued:['بانتظار الاتصال','Waiting to call'],
    saturday_paused:['متوقف مؤقتاً','Paused'],saturday_blocked:['يحتاج مراجعة','Needs review'],
    saturday_calling:['المكالمة جارية','Call in progress'],saturday_complete:['انتهى الاتصال','Call ended'],
    saturday_cancelled:['تم إلغاء الاتصال الإضافي','Extra call cancelled'],saturday_expired:['انتهت مهلة اتصال الجمعة','Friday call window ended'],
    saturday_failed:['تعذر بدء الاتصال','Call submission failed'],saturday_uncertain:['نتيجة الاتصال غير محسومة','Call outcome uncertain'],
    saturday_call_cancelled:['أُلغي اتصال الجمعة أو لم يعد الموعد بانتظار رد.','Friday call cancelled or the appointment is no longer awaiting a response.'],
    saturday_calls_disabled:['اتصالات الجمعة الإضافية متوقفة.','Extra Friday calls are off.'],
    saturday_call_window_closed:['انتهت مهلة الاتصال يوم الجمعة الساعة ٥ مساءً.','The Friday call window closed at 5 PM.'],
    saturday_call_details_changed:['تغيرت بيانات الموعد. راجع الموعد قبل الاتصال.','Appointment details changed. Review them before calling.'],
    saturday_call_already_started:['بدأ الاتصال بالفعل.','The call has already started.'],
    saturday_call_not_due:['يبدأ اتصال التذكير الجمعة الساعة ٢ مساءً.','The reminder call starts Friday at 2 PM.'],
    retry_call_active:['بانتظار انتهاء المكالمة الجارية لهذا الموعد.','Waiting for the appointment’s current call to finish.'],
    connection_required:['أكمل إعداد اتصال مقسم ثم راجع الاتصال المجدول.','Complete the Maqsam connection setup, then review the scheduled call.'],
    audio_not_ready:['افتح التسجيلات وجهّز تسجيل الاتصال وراجعه.','Open recordings to prepare and review the call audio.'],
    audio_failed:['تعذر تجهيز التسجيل. افتح التسجيلات وأعد التجهيز.','Recording preparation failed. Open recordings and prepare it again.'],
    reconcile_required:['تحقق من نتيجة الاتصال غير المحسومة في مقسم قبل المتابعة.','Check the unresolved call in Maqsam before continuing.'],
    pilot_number_required:['وضع الاختبار يسمح بأرقام الموظفين المعتمدة فقط.','Pilot mode allows approved staff numbers only.'],
    title: ['تذكير واتساب يوم الموعد', 'Appointment-day WhatsApp reminders'],
    timing: ['طلبات التأكيد: فور انتهاء الاتصال بلا رد · تذكير المؤكد: ١٢ ظهراً–قبل ٥ مساءً بتوقيت السعودية', 'Confirmation requests: immediately after unanswered calls · Confirmed reminders: noon–before 5 PM Riyadh'],
    saturdayReminder: ['تذكير السبت الإضافي', 'Extra Saturday reminder'],
    waitingAnswer: ['بانتظار رد المريض', 'Awaiting patient response'],
    waitingLoad: ['تحميل قالب متابعة عدم الرد', 'Load awaiting-response template'],
    waitingEnabled: ['إرسال واتساب للمواعيد بلا رد وتحتاج متابعة', 'Send WhatsApp for unanswered appointments needing follow-up'],
    waitingHint: ['طلب تأكيد للمواعيد القادمة: يُرسل مرة واحدة فور انتهاء آخر محاولة اتصال بلا رد، في نفس يوم الاتصال، بعد انتهاء المحاولات المقررة. التأكيد أو طلب الإلغاء أو التأجيل أو إتمام المتابعة يمنع الإرسال. لا ينتظر يوم الموعد أو الساعة ١٢. مفتاح إرسال واتساب التلقائي يتحكم أيضاً بهذه الرسائل.', 'Confirmation requests for upcoming appointments send once, immediately after the final unanswered attempt on the same day as the call. Pending retries must finish first. Confirmation, cancellation, rescheduling or completed follow-up prevents sending. These requests do not wait for appointment day or noon. The automatic WhatsApp switch also controls them.'],
    waitingQueued: ['طلب تأكيد في قائمة الإرسال الآن', 'Confirmation request queued now'],
    waitingExpired: ['انتهى يوم الاتصال', 'Call day ended'],
    messageKind: ['نوع الرسالة', 'Message type'],
    confirmedReminder: ['تذكير الموعد المؤكد', 'Confirmed appointment reminder'],
    sendingRules: ['شروط الإرسال', 'Sending rules'], details: ['التفاصيل والإجراءات', 'Details & actions'],
    hint: ['للمواعيد المؤهلة المؤكدة قبل يوم الموعد: يبدأ الإرسال ١٢ ظهراً بتوقيت السعودية، وتُرسل تذكيرات مواعيد السبت يوم الجمعة. بعد ٥ مساءً الجمعة، تُجمع جميع تأكيدات مواعيد السبت، بما فيها المواعيد المعتمدة للإرسال من تبويب واتساب للمواعيد المؤكدة، لإرسال تذكير واحد إضافي بنفس القالب يوم السبت ١٢ ظهراً. رفع الكشف وحده لا يجدول الرسائل. تُستأنف الرسائل المتأخرة قبل ٥ مساءً من يوم الإرسال. الإلغاء أو تغيير الموعد يمنع التذكير غير المرسل.', 'Eligible appointments confirmed before appointment day receive reminders from noon Riyadh; Saturday appointments receive their initial reminder on Friday. After 5 PM Friday, all prior-day confirmations, including appointments approved for sending in Confirmed WhatsApp, are collected for one extra message using the same template on Saturday at noon. Uploading alone does not schedule messages. Late messages catch up before 5 PM on their sending day. Cancellation or rescheduling suppresses unsent reminders.'],
    settings: ['إعداد كرزون · للمشرف', 'Karzoun setup · supervisor'],
    account: ['رابط حساب كرزون', 'Karzoun account URL'], token: ['رمز التطبيق API', 'App token / API key'],
    tokenHint: ['اتركه فارغاً للاحتفاظ بالرمز المحفوظ.', 'Leave blank to keep the saved token.'],
    integration: ['معرّف رقم واتساب المرسل', 'Sending WhatsApp integration ID'],
    integrationHint: ['من إعدادات اتصال واتساب في كرزون. معرّف القالب قيمة منفصلة.', 'Use the ID of your WhatsApp connection in Karzoun. The template ID is a separate value.'],
    save: ['حفظ الاتصال', 'Save connection'], checkConnection: ['اختبار الاتصال', 'Test connection'],
    tokenReady: ['الرمز محفوظ', 'Token saved'], tokenMissing: ['أدخل رمز التطبيق', 'Enter the app token'],
    name: ['اسم القالب المعتمد', 'Approved template name'], load: ['تحميل القوالب المعتمدة', 'Load approved templates'],
    language: ['لغة الموعد', 'Appointment language'], chooseTemplate: ['القالب ولغته المعتمدة', 'Template and approved locale'],
    choose: ['اختر…', 'Choose…'], mappings: ['بيانات متغيرات القالب', 'Template variable values'],
    mapHint: ['اختر البيان الذي يحل محل كل متغير في القالب، ثم احفظه وجرّبه على رقم الموظف. بعد تعديل النص في كرزون، حمّل القوالب واحفظ القالب مجدداً لتحديث معاينات الرسائل المجدولة.', 'Choose the appointment field for each template variable, then save and test on a staff number. After editing text in Karzoun, load templates and save the template again to update scheduled-message previews.'],
    saveTemplate: ['حفظ القالب والمتغيرات', 'Save template and mappings'], advanced: ['إعدادات متقدمة لمتغيرات القالب', 'Advanced template parameters'],
    custom: ['استخدام صيغة JSON مخصصة حسب متطلبات كرزون', 'Use a custom JSON format for Karzoun compatibility'],
    recipeHint: ['استخدم كائن JSON بمفاتيح كرزون مثل {"BODY_{{1}}":"{{patient_name}}"}. القيم المتاحة: {{first_name}} و{{patient_name}} و{{weekday}} و{{weekday_time}} و{{doctor}} و{{date}} و{{time}} و{{clinic}}. عند تفعيل هذا الخيار تُستخدم قيم JSON بدلاً من القوائم أعلاه.', 'Use a JSON object with Karzoun keys, e.g. {"BODY_{{1}}":"{{patient_name}}"}. Available values: {{first_name}}, {{patient_name}}, {{weekday}}, {{weekday_time}}, {{doctor}}, {{date}}, {{time}}, {{clinic}}. When checked, JSON values replace the dropdown mappings above.'],
    test: ['معاينة واختبار على رقم الموظف', 'Preview and staff-number test'],
    testHint: ['المعاينة لا ترسل رسالة. زر الاختبار يرسل واتساب فعلياً الآن إلى الرقم المدخل. لا يبدأ مكالمة.', 'Preview sends nothing. The test button sends a real WhatsApp message now to the entered number. It does not place a call.'],
    patient_name: ['اسم المريض', 'Patient name'], first_name: ['الاسم الأول', 'First name'], doctor: ['الطبيب', 'Doctor'],
    date: ['تاريخ الموعد', 'Appointment date'], weekday: ['يوم الأسبوع', 'Weekday'], weekday_time: ['يوم الأسبوع ووقت الموعد', 'Weekday and appointment time'], time: ['وقت بدء الموعد', 'Appointment start time'], clinic: ['اسم العيادة', 'Clinic name'],
    phone: ['رقم الموظف للاختبار، مع رمز الدولة', 'Staff test number, with country code'],
    preview: ['معاينة فقط', 'Preview only'], sendTest: ['إرسال اختبار واتساب الآن', 'Send WhatsApp test now'],
    enabled: ['تفعيل إرسال واتساب التلقائي', 'Enable automatic WhatsApp sending'],
    enabledHint: ['يكفي اختبار إرسال ناجح لكل إعداد اتصال وقالب. يبقى الاختبار محفوظاً بعد إعادة التشغيل وتنظيف السجل وحفظ الإعدادات نفسها. يلزم اختبار جديد عند تغيير الاتصال أو نص القالب أو بيانات متغيراته.', 'One successful staff test verifies each connection and template configuration. Verification survives restarts, history cleanup and saving unchanged settings. Connection, template content or variable-mapping changes require a new test.'],
    on: ['التذكير التلقائي مفعّل', 'Automatic reminders enabled'], off: ['التذكير التلقائي متوقف؛ التأكيدات محفوظة', 'Automatic reminders off; confirmations are saved'],
    saved: ['تم الحفظ. لا يتم إرسال رسالة عند الحفظ.', 'Saved. Saving sends no message.'], connected: ['نجح اختبار الاتصال بكرزون.', 'Karzoun connection test passed.'],
    templateSaved: ['حُفظ القالب. عاين الرسالة واختبرها على رقم الموظف.', 'Template saved. Preview it and test on a staff number.'],
    templateVerified: ['حُفظ القالب. اختبار الإرسال السابق ما زال صالحاً.', 'Template saved. The previous successful test is still valid.'],
    noTemplates: ['لم يتم العثور على قالب معتمد بهذا الاسم.', 'No approved templates found with that name.'],
    pilotReady: ['اختبار الإرسال ناجح', 'Staff send test passed'], pilotNeeded: ['يلزم اختبار إرسال', 'Staff send test required'],
    empty: ['لا توجد تذكيرات محفوظة بعد. ستظهر بعد تأكيد موعد في المكالمة.', 'No saved reminders yet. They appear after an appointment is confirmed on a call.'],
    scheduled: ['مجدول', 'Scheduled'], submitting: ['جارٍ الإرسال', 'Submitting'], accepted: ['استلمته كرزون', 'Accepted by Karzoun'],
    waiting_confirmation: ['بانتظار تأكيد المكالمة بالضغط على 1', 'Waiting for call confirmation with key 1'],
    sending: ['جارٍ الإرسال لدى كرزون', 'Sending through Karzoun'], sent: ['تم الإرسال', 'Sent'], delivered: ['تم التسليم', 'Delivered'], seen: ['تمت القراءة', 'Read'],
    failed: ['فشل التسليم', 'Delivery failed'], uncertain: ['إرسال غير محسوم · تحقق من كرزون', 'Uncertain submission · check Karzoun'],
    blocked: ['تحتاج مراجعة الإعدادات', 'Settings need review'], cancelled: ['ملغى', 'Cancelled'], expired: ['انتهت مهلة الإرسال · ٥ مساءً', 'Sending window ended · 5 PM'],
    cancellation_note_required: ['أدخل سبب إلغاء التذكير.', 'Enter the cancellation reason.'],
    staffTest: ['اختبار موظف', 'Staff test'], due: ['موعد إرسال التذكير', 'Reminder due'],
    appointmentExpired: ['تاريخ الموعد مضى', 'Appointment date has passed'], queuedNow: ['في قائمة الإرسال الآن', 'Queued to send now'],
    checkStatus: ['تحديث حالة التسليم', 'Refresh delivery status'], cancel: ['إلغاء هذا التذكير', 'Cancel this reminder'],
    retry: ['إعادة المحاولة بعد المراجعة', 'Retry after review'], note: ['ما الذي تحققت منه في كرزون؟', 'What did you check in Karzoun?'],
    checked: ['تحققت من كرزون ولم يتم إنشاء أي رسالة لهذه المحاولة.', 'I checked Karzoun and no message was created for this attempt.'],
    previous: ['السابق', 'Previous'], next: ['التالي', 'Next'],
    waiting: ['جارٍ العمل…', 'Working…'], network: ['تعذر الاتصال بالتطبيق. راجع حالة الاختبار قبل إعادة الإرسال.', 'Could not reach the app. Check the test status before sending again.'],
    existing: ['مواعيد مؤكدة محفوظة قبل إضافة واتساب', 'Confirmed appointments saved before WhatsApp setup'],
    loadExisting: ['عرض المواعيد المؤكدة غير المجدولة', 'Show confirmed appointments without reminders'],
    enrollExisting: ['جدولة التذكير للمواعيد المختارة', 'Schedule reminders for selected appointments'],
    noExisting: ['لا توجد مواعيد مؤكدة قابلة للجدولة.', 'No confirmed appointments available to schedule.'],
    messageTime: ['وقت الموعد في رسالة واتساب', 'Appointment time in WhatsApp'],
    sendNow: ['إرسال الآن', 'Send now'],
    sendNowHint: ['يرسل الرسالة المحفوظة الآن إلى ', 'Sends the saved message now to '],
    saveTimeFirst: ['احفظ تعديل الوقت أو تجاهله قبل الإرسال.', 'Save or discard the time change before sending.']
  };
  const $ = id => document.getElementById(id);
  const lang = () => document.documentElement.lang === 'ar' ? 'ar' : 'en';
  const t = key => (dictionary[key] || [key, key])[lang() === 'ar' ? 0 : 1];
  const node = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const dateLabel = timestamp => new Date(timestamp * 1000).toLocaleString(lang() === 'ar' ? 'ar-SA-u-ca-gregory' : 'en-GB', {timeZone: 'Asia/Riyadh'});
  let csrf = '', data = null, templates = [], busy = false, offset = 0, listKey = '', testRequest = null, mappingTemplateKey = '';
  const pageSize = 10;
  let fridayOffset = 0, fridayKey = '', refreshVersion = 0, activePanel = 'messages', messageSearch = '', fridaySearch = '';
  let fridayDateFrom = '', fridayDateTo = '';
  let messageReport = 'latest', reportFor = '';
  let refreshInFlight = 0;
  const messageTimeDrafts = new Set();
  window.whatsappReminderLabel = reminder => t(reminder.purpose === 'waiting_answer' && reminder.state === 'scheduled' ? 'waitingQueued' : reminder.purpose === 'waiting_answer' && reminder.state === 'expired' ? 'waitingExpired' : reminder.dispatch_mode === 'immediate' && reminder.state === 'expired' ? 'appointmentExpired' : reminder.dispatch_mode === 'immediate' && reminder.state === 'scheduled' ? 'queuedNow' : reminder.state === 'accepted' ? (reminder.delivery_status || 'accepted') : reminder.state);

  async function api(path, body) {
    const options = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify(body)};
    let response;
    try { response = await fetch(path, options); } catch { throw new Error(t('network')); }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || t('network'));
    return result;
  }
  function notice(text, bad = false) { $('wa-notice').textContent = text; $('wa-notice').className = 'notice' + (bad ? ' bad' : ''); }
  async function action(task) {
    if (busy) return;
    busy = true;
    $('wa-panel').querySelectorAll('button').forEach(b => b.disabled = true);
    try { await task(); await refresh(); } catch (e) { notice(e.message, true); }
    finally { busy = false; $('wa-panel').querySelectorAll('button').forEach(b => b.disabled = false); renderState(); }
  }
  function translate() {
    $('wa-panel').querySelectorAll('[data-wa]').forEach(n => n.textContent = t(n.dataset.wa));
    listKey = ''; fridayKey = ''; renderState(); renderList(); renderSaturdayCalls(); showMappings();
  }
  function showPanel(name) {
    activePanel = name;
    for(const key of ['messages','friday','manual','setup']) {
      if($('wa-'+key+'-panel')) $('wa-'+key+'-panel').hidden = key !== name;
      $('wa-tab-'+key).setAttribute('aria-pressed', String(key === name));
    }
    if(name === 'setup') $('wa-settings').open = true;
  }
  function setup() {
    const panel = node('section', undefined, 'work-section'); panel.id = 'wa-panel';
    panel.innerHTML = `
      <h2 data-wa="scheduler"></h2>
      <div class="scheduler-switch" role="group" aria-label="WhatsApp / Friday">
        <button id="wa-tab-messages" type="button" class="secondary" aria-controls="wa-messages-panel" data-wa="messages"></button>
        <button id="wa-tab-friday" type="button" class="secondary" aria-controls="wa-friday-panel" data-wa="friday"></button>
        <button id="wa-tab-manual" type="button" class="secondary" aria-controls="wa-manual-panel" data-wa="manual"></button>
        <button id="wa-tab-setup" type="button" class="quiet" aria-controls="wa-setup-panel" data-wa="setupTab" data-admin-only></button>
      </div>
      <div id="wa-notice" class="notice hidden" role="status"></div>
      <section id="wa-setup-panel" hidden>
      <details id="wa-settings" class="settings" data-admin-only><summary data-wa="settings"></summary>
        <form id="wa-connection"><div class="form-grid">
          <label><span data-wa="account"></span><input id="wa-endpoint" dir="ltr" required placeholder="https://clinic.karzoun.chat"></label>
          <label><span data-wa="integration"></span><input id="wa-integration" dir="ltr" maxlength="200" required><small data-wa="integrationHint"></small></label>
          <label><span data-wa="token"></span><input id="wa-token" type="password" dir="ltr" autocomplete="new-password" maxlength="12000"><small data-wa="tokenHint"></small></label>
          <p id="wa-token-state" class="small"></p>
        </div><div class="action-row"><button class="secondary" type="submit" data-wa="save"></button><button id="wa-check-connection" class="quiet" type="button" data-wa="checkConnection"></button></div></form>
        <form id="wa-search" class="action-row"><label><span data-wa="name"></span><input id="wa-name" dir="ltr" maxlength="200"></label><button class="secondary" type="submit" data-wa="load"></button></form>
        <form id="wa-template"><div class="form-grid">
          <label><span data-wa="language"></span><select id="wa-template-language"><option value="ar">العربية · Arabic</option><option value="en">English</option></select></label>
          <label><span data-wa="chooseTemplate"></span><select id="wa-template-choice"></select></label>
        </div><h3 data-wa="mappings"></h3><p class="small" data-wa="mapHint"></p><p id="wa-template-text" class="wa-preview"></p><div id="wa-mappings" class="form-grid"></div>
        <details><summary data-wa="advanced"></summary><label class="check"><input id="wa-custom" type="checkbox"><span data-wa="custom"></span></label><p class="small" data-wa="recipeHint"></p><textarea id="wa-recipe" dir="ltr" rows="6" maxlength="20000">{}</textarea></details>
        <div class="action-row"><button id="wa-save-template" class="secondary" type="submit" data-wa="saveTemplate"></button></div></form>
        <div id="wa-saved-templates" class="small"></div>
        <h3 data-wa="waitingAnswer"></h3><p class="small" data-wa="waitingHint"></p>
        <p><bdi>appt_waiting_answer_maqsam · 1737105291277955</bdi></p>
        <button id="wa-waiting-load" type="button" class="secondary" data-wa="waitingLoad"></button>
        <p id="wa-waiting-status" class="small"></p>
        <label class="check"><input id="wa-waiting-enabled" type="checkbox"><span data-wa="waitingEnabled"></span></label>
        <h3 data-wa="test"></h3><p class="small" data-wa="testHint"></p>
        <form id="wa-test"><div class="form-grid">
          <label><span data-wa="messageKind"></span><select id="wa-test-kind"><option value="reminder" data-wa="confirmedReminder"></option><option value="waiting_answer" data-wa="waitingAnswer"></option></select></label>
          <label><span data-wa="phone"></span><input id="wa-test-phone" type="tel" dir="ltr" placeholder="+9665…" maxlength="16"></label>
          <label><span data-wa="language"></span><select id="wa-test-language"><option value="ar">العربية · Arabic</option><option value="en">English</option></select></label>
          <label><span data-wa="patient_name"></span><input id="wa-test-patient" maxlength="200" required value="اختبار الموظف"></label>
          <label><span data-wa="doctor"></span><input id="wa-test-doctor" maxlength="200" required value="طبيب الاختبار"></label>
          <label><span data-wa="date"></span><input id="wa-test-date" type="date" required></label>
          <label><span data-wa="time"></span><input id="wa-test-time" type="time" required value="17:00"></label>
        </div><div class="action-row"><button id="wa-preview-button" class="secondary" type="button" data-wa="preview"></button><button id="wa-send-test" class="primary" type="submit" data-wa="sendTest"></button></div></form>
        <div id="wa-preview" class="wa-preview hidden" role="status"></div>
        <label class="check"><input id="wa-enabled" type="checkbox"><span data-wa="enabled"></span></label><p class="small" data-wa="enabledHint"></p>
      </details>
      <details data-admin-only><summary data-wa="existing"></summary><div class="action-row"><button id="wa-load-existing" class="quiet" type="button" data-wa="loadExisting"></button></div><form id="wa-enroll"><div id="wa-existing"></div><button class="secondary" type="submit" data-wa="enrollExisting"></button></form></details>
      </section>
      <section id="wa-messages-panel">
        <div class="section-heading"><h3 data-wa="messages"></h3><p id="wa-state" class="pill" role="status"></p></div>
        <p class="reminder-timing" data-wa="timing"></p><details class="scheduler-rules"><summary data-wa="sendingRules"></summary><p class="small" data-wa="hint"></p><p class="small" data-wa="waitingHint"></p></details>
        <div class="list-toolbar"><div class="message-filters"><label class="list-status"><span data-wa="report"></span><select id="wa-message-report"></select></label><form id="wa-message-search-form" class="list-search"><label for="wa-message-search" data-wa="search"></label><div><input id="wa-message-search" type="search" autocomplete="off"><button type="submit" class="secondary" data-wa="find"></button><button id="wa-message-clear" type="button" class="quiet" data-wa="clear"></button></div></form></div>
        <div class="pagination"><button id="wa-previous" class="quiet" type="button" data-wa="previous"></button><span id="wa-count" class="small" role="status"></span><button id="wa-next" class="quiet" type="button" data-wa="next"></button></div></div>
        <div id="wa-list" class="result-list compact-list"></div>
      </section>`;
    const saturday=node('section');saturday.id='wa-friday-panel';saturday.hidden=true;
    saturday.innerHTML=`<div class="section-heading"><h3 data-wa="saturdayTitle"></h3><p id="wa-saturday-state" class="pill"></p></div>
      <p class="reminder-timing" data-wa="fridayTiming"></p>
      <details class="scheduler-rules"><summary data-wa="sendingRules"></summary><label class="check" data-admin-only><input id="wa-saturday-enabled" type="checkbox"><span data-wa="saturdayEnabled"></span></label><p class="small" data-wa="saturdayHint"></p></details>
      <div class="list-toolbar"><form id="wa-friday-search-form" class="list-search">
        <div class="friday-date-range"><label for="wa-friday-date-from"><span data-wa="callDateFrom"></span><input id="wa-friday-date-from" type="date" aria-describedby="wa-friday-date-hint"></label><label for="wa-friday-date-to"><span data-wa="callDateTo"></span><input id="wa-friday-date-to" type="date" aria-describedby="wa-friday-date-hint"></label></div>
        <p id="wa-friday-date-hint" class="small" data-wa="callDateHint"></p>
        <label for="wa-friday-search" data-wa="search"></label><div><input id="wa-friday-search" type="search" autocomplete="off"><button type="submit" class="secondary" data-wa="applyFilters"></button><button id="wa-friday-clear" type="button" class="quiet" data-wa="clearFilters"></button></div></form>
      <div class="list-navigation"><label class="list-status"><span data-wa="callStatus"></span><select id="wa-friday-filter"></select></label><div class="pagination"><button id="wa-friday-previous" type="button" class="quiet" data-wa="previous"></button><span id="wa-friday-count" class="small" role="status"></span><button id="wa-friday-next" type="button" class="quiet" data-wa="next"></button></div></div></div>
      <div class="action-row"><a id="wa-friday-export" class="secondary" href="/api/saturday-calls/export" data-wa="fridayExport"></a><a class="quiet" href="#confirmed-whatsapp" data-wa="openConfirmed"></a></div>
      <p class="small" data-wa="fridayExportHint"></p>
      <div id="wa-saturday-list" class="result-list compact-list"></div>`;
    panel.append(saturday);
    if($('whatsapp-view'))$('whatsapp-view').append(panel);else $('results').after(panel);
    if($('wa-manual-panel')) $('whatsapp-view').append($('wa-manual-panel'));
    for(const name of ['messages','friday','manual','setup'])$('wa-tab-'+name).addEventListener('click',()=>showPanel(name));
    showPanel(typeof location!=='undefined'&&location.hash==='#wa-settings'?'setup':'messages');
    $('wa-message-report').addEventListener('change',()=>{
      if(busy||messageTimeDrafts.size)return;
      action(async()=>{messageReport=$('wa-message-report').value;reportFor='';offset=0;listKey='';});
    });
    for(const name of ['message','friday']){
      const search=clear=>action(async()=>{
        if(clear)$('wa-'+name+'-search').value='';
        if(name==='message'){messageSearch=$('wa-message-search').value.trim();offset=0;}
        else {
          const from=clear?'':$('wa-friday-date-from').value, to=clear?'':$('wa-friday-date-to').value;
          if(from&&to&&from>to)throw new Error(t('invalidDateRange'));
          if(clear){$('wa-friday-date-from').value='';$('wa-friday-date-to').value='';$('wa-friday-filter').value='all';}
          fridaySearch=$('wa-friday-search').value.trim();fridayDateFrom=from;fridayDateTo=to;fridayOffset=0;
          notice('');
        }
      });
      $('wa-'+name+'-search-form').addEventListener('submit',event=>{event.preventDefault();search(false);});
      $('wa-'+name+'-clear').addEventListener('click',()=>search(true));
    }
    $('wa-friday-filter').addEventListener('change',()=>action(async()=>{fridayOffset=0;}));
    $('wa-friday-previous').addEventListener('click',()=>action(async()=>{fridayOffset=Math.max(0,fridayOffset-pageSize);}));
    $('wa-friday-next').addEventListener('click',()=>action(async()=>{fridayOffset+=pageSize;}));
    $('wa-test-date').value = new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Riyadh'});
    $('wa-connection').addEventListener('submit', event => { event.preventDefault(); action(async () => {
      await api('/api/whatsapp/settings', {endpoint: $('wa-endpoint').value, integration_id: $('wa-integration').value, token: $('wa-token').value});
      $('wa-token').value = ''; templates = []; fillChoices(); notice(t('saved'));
    }); });
    $('wa-check-connection').addEventListener('click', () => action(async () => { await api('/api/whatsapp/connection-test', {}); notice(t('connected')); }));
    $('wa-search').addEventListener('submit', event => { event.preventDefault(); action(async () => {
      templates = (await api('/api/whatsapp/templates?name=' + encodeURIComponent($('wa-name').value))).templates;
      fillChoices(); if (!templates.length) notice(t('noTemplates'), true);
    }); });
    $('wa-template-choice').addEventListener('change', showMappings);
    $('wa-custom').addEventListener('change', () => {
      $('wa-mappings').querySelectorAll('select').forEach(select => select.disabled = $('wa-custom').checked);
    });
    $('wa-template-language').addEventListener('change', fillChoices);
    $('wa-template').addEventListener('submit', event => { event.preventDefault(); action(async () => {
      const template = selectedTemplate(); if (!template) throw new Error(t('chooseTemplate'));
      const mappings = Object.fromEntries([...$('wa-mappings').querySelectorAll('select')].map(s => [s.dataset.slot, s.value]));
      const saved = await api('/api/whatsapp/template', {language: $('wa-template-language').value, template_id: template.template_id || template._id,
        mappings, custom_recipe: $('wa-custom').checked, recipe: $('wa-custom').checked ? JSON.parse($('wa-recipe').value) : undefined});
      notice(t(saved.settings?.pilot_ready?.[$('wa-template-language').value] ? 'templateVerified' : 'templateSaved'));
    }); });
    $('wa-preview-button').addEventListener('click', () => action(async () => {
      if (!$('wa-test').reportValidity()) return;
      const preview = await api('/api/whatsapp/preview', {appointment: testDetails(), message_kind: $('wa-test-kind').value});
      const box = $('wa-preview'); box.classList.remove('hidden'); box.replaceChildren(node('strong', preview.template + ' · ' + preview.locale), node('p', preview.text));
      if(preview.buttons?.length)box.append(node('p',preview.buttons.join(' · ')));
      const details = node('details'); details.append(node('summary', t('advanced')), node('pre', JSON.stringify(preview.params, null, 2))); box.append(details);
    }));
    $('wa-test').addEventListener('submit', event => { event.preventDefault(); action(async () => {
      testRequest ||= crypto.randomUUID();
      const result = await api('/api/whatsapp/test', {request_id: testRequest, phone: $('wa-test-phone').value.trim(), appointment: testDetails(), message_kind: $('wa-test-kind').value});
      testRequest = null; notice(t('staffTest') + ': ' + window.whatsappReminderLabel(result.reminder), ['uncertain', 'blocked', 'failed'].includes(result.reminder.state));
    }); });
    $('wa-enabled').addEventListener('change', () => action(async () => {
      await api('/api/whatsapp/enabled', {enabled: $('wa-enabled').checked});
      notice(t($('wa-enabled').checked ? 'on' : 'off'));
    }));
    $('wa-test-kind').addEventListener('change',()=>{testRequest=null;$('wa-preview').classList.add('hidden');});
    $('wa-waiting-load').addEventListener('click',()=>action(async()=>{
      await api('/api/whatsapp/waiting-answer/template',{});
      $('wa-test-kind').value='waiting_answer';testRequest=null;notice(t('templateSaved'));
    }));
    $('wa-waiting-enabled').addEventListener('change',()=>action(async()=>{
      await api('/api/whatsapp/waiting-answer/enabled',{enabled:$('wa-waiting-enabled').checked});
    }));
    $('wa-saturday-enabled').addEventListener('change',()=>action(async()=>{
      const result=await api('/api/saturday-calls/settings',{enabled:$('wa-saturday-enabled').checked});
      notice(t(result.saturday_calls.enabled?'saturdayOn':'saturdayOff'));
    }));
    $('wa-previous').addEventListener('click', () => action(async () => { offset = Math.max(0, offset - pageSize); }));
    $('wa-next').addEventListener('click', () => action(async () => { offset += pageSize; }));
    $('wa-load-existing').addEventListener('click', () => action(async () => {
      const candidates = (await api('/api/whatsapp/enrollment')).appointments;
      $('wa-existing').replaceChildren(...candidates.map(candidate => {
        const label = node('label', undefined, 'check'), checkbox = node('input'); checkbox.type = 'checkbox'; checkbox.value = candidate.call_id;
        label.append(checkbox, node('span', [candidate.appointment.patient_name, candidate.appointment.date, candidate.appointment.time, candidate.appointment.phone].join(' · '))); return label;
      }));
      if (!candidates.length) $('wa-existing').append(node('p', t('noExisting'), 'small'));
    }));
    $('wa-enroll').addEventListener('submit', event => { event.preventDefault(); action(async () => {
      const call_ids = [...$('wa-existing').querySelectorAll('input')].filter(n => n.checked).map(n => n.value);
      await api('/api/whatsapp/enrollment', {call_ids}); $('wa-existing').replaceChildren(); notice(t('saved'));
    }); });
    new MutationObserver(translate).observe(document.documentElement, {attributes: true, attributeFilter: ['lang']});
    translate();
  }
  function testDetails() { return {patient_name: $('wa-test-patient').value, doctor: $('wa-test-doctor').value, date: $('wa-test-date').value, time: $('wa-test-time').value, language: $('wa-test-language').value}; }
  function selectedTemplate() { return templates.find(t => (t.template_id || t._id) === $('wa-template-choice').value); }
  function fillChoices() {
    const previous = $('wa-template-choice').value;
    const language = $('wa-template-language').value, saved = data?.settings.templates?.[language];
    const options = templates.filter(t => t.language.split(/[_-]/)[0] === language ||
      (saved && (t.template_id || t._id) === saved.template_id && t.language === saved.language));
    $('wa-template-choice').replaceChildren(...options.map(item => { const option = node('option', item.name + ' · ' + item.language); option.value = item.template_id || item._id; return option; }));
    if (options.some(t => (t.template_id || t._id) === previous)) $('wa-template-choice').value = previous;
    showMappings();
  }
  function showMappings() {
    if (!$('wa-mappings')) return;
    const previous = Object.fromEntries([...$('wa-mappings').querySelectorAll('select')].map(s => [s.dataset.slot, s.value]));
    const template = selectedTemplate(); $('wa-mappings').replaceChildren(); $('wa-template-text').textContent = '';
    $('wa-save-template').disabled = busy || !template;
    if (!template) { mappingTemplateKey = ''; return; }
    const keyForTemplate = $('wa-template-language').value + ':' + template.template_id;
    const sameTemplate = mappingTemplateKey === keyForTemplate;
    const stored = data?.settings.templates?.[$('wa-template-language').value];
    const saved = stored?.template_id === template.template_id ? stored : null;
    if (!sameTemplate) {
      $('wa-custom').checked = saved?.custom_recipe === true || template.advanced_required;
      $('wa-recipe').value = JSON.stringify(saved?.recipe || {}, null, 2);
    }
    mappingTemplateKey = keyForTemplate;
    $('wa-template-text').textContent = template.components.map(c => c.text || '').filter(Boolean).join('\n');
    for (const slot of template.slots) {
      const label = node('label'), key = slot.component + ':' + slot.key, select = node('select'); select.dataset.slot = key;
      select.append(...['', 'first_name', 'patient_name', 'clinic', 'doctor', 'weekday', 'weekday_time', 'date', 'time'].map(value => { const option = node('option', value ? t(value) : t('choose')); option.value = value; return option; }));
      select.value = (sameTemplate ? previous[key] : null) || saved?.mappings?.[key] || '';
      select.disabled = $('wa-custom').checked;
      label.append(node('span', slot.component + ' {{' + slot.key + '}}'), select); $('wa-mappings').append(label);
    }
    if (template.advanced_required) $('wa-custom').closest('details').open = true;
  }
  function renderState() {
    if (!data) return;
    $('wa-list').querySelectorAll('button').forEach(button => {
      if (button.dataset.sendNow) button.disabled = busy || messageTimeDrafts.size > 0;
    });
    const config = data.settings;
    $('wa-state').textContent = t(config.enabled ? 'on' : 'off');
    $('wa-enabled').checked = Boolean(config.enabled);
    $('wa-enabled').disabled = busy || (!config.enabled && (!Object.keys(config.templates || {}).length || !Object.values(config.pilot_ready).every(Boolean)));
    $('wa-token-state').textContent = t(config.token_ready ? 'tokenReady' : 'tokenMissing');
    $('wa-saved-templates').replaceChildren(...Object.entries(config.templates || {}).map(([language, item]) => node('p', language + ': ' + item.name + ' · ' + item.language + ' · ' + t(config.pilot_ready[language] ? 'pilotReady' : 'pilotNeeded'))));
    const waiting=config.waiting_answer||{};
    $('wa-waiting-enabled').checked=Boolean(waiting.enabled);
    $('wa-waiting-enabled').disabled=busy||(!waiting.enabled&&!waiting.pilot_ready);
    $('wa-waiting-load').disabled=busy||!config.token_ready;
    $('wa-waiting-status').textContent=waiting.template ? waiting.template.name+' · '+t(waiting.pilot_ready?'pilotReady':'pilotNeeded')+(waiting.start_date?' · '+waiting.start_date:'') : t('waitingLoad');
    $('wa-previous').disabled = busy || messageTimeDrafts.size > 0 || offset === 0;
    $('wa-next').disabled = busy || messageTimeDrafts.size > 0 || offset + data.reminders.length >= data.total;
    $('wa-message-search-form').querySelectorAll('button').forEach(button=>button.disabled=busy||messageTimeDrafts.size>0);
    $('wa-message-search').disabled=busy||messageTimeDrafts.size>0;
    const reportSelect=$('wa-message-report'),reports=data.reports||[];
    reportSelect.disabled=busy||messageTimeDrafts.size>0;
    const reportSignature=JSON.stringify([reports,lang()]);
    if(reportSelect.dataset.options!==reportSignature){
      const options=reports.map(report=>{const option=node('option',[report.filename,report.target].filter(Boolean).join(' · ')+' ('+report.message_count+')');option.value=report.id;return option;});
      for(const [value,key] of [['unassigned','noReport'],['all','allMessages']]){const option=node('option',t(key));option.value=value;options.push(option);}
      reportSelect.replaceChildren(...options);reportSelect.dataset.options=reportSignature;
    }
    reportSelect.value=messageReport;
    $('wa-save-template').disabled = busy || !selectedTemplate();
    const saturday=data.saturday_calls||{enabled:false};
    $('wa-saturday-enabled').checked=Boolean(saturday.enabled);$('wa-saturday-enabled').disabled=busy;
    $('wa-saturday-state').textContent=t(saturday.enabled?'saturdayOn':'saturdayOff');
    const plans=saturday.plans||[], total=saturday.total??plans.length;
    $('wa-friday-previous').disabled=busy||fridayOffset===0;
    $('wa-friday-next').disabled=busy||fridayOffset+plans.length>=total;
    $('wa-friday-filter').disabled=busy;
    $('wa-friday-count').textContent=(plans.length?fridayOffset+1:0)+'–'+(fridayOffset+plans.length)+' / '+total;
    const counts=saturday.counts||{all:total},filter=$('wa-friday-filter'),selected=filter.value||'all';
    $('wa-friday-export').href='/api/saturday-calls/export?search='+encodeURIComponent(fridaySearch)+'&group='+encodeURIComponent(selected)+
      (fridayDateFrom?'&date_from='+encodeURIComponent(fridayDateFrom):'')+(fridayDateTo?'&date_to='+encodeURIComponent(fridayDateTo):'');
    const signature=JSON.stringify([counts,lang()]);
    if(filter.dataset.options!==signature){
      filter.replaceChildren(...['all','upcoming','attention','finished'].map(key=>{const option=node('option',t(key)+' · '+(counts[key]||0));option.value=key;return option;}));
      filter.value=selected;filter.dataset.options=signature;
    }
  }
  function renderSaturdayCalls(){
    if(!data||document.activeElement?.closest('#wa-saturday-list'))return;
    const plans=data.saturday_calls?.plans||[];
    const key=JSON.stringify([plans,lang()]);if(key===fridayKey)return;fridayKey=key;
    const open=new Set([...$('wa-saturday-list').querySelectorAll('details[open][data-reminder]')].map(n=>n.dataset.reminder));
    $('wa-saturday-list').replaceChildren(...plans.map(plan=>{
      const row=node('details',undefined,'scheduler-row');row.dataset.reminder=plan.id;row.open=open.has(plan.id);
      const summary=node('summary'),head=node('div',undefined,'result-heading'),identity=node('div');
      const outcome=plan.state==='complete'?({'CONFIRMED':'confirmed','RESCHEDULE_REQUESTED':'rescheduleRequested','CANCELLATION_REQUESTED':'cancelRequested'}[plan.patient_response]||(['terminated','rejected'].includes(plan.call_status)?'noResponse':'unknownResult')):'saturday_'+plan.state;
      const needsReview=!(plan.state==='complete'&&plan.followup_done)&&['saturday_paused','saturday_blocked','saturday_failed','saturday_uncertain','saturday_expired','cancelRequested','rescheduleRequested','noResponse','unknownResult'].includes(outcome);
      identity.append(node('strong',plan.appointment.patient_name),node('p',[plan.appointment.doctor,plan.appointment.date,plan.appointment.time].filter(Boolean).join(' · '),'small'));
      if(plan.followup_done)identity.append(node('p',t('followupDone'),'small'));
      head.append(identity,node('span',t(outcome),'pill'+(needsReview?' bad':'')));summary.append(head);row.append(summary);
      const body=node('div',undefined,'result-body');
      body.append(node('p',t('callDue')+': '+dateLabel(plan.due)+' · '+plan.appointment.phone,'small'));
      if(plan.error)body.append(node('p',t(plan.error),'notice warning'));
      const actions=node('div',undefined,'action-row'),recordings=node('button',t('saturdayRecordings'),'quiet');recordings.type='button';
      recordings.addEventListener('click',()=>{recordings.blur();window.selectBatch?.(plan.batch_id,'#audio');});actions.append(recordings);
      if(plan.can_cancel){const cancel=node('button',t('saturdayCancel'),'secondary');cancel.type='button';cancel.disabled=busy;
        cancel.addEventListener('click',()=>action(async()=>{await api('/api/saturday-calls/'+plan.id+'/cancel',{});cancel.blur();notice(t('saturday_call_cancelled'));}));actions.append(cancel);}
      body.append(actions);row.append(body);return row;
    }));
    if(!plans.length)$('wa-saturday-list').append(node('p',t(fridaySearch||fridayDateFrom||fridayDateTo||$('wa-friday-filter').value!=='all'?'noMatches':'saturdayEmpty'),'small'));
  }
  function renderList() {
    if (!data || messageTimeDrafts.size || document.activeElement?.closest('#wa-list')) return;
    const key = JSON.stringify([data.reminders, data.total, offset, messageReport, lang()]); if (key === listKey) return; listKey = key;
    const open = new Set([...$('wa-list').querySelectorAll('details[open][data-reminder]')].map(n => n.dataset.reminder));
    $('wa-count').textContent = (data.reminders.length ? offset + 1 : 0) + '–' + (offset + data.reminders.length) + ' / ' + data.total;
    $('wa-list').replaceChildren(...data.reminders.map(reminder => {
      const item = node('article', undefined, 'result-item'), head = node('div', undefined, 'result-heading');
      head.append(node('strong', reminder.appointment.patient_name), node('span', window.whatsappReminderLabel(reminder), 'pill')); item.append(head);
      if(reminder.purpose === 'saturday_reminder')item.append(node('p', t('saturdayReminder') + ' · ' + dateLabel(reminder.due), 'small'));
      if(reminder.purpose === 'waiting_answer')item.append(node('p', t('waitingAnswer') + ' · ' + dateLabel(reminder.due), 'small'));
      item.append(node('p', reminder.appointment.doctor + ' · ' + reminder.appointment.date + ' ' + reminder.appointment.time, 'small'));
      if (reminder.error || reminder.tracking_error) item.append(node('p', reminder.error || reminder.tracking_error, 'small'));
      const details = node('details', undefined, 'result-detail'); details.dataset.reminder=reminder.id; details.open=open.has(reminder.id); details.append(node('summary', t('details')));
      const actions = node('div', undefined, 'result-body'); details.append(actions); item.append(details);
      actions.append(node('p', [reminder.purpose === 'test' ? t('staffTest') : t('due'), dateLabel(reminder.due), reminder.appointment.phone].join(' · '), 'small'));
      if(reminder.staff_confirmation?.source&&window.staffConfirmationLabel)actions.append(node('p',window.staffConfirmationLabel(reminder.staff_confirmation),'small'));
      if(window.whatsappMessageTimeEditor && reminder.appointment.message_time)actions.append(node('p',t('messageTime')+': '+reminder.appointment.message_time,'small'));
      if(reminder.can_edit_message_time && window.whatsappMessageTimeEditor){
        actions.append(window.whatsappMessageTimeEditor({
          appointment:reminder.appointment,endpoint:'/api/whatsapp/'+reminder.id+'/message-time',request:api,
          onDirty:dirty=>{dirty?messageTimeDrafts.add(reminder.id):messageTimeDrafts.delete(reminder.id);renderState();},
          onSaved:async()=>{messageTimeDrafts.delete(reminder.id);listKey='';await refresh();}
        }));
      }
      if (reminder.can_send_now) {
        const button = node('button', t('sendNow'), 'primary');
        button.type = 'button'; button.dataset.sendNow = reminder.id;
        button.disabled = busy || messageTimeDrafts.size > 0;
        button.addEventListener('click', () => {
          if (messageTimeDrafts.size) { notice(t('saveTimeFirst'), true); return; }
          return action(async () => {
            const result = await api('/api/whatsapp/' + reminder.id + '/send-now', {
              reviewed: true, time: reminder.appointment.message_time || reminder.appointment.time
            });
            const current = result.reminder;
            notice(current.error || window.whatsappReminderLabel(current), ['blocked', 'uncertain', 'failed'].includes(current.state));
            button.blur(); listKey = '';
          });
        });
        actions.append(node('p', t('sendNowHint') + reminder.appointment.phone, 'small'), button);
      }
      if (reminder.message_id) { actions.append(node('bdi', 'Karzoun: ' + reminder.message_id)); const button = node('button', t('checkStatus'), 'quiet'); button.type = 'button'; button.addEventListener('click', () => action(async () => { await api('/api/whatsapp/' + reminder.id + '/check', {}); button.blur(); })); actions.append(button); }
      if (!reminder.message_id && ['scheduled', 'blocked'].includes(reminder.state)) {
        const form=node('form',undefined,'action-row'),note=node('input');note.required=true;note.maxLength=1000;note.placeholder=t('cancellation_note_required');note.setAttribute('aria-label',t('cancellation_note_required'));const button=node('button',t('cancel'),'quiet');button.type='submit';form.append(note,button);form.addEventListener('submit',event=>{event.preventDefault();action(async()=>{await api('/api/whatsapp/'+reminder.id+'/cancel',{note:note.value});document.activeElement?.blur();});});actions.append(form);
      }
      if (reminder.purpose !== 'test' && !reminder.message_id && !reminder.suppressed && ['uncertain', 'blocked'].includes(reminder.state)) {
        const form = node('form'), note = node('textarea'); note.required = true; note.maxLength = 1000; note.placeholder = t('note'); note.setAttribute('aria-label', t('note'));
        const check = node('input'); check.type = 'checkbox'; check.required = reminder.state === 'uncertain';
        form.append(note); if (reminder.state === 'uncertain') { const label = node('label', undefined, 'check'); label.append(check, node('span', t('checked'))); form.append(label); }
        const button = node('button', t('retry'), 'secondary'); button.type = 'submit'; form.append(button);
        form.addEventListener('submit', event => { event.preventDefault(); action(async () => { await api('/api/whatsapp/' + reminder.id + '/retry', {note: note.value, no_message_created: check.checked}); document.activeElement?.blur(); }); }); actions.append(form);
      }
      if(!actions.children.length)details.remove();
      return item;
    }));
    if (!data.reminders.length) $('wa-list').append(node('p', t(messageSearch?'noMatches':!['all','unassigned'].includes(messageReport)?'reportEmpty':'empty'), 'small'));
  }
  async function refresh(initial = false, {poll=false} = {}) {
    if(poll&&(refreshInFlight||busy||document.hidden||$('whatsapp-view').classList.contains('hidden')))return;
    refreshInFlight++;
    try {
      const version=++refreshVersion;
      const result = await api('/api/whatsapp?offset='+offset+'&limit='+pageSize+'&search='+encodeURIComponent(messageSearch)+
        '&friday_offset='+fridayOffset+'&friday_limit='+pageSize+'&friday_search='+encodeURIComponent(fridaySearch)+'&friday_group='+($('wa-friday-filter').value||'all')+
        (fridayDateFrom?'&friday_date_from='+encodeURIComponent(fridayDateFrom):'')+(fridayDateTo?'&friday_date_to='+encodeURIComponent(fridayDateTo):'')+
        '&report='+encodeURIComponent(messageReport)+(reportFor?'&report_for='+encodeURIComponent(reportFor):''));
      if(version!==refreshVersion)return;
      data=result;offset=data.offset??offset;fridayOffset=data.saturday_calls?.offset??fridayOffset;
      if(data.selected_report){messageReport=data.selected_report;reportFor='';}
      if (initial) { $('wa-endpoint').value = data.settings.endpoint || ''; $('wa-integration').value = data.settings.integration_id || ''; }
      renderState(); renderList(); renderSaturdayCalls();
    } finally {refreshInFlight--;}
  }
  async function init() {
    setup();
    try { const state=await api('/api/state');csrf=state.csrf;if(state.user)document.querySelectorAll('[data-admin-only]').forEach(n=>n.classList.toggle('hidden',state.user.role!=='admin'));await refresh(true); } catch (e) { notice(e.message, true); }
    setInterval(() => refresh(false,{poll:true}).catch(e => notice(e.message, true)), 4000);
  }
  window.showReminderPanel=showPanel;
  window.refreshWhatsappReminders=async(appointmentId='')=>{offset=0;reportFor=appointmentId;messageSearch='';$('wa-message-search').value='';listKey='';showPanel('messages');await refresh();};
  init();
})();
