// What every page hands to the theme.
import type { AstroGlobal } from 'astro';
import { library, siteUrl, type Site } from './data';
import { linker } from './view';
import { today, human } from './state';

export interface Ctx {
  site: Site; base: string; on: string; onHuman: string; today: string; asof: string | null; preview: boolean;
  path: string; link: (p: string) => string; generated: string; sourceLanguage: string;
}

export function context(Astro: AstroGlobal | { locals: App.Locals; url: URL }): Ctx {
  const lib = library();
  const { on, asof, preview } = Astro.locals;
  return { site: lib.site, base: siteUrl(), on, onHuman: human(on), today: today(), asof, preview, path: Astro.url.pathname,
    link: linker(asof), generated: lib.generated, sourceLanguage: lib.sourceLanguage };
}
