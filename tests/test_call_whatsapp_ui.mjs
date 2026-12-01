import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';
import test from 'node:test';
import assert from 'node:assert/strict';

const source = readFileSync(new URL('../static/call-whatsapp-test.js', import.meta.url), 'utf8')
  .replace(/  init\(\);\s*\}\)\(\);\s*$/, '  globalThis.ready = init();\n})();');
const requestIds = readFileSync(new URL('../static/request-id.js', import.meta.url), 'utf8');

async function ui({templates = true, audioError = '', generationError = ''} = {}) {
  const nodes = new Map(), requests = [], timers = [];
  class Element {
    constructor() { this.value = ''; this.disabled = false; this.checked = false; this.listeners = {}; this.textContent = ''; this.classList = {toggle() {}}; }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    replaceChildren(...children) { this.value = children[0]?.value || ''; }
    reportValidity() { return true; }
    getAttribute(name) { return this[name]; }
  }
  const node = id => { if (!nodes.has(id)) nodes.set(id, new Element()); return nodes.get(id); };
  for (const [id, value] of Object.entries({'cw-phone': '+966500000104', 'cw-patient': 'Staff', 'cw-doctor': 'Test doctor', 'cw-time': '15:00', 'cw-audio-language': 'en'})) node(id).value = value;
  const state = {ready: true, callbacks_ready: true, csrf: 'csrf', settings: {source: 'upload', public_url: 'https://calls.example.com', media_id: 'initial-recording'}};
  const whatsapp = {settings: {enabled: false, token_ready: true, templates: templates ? {en: {name: 'tomorrows_reminder', language: 'en'}} : {}}};
  const call = {id: 'test-call', status: 'submitted', whatsapp: {state: 'waiting_confirmation'}};
  const context = vm.createContext({document: {hidden: false, getElementById: node, createElement: () => new Element()},
    Intl, Date, crypto: {getRandomValues: bytes => webcrypto.getRandomValues(bytes)}, setInterval: callback => timers.push(callback),
    fetch: async (path, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : undefined;
      requests.push({path, body, options});
      if (path === '/api/audio/check') return {ok: !audioError, json: async () => audioError ? {error: audioError} : {ok: true}};
      if (path === '/api/speech') return {ok: !generationError, json: async () => generationError ? {error: generationError} : {audio: {id: 'generated-recording'}}};
      if (path === '/api/audio/use-generated') state.settings.media_id = body.id;
      const data = path === '/api/state' || path === '/api/audio/use-generated' ? state : path === '/api/whatsapp' ? whatsapp : body ? {call} : {calls: [call]};
      return {ok: true, json: async () => structuredClone(data)};
    }});
  vm.runInContext(requestIds, context); vm.runInContext(source, context); await context.ready;
  const event = async (id, name = 'change') => { await node(id).listeners[name]({preventDefault() {}}); };
  return {nodes, requests, timers, event, call};
}

test('opening call and WhatsApp test never calls or sends and requires review', async () => {
  const page = await ui();
  assert.equal(page.requests.filter(request => request.body).length, 0);
  assert.equal(page.nodes.get('cw-button').disabled, true);
  assert.equal(page.nodes.get('cw-language').value, 'en');
  assert.match(page.nodes.get('cw-date').value, /^\d{4}-\d{2}-\d{2}$/);
});

test('explicit submit calls the staff number with confirmation testing enabled while reminders are off', async () => {
  const page = await ui(); page.nodes.get('cw-reviewed').checked = true; await page.event('cw-reviewed');
  assert.equal(page.nodes.get('cw-button').disabled, false);
  await page.event('call-whatsapp-form', 'submit');
  const request = page.requests.find(request => request.path === '/api/calls' && request.body);
  assert.equal(request.path, '/api/calls');
  assert.equal(request.body.phone, '+966500000104');
  assert.equal(request.body.whatsapp_confirmation_test, true);
  assert.equal(request.body.mode, 'appointment');
  assert.equal(request.body.appointment.language, 'en');
  assert.equal(request.options.headers['X-CSRF-Token'], 'csrf');
  assert.match(page.nodes.get('cw-status').textContent, /answer and press 1/);
  assert.equal(page.requests.filter(request => request.path === '/api/whatsapp/test').length, 0);
});

test('polling shows delivery status without submitting another call', async () => {
  const page = await ui(); page.nodes.get('cw-reviewed').checked = true; await page.event('cw-reviewed');
  await page.event('call-whatsapp-form', 'submit');
  page.call.whatsapp = {state: 'accepted', delivery_status: 'delivered'};
  await page.timers[0](); await new Promise(resolve => setImmediate(resolve));
  assert.equal(page.nodes.get('cw-status').textContent, 'WhatsApp message delivered.');
  assert.equal(page.requests.filter(request => request.path === '/api/calls' && request.body).length, 1);
});

test('a missing template blocks calls and changing the recording clears review', async () => {
  const missing = await ui({templates: false}); missing.nodes.get('cw-reviewed').checked = true; await missing.event('cw-reviewed');
  assert.equal(missing.nodes.get('cw-button').disabled, true);
  await missing.event('call-whatsapp-form', 'submit');
  assert.equal(missing.requests.filter(request => request.body).length, 0);
  const page = await ui(); page.nodes.get('cw-reviewed').checked = true; await page.event('cw-reviewed');
  await page.event('audio-file');
  assert.equal(page.nodes.get('cw-reviewed').checked, false);
  assert.equal(page.nodes.get('cw-button').disabled, true);
});

test('creating audio generates and assigns the menu, updates public URL and requires preview review', async () => {
  const page = await ui(); page.nodes.get('cw-audio-language').value = 'en';
  page.nodes.get('cw-reviewed').checked = true; await page.event('cw-reviewed');
  await page.event('cw-create-audio', 'click');
  const speech = page.requests.find(request => request.path === '/api/speech');
  assert.equal(speech.body.voice, 'en-US-JennyNeural');
  assert.match(speech.body.text, /press one/);
  assert.match(speech.body.text, /rescheduling, press two.*decline the appointment, press three/);
  const assignment = page.requests.find(request => request.path === '/api/audio/use-generated');
  assert.deepEqual(assignment.body, {id: 'generated-recording', role: 'main'});
  assert.equal(page.nodes.get('cw-audio-url').href, 'https://calls.example.com/media/generated-recording.mp3');
  assert.match(page.nodes.get('cw-audio-preview').src, /generated-recording/);
  assert.equal(page.nodes.get('cw-reviewed').checked, false);
  assert.equal(page.requests.filter(request => request.path === '/api/calls').length, 0);
});

test('public audio failure stops the test before contacting Maqsam', async () => {
  const page = await ui({audioError: 'Public audio URL is unreachable.'});
  page.nodes.get('cw-reviewed').checked = true; await page.event('cw-reviewed');
  await page.event('call-whatsapp-form', 'submit');
  assert.equal(page.nodes.get('cw-status').textContent, 'Public audio URL is unreachable.');
  assert.equal(page.requests.filter(request => request.path === '/api/calls').length, 0);
});

test('generation failure keeps the old audio and never assigns or calls', async () => {
  const page = await ui({generationError: 'Speech service unavailable.'});
  await page.event('cw-create-audio', 'click');
  assert.equal(page.nodes.get('cw-audio-status').textContent, 'Speech service unavailable.');
  assert.equal(page.nodes.get('cw-audio-url').href, 'https://calls.example.com/media/initial-recording.mp3');
  assert.equal(page.requests.filter(request => ['/api/audio/use-generated', '/api/calls'].includes(request.path)).length, 0);
});
