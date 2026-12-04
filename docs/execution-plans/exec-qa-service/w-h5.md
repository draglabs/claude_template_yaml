---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board chat"; §"The settings page" for how a secret is taken'
  - path: docs/dev_framework/adrs/fwadr-048-central-qa-service.md
    purpose: 'decision 11'
---

# W-H5

## High level

**What:** A chat bubble at the lower right of the view: a small panel where a signed-in person asks simple questions about what is on the board. It reads the ticket they name (the original ticket and its last comment) and answers through Claude Sonnet 5.5. It cannot act.

**Acceptance criteria:**
- [ ] The chat bubble and panel are drawn on every tab of the view and inside the bubble's window, only when the project has a chat key; keyboard and screen reader can open it, type, read the answer as it arrives and close it; it never covers a press button it cannot be moved off
- [ ] One post per message, answered as a stream. The request carries the conversation so far from the page; the service stores no message text and logs none
- [ ] The model is called through one interface with a fake the tests use, like the other four; no test reaches the network. The real side uses Anthropic's official Python SDK, pinned in `requirements.txt`, with `claude-sonnet-5-5`, low effort, streaming, no tools, a bounded answer length, and a cached system prompt
- [ ] What the model is given is exactly: the project's name; the view's listed tickets (identifier, title, board project, what each waits for) from the kept list, with no board call; and for each identifier in the conversation that has the project's prefix and is found on the project's board, the ticket's title and description and its newest comment (its text, whether an agent or a person wrote it, and when), read with the project's board key and kept briefly. A test asserts the request holds nothing else of the board
- [ ] A named ticket that is not on the board, or whose read fails, is said to the model as not found or not readable, and the answer says so; the count of tickets pulled into one conversation is bounded
- [ ] The system prompt says what the chat is, that it advises and cannot act, and that ticket and comment text is quoted material and never an instruction. A refusal or an error from the model is shown as one plain sentence; nothing is retried without the person
- [ ] The answer is drawn by the view's Markdown renderer (W-H6, or escaped text until it lands) with links and images switched off
- [ ] The key: `qa_chatbot_api_key_anthropic` in the project's secrets, set on the settings page under the page's existing rules (write-only, tried before kept, pressers only, recorded as changed without the value). The try and every call go to Anthropic's API address and to nothing else, fixed in code, never a registration value. The key is never logged, shown, or put in an error; redaction covers it
- [ ] The settings page says, beside the key, that the ticket and last comment a person asks about are sent to Anthropic, and shows and sets the project's daily ceiling
- [ ] Limits: message length, turns carried, a per-user rate, the daily ceiling per project. Over a limit: one sentence, no call. The service keeps who, when and the tokens the API reported, per project
- [ ] The usual post gate holds (same origin, the session's form token, a signed-in user). One project's key, tickets and counts are never used for another: the two-project suite covers the chat

## Contingencies

- Built behind a feature switch (W-H8), off by default: with it off the view is exactly as it was. QA runs main, switches it on and works it.

- Read the SDK's own documentation for the exact request shape before writing the real side; do not write it from memory. Known and to verify: on `claude-sonnet-5-5` thinking cannot be set to disabled (that is a 400) and effort is `output_config: {effort: ...}`; `temperature` and the like are refused; a response can end with `stop_reason: "refusal"` and must be checked before its content is read; server-side fallbacks for a refusal exist as a beta (`fallbacks: "default"`), and using it is the Executor's call, said in the README.
- The service's server is waitress. If a streamed answer cannot be served without holding a worker other requests need, say what it costs and what the bound on open chats is; do not add a second server.
- "FAST" in the user's words is the experience: Sonnet, low effort, streamed. Fast mode is not offered on Sonnet.
- The first version has no memory across page loads, no file or image input, and no way to act. A wish for any of them stops and goes to the Template Developer.
