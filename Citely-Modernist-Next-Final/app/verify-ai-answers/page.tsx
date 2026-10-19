import { ContentPage } from '@/components/ContentPage';
import { pageMetadata } from '@/lib/seo';

export const metadata = pageMetadata({
  route: '/verify-ai-answers/',
  title: 'How to verify AI answers against source documents | Citely',
  description: 'A practical workflow for checking an AI-generated answer against the original document and cited passage.',
});

export default function Page() {
  return <ContentPage route="/verify-ai-answers/" title="How to verify AI answers against source documents" intro="The safest AI answer is one you can inspect. Use the source, citation and surrounding context to check what a response actually supports." sections={[
    { heading: '1. Confirm the document scope', body: 'Check that the question was asked against the intended document or collection and that processing finished successfully. A selected upload is not necessarily a searchable document.' },
    { heading: '2. Read the cited passage', body: 'Open each citation in the original file. Compare the quoted words and their surrounding context with the claim made in the answer.' },
    { heading: '3. Check the strength of the conclusion', body: 'A passage may mention a fact without supporting a broader conclusion. Look for qualifiers, dates, exceptions and whether another source is needed.' },
    { heading: '4. Record what you verified', body: 'Keep the citation or create a manual highlight, then add a note explaining the conclusion you can support. For consequential work, retain the original document and perform independent review.' },
  ]} faq={[
    { q: 'How can I verify an AI answer against a PDF?', a: 'Open the cited passage in the original PDF, read the surrounding context, and check that the passage supports the specific claim, including its dates, qualifiers and exceptions. Citely opens citations at the cited page and highlights the passage when its location is available.' },
    { q: 'Does a citation prove an AI answer is right?', a: 'No. A citation shows where text appears. You still need to judge whether the conclusion follows from that passage.' },
    { q: 'What should I keep after verifying an answer?', a: 'Keep the citation or a manual highlight and write a note explaining the conclusion the source supports. For consequential work, retain the original document.' },
  ]} />;
}
