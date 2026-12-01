# Publication privacy

This source release was prepared independently of the working installation. Its Git history starts with a new initial commit; earlier commits, branches, tags, and author metadata are not imported.

The release excludes:

- Patient workbooks, imported reports, databases, exports, backups, and staff accounts.
- Saved credentials, tokens, cookies, environment files, and machine configuration.
- Audio recordings, screenshots, browser captures, logs, and diagnostic evidence.
- Private deployment notes, meeting details, workstation addresses, and operational findings.
- Original name-bearing branding and tests dependent on private sample files.

Examples and tests use generic identity labels and deliberately fabricated phone values. Tests retain placeholder credentials to exercise authentication; these are not production credentials. Provider voice identifiers are technical API names.

Runtime configuration starts empty and must be supplied by each installation. The source-file allowlist in `.gitignore` excludes newly generated data by default. Review every new file and staged change before committing, including future test fixtures and documentation.

This release does not delete data from the original local installation or remove anything previously published elsewhere. Treat operational exports and backups as private even when the application source is public.
