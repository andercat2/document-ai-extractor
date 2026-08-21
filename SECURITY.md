# Security and data handling

## Reporting a vulnerability

Do not open a public issue containing credentials, internal endpoints or sample production documents. Contact the repository owner privately and provide the smallest reproducible example possible.

## Document privacy

- Never commit source PDF files or generated extraction results.
- Use `examples/generate_demo_document.py` for public demonstrations.
- Keep credentials outside command history and repository files.
- The desktop application intentionally does not persist passwords or bearer tokens.
- Review `git status`, `git ls-files` and a secret scan before every public release.
