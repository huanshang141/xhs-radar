# XHS Radar Workspace Rules

- All application development in this workspace (Web UI copy, HTML `lang="zh-CN"`, labels, placeholders, error/toast messages, charts, default LLM prompt/report output language, and user-facing documentation) must use **Simplified Chinese (`zh-CN`)** as the initial/default target language.
- When multi-language support is appropriate, maintain the i18n localization layer defaulting to `zh-CN` with optional language switching (`en-US`).
- Never commit or save `docs/secret.md` or any private credentials to git.
