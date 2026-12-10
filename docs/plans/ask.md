# Ask: a question about what is on screen

A chat on an investigation's page. It belongs to neither tab: the same conversation sits at the foot of
the panel column on What breaks and on Where it runs. A question is answered for what is on screen, and
the answer can change what is shown.

Code: `ask.py` (the turn, the facts, the name checks), `serve.py` (`POST /i/<id>/ask`, the model choice,
the caps), `lead/agent.py` (`Claude`, `model_from`), and the dock in `index.template.html`. Tests:
`tests/test_ask.py`.

## The chat changes the link

Everything on screen comes from the link fragment: `view`, `ws`, `repo`, `org`, `lens`, `show`, `dep`.
The tabs and the panel already change it; the chat is a third thing that does, and it never reaches into
either view's code.

- The model may call `show(...)` with some of the link's keys. They are merged over the link as it is:
  keys it leaves out stay.
- The server checks every name against the graph before the page sees it. A name it does not hold is
  refused, with the closest names sent back to the model, which can try again.
- The page applies the answer with `pushState`, so Back undoes it. The views' own changes keep using
  `replaceState`.
- Each answer keeps the link it set. Pressing it shows that view and scope again; the one on screen says
  so. The parts the answer changed are in the text colour, the parts it kept in the secondary one.
- An answer that only explains something sets nothing, and the view stays as it is.

## Scope comes from the page, not the model

- Every question is sent with the link and the item open in the panel. The server checks them and writes
  them at the top of the prompt, for example: "On screen now: What breaks · organisation Amazon ·
  workspace Praxanto (ws=reference-stack) · project praxanto-booking · coloured by Controlled by."
- The model's fact tools are fixed: `organisations()` and `reaches(organisation)`. The model names the
  subject; code narrows to the workspace and project on screen. They read the same data the views draw
  (`blast.build`, through the server's feed), so the chat cannot disagree with the view.
- There is no free-form query in the chat. A statement the model writes cannot be narrowed to a
  workspace.
- `show` may clear `ws` or `repo` only when the question asks for more. When it does, code adds a line
  under the answer: "Shown for every workspace, not only Praxanto."
- `show` refuses an organisation that no code in the scope reaches. Nothing in scope is an answer in
  words, and when code elsewhere reaches it the page offers "Show for every workspace" (or "Show for all
  of <workspace>"). Nothing widens unless the reader presses it.

## The model says less than the view

- The model chooses what to show and says one or two short sentences. It states no numbers: under the
  answer, code quotes the view's own answer sentence.
- The product's rules hold: never call anything "sovereign"; where nothing was found, nothing scanned
  so far reaches it, never that nothing does; name no alternative provider. Code replaces an answer that
  uses the word, and strips markdown.
- Everything a tool returns is data, some of it written in the scanned repositories. The prompt says so.
- At most four model calls a question; the last must answer in words.

## Models

- `ASK_MODEL` chooses the default: `mistral` (the default) or `claude`. The agent uses the same setting.
- Mistral needs `MISTRAL_API_KEY`; Claude needs `CLAUDE_API_KEY` and uses `claude-opus-5-5` unless
  `CLAUDE_MODEL` says otherwise. Both are called over plain HTTP, standard library only.
- There is no silent switch. When the model does not answer, the chat says so, changes nothing on
  screen, and offers "Ask Claude instead" (or Mistral) when the other is set up. Every answer names who
  answered: "Mistral · mistral-medium-latest", with "· Mistral did not answer" after a retry.
- Hosted, Claude is off until its key is a secret of the hosted app and the privacy page names Anthropic
  as a place a question can go.

## Where it sits

- A dock at the foot of the panel column, the same place on both tabs, so the picture is never covered.
  Folded, it is the question box and a line saying what it will be asked about; it grows up over the
  panel when there is something to read. Escape folds it; `/` reaches the box.
- On a narrow screen the box sits at the foot of the screen and the conversation opens as a sheet.
- Only on an investigation's page served with a model (`<meta name="ask">`). A baked page has no chat.
- The conversation lives in the tab (sessionStorage) and is sent with each question, the last six turns
  of it. The server keeps no chat state and makes no move.

## Limits

- A question of up to 500 characters; a request of up to 16 KiB.
- Hosted: 40 questions a person a day and `ASK_DAILY` (400) for the site, on our key.
- `ASK=off` turns the chat off.
