import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import * as appointmentFilters from '../static/appointment-filters.mjs';
import {makeDocument} from './ui_dom.mjs';

const template=readFileSync(new URL('../templates/workflow.html',import.meta.url),'utf8');
const script=readFileSync(new URL('../static/workflow.js',import.meta.url),'utf8').replace(/init\(\);\s*$/, '');
const staffConfirmation=readFileSync(new URL('../static/staff-confirmation.js',import.meta.url),'utf8');
const calls=[1,2].map(n=>({id:'row-'+n,call_id:'call-'+n,batch_id:'old-report',filename:'Earlier report',patient_name:'Patient '+n,
  phone:'+96650000000'+n,doctor:'Doctor',date:'2026-10-01',time:'12:00',attempts:[],
  call:{id:'call-'+n,created:1790840000+n,status:'terminated',patient_response:'CONFIRMED'}}));
function ui(storage=new Map()) {
  const document=makeDocument(template),nodes=document.nodes,requests=[];
  const storageApi={getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)};
  const context=vm.createContext({document,localStorage:storageApi,sessionStorage:storageApi,FormData:class {},Event,
    window:{addEventListener(){}},location:{hash:''},setInterval(){},console,sampleCalls:structuredClone(calls),filtersForTests:appointmentFilters,
    fetch:async(path,options)=>{requests.push({path,options});return {ok:true,json:async()=>({rows:structuredClone(calls),total:2,offset:0,limit:50})};}});
  vm.runInContext(staffConfirmation,context);vm.runInContext(script,context);
  vm.runInContext('appointmentFilters=filtersForTests;setupFilters();',context);
  return {nodes,context,document,requests,run:code=>vm.runInContext(code,context)};
}

test('results load from saved history with no selected report and after a fresh page load',async()=>{
  for(let reload=0;reload<2;reload++){
    const page=ui();
    await page.run('refreshHistory()');
    assert.match(page.nodes.get('result-list').text,/Patient 1/);
    assert.match(page.nodes.get('result-list').text,/Patient 2/);
    assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export');
    // Downloading or switching the report cannot replace the saved history.
    page.run("batch={rows:[]}; renderResults();");
    assert.equal(page.nodes.get('result-list').children.length,2);
  }
});

test('a stale saved report selection falls back to an available report',()=>{
  const page=ui(new Map([['appointment-selected-report','deleted-report']]));
  page.run("overview={batches:[{id:'current',filename:'Current',target:'2026-10-01'}],unresolved:[]}; renderOverview();");
  assert.equal(page.nodes.get('batch-select').value,'current');
  assert.equal(page.nodes.get('history-report').value,'');
});

test('history report filter and next page request the matching saved calls',async()=>{
  const page=ui();
  const requests=[];
  page.context.fetch=async path=>{requests.push(path);return {ok:true,json:async()=>({rows:calls,total:100,offset:0,limit:50})};};
  page.nodes.get('history-report').value='old-report';
  await page.run('refreshHistory()');
  assert.match(requests.at(-1),/batch_id=old-report/);
  assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export?batch_id=old-report');
  page.nodes.get('history-next').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(requests.at(-1),/offset=50/);
  const results=page.nodes.get('results'),pager=page.nodes.get('history-next').parentElement;
  assert.ok(results.children.indexOf(pager)>results.children.indexOf(page.nodes.get('result-list')));
});

test('doctor options span all pages and filtering resets the page while preserving export and polling scope',async()=>{
  const page=ui(),requests=[],doctor="د. تجريبي & Test'Fixture";
  page.context.fetch=async path=>{requests.push(new URL(path,'http://localhost'));return {ok:true,json:async()=>({
    rows:calls,total:25,offset:Number(requests.at(-1).searchParams.get('offset')),limit:10,doctors:['Doctor',doctor]})};};
  await page.run('refreshHistory()');
  const select=page.nodes.get('history-doctor');
  assert.deepEqual(new Set(select.options.map(option=>option.value)),new Set(['','Doctor',doctor]));
  page.run('historyOffset=20');select.value=doctor;
  await select.listeners.change();
  assert.equal(requests.at(-1).searchParams.get('offset'),'0');
  assert.equal(requests.at(-1).searchParams.get('doctor'),doctor);
  assert.equal(new URL(page.nodes.get('history-export-link').href,'http://localhost').searchParams.get('doctor'),doctor);
  page.nodes.get('history-next').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).searchParams.get('offset'),'10');
  assert.equal(requests.at(-1).searchParams.get('doctor'),doctor);
  const option=select.options[1];
  await page.run('refreshHistory({poll:true})');
  assert.equal(select.value,doctor);
  assert.equal(select.options[1],option);
  assert.equal(requests.at(-1).searchParams.get('doctor'),doctor);
  select.value='';await select.listeners.change();
  assert.equal(requests.at(-1).searchParams.get('offset'),'0');
  assert.equal(requests.at(-1).searchParams.has('doctor'),false);
  assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export');
});

test('changing reports or opening a patient clears a previous doctor filter',async()=>{
  const page=ui();
  page.nodes.get('history-doctor').value='Previous doctor';page.run('historyOffset=20');
  page.run("historySearch='Previous name';$('history-search').value=historySearch;");
  page.nodes.get('history-report').value='another-report';page.nodes.get('history-report').listeners.change();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(page.nodes.get('history-doctor').value,'');
  assert.match(page.requests.at(-1).path,/offset=0&limit=10&batch_id=another-report/);
  assert.doesNotMatch(page.requests.at(-1).path,/doctor=/);
  assert.equal(page.nodes.get('history-search').value,'');
  assert.doesNotMatch(page.requests.at(-1).path,/search=/);
  page.nodes.get('history-doctor').value='Previous doctor';
  page.run("historySearch='Previous name';$('history-search').value=historySearch;");
  await page.run("showPatientHistory({appointment_id:'patient-1',patient_name:'Patient'})");
  assert.equal(page.nodes.get('history-doctor').value,'');
  assert.match(page.requests.at(-1).path,/appointment_id=patient-1/);
  assert.doesNotMatch(page.requests.at(-1).path,/doctor=/);
  assert.equal(page.nodes.get('history-search').value,'');
  assert.doesNotMatch(page.requests.at(-1).path,/search=/);
});

