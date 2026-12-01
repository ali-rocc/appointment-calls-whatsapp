(() => {
  'use strict';
  const words = {
    title:['المريض أكّد الموعد — جدولة واتساب','Patient confirmed — schedule WhatsApp'],
    source:['كيف تم التأكيد؟','How was the appointment confirmed?'],
    staff_call:['اتصلنا بالمريض وأكّد الموعد','We called the patient'],
    patient_call:['اتصل المريض وأكّد الموعد','The patient called us'],
    patient_message:['أرسل المريض رسالة تأكيد','The patient sent a message'],
    note:['ملاحظة التأكيد (اختيارية)','Confirmation note (optional)'],
    confirm:['أؤكد أن المريض وافق على هذا الموعد.','I confirm that the patient agreed to this appointment.'],
    schedule:['تأكيد الموعد وجدولة واتساب','Confirm appointment & schedule WhatsApp'],
    cancel:['إغلاق','Close'], loading:['جارٍ تحميل المعاينة…','Loading preview…'],
    due:['موعد إرسال واتساب: ','WhatsApp sending time: '],
    now:['وقت الإرسال مفتوح؛ قد تُرسل الرسالة بمجرد الجدولة.','The sending window is open; the message may send as soon as you schedule it.'],
    off:['التذكير التلقائي متوقف. سيُحفظ الموعد في الجدول وينتظر تفعيل الإرسال.','Automatic reminders are off. The appointment will be saved in the schedule and wait for sending to be enabled.'],
    hint:['يوقف إعادات الاتصال التلقائية لهذا الموعد ويحفظ نتيجة المكالمات السابقة.','Stops remaining automatic retries for this appointment and keeps previous call results.'],
    staffConfirmed:['تم تأكيد الموعد بواسطة الموظف','Appointment confirmed by staff'],
    staff_whatsapp_ineligible:['هذا الموعد غير مؤهل للجدولة. راجع بياناته.','This appointment cannot be scheduled. Check its details.'],
    staff_whatsapp_window_closed:['انتهت مهلة واتساب لهذا الموعد (٥ مساءً؛ مواعيد السبت تُرسل الجمعة).','The WhatsApp sending window has ended (5 PM; Saturday reminders send Friday).'],
    staff_whatsapp_call_active:['انتظر انتهاء المكالمة الجارية.','Wait for the active call to finish.'],
    staff_whatsapp_existing:['يوجد تذكير لهذا الموعد بالفعل. افتحه في تبويب واتساب.','This appointment already has a reminder. Open it in the WhatsApp tab.'],
    staff_whatsapp_confirm_required:['أكد موافقة المريض على الموعد أولاً.','Confirm that the patient agreed to the appointment first.'],
    staff_whatsapp_details_required:['اختر وسيلة التأكيد، واكتب ملاحظة لا تزيد عن ١٠٠٠ حرف.','Choose the confirmation method and keep the note within 1,000 characters.'],
    staff_whatsapp_preview_changed:['تغيرت بيانات الموعد أو الرسالة. أغلق المعاينة وافتحها مجدداً.','The appointment or message changed. Close and reopen the preview.'],
    staff_whatsapp_details_changed:['توجد بيانات أحدث للموعد. افتح أحدث محاولة من سجل المكالمات.','This appointment has newer details. Open the latest attempt in call history.'],
    pilot_number_required:['هذا الرقم غير مسموح به في وضع تجربة الموظفين.','This number is not allowed in staff pilot mode.'],
    reconcile_required:['تحقق من نتيجة المكالمة غير المحسومة وسجّل المتابعة أولاً.','Reconcile the uncertain call outcome in follow-up first.'],
    failed:['تعذر إكمال العملية. حاول مجدداً.','Could not complete the action. Try again.']
  };
  const t=key=>words[key]?.[document.documentElement.lang==='ar'?0:1]||key;
  const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  window.staffConfirmationLabel=receipt=>[t('staffConfirmed'),t(receipt.source),receipt.staff_name,
    new Date(receipt.at*1000).toLocaleString(document.documentElement.lang==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'})].filter(Boolean).join(' · ');
  window.staffConfirmationEditor=({row,request,onDirty=()=>{},onSaved})=>{
    const root=node('div',undefined,'staff-confirmation'),open=node('button',t('title'),'secondary'),body=node('div');
    open.type='button';root.append(open,body);
    const options=row.staff_confirmation_action;
    if(!options.available){open.disabled=true;body.append(node('p',t(options.reason),'small'));return root;}
    let working=false,review=null;
    const endpoint='/api/appointments/'+row.id+'/confirm-whatsapp';
    open.addEventListener('click',async()=>{
      if(working)return;working=true;open.disabled=true;onDirty(true);body.replaceChildren(node('p',t('loading')));
      const close=node('button',t('cancel'),'quiet');close.type='button';
      close.addEventListener('click',()=>{if(working)return;review=null;body.replaceChildren();open.disabled=false;onDirty(false);});
      try{
        review=await request(endpoint);
        const form=node('form'),source=node('select'),note=node('textarea'),check=node('input'),save=node('button',t('schedule'),'primary'),notice=node('p');
        source.setAttribute('aria-label',t('source'));
        for(const key of ['staff_call','patient_call','patient_message']){const option=node('option',t(key));option.value=key;source.append(option);}
        const label=node('label',t('source'));label.append(source);
        note.maxLength=1000;note.rows=2;note.placeholder=t('note');note.setAttribute('aria-label',t('note'));
        check.type='checkbox';check.required=true;const attestation=node('label',undefined,'check');attestation.append(check,node('span',t('confirm')));
        save.type='submit';save.disabled=true;check.addEventListener('change',()=>{save.disabled=working||!check.checked;});
        notice.setAttribute('role','status');
        const appointment=review.appointment;
        form.append(node('p',[appointment.patient_name,appointment.doctor,appointment.date,appointment.time,appointment.phone].join(' · ')),
          node('p',review.preview.text,'wa-preview'),node('p',t('due')+new Date(review.due*1000).toLocaleString(document.documentElement.lang==='ar'?'ar-SA-u-ca-gregory':'en-GB',{timeZone:'Asia/Riyadh'}),'small'),
          node('p',!review.enabled?t('off'):review.due<=Date.now()/1000?t('now'):t('hint'),'small'),label,note,attestation,notice,save,close);
        body.replaceChildren(form);
        form.addEventListener('submit',async event=>{
          event.preventDefault();if(working||!check.checked)return;working=true;save.disabled=true;close.disabled=true;
          try{
            const result=await request(endpoint,{confirmed:true,source:source.value,note:note.value,revision:review.revision});
            onDirty(false);save.blur();document.activeElement?.blur();body.replaceChildren(node('p',window.staffConfirmationLabel(result.reminder.staff_confirmation),'notice'));
            await onSaved(result);
          }catch(error){notice.textContent=t(error.message)||t('failed');notice.className='notice bad';}
          finally{working=false;save.disabled=!check.checked;close.disabled=false;}
        });
      }catch(error){body.replaceChildren(node('p',t(error.message)||t('failed'),'notice bad'),close);}
      finally{working=false;}
    });
    return root;
  };
})();
