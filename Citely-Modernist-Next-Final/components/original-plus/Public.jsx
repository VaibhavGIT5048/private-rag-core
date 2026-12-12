import React, { useState, useEffect } from "react";
import {ArrowRight, ArrowUpRight, Search, BookOpen, Menu, X} from "lucide-react";
import {ChevronDown as NavChevron, ArrowUpRight as NavArrow} from "@neaticons/react/rounded-stroke";
import {asset} from "@/lib/config";
import { ThemeButton } from "../Shell";
import { Link, Logo, Badge, FAQ } from "./ui";
import { faqs, articles, docTopics, docContent } from "./data.mjs";
import {NewLanding, PosterGallery, ProductImage} from "./Experience";
import {suppliedPages, sourceDocDetails} from "./supplied.mjs";
import {HowItWorksIcon, ChatIcon, CitationIcon, CalculationIcon, PersonIcon, TeamIcon, OrganizationIcon, StudentIcon, DocsIcon, GuideIcon, QuestionIcon,
  VerifiedIcon, SearchIcon, LibraryIcon, NotesIcon} from "./icons";
const groups = {
  Product: {feature: ["citation", "Every answer, cited", "/how-it-works"], links: [
    [HowItWorksIcon, "How it works", "/how-it-works", "Follow a file from upload to answer"],
    [ChatIcon, "Document chat", "/features/document-chat", "Ask across your project files"],
    [CitationIcon, "Source citations", "/features/source-citations", "Open the passage behind a claim"],
    [CalculationIcon, "Calculations", "/blog/calculations-in-chat", "Math on cited figures, never guessed"],
  ]},
  Solutions: {feature: ["organizations", "Bring your team in", "/blog/organizations"], links: [
    [PersonIcon, "Personal workspace", "/blog/personal-workspace", "Keep your own research organized"],
    [TeamIcon, "Team chat", "/blog/team-chat", "Ask @Citely in a shared chat"],
    [OrganizationIcon, "Organizations", "/blog/organizations", "One shared library, clear roles"],
    [StudentIcon, "Students and research", "/blog/build-a-research-library", "Readings and notes you can retrace"],
  ]},
  Resources: {feature: ["notes", "From a highlight to a note", "/blog/highlights-and-notes"], links: [
    [DocsIcon, "Documentation", "/documentation", "Get started with Citely"],
    [GuideIcon, "Guides", "/blog/?category=Guides", "Learn from worked examples"],
    [QuestionIcon, "FAQs", "/faq", "Find answers to common questions"],
  ]},
};

