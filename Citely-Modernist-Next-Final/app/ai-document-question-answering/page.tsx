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
  ]} />;
}
