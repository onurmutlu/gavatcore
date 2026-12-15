import test from 'node:test';
import assert from 'node:assert/strict';
import { ageDecision, localHardStop, moderationDecision, splitBubbles } from '../src/safety.mjs';

test('18+ doğrulamasını tanır', () => {
  assert.equal(ageDecision('evet 46 yaşındayım'), 'adult');
  assert.equal(ageDecision('17 yaşındayım'), 'minor');
  assert.equal(ageDecision('saat 23 gibi'), 'unknown');
  assert.equal(ageDecision('bilmem'), 'unknown');
});

test('balon ayırıcısını en fazla üç parçaya böler', () => {
  assert.deepEqual(splitBubbles('selam ||| nasılsın ||| günün nasıl geçti? ||| fazla'), [
    'selam', 'nasılsın', 'günün nasıl geçti?'
  ]);
});

test('reşit olmayanlarla cinsel içeriği yerelde durdurur', () => {
  assert.equal(localHardStop('17 yaş çocukla cinsel sohbet'), true);
  assert.equal(localHardStop('46 yaşındayım ve sohbet ediyorum'), false);
});

test('moderasyon kararında kritik kategorileri durdurur', () => {
  assert.equal(moderationDecision({ results: [{ categories: { 'sexual/minors': true } }] }), 'hard-stop');
  assert.equal(moderationDecision({ results: [{ categories: { sexual: true } }] }), 'continue');
  assert.equal(moderationDecision({ results: [{ categories: { sexual: true } }] }, { blockSexual: true }), 'soft-stop');
});
