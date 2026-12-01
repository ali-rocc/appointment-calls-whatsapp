'use strict';
(() => {
  let language=localStorage.getItem('appointment-ui-language')||'ar';
  const words={
    'Unsaved changes':'تغييرات غير محفوظة','Ready to call':'جاهز للاتصال','Setup needed':'يلزم إكمال الإعداد',
    'Credentials entered':'بيانات الدخول محفوظة','Credentials needed':'يلزم إدخال بيانات الدخول',
    'No recording selected':'لم يتم اختيار تسجيل','Hosted MP3 recording':'تسجيل MP3 عبر رابط',
    'Ready to play when the call connects':'جاهز للتشغيل عند الرد على المكالمة',
    'Add a public app URL to make this file reachable':'أضف عنوان التطبيق العام في الربط للوصول إلى الملف',
    'Choose a recording in Recordings.':'اختر تسجيلاً من قسم التسجيلات.',
    'Sending your call request…':'جارٍ إرسال طلب المكالمة…','Save your setup changes before calling.':'احفظ تغييرات الإعداد قبل الاتصال.',
    'Complete Connection and choose a recording.':'أكمل الربط واختر تسجيلاً.',
    'Add a public app URL to receive appointment responses.':'أضف عنوان التطبيق العام لاستقبال ردود المواعيد.',
    'Upload all three closing messages, or turn them off and save setup.':'ارفع رسائل الرد الثلاث أو أوقفها واحفظ الإعداد.',
    'Preview the spoken menu and check the box above.':'استمع إلى القائمة الصوتية ثم حدد مربع المراجعة.',
    'Places a real call. No automatic redial; standard Maqsam charges apply.':'مكالمة حقيقية دون إعادة اتصال تلقائية. تنطبق رسوم مقسم المعتادة.',
    'Setup saved. You can now place a test call. Credentials will be checked by Maqsam when you call.':'تم حفظ الإعداد. يمكنك إجراء اختبار، ويتحقق مقسم من بيانات الدخول عند الاتصال.',
    'Setup saved. Add your recording and a reachable audio address to enable calling.':'تم حفظ الإعداد. أضف التسجيل وعنواناً عاماً للوصول إليه لتفعيل الاتصال.',
    'Choose a file smaller than 25 MB.':'اختر ملفاً أصغر من 25 ميغابايت.','Preparing your recording…':'جارٍ تجهيز التسجيل…',
    'Recording uploaded and converted to MP3. Use the player to preview it.':'تم رفع التسجيل وتحويله إلى MP3. استمع إليه قبل الاتصال.',
    'Choose your recording':'اختر التسجيل','Call request sent.':'تم إرسال طلب المكالمة.',
    'Submitting':'جارٍ الإرسال','Submitted':'تم الإرسال','Check Maqsam':'تحقق من مقسم','Rejected':'مرفوض','Calling':'جارٍ الاتصال','Connected':'تم الرد','Closing':'تشغيل رسالة الختام','Ended':'انتهت',
    'Greeting test':'اختبار ترحيب','Waiting for a response…':'بانتظار الرد…','No recording uploaded':'لم يتم رفع تسجيل',
    '1 · Attendance confirmed':'1 · تأكيد الحضور','2 · Rescheduling requested':'2 · طلب تغيير الموعد','3 · Appointment declined':'3 · اعتذار عن الحضور',
    'Invalid key · optional':'زر غير صحيح · اختياري','No response · optional':'عدم الرد · اختياري',
    'Generating your MP3… This can take up to a minute.':'جارٍ إنشاء MP3… قد يستغرق ذلك دقيقة.',
    'Audio ready. Listen, then use it for the selected part of your call.':'الصوت جاهز. استمع إليه ثم استخدمه للجزء المحدد من المكالمة.',
    'Audio generated from the earlier text. Generate again to include your latest edits.':'تم إنشاء الصوت من النص السابق. أعد الإنشاء لتضمين آخر تعديلاتك.',
    'Your generated MP3 is now the main recording. Preview it and check the menu review box before calling.':'تم اختيار MP3 كالتسجيل الرئيسي. استمع إليه وحدد مربع المراجعة قبل الاتصال.',
    'Generated response recording saved. Enable closing messages once all three are ready.':'تم حفظ تسجيل الرد. فعّل رسائل الرد بعد تجهيز الرسائل الثلاث.',
    'Recording assigned. No call has been placed.':'تم تعيين التسجيل. لم يتم إجراء أي مكالمة.',
    'Response recording saved.':'تم حفظ تسجيل الرد.',
    'Could not reach the app. Check Recent calls before retrying.':'تعذر الاتصال بالتطبيق. راجع المكالمات الأخيرة قبل المحاولة مجدداً.',
    'Submitting your test call…':'جارٍ إرسال المكالمة التجريبية…',
    'Save your changes in Connection or Recordings first.':'احفظ التغييرات في الربط أو التسجيلات أولاً.',
    'Complete Connection and the main recording.':'أكمل الربط والتسجيل الرئيسي.',
    'Save a public app URL in Connection to receive your keypress.':'احفظ عنوان التطبيق العام في الربط لاستقبال اختيارك.',
    'Upload all three closing recordings, or turn closing messages off and save.':'ارفع تسجيلات الرد الثلاث أو أوقف رسائل الرد واحفظ.',
    'Save your Karzoun connection in WhatsApp settings.':'احفظ ربط كرزون في إعدادات واتساب.',
    'Select and save an approved template in WhatsApp settings.':'اختر قالباً معتمداً واحفظه في إعدادات واتساب.',
    'Preview the recording, then check the review box.':'استمع إلى التسجيل ثم حدد مربع المراجعة.',
    'Ready: call → press 1 → WhatsApp to the same number.':'جاهز: مكالمة ← اضغط 1 ← رسالة واتساب للرقم نفسه.',
    ' — Maqsam must be able to open this without signing in.':' — يجب أن يتمكن مقسم من فتحه دون تسجيل دخول.',
    'Save a public app URL in Connection so Maqsam can access your recording.':'احفظ عنوان التطبيق العام في الربط لتمكين مقسم من الوصول إلى التسجيل.',
    'Create a recording and save a public app URL in Connection.':'أنشئ تسجيلاً واحفظ عنوان التطبيق العام في الربط.',
    'Call submitted. Answer and press 1.':'تم إرسال المكالمة. أجب واضغط 1.',
    'Waiting for you to answer and press 1.':'بانتظار الرد والضغط على 1.',
    'Confirmation received. Queued for immediate WhatsApp sending.':'تم استلام التأكيد. رسالة واتساب بانتظار الإرسال الفوري.',
    'Confirmation received. Submitting to Karzoun…':'تم استلام التأكيد. جارٍ الإرسال إلى كرزون…',
    'Karzoun is sending the WhatsApp message.':'كرزون يرسل رسالة واتساب.','Karzoun accepted the message.':'قبل كرزون الرسالة.',
    'WhatsApp message sent.':'تم إرسال رسالة واتساب.','WhatsApp message delivered.':'تم تسليم رسالة واتساب.','WhatsApp message read.':'تمت قراءة رسالة واتساب.',
    'No WhatsApp sent: the call ended without confirmation.':'لم تُرسل رسالة واتساب: انتهت المكالمة دون تأكيد.',
    'WhatsApp settings need review.':'يلزم مراجعة إعدادات واتساب.',
    'WhatsApp submission is uncertain. Check Karzoun before another test.':'حالة إرسال واتساب غير مؤكدة. تحقق من كرزون قبل اختبار آخر.',
    'WhatsApp delivery failed.':'فشل تسليم رسالة واتساب.',
    'Creating and selecting your test recording…':'جارٍ إنشاء التسجيل التجريبي واختياره…',
    'Recording created and selected. Listen, then check the review box.':'تم إنشاء التسجيل واختياره. استمع إليه ثم حدد مربع المراجعة.',
    'Recording created. Save the public URL in Connection, then preview and review the recording.':'تم إنشاء التسجيل. احفظ العنوان العام في الربط ثم استمع إلى التسجيل وراجعه.',
    'Checking the public recording URL…':'جارٍ فحص رابط التسجيل العام…',
    'Public recording URL responds with MP3 audio. Ready for the call test.':'رابط التسجيل العام يوفر صوت MP3. جاهز لاختبار المكالمة.',
    'Checking the public recording URL before calling…':'جارٍ فحص رابط التسجيل العام قبل الاتصال…'
  };
  window.setupText=text=>language==='ar'?(words[text]||text):text;
  window.setupCopy=(node,value)=>{node.dataset.setupCopy=String(value);node.textContent=window.setupText(String(value));};
  const recordings=new Set(['text-to-audio','recordings','response-audio']);
  const sections=new Set(['connection','call','call-whatsapp-test','history']);
  const aliases={'audio':'recordings','upload-panel':'recordings','url-panel':'recordings','speech-result':'text-to-audio'};
  function show(hash=location.hash,focus=false){
    let target=hash.replace(/^#/,'');target=aliases[target]||target;
    const section=recordings.has(target)?'recordings':sections.has(target)?target:'connection';
    document.querySelectorAll('[data-setup-panel]').forEach(node=>node.classList.toggle('hidden',node.dataset.setupPanel!==section));
    document.querySelectorAll('.settings-menu [data-setup-link]').forEach(node=>{
      if(node.dataset.setupLink===section)node.setAttribute('aria-current','location');else node.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-recording-panel]').forEach(node=>node.classList.toggle('hidden',node.dataset.recordingPanel!==target));
    document.querySelectorAll('[data-recording-link]').forEach(node=>{
      if(node.dataset.recordingLink===target)node.setAttribute('aria-current','location');else node.removeAttribute('aria-current');
    });
    if(focus)document.querySelector(`[data-setup-panel="${section}"] h2`)?.focus({preventScroll:true});
  }
  function translate(){
    document.documentElement.lang=language;document.documentElement.dir=language==='ar'?'rtl':'ltr';
    document.querySelectorAll('.brand-logo').forEach(logo=>{
      logo.setAttribute('src',language==='ar'?'/static/appointment-calls-logo-ar.svg':'/static/appointment-calls-logo.svg');
      logo.setAttribute('alt',language==='ar'?'اتصالات المواعيد':'Appointment Calls');
    });
    document.querySelector('link[rel="icon"]')?.setAttribute('href',language==='ar'?'/static/appointment-calls-icon-ar.svg':'/static/appointment-calls-icon.svg');
    document.title=language==='ar'?'ربط المكالمات · اتصالات المواعيد':'Call connection · Appointment Calls';
    document.querySelectorAll('[data-ar]').forEach(node=>{
      node.dataset.en??=node.textContent;node.textContent=language==='ar'?node.dataset.ar:node.dataset.en;
    });
    document.querySelectorAll('[data-setup-copy]').forEach(node=>node.textContent=window.setupText(node.dataset.setupCopy));
    document.getElementById('language-toggle').textContent=language==='ar'?'English':'العربية';
  }
  for(const selector of ['[data-setup-link]','[data-recording-link]'])document.querySelectorAll(selector).forEach(node=>node.addEventListener('click',()=>show(node.getAttribute('href'),true)));
  window.addEventListener('hashchange',()=>show(location.hash,true));
  document.getElementById('settings-form').addEventListener('invalid',()=>show('#connection',true),true);
  document.getElementById('language-toggle').addEventListener('click',()=>{language=language==='ar'?'en':'ar';localStorage.setItem('appointment-ui-language',language);translate();});
  translate();show();
})();
