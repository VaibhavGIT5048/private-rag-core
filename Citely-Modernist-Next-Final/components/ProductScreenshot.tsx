import { asset } from '@/config';

export function ProductScreenshot({name, alt, caption}: {name:string; alt:string; caption:string}) {
  return (
    <figure className="product-screenshot">
      {(['light', 'dark'] as const).map(theme => (
        <a key={theme} className={`product-screenshot-${theme}`} href={asset(`/screenshots/${name}-${theme}.jpg`)} target="_blank" rel="noreferrer" aria-label={`${caption} — open full-size screenshot`}>
          <img src={asset(`/screenshots/${name}-${theme}.jpg`)} alt={alt} width={1600} height={1000} loading="lazy" decoding="async" />
        </a>
      ))}
      <figcaption><span>{caption}</span><small>Sample documents · Select image to enlarge ↗</small></figcaption>
    </figure>
  );
}
