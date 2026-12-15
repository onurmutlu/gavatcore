import crypto from 'node:crypto';
import { PERSONA } from './persona.mjs';

const API_ROOT = 'https://api.openai.com/v1';

function apiKey() {
  const value = process.env.OPENAI_API_KEY;
  if (!value) throw new Error('OPENAI_API_KEY eksik. README adimlarini izle.');
  return value;
}

async function request(path, body) {
  const response = await fetch(`${API_ROOT}${path}`, {
    method: 'POST',
    headers: {
      authorization: `Bearer ${apiKey()}`,
      'content-type': 'application/json',
    },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`OpenAI istegi basarisiz (${response.status}): ${detail.slice(0, 500)}`);
  }
  return response.json();
}

export async function moderate(text) {
  return request('/moderations', {
    model: 'omni-moderation-latest',
    input: text,
  });
}

export async function reply({ text, previousResponseId, chatId }) {
  const body = {
    model: process.env.OPENAI_MODEL || 'gpt-5.4-mini',
    instructions: PERSONA,
    input: text,
    max_output_tokens: 180,
    reasoning: { effort: 'none' },
    text: { verbosity: 'low' },
    store: true,
    safety_identifier: crypto.createHash('sha256').update(String(chatId)).digest('hex'),
  };
  if (previousResponseId) body.previous_response_id = previousResponseId;

  const response = await request('/responses', body);
  return {
    id: response.id,
    text: response.output_text || '',
  };
}
