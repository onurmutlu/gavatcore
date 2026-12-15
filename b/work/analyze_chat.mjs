import fs from 'node:fs';

const file = process.argv[2];
if (!file) throw new Error('Usage: node analyze_chat.mjs <messages.html>');

const html = fs.readFileSync(file, 'utf8');
const lines = html.split(/\r?\n/);
const messages = [];
let currentSender = '';
let pendingSender = null;
let inFrom = false;
let inText = false;
let textLines = [];
let time = '';

function decode(value) {
  return value
    .replace(/<br\s*\/?\s*>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
    .trim();
}

for (const line of lines) {
  const timeMatch = line.match(/class="pull_right date details" title="[^"]+">([^<]+)/);
  if (timeMatch) time = timeMatch[1].trim();

  if (line.includes('<div class="from_name">')) {
    inFrom = true;
    pendingSender = '';
    continue;
  }
  if (inFrom) {
    if (line.trim() === '</div>') {
      currentSender = decode(pendingSender);
      inFrom = false;
    } else {
      pendingSender += `${line}\n`;
    }
    continue;
  }

  if (line.includes('<div class="text">')) {
    inText = true;
    textLines = [];
    const rest = line.split('<div class="text">')[1];
    if (rest) textLines.push(rest);
    continue;
  }
  if (inText) {
    if (line.trim() === '</div>') {
      const text = decode(textLines.join('\n'));
      if (text) messages.push({ sender: currentSender || 'UNKNOWN', time, text });
      inText = false;
    } else {
      textLines.push(line);
    }
  }
}

const botName = [...new Set(messages.map((m) => m.sender))]
  .find((name) => name.toLocaleLowerCase('tr').includes('elina'));
const bot = messages.filter((m) => m.sender === botName);
const user = messages.filter((m) => m.sender !== botName);

function stats(list) {
  const words = list.flatMap((m) => m.text.split(/\s+/).filter(Boolean));
  const normalized = list.map((m) => m.text.toLocaleLowerCase('tr').replace(/[^\p{L}\p{N}\s]/gu, '').replace(/\s+/g, ' ').trim());
  const freq = new Map();
  for (const value of normalized) freq.set(value, (freq.get(value) || 0) + 1);
  return {
    messages: list.length,
    words: words.length,
    avgWords: +(words.length / Math.max(1, list.length)).toFixed(2),
    questions: list.filter((m) => m.text.includes('?') || /^(ne|neden|nasıl|nasil|nerede|nerelisin|kaç|kac|kim)\b/i.test(m.text)).length,
    emojiMessages: list.filter((m) => /\p{Extended_Pictographic}/u.test(m.text)).length,
    repeatedExact: [...freq.entries()].filter(([, count]) => count > 1).sort((a, b) => b[1] - a[1]).slice(0, 20),
  };
}

const botBigrams = new Map();
for (const message of bot) {
  const tokens = message.text.toLocaleLowerCase('tr').replace(/[^\p{L}\p{N}\s]/gu, '').split(/\s+/).filter(Boolean);
  for (let i = 0; i < tokens.length - 1; i++) {
    const gram = `${tokens[i]} ${tokens[i + 1]}`;
    botBigrams.set(gram, (botBigrams.get(gram) || 0) + 1);
  }
}

const ignoredQuestions = [];
for (let i = 0; i < messages.length - 1; i++) {
  const a = messages[i];
  const b = messages[i + 1];
  if (a.sender !== botName && b.sender === botName && (a.text.includes('?') || /^(ne|neden|nasıl|nasil|nerede|kaç|kac|kim)\b/i.test(a.text))) {
    ignoredQuestions.push({ user: a.text, bot: b.text });
  }
}

console.log(JSON.stringify({
  participants: [...new Set(messages.map((m) => m.sender))],
  total: messages.length,
  botName,
  bot: stats(bot),
  user: stats(user),
  topBotBigrams: [...botBigrams.entries()].sort((a, b) => b[1] - a[1]).slice(0, 30),
  questionReplyPairs: ignoredQuestions,
  keywordCounts: Object.fromEntries([
    'canim', 'hediye', 'reklam', 'goster', 'göster', 'para', 'maas', 'maaş',
    'kadikoy', 'kadıköy', 'model', 'buluş', 'bulus', 'telegram', 'bot', 'yapay zeka'
  ].map((needle) => [needle, bot.filter((m) => m.text.toLocaleLowerCase('tr').includes(needle)).length])),
  botMessagesWithCommercialLanguage: bot.filter((m) => /(hediye|reklam|para|maaş|maas|ödeme|odeme|gönder|gonder|atcam|goster|göster)/i.test(m.text)),
  botIdentityClaims: bot.filter((m) => /(yaşındayım|yasindayim|kadıköy|kadikoy|istanbul|model|çalış|calis|otur|buluş|bulus)/i.test(m.text)),
  lastMessages: messages.slice(-40),
  ...(process.argv.includes('--transcript') ? { transcript: messages } : {}),
}, null, 2));