test('submitted name searches combine with filters, page from the start, and persist in polling and exports',async()=>{
  const page=ui(),requests=[],name="مراجع & Test'Fixture";
  page.context.fetch=async path=>{const url=new URL(path,'http://localhost');requests.push(url);return {ok:true,json:async()=>({
    rows:calls,total:25,offset:Number(url.searchParams.get('offset')),limit:10,doctors:['Doctor']})};};
  page.nodes.get('history-report').value='old-report';page.nodes.get('history-doctor').value='Doctor';
  page.nodes.get('history-attention').value='1';
  page.run("historyOffset=20;historyAppointment='previous-patient';historyPatientName='Previous patient';");
  const input=page.nodes.get('history-search');input.value='  '+name+'  ';
  input.dispatchEvent(new Event('input'));assert.equal(requests.length,0);
  let prevented=false;
  await page.nodes.get('history-search-form').listeners.submit({preventDefault(){prevented=true;}});
  assert.equal(prevented,true);
  const query=requests.at(-1).searchParams;
  assert.equal(query.get('search'),name);assert.equal(query.get('offset'),'0');
  assert.equal(query.get('doctor'),'Doctor');assert.equal(query.get('batch_id'),'old-report');
  assert.equal(query.get('attention'),'1');assert.equal(query.has('appointment_id'),false);
  const exported=new URL(page.nodes.get('history-export-link').href,'http://localhost').searchParams;
  assert.equal(exported.get('search'),name);assert.equal(exported.get('doctor'),'Doctor');
  assert.equal(exported.get('batch_id'),'old-report');assert.equal(exported.get('attention'),'1');
  page.nodes.get('history-next').listeners.click();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).searchParams.get('offset'),'10');
  assert.equal(requests.at(-1).searchParams.get('search'),name);
  page.nodes.get('history-display').value='attempts';page.nodes.get('history-display').listeners.change();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.at(-1).searchParams.get('search'),name);
  assert.equal(requests.at(-1).searchParams.get('view'),'attempts');
  input.value='Unsubmitted name';await page.run('refreshHistory({poll:true})');
  assert.equal(requests.at(-1).searchParams.get('search'),name);
  assert.equal(input.value,'Unsubmitted name');
  await page.nodes.get('history-search-clear').listeners.click();
  assert.equal(input.value,'');assert.equal(requests.at(-1).searchParams.get('offset'),'0');
  assert.equal(requests.at(-1).searchParams.has('search'),false);
  assert.equal(requests.at(-1).searchParams.get('doctor'),'Doctor');
  assert.equal(new URL(page.nodes.get('history-export-link').href,'http://localhost').searchParams.has('search'),false);
});

test('an earlier name search cannot overwrite a newer search or its export',async()=>{
  const page=ui();let finishFirst;
  page.context.fetch=()=>new Promise(resolve=>finishFirst=()=>resolve({ok:true,json:async()=>({rows:calls,total:2,offset:0,limit:10})}));
  page.nodes.get('history-search').value='First';
  const first=page.nodes.get('history-search-form').listeners.submit({preventDefault(){}});
  page.context.fetch=async()=>({ok:true,json:async()=>({rows:[],total:0,offset:0,limit:10})});
  page.nodes.get('history-search').value='Second';
  await page.nodes.get('history-search-form').listeners.submit({preventDefault(){}});
  finishFirst();await first;
  assert.equal(page.run('history.total'),0);
  assert.equal(page.nodes.get('history-search').value,'Second');
  assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export?search=Second');
});

test('a delayed response cannot replace a newer doctor selection or export',async()=>{
  const page=ui();let finishFirst;
  page.context.fetch=()=>new Promise(resolve=>finishFirst=()=>resolve({ok:true,json:async()=>({rows:calls,total:2,offset:0,limit:10,doctors:['First']})}));
  page.nodes.get('history-doctor').value='First';const first=page.run('refreshHistory()');
  page.context.fetch=async()=>({ok:true,json:async()=>({rows:[],total:0,offset:0,limit:10,doctors:['First','Second']})});
  page.nodes.get('history-doctor').value='Second';await page.nodes.get('history-doctor').listeners.change();
  finishFirst();await first;
  assert.equal(page.run('history.total'),0);
  assert.equal(page.nodes.get('history-doctor').value,'Second');
  assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export?doctor=Second');
});

test('the visible appointment list defaults to callable patients',()=>{
  const page=ui();
  page.run('resetFilters()');
  assert.equal(page.nodes.get('row-filter').value,'eligible');
});

test('upload stays collapsed while loading and opens only when no appointments exist',()=>{
  const page=ui();
  page.run("controls=()=>{};setUploadOpen(false);renderBatch();");
  assert.equal(page.nodes.get('upload-panel').classList.contains('hidden'),true);
  page.run('overview={batches:[]};renderBatch();');
  assert.equal(page.nodes.get('upload-panel').classList.contains('hidden'),false);
});

test('Start calls sends zero retries even if an old selection still contains three',async()=>{
  const page=ui();
  const requests=[];
  page.context.fetch=async(path,options)=>{requests.push([path,JSON.parse(options.body)]);return {ok:true,json:async()=>({})};};
  page.run("controls=()=>{};renderRows=()=>{};refresh=async()=>{};batch={id:'selected',revision:7};$('audio-reviewed').checked=true;$('retry-limit').value='3';$('calling-date').value='2026-10-19';");
  page.nodes.get('start-button').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests[0][0],'/api/batches/selected/start');
  assert.deepEqual(requests[0][1],{revision:7,reviewed:true,max_retries:0,start_mode:'scheduled',calling_date:'2026-10-19',calling_time:'13:00'});
});

test('retry controls are retained but hidden and disabled for staff and administrators',()=>{
  for(const role of ['staff','admin']){
    const page=ui();seedBatch(page);
    page.context.operatorRole=role;
    page.run('overview.user.role=operatorRole;overview.automatic_retries_enabled=false;overview.retry_limit=3;renderOverview();syncChoices();');
    const select=page.nodes.get('retry-limit'),rule=page.nodes.get('retry-rule');
    assert.equal(rule.hidden,true);assert.equal(rule.classList.contains('hidden'),true);
    assert.equal(select.disabled,true);assert.equal(select.value,'0');
    assert.equal(select.options.length,4);
    const choices=page.document.querySelector('[data-choice-for="retry-limit"]').children;
    assert.equal(choices.length,4);assert.ok(choices.every(button=>button.disabled));
    choices[3].listeners.click();assert.equal(select.value,'0');
    select.value='3';select.listeners.change();assert.equal(select.value,'0');
    assert.equal(page.requests.length,0);
    page.run('renderOverview();');
    assert.equal(select.value,'0');assert.equal(rule.hidden,true);
  }
});

function seedBatch(page) {
  page.run(`language='en';overview={user:{role:'admin'},batches:[{id:'report',filename:'Appointments.xlsx',target:'2026-10-19'}],unresolved:[],connection_ready:true,retry_plans:[],operation:{mode:'pilot'},retry_limit:3,max_active_calls:1};
    batch={id:'report',filename:'Appointments.xlsx',revision:1,state:'review',report_dates:['2026-10-19'],can_start:false,
      counts:{patients:2,eligible:1,available:2,excluded:0,called:0,followup:0,audio_ready:0,active:0},
      rows:[{id:'one',patient_name:'Patient',doctor:'Doctor A',phone:'+966500000104',date:'2026-10-19',time:'14:00',language:'ar',status:'Unconfirmed',selected:1,reasons:[],audio_state:'not_prepared',script:'Appointment script'},
        {id:'two',patient_name:'Sample',doctor:'Doctor B',phone:'+966500000105',date:'2026-10-19',time:'15:00',language:'en',status:'Unconfirmed',selected:0,reasons:[],audio_state:'not_prepared'}]};
    renderOverview();renderBatch();showView('appointments');`);
}

