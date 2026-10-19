import { ContentPage } from '@/components/ContentPage';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata({
  route: '/ai-document-question-answering/',
  title: 'AI document question answering | Citely',
  description: 'Ask questions about uploaded documents and inspect the source passages behind the answer with Citely.',
});

export default function Page() {
  return <ContentPage route="/ai-document-question-answering/" title="AI document question answering" intro="Citely helps you ask focused questions about your files, then inspect the evidence connected to the response." sections={[
    { heading: 'What it does', body: 'Upload a supported document, wait until processing is ready, and ask a question about its contents. Citely scopes the conversation to the selected document or connected collection before retrieving passages for the response.' },
    { heading: 'Why the source matters', body: 'A generated answer is easier to evaluate when the relevant source excerpt stays close by. Citely links answer citations to the document, page and precise passage when that location can be verified.' },
    { heading: 'Useful for review work', body: 'Use it to understand reports, policies, research notes, project files and other material where you need to move from a question to the underlying text without losing context.' },
    { heading: 'Know the limits', body: 'Scanned pages, complex layouts, incomplete extraction and unsupported questions can reduce answer quality. Citely is in beta, so review the original evidence before relying on an answer.' },
  ]} faq={[
    { q: 'What is AI document question answering?', a: 'AI document question answering lets you ask a question in plain language about an uploaded file and receive an answer drawn from passages in that file. Citely retrieves relevant passages from the selected document or collection and links the answer to the source excerpts.' },
    { q: 'Can I ask questions across several documents at once?', a: 'Yes. In Citely you can connect documents in a folder conversation and ask a question across the selected material. Each citation still identifies which document it came from.' },
    { q: 'Is the answer always correct?', a: 'No. Citely is in beta, and scanned pages, complex layouts or incomplete extraction can reduce answer quality. Open the cited passage and review the original document before relying on an answer.' },
  ]} />;
}
