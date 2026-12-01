import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

// Exercise the actual setup controller with a small DOM and a mocked local API.
// These tests check sending boundaries and staff-visible states, not browser layout.
const source = readFileSync(new URL('../static/whatsapp.js', import.meta.url), 'utf8')
  .replace(/  init\(\);\s*\}\)\(\);\s*$/, '  globalThis.ready = init();\n})();');
const requestIds = readFileSync(new URL('../static/request-id.js', import.meta.url), 'utf8');

async function ui(custom = false, initial = {}) {
  const document = makeDocument('<html lang="en"><body><section id="results"></section><section id="whatsapp-view"><section id="wa-manual-panel" hidden></section></section></body></html>');
  document.documentElement.lang='en';
  const nodes=document.nodes, requests=[], intervals=[];
  const template = {template_id: 'meta-1', name: 'appointment', language: 'ar',
    components: [{type: 'BODY', text: 'مرحباً {{1}}'}], slots: [{component: 'body', key: '1'}], advanced_required: false};
  const providerTemplates = [template];
  const state = {settings: {enabled: false, endpoint: 'https://clinic.api.karzoun.chat/graphql',
    integration_id: 'integration', token_ready: true, pilot_ready: {ar: false},
    templates: {ar: {...template, recipe: custom ? {'BODY_{{1}}': '{{doctor}}'} : [], custom_recipe: custom, mappings: {}}}}, reminders: [], total: 0, offset: 0, limit: 50, ...initial};
  const context = vm.createContext({document, window: {}, console, crypto: {getRandomValues: bytes => webcrypto.getRandomValues(bytes)},
    setInterval(callback) {intervals.push(callback);}, MutationObserver: class {observe() {}},
    fetch: async (path, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : undefined;
      requests.push({path, body, options});
      let response = {};
      if (path === '/api/state') response = {csrf: 'csrf'};
      else if (path.startsWith('/api/whatsapp?')) response = structuredClone(state);
      else if (path.startsWith('/api/whatsapp/templates?')) response = {templates: providerTemplates};
      else if (path === '/api/whatsapp/settings') {
        state.settings.templates = {}; state.settings.pilot_ready = {}; state.settings.enabled = false;
      } else if (path === '/api/whatsapp/preview') response = {template: 'appointment', locale: 'ar', text: 'مرحباً الموظف', params: []};
      else if (path === '/api/whatsapp/test') response = {reminder: {state: 'accepted', delivery_status: 'sent'}};
      else if (path === '/api/saturday-calls/settings') {
        state.saturday_calls = {...state.saturday_calls, enabled: body.enabled};
        response = {saturday_calls: state.saturday_calls};
      } else if (path.startsWith('/api/saturday-calls/') && path.endsWith('/cancel')) {
        const plan = state.saturday_calls.plans.find(item => path === '/api/saturday-calls/' + item.id + '/cancel');
        Object.assign(plan, {state: 'cancelled', can_cancel: false});
      }
      else if (path.endsWith('/send-now')) {
        const reminder = state.reminders.find(row => path === '/api/whatsapp/' + row.id + '/send-now');
        Object.assign(reminder, {state: 'accepted', delivery_status: 'sent', message_id: 'message-1', can_send_now: false});
        response = {reminder: structuredClone(reminder)};
      }
      return {ok: true, json: async () => response};
    }});
  vm.runInContext(requestIds, context); vm.runInContext(source, context);
  await context.ready;
  return {nodes, state, requests, context, providerTemplates, poll:()=>intervals[0](), event: async (id, event = 'click') => {
    nodes.get(id).listeners[event]({preventDefault() {}});
    await new Promise(resolve => setImmediate(resolve));
    await new Promise(resolve => setImmediate(resolve));
  }};
}

test('WhatsApp timer pauses outside its workspace and in a hidden browser tab',async()=>{
  const page=await ui(),before=page.requests.length;
  page.nodes.get('whatsapp-view').classList.add('hidden');
  await page.poll();assert.equal(page.requests.length,before);
  page.nodes.get('whatsapp-view').classList.remove('hidden');page.context.document.hidden=true;
  await page.poll();assert.equal(page.requests.length,before);
  page.context.document.hidden=false;
  await page.poll();assert.equal(page.requests.length,before+1);
});