test('appointment paging preserves selection across pages and searches the whole report',async()=>{
  const page=ui();seedBatch(page);
  page.run(`batch.rows=Array.from({length:23},(_,i)=>({...batch.rows[0],id:'patient-'+i,patient_name:'Patient '+i}));
    batch.counts.eligible=23;batch.counts.available=23;batch.counts.patients=23;renderBatch();`);
  assert.equal(page.nodes.get('appointment-rows').children.length,10);
  page.nodes.get('appointments-next').listeners.click();
  assert.match(page.nodes.get('appointment-rows').text,/Patient 10/);
  page.run('renderBatch()');
  assert.equal(page.nodes.get('appointments-page-count').textContent,'11–20 / 23');
  const saved=JSON.parse(page.run('JSON.stringify(batch)'));saved.revision++;
  page.context.fetch=async(path,options)=>{
    assert.equal(path,'/api/batches/report/selection');
    assert.equal(JSON.parse(options.body).row_ids.length,23);
    return {ok:true,json:async()=>({batch:saved})};
  };
  await page.nodes.get('auto-select').listeners.click();
  assert.equal(page.nodes.get('appointments-page-count').textContent,'11–20 / 23');
  page.nodes.get('appointment-search').value='Patient 22';page.nodes.get('appointment-search').listeners.input();
  assert.equal(page.nodes.get('appointment-rows').children.length,1);
  assert.match(page.nodes.get('appointment-rows').text,/Patient 22/);
  assert.equal(page.nodes.get('appointments-pager').hidden,true);
});

test('recording pages keep playing audio stable during refresh and stop it when changing page',()=>{
  const page=ui();seedBatch(page);
  page.run(`batch.rows=Array.from({length:12},(_,i)=>({...batch.rows[0],id:'audio-'+i,patient_name:'Patient '+i,preview_url:'/audio/'+i}));renderAudio();`);
  assert.equal(page.nodes.get('audio-list').children.length,5);
  const player=page.nodes.get('audio-list').querySelector('audio');player.paused=false;
  page.run("batch.rows[0].script='Updated script';renderAudio();");
  assert.equal(page.nodes.get('audio-list').querySelector('audio'),player);
  page.nodes.get('audio-next').listeners.click();
  assert.equal(player.paused,true);
  assert.equal(page.nodes.get('audio-page-count').textContent,'6–10 / 12');
  assert.match(page.nodes.get('audio-list').text,/Patient 5/);
  assert.equal(page.requests.length,0);
});

test('report pickers exclude all call jobs and recover a previously selected Friday reminder',()=>{
  const page=ui(new Map([['appointment-selected-report','friday']]));
  page.run(`overview={batches:[{id:'friday',kind:'call_task',task_type:'saturday_reminder',report_id:'report'},
    {id:'manual',kind:'call_task',task_type:'no_response',report_id:'report'},
    {id:'report',kind:'report',filename:'Appointments.xlsx',target:'2026-10-24'}],unresolved:[]};renderOverview();`);
  assert.deepEqual(page.nodes.get('batch-select').children.map(option=>option.value),['report']);
  assert.deepEqual(page.nodes.get('history-report').children.map(option=>option.value),['','report']);
  assert.equal(page.nodes.get('batch-select').value,'report');
  assert.equal(page.requests.length,0);
});

test('opening a callback preserves report selection through polling and returns to its report',async()=>{
  const storage=new Map(),page=ui(storage);seedBatch(page);
  const report=JSON.parse(page.run('JSON.stringify(batch)'));
  const task={...structuredClone(report),id:'callback',kind:'call_task',task_type:'no_response',report_id:'report',
    parent_report:{id:'report',filename:'Appointments.xlsx'},rows:[structuredClone(report.rows[0])]};
  const overview=JSON.parse(page.run('JSON.stringify(overview)'));overview.batches.push({id:'callback',kind:'call_task',report_id:'report'});
  const writes=[];
  page.context.fetch=async(path,options)=>{if(options?.body)writes.push(path);return {ok:true,json:async()=>
    path==='/api/workflow'?overview:path.startsWith('/api/workflow/history?')?{rows:[],total:0,offset:0,limit:50}:
    {batch:structuredClone(path==='/api/batches/callback'?task:report)}};};
  await page.run("selectBatch('callback')");
  assert.equal(page.run('batch.id'),'callback');
  assert.equal(page.run('activeView'),'calling');
  assert.equal(page.nodes.get('batch-select').value,'report');
  assert.equal(storage.get('appointment-selected-report'),'report');
  assert.match(page.nodes.get('call-task-title').text,/Staff callback/);
  await page.run('refresh()');
  assert.equal(page.run('batch.id'),'callback');
  page.nodes.get('back-to-report').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(page.run('batch.id'),'report');
  assert.equal(page.run('activeView'),'appointments');
  assert.equal(page.nodes.get('call-task-context').classList.contains('hidden'),true);
  assert.equal(writes.length,0);
});

test('completed reports show patients and the latest appointment result instead of an empty callable filter',()=>{
  const page=ui();seedBatch(page);
  page.run(`batch.counts.eligible=0;batch.counts.available=0;batch.counts.called=2;batch.state='complete';
    batch.rows.forEach(row=>{row.call_id='original';row.activity={latest_call:{patient_response:'CONFIRMED',created:1790840000},attempt_count:3,upcoming:[],reminders:[]};});
    filterBatchId='';renderBatch();`);
  assert.equal(page.nodes.get('row-filter').value,'all');
  assert.equal(page.nodes.get('appointment-rows').children.length,2);
  assert.match(page.nodes.get('appointment-rows').text,/Attendance confirmed/);
  assert.equal(page.nodes.get('batch-name').textContent,'Appointments.xlsx');
  assert.equal(page.nodes.get('eligible-summary').textContent,'2 appointments · 0 need follow-up');
  assert.match(page.nodes.get('appointment-rows').text,/3 call attempts/);
  assert.equal(page.requests.length,0);
});

test('patient details show upcoming calls and link directly to that appointments follow-up',async()=>{
  const page=ui();seedBatch(page);
  page.run(`batch.rows[0].appointment_id='booking-1';batch.rows[0].activity={latest_call:{patient_response:'CONFIRMED',created:1790840000},
    attempt_count:2,reminders:[],upcoming:[{retry_kind:'saturday_reminder',state:'scheduled',due:1792743600,batch_id:'friday',saturday_plan_id:'plan'}]};renderRows();`);
  const row=page.nodes.get('appointment-rows').children[0];
  const details=row.querySelector('details');
  row.querySelectorAll('button').find(button=>button.textContent==='Patient').listeners.click();
  assert.equal(details.open,true);
  assert.match(details.text,/Friday reminder for Saturday appointment/);
  assert.match(details.text,/Cancel extra call only/);
  page.run('renderRows()');
  assert.equal(page.nodes.get('appointment-rows').children[0].querySelector('details').open,true);
  page.nodes.get('appointment-rows').querySelectorAll('button').find(button=>button.textContent==='Open this appointment’s follow-up').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(page.requests.at(-1).path,/appointment_id=booking-1/);
  assert.equal(page.nodes.get('history-patient-name').textContent,'Patient');
  assert.equal(page.run('activeView'),'results');
  assert.equal(page.requests.filter(request=>request.options?.body).length,0);
});

