---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "Text from the board is shown as it was written to be read"'
---

# W-H6

## High level

**What:** Ticket and comment text in the view is drawn as Markdown. Today `qa/text.py` makes addresses and Markdown links pressable and shows everything else as written, so headings, lists, tables and code arrive as raw marks. The user (2026-12-03): "the markdown is not showing up as markdown... so lets make sure we fix that."

**Acceptance criteria:**
- [ ] Everywhere the view shows text from the board (what to try, the builder's and the refactor developer's comments, the Strategist's last comment, the summary paragraph, a person's own notes) it is drawn as Markdown: headings, bold, italic, strikethrough, lists and numbered lists with nesting, task-list boxes (shown, not pressable), quotes, inline code, fenced code blocks, tables, rules, line breaks as the board shows them
- [ ] A heading in a comment never outranks the page's own headings: it is drawn at a level below the section's
- [ ] Nothing in the text becomes markup except what the renderer makes: HTML in a ticket is shown as text; no attribute, style, script, form or frame can be produced by any input. Tests plant each and assert the output
- [ ] A link is drawn only to an `https` address or, root-relative, to the board (the rule `qa/text.py` has today), opens in a new tab with `noopener`, and shows where it goes when its words are themselves an address that differs. An image is drawn as a link to it and is never loaded
- [ ] A switch draws the same text with links and images off (the chat's answers will use it)
- [ ] Bounds: a text over a stated size, nesting over a stated depth, and a table over a stated width are drawn in part or as plain text with a sentence saying so; no input makes rendering slow (a test with hostile nesting and long runs of marks has a time bound)
- [ ] Text cut for a folded section is cut before rendering at a boundary that leaves no half mark, and the fold still opens the whole
- [ ] The one-line summaries that today strip emphasis marks keep doing so
- [ ] The one-line summary stays plain text: no link is made in it. A person's own notes are drawn exactly as comments are, ticket identifiers and board links included
- [ ] Whether to write the renderer or pin a library is the Executor's choice; a library must be pure Python, pinned, give escaped output by default with raw HTML off, and its use is covered by the planted-input tests above. The README says which and why

## Contingencies

- The service's content-security policy today is only `frame-ancestors` and `script-src 'self'` (found in review): it does not stop a remote image, a form posting elsewhere, a foreign style or a frame. This item tightens it as §"The board", "The page's own policy is the second guard" says, on every page, with a test per page kind that everything the page really loads fits the policy, and that the bubble's frame and `bubble.js` on a dev origin still work.
- If the board's own rendering differs in a way a reader would notice (mentions, ticket identifiers as links), make a ticket identifier with the project's prefix a link to the board and leave the rest as text.
