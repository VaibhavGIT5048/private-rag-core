import { fileURLToPath } from 'node:url'

const repo = 'Semantic-Question-Answering-over-Large-Documents-using-RAG-LLaMA-3-Ollama'

// Pages serves the site from /<repo>/, local dev serves it from /.
// BASE_PATH can override (e.g. '' when deploying to a custom domain).
const basePath = process.env.BASE_PATH ?? (process.env.NODE_ENV === 'production' ? `/${repo}` : '')

/** @type {import('next').NextConfig} */
export default {
  output: 'export',              // static export — no server runtime
  images: { unoptimized: true }, // required: the Image Optimization API needs a server
  basePath,
  assetPrefix: basePath ? `${basePath}/` : '',
  trailingSlash: true,           // makes Pages resolve every route as a directory index
  // Exposes the same resolved basePath to client code, so a component
  // referencing a file under public/ (e.g. the landing page's demo video)
  // can prefix it correctly — plain `<video src="/x.mp4">` strings are not
  // auto-rewritten for basePath the way next/image is.
  env: { NEXT_PUBLIC_BASE_PATH: basePath },
  // The repo root carries a stray, empty package-lock.json one level up from
  // here, which otherwise makes Next infer that directory as the workspace
  // root and breaks the `@/*` path alias during build.
  outputFileTracingRoot: fileURLToPath(new URL('.', import.meta.url)),
}
