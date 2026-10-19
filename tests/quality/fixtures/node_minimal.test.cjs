// Real built-in Node seam: no package manager or external runner.
const { test } = require('node:test');
const assert = require('node:assert/strict');
test('strict arithmetic assertion', () => assert.equal(2 + 2, 4));
test('explicit skip remains distinct', { skip: true }, () => assert.fail());
