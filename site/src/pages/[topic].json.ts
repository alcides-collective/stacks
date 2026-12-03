import type { APIRoute } from 'astro';
import { library } from '@lib/data';
import { cardJson, json, notFoundJson } from '@lib/api';
export const GET: APIRoute = ({ params, locals }) => {
  const card = library().byTopic.get(params.topic!);
  return card ? json(cardJson(card, locals.on)) : notFoundJson();
};
