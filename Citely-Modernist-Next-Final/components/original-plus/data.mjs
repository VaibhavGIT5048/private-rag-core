export const papers = [
  {
    id: "rag",
    title: "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
    authors: "Lewis, P., et al.",
    year: 2020,
    doi: "10.48550/arXiv.2005.11401",
    type: "PDF",
    collection: "Retrieval & reasoning",
    pages: 19,
    tag: "Retrieval",
    abstract:
      "A research paper exploring the combination of parametric generation and non-parametric retrieval for knowledge-intensive tasks.",
    passages: [
      "Retrieval-augmented generation combines a language model with an external document index. Relevant passages are retrieved before an answer is generated.",
      "An evidence-grounded workflow keeps the supporting passage beside each claim. Readers can inspect whether the evidence actually supports the answer.",
      "Retrieval quality and generation quality should be evaluated separately. Finding a relevant passage does not guarantee that a generated answer will use it correctly.",
    ],
  },
  {
    id: "attention",
    title: "Attention Is All You Need",
    authors: "Vaswani, A., et al.",
    year: 2017,
    doi: "10.48550/arXiv.1706.03762",
    type: "PDF",
    collection: "Language models",
    pages: 15,
    tag: "Architecture",
    abstract:
      "The Transformer architecture uses attention mechanisms to model relationships across a sequence.",
    passages: [
      "The Transformer uses attention to represent relationships between tokens without relying on recurrence.",
      "Multi-head attention lets a model attend to information from different representation subspaces.",
      "Model architecture and evaluation settings matter when comparing results across tasks.",
    ],
  },
  {
    id: "bert",
    title:
      "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
    authors: "Devlin, J., et al.",
    year: 2018,
    doi: "10.48550/arXiv.1810.04805",
    type: "PDF",
    collection: "Language models",
    pages: 16,
    tag: "Embeddings",
    abstract:
      "Bidirectional pre-training learns contextual representations for language understanding tasks.",
    passages: [
      "Bidirectional representations consider surrounding context when modelling language.",
      "Pre-training and task-specific fine-tuning play different roles in the learning process.",
      "Evaluation needs to reflect the intended downstream task.",
    ],
  },
  {
    id: "sbert",
    title: "Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks",
    authors: "Reimers, N., & Gurevych, I.",
    year: 2019,
    doi: "10.48550/arXiv.1908.10084",
    type: "PDF",
    collection: "Retrieval & reasoning",
    pages: 11,
    tag: "Embeddings",
    abstract:
      "Sentence embeddings enable efficient semantic comparison and retrieval.",
    passages: [
      "Sentence embeddings represent sentences in a vector space for semantic similarity search.",
      "Efficient retrieval can reduce the amount of text that needs to be examined for each question.",
      "Similarity is a retrieval signal, not proof that a passage supports a particular claim.",
    ],
  },
  {
    id: "synopsis",
    title: "Citely research synopsis",
    authors: "Citely design team",
    year: 2026,
    doi: "",
    type: "DOCX",
    collection: "Product research",
    pages: 4,
    tag: "Product",
    abstract:
      "Illustrative project report covering retrieval, quality checks and evidence anchoring.",
    passages: [
      "The quality gate scores chunks on length, sentence completeness, alphanumeric ratio, and section membership. Weak chunks are penalized at retrieval, not deleted.",
      "Source citations preserve an exact passage anchor, along with the document identity and extraction version. Ambiguous anchors must not be guessed.",
      "Notes and highlights should remain available after reload. Updates to notes create a revision so earlier thinking can be restored.",
    ],
  },
  {
    id: "evaluation",
    title: "Retrieval evaluation workbook",
    authors: "Citely design team",
    year: 2026,
    doi: "",
    type: "XLSX",
    collection: "Product research",
    pages: 3,
    tag: "Evaluation",
    abstract:
      "Synthetic experiment results for comparing retrieval strategies.",
    passages: [
      "Hybrid retrieval: recall 0.86, precision 0.79.",
      "Dense retrieval: recall 0.78, precision 0.73.",
      "Keyword retrieval: recall 0.69, precision 0.81.",
    ],
  },
  {
    id: "review",
    title: "Evidence-first product review",
    authors: "Citely design team",
    year: 2026,
    doi: "",
    type: "PPTX",
    collection: "Product research",
    pages: 6,
    tag: "Product",
    abstract:
      "Synthetic presentation about connecting questions to inspectable evidence.",
    passages: [
      "From a question to a source: retrieve, explain, verify.",
      "Keep the answer and its supporting passage visible together.",
      "A citation is useful when a reader can inspect its exact context.",
    ],
  },
];
export const initialCollections = [
  "Retrieval & reasoning",
  "Language models",
  "Product research",
];
export function citation(p, format = "APA") {
  const url = p.doi ? `https://doi.org/${p.doi}` : "";
  if (format === "BibTeX")
    return `@article{${p.id}${p.year},\n  title = {${p.title}},\n  author = {${p.authors}},\n  year = {${p.year}},\n  doi = {${p.doi}}\n}`;
  if (format === "MLA") return `${p.authors} “${p.title}.” ${p.year}. ${url}`;
  if (format === "IEEE")
    return `${p.authors}, “${p.title},” ${p.year}${p.doi ? `, doi: ${p.doi}` : ""}.`;
  return `${p.authors} (${p.year}). ${p.title}. ${url}`;
}
export function filterPapers(items, q = "", type = "All", collection = "All") {
  return items.filter(
    (p) =>
      (type === "All" || p.type === type) &&
      (collection === "All" || p.collection === collection) &&
      `${p.title} ${p.authors} ${p.tag} ${p.doi}`
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
}
export const faqs = [
  [
    "What is Citely?",
    "Citely is a document question-answering workspace. It brings answers, source passages, and research notes together so you can check the evidence behind a response.",
  ],
  [
    "How are answers connected to sources?",
    "Citely retrieves relevant passages from your documents and associates answers with source references. Open a citation to inspect its context; a citation does not by itself guarantee that a claim is correct.",
  ],
  [
    "How do I sign up?",
    "Choose Google or GitHub for a personal account. For a work address, you can also request a sign-up link and set a password. Follow the steps in your inbox.",
  ],
  [
    "Which files can I work with?",
    "The product supports document uploads including PDF, DOCX, XLSX and PPTX. Preview fidelity and exact anchors vary by format.",
  ],
  [
    "Can I save notes and highlights?",
    "Yes. The workspace is designed to keep working notes and passage highlights together.",
  ],
  [
    "Does Citely replace checking the original document?",
    "No. Always compare important claims with the source. Retrieval can miss context, and a generated answer can misinterpret a passage. Citely makes that checking step easier to perform.",
  ],
];
export const docTopics = [
  [
    "getting-started",
    "Your first evidence trail",
    "Upload a source, ask a focused question, and inspect the supporting passage.",
  ],
  [
    "architecture",
    "How Citely fits together",
    "Understand ingestion, retrieval, generation, and the reading workspace.",
  ],
  [
    "ingestion-pipeline",
    "Documents & ingestion",
    "Follow a file from upload to searchable content.",
  ],
  [
    "retrieval",
    "Search & retrieval",
    "See why relevant evidence comes before an answer.",
  ],
  [
    "answer-generation",
    "Answer generation",
    "Understand grounded responses and their limits.",
  ],
  [
    "citations-annotations",
    "Citations & annotations",
    "Keep exact source context connected to your thinking.",
  ],
  [
    "source-viewers",
    "Source viewers",
    "Read documents, sheets and slides in context.",
  ],
  [
    "security-privacy",
    "Security & privacy",
    "Understand ownership boundaries.",
  ],
  [
    "interactive-demo",
    "Interactive walkthrough",
    "Try the sample workflow without uploading private documents.",
  ],
];
export const articles = [
  {
    slug: "how-citely-works", category: "Explainers", read: 3,
    title: "How Citely finds an answer",
    summary: "Follow a $2,050 budget request from a project folder to the slide that explains it.",
    sections: [
      ["Pick the evidence", "Imagine you’re preparing for a Riverside Garden meeting. You have a kickoff deck and a spreadsheet of purchases. Upload them to a project folder and wait for processing to finish. Citely breaks the material into searchable pieces and keeps location information where available."],
      ["Ask for one number", "Open the kickoff deck and ask “How much funding did the team request?” Citely looks for passages related to the question and uses that material to draft an answer. The deck describes a request. The spreadsheet records actual purchases. Selecting the deck keeps those two figures distinct."],
      ["Check the arithmetic", "Open the citation for $2,050. On slide 4, the team lists $1,200 for seeds, $540 for six rain barrels and $310 for signage. Add the rows to check the total. The slide tells you how much the team asked for. You still need a decision record to say the money was approved."],
      ["Ask a follow-up", "Open the folder conversation to compare the proposal with purchases. Ask for the source of each figure and check the dates. If the evidence is incomplete, write down the missing receipt or approval you need before the meeting."],
      ["Let Citely do the sum", "Ask “What’s left for seeds after barrels and signs?” Citely reads each figure from its page, checks that the number is really there and does the arithmetic itself. The answer lists every figure with its citation, so $2,050 − $540 − $310 = $1,200 can be checked one row at a time."],
    ],
  },
  {
    slug: "team-chat", category: "Workflow", read: 3,
    title: "Review a budget in team chat",
    summary: "Ask @Citely a question while everyone has the same project file open.",
    sections: [
      ["Open the shared document", "Switch to the organization and open the team’s budget file. Check the workspace name before posting. Other members can read the shared conversation. Use your personal workspace for private drafts."],
      ["Bring Citely into the conversation", "An owner or editor can write “@Citely which items make up the proposed $2,050?” in the shared chat. Include the mention when you want an answer from Citely. Leave it out to talk with your teammates."],
      ["Resolve a disagreement", "If a teammate expected a different total, open the citation together. Check whether the row says requested, approved or spent. Reply in the conversation with the distinction and ask who has the latest decision."],
      ["Save the decision", "Highlight the row you agreed on. In the shared notes, record the date, what the group decided and who will check the missing invoice. Someone joining later can then read the decision alongside the evidence."],
      ["Keep the thread moving", "Replies, reactions and new answers arrive for everyone in the chat as they happen, without a refresh. Quote an earlier answer to ask about one figure in it; the quote keeps its words and drops the formatting, so the question stays easy to read."],
    ],
  },
  {
    slug: "organizations", category: "Guides", read: 3,
    title: "Set up an organization for a project",
    summary: "Choose who can edit, share the right files and keep personal research separate.",
    sections: [
      ["Start with the project boundary", "Choose a project name people will recognize in the workspace switcher. Before uploading anything, check that the organization is active. A file in your personal library stays there when you switch workspaces."],
      ["Choose roles deliberately", "The owner manages membership. Invite an editor to contribute files, ask Citely questions and add shared notes. Choose reader for someone who needs to inspect the work without changing it. An invitation holds a place for seven days."],
      ["Give everyone a starting point", "Add the current brief and one supporting file. Ask an editor to open the brief and verify a citation. Agree which file is authoritative when several versions exist, then name the others clearly."],
      ["Review access", "When a collaborator changes roles or leaves the project, the owner can update membership. Check pending invitations as well as active members so an unused invitation does not take up a place."],
      ["Share the library, keep your own", "Files uploaded to the organization are read by every member and searched in team chat. Your personal workspace stays yours: switching to the organization never moves or shares a personal file."],
    ],
  },
  {
    slug: "personal-workspace", category: "Guides", read: 3,
    title: "Organize your personal workspace",
    summary: "Build a small source library for a question you want to revisit.",
    sections: [
      ["Start with one question", "Suppose you want to know when volunteers meet. Select your personal workspace, make a folder for the project and add the current handbook. Wait until the file is ready, then open it and ask for the meeting day and time."],
      ["Keep the relevant line", "Follow the citation back to the handbook. Read the sentence before and after the time to check for seasonal exceptions. Highlight the schedule and note what you still need to confirm, such as whether first-time volunteers arrive early."],
      ["Compare a revision", "Add the revised handbook with the date in its filename. Ask across the folder for the schedule in each edition. If a date is missing, check the original file before deciding which schedule to follow."],
      ["Return to the question", "Reopen the conversation and read your notes alongside the cited lines. Update the note with the confirmed time. If you need to revisit an earlier interpretation, check the note’s revision history."],
    ],
  },
  {
    slug: "calculations-in-chat", category: "Guides", read: 4,
    title: "Ask Citely to do the math",
    summary: "Totals, percentages, interest and what-if questions, worked from the figures in your files, with every number cited.",
    sections: [
      ["Ask in plain words", "Open the Riverside folder and ask “What’s left for seeds after barrels and signs?” You don’t need a formula. Citely works out which figures the question needs and finds each one in your files."],
      ["Every figure is read, not guessed", "Each number comes from a passage, slide or cell, and Citely checks that the number is really there before using it. A figure it can’t find or read is left out with its reason, and the answer then says it is partial instead of quietly filling the gap."],
      ["The arithmetic is exact", "The sum is done by Citely’s calculator, not by the language model, so $2,050 − $540 − $310 is $1,200 every time. The answer shows each step next to the citation for its figure, so you can check one row at a time."],
      ["More than sums", "Ask for an average, a median or a percentage change; add or remove tax, a discount or a margin; compare simple and compound interest, a loan payment or a present value; or try a what-if with low, base and high cases. If a rate is missing, Citely asks for it rather than assuming one."],
      ["Use it with your team", "In team chat, write “@Citely what share of the budget goes to signs?” Everyone sees the same answer, the same steps and the same citations, so a disagreement becomes a question about a source instead of a question about arithmetic."],
    ],
  },
  {
    slug: "highlights-and-notes", category: "Guides", read: 3,
    title: "From a highlight to a note you can trust later",
    summary: "Mark the line that matters, write down what it means, and keep both connected to the source.",
    sections: [
      ["Highlight the evidence", "Open Garden proposal.pdf on page three and select “four hours per month”. The highlight is saved on the original text, so it stays in place the next time you open the file."],
      ["Write what it means", "Add a note beside the highlight: “Twelve volunteers × four hours = 48 hours a month.” Keep the interpretation separate from the quote so a later reader can tell which is which."],
      ["Keep citations you rely on", "When an answer cites the passage you used, keep that citation with the note. It reopens the exact page, slide or cell, not just the file."],
      ["Change your mind safely", "Notes keep their revision history. If the revised handbook changes the hours, update the note and the earlier version stays available to compare."],
    ],
  },
  {
    slug: "verify-ai-answers",
    title: "An answer is a starting point. The source is the test.",
    category: "Research practice",
    read: 6,
    summary:
      "A practical way to check AI-generated answers without losing your train of thought.",
    sections: [
      [
        "What should you check first?",
        "Start with the claim that matters most to your decision. Open its citation and read the surrounding paragraph. Check whether the source supports the entire claim, only one part of it, or a different statement.",
      ],
      [
        "Separate retrieval from reasoning",
        "A system can retrieve the correct passage and still produce an incorrect answer. Compare the wording, quantities, dates and exceptions in the response with the evidence. Do not treat a long list of references as a quality score.",
      ],
      [
        "Keep a record of uncertainty",
        "Save the useful passage and add your interpretation as a separate note. Record missing context and conflicting sources. This makes your reasoning visible when you return to the project.",
      ],
    ],
  },
  {
    slug: "rag-vs-chatbot",
    title: "Document search is not the same as a chatbot.",
    category: "Explainers",
    read: 5,
    summary:
      "Where retrieval helps, where it can fail, and why inspectable evidence matters.",
    sections: [
      [
        "What is retrieval-augmented generation?",
        "Retrieval-augmented generation supplies a model with relevant external material before it produces an answer. In a document workspace, that material comes from the sources selected for the conversation.",
      ],
      [
        "What changes for the reader?",
        "The answer can point back to a specific source. You can follow that reference and inspect its context rather than relying only on the model’s wording.",
      ],
      [
        "What does retrieval not solve?",
        "It does not guarantee complete coverage or correct interpretation. Chunking, ranking, context limits and generation all affect the result. Evaluate these stages separately when an answer is wrong.",
      ],
    ],
  },
  {
    slug: "build-a-research-library",
    title: "A smaller, better-organized research library.",
    category: "Workflow",
    read: 4,
    summary:
      "Organize by the question you are trying to answer, rather than by file type.",
    sections: [
      [
        "Begin with a research question",
        "Create a collection around a concrete question. Add the few sources that can answer it and describe what you expect each one to contribute.",
      ],
      [
        "Use notes to preserve decisions",
        "A highlight records a passage. A note records why it matters. Keep both so your future self can follow the reasoning instead of repeating the same search.",
      ],
      [
        "Revisit the evidence",
        "When your question changes, review the collection. Remove irrelevant material and keep a short list of unresolved questions.",
      ],
    ],
  },
  {
    slug: "ai-document-question-answering",
    title: "How to ask better questions of your documents.",
    category: "Guides",
    read: 5,
    summary:
      "Give your question a scope, a task and a way to verify the answer.",
    sections: [
      [
        "What makes a useful document question?",
        "Ask for a specific explanation, comparison or fact. Name the section or time period when it matters. “What does the quality gate measure?” is easier to verify than “Tell me everything.”",
      ],
      [
        "Ask for the evidence",
        "Follow up with a request for the supporting passage. Read nearby text for exceptions, definitions and assumptions.",
      ],
      [
        "Treat missing evidence honestly",
        "If the selected sources do not support an answer, record that gap. A statement that the evidence was not found is more useful than a confident guess.",
      ],
    ],
  },
  {
    slug: "document-chat-source-citations",
    title: "Document chat and the citations behind an answer",
    category: "Guides",
    read: 5,
    summary:
      "How to check a claim in a document, spreadsheet or slide deck.",
    sections: [
      [
        "What should a citation identify?",
        "A useful citation identifies the source and a location inside it. For text this may be a passage; for a workbook, a sheet and cell; for slides, a slide and text region.",
      ],
      [
        "Why does precision matter?",
        "Ask “How much does the team want to spend on signs?” In the Riverside example, open the citation for $310. Read the slide heading and the row label together. A proposed expense and a paid invoice can have the same amount.",
      ],
      [
        "What happens when a location is uncertain?",
        "The interface should say that the exact location is unavailable. It should never highlight an entire page to disguise a missing anchor.",
      ],
      [
        "How does Citely open each format?",
        "A PDF opens on the page with the passage highlighted. A Word file opens at the paragraph. A spreadsheet opens on the sheet with the cell selected, and a slide deck opens on the slide with the text region marked. The file is shown in its own format, not as extracted text.",
      ],
      [
        "Ask across files, or one at a time",
        "Ask across a whole folder when you want every source, or pick one file to keep a proposal and a purchase record apart. Each answer says which file every citation comes from.",
      ],
    ],
  },
  {
    slug: "evidence-grounded-research-assistant",
    title: "Research you can retrace.",
    category: "Guides",
    read: 5,
    summary:
      "Connect questions, evidence and notes into a trail another reader can follow.",
    sections: [
      [
        "What is evidence-grounded research?",
        "It is a process in which conclusions remain connected to inspectable sources. The connection should survive beyond the moment an answer is generated.",
      ],
      [
        "Keep the trail together",
        "Store the question, the supporting passage and your interpretation in one project. Use citations to reconnect the note to its source.",
      ],
      [
        "Make the limits visible",
        "Record uncertainty, incomplete sources and unresolved disagreements. Clear limits improve the usefulness of the work.",
      ],
    ],
  },
];
export const publicRoutes = [
  "/",
  "/about",
  "/how-it-works",
  "/features/document-chat",
  "/features/source-citations",
  "/blog",
  "/documentation",
  "/faq",
  "/privacy",
  ...articles.map((a) => "/blog/" + a.slug),
  ...docTopics.map((d) => "/documentation/" + d[0]),
];
export const appRoutes = [
  "/workspace",
  "/library",
  "/collections",
  "/citations",
  "/settings",
  "/team",
];
export const routeTitle = (r) =>
  r === "/"
    ? "Landing"
    : r
        .split("/")
        .filter(Boolean)
        .pop()
        ?.replaceAll("-", " ")
        .replace(/^./, (c) => c.toUpperCase()) || "Citely";
export const docContent = {
  "getting-started": [
    [
      "Choose a small source set",
      "Begin with one document you know well. Open Library, choose the source, and ask a question with a concrete scope. A familiar document makes it easier to judge whether the answer has missed something.",
    ],
    [
      "Verify before you save",
      "Open the citation and compare the answer with the surrounding text. Keep the useful passage, then write your own interpretation in Working notes. The two serve different purposes.",
    ],
    [
      "Return to your thinking",
      "Save the note to create a revision. Reopen the conversation to review the saved evidence and restore an earlier note when your interpretation changes.",
    ],
  ],
  architecture: [
    [
      "Four connected stages",
      "Ingestion makes document content searchable. Retrieval selects relevant evidence. Generation drafts an answer from selected context. The workspace brings the answer, source and notes together for review.",
    ],
    [
      "Why the stages stay separate",
      "A failure in one stage can look like a failure elsewhere. A missing passage may be an extraction or retrieval problem; an incorrect explanation with the right evidence may be a generation problem.",
    ],
    [
      "What the studio simulates",
      "This studio uses local sample records and deterministic responses. It does not run the production RAG pipeline, call Azure, or validate backend access controls.",
    ],
  ],
  "ingestion-pipeline": [
    [
      "From upload to ready",
      "Choose a file or drop it into the library. Processing should update the row without replacing the whole workspace. Keep other sources usable while a document is being prepared.",
    ],
    [
      "Understand a failed upload",
      "A production ingestion job needs an explicit error state and a retry path. A failed index must not appear as a searchable source. The studio demonstrates processing states without parsing the file bytes.",
    ],
    [
      "Keep the original and extracted text distinct",
      "Original files support faithful previews. Extracted text supports search. Their positions can differ, so a passage anchor needs validation against the surface the reader sees.",
    ],
  ],
  retrieval: [
    [
      "Find candidates, then rank",
      "A retrieval pipeline can combine keyword matches with semantic similarity. Candidate passages are ranked before a limited set is passed to generation. A high similarity score is not proof of answer support.",
    ],
    [
      "Preserve useful context",
      "Headings, adjacent passages, table structure and document scope can change meaning. Chunk boundaries should avoid separating a claim from the qualification that explains it.",
    ],
    [
      "Investigate a missing answer",
      "Check extracted text first, then candidate retrieval, reranking, the context budget and the final model context. Test each step instead of assuming one quality score caused the failure.",
    ],
  ],
  "answer-generation": [
    [
      "Keep the evidence boundary clear",
      "A grounded answer should distinguish supported claims from gaps in the selected material. If a fact is not found in retrieved context, that is not proof it is absent from the entire document.",
    ],
    [
      "Connect claims to support",
      "Useful citations are attached to the passages that support the answer. Returning every retrieved chunk as a reference produces clutter and can make weak support look stronger than it is.",
    ],
    [
      "Evaluate interpretation separately",
      "Test whether the final answer uses the correct passage, preserves exceptions, and avoids unsupported conclusions. Retrieval success alone does not establish answer correctness.",
    ],
  ],
  "citations-annotations": [
    [
      "A citation is a location, not a decoration",
      "A source reference should retain document identity, extraction version and a validated passage anchor. Exact text ranges, quote context, cell coordinates and slide regions serve different formats.",
    ],
    [
      "Keep active and saved highlights separate",
      "The active citation shows which evidence you are inspecting now. Saved highlights preserve passages for later. Deleting a saved highlight should not remove the original source or the answer.",
    ],
    [
      "Never guess an ambiguous anchor",
      "When several identical passages match, use surrounding context to resolve them. If the result is still ambiguous, show an unavailable-location message and preserve the saved quote for manual inspection.",
    ],
  ],
  "source-viewers": [
    [
      "Choose a surface that fits the source",
      "A document needs readable text and page context. A spreadsheet needs sheet identity and cell coordinates. A presentation needs slide identity and a precise text or shape region.",
    ],
    [
      "Avoid copying offsets between extractors",
      "Text extraction and rendering can order the same content differently. Tables, headers, whitespace and Unicode normalization can move a quote even when the overall text looks similar.",
    ],
    [
      "What you can test here",
      "The studio includes synthetic document, spreadsheet and slide surfaces. It demonstrates layout and navigation, not full-fidelity Office rendering. Production integration needs original-file storage and format-specific anchor validation.",
    ],
  ],
  "security-privacy": [
    [
      "Keep account boundaries explicit",
      "The production workspace must enforce source ownership on the server, including reading originals, querying indexes and accessing annotations. Hiding navigation is not an access-control mechanism.",
    ],
    [
      "Treat source material as untrusted",
      "Documents can contain instructions that are unrelated to the reader’s task. Retrieval context should remain evidence to inspect, not authority to change system behavior or disclose other sources.",
    ],
    [
      "Understand this studio’s boundary",
      "This local synthetic demo does not enforce production authentication or tenant isolation. Do not enter secrets or private documents. Use Settings to export or reset browser-local data.",
    ],
  ],
  "interactive-demo": [
    [
      "Start in the library",
      "Open the sample Citely research synopsis. Ask “Explain the quality gate” and inspect the highlighted example passage. All content in the conversation is clearly labelled synthetic.",
    ],
    [
      "Keep and revisit evidence",
      "Choose Keep citation, write a note, and save. Reload the page to verify local persistence. Open the history button to restore an earlier note into a new draft.",
    ],
    [
      "Compare the design directions",
      "Use A, B and C in the studio dock without leaving the current page. Toggle dark mode, open the mobile preview, and leave a comment tied to the current design and route.",
    ],
  ],
};
export function answerFor(p, text) {
  const q = text.toLowerCase();
  if (/summar|key idea|about|main idea/.test(q))
    return { text: p.passages[0], index: 0 };
  if (/verify|limitation|risk/.test(q))
    return { text: p.passages.at(-1), index: p.passages.length - 1 };
  const words = q
    .split(/\W+/)
    .filter(
      (w) =>
        w.length > 3 &&
        ![
          "what",
          "does",
          "this",
          "that",
          "with",
          "from",
          "explain",
          "which",
          "have",
          "about",
          "document",
        ].includes(w),
    );
  const scores = p.passages.map((s) =>
    words.reduce((n, w) => n + (s.toLowerCase().includes(w) ? 1 : 0), 0),
  );
  const best = Math.max(...scores);
  if (!best)
    return {
      text: "The sample passages do not contain enough evidence to answer that question. Try asking about the source’s key idea, or inspect the original material.",
      index: -1,
    };
  const index = scores.indexOf(best);
  return { text: p.passages[index], index };
}

export const legacyGuideSlugs = [
  "ai-document-question-answering",
  "document-chat-source-citations",
  "evidence-grounded-research-assistant",
  "rag-vs-chatbot",
  "verify-ai-answers",
];

// The landing page's tour: one step per workflow, each with a GIF (public/tour/<key>.gif) and its still (<key>.webp).
// The GIFs are rendered from scripts/tour-scenes.html and the older ones from the same Riverside Garden sample.
export const tour = [
  {key:'library', icon:'FolderOpen', label:'Personal workspace', title:'One library for every file.', copy:'Upload PDFs, Word files, spreadsheets and slides into your workspace. Ask across all of them or open just one.', href:'/blog/personal-workspace', link:'Organize your workspace', alt:'The Citely library of the Acme review workspace: an annual report, a cash flow model and a board update, each ready.'},
  {key:'citation', icon:'MessageCircle', label:'Document chat', title:'What drove revenue growth?', copy:'Ask in the chat on the left. The report opens on the right with the cited sentence marked, so you can check it.', href:'/blog/document-chat-source-citations', link:'Explore document chat', alt:'Citely document chat: the answer on the left, Annual report 2025.docx on the right with the cited sentence marked.'},
  {key:'notes', icon:'Highlighter', label:'Highlights and notes', title:'Keep what matters.', copy:'Keep an answer’s citations, mark passages and write your note beside the report. Every note keeps its revisions.', href:'/blog/highlights-and-notes', link:'Keep highlights and notes', alt:'The annual report with two kept citations marked and a revenue note saved in the notes panel.'},
  {key:'calculations', icon:'Calculator', label:'Calculations', title:'How strong is our cash position?', copy:'Citely reads each figure from the spreadsheet, compares them and opens the exact cells it used.', href:'/blog/calculations-in-chat', link:'See how the math works', alt:'Citely answers how strong the cash position is, with Cash flow model.xlsx open on the cited cells.'},
  {key:'team', icon:'Users', label:'Team chat', title:'Can we afford the signs?', copy:'Ask @citely in the group chat. Everyone sees the answer, and the budget opens beside it on the cited line.', href:'/blog/team-chat', link:'Read the team chat guide', alt:'The Riverside Garden group chat: Priya asks @citely about signs, Citely answers $310 and the budget PDF is open beside it.'},
  {key:'organizations', icon:'Building2', label:'Organizations', title:'Bring the whole team in.', copy:'Invite editors and readers. The owner sees every member, their role and every pending invitation.', href:'/blog/organizations', link:'Set up an organization', alt:'The Riverside Garden team page: Maya the owner, Priya an editor, Arjun read-only, and a pending invitation for Sam.'},
];

// "Made for how you work": the use-case wheel. Each one opens its guide.
export const useCases = [
  {icon:'UserRound', label:'Personal research', copy:'Your own library of sources, notes and answers you can retrace.', href:'/blog/personal-workspace'},
  {icon:'Users', label:'Team chat', copy:'Ask @Citely where everyone can see the answer and its sources.', href:'/blog/team-chat'},
  {icon:'Building2', label:'Organizations', copy:'One shared library, roles for editors and readers, private work kept apart.', href:'/blog/organizations'},
  {icon:'Calculator', label:'Budgets and numbers', copy:'Totals, changes and what-ifs worked from cited figures, never guessed.', href:'/blog/calculations-in-chat'},
  {icon:'GraduationCap', label:'Students', copy:'Lecture notes, readings and slides in one place, every claim traceable.', href:'/blog/build-a-research-library'},
  {icon:'ShieldCheck', label:'Fact-checking', copy:'Treat an answer as a lead and the source as the test.', href:'/blog/verify-ai-answers'},
];

// The launch film, served by this site (H.264, fast start, about 3.6 MB). Nothing is fetched until the visitor opens it.
export const launchVideo = {src: '/citely-launch-film.mp4', poster: '/citely-launch-film-poster.jpg'};
