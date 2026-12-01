'use strict';
(() => {
  const $ = id => document.getElementById(id);
  if (!$('manual-form')) return;
  const words = {
    title:['إضافة موعد إلى جدولة واتساب','Add an appointment to WhatsApp scheduling'],
    hint:['أدخل بيانات الموعد وراجع قالب maqsam. تُرسل الرسالة تلقائياً من ١٢ ظهراً في يوم الموعد، أو يوم الجمعة لمواعيد السبت، وحتى ٥ مساءً بتوقيت السعودية.','Enter appointment details and preview the maqsam template. Automatic sending starts at noon on the appointment day, or Friday for Saturday appointments, until 5 PM Riyadh time.'],
    patient:['اسم المريض','Patient name'], phone:['رقم الجوال','Phone number'], doctor:['الطبيب','Doctor'],
    date:['تاريخ الموعد','Appointment date'], time:['وقت الموعد','Appointment time'], template:['القالب المحفوظ','Saved template'],
    preview:['معاينة الرسالة والجدولة','Preview message and schedule'], new:['موعد جديد','New appointment'], send:['إضافة إلى الجدولة','Add to scheduler'],
    reviewed:['راجعت رقم الجوال وبيانات الموعد ونص الرسالة','I checked the phone number, appointment details and message'],
    history:['المواعيد المضافة وسجل الرسائل السابق','Added appointments and previous message history'],
    previous:['السابق','Previous'], next:['التالي','Next'], refresh:['تحديث','Refresh'],
    choose:['اختر الطبيب','Choose a doctor'], noTemplate:['لا يوجد قالب maqsam محفوظ','No saved maqsam template'],
    noDoctors:['ارفع كشف مواعيد لإظهار قائمة الأطباء.','Upload an appointment report to populate the doctor list.'],
    empty:['لا توجد مواعيد مضافة بعد.','No added appointments yet.'],
    queued:['تمت إضافة الموعد إلى جدولة واتساب.','Appointment added to the WhatsApp scheduler.'],
    existing:['هذا الموعد موجود في جدولة واتساب. راجع حالته في القائمة.','This appointment is already in the WhatsApp scheduler. Check its status in the list.'],
    planned:['موعد الإرسال بتوقيت السعودية: ','Scheduled sending time in Riyadh: '],
    catchUp:['نافذة الإرسال مفتوحة الآن؛ سيرسله المجدول في الدورة القادمة.','The sending window is already open; the scheduler will send it on its next run.'],
    paused:['الإرسال التلقائي متوقف. سيبقى الموعد في القائمة حتى تفعيله ضمن الوقت المسموح.','Automatic sending is paused. The appointment stays in the list until enabled within its sending window.'],
    manual_window_closed:['انتهت نافذة إرسال هذا الموعد عند ٥ مساءً، يوم الجمعة لمواعيد السبت.','The 5 PM sending cutoff has passed for this appointment (Friday for Saturday appointments).'],
    manual_schedule_required:['حدّث الصفحة واستخدم إضافة إلى الجدولة. الإرسال اليدوي من هذا النموذج متوقف.','Refresh the page and use Add to scheduler. Manual sending from this form is disabled.'],
    manual_ambiguous_appointment:['يوجد أكثر من موعد مطابق. افتح الموعد من كشفه لإضافته إلى الجدولة.','Several bookings match these details. Open the appointment from its report to schedule it.'],
    details:['التفاصيل والإجراءات','Details and actions'], check:['تحديث حالة التسليم','Check delivery'],
    cancel:['إلغاء الرسالة','Cancel message'], note:['سبب الإلغاء / نتيجة التحقق من Karzoun','Cancellation reason / what you checked in Karzoun'],
    retry:['إعادة المحاولة بعد التحقق','Retry after checking'], edit:['تعديل ومعاينة مجدداً','Edit and preview again'],
    noMessage:['تحققت من Karzoun ولم يتم إنشاء رسالة','I checked Karzoun and no message was created'],
    manual_phone_required:['أدخل رقم جوال صحيحاً.','Enter a valid phone number.'],
    manual_doctor_required:['اختر طبيباً من القائمة.','Choose a doctor from the list.'],
    manual_past_appointment:['تاريخ الموعد مضى. اختر اليوم أو تاريخاً قادماً.','The appointment date has passed. Choose today or a future date.'],
    manual_template_required:['احفظ قالب maqsam في إعدادات واتساب أولاً.','Save the maqsam template in WhatsApp setup first.'],
    manual_review_required:['راجع معاينة الرسالة أولاً.','Review the message preview first.'],
    manual_preview_changed:['تغيرت البيانات أو القالب. أعد المعاينة والمراجعة.','Details or the template changed. Preview and review again.'],
    manual_already_registered:['هذا الموعد له رسالة مسجلة ببيانات مختلفة. راجع السجل قبل الإرسال.','This appointment has a message with different details. Check its history before sending.'],
    pilot_number_required:['وضع التجربة يسمح بأرقام الموظفين المعتمدة فقط.','Pilot mode allows approved staff numbers only.'],
    'Complete Karzoun connection settings.':['أكمل إعدادات الربط مع Karzoun أولاً.','Complete Karzoun connection settings first.'],
    'Send and verify a staff-number test for this template first.':['أرسل اختباراً لهذا القالب إلى رقم موظف وتحقق من تسليمه أولاً.','Send and verify a staff-number test for this template first.'],
  };
  const t = key => words[key]?.[document.documentElement.lang === 'ar' ? 0 : 1] || key;
  const node = (tag, text, cls) => { const n=document.createElement(tag); if(text!==undefined)n.textContent=text; if(cls)n.className=cls; return n; };
  let csrf='', busy=false, loading=false, review=null, overview=null, offset=0, historyKey='';
  const fields={patient_name:'manual-patient',phone:'manual-phone',doctor:'manual-doctor',date:'manual-date',time:'manual-time',language:'manual-language'};
  const draft=()=>Object.fromEntries(Object.entries(fields).map(([key,id])=>[key,$(id).value]));
  const fingerprint=()=>JSON.stringify(draft());
  function notice(message='',error=false){ $('manual-notice').textContent=t(message); $('manual-notice').classList.toggle('hidden',!message); $('manual-notice').classList.toggle('bad',error); }
  async function api(path,body){
    const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(body)}:undefined);
    const result=await response.json(); if(!response.ok)throw new Error(result.error||'Request failed'); return result;
  }
  function controls(){
    const ready=!!overview?.doctors.length&&!!overview?.templates.length;
    $('manual-form').querySelectorAll('input,select,button').forEach(n=>n.disabled=busy);
    $('manual-preview-button').disabled=busy||!ready;
    $('manual-reviewed').disabled=busy;
    $('manual-send').disabled=busy||!review||review.draft!==fingerprint()||!$('manual-reviewed').checked||!!(review.reminder&&!review.retryable);
    $('manual-previous').disabled=busy||offset===0;
    $('manual-next').disabled=busy||offset+5>=(overview?.total||0);
    $('manual-refresh').disabled=busy;
  }
  function invalidate(){ review=null; $('manual-review').hidden=true; $('manual-reviewed').checked=false; controls(); }
  async function action(task){
    if(busy)return; busy=true; controls(); notice();
    try{await task();}catch(e){if(e.message==='manual_preview_changed')invalidate();notice(e.message,true);}finally{busy=false;controls();}
  }
  function options(id,items,placeholder){
    const select=$(id),previous=select.value;
    select.replaceChildren(...(placeholder?[{value:'',label:placeholder}]:[]).concat(items).map(item=>{const option=node('option',item.label);option.value=item.value;return option;}));
    if([...select.children].some(n=>n.value===previous))select.value=previous;
  }
  function renderOptions(){
    if(!overview)return;
    const before=fingerprint();
    options('manual-doctor',overview.doctors.map(name=>({value:name,label:name})),t('choose'));
    options('manual-language',overview.templates.map(item=>({value:item.language,label:`${item.name} · ${item.language==='ar'?'العربية':'English'} (${item.locale})`})),overview.templates.length?'':t('noTemplate'));
    $('manual-date').min=overview.today;
    $('manual-setup-hint').textContent=!overview.doctors.length?t('noDoctors'):!overview.templates.length?t('manual_template_required'):'';
    if(before!==fingerprint())invalidate();
  }
  function renderHistory(){
    if(!overview)return;
    $('manual-count').textContent=overview.total?`${offset+1}–${Math.min(offset+5,overview.total)} / ${overview.total}`:'0';
    const key=JSON.stringify([overview.reminders,document.documentElement.lang]);
    if(historyKey===key)return;historyKey=key;
    $('manual-rows').replaceChildren(...overview.reminders.map(reminder=>{
    const a=reminder.appointment,item=node('article',undefined,'result-item');
      const heading=node('div',undefined,'section-heading');
      heading.append(node('strong',a.patient_name),node('span',window.whatsappReminderLabel?.(reminder)||reminder.delivery_status||reminder.state,'pill'));
      item.append(heading,node('p',`${a.doctor} · ${a.date} · ${a.time} · ${a.phone}`,'small'));
      if(reminder.error)item.append(node('p',t(reminder.error),'small'));
      const details=node('details');details.append(node('summary',t('details')));
      const button=(label,task)=>{const b=node('button',t(label),'quiet');b.type='button';b.addEventListener('click',()=>action(async()=>{await task();await refresh();}));details.append(b);};
      if(reminder.message_id)button('check',()=>api('/api/whatsapp/'+reminder.id+'/check',{}));
      if(reminder.state==='blocked'&&!reminder.message_id&&!reminder.suppressed)button('edit',async()=>{
        for(const [key,id] of Object.entries(fields))$(id).value=a[key]||'';
        invalidate();$('manual-patient').focus();
      });
      if(!reminder.message_id&&!reminder.suppressed&&['scheduled','blocked','uncertain'].includes(reminder.state)){
        const form=node('form',undefined,'action-row'),note=node('input');note.required=true;note.maxLength=1000;note.placeholder=t('note');note.setAttribute('aria-label',t('note'));form.append(note);
        const uncertain=reminder.state==='uncertain',check=node('input');
        if(uncertain){check.type='checkbox';check.required=true;const label=node('label',undefined,'check');label.append(check,node('span',t('noMessage')));form.append(label);}
        const submit=node('button',t(uncertain?'retry':'cancel'),'secondary');submit.type='submit';form.append(submit);
        form.addEventListener('submit',event=>{event.preventDefault();if(uncertain&&!check.checked)return;action(async()=>{await api('/api/whatsapp/'+reminder.id+(uncertain?'/retry':'/cancel'),{note:note.value,no_message_created:check.checked});document.activeElement?.blur();historyKey='';await refresh();});});details.append(form);
      }
      if(details.children.length>1)item.append(details);
      return item;
    }));
    if(!overview.reminders.length)$('manual-rows').append(node('p',t('empty'),'small'));
  }
  async function refresh(){
    if(loading)return;loading=true;
    try{overview=await api('/api/manual-whatsapp?offset='+offset);offset=overview.offset;renderOptions();renderHistory();controls();}finally{loading=false;}
  }
  $('manual-form').addEventListener('submit',event=>{event.preventDefault();if(!$('manual-form').reportValidity())return;action(async()=>{
    invalidate();const before=fingerprint(),result=await api('/api/manual-whatsapp/preview',draft());
    if(before!==fingerprint())return;
    review={...result,draft:before};const a=result.appointment;
    $('manual-recipient').textContent=`${a.patient_name} · ${a.phone} · ${a.doctor} · ${a.date} · ${a.time}`;
    $('manual-preview-text').textContent=result.preview.text;
    $('manual-schedule').textContent=[t('planned')+new Date(result.due*1000).toLocaleString(document.documentElement.lang==='ar'?'ar-SA':'en-GB',{timeZone:'Asia/Riyadh',calendar:'gregory',dateStyle:'medium',timeStyle:'short'}),!result.enabled?t('paused'):result.catch_up?t('catchUp'):''].filter(Boolean).join(' · ');
    $('manual-existing').textContent=result.reminder&&!result.retryable?t('existing'):'';
    $('manual-review').hidden=false;
    if(result.reminder){$('manual-history').open=true;await refresh();}
  });});
  for(const id of Object.values(fields))for(const event of ['input','change'])$(id).addEventListener(event,()=>{invalidate();notice();});
  $('manual-reviewed').addEventListener('change',controls);
  $('manual-send').addEventListener('click',()=>{
    if(busy||!review||review.draft!==fingerprint()||!$('manual-reviewed').checked||review.reminder&&!review.retryable)return;
    action(async()=>{
      const result=await api('/api/manual-whatsapp/schedule',{...draft(),revision:review.revision,reviewed:true});
      invalidate();$('manual-history').open=true;offset=0;await refresh();notice(result.queued?'queued':'existing');
      if(window.refreshWhatsappReminders)await window.refreshWhatsappReminders(result.reminder.appointment_key);
    });
  });
  $('manual-new').addEventListener('click',()=>{if(busy)return;$('manual-form').reset();invalidate();notice();$('manual-patient').focus();});
  $('manual-refresh').addEventListener('click',()=>action(refresh));
  $('manual-previous').addEventListener('click',()=>action(async()=>{offset=Math.max(0,offset-5);await refresh();}));
  $('manual-next').addEventListener('click',()=>action(async()=>{offset+=5;await refresh();}));
  function translate(){ $('wa-manual-panel').querySelectorAll('[data-manual]').forEach(n=>n.textContent=t(n.dataset.manual));renderOptions();renderHistory();controls(); }
  new MutationObserver(translate).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  translate();
  (async()=>{try{csrf=(await api('/api/state')).csrf;await refresh();}catch(e){notice(e.message,true);}})();
  setInterval(()=>{if(!busy&&!document.hidden&&!$('wa-manual-panel').hidden&&!$('whatsapp-view').classList.contains('hidden')&&!document.activeElement?.closest('#manual-history'))return refresh().catch(e=>notice(e.message,true));},4000);
})();