test('follow-up defaults to appointment summaries and retains the every-attempt view',async()=>{
  const page=ui();
  await page.run('refreshHistory()');
  assert.match(page.requests.at(-1).path,/view=appointments/);
  page.nodes.get('history-display').value='attempts';
  page.nodes.get('history-display').listeners.change();
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(page.requests.at(-1).path,/view=attempts/);
  assert.equal(page.nodes.get('history-export-link').href,'/api/workflow/history/export');
});

for(const [button,mode,selected,count] of [['auto-select','filtered',1,1],['select-none','none',0,0]]){
  test(`${button} updates checkboxes from the saved response without waiting for history`,async()=>{
    const page=ui();seedBatch(page);
    const saved=JSON.parse(page.run('JSON.stringify(batch)'));
    saved.revision=2;saved.counts.eligible=count;saved.counts.excluded=2-count;
    saved.rows[0].selected=0;saved.rows[1].selected=selected;
    const requests=[];
    page.context.fetch=async(path,options)=>{
      requests.push(path);
      if(path!=='/api/batches/report/selection')throw new Error('Unrelated refresh is unavailable');
      assert.deepEqual(JSON.parse(options.body),selected?{mode,row_ids:['two'],revision:1}:{mode,revision:1});
      return {ok:true,json:async()=>({batch:saved})};
    };
    const doctor=selected?'Doctor B':'Doctor A';
    page.nodes.get('doctor-filter').value=doctor;page.nodes.get('doctor-filter').listeners.change();
    await page.nodes.get(button).listeners.click();
    assert.equal(page.nodes.get('appointment-rows').querySelector('input').checked,Boolean(selected));
    assert.equal(page.nodes.get('eligible-summary').textContent,`${count} of 2 valid appointments selected`);
    assert.equal(page.nodes.get('doctor-filter').value,doctor);
    assert.equal(page.run('batch.revision'),2);
    assert.deepEqual(requests,['/api/batches/report/selection']);
    assert.equal(page.nodes.get(button).disabled,false);
    assert.equal(page.nodes.get('selection-status').textContent,selected?'Selected 1 from this view; other selections cleared.':'Selection cleared.');
    page.nodes.get('clear-filters').listeners.click();
    assert.deepEqual(page.nodes.get('appointment-rows').querySelectorAll('input').map(input=>input.checked),[false,Boolean(selected)]);
    assert.equal(requests.length,1);
  });
}

test('Select filtered selects all eligible appointments when no filters narrow the view',async()=>{
  const page=ui();seedBatch(page);
  page.run('batch.rows[1].selected=1;batch.counts.eligible=2;renderBatch();');
  const saved=JSON.parse(page.run('JSON.stringify(batch)'));saved.revision=2;
  page.context.fetch=async(path,options)=>{
    assert.equal(path,'/api/batches/report/selection');
    assert.deepEqual(JSON.parse(options.body),{mode:'filtered',row_ids:['one','two'],revision:1});
    return {ok:true,json:async()=>({batch:saved})};
  };
  await page.nodes.get('auto-select').listeners.click();
  assert.equal(page.nodes.get('selection-status').textContent,'Selected 2 from this view; other selections cleared.');
  page.run("language='ar';applyLanguage();");
  assert.match(page.nodes.get('selection-status').textContent,/نتائج التصفية/);
  assert.match(page.nodes.get('selection-status').textContent,/2/);
});

test('Select filtered combines all active filters and omits excluded and already called rows',async()=>{
  const page=ui();seedBatch(page);
  page.run(`batch.rows.push(
    {...batch.rows[1],id:'other-doctor',doctor:'Doctor A'},
    {...batch.rows[1],id:'confirmed',status:'Confirmed',reasons:['not_unconfirmed']},
    {...batch.rows[1],id:'no-phone',phone:'',reasons:['missing_phone']},
    {...batch.rows[1],id:'called',call_id:'previous-call',selected:1},
    {...batch.rows[1],id:'waiting',reasons:['waiting_list']});renderBatch();`);
  const saved=JSON.parse(page.run('JSON.stringify(batch)'));
  saved.revision=2;saved.rows[0].selected=0;saved.rows[1].selected=1;
  page.nodes.get('row-filter').value='all';
  page.nodes.get('doctor-filter').value='Doctor B';
  page.nodes.get('status-filter').value='unconfirmed';
  page.nodes.get('phone-filter').value='present';
  page.nodes.get('appointment-search').value='Sample';
  page.nodes.get('appointment-search').listeners.input();
  assert.equal(page.nodes.get('appointment-rows').children.length,3);
  page.context.fetch=async(path,options)=>{
    assert.equal(path,'/api/batches/report/selection');
    assert.deepEqual(JSON.parse(options.body),{mode:'filtered',row_ids:['two'],revision:1});
    return {ok:true,json:async()=>({batch:saved})};
  };
  await page.nodes.get('auto-select').listeners.click();
  assert.deepEqual(page.nodes.get('appointment-rows').querySelectorAll('input').map(input=>input.checked),[true,false,false]);
});

test('Select filtered with no eligible matches clears the selection and explains the empty result',async()=>{
  const page=ui();seedBatch(page);
  const saved=JSON.parse(page.run('JSON.stringify(batch)'));
  saved.revision=2;saved.counts.eligible=0;saved.rows.forEach(row=>row.selected=0);
  page.nodes.get('appointment-search').value='No matches';page.nodes.get('appointment-search').listeners.input();
  page.context.fetch=async(path,options)=>{
    assert.deepEqual(JSON.parse(options.body),{mode:'filtered',row_ids:[],revision:1});
    return {ok:true,json:async()=>({batch:saved})};
  };
  await page.nodes.get('auto-select').listeners.click();
  assert.equal(page.nodes.get('selection-status').textContent,'No eligible appointments match these filters. Selection cleared.');
  page.nodes.get('clear-filters').listeners.click();
  assert.deepEqual(page.nodes.get('appointment-rows').querySelectorAll('input').map(input=>input.checked),[false,false]);
});

