# Ask: a question about what is on screen

A chat on every page the server serves: the main store's and each investigation's. It belongs to neither tab: the same conversation sits at the foot of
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
- The model's fact tools are fixed lookups. The model names the subject; code narrows to the workspace and
  project on screen. They read the same data the views draw (`blast.build` and `map.collect`, through the
  server's feeds), so the chat cannot disagree with the view:
  - `organisations()`, `reaches(organisation)`: what code in scope reaches, and through what.
  - `what_if(...)`: several organisations at once, every one incorporated in a country, or every one
    outside the EU. What Breaks draws one organisation at a time, so these are answered in words.
  - `runs_in(place)`: what runs in a region, a city or a country, by what is written down.
  - `who_controls(name)`: incorporation, EU entity and acquisitions, with sources; a service's operators.
  - `why(organisation, project)`: each file, its chain, its basis, and whether it is confirmed or a
    candidate.
  - `unknowns(subject)`: the open questions in scope. `next_moves()`: an investigation's frontier.
- There is no free-form query in the chat. A statement the model writes cannot be narrowed to a
  workspace.
- `show` may clear `ws` or `repo` only when the question asks for more. When it does, code adds a line
  under the answer: "Shown for every workspace, not only Praxanto."
- `show` refuses an organisation that no code in the scope reaches. Nothing in scope is an answer in
  words, and when code elsewhere reaches it the page offers "Show for every workspace" (or "Show for all
  of <workspace>"). Nothing widens unless the reader presses it.

## The model says less than the view

- The model chooses what to show and says one to three short sentences. It may state a number only as a
  tool returned it: code drops a sentence with any other number. Under an answer that changed the view,
  code quotes the view's own answer sentence.
- Reaching an organisation means some code depends on it; the chat never says a project would stop, or that
  it is safe.
- The product's rules hold: never call anything "sovereign"; where nothing was found, nothing scanned
  so far reaches it, never that nothing does; suggest no provider. When the question names one, the chat
  says what the graph knows of it, and nothing about whether to choose it. Code replaces an answer that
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
- On every page `serve.py` serves with a model (`<meta name="ask">`): `/` asks `POST /ask`, an
  investigation asks `POST /i/<id>/ask`. A baked page has no server, so no chat. The dock says where a
  question goes (Mistral AI, or Anthropic).
- The conversation lives in the tab (sessionStorage) and is sent with each question, the last six turns
  of it. The server keeps no chat state and makes no move.

## Limits

- A question of up to 500 characters; a request of up to 16 KiB.
- Hosted: 40 questions a day for each account signed in, or else each visitor's address (counted, never
  kept), and `ASK_DAILY` (400) for the site, on our key.
- `ASK=off` turns the chat off.
- A question sent with the visitor's own Mistral key (`X-Mistral-Key`, from the setup screen: see
  `simulated-providers.md`) runs on that key and is not counted against these limits.

## Orders in a workspace

In a workspace the same box also takes orders: "run", "keep going", "stop" and "follow X". They are not
questions and go nowhere near a model of Ask's: they press the workspace panel's own buttons, and each move
the agent or the order makes arrives in the conversation as a card. Ask itself still makes no move.
(`docs/plans/simulated-providers.md`, section 5.)
