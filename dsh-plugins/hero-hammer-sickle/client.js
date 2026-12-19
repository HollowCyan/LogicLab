// Browser half of the hammer-and-sickle bundle.
//
// Adds international-communist imagery to the blank-session start screen:
//   1. the Hero brand mark (`conversation.hero.brand.mark`) renders a
//      five-pointed star over the hammer and sickle;
//   2. the New Session option row (`conversation.hero.options`) renders a
//      small globe beside the internationalist motto of the Communist
//      Manifesto ("Workers of the world, unite!").
//
// Everything inherits the host text color (`currentColor`) and only varies
// opacity, so the added imagery never introduces a new color: it stays legible
// in the light and dark themes without a palette of its own.
window.__ModuleLoader__.load({
  id: '@local/hero-hammer-sickle',
  factory(require) {
    const React = require('react');
    const h = React.createElement;

    const NS = 'hero-hammer-sickle';
    const DICT = {
      en: { motto: 'Workers of the world, unite!' },
      zh: { motto: '全世界无产者，联合起来！' },
    };

    // Hammer and sickle glyph from Material Design Icons (Pictogrammers),
    // Apache License 2.0. See README.md for attribution.
    const HAMMER_SICKLE =
      'M22 20.59L20.59 22l-3.14-3.14c-.56.37-1.15.7-1.79.92c-1.66.58-3.46.62-5.13.1' +
      'c-1.03-.3-1.97-.83-2.78-1.51l-3.19 3.19c-.56.59-1.53.59-2.12 0' +
      'c-.58-.56-.58-1.56 0-2.12l3.38-3.38l2.65-.52a6.1 6.1 0 0 0 2.81 1.96' +
      'c1.16.35 2.44.34 3.59-.04c.29-.09.57-.2.83-.34L7.6 9l-1.77 1.78L3 7.95' +
      'L7.95 3l4.24 1.41L9 7.6l8.31 8.29c.19-.18.34-.36.49-.56c1.5-1.97 1.62-4.91.29-7.33' +
      'C16.78 5.57 14.5 3.55 12 2c1.41.5 2.76 1.17 4 2.04s2.43 1.89 3.33 3.21' +
      'c.9 1.29 1.54 2.87 1.67 4.54c.1 1.68-.34 3.44-1.3 4.86c-.2.35-.46.63-.7.91z';

    // Five-pointed star crown, drawn for this bundle (centered at 12,4.2 in a
    // 24-unit box, point up).
    const STAR =
      'M12 0.6L12.882 2.987L15.424 3.088L13.427 4.664L14.116 7.112' +
      'L12 5.7L9.884 7.112L10.573 4.664L8.576 3.088L11.118 2.987Z';

    function HeroMark(props) {
      const requested = props && typeof props.size === 'number' ? props.size : 0;
      const size = requested > 0 ? requested : 40;
      return h('svg', {
        viewBox: '0 0 24 24',
        width: size,
        height: size,
        className: props && props.className,
        fill: 'currentColor',
        role: 'img',
        'aria-label': 'Hammer and sickle with a five-pointed star',
        focusable: 'false',
        style: { display: 'block' },
      },
        h('path', { d: STAR }),
        h('path', { d: HAMMER_SICKLE, transform: 'translate(3 7.4) scale(0.72)' }));
    }

    // Simple meridian globe: the internationalist companion to the mark.
    function GlobeGlyph() {
      return h('svg', {
        viewBox: '0 0 24 24',
        width: 12,
        height: 12,
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth: 2.2,
        strokeLinecap: 'round',
        'aria-hidden': 'true',
        focusable: 'false',
        style: { display: 'block', flex: 'none' },
      },
        h('circle', { cx: 12, cy: 12, r: 8.5 }),
        h('ellipse', { cx: 12, cy: 12, rx: 3.6, ry: 8.5 }),
        h('path', { d: 'M3.5 12h17' }));
    }

    function Motto({ t, locale }) {
      const [, bump] = React.useState(0);
      React.useEffect(() => locale.subscribe(() => bump((value) => value + 1)), [locale]);
      return h('span', {
        style: {
          display: 'inline-flex',
          alignItems: 'center',
          gap: '6px',
          minWidth: 0,
          fontSize: '11.5px',
          lineHeight: '18px',
          letterSpacing: '0.02em',
          whiteSpace: 'nowrap',
          userSelect: 'none',
          opacity: 0.66,
        },
      },
        h(GlobeGlyph),
        h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis' } }, t('motto')));
    }

    const inject = ['slots', 'locale'];

    return {
      inject,
      apply(ctx) {
        const t = ctx.locale.bind(NS);
        ctx.effect(() => ctx.locale.register(NS, DICT), 'hero-hammer-sickle: dictionaries');

        ctx.slots.inject('conversation.hero.brand.mark', () => ctx.slots.register({
          name: 'conversation.hero.brand.mark',
        }, HeroMark));

        ctx.slots.inject('conversation.hero.options', () => ctx.slots.register({
          name: 'conversation.hero.options',
          id: 'hero-hammer-sickle-motto',
          order: 100,
        }, (props) => h(Motto, { ...props, t, locale: ctx.locale })));
      },
    };
  },
});