test('individual selection shows save errors beside the button, restores the checkbox, and can be retried',async()=>{
  const page=ui();seedBatch(page);
  const saved=JSON.parse(page.run('JSON.stringify(batch)'));
  saved.revision=2;saved.rows[0].selected=0;saved.counts.eligible=0;saved.counts.excluded=2;
  let succeed=false;
  const requests=[];
  page.context.fetch=async(path,options)=>{
    requests.push([path,JSON.parse(options.body)]);
    return {ok:succeed,json:async()=>succeed?{batch:saved}:{error:'review_changed'}};
  };
  let checkbox=page.nodes.get('appointment-rows').querySelector('input');
  checkbox.checked=false;await checkbox.listeners.change();
  assert.equal(page.nodes.get('appointment-rows').querySelector('input').checked,true);
  assert.equal(page.nodes.get('selection-status').classList.contains('bad'),true);
  assert.equal(page.nodes.get('selection-status').textContent,page.run("t('review_changed')"));
  assert.equal(page.nodes.get('auto-select').disabled,false);
  succeed=true;checkbox=page.nodes.get('appointment-rows').querySelector('input');
  checkbox.checked=false;await checkbox.listeners.change();
  assert.equal(page.nodes.get('appointment-rows').querySelector('input').checked,false);
  assert.equal(page.nodes.get('selection-status').textContent,'Saved: 0 of 2 eligible appointments selected.');
  assert.equal(page.nodes.get('selection-status').classList.contains('bad'),false);
  assert.deepEqual(requests,[1,2].map(()=>['/api/batches/report/selection',{mode:'row',row_id:'one',selected:false,revision:1}]));
});

test('a background refresh started before selection cannot undo the saved checkboxes',async()=>{
  const page=ui();seedBatch(page);
  const stale=JSON.parse(page.run('JSON.stringify(batch)')),overview=JSON.parse(page.run('JSON.stringify(overview)'));
  const saved=structuredClone(stale);saved.revision=2;saved.rows[1].selected=1;saved.counts.eligible=2;
  let releaseRead,readStarted;
  const started=new Promise(resolve=>readStarted=resolve);
  page.context.fetch=async(path)=>{
    if(path==='/api/workflow')return {ok:true,json:async()=>overview};
    if(path.startsWith('/api/workflow/history?'))return {ok:true,json:async()=>({rows:[],total:0,offset:0,limit:50})};
    if(path==='/api/batches/report/selection')return {ok:true,json:async()=>({batch:saved})};
    assert.equal(path,'/api/batches/report');
    readStarted();return new Promise(resolve=>releaseRead=()=>resolve({ok:true,json:async()=>({batch:stale})}));
  };
  const polling=page.run('refresh()');await started;
  await page.nodes.get('auto-select').listeners.click();
  releaseRead();await polling;
  assert.equal(page.run('batch.revision'),2);
  assert.deepEqual(page.nodes.get('appointment-rows').querySelectorAll('input').map(input=>input.checked),[true,true]);
  assert.equal(page.nodes.get('eligible-summary').textContent,'2 of 2 valid appointments selected');
});

test('workspace navigation shows one view and keeps selections and approval without sending',()=>{
  const page=ui();seedBatch(page);
  page.nodes.get('audio-reviewed').checked=true;
  for(const [hash,view] of [['#audio','calling'],['#results','results'],['#whatsapp-reminders','whatsapp'],['#message-settings','messages'],['#review','appointments']]){
    page.run(`navigateTo('${hash}',true)`);
    const visible=page.document.querySelectorAll('[data-workspace-view]').filter(n=>!n.classList.contains('hidden'));
    assert.deepEqual(visible.map(n=>n.dataset.workspaceView),[view]);
    assert.equal(page.document.querySelector('[aria-current="page"]').dataset.viewLink,view);
    assert.equal(page.run('batch.rows[0].selected'),1);
    assert.equal(page.nodes.get('audio-reviewed').checked,true);
  }
  assert.equal(page.requests.length,0);
});

test('filter buttons and search change visible rows without changing call selection',()=>{
  const page=ui();seedBatch(page);
  assert.equal(page.nodes.get('review').tag,'section');
  assert.equal(page.nodes.get('appointment-rows').children.length,2);
  const choices=page.document.querySelector('[data-choice-for="row-filter"]');
  choices.children.find(b=>b.dataset.value==='selected').listeners.click();
  assert.equal(page.nodes.get('appointment-rows').children.length,1);
  assert.equal(choices.children.find(b=>b.dataset.value==='selected').getAttribute('aria-pressed'),'true');
  page.nodes.get('appointment-search').value='No match';page.nodes.get('appointment-search').listeners.input();
  assert.equal(page.nodes.get('appointment-rows').children.length,0);
  assert.equal(page.nodes.get('filter-empty').classList.contains('hidden'),false);
  page.nodes.get('clear-filters').listeners.click();
  assert.equal(page.nodes.get('appointment-rows').children.length,2);
  assert.equal(page.run('JSON.stringify(batch.rows.map(r=>r.selected))'),'[1,0]');
  assert.equal(page.requests.length,0);
});

test('advanced filters remain discoverable and the upload button opens the form',()=>{
  const page=ui();seedBatch(page);
  const toggle=page.nodes.get('filter-toggle');toggle.listeners.click();
  assert.equal(toggle.getAttribute('aria-expanded'),'true');
  page.nodes.get('phone-filter').value='missing';page.nodes.get('phone-filter').listeners.change();
  toggle.listeners.click();
  assert.equal(page.nodes.get('more-filters').classList.contains('hidden'),true);
  assert.equal(toggle.classList.contains('has-filters'),true);
  page.nodes.get('clear-filters').listeners.click();
  assert.equal(toggle.classList.contains('has-filters'),false);
  page.nodes.get('upload-toggle').listeners.click();
  assert.equal(page.nodes.get('upload-panel').classList.contains('hidden'),false);
  assert.equal(page.nodes.get('upload-toggle').getAttribute('aria-expanded'),'true');
  assert.equal(page.requests.length,0);
});

test('recordings play outside the script details and starting calls still requires audio approval',()=>{
  const page=ui();seedBatch(page);
  page.run("batch.rows[0].preview_url='/preview.mp3';batch.rows[0].audio_state='ready';batch.counts.audio_ready=1;batch.can_start=true;renderBatch();");
  assert.equal(page.nodes.get('start-button').disabled,true);
  const player=page.nodes.get('audio-list').querySelector('audio');
  assert.equal(player.closest('details'),null);
  page.nodes.get('audio-reviewed').checked=true;page.nodes.get('audio-reviewed').listeners.change();
  assert.equal(page.nodes.get('start-button').disabled,false);
  page.run('batch.revision=2;renderBatch();');
  assert.equal(page.nodes.get('audio-reviewed').checked,false);
  assert.equal(page.nodes.get('start-button').disabled,true);
  assert.equal(page.requests.length,0);
});

test('administrator Start now chooses today and keeps the date picker available',async()=>{
  const page=ui();seedBatch(page);
  page.run("refresh=async()=>{};batch.can_start=true;batch.counts.audio_ready=1;$('audio-reviewed').checked=true;");
  page.nodes.get('calling-date').value='2026-12-01';
  page.document.querySelector('[data-choice-for="start-mode"]').children.find(b=>b.dataset.value==='now').listeners.click();
  assert.equal(page.nodes.get('calling-date').disabled,false);
  assert.equal(page.nodes.get('calling-date').value,page.run('callingToday()'));
  assert.equal(page.requests.length,0);
  page.nodes.get('start-button').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  const request=page.requests[0];assert.equal(request.path,'/api/batches/report/start');
  assert.deepEqual(JSON.parse(request.options.body),{revision:1,reviewed:true,max_retries:0,start_mode:'now',calling_date:page.run('callingToday()'),calling_time:'13:00'});
});

