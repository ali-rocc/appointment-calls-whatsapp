(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  if (!$('confirmed-whatsapp')) return;
  const words = {
    title:['إرسال واتساب للمواعيد المؤكدة','WhatsApp for confirmed appointments'],
    hint:['ارفع كشف المواعيد أو ملف Excel المُصدّر من اتصالات الجمعة، ثم راجع المواعيد المؤكدة ونص الرسالة وأرسل المختار فوراً. تُستبعد الحالات غير المؤكدة. مواعيد السبت المعتمدة للإرسال قبل يوم السبت تتلقى أيضاً نفس التذكير يوم السبت ١٢ ظهراً بتوقيت السعودية عند تفعيل التذكير التلقائي، مرة واحدة حتى لو كانت ضمن التذكيرات التلقائية أيضاً. رفع الكشف وحده لا يرسل أو يجدول رسائل.','Upload an appointment report or the Excel export from Friday calls, review confirmed appointments and their messages, then send immediately. Unconfirmed rows are excluded. Saturday appointments approved before Saturday also receive the same reminder at noon Saturday, Riyadh time, when automatic reminders are enabled. Each appointment gets one Saturday repeat even if it also has an automatic reminder. Uploading alone does not send or schedule messages.'],
    upload:['كشف المواعيد · XLS أو XLSX','Appointment report · XLS or XLSX'],import:['رفع ومراجعة','Upload & review'],report:['الكشف','Report'],
    template:['القالب المحفوظ','Saved template'],select:['اختيار المؤهلة','Select eligible'],clear:['إلغاء الاختيار','Clear selection'],refresh:['تحديث النتائج','Refresh results'],
    reviewed:['راجعت الأرقام ونصوص الرسائل المختارة وأوافق على إرسالها الآن.','I reviewed the selected numbers and messages and approve sending them now.'],
    send:['إرسال المختار الآن','Send selected now'],empty:['ارفع كشف المواعيد المؤكدة للبدء.','Upload a confirmed-appointments report to begin.'],
    noTemplates:['احفظ قالب واتساب واختبره من تبويب واتساب أولاً.','Save and test a template in the WhatsApp tab first.'],
    summary:['{eligible} مؤهلة من {total} · {selected} مختارة','{eligible} eligible of {total} · {selected} selected'],
    queued:['أضيفت {n} رسالة للإرسال الآن. تابع حالة التسليم أدناه.','Queued {n} messages to send now. Follow delivery status below.'],
    already:['هذه المواعيد مسجلة مسبقاً للإرسال من هذا التبويب.','These appointments already have messages in this workflow.'],
    not_confirmed:['الموعد غير مؤكد في الكشف','Not confirmed in the report'],already_registered:['مسجل مسبقاً للإرسال من هذا التبويب','Already registered in this workflow'],
    past_appointment:['تاريخ الموعد مضى','Appointment date has passed'],template_required:['يلزم إعداد القالب','Template setup required'],
    missing_phone:['رقم الجوال مفقود أو غير صالح','Missing or invalid phone'],ambiguous_phone:['أكثر من رقم محتمل','Ambiguous phone'],
    missing_patient:['اسم المراجع مفقود','Missing patient name'],missing_date:['تاريخ الموعد مفقود','Missing appointment date'],missing_time:['وقت الموعد مفقود','Missing appointment time'],
    missing_doctor:['اسم الطبيب مفقود','Missing doctor'],waiting_list:['قائمة انتظار','Waiting list'],blocked_slot:['وقت محجوز','Blocked slot'],
    duplicate_appointment:['موعد مكرر في الكشف','Duplicate appointment in report'],conflicting_date:['التاريخ والوقت غير متوافقين','Conflicting date and time'],
    invalid_appointment_id:['معرف الموعد غير صالح','Invalid appointment ID'],preview:['نص الرسالة','Message preview'],eligible:['جاهز للمراجعة','Ready to review'],
    details:['معاينة الرسالة والإجراءات','Message preview & actions'],check:['تحديث حالة التسليم','Check delivery'],cancel:['إلغاء الرسالة المعلقة','Cancel pending message'],
    note:['سبب الإلغاء','Cancellation reason'],network:['تعذر الاتصال. حدّث النتائج قبل المحاولة مجدداً.','Connection failed. Refresh results before trying again.'],
    retryable:['تعذر الإرسال. راجع الرسالة واخترها لإعادة المحاولة.','Sending was blocked. Review and select this message to retry.'],
    reconcile:['مراجعة الإرسال غير المؤكد','Review uncertain submission'],checked:['تحققت في كرزون ولم يتم إنشاء رسالة.','I checked Karzoun and no message was created.'],
    retry:['إعادة المحاولة بعد المراجعة','Retry after checking'],retryNote:['ما الذي تحققت منه في كرزون؟','What did you check in Karzoun?'],
    selectPatient:['اختيار رسالة {name}','Select message for {name}'],changed:['تغيرت الرسالة أو الأهلية. راجع القائمة مجدداً.','Message or eligibility changed. Review the list again.'],
    messageTime:['وقت الموعد في رسالة واتساب','Appointment time in WhatsApp'],
    previous:['السابق','Previous'],next:['التالي','Next']
  };
  let csrf='', batch=null, busy=false, selected=new Set(), listKey='', pollBusy=false;
  let pageOffset=0,pageBatch='';const pageSize=10;
  const messageTimeDrafts=new Set();
  const t=(key,vars={})=>{let text=(words[key]||[key,key])[document.documentElement.lang==='en'?1:0];for(const [k,v] of Object.entries(vars))text=text.replaceAll('{'+k+'}',String(v));return text;};
  const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  function notice(message,bad=false){$('confirmed-notice').textContent=message;$('confirmed-notice').className='notice'+(bad?' bad':'');}
  async function api(path,body){
    let response;
    try { response=await fetch(path,body===undefined?{}:{method:'POST',headers:body instanceof FormData?{'X-CSRF-Token':csrf}:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:body instanceof FormData?body:JSON.stringify(body)}); }
    catch { throw new Error(t('network')); }
    const result=await response.json();if(!response.ok)throw new Error(result.error||t('network'));return result;
  }
  function controls(){
    const working=busy||pollBusy;
    $('confirmed-send').disabled=working||!!messageTimeDrafts.size||!selected.size||!$('confirmed-reviewed').checked;
    for(const id of ['confirmed-select','confirmed-clear','confirmed-refresh','confirmed-batch','confirmed-language','confirmed-file'])$(id).disabled=working||!!messageTimeDrafts.size;
    $('confirmed-select').disabled=working||!batch?.eligible;
    $('confirmed-reviewed').disabled=working||!!messageTimeDrafts.size||!selected.size;
    $('confirmed-rows').querySelectorAll('[data-eligible]').forEach(n=>n.disabled=working||n.dataset.eligible!=='true');
    $('confirmed-summary').textContent=batch?t('summary',{eligible:batch.eligible,total:batch.rows.length,selected:selected.size}):'';
    $('confirmed-send').textContent=t('send')+(selected.size?' ('+selected.size+')':'');
    const total=batch?.rows.length||0;
    $('confirmed-pager').hidden=total<=pageSize;
    $('confirmed-previous').disabled=working||!!messageTimeDrafts.size||pageOffset===0;
    $('confirmed-next').disabled=working||!!messageTimeDrafts.size||pageOffset+pageSize>=total;
    $('confirmed-page-count').textContent=(total?pageOffset+1:0)+'–'+Math.min(pageOffset+pageSize,total)+' / '+total;
  }
  async function action(task){
    if(busy||pollBusy)return;busy=true;controls();
    try{await task();}catch(error){notice(error.message,true);}finally{busy=false;controls();}
  }
  function render(){
    if(pageBatch!==batch?.id){pageOffset=0;pageBatch=batch?.id;}
    pageOffset=Math.min(pageOffset,Math.max(0,Math.floor(((batch?.rows.length||0)-1)/pageSize)*pageSize));
    controls();
    if(messageTimeDrafts.size)return;
    const key=JSON.stringify([batch,document.documentElement.lang,[...selected],pageOffset]);
    if(key===listKey)return;
    // Keep an unfinished cancellation note intact while delivery polling runs.
    if($('confirmed-rows').contains?.(document.activeElement)&&['INPUT','TEXTAREA'].includes(document.activeElement?.tagName)&&document.activeElement.type!=='checkbox')return;
    listKey=key;
    const opened=new Set([...$('confirmed-rows').querySelectorAll('details[open][data-row]')].map(n=>n.dataset.row));
    $('confirmed-rows').replaceChildren();
    if(!batch){$('confirmed-rows').append(node('p',t('empty'),'small'));return;}
    for(const row of batch.rows.slice(pageOffset,pageOffset+pageSize)){
      const a=row.appointment,item=node('article',undefined,'result-item'),label=node('label',undefined,'check'),box=node('input'),head=node('div',undefined,'result-heading');
      box.type='checkbox';box.dataset.eligible=String(!row.reasons.length);box.checked=selected.has(row.id);box.disabled=busy||!!row.reasons.length;box.setAttribute('aria-label',t('selectPatient',{name:a.patient_name}));
      box.addEventListener('change',()=>{box.checked?selected.add(row.id):selected.delete(row.id);$('confirmed-reviewed').checked=false;controls();});
      label.append(box,node('strong',a.patient_name||'—'));head.append(label);item.append(head,node('p',[a.doctor,a.date,a.time,a.phone].filter(Boolean).join(' · '),'small'));
      const messageTime=row.reminder?.appointment?.message_time||a.message_time;
      if(window.whatsappMessageTimeEditor&&messageTime)item.append(node('p',t('messageTime')+': '+messageTime,'small'));
      const status=row.reminder?(window.whatsappReminderLabel?.(row.reminder)||row.reminder.delivery_status||row.reminder.state):row.reasons.length?row.reasons.map(r=>t(r)).join(' · '):t('eligible');
      head.append(node('span',status,'pill'+(row.reasons.length&&!row.reminder?' bad':'')));
      if(row.retryable)item.append(node('p',t('retryable'),'small'));
      const details=node('details',undefined,'result-detail'),actions=node('div',undefined,'result-body');details.dataset.row=row.id;details.open=opened.has(row.id);details.append(node('summary',t('details')),actions);item.append(details);
      if(row.preview)actions.append(node('p',row.preview.template+' · '+row.preview.locale,'small'),node('p',row.preview.text,'wa-preview'));
      if(window.whatsappMessageTimeEditor&&(row.can_edit_message_time||row.reminder?.can_edit_message_time)){
        const batchId=batch.id,reportEdit=row.can_edit_message_time;
        actions.append(window.whatsappMessageTimeEditor({
          appointment:reportEdit?a:row.reminder.appointment,
          endpoint:reportEdit?'/api/confirmed-whatsapp/batches/'+batchId+'/rows/'+row.id+'/message-time':'/api/whatsapp/'+row.reminder.id+'/message-time',
          language:reportEdit?batch.language:undefined,request:api,
          onDirty:dirty=>{if(batch?.id!==batchId)return;dirty?messageTimeDrafts.add(row.id):messageTimeDrafts.delete(row.id);if(dirty)$('confirmed-reviewed').checked=false;controls();},
          onSaved:async()=>{messageTimeDrafts.delete(row.id);if(batch?.id===batchId)await loadBatch(true);}
        }));
      }
      if(row.error||row.reminder?.error)item.append(node('p',row.error||row.reminder.error,'small'));
      if(row.reminder?.template?.name)actions.append(node('p',row.reminder.template.name+' · '+row.reminder.template.language,'small'));
      if(row.reminder?.message_id){
        const button=node('button',t('check'),'quiet');button.type='button';button.addEventListener('click',()=>action(async()=>{await api('/api/whatsapp/'+row.reminder.id+'/check',{});await loadBatch();}));actions.append(button);
      }else if(row.reminder&&['scheduled','blocked'].includes(row.reminder.state)){
        const form=node('form',undefined,'action-row'),note=node('input'),button=node('button',t('cancel'),'quiet');note.required=true;note.maxLength=1000;note.placeholder=t('note');note.setAttribute('aria-label',t('note'));button.type='submit';form.append(note,button);
        form.addEventListener('submit',event=>{event.preventDefault();action(async()=>{await api('/api/whatsapp/'+row.reminder.id+'/cancel',{note:note.value});note.blur();await loadBatch();});});actions.append(form);
      }else if(row.reminder?.state==='uncertain'&&!row.reminder.suppressed){
        const details=node('details'),form=node('form'),note=node('textarea'),label=node('label',undefined,'check'),check=node('input'),button=node('button',t('retry'),'secondary');
        details.append(node('summary',t('reconcile')));note.required=true;note.maxLength=1000;note.placeholder=t('retryNote');note.setAttribute('aria-label',t('retryNote'));check.type='checkbox';check.required=true;label.append(check,node('span',t('checked')));button.type='submit';form.append(note,label,button);details.append(form);actions.append(details);
        form.addEventListener('submit',event=>{event.preventDefault();action(async()=>{await api('/api/whatsapp/'+row.reminder.id+'/retry',{note:note.value,no_message_created:check.checked});note.blur();await loadBatch();});});
      }
      if(!actions.children.length)details.remove();
      $('confirmed-rows').append(item);
    }
  }
  async function loadBatch(reset=false){
    const id=$('confirmed-batch').value,language=$('confirmed-language').value||'ar';
    const next=id?(await api('/api/confirmed-whatsapp/batches/'+id+'?language='+encodeURIComponent(language))).batch:null;
    if(id!==$('confirmed-batch').value||language!==($('confirmed-language').value||'ar'))return;
    if(reset||batch?.id!==next?.id||batch?.revision!==next?.revision){
      if(!reset&&batch?.id===next?.id&&$('confirmed-reviewed').checked)notice(t('changed'));
      selected.clear();$('confirmed-reviewed').checked=false;
    }
    batch=next;render();
  }
  async function refreshOverview(preferred){
    const data=await api('/api/confirmed-whatsapp'),old=preferred||$('confirmed-batch').value,lang=$('confirmed-language').value;
    $('confirmed-batch').replaceChildren(...data.batches.map(b=>{const option=node('option',b.filename);option.value=b.id;return option;}));
    if(data.batches.some(b=>b.id===old))$('confirmed-batch').value=old;
    $('confirmed-language').replaceChildren(...data.templates.map(item=>{const option=node('option',item.name+' · '+item.locale+' · '+(item.language==='ar'?'العربية':'English'));option.value=item.language;return option;}));
    if(data.templates.some(item=>item.language===lang))$('confirmed-language').value=lang;
    if(!data.templates.length)notice(t('noTemplates'),true);
    await loadBatch(true);
  }
  function translate(){document.querySelectorAll('[data-confirmed]').forEach(n=>n.textContent=t(n.dataset.confirmed));listKey='';render();}
  async function init(){
    for(const [id,direction] of [['confirmed-previous',-1],['confirmed-next',1]])$(id).addEventListener('click',()=>{
      if(busy||pollBusy||messageTimeDrafts.size)return;
      pageOffset=Math.max(0,pageOffset+direction*pageSize);$(id).blur();render();
    });
    $('confirmed-upload').addEventListener('submit',event=>{event.preventDefault();action(async()=>{const file=$('confirmed-file').files[0];if(!file)return;const form=new FormData();form.append('file',file);const result=await api('/api/confirmed-whatsapp/imports',form);await refreshOverview(result.id);});});
    for(const id of ['confirmed-batch','confirmed-language'])$(id).addEventListener('change',()=>action(()=>loadBatch(true)));
    $('confirmed-select').addEventListener('click',()=>{selected=new Set(batch.rows.filter(r=>!r.reasons.length).slice(0,500).map(r=>r.id));$('confirmed-reviewed').checked=false;render();});
    $('confirmed-clear').addEventListener('click',()=>{selected.clear();$('confirmed-reviewed').checked=false;render();});
    $('confirmed-refresh').addEventListener('click',()=>action(()=>refreshOverview()));
    $('confirmed-reviewed').addEventListener('change',controls);
    $('confirmed-send').addEventListener('click',()=>action(async()=>{
      if(!batch||messageTimeDrafts.size||!selected.size||!$('confirmed-reviewed').checked)return;
      const result=await api('/api/confirmed-whatsapp/batches/'+batch.id+'/send',{row_ids:[...selected],revision:batch.revision,language:batch.language,reviewed:true});
      notice(result.queued?t('queued',{n:result.queued}):t('already'));await loadBatch(true);
    }));
    new MutationObserver(translate).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});translate();
    try{csrf=(await api('/api/state')).csrf;await refreshOverview();}catch(error){notice(error.message,true);}
    setInterval(async()=>{if(busy||pollBusy||messageTimeDrafts.size||document.hidden||$('confirmed-whatsapp').classList.contains('hidden'))return;pollBusy=true;controls();try{await loadBatch();}catch(error){notice(error.message,true);}finally{pollBusy=false;controls();}},4000);
  }
  init();
})();
