# Hammer and sickle hero mark

A small DSH Web UI bundle that adds international-communist imagery to the
blank-session start screen, all in the host's own text color:

1. **Hero brand mark** (`conversation.hero.brand.mark`) — a five-pointed star
   over the hammer and sickle, replacing the shipped swimming-fish fallback.
2. **New Session option row** (`conversation.hero.options`) — a small globe
   icon beside the internationalist motto “全世界无产者，联合起来！ /
   Workers of the world, unite!”, localized through the Client locale service.

Nothing paints a color of its own: every glyph uses `currentColor` and only
varies opacity, so the additions stay monochrome and follow the light/dark
theme. The start screen therefore shows the communist emblem and the
Manifesto motto without a separate palette, panel, or motion.

## Behaviour

- Registers one `single`-slot occupant in `conversation.hero.brand.mark`.
- Registers one `list` entry (`hero-hammer-sickle-motto`, order 100) in
  `conversation.hero.options`, which the New Session row renders only with a
  Session.
- Registers a tiny locale dictionary (`hero-hammer-sickle`) with `en` and `zh`
  motto strings; no hard-coded UI text.
- Renders every SVG at the size the host asks for (mark: the Hero's 34 px) and
  inherits color; adds no timers, listeners, DOM writes, or extra stylesheets.
- Registrations are owned by the plugin context and disposed on unload.

## Files

| File | Purpose |
| --- | --- |
| `package.json` | Bundle manifest, `dsh.bundle.patch`, and `dsh.client` declaration |
| `cordis.patch.yml` | Inserts the Host row `hero-hammer-sickle` |
| `index.js` | Host half (no-op renderer owner) |
| `client.js` | Browser half: module loader factory and slot registrations |
| `locale/en.json`, `locale/zh.json` | Plugin Manager display metadata |
| `icon.svg` | Plugin Manager artwork (star over hammer and sickle) |

## Artwork attribution

The hammer-and-sickle glyph is taken from **Material Design Icons** by
Pictogrammers (<https://pictogrammers.com/library/mdi/icon/hammer-sickle/>),
licensed under the **Apache License 2.0**
(<https://github.com/Templarian/MaterialDesign/blob/master/LICENSE>). The
five-pointed star and meridian globe are original drawings for this bundle;
the plugin code is original work.