export function PublicNav() {
  const [open, setOpen] = useState(false), [floating, setFloating] = useState(false);
  // Past the top of the page the bar floats: glass behind it, the logo down to its mark.
  useEffect(() => {
    const check = () => setFloating(scrollY > 40);
    check(); addEventListener("scroll", check, {passive: true});
    return () => removeEventListener("scroll", check);
  }, []);
  // On a desktop pointer a menu opens on hover and closes when the pointer leaves it; touch and keyboard still use the click.
  const hover = (e, isOpen) => { if (e.pointerType === "mouse") e.currentTarget.open = isOpen; };
  function close(header) {
    header.querySelectorAll("details[open]").forEach(item => item.open = false);
    setOpen(false);
  }
  return (
    <header className="public-nav" data-floating={floating} onKeyDown={e => {
      if (e.key !== "Escape") return;
      const header = e.currentTarget;
      (open ? header.querySelector(".mobile-menu") : header.querySelector("details[open] summary"))?.focus();
      close(header);
    }} onBlur={e => {
      if (!e.currentTarget.contains(e.relatedTarget)) close(e.currentTarget);
    }}>
      <Logo />
      <nav aria-label="Main navigation" className={open ? "open" : ""} onClick={e => {
        if (e.target.closest("a")) close(e.currentTarget.parentElement);
      }}>
        {Object.entries(groups).map(([label, {feature: [cover, caption, featureHref], links}]) =>
          <details name="navigation" key={label} onPointerEnter={e => hover(e, true)} onPointerLeave={e => hover(e, false)}
            onClick={e => { if (e.nativeEvent.pointerType === "mouse" && e.target.closest("summary") && e.currentTarget.open) e.preventDefault(); }}>
            <summary>{label}<NavChevron size={17}/></summary>
            <div className="nav-panel">
              <div className="nav-links">{links.map(([Icon, text, path, description]) =>
                <Link key={path} to={path}><span className="nav-icon"><Icon size={22}/></span><span>{text}<small>{description}</small></span></Link>
              )}</div>
              <Link to={featureHref} className="nav-feature"><img src={asset("/tour/"+cover+".webp")} alt="" loading="lazy" width="960" height="630"/><span>{caption}<NavArrow size={17}/></span></Link>
            </div>
          </details>
        )}
        <Link to="/blog">Journal</Link>
      </nav>
      <ThemeButton />
      <Link to="/signin" className="nav-signin">Sign in</Link>
      <Link to="/signin/?mode=signup" className="join">Sign up <ArrowUpRight size={19}/></Link>
      <button className="mobile-menu" onClick={() => setOpen(!open)} aria-label="Toggle navigation" aria-expanded={open}>
        {open ? <X/> : <Menu/>}
      </button>
    </header>
  );
}
export function Footer() {
  return (
    <footer className="footer">
      <div className="footer-top">
        <div>
          <Logo />
          <p>
            Good questions.
            <br />
            Grounded answers.
          </p>
        </div>
        {[
          [
            "Product",
            ["How it works", "/how-it-works"],
            ["Document chat", "/features/document-chat"],
            ["Source citations", "/features/source-citations"],

          ],
          [
            "Solutions",
            ["Personal workspace", "/blog/personal-workspace"],
            ["Team chat", "/blog/team-chat"],
            ["Organizations", "/blog/organizations"],
            ["Calculations", "/blog/calculations-in-chat"],
          ],
          [
            "Learn",
            ["Documentation", "/documentation"],
            ["Journal", "/blog"],
            ["FAQs", "/faq"],
            ["Research guides", "/blog/?category=Guides"],
          ],
          [
            "Citely",
            ["About", "/about"],
            ["Sign in", "/signin"],
            ["Sign up", "/signin/?mode=signup"],
            ["Privacy", "/privacy"],

          ],
        ].map(([heading, ...links]) => (
          <div key={heading}>
            <h4>{heading}</h4>
            {links.map(([l, r]) => (
              <Link to={r} key={r}>
                {l}
              </Link>
            ))}
          </div>
        ))}
      </div>
      <div className="footer-bottom">
        <span>© 2026 Citely</span>
        <button type="button" className="footer-link-button" onClick={() => window.dispatchEvent(new Event("citely:consent-open"))}>Cookie settings</button>
        <span>Made for the curious.</span>
      </div>
    </footer>
  );
}
export function Landing() {return <><NewLanding/><Footer/></>;}
const covers = {
  "how-citely-works":"citation", "team-chat":"team", organizations:"organizations", "personal-workspace":"library",
  "document-chat-source-citations":"citation", "calculations-in-chat":"calculations", "highlights-and-notes":"notes",
};
const categoryArt = {"Research practice": VerifiedIcon, Explainers: SearchIcon, Workflow: LibraryIcon, Guides: NotesIcon};
export function ArticleCard({ article: a, index = 0 }) {
  const cover = covers[a.slug], Art = categoryArt[a.category] || GuideIcon;
  return (
    <Link to={"/blog/" + a.slug} className="article-card">
      <div className={"article-art art-" + (index % 3)}>
        {cover ? <img loading="lazy" src={asset("/tour/"+cover+".webp")} alt=""/> :
          <div className="art-cover" style={{"--paper": `url("${asset("/branding/paper-field.svg")}")`}}><i><Art size={56}/></i><small>{a.category}</small></div>}
      </div>
      <div className="row between small muted">
        <span>{a.category}</span>
        <span>{a.read} min read</span>
      </div>
      <h3>{a.title}</h3>
      <p>{a.summary}</p>
      <span className="text-link">
        Read article <ArrowUpRight size={16} />
      </span>
    </Link>
  );
}
export function Blog() {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("All");
  useEffect(() => {setCat(new URLSearchParams(window.location.search).get('category') || 'All')}, []);
  const list = articles.filter(
    (a) =>
      (cat === "All" || a.category === cat) &&
      (a.title + " " + a.summary).toLowerCase().includes(q.toLowerCase()),
  );
  return (
    <>
      <main className="public-content">
        <header className="page-intro">
          <h1>
            The Citely journal
          </h1>
          <p>Practical guides to working with documents, checking sources and reviewing evidence with your team.</p>
        </header>
        <div className="toolbar">
          <div className="tabs">
            {[
              "All",
              "Research practice",
              "Explainers",
              "Workflow",
              "Guides",
            ].map((c) => (
              <button
                className={cat === c ? "active" : ""}
                onClick={() => setCat(c)}
                key={c}
              >
                {c}
              </button>
            ))}
          </div>
          <div className="searchbox">
            <Search size={17} />
            <input
              aria-label="Search articles"
              placeholder="Search the journal"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
        </div>
        <div className="article-grid">
          {list.map((a, i) => (
            <ArticleCard article={a} key={a.slug} index={i} />
          ))}
        </div>
        {!list.length && (
          <p className="empty">No articles match. Try a broader search.</p>
        )}
        {!q && cat === "All" && <PosterGallery/>}
        <section className="closing small-closing">
          <h2>Your next good read?</h2>
          <p>Explore the documentation for a closer look at the workflow.</p>
          <Link to="/documentation" className="button primary">
            Open the field guide <BookOpen size={17} />
          </Link>
        </section>
      </main>
      <Footer />
    </>
  );
}
export function Article({ slug }) {
  const a = articles.find((x) => x.slug === slug) || articles[0];
  const [current, setCurrent] = useState(0), [progress, setProgress] = useState(0);
  useEffect(() => {
    const sections = [...document.querySelectorAll(".article-layout article section[id^='section-']")];
    const rise = new IntersectionObserver(entries => entries.forEach(e => { if (e.isIntersecting) { e.target.classList.add("is-in"); rise.unobserve(e.target); } }), {rootMargin: "0px 0px -10% 0px"});
    sections.forEach(el => rise.observe(el));
    // The current chapter is the last one whose heading has passed the middle of the screen; progress is how far down the page is.
    const read = () => {
      const h = document.documentElement.scrollHeight - innerHeight;
      setProgress(h > 0 ? Math.min(1, scrollY / h) : 0);
      const passed = sections.filter(el => el.getBoundingClientRect().top < innerHeight * .5);
      setCurrent(passed.length ? Number(passed.at(-1).id.split("-")[1]) : 0);
    };
    read(); addEventListener("scroll", read, {passive: true});
    return () => { rise.disconnect(); removeEventListener("scroll", read); };
  }, [slug]);
  return (
    <>
      <div className="read-progress" aria-hidden="true" style={{transform: `scaleX(${progress})`}}/>
      <main className="article-layout">
        <aside>
          <Link to="/blog">← All articles</Link>
          <p className="eyebrow">IN THIS ARTICLE</p>
          {a.sections.map(([t], i) => (
            <a
              key={t}
              className="chapter-link"
              href={"#section-" + i}
              aria-current={current === i ? "true" : undefined}
              onClick={(e) => {
                e.preventDefault();
                document
                  .getElementById("section-" + i)
                  ?.scrollIntoView({ behavior: "smooth" });
              }}
            >
              <span>{String(i + 1).padStart(2, "0")}</span>{t}
            </a>
          ))}
        </aside>
        <article>
          <header>
            <Badge>{a.category}</Badge>
            <h1>{a.title}</h1>
            <p className="lead">{a.summary}</p>
            <div className="byline">
              <span className="avatar">C</span>
              <span>
                Citely editorial
                <br />
                <small>{a.read} min read</small>
              </span>
            </div>
          </header>
          {covers[a.slug] && <picture className="article-gif">
            <source media="(prefers-reduced-motion: no-preference)" srcSet={asset("/tour/"+covers[a.slug]+".gif")}/>
            <img src={asset("/tour/"+covers[a.slug]+".webp")} alt="" width="960" height="630"/>
          </picture>}
          {a.sections.map(([h, p], i) => (
            <section id={"section-" + i} key={h}>
              <h2>{h}</h2>
              <p>{p}</p>
            </section>
          ))}
          <section>
            <h2>Try the workflow</h2>
            <p>
              Sign in and choose a file to try this in your workspace.
            </p>
            <Link to="/signin" className="join">
              Sign in <ArrowRight size={19}/>
            </Link>
          </section>
          <section>
            <h2>Related questions</h2>
            <FAQ items={faqs.slice(1, 3)} />
          </section>
        </article>
      </main>
      <Footer />
    </>
  );
}
export function Docs({ slug }) {
  const [q, setQ] = useState("");
  const topic = docTopics.find((d) => d[0] === slug);
  return (
    <>
      <main className="docs-layout">
        <aside>
          <h3>Field guide</h3>
          <div className="searchbox">
            <Search size={16} />
            <input
              aria-label="Search documentation"
              placeholder="Find a topic…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <Link to="/documentation" className={!slug ? "selected" : ""}>
            Overview
          </Link>
          {docTopics
            .filter((d) => d.join(" ").toLowerCase().includes(q.toLowerCase()))
            .map(([id, t]) => (
              <Link
                key={id}
                to={"/documentation/" + id}
                className={id === slug ? "selected" : ""}
              >
                {t}
              </Link>
            ))}
          <Link to="/faq">Frequently asked questions</Link>
        </aside>
        <article>
          <p className="eyebrow">
            DOCUMENTATION / {topic ? "GUIDE" : "START HERE"}
          </p>
          <h1>
            {topic ? (
              topic[1]
            ) : (
              <>
                Understand the product.<br/><em>Follow the evidence.</em>
              </>
            )}
          </h1>
          <p className="lead">
            {topic
              ? topic[2]
              : "Everything you need to move from a folder of documents to an answer you can check."}
          </p>
          {!topic ? (
            <>
              <ProductImage name="workspace"/>
<PosterGallery compact/>
<div className="doc-grid">
                {docTopics.map(([id, t, p], i) => (
                  <Link
                    key={id}
                    to={"/documentation/" + id}
                    className="doc-card"
                  >
                    <span className="muted">0{i + 1}</span>
                    <h3>{t}</h3>
                    <p>{p}</p>
                    <ArrowUpRight size={18} />
                  </Link>
                ))}
              </div>
            </>
          ) : (
            <>
              <div className="answer-box">
                <strong>In brief</strong>
                <p>
                  {topic[2]} Start with a focused source set and keep the
                  evidence visible as you work.
                </p>
              </div>
              {(sourceDocDetails[slug] || docContent[slug] || docContent["getting-started"]).map(
                ([h, p]) => (
                  <section key={h}>
                    <h2>{h}</h2>
                    <p className="doc-body">{p}</p>
                  </section>
                ),
              )}
              <ProductImage name={slug==='ingestion-pipeline'?'library':slug==='citations-annotations'?'source-citation':'document-chat'}/>
              {({'ingestion-pipeline':2,retrieval:3,'answer-generation':3,'source-viewers':5,'citations-annotations':4})[slug]&&<PosterGallery day={({ 'ingestion-pipeline':2,retrieval:3,'answer-generation':3,'source-viewers':5,'citations-annotations':4})[slug]}/>}
              {slug==='citations-annotations'&&<PosterGallery day={6}/>}
              <h2>Walk through the workflow</h2>
              <ol className="steps">
                <li>
                  <strong>Choose your source.</strong> Open a document from the
                  library or use a sample collection.
                </li>
                <li>
                  <strong>Ask one focused question.</strong> Name the concept or
                  section you want explained.
                </li>
                <li>
                  <strong>Inspect the citation.</strong> Compare the answer with
                  its highlighted evidence.
                </li>
                <li>
                  <strong>Keep your reasoning.</strong> Save a highlight and add
                  your own note.
                </li>
              </ol>
              <Link
                to="/chat/rag"
                className="button primary"
              >
                Try this in the workspace <ArrowRight size={16} />
              </Link>
              <h2>When something looks wrong</h2>
              <p>
                Check that the selected document is the intended source. If an
                answer is unsupported, inspect the passage and preserve the
                question as a reproducible example. A missing highlight, a
                retrieval miss, and an incorrect interpretation are different
                issues.
              </p>
              {slug === "interactive-demo" && <div className="notice">
                Studio behavior is simulated. No private files are sent to a
                model or server.
              </div>}
              <h2>Related questions</h2>
              <FAQ items={faqs.slice(1, 3)} />
              <div className="row between">
                <Link to="/documentation">← Documentation overview</Link>
                <Link to="/documentation/citations-annotations">
                  Citations & annotations →
                </Link>
              </div>
            </>
          )}
        </article>
      </main>
      <Footer />
    </>
  );
}
export function Info({page}){const p=suppliedPages[page]||suppliedPages.about;return <><main className="public-content supplied-page"><header className="page-intro"><h1>{p.title}</h1><p>{p.intro}</p><Link to="/signin/?mode=signup" className="join">Sign up <ArrowUpRight size={17}/></Link></header><ProductImage name={p.image}/><div className="supplied-sections">{p.sections.map(([title,body],i)=><section key={title}><span>{String(i+1).padStart(2,'0')}</span><h2>{title}</h2><p>{body}</p></section>)}</div><FAQ items={faqs.slice(0,3)}/></main><Footer/></>;}