test('WhatsApp timer waits for a slow request and recovers after a failure',async()=>{
  const page=await ui(),fetch=page.context.fetch;let reject,started=0;
  page.context.fetch=()=>{started++;return new Promise((resolve,fail)=>reject=fail);};
  const pending=page.poll();await page.poll();await page.poll();
  assert.equal(started,1);
  reject(new Error('Offline'));await pending;
  page.context.fetch=fetch;const before=page.requests.length;
  await page.poll();assert.equal(page.requests.length,before+1);
});

test('an explicit WhatsApp refresh still loads data when its workspace is hidden',async()=>{
  const page=await ui(),before=page.requests.length;
  page.nodes.get('whatsapp-view').classList.add('hidden');
  await page.context.window.refreshWhatsappReminders();
  assert.equal(page.requests.length,before+1);
});

test('manual compose has its own tab without hiding or replacing report messages', async () => {
  const page=await ui();
  assert.equal(page.nodes.get('wa-manual-panel').hidden,true);
  await page.event('wa-tab-manual');
  assert.equal(page.nodes.get('wa-manual-panel').hidden,false);
  assert.equal(page.nodes.get('wa-messages-panel').hidden,true);
  assert.equal(page.nodes.get('wa-friday-panel').hidden,true);
  assert.equal(page.nodes.get('wa-tab-manual').getAttribute('aria-pressed'),'true');
  await page.event('wa-tab-messages');
  assert.equal(page.nodes.get('wa-manual-panel').hidden,true);
  assert.equal(page.nodes.get('wa-messages-panel').hidden,false);
  assert.equal(page.requests.some(r=>r.options.method==='POST'),false);
});

test('Friday calls have an independent toggle, recording link, and call-only cancellation', async () => {
  const page = await ui(), selected = [];
  page.context.window.selectBatch = (...args) => selected.push(args);
  page.state.saturday_calls = {enabled: true, plans: [{id: 'friday-1', batch_id: 'batch-1', state: 'scheduled',
    due: 1790938800, can_cancel: true, appointment: {patient_name: 'Patient', doctor: 'Doctor', date: '2026-10-03', time: '12:00', phone: '+966500000104'}}]};
  await page.context.window.refreshWhatsappReminders();
  assert.equal(page.nodes.get('wa-saturday-enabled').checked, true);
  assert.match(page.nodes.get('wa-saturday-list').text, /Scheduled for Friday at 2 PM/);
  const buttons = page.nodes.get('wa-saturday-list').querySelectorAll('button');
  buttons.find(b => b.textContent === 'View recording and call result').listeners.click();
  assert.deepEqual(selected, [['batch-1', '#audio']]);
  await buttons.find(b => b.textContent === 'Cancel Friday call only').listeners.click();
  const cancel = page.requests.find(r => r.path === '/api/saturday-calls/friday-1/cancel');
  assert.equal(cancel.options.headers['X-CSRF-Token'], 'csrf');
  assert.match(page.nodes.get('wa-saturday-list').text, /Extra call cancelled/);
  assert.equal(page.nodes.get('wa-saturday-list').querySelectorAll('button').length, 1);
  page.nodes.get('wa-saturday-enabled').checked = false;
  await page.event('wa-saturday-enabled', 'change');
  assert.equal(page.state.saturday_calls.enabled, false);
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/enabled' || r.path === '/api/whatsapp/test').length, 0);
});

test('Friday export follows the applied search and status across all pages without sending',async()=>{
  const page=await ui();
  const link=page.nodes.get('wa-friday-export');
  assert.equal(link.href,'/api/saturday-calls/export?search=&group=all');
  page.nodes.get('wa-friday-search').value='Patient & doctor';
  await page.event('wa-friday-search-form','submit');
  page.nodes.get('wa-friday-filter').value='finished';
  await page.event('wa-friday-filter','change');
  await page.event('wa-friday-next');
  assert.equal(link.href,'/api/saturday-calls/export?search=Patient%20%26%20doctor&group=finished');
  assert.equal(link.textContent,'Export Friday list · Excel');
  const navigation=page.nodes.get('wa-friday-panel').querySelector('[data-wa="openConfirmed"]');
  assert.equal(navigation.href,'#confirmed-whatsapp');
  assert.equal(page.requests.some(r=>r.body!==undefined),false);
});