test('staff keep the date picker and see the configured time without administrator controls',()=>{
  const page=ui();seedBatch(page);
  page.run("overview.user.role='staff';overview.staff_call_time='13:00';renderOverview();controls();");
  assert.equal(page.nodes.get('calling-date').disabled,false);
  assert.equal(page.nodes.get('calling-time').disabled,true);
  assert.equal(page.nodes.get('start-mode').disabled,true);
  assert.equal(page.nodes.get('staff-schedule-settings').hidden,true);
  assert.match(page.nodes.get('staff-time-value').textContent,/1:00 PM/);
  page.nodes.get('calling-date').value='2099-10-08';page.nodes.get('calling-date').listeners.change();
  page.run("overview.staff_call_time='15:25';renderOverview();");
  assert.equal(page.nodes.get('calling-date').value,'2099-10-08');
  assert.equal(page.nodes.get('calling-time').value,'15:25');
  assert.match(page.nodes.get('staff-time-value').textContent,/3:25 PM/);
  assert.equal(page.requests.length,0);
});

test('administrator date and time drafts survive polling and saving the staff default',async()=>{
  const page=ui();seedBatch(page);
  const date=page.nodes.get('calling-date'),time=page.nodes.get('calling-time');
  date.value='2099-10-08';date.listeners.change();time.value='08:45';time.listeners.input();
  page.nodes.get('staff-call-time').value='15:25';page.nodes.get('staff-call-time').listeners.input();
  page.run("overview.staff_call_time='14:00';renderOverview();");
  assert.equal(date.value,'2099-10-08');assert.equal(time.value,'08:45');
  assert.equal(page.nodes.get('staff-call-time').value,'15:25');
  page.context.fetch=async(path,options)=>{assert.equal(path,'/api/workflow/call-schedule');assert.deepEqual(JSON.parse(options.body),{staff_call_time:'15:25'});return {ok:true,json:async()=>({staff_call_time:'15:25'})};};
  await page.nodes.get('staff-schedule-form').listeners.submit({preventDefault(){}});
  assert.equal(page.run('overview.staff_call_time'),'15:25');assert.equal(time.value,'08:45');
  page.context.fetch=async(path,options)=>{page.requests.push({path,options});return {ok:true,json:async()=>({})};};
  page.run("refresh=async()=>{};batch.can_start=true;$('audio-reviewed').checked=true;");
  page.nodes.get('start-button').listeners.click();await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(JSON.parse(page.requests[0].options.body),{revision:1,reviewed:true,max_retries:0,start_mode:'scheduled',calling_date:'2099-10-08',calling_time:'08:45'});
});

test('schedule card uses the saved date and time and distinguishes scheduled, running and paused',()=>{
  const page=ui();seedBatch(page);
  page.run("batch.start_after=new Date('2099-10-08T08:45:00+03:00').getTime()/1000;batch.state='running';batch.waiting_for_start=true;batch.can_start=false;renderBatch();");
  assert.equal(page.nodes.get('schedule-status').textContent,'Scheduled');
  assert.match(page.nodes.get('schedule-when').textContent,/8 October 2099.*8:45/);
  assert.equal(page.nodes.get('calling-date').value,'2099-10-08');assert.equal(page.nodes.get('calling-time').value,'08:45');
  assert.equal(page.nodes.get('calling-date').disabled,true);
  assert.equal(page.nodes.get('start-button').textContent,'Scheduled');
  assert.equal(page.nodes.get('start-button').disabled,true);
  assert.equal(page.nodes.get('pause-button').textContent,'Pause schedule');
  page.run("overview.staff_call_time='16:00';renderOverview();");
  assert.match(page.nodes.get('schedule-when').textContent,/8:45/);
  page.run("batch.waiting_for_start=false;renderBatch();");
  assert.equal(page.nodes.get('schedule-status').textContent,'Calls in progress');
  page.run("batch.state='paused';renderBatch();");
  assert.equal(page.nodes.get('schedule-status').textContent,'Schedule paused');
  assert.equal(page.nodes.get('calling-date').disabled,false);
  page.run("language='ar';applyLanguage();");
  assert.equal(page.nodes.get('schedule-status').textContent,'الجدولة متوقفة');
});

test('choosing a future date after Start now returns to scheduled mode',()=>{
  const page=ui();seedBatch(page);
  page.document.querySelector('[data-choice-for="start-mode"]').children.find(b=>b.dataset.value==='now').listeners.click();
  page.nodes.get('calling-date').value='2099-10-08';page.nodes.get('calling-date').listeners.change();
  assert.equal(page.nodes.get('start-mode').value,'scheduled');
  assert.equal(page.nodes.get('calling-time').disabled,false);
  assert.equal(page.nodes.get('schedule-status').textContent,'Not scheduled yet');
  assert.equal(page.nodes.get('start-button').textContent,'Schedule 1 calls');
});

test('follow-up details and unsaved notes survive navigation and refreshed call results',()=>{
  const page=ui();seedBatch(page);
  page.run("history={rows:[{...sampleCalls[0],needs_followup:true,followup_note:'',followup_done:false}],total:1,offset:0,limit:50};renderResults();");
  let detail=page.nodes.get('result-list').querySelector('details[data-call]');detail.open=true;
  const note=detail.querySelector('textarea');note.value='Waiting for the patient to call back';note.listeners.input();
  page.run("navigateTo('#review');history.rows[0].call.status='closing';renderResults();navigateTo('#results');");
  detail=page.nodes.get('result-list').querySelector('details[data-call]');
  assert.equal(detail.open,true);
  assert.equal(detail.querySelector('textarea').value,'Waiting for the patient to call back');
  assert.equal(page.requests.length,0);
});

function seedConfirmationRequest(page,state='accepted',delivery='sent'){
  seedBatch(page);
  page.context.confirmationFixture={id:'wa-confirmation',purpose:'waiting_answer',state,delivery_status:delivery,created:1790840100,due:1790840100};
  page.run(`history={rows:[{...sampleCalls[0],appointment_id:'booking-1',needs_followup:true,followup_done:false,
    call:{...sampleCalls[0].call,patient_response:'NO_RESPONSE'},
    activity:{latest_call:{...sampleCalls[0].call,patient_response:'NO_RESPONSE'},needs_followup:true,attempt_count:1,upcoming:[],reminders:[confirmationFixture]}}],total:1,offset:0,limit:10};
    batch.rows[0].appointment_id='booking-1';batch.rows[0].activity=history.rows[0].activity;renderRows();renderResults();`);
}

