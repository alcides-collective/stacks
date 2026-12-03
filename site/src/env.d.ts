/// <reference types="astro/client" />
declare namespace App {
  interface Locals {
    on: string;            // the day every state on this page is computed for (YYYY-MM-DD)
    asof: string | null;   // set when the visitor asked for another day with ?asof=
    preview: boolean;
  }
}
