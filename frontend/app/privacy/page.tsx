import { siteConfig } from "@/lib/config";
export default function Page() {
  return (
    <article className="privacy-page">
      <h1>Privacy policy</h1>
      <p>Effective date: {siteConfig.privacyEffectiveDate}</p>
      {siteConfig.privacySections.map((s) => (
        <section key={s.heading}>
          <h2>{s.heading}</h2>
          <p>{s.body}</p>
        </section>
      ))}
    </article>
  );
}