test('sent confirmation requests become the visible follow-up and appointment status while retaining the call result',()=>{
  const page=ui();seedConfirmationRequest(page);
  const result=page.nodes.get('result-list').children[0];
  assert.equal(result.querySelector('.result-heading').querySelector('.pill').text,'WhatsApp sent · awaiting reply');
  assert.equal(result.classList.contains('has-confirmation-request'),true);
  assert.match(result.querySelector('.confirmation-request-summary').text,/WhatsApp confirmation request/);
  const card=result.querySelector('.confirmation-request-card');
  assert.match(card.text,/Request created:/);
  assert.match(result.querySelector('.activity-body').text,/Latest call result: No response/);
  assert.equal(result.querySelector('form').querySelector('input').checked,false);
  assert.equal(page.run('history.rows[0].call.patient_response'),'NO_RESPONSE');
  assert.equal(page.run('history.rows[0].activity.needs_followup'),true);
  assert.equal(page.nodes.get('appointment-rows').children[0].querySelector('.appointment-activity').querySelector('.pill').text,'WhatsApp sent · awaiting reply');
  assert.equal(page.requests.length,0);
});

test('confirmation status tracks delivery without treating queued, accepted or failed messages as sent',()=>{
  const page=ui();seedConfirmationRequest(page,'scheduled','');
  const states=[['scheduled','','WhatsApp confirmation queued','pending'],['submitting','','WhatsApp confirmation sending','pending'],
    ['accepted','','WhatsApp accepted · awaiting send','pending'],['accepted','sent','WhatsApp sent · awaiting reply','waiting'],
    ['accepted','delivered','WhatsApp delivered · awaiting reply','waiting'],['accepted','seen','WhatsApp read · awaiting reply','waiting'],
    ['accepted','failed','WhatsApp delivery failed','problem'],['failed','','WhatsApp delivery failed','problem'],
    ['blocked','','WhatsApp request needs review','problem'],['uncertain','','WhatsApp send unverified','problem'],
    ['expired','','WhatsApp request expired','problem'],['cancelled','','WhatsApp request cancelled','inactive']];
  const detail=page.nodes.get('result-list').querySelector('details[data-call]');detail.open=true;
  const note=detail.querySelector('textarea');note.value='Waiting for a reply';note.listeners.input();
  for(const [state,delivery,label,tone] of states){
    page.context.nextConfirmationState={state,delivery_status:delivery};
    page.run('Object.assign(confirmationFixture,nextConfirmationState);renderResults();renderRows();');
    const badge=page.nodes.get('result-list').querySelector('.result-heading').querySelector('.pill');
    assert.equal(badge.text,label);assert.equal(badge.classList.contains(tone),true);
    assert.equal(page.nodes.get('appointment-rows').children[0].querySelector('.appointment-activity').querySelector('.pill').text,label);
    const detail=page.nodes.get('result-list').querySelector('details[data-call]');
    assert.equal(detail.open,true);assert.equal(detail.querySelector('textarea').value,'Waiting for a reply');
    assert.equal(detail.querySelector('input').checked,false);
  }
  assert.equal(page.requests.length,0);
});

test('later call responses, staff confirmation and completed follow-up supersede awaiting-reply status',()=>{
  for(const response of ['CONFIRMED','CANCEL','RESCHEDULE']){
    const page=ui();seedConfirmationRequest(page);
    page.context.nextResponse=response;
    page.run('history.rows[0].call.patient_response=nextResponse;history.rows[0].activity.latest_call.patient_response=nextResponse;renderResults();');
    const result=page.nodes.get('result-list');
    assert.equal(result.querySelector('.result-heading').querySelector('.pill').text,page.run('t(nextResponse)'));
    assert.doesNotMatch(result.text,/awaiting reply/);
    assert.match(result.querySelector('.confirmation-request-card').text,/WhatsApp sent/);
  }
  for(const update of ["history.rows[0].activity.staff_confirmation={source:'patient_call',at:1}",
    "history.rows[0].call.whatsapp={staff_confirmation:{source:'patient_call',at:1}}",
    'history.rows[0].followup_done=true','history.rows[0].activity.needs_followup=false']){
    const page=ui();seedConfirmationRequest(page);page.run(update+';renderResults();');
    assert.doesNotMatch(page.nodes.get('result-list').text,/awaiting reply/);
    if(update.includes('staff_confirmation'))assert.equal(page.nodes.get('result-list').querySelector('.result-heading').querySelector('.pill').text,'Confirmed by staff');
  }
});

test('only unanswered-call confirmation messages change follow-up, while individual call history keeps the actual outcome',()=>{
  const page=ui();seedConfirmationRequest(page);
  for(const purpose of ['reminder','saturday_reminder','confirmed']){
    page.context.nextPurpose=purpose;page.run('confirmationFixture.purpose=nextPurpose;renderResults();');
    assert.equal(page.nodes.get('result-list').querySelector('.result-heading').querySelector('.pill').text,page.run("t('NO_RESPONSE')"));
    assert.equal(page.nodes.get('result-list').querySelector('.confirmation-request-card'),null);
  }
  page.run("confirmationFixture.purpose='waiting_answer';history.rows[0].activity.reminders.push({...confirmationFixture,id:'older',created:1,state:'failed',delivery_status:'failed'});renderResults();");
  assert.equal(page.nodes.get('result-list').querySelector('.result-heading').querySelector('.pill').text,'WhatsApp sent · awaiting reply');
  page.run('history.rows[0].activity=null;renderResults();');
  assert.equal(page.nodes.get('result-list').querySelector('.result-heading').querySelector('.pill').text,page.run("t('NO_RESPONSE')"));
});

test('confirmation status translates to Arabic and its message link opens the related WhatsApp report without sending',async()=>{
  const page=ui();let appointment;
  page.context.window.refreshWhatsappReminders=async key=>{appointment=key;};
  seedConfirmationRequest(page);
  page.run("language='ar';applyLanguage();");
  const result=page.nodes.get('result-list');
  assert.equal(result.querySelector('.result-heading').querySelector('.pill').text,'تم إرسال واتساب · بانتظار رد المريض');
  assert.equal(result.querySelector('.confirmation-request-summary').text,'طلب تأكيد الموعد عبر واتساب');
  page.run("language='en';applyLanguage();");
  const view=result.querySelector('.confirmation-request-card').querySelector('button');
  assert.equal(view.text,'View WhatsApp message');await view.listeners.click();
  assert.equal(appointment,'booking-1');
  assert.equal(page.nodes.get('whatsapp-view').classList.contains('hidden'),false);
  assert.equal(page.requests.length,0);
});