test('Friday dates apply together, persist through paging and export, and clear without sending',async()=>{
  const page=await ui();
  page.nodes.get('wa-friday-date-from').value='2026-10-02';
  page.nodes.get('wa-friday-date-to').value='2026-10-30';
  page.nodes.get('wa-friday-search').value='Patient';
  await page.event('wa-friday-search-form','submit');
  assert.match(page.requests.at(-1).path,/friday_offset=0.*friday_date_from=2026-10-02&friday_date_to=2026-10-30/);
  page.nodes.get('wa-friday-filter').value='finished';await page.event('wa-friday-filter','change');
  await page.event('wa-friday-next');
  assert.match(page.requests.at(-1).path,/friday_offset=10.*friday_group=finished&friday_date_from=2026-10-02&friday_date_to=2026-10-30/);
  assert.equal(page.nodes.get('wa-friday-export').href,'/api/saturday-calls/export?search=Patient&group=finished&date_from=2026-10-02&date_to=2026-10-30');
  // A draft date must not affect a background refresh or export until Apply.
  page.nodes.get('wa-friday-date-from').value='2026-10-09';
  await page.context.window.refreshWhatsappReminders();
  assert.match(page.requests.at(-1).path,/friday_date_from=2026-10-02/);
  assert.equal(page.nodes.get('wa-friday-date-from').value,'2026-10-09');
  await page.event('wa-friday-clear');
  assert.equal(page.nodes.get('wa-friday-date-from').value,'');
  assert.equal(page.nodes.get('wa-friday-date-to').value,'');
  assert.equal(page.nodes.get('wa-friday-search').value,'');
  assert.match(page.requests.at(-1).path,/friday_offset=0.*friday_group=all/);
  assert.doesNotMatch(page.requests.at(-1).path,/friday_date_/);
  assert.equal(page.nodes.get('wa-friday-export').href,'/api/saturday-calls/export?search=&group=all');
  assert.equal(page.requests.some(r=>r.body!==undefined),false);
});

test('reversed Friday dates show an error and keep the applied filters',async()=>{
  const page=await ui();
  page.nodes.get('wa-friday-date-from').value='2026-10-30';
  page.nodes.get('wa-friday-date-to').value='2026-10-02';
  const before=page.requests.length;
  await page.event('wa-friday-search-form','submit');
  assert.equal(page.requests.length,before);
  assert.match(page.nodes.get('wa-notice').textContent,/start call date must be on or before/);
  assert.equal(page.nodes.get('wa-friday-export').href,'/api/saturday-calls/export?search=&group=all');
});

test('messages default to the newest report and keep report scope through search and paging',async()=>{
  const page=await ui(false,{reports:[{id:'new',filename:'New.xlsx',target:'2026-10-24',message_count:22},{id:'old',filename:'Old.xlsx',target:'2026-10-23',message_count:7}],selected_report:'new'});
  assert.match(page.requests.find(r=>r.path.startsWith('/api/whatsapp?')).path,/report=latest/);
  const picker=page.nodes.get('wa-message-report');
  assert.equal(picker.value,'new');
  assert.deepEqual(picker.children.map(option=>option.value),['new','old','unassigned','all']);
  page.state.selected_report='old';picker.value='old';await page.event('wa-message-report','change');
  assert.match(page.requests.at(-1).path,/offset=0.*report=old/);
  page.nodes.get('wa-message-search').value='Patient';await page.event('wa-message-search-form','submit');
  assert.match(page.requests.at(-1).path,/search=Patient.*report=old/);
  await page.event('wa-next');assert.match(page.requests.at(-1).path,/offset=10.*report=old/);
  await page.context.window.refreshWhatsappReminders();assert.equal(picker.value,'old');
  page.state.selected_report='all';picker.value='all';await page.event('wa-message-report','change');
  assert.match(page.requests.at(-1).path,/report=all/);
  assert.equal(picker.value,'all');
  assert.equal(page.requests.some(r=>r.body!==undefined),false);
});

