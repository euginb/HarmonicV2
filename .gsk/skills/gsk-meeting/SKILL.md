---
name: gsk-meeting
version: 1.0.0
description: 'Meeting notes operations. Actions: list, search, get, save. Covers the
  user''s meeting/voice notes from ALL capture apps: notes created in AI Meeting Notes
  / AI Notes (web & mobile app), Speakly, or SecondBrain Notes (hardware recorder)
  are all stored here — when the user names one of these products, use these meeting-notes
  tools. Completed notes are searchable by content; use the product name itself as
  a search keyword only if the note content is actually about it. Voice dictation
  history is NOT searchable by these tools.'
metadata:
  category: general
  generated_by: genspark_tool_cli/generate_skills.py
  requires:
    bins:
    - gsk
  cliHelp: gsk meeting --help
---

# gsk-meeting

**PREREQUISITE:** Read `../gsk-shared/SKILL.md` for auth, global flags, and security rules.

Meeting notes operations. Actions: list, search, get, save. Covers the user's meeting/voice notes from ALL capture apps: notes created in AI Meeting Notes / AI Notes (web & mobile app), Speakly, or SecondBrain Notes (hardware recorder) are all stored here — when the user names one of these products, use these meeting-notes tools. Completed notes are searchable by content; use the product name itself as a search keyword only if the note content is actually about it. Voice dictation history is NOT searchable by these tools.

## Usage

```bash
gsk meeting [options]
```

## Flags

| Flag | Required | Description |
|------|----------|-------------|
| `<action>` (positional) | Yes | Action to perform. 'list': List meeting notes by creation date; 'search': Search meeting notes by keyword; 'get': Get details of a specific meeting note; 'save': Save a new meeting note to the owner's Meeting Notes (string, one of: list, search, get, save) |
| `--page_size` | No | [list] Number of results per page. Default: 20. Max: 50. \| [search] Number of results per page. Default: 20. Max: 50. (integer) |
| `--continuation_token` | No | [list] Token for fetching the next page of results. Returned from a previous list call. (string) |
| `--date_from` | No | [list] Only notes dated on or after this day (YYYY-MM-DD). Keep it unchanged while paging with continuation_token. \| [search] Filter meetings on or after this UTC date (ISO format: YYYY-MM-DD). (string) |
| `--keyword` | No | [search] Search term to find in meeting notes. (string) |
| `--date_to` | No | [search] Filter meetings on or before this UTC date, the whole day included (ISO format: YYYY-MM-DD). A full datetime keeps its exact instant: 2026-10-08T00:00:00Z excludes that day; pass 2026-10-08 for the whole day. (string) |
| `--meeting_source` | No | [search] Filter by calendar source. (string, one of: google, outlook) |
| `--sort_by` | No | [search] Sort order. 'relevance' for best match first, 'created_at' for newest first (default). (string, one of: created_at, relevance) |
| `--page` | No | [search] Page number (0-indexed). Use with has_more to paginate results. Default: 0. (integer) |
| `--task_id` | No | [get] The ID of the meeting note to retrieve. (string) |
| `--project_id` | No | [get] The ID of the meeting's project, used instead of task_id. Reads any meeting whose project you can read, including one shared with you. Pass exactly one of the two. (string) |
| `--detail_level` | No | [get] Level of detail to return. 'summary' = title + status + summary + action items + user notes (default, saves tokens). 'full' = summary + complete transcription text. 'segments' = summary + segments with speaker labels. (string, one of: summary, full, segments) |
| `--title` | No | [save] Title of the meeting note. (string) |
| `--summary` | No | [save] The complete meeting notes body in markdown, exactly as it should appear on the note's Notes tab. (string) |
| `--transcript` | No | [save] The meeting transcript text, shown on the note's Transcript tab when no segments are provided. Formatted segment lines 'start-end (speaker): text' are parsed into segments too. (string) |
| `--segments` | No | [save] The transcript in Meeting Notes format: an array of segments with start and end in milliseconds, the spoken text, and the speaker label when known. (array) |
| `--user_notes` | No | [save] The owner's supplementary content or instructions that shaped the notes (for example what kind of meeting it is). (string) |
| `--audio_file_path` | No | [save] Local path to the original audio recording. The CLI uploads it and sends audio_file_url to the server. (string) |
| `--audio_file_url` | No | [save] Uploaded recording URL from the CLI upload of audio_file_path, or an owner-scoped private:// audio URL. Direct API callers pass this instead of audio_file_path. (string) |
| `--file_name` | No | [save] Original audio file name, filled automatically when audio_file_path is uploaded. (string) |
| `--audio_file_size` | No | [save] Recording size in bytes, when known. (integer) |
| `--audio_duration` | No | [save] Recording length in seconds, when known. (number) |
| `--video_file_path` | No | [save] Local path to the meeting video recording. The CLI uploads it and sends video_file_url to the server. (string) |
| `--video_file_url` | No | [save] Uploaded video URL from the CLI upload of video_file_path, or an owner-scoped private:// video URL. Direct API callers pass this instead of video_file_path. (string) |
| `--video_file_name` | No | [save] Original video file name, filled automatically when video_file_path is uploaded. (string) |
| `--video_file_size` | No | [save] Video size in bytes, when known. (integer) |
| `--video_duration` | No | [save] Video length in seconds, when known. (number) |
| `--meeting_started_at` | No | [save] When the meeting started, in Unix seconds, when known. (integer) |
| `--meeting_duration` | No | [save] Meeting span in seconds including pauses, when known. (integer) |
| `--source_timezone` | No | [save] IANA timezone of the meeting, when known (for example America/New_York or Asia/Tokyo). (string) |
| `--language` | No | [save] Language code of the recording or notes, when known. (string) |

## Local File Support

Parameters that accept URLs (`--audio_file_url`, `--video_file_url`) also accept local file paths. The CLI automatically uploads local files before sending to the API.

## See Also

- [gsk-shared](../gsk-shared/SKILL.md) — Authentication and global flags
