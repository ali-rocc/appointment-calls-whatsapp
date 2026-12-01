import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';
import test from 'node:test';
import assert from 'node:assert/strict';
import {makeDocument} from './ui_dom.mjs';

const template=readFileSync(new URL('../templates/call_setup.html',import.meta.url),'utf8');
const requestIds=readFileSync(new URL('../static/request-id.js',import.meta.url),'utf8');
const navigation=readFileSync(new URL('../static/setup-ui.js',import.meta.url),'utf8');
const controller=readFileSync(new URL('../static/call-setup.js',import.meta.url),'utf8');
const whatsapp=readFileSync(new URL('../static/call-whatsapp-test.js',import.meta.url),'utf8').replace(/  init\(\);\s*\}\)\(\);\s*$/, '  globalThis.whatsappReady=init();\n})();');

async function page({hash='',language='en'}={}){
  const document=makeDocument(template),node=id=>document.getElementById(id),events={},requests=[],timers=[];
  const location={hash};
  const state={csrf:'test-csrf',ready:true,callbacks_ready:true,audio_ready:true,credentials_ready:true,
    settings:{base_url:'api.maqsam.com',public_url:'https://calls.example.com',source:'upload',media_id:'saved-audio',media_name:'Saved recording',use_closing:false,response_media:{}}};
  node('call-whatsapp-form').reportValidity=()=>true;
  const context=vm.createContext({document,location,console,Date,Intl,crypto:{getRandomValues:bytes=>webcrypto.getRandomValues(bytes)},
    localStorage:{getItem:()=>language,setItem(){}},window:{addEventListener:(event,fn)=>events[event]=fn},
    FormData:class {constructor(){this.entries=[];}append(key,value){this.entries.push([key,value]);}},setInterval:fn=>timers.push(fn),
    fetch:async(path,options={})=>{
      const body=options.body&&typeof options.body==='string'?JSON.parse(options.body):options.body;requests.push({path,body,headers:options.headers});
      let data={};
      if(path==='/api/state')data=state;
      else if(path==='/api/settings'){Object.assign(state.settings,body);data=state;}
      else if(path==='/api/speech/voices')data={voices:[{id:'ar-SA-ZariyahNeural',label:'Zariyah',language:'ar'},{id:'en-US-JennyNeural',label:'Jenny',language:'en'}]};
      else if(path==='/api/speech')data={audio:{id:'generated',name:'Generated MP3',preview_url:'/generated.mp3',download_url:'/generated-download.mp3'}};
      else if(path==='/api/audio/use-generated'){state.settings.media_id=body.id;data=state;}
      else if(path==='/api/whatsapp')data={settings:{token_ready:true,templates:{en:{name:'reminder',language:'en'}}}};
      else if(path==='/api/calls')data=body?{call:{id:'call-1',status:'submitted'}}:{calls:[]};
      else if(path!=='/api/audio/check')throw new Error('Unexpected API request: '+path);
      return {ok:true,json:async()=>structuredClone(data)};
    }});
  vm.runInContext(requestIds,context);vm.runInContext(navigation,context);vm.runInContext(controller,context);vm.runInContext(whatsapp,context);
  await vm.runInContext('appReady',context);await context.whatsappReady;
  return {node,document,requests,context,timers,
    navigate:hash=>{location.hash=hash;events.hashchange();},
    event:async(id,event='click')=>node(id).listeners[event]({preventDefault(){}})};
}

function visibleSection(ui){return ui.document.querySelectorAll('[data-setup-panel]').filter(n=>!n.classList.contains('hidden')).map(n=>n.dataset.setupPanel);}

test('setup opens on Connection with navigation in the top bar',async()=>{
  const ui=await page();
  assert.deepEqual(visibleSection(ui),['connection']);
  assert.ok(ui.document.querySelector('.app-header .workspace-nav'));
  assert.equal(ui.node('back-to-appointments'),null);
  assert.equal(ui.document.querySelector('.workspace-nav [aria-current="page"]').id,'call-connection-link');
  assert.equal(ui.node('call-connection-link').href,'/setup#connection');
  assert.equal(ui.document.querySelector('.workspace-nav a[href="/#review"]').href,'/#review');
  assert.ok(!template.includes('/static/app.css')&&!template.includes('sidebar'));
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});

