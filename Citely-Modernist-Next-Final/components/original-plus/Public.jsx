import React, { useState, useEffect } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  Search,
  Check,
  Plus,
  BookOpen,
  Quote,
  FileText,
  Layers,
  Command,
  Play,
  ChevronRight,
} from "lucide-react";
import {OPEN_SIGNUP} from "@/config";
import { ThemeButton } from "../Shell";
import { Link, Logo, Button, Badge, FAQ, SectionTitle, Field } from "./ui";
import { faqs, articles, docTopics, papers, docContent } from "./data.mjs";
import {NewLanding, PosterGallery, ProductImage, Film} from "./Experience";
import {suppliedPages, sourceDocDetails} from "./supplied.mjs";
export function PublicNav() {
  const [open, setOpen] = useState(false);
  return (
    <header className="public-nav">
      <Logo />
      <nav className={open ? "open" : ""} onClick={()=>setOpen(false)}>
        <Link to="/how-it-works">Product</Link>
        <Link to="/documentation">Documentation</Link>
        <Link to="/blog">Journal</Link>

      </nav>
      <ThemeButton />
      <Link to="/signin/?mode=signup" className="text-link signup-link">Sign up</Link>
      <Link to="/try-demo" className="button primary">
        {OPEN_SIGNUP ? "Create an account" : "Request demo"} <ArrowUpRight size={16} />
      </Link>
      <button
        className="mobile-menu"
        onClick={() => setOpen(!open)}
        aria-label="Toggle navigation"
        aria-expanded={open}
      >
        ☰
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
            "Learn",
            ["Documentation", "/documentation"],
            ["Journal", "/blog"],
            ["FAQs", "/faq"],
            ["Research guides", "/blog?category=Guides"],
          ],
          [
            "Citely",
            ["About", "/about"],
            ["Request a demo", "/try-demo"],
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
export function Landing({design}) {return <><NewLanding design={design}/><Footer/></>;}
export function ArticleCard({ article: a, index = 0 }) {
  return (
    <Link to={"/blog/" + a.slug} className="article-card">
      <div className={"article-art art-" + (index % 3)}>
        <span>
          {index % 3 === 0 ? "[1]" : index % 3 === 1 ? "Q → A" : "Aa"}
        </span>
        <small>{a.category}</small>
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
          <p className="eyebrow">THE CITELY JOURNAL</p>
          <h1>
            Notes on
            <br />
            <em>knowing more.</em>
          </h1>
          <p>
            The original Building in Public series, plus practical ideas for better questions, stronger evidence, and thoughtful work.
          </p>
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
        <PosterGallery/>
<h2 className="reading-heading">Further reading</h2>
<div className="article-grid">
          {list.map((a, i) => (
            <ArticleCard article={a} key={a.slug} index={i} />
          ))}
        </div>
        {!list.length && (
          <p className="empty">No articles match. Try a broader search.</p>
        )}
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
  return (
    <>
      <main className="article-layout">
        <aside>
          <Link to="/blog">← All articles</Link>
          <p className="eyebrow">IN THIS ARTICLE</p>
          {a.sections.map(([t], i) => (
            <a
              key={t}
              href={"#section-" + i}
              onClick={(e) => {
                e.preventDefault();
                document
                  .getElementById("section-" + i)
                  ?.scrollIntoView({ behavior: "smooth" });
              }}
            >
              {t}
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
                Citely editorial · Review draft
                <br />
                <small>Updated 20 October 2026 · {a.read} min read</small>
              </span>
            </div>
          </header>
          <div className="answer-box">
            <strong>The short answer</strong>
            <p>{a.sections[0][1]}</p>
          </div>
          {a.sections.map(([h, p], i) => (
            <section id={"section-" + i} key={h}>
              <h2>{h}</h2>
              <p>{p}</p>
              {i === 1 && (
                <blockquote>
                  Keep the claim and the evidence close enough to compare.
                </blockquote>
              )}
            </section>
          ))}
          <section>
            <h2>Try the workflow</h2>
            <p>
              Open the sample workspace, ask a question, and follow the citation
              to its passage. Add a note explaining what the passage does—and
              does not—support.
            </p>
            <Link to="/chat/rag" className="button primary">
              Explore an example <ArrowRight size={17} />
            </Link>
          </section>
          <section>
            <h2>Related questions</h2>
            <FAQ items={faqs.slice(1, 3)} />
          </section>
          <p className="small muted">
            Editorial draft for design review. Product-specific details should
            be verified before publication.
          </p>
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
export function Info({page}){const p=suppliedPages[page]||suppliedPages.about;return <><main className="public-content supplied-page"><header className="page-intro"><h1>{p.title}</h1><p>{p.intro}</p><Link to="/try-demo" className="button primary">Request demo <ArrowUpRight size={17}/></Link></header><ProductImage name={p.image}/><div className="supplied-sections">{p.sections.map(([title,body],i)=><section key={title}><span>{String(i+1).padStart(2,'0')}</span><h2>{title}</h2><p>{body}</p></section>)}</div><FAQ items={faqs.slice(0,3)}/></main><Footer/></>;}
