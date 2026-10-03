import Landing from "@/components/Landing";
import { StructuredData } from '@/components/StructuredData';
import { FAQ_CONTENT } from '@/lib/faq';
import { pageMetadata, absolute, PRODUCT_DEFINITION, faqSchema } from '@/lib/seo';
export const metadata = pageMetadata({route:'/'});
export default function Page() {
  const org = {'@type':'Organization','@id':absolute('/')+'#organization',name:'Citely',url:absolute('/'),logo:absolute('/branding/app-icon-512.png'),description:PRODUCT_DEFINITION};
  return <><StructuredData data={{'@context':'https://schema.org','@graph':[org,
    {'@type':'WebSite',name:'Citely',url:absolute('/'),publisher:{'@id':org['@id']}},
    {'@type':'WebApplication',name:'Citely',url:absolute('/'),applicationCategory:'BusinessApplication',operatingSystem:'Web',description:PRODUCT_DEFINITION}]}} />
    <StructuredData data={faqSchema(FAQ_CONTENT)} /><Landing /></>;
}
