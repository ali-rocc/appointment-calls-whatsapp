import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const source=readFileSync(new URL('../static/staff-confirmation.js',import.meta.url),'utf8');
function ui({enabled=true,available=true,language='en',fail=false}={}){
  const document=makeDocument(`<html lang="${language}"><body></body></html>`);
  document.documentElement.lang=language;
  const requests=[],dirty=[],saved=[];
  const context=vm.createContext({document,window:{},Date});vm.runInContext(source,context);
  const preview={appointment:{patient_name:'Sample Patient',doctor:'Sample Doctor',date:'2026-10-23',time:'14:00',phone:'+966500000104'},
    preview:{text:'Sample appointment reminder'},due:1,enabled,revision:'reviewed-revision'};
  const editor=context.window.staffConfirmationEditor({row:{id:'patient-row',staff_confirmation_action:{available,reason:'staff_whatsapp_window_closed'}},
    request:async(path,body)=>{requests.push({path,body});if(!body)return preview;if(fail)throw new Error('staff_whatsapp_preview_changed');return {reminder:{id:'reminder',staff_confirmation:{source:body.source,at:1,staff_name:'Reception'}}};},
    onDirty:value=>dirty.push(value),onSaved:async result=>saved.push(result)});
  document.body.append(editor);
  return {document,editor,requests,dirty,saved,open:()=>editor.querySelector('button').listeners.click()};
}

test('opening and previewing never schedules; explicit confirmation submits the reviewed appointment',async()=>{
  const page=ui();
  assert.equal(page.requests.length,0);
  await page.open();
  assert.equal(page.requests.length,1);assert.equal(page.requests[0].body,undefined);
  assert.match(page.editor.text,/Sample Patient/);assert.match(page.editor.text,/may send as soon/);
  const form=page.editor.querySelector('form'),check=form.querySelector('input'),select=form.querySelector('select'),note=form.querySelector('textarea');
  const submit=form.querySelectorAll('button')[0];assert.equal(submit.disabled,true);
  await form.listeners.submit({preventDefault(){}});assert.equal(page.requests.length,1);
  select.value='patient_message';note.value='Confirmed in a text message';check.checked=true;check.listeners.change();
  assert.equal(submit.disabled,false);
  await form.listeners.submit({preventDefault(){}});
  assert.deepEqual(JSON.parse(JSON.stringify(page.requests[1])),{path:'/api/appointments/patient-row/confirm-whatsapp',body:{
    confirmed:true,source:'patient_message',note:'Confirmed in a text message',revision:'reviewed-revision'}});
  assert.equal(page.saved.length,1);assert.deepEqual(page.dirty,[true,false]);
});

test('disabled sending is explained; closing the preview schedules nothing',async()=>{
  const page=ui({enabled:false});await page.open();
  assert.match(page.editor.text,/Automatic reminders are off/);
  assert.doesNotMatch(page.editor.text,/may send as soon/);
  page.editor.querySelector('form').querySelectorAll('button')[1].listeners.click();
  assert.equal(page.requests.length,1);assert.equal(page.editor.querySelector('form'),null);
  assert.deepEqual(page.dirty,[true,false]);assert.equal(page.editor.querySelector('button').disabled,false);
});

test('a stale preview keeps the note and never claims scheduling succeeded',async()=>{
  const page=ui({fail:true});await page.open();
  const form=page.editor.querySelector('form'),note=form.querySelector('textarea');
  note.value='Keep this confirmation note';form.querySelector('input').checked=true;
  await form.listeners.submit({preventDefault(){}});
  assert.match(form.text,/appointment or message changed/);
  assert.equal(note.value,'Keep this confirmation note');assert.equal(page.saved.length,0);
  assert.deepEqual(page.dirty,[true]);
});

test('unavailable appointments cannot open a confirmation form',()=>{
  const page=ui({available:false});
  assert.equal(page.editor.querySelector('button').disabled,true);
  assert.match(page.editor.text,/sending window has ended/);assert.equal(page.requests.length,0);
});

test('Arabic confirmation form labels explain the action and sending window',async()=>{
  const page=ui({language:'ar'});await page.open();
  assert.match(page.editor.text,/المريض أكّد الموعد/);
  assert.match(page.editor.text,/تأكيد الموعد وجدولة واتساب/);
  assert.match(page.editor.text,/قد تُرسل الرسالة بمجرد الجدولة/);
});
