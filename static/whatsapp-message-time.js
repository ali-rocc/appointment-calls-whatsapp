(() => {
  'use strict';
  const words = {
    title:['تعديل وقت الموعد في رسالة واتساب','Change appointment time in WhatsApp'],
    field:['الوقت في رسالة واتساب','Time in WhatsApp message'],
    original:['وقت الموعد الأصلي: ','Original appointment time: '],
    current:['الوقت المحفوظ للرسالة: ','Saved message time: '],
    hint:['يغيّر الوقت في هذه الرسالة فقط. يبقى الموعد الأصلي ووقت الإرسال كما هما.','Changes the time in this message only. The original appointment and sending schedule stay the same.'],
    preview:['معاينة الرسالة','Preview message'], save:['حفظ الوقت المعروض','Save previewed time'],
    reset:['استخدام الوقت الأصلي','Use original time'], discard:['تجاهل التعديل','Discard change'],
    invalid:['أدخل وقتاً صالحاً.','Enter a valid time.'], saved:['تم حفظ الوقت في الرسالة.','Message time saved.'],
    failed:['تعذر حفظ الوقت. حدّث النتائج وحاول مجدداً.','Could not save the time. Refresh results and try again.']
  };
  window.whatsappMessageTimeEditor = ({appointment, endpoint, language, request, onSaved, onDirty=()=>{}}) => {
    const t=key=>words[key][document.documentElement.lang==='ar'?0:1];
    const node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
    const root=node('details'),form=node('form'),label=node('label'),input=node('input'),preview=node('p'),notice=node('p'),actions=node('div');
    root.dataset.messageTimeEditor='true';
    root.append(node('summary',t('title')),node('p',t('original')+appointment.time),node('p',t('hint')));
    const savedLabel=node('p'),original=appointment.time;
    let saved=appointment.message_time||original,revision='',previewedTime='',working=false;
    input.type='time';input.required=true;input.step=60;input.value=saved;input.setAttribute('aria-label',t('field'));
    label.append(node('span',t('field')),input);form.append(savedLabel,label,preview,notice,actions);root.append(form);
    preview.className='wa-preview';notice.setAttribute('role','status');actions.className='action-row';
    const button=(key,handler)=>{const b=node('button',t(key));b.type='button';b.addEventListener('click',handler);actions.append(b);return b;};
    function controls(){for(const b of actions.children)b.disabled=working;input.disabled=working;save.disabled=working||!revision;savedLabel.textContent=t('current')+saved;}
    function changed(){revision='';previewedTime='';preview.textContent='';notice.textContent='';onDirty(input.value!==saved);controls();}
    function body(){return {time:input.value,...(language?{language}: {})};}
    async function perform(task){
      if(working)return;working=true;onDirty(true);controls();
      try{await task();}catch(error){notice.textContent=error.message||t('failed');notice.className='notice bad';}
      finally{working=false;onDirty(input.value!==saved);controls();}
    }
    const show=button('preview',()=>perform(async()=>{
      if(!/^\d{2}:\d{2}$/.test(input.value))throw new Error(t('invalid'));
      const result=await request(endpoint+'/preview',body());
      revision=result.revision;previewedTime=input.value;preview.textContent=result.preview.text;notice.textContent='';
    }));
    show.className='secondary';
    const save=button('save',()=>perform(async()=>{
      if(!revision||input.value!==previewedTime)return;
      const result=await request(endpoint,{...body(),revision,reviewed:true});
      saved=input.value;appointment.message_time=saved===original?'':saved;
      preview.textContent=result.preview.text;revision='';notice.textContent=t('saved');notice.className='notice';
      onDirty(false);input.blur();save.blur();await onSaved();
    }));
    save.className='primary';
    button('reset',()=>{input.value=original;changed();});
    button('discard',()=>{input.value=saved;changed();});
    input.addEventListener('input',changed);input.addEventListener('change',changed);
    form.addEventListener('submit',event=>{event.preventDefault();show.click();});
    controls();
    return root;
  };
})();