test('Arabic and English update the navigation and filter buttons without resetting the chosen view',()=>{
  const page=ui();seedBatch(page);
  page.run("history.doctors=['Doctor A'];$('history-doctor').value='Doctor A';");
  page.run("navigateTo('#audio');language='ar';applyLanguage();");
  assert.equal(page.document.documentElement.dir,'rtl');
  assert.match(page.nodes.get('workspace-title').text,/التسجيلات/);
  assert.equal(page.nodes.get('history-doctor').options[0].textContent,page.run("t('allDoctors')"));
  assert.equal(page.nodes.get('history-doctor').value,'Doctor A');
  assert.equal(page.document.querySelector('label[for="history-search"]').textContent,'بحث باسم المريض');
  page.run("language='en';applyLanguage();");
  assert.equal(page.document.documentElement.dir,'ltr');
  assert.equal(page.nodes.get('workspace-title').text,'Recordings & calls');
  assert.equal(page.document.querySelector('[data-choice-for="start-mode"]').getAttribute('aria-label'),'Start option');
  assert.equal(page.nodes.get('calling-view').classList.contains('hidden'),false);
  assert.equal(page.nodes.get('history-doctor').options[0].textContent,'All doctors');
  assert.equal(page.document.querySelector('label[for="history-search"]').textContent,'Search patient name');
  assert.equal(page.nodes.get('history-doctor').value,'Doctor A');
});

test('staff confirmation stays open during polling and preserves the original call result',async()=>{
  const page=ui();seedBatch(page);
  page.run("history={rows:[{...sampleCalls[0],needs_followup:true,staff_confirmation_action:{available:true},call:{...sampleCalls[0].call,patient_response:'NO_RESPONSE'}}],total:1,offset:0,limit:50};renderResults();");
  page.context.fetch=async()=>({ok:true,json:async()=>({appointment:{patient_name:'Sample',doctor:'Doctor',date:'2026-10-23',time:'14:00',phone:'+966500000104'},
    preview:{text:'Sample reminder'},due:1,enabled:false,revision:'revision'})});
  const editor=page.nodes.get('result-list').querySelector('.staff-confirmation');
  await editor.querySelector('button').listeners.click();
  const note=editor.querySelector('textarea');note.value='Patient called reception';
  page.run("history.rows[0].call.detail='Updated during polling';renderResults();");
  assert.equal(page.nodes.get('result-list').querySelector('.staff-confirmation'),editor);
  assert.equal(editor.querySelector('textarea').value,'Patient called reception');
  assert.equal(page.nodes.get('history-report').disabled,true);
  assert.equal(page.nodes.get('history-doctor').disabled,true);
  for(const id of ['history-search','history-search-submit','history-search-clear'])assert.equal(page.nodes.get(id).disabled,true);
  editor.querySelector('form').querySelectorAll('button')[1].listeners.click();
  assert.equal(page.nodes.get('history-report').disabled,false);
  assert.equal(page.nodes.get('history-doctor').disabled,false);
  for(const id of ['history-search','history-search-submit','history-search-clear'])assert.equal(page.nodes.get(id).disabled,false);
  page.run("history.rows[0].call.whatsapp={staff_confirmation:{source:'patient_call',staff_name:'Reception',at:1}};renderResults();");
  assert.match(page.nodes.get('result-list').text,/Confirmed by staff/);
  assert.equal(page.run('history.rows[0].call.patient_response'),'NO_RESPONSE');
});

test('saving a staff confirmation opens WhatsApp for the confirmed appointments report',async()=>{
  const page=ui();seedBatch(page);let editor,appointment;
  page.context.window.staffConfirmationEditor=options=>{editor=options;return page.document.createElement('div');};
  page.context.window.refreshWhatsappReminders=async key=>{appointment=key;};
  page.run("refresh=async()=>{};history={rows:[{...sampleCalls[0],appointment_id:'patient-appointment',staff_confirmation_action:{available:true}}],total:1,offset:0,limit:10};renderResults();");
  await editor.onSaved();
  assert.equal(appointment,'patient-appointment');
  assert.equal(page.nodes.get('whatsapp-view').classList.contains('hidden'),false);
  assert.equal(page.requests.length,0);
});

function pollingApi(page) {
  const overview=JSON.parse(page.run('JSON.stringify(overview)'));
  const batch=JSON.parse(page.run('JSON.stringify(batch)'));
  const requests=[];
  page.context.fetch=async path=>{
    requests.push(path);
    return {ok:true,json:async()=>structuredClone(path.startsWith('/api/workflow/history?')?
      {rows:[],total:0,offset:0,limit:10}:path.startsWith('/api/workflow')?overview:{batch})};
  };
  return requests;
}

test('background polling only fetches details for the visible workspace',async()=>{
  for(const view of ['appointments','calling','results','whatsapp','confirmed','messages']){
    const page=ui();seedBatch(page);
    const requests=pollingApi(page);
    page.run(`showView('${view}')`);
    await page.run('refresh({poll:true})');
    assert.equal(requests[0],'/api/workflow?catalog=reports');
    assert.equal(requests.some(p=>p.startsWith('/api/batches/')),['appointments','calling'].includes(view));
    assert.equal(requests.some(p=>p.startsWith('/api/workflow/history?')),view==='results');
  }
});

test('a slow refresh blocks further timer refreshes and recovers after failure',async()=>{
  const page=ui();seedBatch(page);page.run("showView('results')");
  let reject,started=0;
  page.context.fetch=()=>{started++;return new Promise((resolve,fail)=>reject=fail);};
  const pending=page.run('refresh({poll:true})');
  await page.run('refresh({poll:true})');
  await page.run('refresh({poll:true})');
  assert.equal(started,1);
  reject(new Error('Disconnected'));
  await assert.rejects(pending);
  const requests=pollingApi(page);
  await page.run('refresh({poll:true})');
  assert.equal(requests.length,2);
});

test('a pending history navigation does not attract another background refresh',async()=>{
  const page=ui();seedBatch(page);page.run("showView('results')");
  let release;const requests=[];
  page.context.fetch=path=>{requests.push(path);return new Promise(resolve=>release=()=>resolve({ok:true,json:async()=>({rows:[],total:0,offset:0,limit:10})}));};
  const navigation=page.run('refreshHistory()');
  await page.run('refresh({poll:true})');
  assert.equal(requests.length,1);
  release();await navigation;
  const later=pollingApi(page);await page.run('refresh({poll:true})');
  assert.equal(later.length,2);
});

test('unchanged polling data preserves row elements and focused controls',async()=>{
  const page=ui();seedBatch(page);pollingApi(page);
  const row=page.nodes.get('appointment-rows').children[0];
  const control=row.querySelector('input');control.focus();
  await page.run('refresh({poll:true})');
  assert.equal(page.nodes.get('appointment-rows').children[0],row);
  assert.equal(page.document.activeElement,control);
});

test('a section change during a poll prevents fetching the previous sections details',async()=>{
  const page=ui();seedBatch(page);
  const overview=JSON.parse(page.run('JSON.stringify(overview)'));const requests=[];let release;
  page.context.fetch=path=>{requests.push(path);return new Promise(resolve=>release=()=>resolve({ok:true,json:async()=>overview}));};
  const pending=page.run('refresh({poll:true})');page.run("showView('whatsapp')");
  release();await pending;
  assert.equal(requests.length,1);
});
