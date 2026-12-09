# Plan: one page, two views (What breaks · Where it runs)

Confirmed 8 December 2026. Built on this branch; merged after today's judging and before the Relate
hackathon deadline (Saturday 12 December, 03:00 Paris). It comes from a design critique of the two
pages: What breaks scored 22/40 and Where it runs 25/40 on Nielsen's heuristics. The critique found
that the pages lose their settings when you switch between them, put their controls in different
orders, and that What breaks colours by a rule it never states.

## 1. Who it is for

- A judge or technical reader who opens it once, usually from a link, and has about a minute to
  find the answer.
- After that, an analyst who moves between "what breaks if this company goes dark" and "where my
  dependencies run".
- It is a tool to read and work in, not a landing page.

## 2. What the reader should get

- On either view, the first screen gives one sentence and three numbers that answer the view's
  question. It says which colouring rule is on. Then comes the picture.
- Everything the project already guarantees carries over unchanged:
  - evidence on every edge;
  - numbered open questions;
  - the "?" and ✓ marks;
  - nothing placed by guess.

## 3. Structure

### Layout

- One document holds both views, as two tabs in a real `<nav>`: **What breaks** and
  **Where it runs**.
- The page has three regions:
  - **Header:** the product line, the tabs, and the store's "last changed" status, now with a date.
  - **Main:** the view's question as `h1`, the answer sentence, the three numbers, then the picture.
  - **Side panel:** the controls, and the detail for whatever is selected.

### The side panel

The panel is the same on both views, in this order:

1. **Scope:** Workspace and Project. What breaks adds Organisation, which is its own subject.
2. **Colour by**, shared by both views: Runs in / Sign with / Controlled by. Each option comes with
   its one-sentence statement and a key of three colours.
3. **Picture / Table switch.** The table becomes an equal of the picture. Today it is an overlay
   reached last.
4. **Detail**, announced to screen readers when it changes (`aria-live`).
5. **Moves so far.**
6. **Footnote.**

### State in the link

- All state lives in one URL fragment: `#view=…&ws=…&repo=…&org=…&lens=…`.
- It survives a switch between views and can be shared as a link.
- The theme is remembered in the browser, not in the link. Its button gets a proper label.

### Colour by

- **Controlled by** is the default on both views, and the page says so.
- What breaks colours its bands by whichever option is on:
  - **Controlled by:** today's rule, where the group parent is incorporated.
  - **Sign with:** the country of the company the customer signs with. Where it runs already loads
    this.
  - **Runs in:** the region written in the code. Where the code gives none, the band is grey and
    marked "not stated".

### Links between the views

- A dependency on Where it runs offers "What breaks if *{its operator}* goes dark". It switches view
  with that company chosen.
- A service on What breaks offers "Where it runs".

### Small screens

- Below about 900px, the panel goes under the picture and the table is shown by default.
- The fixed 330px panel no longer covers the page.

## 4. Scope and limits

- **The look stays.** Colours, type, both themes, and the drawing of the flow graph and the map all
  move over as they are.
- **The data stays.** Nothing changes in the queries, the store or `queries.py`. There are no new
  claims, and nothing is labelled sovereign.
- **The copy changes only for the critique's fixes:**
  - a sentence on What breaks that names its colouring rule;
  - "Feature" renamed;
  - the "30" against "30 + 11" count made consistent;
  - a file that is listed twice listed once.
- **Old links keep working.** `blast.html` and `map.html` become small redirect pages that carry the
  `#` part over. Every link in `DEMO.md` and the README still opens the same view, from disk too.

## 5. States and ranges

- **Data sizes:**
  - 1–15 repositories per workspace;
  - about 33 organisations;
  - 7–39 dependencies;
  - 0–20 moves.
- **Loading:**
  - The open view's data loads first and the other in the background, so the first view is no
    slower than today.
  - Each view has its own "Reading the store" state.
- **Live store:** when the store grows under `serve.py`, both views update and keep the reader's
  choices.
- **Empty and missing cases:**
  - A workspace with nothing in it says so in a sentence.
  - An organisation that this workspace's code does not reach says so in a sentence. It is not
    offered in the list.
  - When the store has no workspaces, the Workspace list is hidden, as today.

## 6. Build and serve

- One generator writes one self-contained file that holds both datasets, about 830 KB.
- `serve.py` serves that page and the two existing data feeds.
- The redirect pages ship next to the file.

## 7. Order of work

1. **Shell:** layout regions, tabs, the shared link state, theme, data loading.
2. **Views:** move both views in unchanged.
3. **Colour by:** share it, including the colouring of What breaks.
4. **Table and links:** the Picture / Table switch, and the links between the views.
5. **Generator and serving:** the generator, `serve.py` and the redirect pages, then the links in
   the README and `DEMO.md`.

After this comes the rest of the critique, in order: `/impeccable layout`, `clarify`, `harden`,
`adapt`, `polish`.

## 8. Check

- The S1 and S2 links in `DEMO.md` open the same state they open today.
- The single file works when opened from disk.
- A live store fills both views.
- Screenshot both views at 1440px and at 375px.
- Run `/impeccable critique` again and compare with 22/40 and 25/40.
