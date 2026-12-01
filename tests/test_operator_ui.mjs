import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const source=readFileSync(new URL('../static/operator-ui.js',import.meta.url),'utf8').replace('init().catch(e=>notice(e.message||t(\'network\'),true));', 'globalThis.ready=init();');
async function page({configured=true,bootstrapAllowed=true,path='/login',hash='',user=null,language='en',loginError='',allowShutdown=false}={}){
  const requests=[],destinations=[],events={},confirmations=[];
  const document=makeDocument(readFileSync(new URL(path==='/settings'?'../templates/operator_settings.html':'../templates/account.html',import.meta.url),'utf8'));
  const nodes=document.nodes,node=id=>document.getElementById(id);
  let operation={mode:'pilot',phones:['+966500000101']};
  const users=[{id:'staff-id',username:'reception',display_name:'Reception',role:'staff',active:true}];
  const location={pathname:path,hash,assign:url=>destinations.push(url)};
  const context=vm.createContext({document,localStorage:{getItem:()=>language,setItem(){}},location,console,
    window:{addEventListener:(type,fn)=>{events[type]=fn;}},confirm:message=>{confirmations.push(message);return allowShutdown;},
    fetch:async(url,options={})=>{
      const body=options.body?JSON.parse(options.body):undefined;requests.push({url,body,headers:options.headers});let data={ok:true};
      if(url==='/api/auth/state')data={configured,bootstrap_allowed:bootstrapAllowed,user,csrf:'csrf-token'};
      if(url==='/api/auth/login')data=loginError?{error:loginError}:{user:{must_change:false},csrf:'new-csrf'};
      if(url==='/api/users'&&!body)data={users:structuredClone(users)};
      if(url==='/api/users'&&body)users.push({...body,id:'new-staff',active:true});
      if(url.startsWith('/api/users/'))Object.assign(users.find(user=>user.id===url.split('/').at(-1)),body);
      if(url==='/api/operator/settings'){
        if(body)operation={mode:body.mode,phones:body.phones};
        else data={operation:structuredClone(operation),audit:[]};
      }
      return {ok:!(loginError&&url==='/api/auth/login'),json:async()=>data};
    }});
  vm.runInContext(source,context);await context.ready;
  const flush=async()=>{for(let i=0;i<8;i++)await new Promise(resolve=>setImmediate(resolve));};
  const submit=async id=>{const form=typeof id==='string'?node(id):id;form.listeners.submit({preventDefault(){},currentTarget:form});await flush();};
  const click=async target=>{const element=typeof target==='string'?node(target):target;element.listeners.click({currentTarget:element});await flush();};
  const navigate=hash=>{location.hash=hash;events.hashchange();};
  return {nodes,requests,destinations,submit,node,document,click,navigate,confirmations,flush};
}

test('first visit explains administrator creation and sends nothing',async()=>{
  const ui=await page({configured:false});
  assert.equal(ui.node('account-title').textContent,'Create administrator account');
  assert.equal(ui.node('display-name').required,true);
  assert.equal(ui.requests.filter(r=>r.body).length,0);
  assert.equal(ui.node('password').minLength,12);
});

test('first visit from the LAN explains local setup and hides administrator creation',async()=>{
  const ui=await page({configured:false,bootstrapAllowed:false});
  assert.equal(ui.node('account-form').classList.contains('hidden'),true);
  assert.match(ui.node('account-hint').textContent,/server PC/);
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});

test('configured LAN users see the usual sign-in form',async()=>{
  const ui=await page({configured:true,bootstrapAllowed:false});
  assert.equal(ui.node('account-form').classList.contains('hidden'),false);
  assert.equal(ui.node('account-title').textContent,'Sign in');
});

