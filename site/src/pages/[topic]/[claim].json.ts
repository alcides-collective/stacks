import type { APIRoute } from 'astro';
import { library, findClaim } from '@lib/data';
import { claimJson, json, notFoundJson, NOTE } from '@lib/api';
import { claimView, linker } from '@lib/view';
export const GET: APIRoute = ({ params, locals }) => {
  const card = library().byTopic.get(params.topic!);
  const f = card && /^c\d+$/.test(params.claim!) ? findClaim(card, params.claim!) : null;
  if (!card || !f) return notFoundJson();
  return json({ as_of: locals.on, note: NOTE, ...claimJson(claimView(card, f.claim, f.history, locals.on, linker(null))) });
};
