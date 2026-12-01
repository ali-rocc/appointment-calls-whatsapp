'use strict';
const $ = id => document.getElementById(id);
let language = localStorage.getItem('appointment-ui-language') || 'ar';
let csrf = '', overview = null, batch = null, busy = false, lastRevision = '', audioKey = '', resultsKey = '';
let appointmentFilters, filterBatchId = '';
let history = {rows:[],total:0,offset:0,limit:50}, historyOffset = 0, historyRequest = 0, historySearch = '';
let retryPlansKey = '';
let activeView = 'appointments', uploadOpen = false;
let selectionFeedback = null;
let batchRequest = 0, historyAppointment = '', historyPatientName = '';
let refreshInFlight = 0, historyInFlight = 0;
let scheduleBatchId = null, scheduleDirty = false, staffTimeDirty = false;
const listPages = {appointments:{offset:0,key:''},audio:{offset:0,key:''},retries:{offset:0,key:''}};
const followupDrafts = new Map();
const staffConfirmationDrafts = new Set();
const words = {
  confirmationRequest:['طلب تأكيد الموعد عبر واتساب','WhatsApp confirmation request'],
  confirmationQueued:['طلب التأكيد عبر واتساب في قائمة الإرسال','WhatsApp confirmation queued'],
  confirmationSending:['جارٍ إرسال طلب التأكيد عبر واتساب','WhatsApp confirmation sending'],
  confirmationAccepted:['قُبل طلب واتساب · بانتظار الإرسال','WhatsApp accepted · awaiting send'],
  confirmationSent:['تم إرسال واتساب','WhatsApp sent'],
  confirmationDelivered:['تم تسليم واتساب','WhatsApp delivered'],
  confirmationRead:['تمت قراءة واتساب','WhatsApp read'],
  confirmationAwaitingReply:['بانتظار رد المريض','awaiting reply'],
  confirmationFailed:['تعذر إرسال واتساب','WhatsApp delivery failed'],
  confirmationBlocked:['طلب واتساب يحتاج مراجعة','WhatsApp request needs review'],
  confirmationUncertain:['إرسال واتساب غير متحقق منه','WhatsApp send unverified'],
  confirmationExpired:['انتهت مهلة طلب واتساب','WhatsApp request expired'],
  confirmationCancelled:['أُلغي طلب واتساب','WhatsApp request cancelled'],
  confirmationCreated:['وقت إنشاء الطلب','Request created'],
  viewConfirmationMessage:['عرض رسالة واتساب','View WhatsApp message'],
  uploadedReports:['الكشوف المرفوعة','Uploaded reports'],
  reportPickerHint:['الاتصالات الإضافية والتذكيرات محفوظة داخل تفاصيل كل موعد.','Callbacks and reminders are shown inside each appointment’s details.'],
  appointmentActivity:['الحالة والمتابعة','Status & activity'], latestResult:['آخر نتيجة اتصال','Latest call result'],
  notCalledYet:['لم يبدأ الاتصال بعد','Not called yet'], upcomingActions:['الإجراءات القادمة','Upcoming actions'],
  noUpcomingActions:['لا توجد اتصالات إضافية مجدولة.','No further calls scheduled.'],
  activityDetails:['التفاصيل وسجل الموعد','Appointment details & history'],
  followupAppointment:['فتح المتابعة لهذا الموعد','Open this appointment’s follow-up'],
  viewRecording:['عرض التسجيل','View recording'], reviewCallTask:['مراجعة الاتصال','Review call'],
  task_initial:['الاتصال الأول','Initial call'],task_automatic:['إعادة اتصال تلقائية','Automatic callback'],
  task_no_response:['إعادة اتصال بواسطة الموظف','Staff callback'],task_admin:['اتصال إضافي بموافقة المشرف','Administrator repeat call'],
  task_saturday_reminder:['تذكير الجمعة لموعد السبت','Friday reminder for Saturday appointment'],
  backToReport:['العودة إلى كشف المواعيد','Back to appointment report'],
  callTaskHint:['هذا اتصال مرتبط بموعد المريض. تبقى نتائجه مجمّعة في المتابعة.','This call belongs to the patient’s appointment. Its results stay together in Follow-up.'],
  patientSummary:['ملخص المواعيد','Appointment summary'],everyAttempt:['جميع محاولات الاتصال','Every call attempt'],
  historyDisplay:['طريقة العرض','Show'], allAppointmentsAgain:['عرض جميع المواعيد','Show all appointments'],
  searchPatientName:['بحث باسم المريض','Search patient name'],searchHistory:['بحث','Search'],clearHistorySearch:['مسح البحث','Clear search'],
  attemptCount:['{n} محاولة اتصال','{n} call attempts'],
  reportActivitySummary:['{n} موعد · {followup} يحتاج متابعة','{n} appointments · {followup} need follow-up'],
  appointmentHistoryCount:['{from}–{to} من {total} موعد','{from}–{to} of {total} appointments'],
  cancelExtraCall:['إلغاء الاتصال الإضافي فقط','Cancel extra call only'],
  scheduled:['مجدول','Scheduled'],blocked:['يحتاج مراجعة','Needs review'],queued:['بانتظار الاتصال','Queued'],
  saturday_call_cancelled:['أُلغي اتصال الجمعة الإضافي.','The extra Friday call was cancelled.'],
  saturday_calls_disabled:['اتصالات الجمعة الإضافية متوقفة.','Extra Friday calls are off.'],
  saturday_call_not_due:['موعد هذا الاتصال الجمعة الساعة ٢ مساءً بتوقيت السعودية.','This call is scheduled for Friday at 2 PM Riyadh.'],
  saturday_call_window_closed:['انتهت مهلة اتصال الجمعة الساعة ٥ مساءً.','The Friday call window closed at 5 PM.'],
  saturday_call_details_changed:['تغيرت بيانات الموعد. راجع الموعد قبل الاتصال.','Appointment details changed. Review them before calling.'],
  staffWhatsappScheduled:['تم تأكيد الموعد وإضافته إلى جدول واتساب.','Appointment confirmed and added to the WhatsApp schedule.'],
  staffConfirmed:['تم التأكيد بواسطة الموظف','Confirmed by staff'],
  staff_whatsapp_already_confirmed:['تم تأكيد الموعد بواسطة الموظف؛ لا يحتاج إعادة اتصال.','Staff already confirmed this appointment; no callback is needed.'],
  navConfirmedWhatsapp:['واتساب للمواعيد المؤكدة','Confirmed WhatsApp'],
  navAppointments:['المواعيد','Appointments'],navCalling:['التسجيلات والاتصال','Recordings & calls'],navResults:['النتائج والمتابعة','Follow-up'],navWhatsapp:['واتساب','WhatsApp'],
  workspaceLabel:['إدارة المواعيد','APPOINTMENT DESK'],nextStep:['الخطوة التالية','Next step'],uploadNew:['رفع كشف جديد','Upload report'],closeUpload:['إغلاق الرفع','Close upload'],
  continueAudio:['متابعة إلى التسجيلات','Continue to recordings'],moreFilters:['فلاتر إضافية','More filters'],fewerFilters:['إخفاء الفلاتر','Fewer filters'],
  recordingDetails:['نص المكالمة ورسائل الرد','Script & response messages'],openFollowup:['متابعة المريض','Follow up'],callDetails:['تفاصيل المكالمة','Call details'],
  switchLanguage:['تغيير لغة المكالمة للمريض {name} إلى {language}','Change call language for {name} to {language}'],retryCount:['إعادات الاتصال · كل ساعة','Retries · one hour apart'],
  today:['اليوم','Today'], appointmentsResults:['المواعيد والنتائج','Appointments and results'], settings:['الإعدادات','Settings'],callConnection:['ربط المكالمات','Call connection'],
  needsAttention:['تحتاج متابعة','Needs attention'], allResults:['كل النتائج','All results'],
  dailyTiming:['تبدأ الاتصالات في التاريخ والوقت المحددين بعد موافقتك. واتساب للمواعيد المؤكدة سابقاً يوم الموعد من ١٢ ظهراً إلى ما قبل ٥ مساءً بتوقيت السعودية؛ تذكيرات مواعيد السبت تُرسل يوم الجمعة.','Calls start on the approved date and time. WhatsApp for prior-day confirmations runs from noon to before 5 PM Riyadh on appointment day; Saturday reminders go out on Friday.'],
  backgroundHint:["أبقِ الجهاز والتطبيق يعملان لتنفيذ الاتصالات والتذكيرات المجدولة.", "Keep the PC and app running for scheduled calls and reminders."],
  pilotMode:['اختبار · أرقام الموظفين فقط','Pilot · staff numbers only'], liveMode:['اتصالات المرضى','Patient operation'],
  nextUpload:["رفع كشف المواعيد", "Upload appointments"], nextReview:["تجهيز التسجيلات", "Prepare recordings"], nextCall:["مراجعة وبدء الاتصال", "Review & start calls"], nextResults:["عرض النتائج", "View results"],
  startTime:["وقت البدء", "Start time"], scheduleMode:['طريقة البدء','Start option'], scheduleCalls:['اختيار موعد','Choose date & time'], startNow:["الآن", "Start now"],
  riyadhTimezone:['بتوقيت الرياض · السعودية','Riyadh time · Saudi Arabia'],
  staffTimeManaged:['يحدد المدير وقت الاتصال. يمكنك اختيار التاريخ.','Your administrator sets the time. You can choose the date.'],
  staffScheduleSettings:['إعداد وقت الاتصال للموظفين','Staff scheduling settings'],staffCallTime:['وقت الاتصال للموظفين','Staff call time'],
  saveStaffCallTime:['حفظ وقت الموظفين','Save staff time'],staffCallTimeSaved:['تم حفظ وقت الاتصال للموظفين.','Staff call time saved.'],
  staffScheduleHint:['يسري على القوائم التي تُعتمد لاحقاً. تحتفظ القوائم المجدولة مسبقاً بموعدها.','Applies to newly approved lists. Existing scheduled lists keep their time.'],
  staff_call_time_changed:['تغير وقت الاتصال المحدد للموظفين. حدّث الصفحة وراجع الموعد قبل الموافقة.','The staff call time has changed. Refresh and review the schedule before approving.'],
  scheduleDraft:['بانتظار اعتماد الجدولة','Not scheduled yet'],scheduleWaiting:['تمت الجدولة','Scheduled'],scheduleRunning:['الاتصالات قيد التنفيذ','Calls in progress'],
  schedulePaused:['الجدولة متوقفة','Schedule paused'],scheduleComplete:['انتهت قائمة الاتصال','Call list complete'],
  scheduleDraftHint:['راجع التسجيلات ثم اعتمد الجدولة. لن تبدأ الاتصالات قبل موافقتك.','Review the recordings, then approve the schedule. Calls require your approval.'],
  scheduleWaitingHint:['ستبدأ الاتصالات تلقائياً في الموعد المحدد. أبقِ الجهاز والتطبيق يعملان.','Calls will start automatically at this time. Keep the PC and app running.'],
  scheduleNowHint:['حان الوقت المحدد أو تم اختيار البدء الآن. تبدأ الاتصالات فور اعتمادك.','The selected time has arrived or Start now is selected. Calls begin when you approve.'],
  scheduleRunningHint:['يجري تنفيذ قائمة الاتصال المعتمدة.','The approved call list is being processed.'],
  schedulePausedHint:['الاتصالات الجديدة متوقفة. راجع التاريخ والوقت ثم اعتمد الجدولة للاستئناف.','New calls are paused. Review the date and time, then approve to resume.'],
  scheduleCompleteHint:['يمكنك مراجعة النتائج في المتابعة.','Review the results in Follow-up.'],
  scheduleStart:['جدولة {n} اتصال','Schedule {n} calls'],pauseSchedule:['إيقاف الجدولة مؤقتاً','Pause schedule'],
  scheduleSaved:['تمت جدولة الاتصالات للموعد المحدد.','Calls scheduled for the selected date and time.'],
  callingDate:["تاريخ الاتصال", "Calling date"],
  queuedUntil:['بانتظار موعد البدء: {time}','Waiting to start: {time}'], queueSummary:["{n} موعداً مختاراً · {dates}", "{n} selected appointments · {dates}"],
  pilot_number_required:['هذا الرقم غير مسجل لاختبار الموظفين. أضفه في الإعدادات أو اطلب من المدير مراجعة وضع التشغيل.','This number is outside the staff pilot. Add it in Settings or ask an administrator to review operation mode.'],
  pilot_batch_limit:['الاختبار يسمح بخمسة مواعيد لكل قائمة. قلّل الاختيار.','Pilot batches allow five appointments. Reduce your selection.'], invalid_start_time:['اختر موعد بدء صالحاً.','Choose a valid start time.'],
  updateAppointments:['تحديث المواعيد من ملف','Update appointments from a file'], callable:["متاحة للاتصال", "Ready to call"],
  historyFilters:['تصفية سجل المكالمات','Filter call history'],
  callableCount:['يمكن الاتصال بـ {n} مريض','{n} patients can be called'], expandChoose:['افتح لعرض الأسماء واختيار من تريد الاتصال به','Expand to see names and choose who to call'],
  retryRule:['عند عدم الرد أو عدم اختيار أي خيار','If there is no answer or no keypad response'],
  retryOff:['بدون إعادة اتصال تلقائية','No automatic retries'], retryOnce:['محاولة إضافية بعد ساعة','One retry after an hour'],
  retryTwice:['محاولتان إضافيتان، بينهما ساعة','Two retries, one hour apart'], retryThrice:['٣ محاولات إضافية، بينها ساعة','Three retries, one hour apart'],
  retryRuleHint:['تبدأ المدة عند انتهاء المحاولة السابقة. تتوقف الإعادة عند أي رد صحيح، وبحد أقصى ٤ اتصالات إجمالاً. تنطبق القاعدة على الاتصالات التي تبدأها الآن. أبقِ التطبيق يعمل؛ تُستأنف المواعيد المحفوظة عند تشغيله مجدداً.','Each hour starts when the previous attempt ends. Any valid response stops retries; at most four calls in total. The rule applies to calls you start now. Keep the app running; saved schedules continue when it reopens.'],
  scheduledRetries:['إعادة الاتصال المجدولة','Scheduled callbacks'], cancelRetries:['إلغاء جميع الإعادات','Cancel all retries'], cancelRetry:['إلغاء الإعادة','Cancel retry'],
  retryProgress:['{n} من {total} محاولات إضافية أُرسلت','{n} of {total} retries sent'], nextRetry:['المحاولة التالية','Next retry'],
  retryWatching:['بانتظار نتيجة المكالمة','Waiting for the call outcome'], retryScheduled:['مجدولة','Scheduled'], retryQueued:['جاهزة للإرسال','Queued'], retryPaused:['تحتاج مراجعة','Needs review'],
  retry_cancelled:['تم إلغاء الإعادة التلقائية','Automatic retries cancelled'], retry_paused:['الإعادة متوقفة للمراجعة','Retry paused for review'],
  retry_not_due:['لم يحن موعد الإعادة بعد','The retry is not due yet'], invalid_retry_rule:['اختر من صفر إلى ٣ محاولات إضافية','Choose zero to three retries'],
  allHistory:['جميع الكشوف والمواعيد','All reports and appointments'], historyScope:['الكشف المرفوع','Uploaded report'],
  historyHint:['جميع المكالمات محفوظة هنا، بما فيها الكشوف السابقة ومحاولات إعادة الاتصال. التصدير وتحديث الصفحة لا يحذفان النتائج.','All calls are saved here, including previous reports and repeat attempts. Exporting and refreshing keep your results.'],
  exportHistory:["تنزيل السجل", "Download history"], previousPage:['السابق','Previous'], nextPage:['التالي','Next'],
  historyCount:['عرض {from}–{to} من {total} مكالمة','Showing {from}–{to} of {total} calls'],
  calledAt:['وقت الاتصال','Called at'], manualCall:['اتصال يدوي','Manual call'], greetingTest:['اتصال تجريبي','Greeting test'],
  callback:['إعادة الاتصال لعدم الرد','Call back — no response'], adminRetry:['إعادة الاتصال · مسؤول','Call again — admin'],
  retryCreated:['تم تجهيز محاولة جديدة للمراجعة. راجع التسجيل ثم اضغط بدء الاتصال.','A new attempt is ready for review. Review the recording, then press Start calls.'],
  retry_reason_required:['أدخل سبب إعادة الاتصال، حتى ٥٠٠ حرف.','Enter a reason for calling again, up to 500 characters.'],
  retryReason:['سبب إعادة الاتصال','Reason for calling again'], retryOpen:['عرض محاولة إعادة الاتصال','Open callback attempt'],
  attemptHistory:['سجل محاولات الاتصال','Call attempt history'], attemptLabel:['المحاولة {n}','Attempt {n}'],
  retry_not_available:['لا تتوفر إعادة اتصال لهذه المحاولة. حدّث النتائج.','A callback is not available for this attempt. Refresh results.'],
  retry_call_active:['انتظر انتهاء المكالمة الحالية قبل إعادة الاتصال.','Wait for the current call to finish before calling again.'],
  retry_not_latest:['توجد محاولة أحدث. افتحها من سجل المحاولات.','A newer attempt exists. Open it from the attempt history.'],
  retry_response_changed:['وصل رد للمكالمة السابقة. إعادة الاتصال تتطلب صلاحية المسؤول.','The previous call has a response. Calling again requires admin access.'],
  adminTitle:['صلاحية المسؤول لإعادة الاتصال','Admin access for repeat calls'],
  adminHint:['يمكن للموظف إعادة الاتصال بعد عدم الرد. لإعادة الاتصال بعد أي نتيجة أخرى، عيّن رمزاً خاصاً بالمسؤول من ٦ إلى ١٢ رقماً. تنتهي الصلاحية بعد ٣٠ دقيقة أو إعادة تشغيل التطبيق.','Staff can retry after no response. For other outcomes, set a private 6–12 digit admin PIN. Access expires after 30 minutes or an app restart.'],
  adminPin:['رمز المسؤول','Admin PIN'], adminSetup:['تعيين رمز المسؤول','Set admin PIN'], adminUnlock:['فتح صلاحية المسؤول','Unlock admin access'], adminLock:['قفل صلاحية المسؤول','Lock admin access'],
  adminActive:['صلاحية المسؤول مفعّلة','Admin access unlocked'], adminInactive:['صلاحية المسؤول مقفلة','Admin access locked'],
  admin_required:['افتح صلاحية المسؤول لإعادة الاتصال بعد هذه النتيجة.','Unlock admin access to call again after this outcome.'],
  admin_setup_required:['عيّن رمز المسؤول أولاً.','Set the admin PIN first.'], invalid_admin_pin:['استخدم رمزاً من ٦ إلى ١٢ رقماً بالإنجليزية.','Use a PIN containing 6–12 digits (0–9).'],
  admin_pin_incorrect:['رمز المسؤول غير صحيح.','Incorrect admin PIN.'], admin_pin_locked:['محاولات كثيرة. انتظر خمس دقائق قبل المحاولة مجدداً.','Too many attempts. Wait five minutes before trying again.'],
  simultaneousCalls:['المكالمات المتزامنة','Simultaneous calls'], allCalls:['الكل','All'],
  callProgress:['{n} مكالمة جارية · {pending} بانتظار الإرسال','{n} calls active · {pending} awaiting submission'],
  awaitingCallResults:['أُرسلت المكالمات؛ تظهر النتائج عند وصول ردود المرضى.','Calls are in progress; results update as patients respond.'],
  invalid_call_limit:['اختر عدداً متاحاً من المكالمات المتزامنة','Choose an available simultaneous-call setting'],
  rate_limited:['أوقفنا إرسال مكالمات جديدة لأن مقسم طلب الانتظار. تستمر المكالمات الجارية. استأنف لاحقاً بعد التحقق من الحد.','New submissions paused because Maqsam returned a rate limit. Active calls continue. Check the limit before resuming later.'],
  call_rejected:['أوقفنا إرسال مكالمات جديدة بعد رفض مقسم للطلب. راجع إعداد الاتصال والنتيجة قبل الاستئناف.','New submissions paused after Maqsam rejected a request. Check the connection setup and result before resuming.'],
  includeAppointment:['إدراج للاتصال','Include in calls'], selectedAppointments:["مختارة", "Selected"],
  autoSelect:["اختيار نتائج التصفية", "Select filtered"], selectNone:["إلغاء جميع الاختيارات", "Clear all selections"],
  selectionSaving:['جارٍ حفظ الاختيار…','Saving selection…'],
  selectionSaved:['تم الحفظ: {n} من {total} موعد صالح مختار.','Saved: {n} of {total} eligible appointments selected.'],
  selectionFiltered:['تم اختيار {n} موعداً صالحاً من نتائج التصفية وإلغاء الاختيارات الأخرى.','Selected {n} from this view; other selections cleared.'],
  selectionNoMatches:['لا توجد مواعيد صالحة تطابق الفلاتر. تم إلغاء الاختيار.','No eligible appointments match these filters. Selection cleared.'],
  selectionCleared:['تم إلغاء الاختيار.','Selection cleared.'],
  excludedByStaff:['مستبعد بواسطة الموظف','Excluded by staff'], selectedCount:['تم اختيار {n} من {total} موعد صالح','{n} of {total} valid appointments selected'],
  approvePrepare:["اعتماد وتجهيز الصوت", "Approve & prepare audio"],
  pause_before_selection:['أوقف القائمة مؤقتاً قبل تعديل الاختيارات','Pause the batch before changing selections'],
  invalid_selection:['تعذر حفظ الاختيار. حدّث القائمة.','Could not save selection. Refresh the list.'],
  ineligible_selection:['هذا الموعد لا يستوفي شروط الاتصال. صحّح سبب الاستبعاد أولاً.','This appointment cannot be called. Resolve its exclusion reason first.'],
  noSelection:['اختر موعداً صالحاً على الأقل باستخدام مربع الإدراج أو زر اختيار نتائج التصفية.','Select filtered or tick an eligible appointment to include it.'],
  changed_named_appointment:['سبق الاتصال بهذا الاسم في نفس اليوم ببيانات موعد مختلفة؛ راجع النتيجة السابقة.','This name was already called for this date with different appointment details; review the previous result.'],
  appointmentStatus:['حالة الموعد','Appointment status'], allStatuses:['كل الحالات','All statuses'],
  allDoctors:['كل الأطباء','All doctors'], phoneAvailability:['توفر رقم الجوال','Phone availability'],
  anyPhone:['كل الأرقام','All numbers'], hasPhone:['يوجد رقم صالح','Valid number available'], noPhone:['بدون رقم صالح','No valid number'],
  searchAppointments:["بحث بالاسم أو رقم الملف أو الجوال", "Search name, file number or phone"],
  clearFilters:['مسح الفلاتر','Clear filters'], matchingRows:['عرض {n} من {total} صف','Showing {n} of {total} rows'],
  noFilterMatches:['لا توجد مواعيد تطابق الفلاتر المختارة. جرّب مسح الفلاتر.','No appointments match these filters. Try clearing the filters.'],
  filterScope:["اختيار نتائج التصفية يشمل المواعيد الصالحة المطابقة في جميع الصفحات ويلغي الاختيارات الأخرى.", "Select filtered includes eligible matches on every page and clears other selections."],
  statusUnconfirmed:['غير مؤكد','Unconfirmed'], statusConfirmed:['مؤكد','Confirmed'],
  brand:['اتصالات المواعيد','Appointment Calls'], local:['محطة العمل المحلية','Local workstation'], itSetup:['إعدادات تقنية','IT setup'],
  eyebrow:['مركز الاتصال · تذكير المواعيد','CALL CENTER · APPOINTMENT REMINDERS'], title:['من يمكننا الاتصال به؟','Who can we call?'],
  intro:['شاهد المواعيد المتاحة، اختر المرضى، وراجع التسجيلات قبل الاتصال.','See eligible appointments, choose patients, and review recordings before calling.'],
  targetDate:['تواريخ المواعيد في الكشف','Appointment dates in report'], uploadStep:['رفع الملف','Upload'], reviewStep:['مراجعة المواعيد','Review'],
  audioStep:['تجهيز الصوت','Prepare audio'], callStep:['بدء الاتصالات','Start calls'], resultsStep:['النتائج والمتابعة','Follow up'],
  stepOne:['الخطوة الأولى','STEP 01'], stepTwo:['الخطوة الثانية','STEP 02'], stepThree:['الخطوة الثالثة','STEP 03'], stepFour:['الخطوة الرابعة','STEP 04'], stepFive:['الخطوة الخامسة','STEP 05'],
  uploadTitle:["ارفع كشف المواعيد", "Upload appointments"], uploadHint:["ملف Excel من نظام الحجز · XLS أو XLSX · حتى 10 ميغابايت", "Booking system export · XLS or XLSX · up to 10 MB"],
  filterHint:['نختار المواعيد غير المؤكدة في الكشف، مع رقم جوال صالح وطبيب وتاريخ ووقت واضحين.','Unconfirmed appointments in the report are eligible with a valid phone number, doctor, date and time.'],
  chooseFile:['اختر كشف المواعيد','Choose appointment report'], importButton:['رفع ومراجعة','Upload & review'], recentImports:["الكشف", "Report"], refresh:['تحديث','Refresh'],
  emptyTitle:["لا يوجد كشف بعد", "No appointment report yet"], emptyHint:["ارفع كشفاً لعرض المواعيد واختيار المرضى.", "Upload a report to see appointments and choose who to call."],
  patients:["المواعيد", "Appointments"], eligible:["مختارة للاتصال", "Selected to call"], excluded:['مستبعدة','Excluded'], submitted:["أُرسلت للاتصال", "Calls submitted"], followup:['تحتاج متابعة','Need follow-up'],
  reviewTitle:["قائمة المواعيد", "Appointment list"], allRows:["الكل", "All appointments"],
  correctionHint:['صحّح البيانات الناقصة في ملف المصدر ثم ارفعه مجدداً. يُحفظ سجل الاتصالات السابقة لمنع التكرار.','Correct missing details in the source workbook and upload it again. Previous call records are kept to prevent duplicates.'],
  patient:['اسم المريض','Patient name'], doctor:['الطبيب','Doctor'], appointment:['التاريخ والوقت','Date & time'], phone:['الجوال','Phone'], callLanguage:["اللغة", "Language"], eligibility:["الحالة", "Status"],
  audioTitle:["راجع التسجيلات", "Review recordings"], audioHint:['اسم العيادة والمريض والطبيب، والتاريخ والوقت، ثم خيارات التأكيد والإلغاء وتغيير الموعد.','Clinic, patient, doctor, date and time, followed by confirmation, cancellation and rescheduling choices.'],
  approveList:['راجعت المواعيد والأرقام واللغات المختارة.','I reviewed the appointments, phone numbers and selected languages.'], prepare:['تجهيز التسجيلات / إعادة المحاولة','Prepare audio / retry failures'],
  speechDisclosure:["تُرسل نصوص المواعيد إلى Microsoft لإنشاء الصوت.", "Appointment scripts are sent to Microsoft to generate audio."],
  callTitle:["موعد الاتصال", "Schedule calls"], callHint:["الإيقاف المؤقت يمنع الاتصالات الجديدة؛ المكالمات الجارية تستمر.", "Pause stops new calls; active calls finish."],
  reviewedAudio:['استمعت للتسجيلات ورسائل الرد، وأوافق على بدء الاتصالات الفعلية.','I listened to the recordings and closing messages, and approve starting real calls.'],
  charges:['حسب اجتماع مقسم: لا رسوم API إضافية، وتُحتسب المكالمات بمقابل مشابه للاتصال الوارد.','Per your Maqsam meeting: no additional API fee; call charges are comparable to inbound calls.'],
  pause:['إيقاف مؤقت','Pause'], start:['بدء {n} اتصال','Start {n} calls'], resultsTitle:["سجل المكالمات", "Call history"], export:['تنزيل كشف النتائج بالعربية','Download Arabic results report'],
  bookingHint:["طلبات الإلغاء وتغيير الموعد تحتاج تحديثاً في نظام الحجز.", "Update cancellations and rescheduling requests in the booking system."],
  messageSettings:["إعدادات الرسائل", "Message settings"], clinicAr:['اسم العيادة بالعربية','Clinic name in Arabic'], clinicEn:['اسم العيادة بالإنجليزية','Clinic name in English'],
  voiceAr:['الصوت العربي','Arabic voice'], voiceEn:['الصوت الإنجليزي','English voice'], speed:['سرعة الحديث','Speech speed'], doctorAliases:['أسماء الأطباء المعتمدة للنطق بالإنجليزية','Approved English doctor names'],
  aliasHint:['أدخل اسم الطبيب كما يظهر في الكشف، ثم الاسم المعتمد بالإنجليزية.','Enter the doctor’s exact name from the report and the approved English name.'], addDoctor:['+ إضافة طبيب','+ Add doctor'], saveProfile:['حفظ إعدادات الرسائل','Save message settings'],
  profileHint:['تغيير الإعدادات يتطلب تجهيز ومراجعة التسجيلات غير المرسلة من جديد.','Changed settings require preparing and reviewing unsent recordings again.'], footer:['تأكيد المواعيد، مع متابعة بشرية عند الحاجة.','Appointment reminders, with a person there to follow up.'], portal:['سجل المكالمات في مقسم ↗','Maqsam outbound logs ↗'],
  connectionWarning:['يمكنك تجهيز الملفات والصوت الآن. يلزم إكمال إعداد الاتصال بواسطة فريق التقنية قبل إجراء المكالمات.','You can prepare reports and audio now. IT must finish connection setup before calls can start.'],
  ready:['جاهز','Ready'], review:['بانتظار المراجعة','Awaiting review'], preparing:['جارٍ تجهيز الصوت','Preparing audio'], running:['الاتصالات جارية','Calling'], paused:['متوقف مؤقتاً','Paused'], complete:['اكتملت القائمة','Batch completed'], archived:['كشف سابق','Previous report'],
  not_prepared:['لم يُجهّز بعد','Not prepared'], failed:['فشل التجهيز؛ أعد المحاولة','Generation failed; retry'], audio_failed:['تعذر تجهيز بعض التسجيلات. تحقق من الإنترنت واضغط إعادة المحاولة.','Some recordings failed. Check internet access and retry audio preparation.'],
  waiting_list:['موعد في قائمة الانتظار','Waiting-list appointment'],
  blocked_slot:['فترة محجوزة بدون موعد','Blocked slot'], missing_patient:['اسم المريض مفقود','Missing patient name'], not_unconfirmed:['الحالة ليست غير مؤكد','Status is not unconfirmed'], missing_date:['تاريخ الموعد مفقود أو غير صالح','Missing or invalid date'], missing_time:['وقت الموعد مفقود أو غير صالح','Missing or invalid time'], missing_doctor:['اسم الطبيب مفقود','Missing doctor name'], invalid_appointment_id:['معرّف الموعد طويل جداً','Appointment ID is too long'], conflicting_date:['تعارض التاريخ مع وقت البدء','Date and start time disagree'],
  missing_phone:['رقم الجوال مفقود أو غير صالح','Missing or invalid phone'], ambiguous_phone:['أكثر من رقم محتمل في الملاحظات؛ يلزم التحقق','Ambiguous phone numbers in notes; review needed'], duplicate_appointment:['موعد مكرر أو غير واضح في الكشف؛ راجع الصفوف المتشابهة','Duplicate or ambiguous appointment in report; review the matching rows'], already_submitted:['سبق إرسال هذا الموعد؛ راجع النتيجة السابقة','Already submitted; check the previous result'],
  missing_clinic_ar:['أضف اسم العيادة بالعربية في إعدادات الرسائل','Add the Arabic clinic name in message settings'], missing_clinic_en:['أضف اسم العيادة بالإنجليزية في إعدادات الرسائل','Add the English clinic name in message settings'], missing_doctor_english:['أضف اسم الطبيب المعتمد بالإنجليزية في إعدادات الرسائل','Add this doctor’s approved English name in message settings'],
  approve_list:['راجع القائمة وفعّل مربع الموافقة أولاً','Review the list and check the approval box first'], review_audio:['استمع للتسجيلات وفعّل مربع الموافقة أولاً','Listen to the recordings and check the review box first'], audio_not_ready:['جهّز جميع التسجيلات المؤهلة قبل بدء الاتصال','Prepare all eligible recordings before calling'], no_eligible:['لا توجد مواعيد مؤهلة للاتصال','No eligible appointments to call'],
  archived_batch:['هذا كشف سابق. استخدم أحدث كشف أو ارفع ملفاً جديداً.','This is a previous report. Use the latest report or upload a new file.'], review_changed:['تغيرت القائمة. راجع البيانات والتسجيلات مجدداً.','The list changed. Review the details and recordings again.'],
  connection_required:['يلزم إكمال إعداد الاتصال بواسطة فريق التقنية','IT must finish connection setup'], reconcile_required:['توجد مكالمة غير محسومة. تحقق من سجل مقسم ثم وثّق المتابعة قبل استئناف الاتصالات.','A call is unresolved. Check Maqsam’s logs and record your review before resuming.'], restart_review:['أعيد تشغيل التطبيق. راجع حالة المكالمات قبل الاستئناف.','The app restarted. Review call status before resuming.'], worker_error:['توقف العمل بسبب خطأ. حدّث الصفحة واطلب مساعدة فريق التقنية.','Work paused after an error. Refresh and ask IT for help.'],
  excel_required:['اختر ملف XLS أو XLSX','Choose an XLS or XLSX file'], workbook_too_large:['الملف يتجاوز الحدود: 10 ميغابايت، 10000 صف، 100 عمود','File exceeds limits: 10 MB, 10,000 rows, 100 columns'], invalid_workbook:['تعذر قراءة ملف Excel. أعد تصديره من نظام الحجز.','Could not read this Excel file. Export it again from the booking system.'], unknown_report:['لم نتعرف على أعمدة الكشف. يلزم المريض والحالة والتاريخ ووقت البدء.','Report columns were not recognized. Patient, status, date and start time are required.'], ambiguous_headers:['توجد أعمدة متكررة غير واضحة؛ راجع تنسيق الكشف','Ambiguous duplicate columns; review the report format'],
  invalid_clinic:['تحقق من اسم العيادة؛ الحد الأقصى 120 حرفاً','Check the clinic name; maximum 120 characters'], invalid_voice:['اختر صوتاً متاحاً','Choose an available voice'], invalid_rate:['اختر سرعة حديث متاحة','Choose an available speech speed'], invalid_doctor_names:['تحقق من أسماء الأطباء. يجب أن تكون الترجمة باللغة الإنجليزية وغير مكررة.','Check doctor names. English names must be provided and source names must be unique.'], invalid_language:['اختر العربية أو الإنجليزية','Choose Arabic or English'], invalid_note:['الملاحظة لا تتجاوز 1000 حرف','Notes must be at most 1,000 characters'], reconciliation_note:['أضف ملاحظة توضح نتيجة التحقق من مقسم','Add a note explaining what you verified in Maqsam'],
  CONFIRMED:['تم تأكيد الحضور','Attendance confirmed'], CANCELLATION_REQUESTED:['طلب إلغاء · متابعة الموظف','Cancellation requested · staff follow-up'], RESCHEDULE_REQUESTED:['طلب تغيير موعد · التواصل مع المريض','Rescheduling requested · contact patient'], NO_RESPONSE:['لا يوجد رد مؤكد · متابعة','No response · follow up'], UNKNOWN:['غير محسوم · تحقق من مقسم','Unresolved · check Maqsam'], PENDING:['بانتظار رد المريض','Awaiting patient response'],
  submitting:['جارٍ إرسال الطلب','Submitting'], submittedCall:['تم إرسال الطلب','Submitted'], 'awaiting-connect':['جارٍ الاتصال','Calling'], 'awaiting-entry':['تم الاتصال؛ بانتظار الاختيار','Connected; awaiting choice'], closing:['تشغيل رسالة الرد','Playing closing message'], terminated:['انتهت المكالمة','Call ended'], rejected:['رُفض الطلب','Request rejected'], unknown:['غير محسوم','Unresolved'],
  noResults:['لم تُرسل مكالمات من هذا الكشف بعد.','No calls have been submitted from this report.'], fromNotes:['من الملاحظات','From notes'], noName:['بدون اسم','No patient name'], fileNumber:['رقم الملف','File number'], sheetRow:['صف المصدر','Source row'], reportDates:['تواريخ الكشف','Report dates'], audioCount:['{n} من {total} تسجيل جاهز','{n} of {total} recordings ready'], closingMessages:['رسائل الرد والوداع','Response and farewell messages'],
  audio_updated:['تم تحديث رسائل المكالمة. جهّز الصوت واستمع إليه مجدداً قبل البدء.','Call messages were updated. Prepare and review the audio again before starting.'],
  response_confirm:['١ · تأكيد الحضور والوداع','1 · Confirmation and farewell'], response_reschedule:['٢ · طلب تغيير الموعد والوداع','2 · Rescheduling request and farewell'], response_cancel:['٣ · اعتذار عن الحضور والوداع','3 · Decline and farewell'], response_invalid:['اختيار غير صحيح · إعادة الخيارات','Wrong entry · repeat the choices'], response_timeout:['لا يوجد اختيار صحيح · الوداع وإنهاء المكالمة','No valid response · farewell and end call'],
  followupDone:['تمت المتابعة بواسطة الموظف','Staff follow-up completed'], staffNote:['ملاحظة المتابعة','Follow-up note'], reconciled:['تحققت من سجل مقسم وانتهت المكالمة أو لم تبدأ. لن تُعاد تلقائياً.','I checked Maqsam: the call ended or never started. It will not be retried automatically.'], saveFollowup:['حفظ المتابعة','Save follow-up'], saved:['تم الحفظ','Saved'], imported:['تمت قراءة الكشف. راجع الأهلية وأسباب الاستبعاد.','Report imported. Review eligibility and exclusions.'], preparingNotice:['بدأ تجهيز الصوت. يمكنك متابعة التقدم هنا.','Audio preparation started. Progress is shown here.'], started:['بدأت قائمة الاتصالات.','The call batch has started.'], pausedNotice:['تم إيقاف الاتصالات التالية مؤقتاً.','Further calls are paused.'], busy:['جارٍ العمل…','Working…'], networkError:['تعذر الاتصال بالتطبيق. حدّث الصفحة قبل المحاولة مجدداً.','Could not reach the app. Refresh before trying again.'], remove:['حذف','Remove'], showBatch:['عرض الكشف','View report'], profileSaved:['حُفظت الإعدادات. جهّز التسجيلات المتأثرة من جديد.','Settings saved. Prepare affected recordings again.']
};
function t(key, vars={}) { let result = (words[key] || [key,key])[language === 'ar' ? 0 : 1]; for (const [k,v] of Object.entries(vars)) result = result.replaceAll('{'+k+'}', String(v)); return result; }
function el(tag, text, cls) { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node; }
function setUploadOpen(open) {
  uploadOpen=open;
  $('upload-panel').classList.toggle('hidden',!open);
  $('upload-toggle')?.setAttribute('aria-expanded',String(open));
  if($('upload-toggle'))$('upload-toggle').textContent=t(open?'closeUpload':'uploadNew');
}
function showView(view, focus=false) {
  activeView=view;
  document.querySelectorAll('[data-workspace-view]').forEach(node=>node.classList.toggle('hidden',node.dataset.workspaceView!==view));
  document.querySelectorAll('[data-view-link]').forEach(link=>{
    if(link.dataset.viewLink===view)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
  });
  const title=$('workspace-title');
  if(title){title.dataset.i18n={appointments:'navAppointments',calling:'navCalling',results:'navResults',whatsapp:'navWhatsapp',confirmed:'navConfirmedWhatsapp',messages:'messageSettings'}[view];title.textContent=t(title.dataset.i18n);if(focus)title.focus({preventScroll:true});}
  showNextStep();
}
function showNextStep(){
  $('today')?.classList.toggle('hidden',!['appointments','calling'].includes(activeView)||Boolean(batch&&!batch.counts?.eligible));
}
function navigateTo(hash, focus=false) {
  const view={'#audio':'calling','#calling':'calling','#results':'results','#scheduled-retries':'results','#whatsapp-reminders':'whatsapp','#wa-panel':'whatsapp','#wa-settings':'whatsapp','#confirmed-whatsapp':'confirmed','#message-settings':'messages'}[hash]||'appointments';
  if(view==='appointments'&&batch?.kind==='call_task'){
    const report=batch.report_id||reportOptions()[0]?.id;
    if(report){selectBatch(report,hash||'#review');return;}
    batch=null;renderBatch();
  }
  showView(view,focus);
  if(hash==='#upload')setUploadOpen(true);
  if(hash==='#wa-settings'&&$('wa-settings')){$('wa-settings').open=true;window.showReminderPanel?.('setup');}
}
function openWorkspace(hash) {
  if(typeof location!=='undefined')location.hash=hash;
  navigateTo(hash,true);
}
function choiceButtons(select, labelKey) {
  select.hidden=true;
  const group=el('div',undefined,'choice-group');group.dataset.choiceFor=select.id;group.dataset.labelKey=labelKey;group.setAttribute('role','group');
  for(const option of select.options){
    const button=el('button',option.textContent,'choice');button.type='button';button.dataset.value=option.value;
    if(option.dataset.i18n)button.dataset.i18n=option.dataset.i18n;
    button.addEventListener('click',()=>{if(select.disabled||select.value===option.value)return;select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));syncChoices();});group.append(button);
  }
  select.after(group);return group;
}
function syncChoices() {
  document.querySelectorAll('[data-choice-for]').forEach(group=>{
    const select=$(group.dataset.choiceFor);group.setAttribute('aria-label',t(group.dataset.labelKey));
    for(const button of group.children){button.setAttribute('aria-pressed',String(button.dataset.value===select.value));button.disabled=select.disabled;}
  });
}
function message(key, bad=false) { $('notice').textContent=t(key); $('notice').className='notice'+(bad?' bad':''); }
async function api(path, options={}) {
  const headers={'X-CSRF-Token':csrf,...options.headers};
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type']='application/json';
  let response; try { response=await fetch(path,{...options,headers}); } catch { throw new Error('networkError'); }
  let data; try { data=await response.json(); } catch { throw new Error('networkError'); }
  if (!response.ok) throw new Error(data.error || 'networkError'); return data;
}
const post=(path,payload={})=>api(path,{method:'POST',body:JSON.stringify(payload)});
async function action(task, {refreshAfter=true}={}) { if(busy)return; busy=true; controls(); try { await task(); if(refreshAfter)await refresh(); } catch(error) { message(error.message,true); } finally {busy=false;controls();renderRows();} }
function renderSelectionFeedback() {
  const status=$('selection-status');if(!status)return;
  status.textContent=selectionFeedback?t(selectionFeedback.key,selectionFeedback.vars):'';
  status.className=selectionFeedback?(selectionFeedback.bad?'notice bad':'small'):'hidden';
}
function selectionMessage(key, vars={}, bad=false) {
  selectionFeedback={key,vars,bad};renderSelectionFeedback();
}
function changeSelection(payload) {
  return action(async()=>{
    const previous=batch;
    selectionMessage('selectionSaving');renderRows();
    try {
      const data=await post('/api/batches/'+previous.id+'/selection',{...payload,revision:previous.revision});
      // The saved response is authoritative; unrelated history requests must not delay the checkboxes.
      batch=data.batch;renderBatch();
      const n=batch.counts.eligible,total=batch.counts.available;
      const key=payload.mode==='filtered'?(n?'selectionFiltered':'selectionNoMatches'):
        payload.mode==='none'?'selectionCleared':'selectionSaved';
      selectionMessage(key,{n,total});
    } catch(error) {selectionMessage(error.message,{},true);}
  },{refreshAfter:false});
}
function applyLanguage() {
  document.documentElement.lang=language; document.documentElement.dir=language==='ar'?'rtl':'ltr';
  document.querySelectorAll('.brand-logo').forEach(logo=>{
    logo.setAttribute('src',language==='ar'?'/static/appointment-calls-logo-ar.svg':'/static/appointment-calls-logo.svg');
    logo.setAttribute('alt',language==='ar'?'اتصالات المواعيد':'Appointment Calls');
  });
  document.querySelector('link[rel="icon"]')?.setAttribute('href',language==='ar'?'/static/appointment-calls-icon-ar.svg':'/static/appointment-calls-icon.svg');
  document.title=t('brand');
  document.querySelectorAll('[data-i18n]').forEach(node=>node.textContent=t(node.dataset.i18n));
  $('language-toggle').textContent=language==='ar'?'English':'العربية';
  audioKey=''; resultsKey=''; retryPlansKey=''; renderOverview(); renderResults(); renderBatch();showView(activeView);setUploadOpen(uploadOpen);syncChoices();
}
$('language-toggle').addEventListener('click',()=>{language=language==='ar'?'en':'ar';localStorage.setItem('appointment-ui-language',language);applyLanguage();});
function renderOverview() {
  if(!overview)return;
  const admin=overview.user?.role==='admin';
  if(overview.user)document.querySelectorAll('[data-admin-only]').forEach(n=>n.classList.toggle('hidden',!admin));
  $('message-settings').classList.toggle('hidden',Boolean(overview.user)&&!admin);
  if($('admin-status')){
    $('admin-status').textContent=t(overview.admin_unlocked?'adminActive':'adminInactive');
    $('admin-submit').textContent=t(overview.admin_configured?'adminUnlock':'adminSetup');
    $('admin-form').classList.toggle('hidden',overview.admin_unlocked);
    $('admin-lock').classList.toggle('hidden',!overview.admin_unlocked);
  }
  $('target-date').textContent=batch?.report_dates.join(', ')||'—';
  $('connection-warning').classList.toggle('hidden',overview.connection_ready);
  if($('call-limit') && document.activeElement!==$('call-limit'))$('call-limit').value=String(overview.max_active_calls??0);
  if($('retry-limit')){
    const enabled=overview.automatic_retries_enabled===true;
    $('retry-rule').hidden=!enabled;$('retry-rule').classList.toggle('hidden',!enabled);
    $('call-options').classList.toggle('retries-disabled',!enabled);$('retry-limit').disabled=!enabled;
    if(!enabled||document.activeElement!==$('retry-limit'))$('retry-limit').value=String(enabled?(overview.retry_limit??3):0);
  }
  renderRetryPlans();
  const reports=reportOptions();
  let preferred=(batch?.kind==='call_task'?batch.report_id:batch?.id) || sessionStorage.getItem('appointment-selected-report') || $('batch-select').value;
  const saved=overview.batches.find(item=>item.id===preferred);
  if(saved?.kind==='call_task')preferred=saved.report_id;
  const selected=reports.some(b=>b.id===preferred)?preferred:reports[0]?.id;
  const reportSignature=JSON.stringify(reports.map(b=>[b.id,b.filename,b.target]));
  if($('batch-select').dataset.options!==reportSignature){$('batch-select').replaceChildren(...reports.map(b=>{const o=el('option',b.filename+' · '+b.target);o.value=b.id;return o;}));$('batch-select').dataset.options=reportSignature;}
  if(selected)$('batch-select').value=selected;
  const historySelect=$('history-report'),previousHistory=historySelect.value;
  const historyOptions=[['',t('allHistory')],...reports.map(b=>[b.id,b.filename+' · '+b.target])];
  const historySignature=JSON.stringify(historyOptions);
  if(historySelect.dataset.options!==historySignature){
    historySelect.replaceChildren(...historyOptions.map(([value,label])=>{const o=el('option',label);o.value=value;return o;}));
    historySelect.value=historyOptions.some(([id])=>id===previousHistory)?previousHistory:'';
    historySelect.dataset.options=historySignature;
  }
  const warn=$('unresolved-warning'); warn.replaceChildren(); warn.classList.toggle('hidden',!overview.unresolved.length);
  if(overview.unresolved.length) {
    warn.append(el('span',t('reconcile_required')));
    for(const bId of new Set(overview.unresolved.map(r=>r.batch_id))) {
      const link=el('button',t('showBatch'),'quiet');link.type='button';link.addEventListener('click',()=>selectBatch(bId));warn.append(link);
    }
  }
  renderCallSchedule();
}
function reportOptions(){return overview?.reports||overview?.batches.filter(item=>item.kind!=='call_task'&&!item.automatic)||[];}
async function selectBatch(id, target='#review') {
  if(busy)return;
  const request=++batchRequest;audioKey='';resultsKey='';lastRevision='';
  try {const data=await api('/api/batches/'+id);if(request!==batchRequest)return;batch=data.batch;renderOverview();renderBatch();
    openWorkspace(batch.kind==='call_task'&&target==='#review'?'#audio':target);
  } catch(e){message(e.message,true);}
}
$('batch-select').addEventListener('change',()=>selectBatch($('batch-select').value));
$('back-to-report')?.addEventListener('click',()=>{const id=batch?.report_id||reportOptions()[0]?.id;if(id)selectBatch(id);else openWorkspace('#review');});
async function refresh({poll=false}={}) {
  if(poll&&(document.hidden||busy||refreshInFlight||(activeView==='results'&&historyInFlight)))return;
  refreshInFlight++;
  try {
    const request=batchRequest,view=activeView;
    overview=await api('/api/workflow'+(poll?'?catalog=reports':''));renderOverview();
    if(poll&&(view!==activeView||busy||document.hidden))return;
    if(!poll||view==='results')await refreshHistory({poll});
    if(request!==batchRequest||(poll&&(view!==activeView||busy||document.hidden)))return;
    // History and messaging views need their own data, not every recording and
    // call attempt in the selected appointment report on each timer tick.
    if(poll&&!['appointments','calling'].includes(view))return;
    const selected=batch?.kind==='call_task'?batch.id:$('batch-select').value || reportOptions()[0]?.id;
    if(selected){
      const data=await api('/api/batches/'+selected);
      // A poll that began before a save must not replace the newer selection.
      if(request===batchRequest&&(batch?.kind==='call_task'?batch.id:$('batch-select').value)===selected&&!(batch?.id===selected&&data.batch.revision<batch.revision)){
        if(!poll||JSON.stringify(data.batch)!==JSON.stringify(batch)){batch=data.batch;renderBatch();}
      }
    }
    else {batch=null;renderBatch();}
  } finally {refreshInFlight--;}
}
$('refresh').addEventListener('click',()=>action(async()=>{}));
function controls() {
  renderCallSchedule();
  const editable=batch && batch.state!=='archived';
  $('upload-button').disabled=busy || !$('report-file').files.length;
  $('prepare-button').disabled=busy || !editable || !batch?.counts.eligible || batch?.state==='running';
  $('prepare-button').textContent=t('approvePrepare');
  for(const id of ['auto-select','select-none'])if($(id))$(id).disabled=busy || !editable || batch.state==='running';
  $('start-button').disabled=busy || !batch?.can_start || !$('audio-reviewed').checked || Boolean(overview?.unresolved.length);
  $('start-button').textContent=t(batch?.waiting_for_start?'scheduleWaiting':batch?.state==='running'?'scheduleRunning':selectedCallStart()>Date.now()?'scheduleStart':'start',{n:batch?.counts.eligible||0});
  $('pause-button').textContent=t(batch?.waiting_for_start?'pauseSchedule':'pause');
  $('pause-button').disabled=busy || (batch?.state!=='running'&&!overview?.retry_plans?.some(p=>p.batch_id===batch?.id));
  if($('call-limit'))$('call-limit').disabled=busy;
  $('call-blocker').textContent=!batch?'':overview?.unresolved.length?t('reconcile_required'):!overview?.connection_ready?t('connection_required'):batch.state==='archived'?t('archived_batch'):batch.state==='running'&&batch.counts.active?t('awaitingCallResults'):!batch.counts.eligible?t('no_eligible'):batch.counts.audio_ready!==batch.counts.eligible?t('audio_not_ready'):!$('audio-reviewed').checked?t('review_audio'):'';
  if(batch?.waiting_for_start)$('call-blocker').textContent='';
  if($('operation-badge'))$('operation-badge').textContent=t(overview?.operation?.mode==='live'?'liveMode':'pilotMode');
  if($('next-action')){const key=!batch?'nextUpload':batch.counts.eligible&&batch.counts.audio_ready!==batch.counts.eligible?'nextReview':batch.can_start?'nextCall':'nextResults';$('next-action').textContent=t(key);$('next-action').href={nextUpload:'#upload',nextReview:'#audio',nextCall:'#calling',nextResults:'#results'}[key];}
  if($('next-action-hint'))$('next-action-hint').textContent=batch?(batch.counts.eligible?t('queueSummary',{n:batch.counts.eligible,dates:batch.report_dates?.join(', ')||'',retries:$('retry-limit')?.value||0}):t('reportActivitySummary',{n:batch.counts.patients,followup:batch.counts.followup})):t('emptyHint');
  showNextStep();
  syncChoices();
}
function callingToday(){return overview?.calling_today||new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Riyadh'});}
function callingDateTime(stamp){
  const date=new Date(stamp),options={timeZone:'Asia/Riyadh'};
  return {date:date.toLocaleDateString('en-CA',options),time:date.toLocaleTimeString('en-GB',{...options,hour:'2-digit',minute:'2-digit',hourCycle:'h23'})};
}
function selectedCallStart(){
  if($('start-mode')?.value==='now'&&overview?.user?.role==='admin')return Date.now();
  return new Date(($('calling-date')?.value??callingToday())+'T'+($('calling-time')?.value??'13:00')+':00+03:00').getTime();
}
function renderCallSchedule(){
  if(!$('calling-date'))return;
  const admin=overview?.user?.role==='admin',defaultTime=overview?.staff_call_time||'13:00';
  const running=batch?.state==='running',locked=busy||running;
  const date=$('calling-date'),time=$('calling-time'),mode=$('start-mode');
  if(scheduleBatchId!==(batch?.id||'')){
    scheduleBatchId=batch?.id||'';scheduleDirty=false;mode.value='scheduled';
    const saved=batch?.start_after?callingDateTime(batch.start_after*1000):{date:callingToday(),time:defaultTime};
    date.value=saved.date;time.value=saved.time;
  }
  date.min=callingToday();date.disabled=locked;
  if(running&&batch.start_after){const saved=callingDateTime(batch.start_after*1000);date.value=saved.date;time.value=saved.time;mode.value='scheduled';scheduleDirty=false;}
  if(!admin){mode.value='scheduled';time.value=running&&batch.start_after?callingDateTime(batch.start_after*1000).time:defaultTime;}
  else if(!scheduleDirty&&!batch?.start_after)time.value=defaultTime;
  mode.disabled=locked||!admin;time.disabled=locked||!admin||mode.value==='now';
  $('start-mode-field').classList.toggle('hidden',!admin);$('calling-time-field').classList.toggle('hidden',!admin);
  $('staff-time-display').classList.toggle('hidden',admin);
  $('staff-time-value').textContent=new Date('2000-01-01T'+time.value+':00+03:00').toLocaleTimeString(language==='ar'?'ar-SA':'en-US',{timeZone:'Asia/Riyadh',hour:'numeric',minute:'2-digit'});
  $('staff-schedule-settings').classList.toggle('hidden',!admin);$('staff-schedule-settings').hidden=!admin;
  if(!staffTimeDirty)$('staff-call-time').value=defaultTime;
  $('staff-call-time').disabled=busy||!admin;$('staff-call-time-save').disabled=busy||!admin;
  const saved=Boolean(batch?.start_after)&&(running||!scheduleDirty);
  const stamp=saved?batch.start_after*1000:selectedCallStart();
  const status=running?(batch.waiting_for_start?'waiting':'running'):batch?.state==='complete'||batch?.state==='archived'?'complete':saved&&batch?.state==='paused'?'paused':'draft';
  const labels={waiting:'scheduleWaiting',running:'scheduleRunning',complete:'scheduleComplete',paused:'schedulePaused',draft:'scheduleDraft'};
  $('schedule-summary').dataset.state=status;
  $('schedule-status').textContent=t(labels[status]);
  $('schedule-when').textContent=Number.isFinite(stamp)?new Date(stamp).toLocaleString(language==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh',weekday:'long',day:'numeric',month:'long',year:'numeric',hour:'numeric',minute:'2-digit',hour12:true}):t('invalid_start_time');
  $('schedule-hint').textContent=t(status==='draft'?(stamp<=Date.now()?'scheduleNowHint':'scheduleDraftHint'):labels[status]+'Hint');
}
['list-approved','audio-reviewed'].forEach(id=>$(id).addEventListener('change',controls));
$('report-file').addEventListener('change',()=>{$('filename').textContent=$('report-file').files[0]?.name || 'XLS / XLSX';controls();});
$('next-action')?.addEventListener('click',()=>navigateTo($('next-action').getAttribute('href')));
$('upload-toggle')?.addEventListener('click',()=>setUploadOpen(!uploadOpen));
$('upload-form').addEventListener('submit',event=>{event.preventDefault();action(async()=>{
  const file=$('report-file').files[0];if(!file)return;if(file.size>10*1024*1024)throw new Error('workbook_too_large');
  const form=new FormData();form.append('file',file);const data=await api('/api/imports',{method:'POST',body:form});batch=data.batch;
  setUploadOpen(false);openWorkspace('#review');
  lastRevision='';audioKey='';resultsKey='';message('imported');
});});
function renderBatch() {
  $('empty').classList.toggle('hidden',Boolean(batch));$('batch-content').classList.toggle('hidden',!batch);
  $('calling-empty')?.classList.toggle('hidden',Boolean(batch));$('calling-content')?.classList.toggle('hidden',!batch);
  $('export-link').classList.toggle('hidden',!batch);
  $('call-task-context')?.classList.toggle('hidden',batch?.kind!=='call_task');
  if(!batch){if(overview&&!reportOptions().length)setUploadOpen(true);controls();return;}
  if(batch.kind!=='call_task')sessionStorage.setItem('appointment-selected-report',batch.id);
  if(filterBatchId!==batch.id){resetFilters();if(!(batch.counts.available??batch.counts.eligible))$('row-filter').value='all';filterBatchId=batch.id;selectionFeedback=null;}
  if(batch.kind==='call_task'){
    $('call-task-title').textContent=t('task_'+batch.task_type)+' · '+(batch.rows[0]?.patient_name||'');
    $('call-task-report').textContent=batch.parent_report?.filename||'';
    $('call-task-summary').replaceChildren(activityContent(batch.rows[0]));
  }
  $('calling')?.classList.toggle('hidden',batch.kind==='call_task'&&!batch.counts.eligible);
  renderSelectionFeedback();
  refreshFilterOptions();
  const revision=batch.id+':'+batch.revision;
  if(lastRevision!==revision){$('list-approved').checked=false;$('audio-reviewed').checked=false;lastRevision=revision;audioKey='';resultsKey='';}
  $('batch-name').textContent=batch.filename||t('reviewTitle');
  $('eligible-summary').textContent=(batch.counts.available??batch.counts.eligible)?t('selectedCount',{n:batch.counts.eligible,total:batch.counts.available??batch.counts.eligible}):t('reportActivitySummary',{n:batch.counts.patients,followup:batch.counts.followup});
  $('batch-date').textContent=t('reportDates')+': '+(batch.report_dates.join(', ')||'—');
  $('target-date').textContent=batch.report_dates.join(', ')||'—';
  $('batch-state').textContent=t(batch.waiting_for_start?'scheduleWaiting':batch.state);
  const error=batch.error;
  $('batch-warning').textContent=t(error||'');$('batch-warning').classList.toggle('hidden',!error);
  for(const key of ['patients','eligible','excluded','called','followup'])$('count-'+key).textContent=batch.counts[key];
  $('export-link').href='/api/batches/'+batch.id+'/export';
  $('audio-progress').textContent=t('audioCount',{n:batch.counts.audio_ready,total:batch.counts.eligible});
  $('call-progress').textContent=t('callProgress',{n:batch.counts.active||0,pending:batch.counts.eligible});
  const blockers=$('selection-blockers');
  let blocker='';
  if(!batch.counts.eligible)blocker=(batch.counts.available||0)>0?'noSelection':'no_eligible';
  else blocker=batch.rows.find(r=>r.selected&&!r.reasons.length&&!r.call_id&&r.script_error)?.script_error||'';
  blockers.textContent=blocker?t(blocker):'';
  blockers.className=blocker?'notice warning':'hidden';
  if(!document.activeElement?.closest('#appointment-rows'))renderRows();
  renderAudio();renderResults();controls();
}
function filteredAppointments() {
  if(!batch || !appointmentFilters)return [];
  return appointmentFilters.filterAppointments(batch.rows,{
    eligibility:$('row-filter').value,status:$('status-filter').value,doctor:$('doctor-filter').value,
    phone:$('phone-filter').value,search:$('appointment-search').value
  });
}
function addListPager(name, container, render, size=10) {
  const bar=el('div',undefined,'pagination list-pager');bar.id=name+'-pager';
  const previous=el('button',t('previousPage'),'quiet'),count=el('span',undefined,'small'),next=el('button',t('nextPage'),'quiet');
  previous.id=name+'-previous';next.id=name+'-next';count.id=name+'-page-count';count.setAttribute('role','status');
  previous.type=next.type='button';previous.dataset.i18n='previousPage';next.dataset.i18n='nextPage';
  for(const [button,direction] of [[previous,-1],[next,1]])button.addEventListener('click',()=>{
    if(busy)return;
    if(name==='audio')$('audio-list').querySelectorAll('audio').forEach(player=>player.pause());
    listPages[name].offset=Math.max(0,listPages[name].offset+direction*size);button.blur();render();
  });
  bar.append(previous,count,next);container.append(bar);
}
function pageRows(name, rows, key, size=10) {
  const page=listPages[name];if(page.key!==key){page.offset=0;page.key=key;}
  page.offset=Math.min(page.offset,Math.max(0,Math.floor((rows.length-1)/size)*size));
  const visible=rows.slice(page.offset,page.offset+size);
  $(name+'-pager').hidden=rows.length<=size;
  $(name+'-previous').disabled=busy||page.offset===0;
  $(name+'-next').disabled=busy||page.offset+size>=rows.length;
  $(name+'-page-count').textContent=(rows.length?page.offset+1:0)+'–'+(page.offset+visible.length)+' / '+rows.length;
  return visible;
}
function renderRows() {
  if(!batch || !appointmentFilters)return;
  const rows=filteredAppointments();
  $('filter-count').textContent=t('matchingRows',{n:rows.length,total:batch.rows.length});
  $('filter-empty').classList.toggle('hidden',rows.length!==0);
  const filtered=['status-filter','doctor-filter','phone-filter','appointment-search'].some(id=>$(id).value)||$('row-filter').value!=='eligible';
  $('clear-filters')?.classList.toggle('hidden',!filtered);
  const extra=Boolean($('status-filter').value||$('phone-filter').value);
  $('filter-toggle')?.classList.toggle('has-filters',extra);syncChoices();
  const opened=new Set([...$('appointment-rows').querySelectorAll('details[open]')].map(node=>node.dataset.appointment));
  const pageKey=JSON.stringify([batch.id,...['row-filter','status-filter','doctor-filter','phone-filter','appointment-search'].map(id=>$(id).value)]);
  const visible=pageRows('appointments',rows,pageKey);
  $('appointment-rows').replaceChildren(...visible.map(r=>{
    const include=el('td'),check=el('input');check.type='checkbox';check.className='include-checkbox';
    check.checked=r.selected!==0&&!r.reasons.length&&!r.call_id;
    check.disabled=busy||Boolean(r.call_id)||Boolean(r.reasons.length)||batch.state==='archived'||batch.state==='running';
    check.setAttribute('aria-label',t('includeAppointment')+' '+(r.patient_name||r.row));
    check.addEventListener('change',()=>changeSelection({mode:'row',row_id:r.id,selected:check.checked}));include.append(check);
    const tr=el('tr'), name=el('td'),patient=el('button',r.patient_name||t('noName'),'patient-name');patient.type='button';
    name.append(patient,el('small',t('fileNumber')+': '+(r.file_number||'—')));
    const time=el('td');time.append(el('bdi',(r.date||'—')+' · '+(r.time||'—')));
    const phone=el('td');phone.append(el('bdi',r.phone||'—'));if(r.phone_source==='notes')phone.append(el('small',t('fromNotes')));
    const lang=el('td'), languageButton=el('button',r.language==='ar'?'العربية':'English','language-choice');languageButton.type='button';
    const nextLanguage=r.language==='ar'?'en':'ar';
    languageButton.setAttribute('aria-label',t('switchLanguage',{name:r.patient_name||r.row,language:nextLanguage==='ar'?'العربية':'English'}));
    languageButton.disabled=busy||Boolean(r.call_id)||batch.state==='archived'||Boolean(r.reasons.length)||batch.state==='running';
    languageButton.addEventListener('click',()=>action(async()=>{await post('/api/appointments/'+r.id+'/language',{language:nextLanguage});$('audio-reviewed').checked=false;languageButton.blur();}));lang.append(languageButton);
    const eligibility=el('div');if(r.reasons.length)r.reasons.forEach(reason=>eligibility.append(el('div',t(reason))));else eligibility.append(el('span',t(r.call_id?'submitted':r.selected===0?'excludedByStaff':'selectedAppointments'),'pill'));
    const key=appointmentFilters.statusKey(r.status);
    const status=key==='unconfirmed'?t('statusUnconfirmed'):key==='confirmed'?t('statusConfirmed'):(r.status||'—');
    if(key&&key!=='unconfirmed')eligibility.append(el('small',status));
    const activity=el('td',undefined,'appointment-activity');
    const latest=r.activity?.latest_call,confirmation=pendingConfirmationRequest(r);
    if(confirmation)activity.append(confirmationBadge(confirmation,true),el('small',t('confirmationRequest')));
    else if(latest||r.activity?.staff_confirmation)activity.append(el('span',t(r.activity?.staff_confirmation?'staffConfirmed':latest.patient_response),'pill'));
    else activity.append(eligibility);
    const next=r.activity?.upcoming?.[0];
    if(next)activity.append(el('p',t('task_'+next.retry_kind)+(next.due?' · '+riyadhTime(next.due):''),'small'));
    const details=el('details');details.dataset.appointment=r.id;details.open=opened.has(r.id);details.append(el('summary',t('activityDetails')),activityContent(r));activity.append(details);
    patient.setAttribute('aria-expanded',String(details.open));patient.addEventListener('click',()=>{details.open=!details.open;patient.setAttribute('aria-expanded',String(details.open));});
    details.addEventListener('toggle',()=>patient.setAttribute('aria-expanded',String(details.open)));
    tr.append(include,name,el('td',r.doctor||'—'),time,phone,lang,activity);return tr;
  }));
}
function riyadhTime(timestamp){return new Date(timestamp*1000).toLocaleString(language==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'});}
function latestConfirmationRequest(row){
  return (row.activity?.reminders||[]).filter(reminder=>reminder.purpose==='waiting_answer')
    .reduce((latest,reminder)=>!latest||reminder.created>=latest.created?reminder:latest,null);
}
function pendingConfirmationRequest(row){
  const activity=row.activity,receipt=activity?.staff_confirmation||row.call?.whatsapp?.staff_confirmation;
  if((activity?.latest_call||row.call)?.patient_response!=='NO_RESPONSE'||row.followup_done||activity?.needs_followup===false||
    (receipt&&!receipt.superseded_by&&receipt.source))return null;
  return latestConfirmationRequest(row);
}
function confirmationBadge(reminder,awaitingReply=false){
  const delivery=reminder.delivery_status;
  let key='confirmationBlocked',tone='problem';
  if(reminder.state==='failed'||delivery==='failed')key='confirmationFailed';
  else if(reminder.state==='accepted'){
    key={sent:'confirmationSent',delivered:'confirmationDelivered',seen:'confirmationRead'}[delivery]||'confirmationAccepted';
    tone=['sent','delivered','seen'].includes(delivery)?'waiting':'pending';
  }else if(reminder.state==='scheduled'){key='confirmationQueued';tone='pending';}
  else if(reminder.state==='submitting'){key='confirmationSending';tone='pending';}
  else if(reminder.state==='uncertain')key='confirmationUncertain';
  else if(reminder.state==='expired')key='confirmationExpired';
  else if(reminder.state==='cancelled'){key='confirmationCancelled';tone='inactive';}
  const label=t(key)+(awaitingReply&&tone==='waiting'?' · '+t('confirmationAwaitingReply'):'');
  return el('span',label,'pill confirmation-status '+tone);
}
function activityContent(row, inHistory=false){
  const body=el('div',undefined,'activity-body'),activity=row?.activity;
  if(!activity){body.append(el('p',t('notCalledYet'),'small'));return body;}
  if(activity.latest_call&&(!inHistory||latestConfirmationRequest(row)))body.append(el('p',t('latestResult')+': '+t(activity.latest_call.patient_response)+' · '+riyadhTime(activity.latest_call.created),'small'));
  if(activity.staff_confirmation&&window.staffConfirmationLabel)body.append(el('p',window.staffConfirmationLabel(activity.staff_confirmation),'small'));
  if(activity.staff_confirmation?.note)body.append(el('p',activity.staff_confirmation.note,'small'));
  body.append(el('strong',t('upcomingActions')));
  if(!activity.upcoming.length)body.append(el('p',t('noUpcomingActions'),'small'));
  activity.upcoming.forEach(task=>{
    const card=el('div',undefined,'activity-action');card.append(el('p',t('task_'+task.retry_kind)+' · '+t(task.state),'small'));
    if(task.due)card.append(el('p',riyadhTime(task.due),'small'));
    if(task.batch_id){const review=el('button',t('reviewCallTask'),'quiet');review.type='button';review.addEventListener('click',()=>{review.blur();selectBatch(task.batch_id,'#audio');});card.append(review);}
    if(task.saturday_plan_id||task.retry_root_id){const cancel=el('button',t(task.saturday_plan_id?'cancelExtraCall':'cancelRetry'),'quiet');cancel.type='button';
      cancel.addEventListener('click',()=>action(async()=>{await post(task.saturday_plan_id?'/api/saturday-calls/'+task.saturday_plan_id+'/cancel':'/api/workflow/retries/cancel',task.saturday_plan_id?{}:{root_id:task.retry_root_id});cancel.blur();}));card.append(cancel);}
    body.append(card);
  });
  activity.reminders.forEach(reminder=>{
    if(reminder.purpose!=='waiting_answer'){
      body.append(el('p','WhatsApp · '+(window.whatsappReminderLabel?.(reminder)||t(reminder.state))+' · '+riyadhTime(reminder.due),'small'));return;
    }
    const card=el('div',undefined,'confirmation-request-card');
    card.append(el('strong',t('confirmationRequest')),confirmationBadge(reminder,reminder===pendingConfirmationRequest(row)));
    if(reminder.created)card.append(el('p',t('confirmationCreated')+': '+riyadhTime(reminder.created),'small'));
    if(row.appointment_id&&window.refreshWhatsappReminders){
      const view=el('button',t('viewConfirmationMessage'),'quiet');view.type='button';
      view.addEventListener('click',async()=>{view.blur();try{await window.refreshWhatsappReminders(row.appointment_id);openWorkspace('#whatsapp-reminders');}catch(error){message(error.message,true);}});
      card.append(view);
    }
    body.append(card);
  });
  if(activity.attempt_count)body.append(el('p',t('attemptCount',{n:activity.attempt_count}),'small'));
  if(activity.attempt_count&&!inHistory){
    const followup=el('button',t('followupAppointment'),'secondary');followup.type='button';followup.disabled=staffConfirmationDrafts.size>0;
    followup.addEventListener('click',()=>{followup.blur();showPatientHistory(row);});body.append(followup);}
  return body;
}
async function showPatientHistory(row){
  if(staffConfirmationDrafts.size)return;
  historyAppointment=row.appointment_id;historyPatientName=row.patient_name||row.phone;historyOffset=0;
  $('history-report').value='';$('history-doctor').value='';$('history-attention').value='';resultsKey='';
  historySearch='';$('history-search').value='';
  await refreshHistory();openWorkspace('#results');
}
$('row-filter').addEventListener('change',renderRows);
function setupFilters() {
  const display=el('select');display.id='history-display';
  for(const [value,key] of [['appointments','patientSummary'],['attempts','everyAttempt']]){const option=el('option',t(key));option.value=value;option.dataset.i18n=key;display.append(option);}
  const displayLabel=el('label'),displayCaption=el('span',t('historyDisplay'));displayCaption.dataset.i18n='historyDisplay';displayLabel.append(displayCaption,display);$('history-toolbar').append(displayLabel);
  display.addEventListener('change',()=>{historyOffset=0;resultsKey='';refreshHistory().catch(e=>message(e.message,true));});
  const focus=el('div',undefined,'patient-focus hidden');focus.id='history-patient-focus';
  const focusName=el('strong');focusName.id='history-patient-name';
  const clearPatient=el('button',t('allAppointmentsAgain'),'quiet');clearPatient.type='button';clearPatient.dataset.i18n='allAppointmentsAgain';
  clearPatient.addEventListener('click',()=>{if(staffConfirmationDrafts.size)return;historyAppointment='';historyPatientName='';historyOffset=0;refreshHistory().catch(e=>message(e.message,true));});
  focus.append(focusName,clearPatient);$('history-toolbar').after(focus);
  const attention=el('select');attention.id='history-attention';
  for(const [value,key] of [['','allResults'],['1','needsAttention']]){const option=el('option',t(key));option.value=value;option.dataset.i18n=key;attention.append(option);}
  $('history-toolbar').prepend(attention);choiceButtons(attention,'resultsTitle');
  attention.addEventListener('change',()=>{historyOffset=0;refreshHistory().catch(e=>message(e.message,true));});

  const startLabel=el('label',undefined,'hidden'),startCaption=el('span',t('scheduleMode'));startCaption.dataset.i18n='scheduleMode';startLabel.id='start-mode-field';
  const startSelect=el('select');startSelect.id='start-mode';
  for(const [value,key] of [['scheduled','scheduleCalls'],['now','startNow']]){const option=el('option',t(key));option.value=value;option.dataset.i18n=key;startSelect.append(option);}
  startSelect.value='scheduled';startLabel.append(startCaption,startSelect);$('call-schedule').append(startLabel);choiceButtons(startSelect,'scheduleMode');
  const dateLabel=el('label'),dateCaption=el('span',t('callingDate'));dateCaption.dataset.i18n='callingDate';
  const callingDate=el('input');callingDate.id='calling-date';callingDate.type='date';callingDate.required=true;
  const today=callingToday();callingDate.value=today;callingDate.min=today;
  dateLabel.append(dateCaption,callingDate);$('call-schedule').append(dateLabel);
  const timeLabel=el('label',undefined,'hidden'),timeCaption=el('span',t('startTime'));timeLabel.id='calling-time-field';timeCaption.dataset.i18n='startTime';
  const callTime=el('input');callTime.id='calling-time';callTime.type='time';callTime.step='60';callTime.value='13:00';callTime.dir='ltr';callTime.required=true;
  timeLabel.append(timeCaption,callTime);$('call-schedule').append(timeLabel);
  const fixed=el('div',undefined,'staff-fixed-time');fixed.id='staff-time-display';
  const fixedCaption=el('span',t('startTime'));fixedCaption.dataset.i18n='startTime';const fixedValue=el('strong');fixedValue.id='staff-time-value';
  const fixedHint=el('small',t('staffTimeManaged'));fixedHint.dataset.i18n='staffTimeManaged';fixed.append(fixedCaption,fixedValue,fixedHint);$('call-schedule').append(fixed);
  startSelect.addEventListener('change',()=>{scheduleDirty=true;if(startSelect.value==='now')callingDate.value=callingToday();controls();});
  callingDate.addEventListener('change',()=>{scheduleDirty=true;if(callingDate.value!==callingToday())startSelect.value='scheduled';controls();});
  callTime.addEventListener('input',()=>{scheduleDirty=true;controls();});
  $('staff-call-time').addEventListener('input',()=>{staffTimeDirty=true;});
  $('staff-schedule-form').addEventListener('submit',event=>{event.preventDefault();if(overview?.user?.role!=='admin')return;
    return action(async()=>{const data=await post('/api/workflow/call-schedule',{staff_call_time:$('staff-call-time').value});overview.staff_call_time=data.staff_call_time;staffTimeDirty=false;renderCallSchedule();message('staffCallTimeSaved');},{refreshAfter:false});});

  const rule=el('label',undefined,'hidden'),ruleTitle=el('span',t('retryCount'));ruleTitle.dataset.i18n='retryCount';
  rule.id='retry-rule';rule.hidden=true;$('call-options').classList.add('retries-disabled');
  const retryLimit=el('select');retryLimit.id='retry-limit';
  for(const value of [0,1,2,3]){const option=el('option',String(value));option.value=String(value);retryLimit.append(option);}
  retryLimit.value='0';retryLimit.disabled=true;rule.append(ruleTitle,retryLimit);$('call-options').append(rule);choiceButtons(retryLimit,'retryCount');
  retryLimit.addEventListener('change',()=>{
    if(overview?.automatic_retries_enabled!==true){retryLimit.value='0';syncChoices();return;}
    return action(async()=>{await post('/api/workflow/retry-rule',{max_retries:Number(retryLimit.value)});retryLimit.blur();});
  });

  const callOptions=el('label',undefined,'call-limit-label'),callCaption=el('span',t('simultaneousCalls'));callCaption.dataset.i18n='simultaneousCalls';
  const callLimit=el('select');callLimit.id='call-limit';
  for(const value of [0,1,5,10,20,50]){const option=el('option',value===0?t('allCalls'):String(value));option.value=String(value);if(value===0)option.dataset.i18n='allCalls';callLimit.append(option);}
  callOptions.append(callCaption,callLimit);$('call-options').append(callOptions);
  callLimit.addEventListener('change',()=>action(async()=>{await post('/api/workflow/calling',{max_active_calls:Number(callLimit.value)});callLimit.blur();}));

  const retrySection=el('details',undefined,'work-section hidden');retrySection.id='scheduled-retries';
  const retryHeading=el('summary'),retryTitle=el('strong',t('scheduledRetries'));retryTitle.dataset.i18n='scheduledRetries';
  const cancelAll=el('button',t('cancelRetries'),'quiet');cancelAll.type='button';cancelAll.dataset.i18n='cancelRetries';
  cancelAll.addEventListener('click',()=>action(async()=>{await post('/api/workflow/retries/cancel');}));
  retryHeading.append(retryTitle);const retryList=el('div');retryList.id='retry-plan-list';
  retrySection.append(retryHeading,cancelAll);addListPager('retries',retrySection,()=>{retryPlansKey='';renderRetryPlans();});retrySection.append(retryList);$('results').before(retrySection);
  const audioPager=el('div');$('audio-list').before(audioPager);addListPager('audio',audioPager,renderAudio,5);

  const heading=document.querySelector('#review .section-heading');
  const selectedOption=el('option',t('selectedAppointments'));selectedOption.value='selected';selectedOption.dataset.i18n='selectedAppointments';$('row-filter').append(selectedOption);
  const filters=el('div',undefined,'review-tools');heading.after(filters);
  filters.append($('row-filter'));choiceButtons($('row-filter'),'eligibility');
  const bar=el('div',undefined,'appointment-filters');filters.append(bar);
  const field=(container,key,input)=>{const label=el('label');const caption=el('span',t(key));caption.dataset.i18n=key;label.append(caption,input);container.append(label);return label;};
  const search=el('input');search.id='appointment-search';search.type='search';search.autocomplete='off';search.dir='auto';
  field(bar,'searchAppointments',search).className='filter-search';
  const doctor=el('select');doctor.id='doctor-filter';field(bar,'doctor',doctor);doctor.addEventListener('change',renderRows);
  const toggle=el('button',t('moreFilters'),'quiet');toggle.id='filter-toggle';toggle.type='button';toggle.dataset.i18n='moreFilters';toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-controls','more-filters');bar.append(toggle);
  const more=el('div',undefined,'more-filters hidden');more.id='more-filters';filters.append(more);
  toggle.addEventListener('click',()=>{const open=toggle.getAttribute('aria-expanded')!=='true';more.classList.toggle('hidden',!open);toggle.setAttribute('aria-expanded',String(open));toggle.dataset.i18n=open?'fewerFilters':'moreFilters';toggle.textContent=t(toggle.dataset.i18n);});
  for(const [id,key,options] of [
    ['status-filter','appointmentStatus',[['','allStatuses']]],
    ['phone-filter','phoneAvailability',[['','anyPhone'],['present','hasPhone'],['missing','noPhone']]]
  ]){
    const select=el('select');select.id=id;
    for(const [value,label] of options){const option=el('option',t(label));option.value=value;option.dataset.i18n=label;select.append(option);}
    field(more,key,select);select.addEventListener('change',renderRows);
  }
  const correction=el('p',t('correctionHint'),'small');correction.dataset.i18n='correctionHint';more.append(correction);
  const selectionActions=el('div',undefined,'selection-toolbar');filters.append(selectionActions);
  const count=el('span',undefined,'small');count.id='filter-count';count.setAttribute('role','status');count.setAttribute('aria-live','polite');selectionActions.append(count);
  for(const [id,key,mode] of [['auto-select','autoSelect','filtered'],['select-none','selectNone','none']]){
    const button=el('button',t(key),'quiet');button.id=id;button.type='button';button.dataset.i18n=key;
    button.addEventListener('click',()=>changeSelection(mode==='filtered'?
      {mode,row_ids:filteredAppointments().filter(row=>!row.reasons.length&&!row.call_id).map(row=>row.id)}:{mode}));selectionActions.append(button);
  }
  const clear=el('button',t('clearFilters'),'quiet');clear.id='clear-filters';clear.type='button';clear.dataset.i18n='clearFilters';
  clear.addEventListener('click',()=>{resetFilters();renderRows();});selectionActions.append(clear);
  const blocker=el('div');blocker.id='selection-blockers';blocker.setAttribute('role','status');filters.append(blocker);
  const selectionStatus=el('p',undefined,'hidden');selectionStatus.id='selection-status';selectionStatus.setAttribute('role','status');selectionStatus.setAttribute('aria-live','polite');filters.append(selectionStatus);
  addListPager('appointments',filters,renderRows);
  const empty=el('p',t('noFilterMatches'),'notice hidden');empty.id='filter-empty';empty.dataset.i18n='noFilterMatches';
  document.querySelector('#review .table-scroll').after(empty);
  const includeHeader=el('th',t('includeAppointment'));includeHeader.dataset.i18n='includeAppointment';document.querySelector('#review thead tr').prepend(includeHeader);
  search.addEventListener('input',renderRows);syncChoices();
}
function resetFilters() {
  $('row-filter').value='eligible';
  for(const id of ['status-filter','doctor-filter','phone-filter','appointment-search'])$(id).value='';
}
function refreshFilterOptions() {
  if(!appointmentFilters)return;
  const statuses=new Map();
  for(const row of batch.rows){
    const key=appointmentFilters.statusKey(row.status);if(!key)continue;
    statuses.set(key,key==='unconfirmed'?t('statusUnconfirmed'):key==='confirmed'?t('statusConfirmed'):row.status);
  }
  const doctors=[...new Set(batch.rows.map(r=>r.doctor).filter(Boolean))].sort((a,b)=>a.localeCompare(b,language));
  for(const [id,label,options] of [
    ['status-filter',t('allStatuses'),[...statuses].sort(([a],[b])=>a==='unconfirmed'?-1:b==='unconfirmed'?1:a.localeCompare(b))],
    ['doctor-filter',t('allDoctors'),doctors.map(name=>[name,name])]
  ]){
    const select=$(id),entries=[['',label],...options],signature=JSON.stringify(entries);
    // Polling must not replace an open dropdown or clear its current selection.
    if(select.dataset.options===signature)continue;
    const previous=select.value;
    select.replaceChildren(...entries.map(([value,text])=>{const option=el('option',text);option.value=value;return option;}));
    select.value=entries.some(([value])=>value===previous)?previous:'';select.dataset.options=signature;
  }
}
function renderAudio() {
  // Do not replace a playing recording during progress updates.
  if([...$('audio-list').querySelectorAll('audio')].some(a=>!a.paused))return;
  const allRows=batch.rows.filter(r=>batch.kind==='call_task'||(!batch.counts.eligible&&r.call_id)||(r.selected!==0&&!r.reasons.length&&!r.call_id));
  const rows=pageRows('audio',allRows,JSON.stringify([batch.id,allRows.map(r=>r.id)]),5);
  const key=JSON.stringify(rows.map(r=>[r.id,r.script,r.script_error,r.audio_state,r.preview_url,r.response_recordings]));
  if(key===audioKey)return;
  const open=new Set([...$('audio-list').querySelectorAll('details[open]')].map(n=>n.dataset.row));audioKey=key;
  $('audio-list').replaceChildren(...rows.map(r=>{
    const item=el('article',undefined,'audio-item');
    const heading=el('div',undefined,'result-heading');heading.append(el('strong',r.patient_name+' · '+r.time),el('span',t(r.audio_state),'pill'+(r.audio_state==='failed'?' bad':'')));item.append(heading);
    if(r.preview_url){const player=el('audio');player.controls=true;player.preload='none';player.src=r.preview_url;item.append(player);}
    if(r.script_error)item.append(el('p',t(r.script_error),'notice warning'));
    const details=el('details');details.dataset.row=r.id;details.open=open.has(r.id);details.append(el('summary',t('recordingDetails')));
    const script=el('p',r.script||'');script.dir=r.language==='ar'?'rtl':'ltr';details.append(script);
    if(r.response_recordings?.length){
      details.append(el('p',t('closingMessages'),'small'));
      r.response_recordings.forEach(recording=>{
        details.append(el('strong',t('response_'+recording.role)));
        const wording=el('p',recording.script);wording.dir=r.language==='ar'?'rtl':'ltr';details.append(wording);
        if(recording.url){const player=el('audio');player.controls=true;player.preload='none';player.src=recording.url;details.append(player);}
      });
    }
    item.append(details);
    return item;
  }));
}
$('prepare-button').addEventListener('click',()=>action(async()=>{await post('/api/batches/'+batch.id+'/prepare',{revision:batch.revision,approved:true});$('audio-reviewed').checked=false;message('preparingNotice');}));
$('start-button').addEventListener('click',()=>{
  if(!$('calling-date').reportValidity()||!$('calling-time').reportValidity())return;
  return action(async()=>{const startMode=overview?.user?.role==='admin'?$('start-mode').value:'scheduled';const payload={revision:batch.revision,reviewed:$('audio-reviewed').checked,max_retries:overview?.automatic_retries_enabled===true?Number($('retry-limit').value):0,start_mode:startMode,calling_date:$('calling-date').value,calling_time:$('calling-time').value};const data=await post('/api/batches/'+batch.id+'/start',payload);message(data.batch?.waiting_for_start?'scheduleSaved':'started');});
});
$('pause-button').addEventListener('click',()=>action(async()=>{await post('/api/batches/'+batch.id+'/pause');message('pausedNotice');}));
async function refreshHistory({poll=false}={}) {
  if(poll&&historyInFlight)return;
  historyInFlight++;
  try {
    const requestId=++historyRequest,scope=$('history-report').value,doctor=$('history-doctor').value,search=historySearch;
    const attention=$('history-attention')?.value==='1';
    const view=$('history-display')?.value||'appointments';
    const patient=historyAppointment?'&appointment_id='+encodeURIComponent(historyAppointment):'';
    const data=await api('/api/workflow/history?offset='+historyOffset+'&limit=10&batch_id='+encodeURIComponent(scope)+'&view='+view+patient+(attention?'&attention=1':'')+(doctor?'&doctor='+encodeURIComponent(doctor):'')+(search?'&search='+encodeURIComponent(search):''));
    if(requestId!==historyRequest||scope!==$('history-report').value||doctor!==$('history-doctor').value||search!==historySearch)return;
    history=data;
    if(historyOffset && historyOffset>=data.total){historyOffset=0;return refreshHistory();}
    const query=[...(scope?['batch_id='+encodeURIComponent(scope)]:[]),...(attention?['attention=1']:[]),...(historyAppointment?['appointment_id='+encodeURIComponent(historyAppointment)]:[]),...(doctor?['doctor='+encodeURIComponent(doctor)]:[]),...(search?['search='+encodeURIComponent(search)]:[])].join('&');$('history-export-link').href='/api/workflow/history/export'+(query?'?'+query:'');
    renderResults();
  } finally {historyInFlight--;}
}
$('history-report').addEventListener('change',()=>{historyAppointment='';historyPatientName='';$('history-doctor').value='';historySearch='';$('history-search').value='';historyOffset=0;refreshHistory().catch(e=>message(e.message,true));});
$('history-doctor').addEventListener('change',()=>{historyOffset=0;return refreshHistory().catch(e=>message(e.message,true));});
function searchHistory(clear=false){
  if(staffConfirmationDrafts.size)return;
  if(clear)$('history-search').value='';
  historySearch=$('history-search').value.trim();historyAppointment='';historyPatientName='';historyOffset=0;
  return refreshHistory().catch(e=>message(e.message,true));
}
$('history-search-form').addEventListener('submit',event=>{event.preventDefault();return searchHistory();});
$('history-search-clear').addEventListener('click',()=>searchHistory(true));
for(const [id,direction] of [['history-prev',-1],['history-next',1]]){
  $(id).addEventListener('click',()=>{historyOffset=Math.max(0,historyOffset+direction*history.limit);refreshHistory().catch(e=>message(e.message,true));});
}
function renderRetryPlans() {
  if(!$('scheduled-retries'))return;
  const plans=overview?.retry_plans||[];
  $('scheduled-retries').classList.toggle('hidden',!plans.length);
  const key=JSON.stringify(plans);if(key===retryPlansKey)return;retryPlansKey=key;
  $('retry-plan-list').replaceChildren(...pageRows('retries',plans,'retries').map(p=>{
    const item=el('article',undefined,'result-item');item.append(el('strong',p.patient_name));
    const states={watching:'retryWatching',scheduled:'retryScheduled',queued:'retryQueued',paused:'retryPaused'};
    item.append(el('p',t(states[p.state])+' · '+t('retryProgress',{n:p.attempts,total:p.max_retries}),'small'));
    if(p.due)item.append(el('p',t('nextRetry')+': '+new Date(p.due*1000).toLocaleString(language==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'}),'small'));
    if(p.reason)item.append(el('p',t(p.reason),'small'));
    if(p.pending_batch_id && p.state==='paused'){const open=el('button',t('showBatch'),'quiet');open.type='button';open.addEventListener('click',()=>{open.blur();selectBatch(p.pending_batch_id,'#audio');});item.append(open);}
    const cancel=el('button',t('cancelRetry'),'quiet');cancel.type='button';cancel.addEventListener('click',()=>action(async()=>{await post('/api/workflow/retries/cancel',{root_id:p.root_id});}));item.append(cancel);return item;
  }));
}
function renderResults() {
  const rows=history.rows;
  const doctorSelect=$('history-doctor'),selectedDoctor=doctorSelect.value;
  const doctors=[...new Set([...(history.doctors||[]),...(selectedDoctor?[selectedDoctor]:[])])].sort((a,b)=>a.localeCompare(b,language));
  const doctorOptions=[['',t('allDoctors')],...doctors.map(name=>[name,name])],doctorSignature=JSON.stringify(doctorOptions);
  if(doctorSelect.dataset.options!==doctorSignature){
    doctorSelect.replaceChildren(...doctorOptions.map(([value,label])=>{const option=el('option',label);option.value=value;return option;}));
    doctorSelect.value=selectedDoctor;doctorSelect.dataset.options=doctorSignature;
  }
  doctorSelect.disabled=staffConfirmationDrafts.size>0;
  for(const id of ['history-search','history-search-submit','history-search-clear'])$(id).disabled=staffConfirmationDrafts.size>0;
  $('history-prev').disabled=staffConfirmationDrafts.size>0||history.offset===0;
  $('history-next').disabled=staffConfirmationDrafts.size>0||history.offset+rows.length>=history.total;
  $('history-report').disabled=staffConfirmationDrafts.size>0;
  if($('history-attention'))$('history-attention').disabled=staffConfirmationDrafts.size>0;
  if($('history-display'))$('history-display').disabled=staffConfirmationDrafts.size>0;
  $('history-patient-focus')?.classList.toggle('hidden',!historyAppointment);
  if($('history-patient-name'))$('history-patient-name').textContent=historyPatientName;
  $('history-count').textContent=t($('history-display')?.value==='appointments'?'appointmentHistoryCount':'historyCount',{from:rows.length?history.offset+1:0,to:history.offset+rows.length,total:history.total});
  const key=JSON.stringify([overview?.admin_unlocked,rows.map(r=>[r.id,r.call,r.attempts,r.activity,r.can_callback,r.can_admin_retry,r.retry_batch_id,r.followup_done,r.followup_note,r.reconciled,r.staff_confirmation_action])]);
  if(staffConfirmationDrafts.size||key===resultsKey||document.activeElement?.closest('#result-list'))return;resultsKey=key;
  if(!rows.length){$('result-list').replaceChildren(el('p',t('noResults'),'subtle'));return;}
  const open=new Set([...$('result-list').querySelectorAll('details[open][data-call]')].map(node=>node.dataset.call));
  $('result-list').replaceChildren(...rows.map(r=>{
    const row=el('article',undefined,'result-item'),head=el('div',undefined,'result-heading'),identity=el('div');
    identity.append(el('strong',r.patient_name||r.phone),el('p',[r.doctor,[r.date,r.time].filter(Boolean).join(' '),r.phone].filter(Boolean).join(' · '),'small'));
    const receipt=r.activity?.staff_confirmation||r.call.whatsapp?.staff_confirmation,staffConfirmed=receipt&&!receipt.superseded_by&&receipt.source;
    const attention=!staffConfirmed&&(r.needs_followup||r.call.status==='unknown');
    const confirmation=pendingConfirmationRequest(r);
    head.append(identity,confirmation?confirmationBadge(confirmation,true):el('span',t(staffConfirmed?'staffConfirmed':r.call.patient_response||'greetingTest'),'pill'+(attention?' bad':'')));row.append(head);
    if(confirmation){row.classList.add('has-confirmation-request');row.append(el('p',t('confirmationRequest'),'confirmation-request-summary'));}
    if(r.activity?.upcoming?.length){const next=r.activity.upcoming[0];row.append(el('p',t('task_'+next.retry_kind)+(next.due?' · '+riyadhTime(next.due):''),'small'));}
    const detail=el('details',undefined,'result-detail');detail.dataset.call=r.call.id;detail.open=open.has(r.call.id);detail.append(el('summary',t(attention?'openFollowup':'callDetails')));
    const item=el('div',undefined,'result-body');detail.append(item);row.append(detail);
    item.append(el('p',t(r.call.status==='submitted'?'submittedCall':r.call.status),'small'));
    item.append(el('p',t('calledAt')+': '+new Date(r.call.created*1000).toLocaleString(language==='ar'?'ar-SA':'en-GB')+' · '+r.phone,'small'));
    if(r.batch_id){const report=el('button',t('viewRecording'),'quiet');report.type='button';report.addEventListener('click',()=>{report.blur();selectBatch(r.batch_id,'#audio');});item.append(report);}
    else item.append(el('p',t('manualCall'),'small'));
    if(r.call.inquiry_id)item.append(el('bdi','Maqsam: '+r.call.inquiry_id));
    if(!r.activity&&r.call.whatsapp && window.whatsappReminderLabel)item.append(el('p','WhatsApp: '+window.whatsappReminderLabel(r.call.whatsapp)+' · '+new Date(r.call.whatsapp.due*1000).toLocaleString(language==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'}),'small'));
    if(!r.activity&&receipt?.source&&window.staffConfirmationLabel){item.append(el('p',window.staffConfirmationLabel(receipt),'small'));if(receipt.note)item.append(el('p',receipt.note,'small'));}
    if(r.activity)item.append(activityContent(r,true));
    if(r.staff_confirmation_action&&window.staffConfirmationEditor)item.append(window.staffConfirmationEditor({row:r,
      request:(path,body)=>body===undefined?api(path):post(path,body),
      onDirty:dirty=>{dirty?staffConfirmationDrafts.add(r.id):staffConfirmationDrafts.delete(r.id);renderResults();},
      onSaved:async()=>{resultsKey='';followupDrafts.delete(r.id);await refresh();await window.refreshWhatsappReminders?.(r.appointment_id);openWorkspace('#whatsapp-reminders');message('staffWhatsappScheduled');}
    }));
    if(r.attempts?.length){
      const history=el('details');history.append(el('summary',t('attemptHistory')));
      r.attempts.forEach((attempt,index)=>{
        const line=el('p',t('attemptLabel',{n:index+1})+' · '+t(attempt.call?.patient_response||'UNKNOWN'),'small');
        if(attempt.call?.created)line.append(document.createTextNode(' · '+new Date(attempt.call.created*1000).toLocaleString(language==='ar'?'ar-SA':'en-GB')));
        line.append(el('span',' · '+t('task_'+(attempt.retry_kind||'initial'))));
        if(attempt.retry_kind==='admin'&&attempt.retry_reason)line.append(el('span',' · '+attempt.retry_reason));
        if(attempt.followup_note)line.append(el('p',attempt.followup_note,'small'));
        const open=el('button',t('viewRecording'),'quiet');open.type='button';open.addEventListener('click',()=>{open.blur();selectBatch(attempt.batch_id,'#audio');});line.append(open);history.append(line);
      });item.append(history);
    }
    const retryActions=el('div',undefined,'action-row');
    if(r.retry_batch_id){const open=el('button',t('retryOpen'),'secondary');open.type='button';open.addEventListener('click',()=>{open.blur();selectBatch(r.retry_batch_id);});retryActions.append(open);}
    if(r.can_callback){const retry=el('button',t('callback'),'secondary');retry.type='button';retry.addEventListener('click',()=>requestRetry(r,'no_response','',retry));retryActions.append(retry);}
    if(r.can_admin_retry){
      if(overview.admin_unlocked){
        const form=el('form',undefined,'retry-form'),reason=el('input'),retry=el('button',t('adminRetry'),'secondary');
        reason.maxLength=500;reason.required=true;reason.placeholder=t('retryReason');reason.setAttribute('aria-label',t('retryReason'));retry.type='submit';form.append(reason,retry);
        form.addEventListener('submit',event=>{event.preventDefault();requestRetry(r,'admin',reason.value,retry);});retryActions.append(form);
      }
    }
    item.append(retryActions);
    if(r.id&&(r.needs_followup||r.call.status==='unknown')){
      const draft=followupDrafts.get(r.id);
      const form=el('form'),note=el('textarea');note.maxLength=1000;note.rows=2;note.value=draft?.note??r.followup_note??'';note.setAttribute('aria-label',t('staffNote'));note.placeholder=t('staffNote');
      const doneLabel=el('label',undefined,'check'),done=el('input');done.type='checkbox';done.checked=draft?.done??Boolean(r.followup_done);doneLabel.append(done,el('span',t('followupDone')));form.append(note,doneLabel);
      let reconciled=null;
      if(r.call.status==='unknown'&&!r.reconciled){const label=el('label',undefined,'check');reconciled=el('input');reconciled.type='checkbox';reconciled.checked=draft?.reconciled||false;label.append(reconciled,el('span',t('reconciled')));form.append(label);}
      const remember=()=>followupDrafts.set(r.id,{note:note.value,done:done.checked,reconciled:reconciled?.checked||false});
      note.addEventListener('input',remember);done.addEventListener('change',remember);reconciled?.addEventListener('change',remember);
      const save=el('button',t('saveFollowup'),'secondary');save.type='submit';form.append(save);
      form.addEventListener('submit',event=>{event.preventDefault();action(async()=>{await post('/api/appointments/'+r.id+'/followup',{note:note.value,done:done.checked,reconciled:reconciled?.checked||false});followupDrafts.delete(r.id);save.blur();document.activeElement?.blur();resultsKey='';message('saved');});});item.append(form);
    }
    return row;
  }));
}
function requestRetry(row,kind,reason,button){
  action(async()=>{
    const result=await post('/api/appointments/'+row.id+'/retry',{kind,reason,previous_call_id:row.call_id});
    button.blur();batchRequest++;batch=result.batch;lastRevision='';audioKey='';resultsKey='';$('audio-reviewed').checked=false;
    message('retryCreated');openWorkspace('#audio');
  });
}
function addAlias(source='',target='') {
  const row=el('div',undefined,'alias-row'),from=el('input'),to=el('input'),remove=el('button',t('remove'),'quiet');
  from.value=source;from.maxLength=200;from.dir='auto';from.setAttribute('aria-label',t('doctor'));to.value=target;to.maxLength=200;to.dir='ltr';to.setAttribute('aria-label','English doctor name');remove.type='button';remove.addEventListener('click',()=>row.remove());row.append(from,to,remove);$('doctor-aliases').append(row);
}
$('add-doctor').addEventListener('click',()=>addAlias());
function fillProfile() {
  const p=overview.profile;$('clinic-ar').value=p.clinic_ar;$('clinic-en').value=p.clinic_en;$('voice-ar').value=p.voice_ar;$('voice-en').value=p.voice_en;$('rate').value=p.rate;
  $('doctor-aliases').replaceChildren();Object.entries(p.doctor_english).forEach(([k,v])=>addAlias(k,v));
}
$('profile-form').addEventListener('submit',event=>{event.preventDefault();action(async()=>{
  const aliases={};for(const row of $('doctor-aliases').children){const [a,b]=row.querySelectorAll('input');if(!a.value.trim()&&!b.value.trim())continue;if(Object.hasOwn(aliases,a.value.trim()))throw new Error('invalid_doctor_names');aliases[a.value.trim()]=b.value.trim();}
  await post('/api/workflow/profile',{clinic_ar:$('clinic-ar').value,clinic_en:$('clinic-en').value,voice_ar:$('voice-ar').value,voice_en:$('voice-en').value,rate:Number($('rate').value),doctor_english:aliases});message('profileSaved');
});});
async function init() {
  try {appointmentFilters=await import('/static/appointment-filters.mjs');setupFilters();applyLanguage();navigateTo(location.hash);window.addEventListener('hashchange',()=>navigateTo(location.hash,true));csrf=(await api('/api/state')).csrf;await refresh();fillProfile();}
  catch(e){message(e.message,true);}
  setInterval(()=>refresh({poll:true}).catch(e=>message(e.message,true)),3000);
}
init();
