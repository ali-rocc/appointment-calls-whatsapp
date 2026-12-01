import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const html=readFileSync(new URL('../templates/workflow.html',import.meta.url),'utf8');
const script=readFileSync(new URL('../static/confirmed-whatsapp.js',import.meta.url),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function ui(timeEditing=false){
  const document=makeDocument(html),requests=[],timers=[],editors=[];
  let revision='r1';
  const sample={id:'report-1',filename:'19oct.xlsx',language:'ar',revision,eligible:1,rows:[
    {id:'confirmed',appointment:{patient_name:'Confirmed patient',doctor:'Doctor',date:'2026-10-19',time:'14:00',phone:'+966500000104'},reasons:[],preview:{template:'maqsam',locale:'en',text:'Appointment reminder'},reminder:null},
    {id:'unconfirmed',appointment:{patient_name:'Unconfirmed patient'},reasons:['not_confirmed'],preview:null,reminder:null}
  ]};
  if(timeEditing)sample.rows[0].can_edit_message_time=true;
  class FormData {append(){}}
  const context=vm.createContext({document,FormData,MutationObserver:class{observe(){}},window:{whatsappReminderLabel:r=>r.delivery_status||r.state,
    ...(timeEditing?{whatsappMessageTimeEditor:options=>{editors.push(options);return document.createElement('details');}}:{})},setInterval:fn=>timers.push(fn),console,
    fetch:async(path,options)=>{
      requests.push({path,body:options?.body?JSON.parse(options.body):undefined});
      let result;
      if(path==='/api/state')result={csrf:'csrf'};
      else if(path==='/api/confirmed-whatsapp')result={batches:[{id:sample.id,filename:sample.filename}],templates:[{language:'ar',name:'maqsam',locale:'en'}]};
      else if(path.endsWith('/send')){sample.rows[0].reminder={id:'wa1',state:'scheduled'};sample.rows[0].reasons=['already_registered'];sample.eligible=0;revision='r2';result={queued:1};}
      else result={batch:{...structuredClone(sample),revision}};
      return {ok:true,json:async()=>result};
    }});
  vm.runInContext(script,context);
  return {document,nodes:document.nodes,requests,timers,sample,editors,changeRevision:value=>revision=value};
}

test('confirmed workflow has its own navigation, preview and excluded recipients',async()=>{
  const page=ui();await flush();
  assert.match(page.document.querySelector('[data-view-link="confirmed"]').href,/#confirmed-whatsapp/);
  assert.match(page.nodes.get('confirmed-rows').text,/Confirmed patient/);
  assert.match(page.nodes.get('confirmed-rows').text,/Appointment reminder/);
  const boxes=page.nodes.get('confirmed-rows').querySelectorAll('[data-eligible]');
  assert.equal(boxes[0].disabled,false);assert.equal(boxes[1].disabled,true);
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
  assert.equal(page.requests.some(r=>r.path.endsWith('/send')),false);
});

test('sending requires selection and review and posts only eligible rows',async()=>{
  const page=ui();await flush();
  page.nodes.get('confirmed-select').listeners.click();
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
  page.nodes.get('confirmed-reviewed').checked=true;page.nodes.get('confirmed-reviewed').listeners.change();
  assert.equal(page.nodes.get('confirmed-send').disabled,false);
  await page.nodes.get('confirmed-send').listeners.click();await flush();
  const request=page.requests.find(r=>r.path.endsWith('/send'));
  assert.deepEqual(request.body,{row_ids:['confirmed'],revision:'r1',language:'ar',reviewed:true});
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
  assert.match(page.nodes.get('confirmed-rows').text,/scheduled/);
});

test('a template or eligibility change clears review before another send',async()=>{
  const page=ui();await flush();
  page.nodes.get('confirmed-select').listeners.click();
  page.nodes.get('confirmed-reviewed').checked=true;page.nodes.get('confirmed-reviewed').listeners.change();
  page.nodes.get('confirmed-whatsapp').classList.remove('hidden');
  page.changeRevision('new-template');
  await page.timers[0]();
  assert.equal(page.nodes.get('confirmed-reviewed').checked,false);
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
  assert.equal(page.requests.some(r=>r.path.endsWith('/send')),false);
});

test('selecting or clearing recipients resets the review checkbox',async()=>{
  const page=ui();await flush();
  page.nodes.get('confirmed-select').listeners.click();
  page.nodes.get('confirmed-reviewed').checked=true;page.nodes.get('confirmed-reviewed').listeners.change();
  page.nodes.get('confirmed-clear').listeners.click();
  assert.equal(page.nodes.get('confirmed-reviewed').checked,false);
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
});

test('confirmed message pages retain selection across all pages and keep actions folded',async()=>{
  const page=ui();await flush();
  page.sample.rows=Array.from({length:23},(_,i)=>({...structuredClone(page.sample.rows[0]),id:'patient-'+i}));page.sample.eligible=23;
  await page.nodes.get('confirmed-refresh').listeners.click();await flush();
  assert.equal(page.nodes.get('confirmed-rows').children.length,10);
  assert.equal(page.nodes.get('confirmed-rows').querySelector('details').open,false);
  page.nodes.get('confirmed-select').listeners.click();
  page.nodes.get('confirmed-next').listeners.click();
  assert.equal(page.nodes.get('confirmed-page-count').textContent,'11–20 / 23');
  assert.equal(page.nodes.get('confirmed-rows').querySelectorAll('[data-eligible]').every(box=>box.checked),true);
  page.nodes.get('confirmed-whatsapp').classList.remove('hidden');await page.timers[0]();
  assert.equal(page.nodes.get('confirmed-page-count').textContent,'11–20 / 23');
  page.nodes.get('confirmed-reviewed').checked=true;page.nodes.get('confirmed-reviewed').listeners.change();
  await page.nodes.get('confirmed-send').listeners.click();await flush();
  assert.equal(page.requests.find(r=>r.path.endsWith('/send')).body.row_ids.length,23);
});

test('editing a report time pauses polling and sending until saved and reviewed again',async()=>{
  const page=ui(true);await flush();
  assert.equal(page.editors.length,1);
  assert.equal(page.editors[0].endpoint,'/api/confirmed-whatsapp/batches/report-1/rows/confirmed/message-time');
  page.nodes.get('confirmed-select').listeners.click();
  page.nodes.get('confirmed-reviewed').checked=true;page.nodes.get('confirmed-reviewed').listeners.change();
  page.editors.at(-1).onDirty(true);
  assert.equal(page.nodes.get('confirmed-reviewed').checked,false);
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
  const requests=page.requests.length;
  page.nodes.get('confirmed-whatsapp').classList.remove('hidden');await page.timers[0]();
  await page.nodes.get('confirmed-send').listeners.click();
  assert.equal(page.requests.length,requests);
  page.editors.at(-1).onDirty(false);page.changeRevision('changed-time');
  await page.editors.at(-1).onSaved();
  assert.equal(page.nodes.get('confirmed-reviewed').checked,false);
  assert.equal(page.nodes.get('confirmed-send').disabled,true);
});
