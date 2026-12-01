import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const source=readFileSync(new URL('../static/whatsapp-message-time.js',import.meta.url),'utf8');
function editor(language='en'){
  const document=makeDocument('<html><body></body></html>');document.documentElement.lang=language;
  const calls=[],dirty=[],saved=[],window={},state={fail:false};
  vm.runInNewContext(source,{document,window});
  const root=window.whatsappMessageTimeEditor({
    appointment:{time:'15:00'},endpoint:'/message-time',language:'ar',
    request:async(path,body)=>{calls.push({path,body});if(state.fail)throw new Error('Message already sent');return {revision:'preview-1',preview:{text:'Appointment at '+body.time}};},
    onDirty:value=>dirty.push(value),onSaved:async()=>saved.push(true)
  });
  document.body.append(root);
  return {document,root,calls,dirty,saved,state,input:root.querySelector('input'),buttons:root.querySelectorAll('button')};
}

test('editing a time requires a new preview before saving and sends only that value',async()=>{
  const page=editor(),[preview,save]=page.buttons;
  assert.equal(page.input.value,'15:00');assert.equal(save.disabled,true);
  page.input.value='14:30';page.input.listeners.input();
  assert.equal(page.calls.length,0);assert.equal(page.dirty.at(-1),true);
  await preview.listeners.click();
  assert.match(page.root.text,/Appointment at 14:30/);assert.equal(save.disabled,false);
  await save.listeners.click();
  assert.equal(page.calls[1].path,'/message-time');
  assert.deepEqual(JSON.parse(JSON.stringify(page.calls[1].body)),{time:'14:30',language:'ar',revision:'preview-1',reviewed:true});
  assert.equal(page.saved.length,1);assert.equal(page.dirty.at(-1),false);
  assert.match(page.root.text,/Original appointment time: 15:00/);
  assert.match(page.root.text,/Saved message time: 14:30/);
});

test('typing after preview clears approval; reset and discard keep their meanings',async()=>{
  const page=editor(),[preview,save,reset,discard]=page.buttons;
  page.input.value='14:30';page.input.listeners.input();await preview.listeners.click();await save.listeners.click();
  reset.listeners.click();assert.equal(page.input.value,'15:00');assert.equal(save.disabled,true);
  await preview.listeners.click();
  page.input.value='14:00';page.input.listeners.change();assert.equal(save.disabled,true);
  discard.listeners.click();assert.equal(page.input.value,'14:30');assert.equal(page.dirty.at(-1),false);
});

test('a rejected save preserves the draft and does not claim success',async()=>{
  const page=editor(),[preview,save]=page.buttons;
  page.input.value='14:30';page.input.listeners.input();await preview.listeners.click();
  page.state.fail=true;await save.listeners.click();
  assert.equal(page.input.value,'14:30');assert.equal(page.saved.length,0);assert.equal(page.dirty.at(-1),true);
  assert.match(page.root.text,/Message already sent/);
});

test('Arabic editor labels describe the message time and leave the original visible',()=>{
  const page=editor('ar');
  assert.match(page.root.text,/الوقت في رسالة واتساب/);
  assert.match(page.root.text,/وقت الموعد الأصلي: 15:00/);
  assert.equal(page.calls.length,0);
});
