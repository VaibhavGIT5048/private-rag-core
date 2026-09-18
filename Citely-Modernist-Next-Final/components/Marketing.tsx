"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { asset, siteConfig } from "@/lib/config";
export const MARKETING_EXAMPLES = [
  {
    label: "Revenue growth",
    question: "What drove revenue growth this year?",
    answer: (
      <>
        Revenue grew <strong>24%</strong>, led by expansion within enterprise
        accounts. Enterprise customers contributed <strong>62%</strong> of total
        revenue.
      </>
    ),
    file: "Annual report 2025",
    title: (
      <>
        A year of
        <br />
        meaningful growth.
      </>
    ),
    section: "04 / FINANCIAL PERFORMANCE",
    passage:
      "Revenue increased by 24%, driven primarily by expansion within enterprise accounts. Enterprise customers represented 62% of total revenue.",
    context:
      "Net revenue retention reached 118%, reflecting deeper adoption and sustained customer engagement.",
  },
  {
    label: "Cash position",
    question: "How strong is our cash position?",
    answer: (
      <>
        Operating cash flow reached <strong>$8.4 million</strong>, up from $6.1
        million. The closing cash balance of <strong>$14.2 million</strong>{" "}
        provides room for planned investments.
      </>
    ),
    file: "Cash flow statement",
    title: (
      <>
        Room for
        <br />
        the next chapter.
      </>
    ),
    section: "04 / CASH FLOW STATEMENT",
    passage:
      "Operating cash flow was $8.4 million, compared with $6.1 million in the previous year. The closing cash balance was $14.2 million.",
    context:
      "Improved collections supported the increase. Investing activities used $2.1 million, principally for infrastructure and product development.",
  },
  {
    label: "Key risks",
    question: "What are the risks to watch?",
    answer: (
      <>
        The outlook identifies{" "}
        <strong>slower enterprise purchase cycles</strong> and{" "}
        <strong>rising infrastructure costs</strong> as the main planning risks
        for Q4.
      </>
    ),
    file: "Q4 financial outlook",
    title: (
      <>
        A clear view
        <br />
        of what’s ahead.
      </>
    ),
    section: "04 / FINANCIAL OUTLOOK",
    passage:
      "The principal planning risks are slower enterprise purchase cycles and increased infrastructure costs.",
    context:
      "Investment will prioritize customer retention, platform reliability, and carefully sequenced product expansion.",
  },
];
export const WORKFLOW_STAGES = [
  {
    name: "Collect the context.",
    description:
      "Bring your document into Citely. Start with the source you want to understand.",
    label: "ONE DOCUMENT. A CLEARER PICTURE.",
    title: (
      <>
        The connection is
        <br />
        the interesting part.
      </>
    ),
    items: [
      "Upload your document",
      "Wait for indexing",
      "Start a conversation",
    ],
    end: "↳ Ready for your question",
  },
  {
    name: "Follow the source.",
    description:
      "Read the answer and inspect its cited excerpts. Keep the evidence close to the question.",
    label: "EVERY ANSWER HAS A TRAIL.",
    title: (
      <>
        A claim.
        <br />
        And where it came from.
      </>
    ),
    items: [
      "Read the answer",
      "Select an inline citation",
      "Inspect the source excerpt",
    ],
    end: "↳ Evidence in view",
  },
  {
    name: "Keep the thinking.",
    description:
      "Return to your documents and saved conversations when the next question comes along.",
    label: "MAKE THE INSIGHT YOURS.",
    title: (
      <>
        Good thinking
        <br />
        deserves a place to stay.
      </>
    ),
    items: ["Return to Home", "Find your document", "Resume its conversation"],
    end: "↳ Ready for the next question",
  },
];
export const FAQ_CONTENT = [
  {
    q: "What can I do with Citely?",
    a: "Upload a document, ask questions, and inspect source excerpts alongside the answers.",
  },
  {
    q: "Where do I start?",
    a: "Sign in, open Home, and choose Ingest a document.",
  },
  {
    q: "How do citations work?",
    a: "Select a citation in an answer to inspect its source excerpt and page reference.",
  },
];
export function Film() {
  const video = useRef<HTMLVideoElement>(null);
  const [muted, setMuted] = useState(false);
  const sync = () => {
    const v = video.current;
    if (v) setMuted(v.muted || v.volume === 0);
  };
  return (
    <section className="film-section" id="film" aria-labelledby="film-title">
      <div className="film-heading reveal">
        <div>
          <span className="tiny-label">CITELY, IN 45 SECONDS</span>
          <h2 id="film-title">See the thinking come together.</h2>
        </div>
        <p id="film-description">
          From a folder of files to an answer you can trace.
          <br />
          Voiceover, music, and on-screen captions.
        </p>
      </div>
      <div className="film-player reveal">
        <video
          ref={video}
          controls
          playsInline
          preload="metadata"
          poster={asset("/citely-demo-poster.jpg")}
          aria-label="Citely product demo with voiceover and captions"
          aria-describedby="film-description"
          onVolumeChange={sync}
        >
          <source src={asset("/citely-product-demo.mp4")} type="video/mp4" />
          <track
            kind="captions"
            src={asset("/citely-captions.vtt")}
            srcLang="en"
            label="English"
          />
          Your browser does not support embedded video.
        </video>
      </div>
      <div className="film-foot">
        <span>45 SEC / PRODUCT PREVIEW</span>
        <button
          className="film-audio"
          aria-pressed={muted}
          aria-label={muted ? "Unmute demo video" : "Mute demo video"}
          onClick={() => {
            const v = video.current;
            if (!v) return;
            if (v.muted || v.volume === 0) {
              v.muted = false;
              if (v.volume === 0) v.volume = 1;
            } else v.muted = true;
            sync();
          }}
        >
          {muted ? "Unmute" : "Mute"}
        </button>
        <a href={asset("/citely-product-demo.mp4")} download>
          Download the film ↓
        </a>
        <a href={asset("/studio.html")}>Try the workspace yourself ↗</a>
      </div>
      <details className="film-transcript">
        <summary>
          Read the video transcript <span>+</span>
        </summary>
        <div>
          <p>
            Too many files. Too much searching. Your next answer is already in
            your documents. Meet Citely. Grounded answers, cited.
          </p>
          <p>
            Bring related documents into one folder. Start one conversation
            across the collection. Ask a question in plain language. Get a clear
            answer with sources attached. Follow the citation back to the
            original passage.
          </p>
          <p>
            Keep the highlights. Capture your thinking. Save it all for the next
            good question. Less searching. More knowing. Citely. Grounded
            answers, cited.
          </p>
        </div>
      </details>
    </section>
  );
}
export function ProductDemo() {
  const [index, setIndex] = useState(0),
    [pause, setPause] = useState(false),
    [pulse, setPulse] = useState(0);
  const card = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(
      (e) => setVisible(e[0].isIntersecting),
      { threshold: 0.15 },
    );
    if (card.current) observer.observe(card.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (
      pause ||
      !visible ||
      matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      return;
    const t = setInterval(() => {
      if (!document.hidden)
        setIndex((i) => (i + 1) % MARKETING_EXAMPLES.length);
    }, 8000);
    return () => clearInterval(t);
  }, [pause, visible]);
  const e = MARKETING_EXAMPLES[index];
  return (
    <div
      ref={card}
      className="live-demo reveal"
      onMouseEnter={() => setPause(true)}
      onMouseLeave={() => setPause(false)}
      onFocus={() => setPause(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setPause(false);
      }}
    >
      <div className="demo-chrome">
        <span className="mini-brand">
          Citely<span> / Finance report</span>
        </span>
        <div className="demo-status">
          <i />
          Interactive product preview
        </div>
        <a href={asset("/studio.html")}>Open workspace ↗</a>
      </div>
      <div className="demo-body">
        <div className="demo-chat">
          <div className="demo-chat-heading">
            <span className="tiny-label">YOUR QUESTION</span>
            <span>3 connected sources</span>
          </div>
          <div className="demo-question">{e.question}</div>
          <div className="demo-answer changing" key={index}>
            <span className="answer-author">
              <span className="mini-icon">≡</span> Citely
            </span>
            <p>{e.answer}</p>
            <button
              className="citation-chip"
              onClick={() => {
                setPulse((p) => p + 1);
                document
                  .getElementById("sample-paper")
                  ?.scrollIntoView({
                    block: "nearest",
                    behavior: matchMedia("(prefers-reduced-motion: reduce)")
                      .matches
                      ? "auto"
                      : "smooth",
                  });
              }}
            >
              <b>1</b>
              <span>{e.file} · page 4</span>
              <span>↗</span>
            </button>
          </div>
          <div
            className="demo-prompts"
            role="group"
            aria-label="Example questions"
          >
            {MARKETING_EXAMPLES.map((x, i) => (
              <button
                key={x.label}
                className={i === index ? "active" : ""}
                aria-pressed={i === index}
                onClick={() => setIndex(i)}
              >
                {x.label}
              </button>
            ))}
          </div>
          <div className="demo-composer">
            <span>Ask a question. See where it leads.</span>
            <a href={asset("/studio.html")} aria-label="Try asking a question">
              ↑
            </a>
          </div>
        </div>
        <div className="demo-document">
          <div className="document-toolbar">
            <span>{e.file}.pdf</span>
            <span>
              100% <b>− &nbsp; +</b>
            </span>
          </div>
          <article
            id="sample-paper"
            key={index + "-" + pulse}
            className={"sample-paper " + (pulse ? "pulse" : "")}
          >
            <div className="paper-top">
              <strong>ACME</strong>
              <span>ILLUSTRATIVE REPORT / 2025</span>
            </div>
            <span className="tiny-label">{e.section}</span>
            <h2>{e.title}</h2>
            <div className="paper-rule" />
            <p>
              Good decisions start with a clear view of the business. These
              figures are illustrative sample data for the Citely demo.
            </p>
            <p className="evidence-passage">
              {e.passage}
              <sup>1</sup>
            </p>
            <p>{e.context}</p>
            <div className="paper-bottom">
              <span>SOURCE, NOT GUESSWORK.</span>
              <span>04</span>
            </div>
          </article>
          <div className="source-footnote">
            <span className="source-dot" />
            Click a citation. Go straight to the evidence.
          </div>
        </div>
      </div>
      <div className="demo-footer">
        <span>Sample answers and documents</span>
        <span>
          YOUR QUESTION <b>→</b> A GROUNDED ANSWER <b>→</b> THE ORIGINAL SOURCE
        </span>
      </div>
    </div>
  );
}
export function Workflow() {
  const [activeStage, setActiveStage] = useState(0);
  const s = WORKFLOW_STAGES[activeStage];
  return (
    <section className="workflow-section" id="workflow">
      <div className="section-label reveal">
        <span>02 / A BETTER WAY THROUGH</span>
        <span>YOUR THINKING, CONNECTED.</span>
      </div>
      <div className="workflow-grid">
        <div className="workflow-intro reveal">
          <h2>
            From a pile of files
            <br />
            to a point of view.
          </h2>
          <p>
            Bring the context. Follow the connections.
            <br />
            Make something worth keeping.
          </p>
          <a className="text-link" href={asset("/studio.html")}>
            Take it for a spin <span>↗</span>
          </a>
        </div>
        <div
          className="workflow-stages"
          role="tablist"
          aria-label="Workflow stages"
        >
          {WORKFLOW_STAGES.map((x, i) => (
            <button
              key={x.name}
              id={"stage-" + i}
              role="tab"
              aria-selected={i === activeStage}
              aria-controls="workflow-panel"
              aria-expanded={i === activeStage}
              className={"stage " + (i === activeStage ? "active" : "")}
              onClick={() => setActiveStage(i)}
              onKeyDown={(e) => {
                if (
                  e.key === "ArrowDown" ||
                  e.key === "ArrowRight" ||
                  e.key === "ArrowUp" ||
                  e.key === "ArrowLeft"
                ) {
                  e.preventDefault();
                  const n =
                    (i +
                      (e.key === "ArrowUp" || e.key === "ArrowLeft" ? 2 : 1)) %
                    3;
                  setActiveStage(n);
                  document.getElementById("stage-" + n)?.focus();
                }
              }}
            >
              <span className="stage-number">0{i + 1}</span>
              <span>
                <strong>{x.name}</strong>
                <span className="stage-description">{x.description}</span>
              </span>
              <b>↗</b>
            </button>
          ))}
        </div>
      </div>
      <div
        className="workflow-display reveal"
        id="workflow-panel"
        role="tabpanel"
        aria-labelledby={"stage-" + activeStage}
        aria-live="polite"
      >
        <span className="display-index">0{activeStage + 1}</span>
        <div>
          <span className="tiny-label">{s.label}</span>
          <h3>{s.title}</h3>
        </div>
        <div className="workflow-example" key={activeStage}>
          {s.items.map((x) => (
            <span key={x}>{x}</span>
          ))}
          <strong>{s.end}</strong>
        </div>
      </div>
    </section>
  );
}
export function FAQ() {
  return (
    <section className="faq-section" id="faq">
      <div className="faq-intro reveal">
        <span className="tiny-label">03 / A FEW GOOD QUESTIONS</span>
        <h2>Glad you asked.</h2>
        <p>The essentials, before you jump in.</p>
      </div>
      <div className="faq-list reveal">
        {FAQ_CONTENT.map((x, i) => (
          <details key={x.q} open={i === 0}>
            <summary>
              {x.q}
              <span>+</span>
            </summary>
            <p>{x.a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
export function Footer() {
  return (
    <footer className="site-footer">
      <Link className="wordmark" href="/">
        Citely<sup>1</sup>
      </Link>
      <span>GROUNDED ANSWERS, CITED.</span>
      <div>
        <Link href="/privacy">Privacy</Link>
        <Link href="/signin">Log in</Link>
        {siteConfig.repositoryUrl && (
          <a href={siteConfig.repositoryUrl}>GitHub ↗</a>
        )}
      </div>
      <small>{siteConfig.licenseText}</small>
    </footer>
  );
}
