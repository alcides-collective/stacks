import type { APIRoute } from 'astro';
import { library } from '@lib/data';
import { text } from '@lib/api';
export const GET: APIRoute = ({ params }) => {
  const md = library().markdown.get(params.topic!);
  return md ? text(md, 'text/markdown') : text('Not found.\n', 'text/plain', 404);
};