test('empty reports stay empty and staff confirmation opens the related report',async()=>{
  const page=await ui(false,{reports:[{id:'new',filename:'New.xlsx',message_count:0}],selected_report:'new'});
  assert.match(page.nodes.get('wa-list').text,/No WhatsApp messages for this report/);
  page.state.reports.push({id:'older',filename:'Older.xlsx',message_count:1});page.state.selected_report='older';
  await page.context.window.refreshWhatsappReminders('appointment-42');
  assert.match(page.requests.at(-1).path,/report_for=appointment-42/);
  assert.equal(page.nodes.get('wa-message-report').value,'older');
  await page.event('wa-next');assert.doesNotMatch(page.requests.at(-1).path,/report_for=/);
  assert.match(page.requests.at(-1).path,/report=older/);
});

test('opening setup never sends or enables reminders; pilot is required', async () => {
  const page = await ui();
  assert.equal(page.requests.filter(r => r.body !== undefined).length, 0);
  assert.equal(page.nodes.get('wa-enabled').disabled, true);
  assert.match(page.nodes.get('wa-state').textContent, /Automatic reminders off/);
  assert.equal(page.nodes.get('whatsapp-view').children[0].id,'wa-panel');
});

test('awaiting-response setup has its own verification and explicit staff test',async()=>{
  const page=await ui();
  assert.equal(page.nodes.get('wa-waiting-enabled').disabled,true);
  await page.event('wa-waiting-load');
  assert.equal(page.requests.filter(r=>r.path==='/api/whatsapp/test').length,0);
  assert.equal(page.nodes.get('wa-test-kind').value,'waiting_answer');
  await page.event('wa-preview-button');
  assert.equal(page.requests.find(r=>r.path==='/api/whatsapp/preview').body.message_kind,'waiting_answer');
  page.nodes.get('wa-test-phone').value='+966500000104';
  await page.event('wa-test','submit');
  assert.equal(page.requests.find(r=>r.path==='/api/whatsapp/test').body.message_kind,'waiting_answer');
});

test('awaiting-response messages are labelled separately in the scheduler',async()=>{
  const page=await ui(false,{reminders:[{id:'waiting-1',purpose:'waiting_answer',state:'scheduled',due:1790931600,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}],total:1});
  assert.match(page.nodes.get('wa-list').text,/Awaiting patient response/);
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
});

