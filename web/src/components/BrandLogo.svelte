<script module lang="ts">
  let nextLogoId = 0;
</script>

<script lang="ts">
  interface Props {
    size?: number;
    decorative?: boolean;
    label?: string;
  }

  let { size = 40, decorative = true, label = "BD News Lens" }: Props = $props();

  const uid = ++nextLogoId;
  const bgId = `bdnl-bg-${uid}`;
  const sunId = `bdnl-sun-${uid}`;
  const cutoutId = `bdnl-cutout-${uid}`;
</script>

<svg
  class="brand-logo"
  width={size}
  height={size}
  viewBox="0 0 64 64"
  aria-hidden={decorative ? "true" : undefined}
  role={decorative ? undefined : "img"}
  aria-label={decorative ? undefined : label}
>
  <defs>
    <linearGradient id={bgId} x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0f7b5b" />
      <stop offset="100%" stop-color="#08543d" />
    </linearGradient>
    <radialGradient id={sunId} cx="35%" cy="32%" r="68%">
      <stop offset="0%" stop-color="#f03a47" />
      <stop offset="100%" stop-color="#c4202b" />
    </radialGradient>
    <mask id={cutoutId}>
      <rect x="0" y="0" width="64" height="64" fill="#ffffff" />
      <circle cx="39" cy="38" r="16.4" fill="#000000" />
    </mask>
  </defs>

  <rect x="0" y="0" width="64" height="64" rx="15" fill={`url(#${bgId})`} />
  <rect
    class="brand-logo-rim"
    x="0.6"
    y="0.6"
    width="62.8"
    height="62.8"
    rx="14.4"
    fill="none"
    stroke="rgba(255,255,255,0.18)"
    stroke-width="1.2"
  />

  <g mask={`url(#${cutoutId})`}>
    <rect x="9" y="9" width="32" height="42" rx="4.5" fill="#f7f8f7" />
    <rect x="14" y="15.5" width="22" height="5" rx="2" fill="#0b6b4f" />
    <rect x="14" y="24.5" width="14" height="4" rx="2" fill="#1e8264" />
    <rect x="14" y="32.5" width="10" height="4" rx="2" fill="#1e8264" />
  </g>

  <line
    x1="47.7"
    y1="46.7"
    x2="53.8"
    y2="52.8"
    stroke="#f7f8f7"
    stroke-width="5.2"
    stroke-linecap="round"
  />
  <circle cx="39" cy="38" r="10.4" fill={`url(#${sunId})`} />
  <circle cx="39" cy="38" r="12" fill="none" stroke="#f7f8f7" stroke-width="3.6" />
  <path
    d="M 33.1 35.1 A 6.5 6.5 0 0 1 36.8 31.8"
    fill="none"
    stroke="#ffffff"
    stroke-width="2.1"
    stroke-linecap="round"
    opacity="0.88"
  />
</svg>

<style>
  .brand-logo {
    display: block;
    flex-shrink: 0;
    filter: drop-shadow(0 1px 2px rgba(15, 20, 18, 0.14));
  }

  :global(:root:has(> head > meta[name="color-scheme"][content="dark"])) .brand-logo-rim {
    stroke: rgba(110, 231, 183, 0.34);
  }

  @media (prefers-color-scheme: dark) {
    :global(:root:not(:has(> head > meta[name="color-scheme"][content="light"]))) .brand-logo-rim {
      stroke: rgba(110, 231, 183, 0.34);
    }
  }
</style>
