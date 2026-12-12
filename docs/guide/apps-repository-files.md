# GitHub repository files

In **Admin → App management**, choose **GitHub repository files** as the installation source.
Specify a public `owner/repository` and exact repository-relative file paths, one
per line (200 characters total). Set the entrypoint to the HTML file to open.
The API installation method is `github_repo_files`; the selection uses the existing
`asset_pattern` field. No database migration is required.

For PaintPort:

- Repository: `perspektive3D/paintport`
- Repository files: `index.html`
- Entrypoint: `index.html`

Save the app, then install it. Check version, update and rollback use the existing
app job controls. Downloads are pinned to one commit of the default branch; the
version includes the commit and file-selection settings. Select supporting CSS,
JavaScript and image files explicitly when needed. Paths are preserved, with the
existing strip-directory and entry-pattern settings applied during extraction.
There is no build step or automatic dependency discovery.

Metadata and downloads are bounded. Truncated repository trees, missing files,
symlinks, submodules, traversal paths and raw-file redirects are rejected. A failed
installation/update preserves the active generation. GitHub API rate limits apply.
