import assert from 'node:assert/strict';
import test from 'node:test';
import { isImportAdmin } from './importAccess.js';

const admins = 'owner@example.com, Second@Example.com';

test('allows only verified, listed emails', () => {
  assert.equal(isImportAdmin({ email: 'Owner@example.com', email_verified: true }, admins), true);
  assert.equal(isImportAdmin({ email: 'second@example.com', email_verified: true }, admins), true);
  assert.equal(isImportAdmin({ email: 'stranger@example.com', email_verified: true }, admins), false);
  assert.equal(isImportAdmin({ email: 'owner@example.com', email_verified: false }, admins), false);
  assert.equal(isImportAdmin({ uid: 'no-email' }, admins), false);
});

test('refuses everyone when no admins are configured', () => {
  assert.equal(isImportAdmin({ email: 'owner@example.com', email_verified: true }, ''), false);
  assert.equal(isImportAdmin({ email: '', email_verified: true }, ' , '), false);
});
