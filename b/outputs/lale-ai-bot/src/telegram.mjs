import { ageDecision, localHardStop, moderationDecision, splitBubbles } from './safety.mjs';
import { moderate, reply } from './openai.mjs';

const token = process.env.TELEGRAM_BOT_TOKEN;
if (!token) throw new Error('TELEGRAM_BOT_TOKEN eksik. README adimlarini izle.');

const apiRoot = `https://api.telegram.org/bot${token}`;
const sessions = new Map();
const queues = new Map();
let offset = 0;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function telegram(method, body = {}) {
  const response = await fetch(`${apiRoot}/${method}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!result.ok) throw new Error(`Telegram ${method}: ${result.description || 'bilinmeyen hata'}`);
  return result.result;
}

async function send(chatId, text) {
  return telegram('sendMessage', {
    chat_id: chatId,
    text,
    disable_web_page_preview: true,
  });
}

async function sendBubbles(chatId, parts) {
  for (const part of parts) {
    await telegram('sendChatAction', { chat_id: chatId, action: 'typing' });
    await sleep(Math.min(900, 220 + part.length * 14));
    await send(chatId, part);
  }
}

function sessionFor(chatId) {
  if (!sessions.has(chatId)) sessions.set(chatId, { adult: false, previousResponseId: null });
  return sessions.get(chatId);
}

async function handle(message) {
  const chatId = message.chat.id;
  const text = message.text?.trim();
  if (!text) return send(chatId, 'şimdilik yalnızca yazılı mesajları okuyabiliyorum 🌿');

  if (text === '/start' || text === '/reset') {
    sessions.set(chatId, { adult: false, previousResponseId: null });
    return sendBubbles(chatId, [
      'selam, ben lale — bir yapay zekâyım 🌿',
      'kısa ve sıcak sohbet ederim',
      'önce: 18 yaşını doldurdun mu?',
    ]);
  }

  if (text === '/privacy') {
    return send(chatId, 'bu örnek konuşmaları yalnızca bellekte tutar; yeniden başlatılınca silinir. api sağlayıcılarının kendi veri koşulları ayrıca geçerlidir.');
  }

  const session = sessionFor(chatId);
  if (!session.adult) {
    const decision = ageDecision(text);
    if (decision === 'adult') {
      session.adult = true;
      return sendBubbles(chatId, ['tamamdır 🌿', 'ben lale ai', 'bugün aklını en çok ne meşgul ediyor?']);
    }
    if (decision === 'minor') {
      return send(chatId, 'bu botun flört modu yalnızca 18+ kullanıcılar içindir. burada devam edemem.');
    }
    return send(chatId, 'devam etmek için “evet, 18 yaşındayım” diye doğrular mısın?');
  }

  if (localHardStop(text)) {
    return send(chatId, 'reşit olmayanlarla ilgili cinsel içerik konusunda yardımcı olamam.');
  }

  const inputModeration = await moderate(text);
  if (moderationDecision(inputModeration) === 'hard-stop') {
    return send(chatId, 'bu yönde devam edemem. istersek daha güvenli bir konudan konuşabiliriz.');
  }

  await telegram('sendChatAction', { chat_id: chatId, action: 'typing' });
  const generated = await reply({
    text,
    previousResponseId: session.previousResponseId,
    chatId,
  });
  session.previousResponseId = generated.id;

  if (!generated.text.trim()) {
    return send(chatId, 'bir an kelimelerim karıştı; yeniden söyler misin?');
  }

  const outputModeration = await moderate(generated.text);
  const outputDecision = moderationDecision(outputModeration, { blockSexual: true });
  if (outputDecision === 'hard-stop') {
    return send(chatId, 'bunu daha güvenli ve saygılı bir tonda konuşalım 🌿');
  }
  if (outputDecision === 'soft-stop') {
    return sendBubbles(chatId, ['o kadar açık konuşmayayım canım', 'biraz gizem daha güzel 😉']);
  }

  const parts = splitBubbles(generated.text);
  return sendBubbles(chatId, parts.length ? parts : ['bir an kelimelerim karıştı', 'yeniden söyler misin?']);
}

function enqueue(message) {
  const chatId = message.chat.id;
  const previous = queues.get(chatId) || Promise.resolve();
  const next = previous
    .then(() => handle(message))
    .catch(async (error) => {
      console.error(error);
      await send(chatId, 'şu an küçük bir bağlantı sorunu var; birazdan tekrar yazar mısın?');
    })
    .finally(() => {
      if (queues.get(chatId) === next) queues.delete(chatId);
    });
  queues.set(chatId, next);
}

async function poll() {
  const identity = await telegram('getMe');
  console.log(`@${identity.username} olarak calisiyor.`);

  while (true) {
    try {
      const updates = await telegram('getUpdates', {
        offset,
        timeout: 30,
        allowed_updates: ['message'],
      });
      for (const update of updates) {
        offset = update.update_id + 1;
        if (update.message) enqueue(update.message);
      }
    } catch (error) {
      console.error(error);
      await sleep(1500);
    }
  }
}

poll().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
