---
name: gsk-voice-search
version: 1.0.0
description: Search Gemini's public voice library (2,000+ voices by language, accent,
  gender, pitch, persona) for Gemini 3.8 TTS.
metadata:
  category: general
  generated_by: genspark_tool_cli/generate_skills.py
  requires:
    bins:
    - gsk
  cliHelp: gsk voice-search --help
---

# gsk-voice-search

**PREREQUISITE:** Read `../gsk-shared/SKILL.md` for auth, global flags, and security rules.

Search Gemini's public voice library (2,000+ voices by language, accent, gender, pitch, persona) for Gemini 3.8 TTS.

## Usage

```bash
gsk voice-search [options]
```

**Aliases:** `voice-search`, `voices-search`

## Flags

| Flag | Required | Description |
|------|----------|-------------|
| `<query>` (positional) | No | Free text matched against the voice name and description, e.g. 'warm', 'narrator', 'documentary', 'Cape Town'. (string) |
| `-l`, `--language_code` | No | BCP-47 language(s), comma-separated, e.g. 'en-US,en-GB', 'ja-JP', 'cmn-CN'. (string) |
| `--region_code` | No | Region code(s), comma-separated, e.g. 'US,GB'. (string) |
| `--accent` | No | Accent descriptor(s), e.g. 'General American', 'Newcastle English'. (string) |
| `-g`, `--gender` | No | female, male or neutral (comma-separated for several). (string) |
| `--pitch` | No | low, medium or high (comma-separated for several). (string) |
| `--persona` | No | Persona / archetype, e.g. 'Storyteller & Narrator'. (string) |
| `--context` | No | Usage domain: 'Content & Media', 'Enterprise Agent', 'Conversational / Edu', 'Entertainment & Gaming'. (string) |
| `--page_size` | No | Results per page (1-100, default 20). (integer) |
| `--page_token` | No | next_page_token from a previous search, to fetch the next page. (string) |

## See Also

- [gsk-shared](../gsk-shared/SKILL.md) — Authentication and global flags