test('reminders keep status visible and require an explicit action inside their details', async () => {
  const page=await ui();
  page.state.reminders=[{id:'reminder-1',purpose:'reminder',state:'scheduled',due:1790931600,appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}];
  page.state.total=1;
  await page.event('wa-next');
  const row=page.nodes.get('wa-list').children[0];
  assert.match(row.children[0].text,/Patient/);
  assert.match(row.children[0].text,/Scheduled/);
  const detail=row.querySelectorAll('details')[0];
  assert.equal(detail.open,false);
  detail.open=true;
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
  const form=detail.querySelectorAll('form')[0];
  const note=form.querySelectorAll('input')[0];note.value='Patient asked us to cancel';
  form.listeners.submit({preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  await new Promise(resolve=>setImmediate(resolve));
  const request=page.requests.find(r=>r.path==='/api/whatsapp/reminder-1/cancel');
  assert.deepEqual(request.body,{note:'Patient asked us to cancel'});
});

test('completed reminders retain their due time and phone in collapsed details',async()=>{
  const page=await ui();
  page.state.reminders=[{id:'expired-1',purpose:'reminder',state:'expired',due:1790931600,appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  assert.equal(page.nodes.get('wa-list').children[0].querySelectorAll('details').length,1);
  assert.equal(page.nodes.get('wa-list').children[0].querySelectorAll('details')[0].open,false);
  assert.match(page.nodes.get('wa-list').text,/Sending window ended/);
});

test('extra Saturday reminders have a visible label and sending time',async()=>{
  const page=await ui();
  page.state.reminders=[{id:'saturday-1',purpose:'saturday_reminder',state:'scheduled',due:1791018000,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  const row=page.nodes.get('wa-list').children[0];
  assert.match(row.children[1].text,/Extra Saturday reminder/);
  assert.match(row.children[1].text,/2026/);
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
});

test('Friday calls have a separate compact view with outcomes and read-only navigation',async()=>{
  const page=await ui();
  page.state.saturday_calls={enabled:true,total:52,offset:0,limit:10,counts:{all:52,upcoming:0,attention:2,finished:50},plans:
    ['1','2','3',''].map((result,i)=>({id:'plan-'+i,batch_id:'batch-'+i,state:'complete',result,patient_response:['CONFIRMED','RESCHEDULE_REQUESTED','CANCELLATION_REQUESTED',null][i],call_status:'terminated',due:1790938800,
      appointment:{patient_name:'Patient '+i,doctor:'Doctor',date:'2026-10-03',time:'12:00',phone:'+966500000104'}}))};
  await page.context.window.refreshWhatsappReminders();
  await page.event('wa-tab-friday');
  assert.equal(page.nodes.get('wa-messages-panel').hidden,true);
  assert.equal(page.nodes.get('wa-friday-panel').hidden,false);
  assert.equal(page.nodes.get('wa-tab-friday').getAttribute('aria-pressed'),'true');
  const list=page.nodes.get('wa-saturday-list');
  assert.equal(list.children.every(row=>row.tag==='details'&&!row.open),true);
  for(const outcome of ['Confirmed','Cancellation requested','Reschedule requested','No response'])assert.match(list.text,new RegExp(outcome));
  assert.match(list.children[1].text,/Reschedule requested/);
  assert.match(list.children[2].text,/Cancellation requested/);
  list.children[0].open=true;
  await page.context.window.refreshWhatsappReminders();
  assert.equal(list.children[0].open,true);
  await page.event('wa-friday-next');
  assert.match(page.requests.at(-1).path,/friday_offset=10&friday_limit=10/);
  page.nodes.get('wa-friday-search').value='Patient 42';await page.event('wa-friday-search-form','submit');
  assert.match(page.requests.at(-1).path,/friday_offset=0.*friday_search=Patient%2042/);
  page.nodes.get('wa-friday-filter').value='attention';await page.event('wa-friday-filter','change');
  assert.match(page.requests.at(-1).path,/friday_group=attention/);
  await page.event('wa-tab-setup');
  assert.equal(page.nodes.get('wa-setup-panel').hidden,false);
  assert.equal(page.nodes.get('wa-friday-panel').hidden,true);
  assert.equal(page.requests.some(r=>r.body!==undefined),false);
});

test('message search covers the server history and resets its page independently of Friday calls',async()=>{
  const page=await ui();
  page.nodes.get('wa-message-search').value='Doctor B';await page.event('wa-message-search-form','submit');
  assert.match(page.requests.at(-1).path,/offset=0&limit=10&search=Doctor%20B/);
  await page.event('wa-next');assert.match(page.requests.at(-1).path,/offset=10&limit=10&search=Doctor%20B/);
  await page.event('wa-message-clear');assert.equal(page.nodes.get('wa-message-search').value,'');
  assert.match(page.requests.at(-1).path,/offset=0&limit=10&search=&/);
  assert.equal(page.requests.some(r=>r.body!==undefined),false);
});

test('pending dev reminders expose the time editor and retain unsaved changes',async()=>{
  const page=await ui(),editors=[];
  page.context.window.whatsappMessageTimeEditor=options=>{editors.push(options);return page.context.document.createElement('details');};
  page.state.reminders=[{id:'reminder-1',purpose:'reminder',state:'scheduled',due:1790931600,can_edit_message_time:true,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',message_time:'14:30',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  assert.equal(editors.length,1);assert.equal(editors[0].endpoint,'/api/whatsapp/reminder-1/message-time');
  assert.match(page.nodes.get('wa-list').text,/Appointment time in WhatsApp: 14:30/);
  editors[0].onDirty(true);
  assert.equal(page.nodes.get('wa-previous').disabled,true);
  assert.equal(page.nodes.get('wa-message-report').disabled,true);
  editors[0].onDirty(false);await editors[0].onSaved();
  assert.equal(editors.length,2);
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
});

test('dev Send now uses the saved time only after a click and disappears after sending',async()=>{
  const page=await ui();
  page.state.reminders=[{id:'reminder-1',purpose:'reminder',state:'scheduled',due:1790931600,can_send_now:true,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',message_time:'14:30',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  const row=page.nodes.get('wa-list');
  const button=row.querySelectorAll('button').find(b=>b.dataset.sendNow);
  assert.equal(button.textContent,'Send now');
  assert.match(row.text,/Sends the saved message now to \+966500000104/);
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
  await button.listeners.click();
  const request=page.requests.find(r=>r.path==='/api/whatsapp/reminder-1/send-now');
  assert.deepEqual(request.body,{reviewed:true,time:'14:30'});
  assert.equal(request.options.headers['X-CSRF-Token'],'csrf');
  assert.equal(row.querySelectorAll('button').filter(b=>b.dataset.sendNow).length,0);
  assert.equal(page.nodes.get('wa-notice').textContent,'Sent');
});

test('Send now is disabled while the time editor has an unsaved draft',async()=>{
  const page=await ui(),editors=[];
  page.context.window.whatsappMessageTimeEditor=options=>{editors.push(options);return page.context.document.createElement('details');};
  page.state.reminders=[{id:'reminder-1',purpose:'reminder',state:'scheduled',due:1790931600,can_send_now:true,can_edit_message_time:true,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  const button=page.nodes.get('wa-list').querySelectorAll('button').find(b=>b.dataset.sendNow);
  editors[0].onDirty(true);
  assert.equal(button.disabled,true);
  await button.listeners.click();
  assert.equal(page.requests.filter(r=>r.body!==undefined).length,0);
  assert.match(page.nodes.get('wa-notice').textContent,/Save or discard/);
  editors[0].onDirty(false);
  assert.equal(button.disabled,false);
});

test('live reminders do not show a Send now button',async()=>{
  const page=await ui();
  page.state.reminders=[{id:'reminder-1',purpose:'reminder',state:'scheduled',due:1790931600,
    appointment:{patient_name:'Patient',doctor:'Doctor',date:'2026-10-03',time:'15:00',phone:'+966500000104'}}];
  page.state.total=1;await page.event('wa-next');
  assert.equal(page.nodes.get('wa-list').querySelectorAll('button').filter(b=>b.dataset.sendNow).length,0);
});

test('saving credentials clears the password and never sends a message', async () => {
  const page = await ui();
  page.nodes.get('wa-token').value = 'private-value';
  await page.event('wa-connection', 'submit');
  assert.equal(page.nodes.get('wa-token').value, '');
  const request = page.requests.find(r => r.path === '/api/whatsapp/settings');
  assert.equal(request.body.token, 'private-value');
  assert.equal(request.options.headers['X-CSRF-Token'], 'csrf');
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/test').length, 0);
});

test('template selection sends explicit appointment variable mappings', async () => {
  const page = await ui();
  page.nodes.get('wa-template-language').value = 'ar';
  await page.event('wa-search', 'submit');
  const select = page.nodes.get('wa-mappings').querySelectorAll('select')[0];
  select.value = 'first_name';
  await page.event('wa-template', 'submit');
  const request = page.requests.find(r => r.path === '/api/whatsapp/template');
  assert.deepEqual(request.body.mappings, {'body:1': 'first_name'});
  assert.equal(request.body.template_id, 'meta-1');
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/test').length, 0);
});

test('preview sends nothing; test submit uses the staff number and a request ID', async () => {
  const page = await ui();
  page.nodes.get('wa-test-language').value = 'ar';
  page.nodes.get('wa-test-phone').value = '+966500000104';
  await page.event('wa-preview-button');
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/test').length, 0);
  assert.match(page.nodes.get('wa-preview').text, /مرحباً الموظف/);
  await page.event('wa-test', 'submit');
  const request = page.requests.find(r => r.path === '/api/whatsapp/test');
  assert.equal(request.body.phone, '+966500000104');
  assert.match(request.body.request_id, /^[a-f0-9-]{36}$/);
});

test('accepted/sending and uncertain results cannot appear as delivered', async () => {
  const page = await ui(), label = page.context.window.whatsappReminderLabel;
  assert.equal(label({state: 'accepted', delivery_status: 'sending'}), 'Sending through Karzoun');
  assert.equal(label({state: 'accepted', delivery_status: 'seen'}), 'Read');
  assert.match(label({state: 'uncertain'}), /check Karzoun/);
  assert.equal(label({state: 'scheduled'}), 'Scheduled');
  assert.equal(label({state: 'scheduled', dispatch_mode: 'immediate'}), 'Queued to send now');
  assert.equal(label({state: 'expired', dispatch_mode: 'immediate'}), 'Appointment date has passed');
});

test('weekday is available and custom JSON disables the overridden dropdowns', async () => {
  const page = await ui();
  page.nodes.get('wa-template-language').value = 'ar';
  await page.event('wa-search', 'submit');
  const select = page.nodes.get('wa-mappings').querySelectorAll('select')[0];
  assert.ok(select.children.some(option => option.value === 'weekday'));
  assert.ok(select.children.some(option => option.value === 'weekday_time'));
  page.nodes.get('wa-custom').checked = true;
  await page.event('wa-custom', 'change');
  assert.equal(select.disabled, true);
  page.nodes.get('wa-recipe').value = '{"BODY_{{1}}":"{{weekday}}"}';
  await page.event('wa-template', 'submit');
  const request = page.requests.find(r => r.path === '/api/whatsapp/template');
  assert.deepEqual(request.body.recipe, {'BODY_{{1}}': '{{weekday}}'});
  assert.equal(request.body.custom_recipe, true);
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/test').length, 0);
});

test('changing templates clears unsaved custom JSON and variable mappings', async () => {
  const page = await ui();
  page.nodes.get('wa-template-language').value = 'ar';
  await page.event('wa-search', 'submit');
  page.nodes.get('wa-mappings').querySelectorAll('select')[0].value = 'doctor';
  page.nodes.get('wa-custom').checked = true;
  page.nodes.get('wa-recipe').value = '{"BODY_{{1}}":"wrong template"}';
  page.providerTemplates.push({...page.providerTemplates[0], template_id: 'meta-2', name: 'another'});
  await page.event('wa-search', 'submit');
  page.nodes.get('wa-template-choice').value = 'meta-2';
  await page.event('wa-template-choice', 'change');
  assert.equal(page.nodes.get('wa-custom').checked, false);
  assert.equal(page.nodes.get('wa-recipe').value, '{}');
  assert.equal(page.nodes.get('wa-mappings').querySelectorAll('select')[0].value, '');
});

test('loading a saved custom template restores its checkbox and actual JSON values', async () => {
  const page = await ui(true);
  page.nodes.get('wa-template-language').value = 'ar';
  await page.event('wa-search', 'submit');
  assert.equal(page.nodes.get('wa-custom').checked, true);
  assert.deepEqual(JSON.parse(page.nodes.get('wa-recipe').value), {'BODY_{{1}}': '{{doctor}}'});
  assert.equal(page.nodes.get('wa-mappings').querySelectorAll('select')[0].disabled, true);
});

test('an existing Arabic assignment with an English provider locale can be loaded and saved', async () => {
  const page = await ui();
  page.providerTemplates[0].language = 'en';
  page.state.settings.templates.ar.language = 'en';
  page.state.settings.templates.ar.mappings = {'body:1': 'patient_name'};
  page.providerTemplates.push({...page.providerTemplates[0], template_id: 'unassigned-english'});
  await page.event('wa-next');
  page.nodes.get('wa-template-language').value = 'ar';
  await page.event('wa-search', 'submit');
  assert.deepEqual(page.nodes.get('wa-template-choice').children.map(n => n.value), ['meta-1']);
  assert.equal(page.nodes.get('wa-mappings').querySelectorAll('select')[0].value, 'patient_name');
  await page.event('wa-template', 'submit');
  const request = page.requests.find(r => r.path === '/api/whatsapp/template');
  assert.equal(request.body.language, 'ar');
  assert.equal(request.body.template_id, 'meta-1');
  assert.deepEqual(request.body.mappings, {'body:1': 'patient_name'});
  assert.equal(page.requests.filter(r => r.path === '/api/whatsapp/test').length, 0);
});