test('setup views and old bookmark targets keep drafts and never save or call on navigation',async()=>{
  const ui=await page();ui.node('access-secret').value='draft-secret';await ui.event('access-secret','input');
  ui.node('speech-text').value='Unsaved script';ui.node('phone').value='+966500000104';ui.node('menu-reviewed').checked=true;
  for(const [hash,section] of [['#call','call'],['#call-whatsapp-test','call-whatsapp-test'],['#text-to-audio','recordings'],['#response-audio','recordings'],['#recordings','recordings'],['#history','history'],['#connection','connection']]){
    ui.navigate(hash);assert.deepEqual(visibleSection(ui),[section]);
    assert.equal(ui.document.querySelector('.settings-menu [aria-current="location"]').dataset.setupLink,section);
  }
  ui.navigate('#response-audio');
  assert.equal(ui.node('response-audio').classList.contains('hidden'),false);
  assert.equal(ui.node('text-to-audio').classList.contains('hidden'),true);
  assert.equal(ui.node('access-secret').value,'draft-secret');assert.equal(ui.node('speech-text').value,'Unsaved script');
  assert.equal(ui.node('phone').value,'+966500000104');assert.equal(ui.node('menu-reviewed').checked,true);
  assert.equal(ui.node('call-button').disabled,true);
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});

test('Arabic and English switch labels and statuses while preserving forms and active view',async()=>{
  const ui=await page({hash:'#call',language:'ar'});
  assert.equal(ui.document.documentElement.dir,'rtl');assert.equal(ui.node('readiness').textContent,'جاهز للاتصال');
  ui.node('access-key').value='draft-key';await ui.event('access-key','input');
  await ui.event('language-toggle');assert.equal(ui.document.documentElement.dir,'ltr');
  assert.equal(ui.node('readiness').textContent,'Unsaved changes');assert.equal(ui.node('call-button').textContent,'Call this number');
  assert.deepEqual(visibleSection(ui),['call']);assert.equal(ui.node('access-key').value,'draft-key');
  await ui.event('language-toggle');assert.equal(ui.node('readiness').textContent,'تغييرات غير محفوظة');
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});

test('connection save sends settings once and clears credential fields without placing a call',async()=>{
  const ui=await page();ui.node('access-key').value='new-key';ui.node('access-secret').value='new-secret';
  await ui.event('access-key','input');await ui.event('settings-form','submit');
  const writes=ui.requests.filter(r=>r.body);assert.equal(writes.length,1);assert.equal(writes[0].path,'/api/settings');
  assert.equal(writes[0].body.access_secret,'new-secret');assert.equal(writes[0].headers['X-CSRF-Token'],'test-csrf');
  assert.equal(ui.node('access-key').value,'');assert.equal(ui.node('access-secret').value,'');
});

test('test call requires recording review and explicit submit with the existing payload',async()=>{
  const ui=await page({hash:'#call'});assert.equal(ui.node('call-button').disabled,true);
  assert.equal(ui.node('call-audio-preview').src,'/api/audio/preview?v=saved-audio');
  ui.node('phone').value='+966500000104';ui.node('menu-reviewed').checked=true;await ui.event('menu-reviewed','change');
  assert.equal(ui.node('call-button').disabled,false);
  await ui.event('call-form','submit');const writes=ui.requests.filter(r=>r.body);assert.equal(writes.length,1);
  assert.equal(writes[0].path,'/api/calls');assert.equal(writes[0].body.mode,'appointment');assert.equal(writes[0].body.menu_reviewed,true);
  assert.equal(writes[0].body.phone,'+966500000104');assert.equal(writes[0].body.timeout,60);
});

test('audio generation and assignment stay explicit and reset approval without calling',async()=>{
  const ui=await page({hash:'#text-to-audio'});ui.node('menu-reviewed').checked=true;
  await ui.event('speech-template');await ui.event('speech-form','submit');
  assert.match(ui.requests.find(r=>r.path==='/api/speech').body.text,/لتأكيد الحضور اضغط واحد.*لطلب تغيير الموعد اضغط اثنين.*للاعتذار عن الحضور اضغط ثلاثة/);
  assert.equal(ui.node('speech-result').classList.contains('hidden'),false);assert.equal(ui.node('speech-preview').src,'/generated.mp3');
  assert.deepEqual(ui.requests.filter(r=>r.body).map(r=>r.path),['/api/speech']);
  await ui.event('speech-use');assert.equal(ui.node('menu-reviewed').checked,false);
  assert.deepEqual(ui.requests.filter(r=>r.body).map(r=>r.path),['/api/speech','/api/audio/use-generated']);
});

test('invalid connection fields reveal Connection when saving from another setup view',async()=>{
  const ui=await page({hash:'#response-audio'});ui.node('base-url').value='';
  await ui.event('settings-form','invalid');assert.deepEqual(visibleSection(ui),['connection']);
  assert.equal(ui.requests.filter(r=>r.body).length,0);
});
