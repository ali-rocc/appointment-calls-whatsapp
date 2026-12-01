import {readFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
import vm from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';

const source = readFileSync(new URL('../static/request-id.js', import.meta.url), 'utf8');

test('LAN HTTP creates unique UUID v4 request IDs using secure random bytes', () => {
  let randomCalls = 0;
  const crypto = {getRandomValues(bytes) { randomCalls++; return webcrypto.getRandomValues(bytes); }};
  vm.runInNewContext(source, {crypto});
  const ids = Array.from({length: 100}, () => crypto.randomUUID());
  for (const id of ids) assert.match(id, /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
  assert.equal(new Set(ids).size, 100);
  assert.equal(randomCalls, 100);
});

test('HTTPS and localhost keep the native UUID implementation', () => {
  const native = () => 'native-request-id';
  const crypto = {randomUUID: native};
  vm.runInNewContext(source, {crypto});
  assert.equal(crypto.randomUUID, native);
});
