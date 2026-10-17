import { ContentPage } from '@/components/ContentPage';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata({
  route: '/rag-vs-chatbot/',
  title: 'RAG document chat versus an ordinary chatbot | Citely',
  description: 'Understand how retrieval-augmented document chat differs from a general chatbot and why inspectable evidence matters.',
});

export default function Page() {
  return <ContentPage route="/rag-vs-chatbot/" title="RAG document chat versus an ordinary chatbot" intro="A general chatbot responds from its model and conversation context. Retrieval-augmented document chat first searches selected source material and uses the retrieved passages as evidence." sections={[
    { heading: 'What retrieval adds', body: 'Retrieval narrows the context to passages from the documents you selected. Hybrid search can combine semantic similarity with exact term matching, which helps with both concepts and specific names, numbers or phrases.' },
    { heading: 'What citations add', body: 'Citations make the evidence path inspectable. You can open the original document, navigate to the page and compare the answer with the selected passage rather than accepting a fluent response on trust.' },
    { heading: 'What it does not solve', body: 'Retrieval does not guarantee that a document is complete, that extraction is perfect or that an interpretation is logically correct. Weak evidence should remain an insufficient-evidence result, not become a confident claim.' },
    { heading: 'How Citely approaches the workflow', body: 'Citely combines scoped document conversations, retrieval, bounded answer generation, citation validation and original-file viewers in one workspace. The product is in beta and should be reviewed accordingly.' },
  ]} />;
}