test('creating the administrator signs in after successful account creation',async()=>{
  const ui=await page({configured:false});ui.node('username').value='clinicadmin';ui.node('display-name').value='Clinic Admin';ui.node('password').value='Long-test-password';
  await ui.submit('account-form');
  assert.deepEqual(ui.requests.filter(r=>r.body).map(r=>r.url),['/api/auth/bootstrap','/api/auth/login']);
  assert.equal(ui.requests[1].headers['X-CSRF-Token'],'csrf-token');
  assert.equal(ui.node('password').value,'');assert.deepEqual(ui.destinations,['/']);
});

test('failed sign-in is understandable and does not navigate to patient data',async()=>{
  const ui=await page({loginError:'invalid_login'});ui.node('username').value='staff';ui.node('password').value='wrong';await ui.submit('account-form');
  assert.match(ui.node('notice').textContent,/Incorrect username/);
  assert.equal(ui.destinations.length,0);
});

test('required password change uses the current password and returns to sign-in',async()=>{
  const ui=await page({path:'/account',user:{must_change:true}});ui.node('current-password').value='Temporary-password';ui.node('password').value='New-private-password';await ui.submit('account-form');
  assert.equal(ui.requests[1].url,'/api/auth/password');
  assert.equal(ui.requests[1].body.current_password,'Temporary-password');
  assert.deepEqual(ui.destinations,['/login']);
});

test('administrator settings save explicit pilot destinations without any call or send',async()=>{
  const ui=await page({path:'/settings',user:{role:'admin'}});
  ui.node('operation-mode').value='pilot';ui.node('staff-phones').value='+966500000101\n+966500000106';ui.node('live-reviewed').checked=false;await ui.submit('operation-form');
  const saved=ui.requests.find(r=>r.body);
  assert.equal(saved.url,'/api/operator/settings');assert.deepEqual(saved.body.phones,['+966500000101','+966500000106']);
  assert.equal(ui.requests.some(r=>r.url==='/api/calls'||r.url==='/api/whatsapp/test'),false);
});

test('Arabic account page offers the same account workflow',async()=>{
  const ui=await page({configured:false,language:'ar'});
  assert.equal(ui.node('account-title').textContent,'إنشاء حساب المدير');
  assert.match(ui.node('account-hint').textContent,/حساباً لكل موظف/);
});

test('Settings keeps navigation in the top bar and retains drafts when switching sections',async()=>{
  const ui=await page({path:'/settings',hash:'#users',user:{role:'admin'}});
  assert.equal(ui.node('back-to-appointments'),null);
  const primary=ui.document.querySelector('.app-header .workspace-nav');
  assert.ok(primary.children.some(link=>link.href==='/#review'));
  assert.ok(primary.children.some(link=>link.href==='/#results'));
  assert.ok(primary.children.some(link=>link.href==='/#audio'));
  assert.equal(primary.querySelector('[aria-current="page"]').href,'/settings');
  ui.node('staff-phones').value='+966500000107';
  await ui.click('add-user-toggle');ui.node('new-name').value='Draft staff member';
  for(const section of ['connections','operation','audit','application','users']){
    ui.navigate('#'+section);
    const visible=ui.document.querySelectorAll('[data-settings-panel]').filter(panel=>!panel.classList.contains('hidden'));
    assert.deepEqual(visible.map(panel=>panel.id),[section]);
    assert.equal(ui.document.querySelector('[aria-current="location"]').dataset.settingsLink,section);
  }
  assert.equal(ui.node('new-name').value,'Draft staff member');
  assert.equal(ui.node('staff-phones').value,'+966500000107');
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});

test('operation choices do not apply until Save and preserve explicit patient-operation approval',async()=>{
  const ui=await page({path:'/settings',user:{role:'admin'}});
  await ui.click(ui.document.querySelector('[data-operation-mode="live"]'));
  assert.equal(ui.node('operation-mode').value,'live');
  assert.equal(ui.node('live-reviewed').required,true);
  assert.equal(ui.node('live-reviewed').checked,false);
  assert.equal(ui.node('live-approval').classList.contains('hidden'),false);
  assert.match(ui.node('operation-current').textContent,/Staff testing/);
  assert.equal(ui.requests.filter(r=>r.body).length,0);
  ui.node('live-reviewed').checked=true;await ui.submit('operation-form');
  const write=ui.requests.find(r=>r.body);
  assert.equal(write.url,'/api/operator/settings');
  assert.equal(write.body.mode,'live');assert.equal(write.body.reviewed,true);
  assert.match(ui.node('operation-current').textContent,/Patient operation/);
  assert.equal(ui.node('live-reviewed').checked,false);
  await ui.click(ui.document.querySelector('[data-operation-mode="pilot"]'));
  assert.equal(ui.node('live-reviewed').required,false);
  assert.equal(ui.requests.filter(r=>r.body).length,1);
});

