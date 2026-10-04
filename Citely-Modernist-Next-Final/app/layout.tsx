import type { Metadata } from "next";
import "./globals.css";
import { Shell } from "@/components/Shell";
import { asset } from "@/lib/config";
import { pageMetadata, absolute } from '@/lib/seo';
export const metadata: Metadata = {
  ...pageMetadata({route:'/'}),
  metadataBase: new URL(absolute('/')),
  applicationName: 'Citely',
  manifest: asset('/manifest.webmanifest'),
  title: {default:'Citely — AI Document Chat With Source Citations',template:'%s | Citely'},
};
const themeScript =
  "try{document.documentElement.dataset.theme=localStorage.getItem('citely-modernist-mode')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light')}catch(e){document.documentElement.dataset.theme='light'}";
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="light" suppressHydrationWarning>
      <head>
        <link rel="stylesheet" href={asset("/branding.css")} />
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Archivo:wght@400;500;600;700;800;900&family=DM+Sans:wght@400;500;600;700&display=swap"
        />
      </head>
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
