# Vendored packages

`xlsx-0.20.3.tgz` — SheetJS Community Edition 0.20.3 (Apache-2.0), used by the
spreadsheet viewer (`viewers/xlsx.ts`). SheetJS publishes current releases only
on its own CDN, not the npm registry, so the tarball is mirrored here and
installed from this path; builds never depend on cdn.sheetjs.com being up.

- Source: https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz
- sha512: `oLDq3jw7AcLqKWH2AhCpVTZl8mf6X2YReP+Neh0SJUzV/BdZYjth94tG5toiMB1PPrYtxOCfaoUCkvtuH+3AJA==`
  (also recorded as `integrity` in package-lock.json, which npm verifies on install)