test('language changes preserve unsaved Settings edits and translate account controls',async()=>{
  const ui=await page({path:'/settings',user:{role:'admin'}});
  ui.node('staff-phones').value='+966500000107';ui.node('new-password').value='Unsaved-password';
  const count=ui.requests.length;
  await ui.click('language-toggle');
  assert.equal(ui.document.documentElement.dir,'rtl');
  assert.equal(ui.document.querySelector('.workspace-nav a[href="/#review"]').textContent,'المواعيد');
  assert.match(ui.node('user-list').querySelector('summary').text,/إدارة الحساب/);
  assert.equal(ui.node('staff-phones').value,'+966500000107');
  assert.equal(ui.node('new-password').value,'Unsaved-password');
  assert.equal(ui.requests.length,count);
  await ui.click('language-toggle');
  assert.equal(ui.document.documentElement.dir,'ltr');
  assert.equal(ui.node('user-list').querySelector('summary').text,'Manage account');
});

test('staff rows show searchable summaries and account edits remain explicit',async()=>{
  const ui=await page({path:'/settings',hash:'#users',user:{role:'admin'}});
  const row=ui.node('user-list').children[0],details=row.querySelector('details');
  assert.equal(details.open,false);
  ui.node('staff-search').value='unknown';ui.node('staff-search').listeners.input();
  assert.equal(row.classList.contains('hidden'),true);
  assert.equal(ui.node('staff-empty').classList.contains('hidden'),false);
  ui.node('staff-search').value='Reception';ui.node('staff-search').listeners.input();
  assert.equal(row.classList.contains('hidden'),false);
  details.open=true;
  const form=details.querySelector('form');form.querySelector('select').value='admin';
  assert.equal(ui.requests.filter(r=>r.body).length,0);
  await ui.submit(form);
  assert.deepEqual(ui.requests.find(r=>r.body).body,{role:'admin'});
  assert.match(ui.node('user-list').text,/Administrator/);
  assert.equal(ui.node('user-list').querySelector('details').open,true);
});

test('adding staff preserves unrelated operation edits and clears the temporary password',async()=>{
  const ui=await page({path:'/settings',user:{role:'admin'}});
  ui.node('staff-phones').value='+966500000108';
  await ui.click('add-user-toggle');
  ui.node('new-name').value='New staff';ui.node('new-username').value='new.staff';ui.node('new-password').value='Temporary-password';
  await ui.submit('user-form');
  const write=ui.requests.find(r=>r.body);
  assert.equal(write.url,'/api/users');assert.equal(write.body.role,'staff');
  assert.equal(ui.node('new-password').value,'');
  assert.equal(ui.node('new-user-panel').classList.contains('hidden'),true);
  assert.equal(ui.node('add-user-toggle').getAttribute('aria-expanded'),'false');
  assert.equal(ui.node('staff-phones').value,'+966500000108');
  assert.match(ui.node('user-list').text,/New staff/);
});

test('opening Application does not shut down and declining the close action keeps it running',async()=>{
  const ui=await page({path:'/settings',hash:'#application',user:{role:'admin'}});
  assert.equal(ui.requests.filter(r=>r.body).length,0);
  await ui.click('shutdown-app');
  assert.equal(ui.confirmations.length,1);
  assert.equal(ui.requests.some(r=>r.url==='/api/operator/shutdown'),false);
});
