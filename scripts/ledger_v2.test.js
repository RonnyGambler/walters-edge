'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { atomicWrite } = require('./ledger_v2');

test('atomicWrite replaces a complete ledger artifact', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wolfedge-ledger-'));
  try {
    const target = path.join(dir, 'ledger.json');
    fs.writeFileSync(target, '{"old":true}', 'utf8');
    atomicWrite(target, '{"new":true}');
    assert.equal(fs.readFileSync(target, 'utf8'), '{"new":true}');
    assert.deepEqual(fs.readdirSync(dir), ['ledger.json']);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('atomicWrite preserves the previous file when rename fails', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wolfedge-ledger-'));
  const target = path.join(dir, 'ledger.json');
  const rename = fs.renameSync;
  try {
    fs.writeFileSync(target, '{"old":true}', 'utf8');
    fs.renameSync = () => { throw new Error('simulated rename failure'); };
    assert.throws(() => atomicWrite(target, '{"new":true}'), /simulated rename failure/);
    assert.equal(fs.readFileSync(target, 'utf8'), '{"old":true}');
    assert.deepEqual(fs.readdirSync(dir), ['ledger.json']);
  } finally {
    fs.renameSync = rename;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
