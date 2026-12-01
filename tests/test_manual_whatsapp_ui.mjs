import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const html=readFileSync(new URL('../templates/workflow.html',import.meta.url),'utf8');
const script=readFileSync(new URL('../static/manual-whatsapp.js',import.meta.url),'utf8');
const scheduler=readFileSync(new URL('../static/whatsapp.js',import.meta.url),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function ui(){
  const document=makeDocument(html),requests=[],timers=[],observers=[],opened=[];
  document.documentElement.lang='en';
  const data={doctors:['Doctor A','Doctor B'],templates:[{language:'ar',name:'maqsam',locale:'en'}],today:'2026-10-24',reminders:[],total:0,offset:0};
  let sendError=false,slowPreview=null;
  const context=vm.createContext({document,window:{whatsappReminderLabel:r=>r.delivery_status||r.state,refreshWhatsappReminders:async key=>opened.push(key)},
    MutationObserver:class{constructor(fn){observers.push(fn);}observe(){}},setInterval:fn=>timers.push(fn),console,
    fetch:async(path,options)=>{
      const body=options?.body?JSON.parse(options.body):undefined;requests.push({path,body});let result,ok=true;
      if(path==='/api/state')result={csrf:'csrf'};
      else if(path.endsWith('/preview')){
        if(slowPreview)await slowPreview;
        result={appointment:body,preview:{text:'Hello Patient, appointment with Doctor A'},revision:'review1',reminder:null,due:1792918800,enabled:false,catch_up:false};
      }else if(path.endsWith('/schedule')){
        if(sendError){ok=false;result={error:'manual_preview_changed'};}
        else{data.reminders=[{id:'m1',appointment:body,appointment_key:'patient-1',state:'scheduled',purpose:'reminder',entry_source:'manual'}];data.total=1;result={queued:true,reminder:data.reminders[0]};}
      }else result=structuredClone({...data,offset:Number(path.split('offset=')[1]||0)});
      return {ok,json:async()=>result};
    }});
  vm.runInContext(script,context);
  return {document,nodes:document.nodes,requests,timers,observers,opened,data,error:()=>sendError=true,delayPreview:p=>slowPreview=p};
}
function fill(page){
  for(const [id,value] of Object.entries({'manual-patient':'Patient','manual-phone':'0500000101','manual-doctor':'Doctor A','manual-date':'2026-10-25','manual-time':'14:00'}))page.nodes.get(id).value=value;
}
async function preview(page){page.nodes.get('manual-form').listeners.submit({preventDefault(){}});await flush();}
function review(page){page.nodes.get('manual-reviewed').checked=true;page.nodes.get('manual-reviewed').listeners.change();}

test('manual tab is present and initial load never queues or previews a message',async()=>{
  const page=ui();await flush();
  assert.match(scheduler,/wa-tab-manual/);
  assert.equal(page.nodes.get('wa-manual-panel').hidden,true);
  assert.deepEqual(page.nodes.get('manual-doctor').options.map(o=>o.value),['','Doctor A','Doctor B']);
  assert.equal(page.nodes.get('manual-preview-button').disabled,false);
  assert.equal(page.nodes.get('manual-send').disabled,true);
  assert.equal(page.requests.some(r=>r.body),false);
});

test('preview shows the sending schedule; adding opens the scheduler without a send request',async()=>{
  const page=ui();await flush();fill(page);await preview(page);
  assert.equal(page.nodes.get('manual-review').hidden,false);
  assert.match(page.nodes.get('manual-recipient').textContent,/0500000101/);
  assert.match(page.nodes.get('manual-preview-text').textContent,/Hello Patient/);
  assert.match(page.nodes.get('manual-schedule').textContent,/Scheduled sending time in Riyadh/);
  assert.match(page.nodes.get('manual-schedule').textContent,/Automatic sending is paused/);
  assert.equal(page.nodes.get('manual-send').textContent,'Add to scheduler');
  assert.equal(page.nodes.get('manual-send').disabled,true);
  review(page);assert.equal(page.nodes.get('manual-send').disabled,false);
  page.nodes.get('manual-send').listeners.click();page.nodes.get('manual-send').listeners.click();await flush();
  assert.equal(page.requests.filter(r=>r.path.endsWith('/schedule')).length,1);
  assert.equal(page.requests.find(r=>r.path.endsWith('/schedule')).body.reviewed,true);
  assert.equal(page.requests.some(r=>r.path.endsWith('/send')),false);
  assert.deepEqual(page.opened,['patient-1']);
  assert.equal(page.nodes.get('manual-history').open,true);
  assert.match(page.nodes.get('manual-rows').text,/scheduled/);
  assert.equal(page.nodes.get('manual-send').disabled,true);
});

test('editing any field invalidates the old preview and review',async()=>{
  const page=ui();await flush();fill(page);
  for(const id of ['manual-patient','manual-phone','manual-doctor','manual-date','manual-time','manual-language']){
    await preview(page);review(page);assert.equal(page.nodes.get('manual-send').disabled,false);
    page.nodes.get(id).listeners.change();
    assert.equal(page.nodes.get('manual-review').hidden,true);
    assert.equal(page.nodes.get('manual-reviewed').checked,false);
    page.nodes.get('manual-send').listeners.click();
  }
  assert.equal(page.requests.some(r=>r.path.endsWith('/schedule')),false);
});

test('late preview response cannot authorize changed patient details',async()=>{
  const page=ui();await flush();fill(page);let resolve;
  page.delayPreview(new Promise(r=>resolve=r));
  page.nodes.get('manual-form').listeners.submit({preventDefault(){}});
  page.nodes.get('manual-phone').value='0500000105';page.nodes.get('manual-phone').listeners.input();
  resolve();await flush();review(page);
  assert.equal(page.nodes.get('manual-send').disabled,true);
});

test('polling, pagination and language switching preserve a patient draft',async()=>{
  const page=ui();await flush();fill(page);
  page.nodes.get('wa-manual-panel').hidden=false;page.nodes.get('whatsapp-view').classList.remove('hidden');
  page.data.total=12;
  await page.timers[0]();page.nodes.get('manual-next').listeners.click();await flush();
  page.document.documentElement.lang='ar';page.observers[0]();
  assert.equal(page.nodes.get('manual-patient').value,'Patient');
  assert.equal(page.nodes.get('manual-doctor').value,'Doctor A');
  assert.equal(page.nodes.get('manual-time').value,'14:00');
  assert.equal(page.nodes.get('manual-count').textContent,'6–10 / 12');
  assert.equal(page.requests.some(r=>r.path.endsWith('/schedule')),false);
});

test('missing templates or doctors prevents preview with a useful setup message',async()=>{
  const page=ui();await flush();page.data.doctors=[];
  page.nodes.get('manual-refresh').listeners.click();await flush();
  assert.equal(page.nodes.get('manual-preview-button').disabled,true);
  assert.match(page.nodes.get('manual-setup-hint').textContent,/Upload an appointment report/);
  page.data.doctors=['Doctor A'];page.data.templates=[];
  page.nodes.get('manual-refresh').listeners.click();await flush();
  assert.equal(page.nodes.get('manual-preview-button').disabled,true);
  assert.match(page.nodes.get('manual-setup-hint').textContent,/Save the maqsam template/);
});

test('rejected sends remain visible as errors and never show queued success',async()=>{
  const page=ui();await flush();fill(page);await preview(page);review(page);page.error();
  page.nodes.get('manual-send').listeners.click();await flush();
  assert.match(page.nodes.get('manual-notice').textContent,/Preview and review again/);
  assert.equal(page.data.total,0);
});
