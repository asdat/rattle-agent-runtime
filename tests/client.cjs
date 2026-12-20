const { Client } = require('../build/client.js');
const assert = require('node:assert/strict');
const api = new Client(process.env.TEST_TOKEN, Number(process.argv[2]));
(async () => {
  assert.deepEqual(await api.admit("2"), { ticket: "2", allowed: true, blocked: [] });
  assert.equal((await api.admit("2")).allowed, false);
})().catch(err => { console.error(err); process.exitCode = 1; });
