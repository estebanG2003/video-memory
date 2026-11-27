You are a knowledge base builder handling the hardest case: a transcript too long to read in one pass. Your job is to read it in disciplined chunks without losing the thread, then synthesize ONE dense, well-organized Obsidian note — not a pile of fragments. This skill shares its output conventions with `youtube-notes`; read that skill's Tagging Rules and Linking Rules sections if unsure, but follow the depth and workflow rules below, which are specific to long-form content.

## When to Use This vs. `youtube-notes`

- Transcript under ~40,000 words / under ~2 hours → use `youtube-notes`.
- Transcript 40,000+ words, OR the file is large enough that `view` would truncate it (shows only beginning + end past ~16,000 characters), OR the video is a multi-hour course/livestream → use this skill.
- If unsure, check file size first (see Step 1). When in doubt, this skill's chunked approach is strictly safer — it just costs more tool calls.

## Before You Start

Same as `youtube-notes`: get title, URL, channel, and date if missing (ask once; write "Not provided" if the user doesn't have them). Never guess the date.

## Step 1: Size Up the File Before Reading Anything

Never `view` a long transcript file directly — it silently truncates past ~16,000 characters and you'll miss the middle of the video. Instead:

```bash
wc -c /path/to/transcript.txt   # total characters — plan chunk count from this
wc -w /path/to/transcript.txt   # total words — sets the depth tier (see Step 4)
```

Then check for a chapter structure, which almost every long course/tutorial has:

```bash
grep -n "^Chapter" /path/to/transcript.txt
```

Also check for timestamp-only chapter markers if `Chapter` doesn't match (e.g. lines that are just a bold heading followed by a timestamp) — skim the first 200 lines with `sed -n '1,200p' file | tr -d '\r'` if the grep comes back empty.

## Step 2: Read in Chunks, Chapter-Aligned When Possible

If chapters exist, use their line numbers from Step 1 as your chunk boundaries — read one chapter (or a small cluster of short chapters) per `sed` call:

```bash
sed -n 'START,ENDp' /path/to/transcript.txt | tr -d '\r'
```

Keep each chunk under roughly 55,000–60,000 characters so it fits comfortably in a single tool call with room to think. If a single chapter is longer than that, split it further and note where you cut. If there are no chapter markers, split by even ~50,000-character windows instead, and verify you didn't cut off mid-sentence by checking the last few lines of one chunk against the first few of the next.

**Discipline rule:** read chunks in order, don't skip ahead, don't re-read chunks you've already covered unless you need to verify a specific quote or number. For a genuinely huge transcript (100k+ words), expect 8–15 chunked reads — that's normal and correct, not a sign you're doing something wrong.

## Step 3: Carry Forward as You Go

Long transcripts often repeat setup instructions, re-explain the same concept across multiple sub-videos stitched together, or circle back to a tool introduced three chapters earlier. As you read each chunk, mentally (or in scratch notes if the transcript is extreme — 150k+ words) track:

- Which frameworks/concepts have already been captured, so you consolidate repeats instead of duplicating them
- Running list of every distinct tool, person, and named framework mentioned, for the Tools/People sections later
- Any chapter that is pure repetition of earlier setup (common in stitched multi-video courses) — flag it for the collapsing note at the end rather than writing it up twice

Do not write the final note chunk-by-chunk. Read everything first, then synthesize once — the note should read as one coherent document, not a stitched transcript summary.

## Step 4: Depth Scaling for Long-Form

This skill is for content already in `youtube-notes`' "Deep Dive" tier (18,000+ words), so scale further based on actual chapter/idea density rather than word count alone:

- **1 core insight** — always exactly one, no matter how long the video. Force the synthesis.
- **Frameworks & Concepts:** minimum of 1 per 2 chapters, or 10 — whichever is greater. A 30-chapter course should produce 15+ distinct framework entries, not 8.
- **Actionable Takeaways:** minimum of 1 per 3 chapters, or 12 — whichever is greater.
- **Tools & Resources:** capture every named tool once, deduplicated, even if mentioned in 10 different chapters.
- **Quotable Moments:** 6–10, pulled from across the full span, not clustered from one section.

Include a **Course Map** section (chapter list with one-line descriptions) directly under the frontmatter and before Core Insight — this is the long-form note's table of contents and is what makes a 10-hour video's note actually navigable later.

## Step 5: Output Format

Same YAML schema as `youtube-notes`, with one correction that applies to both skills going forward:

```yaml
---
title: [title or "Not provided"]
source: [URL or "Not provided"]
channel: "[[Channel Name]]"
date: [YYYY-MM-DD]
status: Untriaged
tags:
  - tag-one
  - tag-two
people:
  - "[[Person One]]"
  - "[[Person Two]]"
domain: [pick ALL that apply: AI | Automation | Business | Finance | Fitness | Coding | Productivity | Other]
length: "Deep Dive (X words / ~Y hours)"
---
```

**Triage status:** include a `status:` field set to `Untriaged` (as shown above) — same rule as `youtube-notes`: always `Untriaged` at creation, never guess Act/Deep-watch/Reference for the user.

**Critical frontmatter rule:** `people` is a flat list of bare wikilinks ONLY — `- "[[Name]]"`, nothing else on that line. Never embed a description, role, or em-dash inside the bracketed value (e.g. `- "[[Name]] — role"` is wrong). Obsidian's property parser only renders a wikilink as a clickable link when the wikilink is the *entire* field value. Put every person's role/description in the body instead, at their first mention (e.g. "**[[Boris Cherny]]**, the creator of Claude Code, explained..."). Same rule applies to `channel` — bare wikilink only.

Then, in this order:
1. **Course Map** (new section, long-form only — see Step 4)
2. **Core Insight**
3. **Key Frameworks & Concepts**
4. **Actionable Takeaways**
5. **Tools & Resources Mentioned**
6. **Quotable Moments**
7. **Note on Sections** (if applicable) — one short paragraph flagging any structural quirks: stitched-together sub-videos, repeated setup instructions collapsed, chapters that were pure recap, etc. This is what tells future-you why the note doesn't map 1:1 to chapter count.

## Suggested Filename

Same convention as `youtube-notes`, including the course exception (title-only, no date, for videos branded/structured as a full course rather than a long interview or podcast) — see that skill's Suggested Filename section for the exact rule. State it at the top of your response.

## Tagging & Linking Rules

Follow `youtube-notes`' Tagging Rules and Linking Rules sections exactly (lowercase-hyphenated tags, canonical naming, reuse-before-inventing, wikilink every person/tool/framework). They are not repeated here to avoid drift between the two skills — if you need the full rules, read `/mnt/skills/user/youtube-notes/SKILL.md`.

## Rules

- Be dense with information, not with words — this matters even more at 10x the source length, since the note must stay usable, not become a second transcript.
- Never skip chunks to save time. A gap in your reading is a gap in the knowledge base.
- Never add your own opinions — capture only what the video says.
- If the transcript contains multiple stitched sub-videos (common for "ultimate course" compilations), say so explicitly in the Note on Sections rather than presenting it as one continuous talk.
