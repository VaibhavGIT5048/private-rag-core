# GA4 setup — not installed

No analytics script or external account connection is included in this change. First obtain the owner's GA4 measurement ID and settle the applicable consent and privacy-policy requirements. Do not send document names, questions, answers, notes, emails or authentication data as events.

After approval, add this component to the server root layout after the consent decision permits analytics. Use a dedicated client consent component if consent must be collected before loading scripts.

```tsx
import Script from 'next/script';
const id = process.env.NEXT_PUBLIC_GA_MEASUREMENT_ID;
// Render only after the required consent state is satisfied.
const analytics = id && /^G-[A-Z0-9]+$/.test(id) ? <>
  <Script src={`https://www.googletagmanager.com/gtag/js?id=${id}`} strategy="afterInteractive" />
  <Script id="citely-ga4" strategy="afterInteractive">{`
    window.dataLayer = window.dataLayer || [];
    function gtag(){dataLayer.push(arguments);}
    gtag('js', new Date());
    gtag('config', ${JSON.stringify(id)}, {send_page_view: false});
  `}</Script>
</> : null;
```

Keep automatic pageviews off until routing/consent and URL sanitization are reviewed; authentication callback URLs can contain sensitive query parameters. Add explicitly sanitized public marketing pageviews only. Review GA4 enhanced measurement before enabling it. This snippet loads GA4 but deliberately does not implement event collection.

Future workflow change: set `NEXT_PUBLIC_GA_MEASUREMENT_ID` from an approved repository variable in the production build step of `.github/workflows/deploy-frontend.yml`. Leave it unset in dev and CI. This is a build-time public identifier, not a secret. No measurement ID has been supplied and none is invented here.
