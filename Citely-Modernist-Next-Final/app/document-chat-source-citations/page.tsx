import { ContentPage } from '@/components/ContentPage';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata({
  route: '/document-chat-source-citations/',
  title: 'Document chat with source citations | Citely',
  description: 'Chat with documents while keeping the cited source excerpt available for inspection.',
});

export default function Page() {
  return <ContentPage route="/document-chat-source-citations/" title="Document chat with source citations" intro="Ask about your documents without separating the answer from the text that supports it." sections={[
    { heading: 'Ask in context', body: 'Start a conversation from a ready document or a connected folder. Specific questions give retrieval a clearer subject and make the resulting passages easier to compare.' },
    { heading: 'Follow each citation', body: 'Select a citation to open the source document and navigate to its page. When a precise range is available, Citely highlights that passage instead of pretending that an entire page is the evidence.' },
    { heading: 'Keep checked evidence', body: 'Save useful citations, add manual highlights and write revisioned notes while you review. The source remains available beside the conversation so your working context does not depend on memory.' },
    { heading: 'A citation is not a guarantee', body: 'A located quotation confirms where text appears, but it does not prove that every conclusion follows from the passage. Read the cited text and its surrounding context.' },
  ]} faq={[
    { q: 'Which document chat tools show the source behind an answer?', a: 'Citely is a document chat workspace built around source citations. Selecting a citation opens the original document at the cited page and highlights the passage when a precise location can be verified.' },
    { q: 'What happens when an exact passage cannot be located?', a: 'Citely shows that a precise location is unavailable instead of highlighting a whole page as if it were the evidence.' },
    { q: 'Can I save the citations I have checked?', a: 'Yes. You can save citations, add manual highlights and keep revisioned working notes beside the conversation.' },
  ]} />;
}
