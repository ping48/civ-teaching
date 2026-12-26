# "Over by Christmas" — a single-player WW1 strategy game for learning history

Design, proof of concept. 2026-12-24 (revised the same day: single player,
Civilization-style model, local Python server). Working title.

Items marked **(call)** were decided by the designer, not by the project owner,
and are open to correction.

## Intent

High school students study WW1 from a textbook and forget it. This game is
meant to leave a mark: the student picks one great power and runs it from the
July Crisis of 1914 to the end of the war, against computer-run powers. They
are free to choose differently from the real leaders, but the pressures that
drove the real war are built into the rules, so trying to be smarter than the
generals of 1914 means running into the same walls. Every turn the game shows
what really happened and why, next to what the student did.

The long-term aim is homework played against classmates. This proof of concept
is the single-player core of that: it exists so the owner can play it through
and judge whether it leaves a mark.

## Goals

- A complete war, July 1914 to November 1918, playable alone as any of seven
  powers, with the other six run by the computer.
- It plays like the established turn-based civilization-building strategy
  model (below), because that model is proven to hold players.
- History pushes back: the rules reproduce the real pressures so that
  historical outcomes are the natural result of reasonable play, and diverging
  is possible but costly.
- Numbers plus faces: the cost of orders arrives as statistics and as letters
  from a few followed people whose fate depends on those orders.
- Every turn compares the student's war with the real one.
- The ending rewards the real lesson: the nation is judged on the state it
  ends in, not on which side won. The student is not told this in advance.
- Runs on the owner's own computer from a local Python server.

## Non-goals (for this proof of concept)

- Multiplayer of any kind, messaging between people, deadlines.
- Teacher or organizer pages, any configuration of rules or content.
- Logins, accounts, public hosting.
- Any war or period other than WW1 in Europe and the Near East.
- Computer opponents that play at expert level. They must be plausible,
  historical in character, and not break the game.
- Phone layout, visual polish, sound, animation.
- A reflection screen, quiz or usage tracking. The owner will judge the result
  from playing it.

## Anti-goals

- The student cannot tell what happened in their game from what happened in
  history. Real history is always labelled and visually distinct.
- Slaughter is the winning strategy, or the war feels glorious.
- Invented material is presented as a real historical source.
- Atrocities become something the player chooses or a game mechanic.
- It copies an existing game's name, art, text, leaders or content. The model
  is borrowed; everything in it is original.

## What is borrowed from the Civilization model

The owner asked for this model because it is established and works.
**(call)** on exactly which parts:

**Borrowed (structure and feel):**
- A hex map with terrain that matters (rivers, mountains, forests, marsh,
  coast, sea), partly hidden by fog of war.
- Cities on the map. Each city has a production queue: it builds units,
  buildings (factories, railways, fortifications, ports) and supplies.
- Units that occupy hexes, move and fight on the map, gain experience, and
  can dig in.
- A research tree the player steers.
- A diplomacy screen for dealing with each other power through a menu of
  proposals.
- The rhythm: move units, set production and research, answer events, press
  End Turn, watch the other powers move. A notification feed says what needs
  attention.

**Not borrowed:** starting in prehistory, founding new cities, random maps,
choosing among victory types, and any of that series' names, art, writing or
leader portrayals. The map is the real Europe of 1914, the cities are real
cities, the research tree covers 1914–1918 only, and there is one hidden way
of being judged.

## How it plays

### Setup

The student picks one of Germany, Austria-Hungary, Ottoman Empire, France,
Britain, Russia or Italy. Smaller countries that mattered (Serbia, Belgium,
Bulgaria, Romania, Greece, the United States) are on the map and act by fixed
rules that respond to events (for example, the United States moves toward war
as submarine attacks on shipping increase).

### The July Crisis prologue

**(call)** The game opens before the map does, with a short sequence of
decision steps from the assassination at Sarajevo (28 June) to early August:
ultimatums, guarantees, mobilization, declarations, restraint. The computer
powers respond at each step. The outcome decides how the war starts: who is at
war with whom, who is seen as the aggressor (affecting support at home and
neutral opinion), who mobilized first (affecting readiness in the first
campaign), and where Britain and Italy stand.

A general peace is possible but very hard: the computer powers are under the
same pressures as the player. If it happens, the game ends with an account of
why it did not happen in 1914. A war that starts smaller than the real one
continues as normal. Italy and the Ottoman Empire begin neutral and are
courted by both sides, as really happened.

### Turns

**(call)** One turn is one month: August 1914 to November 1918, about 52
turns, a few hours of play in total. The game saves automatically and can be
resumed. It ends in November 1918, or earlier if every power still at war has
made peace, or if the player's government falls and the successor leaves the
war and the player chooses to stop.

### A turn, as the student sees it

1. **What happened**: results of last month for their nation and public
   events elsewhere.
2. **Letters** from the people their nation follows, when one arrives.
3. **The map**: move, attack, dig in; cities to manage.
4. **Home front and research** panels; diplomacy screen.
5. **In the real war**: what actually happened this month, and why.
6. End Turn.

### What a nation tracks

Kept few: **manpower**, **industry** (from cities and factories), **munitions**
(stockpiled, spent by attacks), **food**, **army morale**, **will at home**,
and **government stability**.

### The pressures that make history push back

These are the heart of the design. Each must be a rule, not a text reminder.
The computer powers are subject to all of them too.

- **Alliances**: honouring them drags a power into war; abandoning them costs
  stability and makes other powers trust your offers less.
- **Mobilization timetables**: mobilizing late is punished in the first
  campaign; mobilizing at all pushes neighbours to mobilize. Germany's war
  plan assumes a fast attack on France through Belgium; choosing otherwise is
  allowed but costs readiness.
- **Defence beats attack**: dug-in defenders inflict far heavier losses than
  they take, so offensives gain little at great cost. Research (heavy
  artillery, gas, aircraft, tanks, infiltration tactics) eases this late in
  the war, as it really did.
- **Blockade and hunger**: the Central Powers' food declines under blockade;
  submarine warfare hurts Britain but pushes the United States toward war.
- **The home front breaks**: casualties and hunger erode will at home and
  army morale, leading to strikes, mutinies and finally revolution. Russia,
  Austria-Hungary and the Ottoman Empire start fragile.
- **The dead demand a result**: the more a nation has lost, the more a
  compromise peace costs its government at home. This is why early peace is
  the best outcome for everyone and still hard to reach.

Resolution is the same every time for the same orders apart from a small,
seeded element of chance, so results can be reproduced and tested.

### Home front

A few standing policies (rationing, conscription reach, censorship) plus
occasional decisions drawn from that nation's real dilemmas of the period.

### Diplomacy with computer powers

A menu of proposals, not free text: alliance, ceasefire, peace terms, promise
of territory, request for help on a front, declaration of war. Each computer
power weighs a proposal by its own interests and how far it trusts the player.
Separate peace is allowed and carries the alliance cost.

### The computer powers

**(call)** Each follows what its nation really did as a baseline (a scripted
set of historical intentions per month), adapted to the actual map, and
departs from it by simple rules when the situation differs (a front collapses,
an ally leaves, the player offers terms). They are meant to be historically
plausible opponents and allies, not optimal players. The same scripts drive
the history replay test below. No language model is used to run them.

### If the player's nation is knocked out

**(call)** After a separate peace, collapse or revolution, the game continues
with shorter turns: feeding the country, holding the government together,
dealing with unrest and neighbours. After a revolution the student plays the
new government. The final judgement still counts these months.

### Faces

Each nation follows two invented people **(call: two, to keep the writing job
within reach)**: one soldier and one person at home. Letters and diary entries
arrive from them, chosen by what the student's orders did: where the soldier's
unit was sent, whether it attacked, how short food is. A followed person can
be killed, and then the letters stop. The soldier belongs to a specific unit
on the map.

**(call)** They are composites, written for the game in the spirit of real
letters and diaries and labelled as such. Where a real quotation is used it
carries its source.

### "In the real war"

**Amended during the build (2026-12-25):** during the war the panel tells of the
month just played, beside that month's results, not the month the player is
about to play. Otherwise it would show what the real government chose while the
player's own decision on the same question was still open.

For every month and nation: a short account of what really happened and why,
expandable for more. Plus automatically generated notes on the biggest
differences between this game and history ("In your game Italy is still
neutral. In reality it joined the Allies in May 1915 because…").

Atrocities, above all the Armenian genocide and the occupation of Belgium,
appear here, stated plainly as what happened. They are never a player choice
and never a game mechanic.

**Owner's decision, 2026-12-25 (amends "and only here"):** the Ottoman
home-front followed person, in Damascus, also has diary pages for 1915–16 that
record the deportation of the Armenians as she could have seen and heard it,
and they describe the violence as well. They stay within the constraint on
content for ages 14–18 (plain, without gore), are composites with sources, and
point to the "In the real war" text for their month.

### The ending

Owner's decision: the student is **not** told how they will be judged. During
play there is no score and no stated victory condition beyond "lead your
nation through the war".

At the end the game reveals its judgement, built from: military and civilian
dead, hunger endured, territory compared with 1914, and whether the government
survived. This is shown beside what really happened to that nation by
1918–19, with a plain statement of where the student did better or worse than
history. There is no "you won the war" screen; a ruinous victory is judged
worse than an early compromise peace.

## Constraints

- All text in English.
- Runs locally: the owner starts a Python server and opens a browser.
- Content must be historically accurate and fit for 14–18 year olds: honest
  about the cost of the war without gore.
- Nothing in the rules or data should make later multiplayer impossible:
  every power, human or computer, acts by submitting the same kind of orders.

## Approaches considered

1. **Rules in Python on the server, browser as the display (chosen).** The
   Python server holds the game, runs the rules and the computer powers, and
   saves progress; the browser draws the map and sends the player's orders.
   Matches the owner's request for a Python server, lets the rules be tested
   thoroughly without a screen, and is the shape multiplayer will need later.
2. **Everything in the browser, Python only hands out the files.** Simplest
   to run and the most responsive, but the rules would be written in a
   different language from the server and largely rewritten for multiplayer.
3. **A desktop game in a Python game library, no browser.** Closest to a
   traditional game, but abandons the browser, which is where students will
   eventually play.

## How it gets made

- Owner's decision: a Python server on localhost.
- **(calls)** Python 3 with FastAPI. No nginx: it adds nothing on one
  computer and can be put in front later for hosting. Three parts:
  - a **rules engine**, a plain Python package with no web or storage code:
    game state + every power's orders → next state + events;
  - the **server**: runs the engine and the computer powers, saves games to a
    local SQLite file, serves the page;
  - the **browser client**: plain JavaScript with no build step, hex map
    drawn on a canvas.
- Content (map, starting positions, research tree, historical scripts,
  home-front decisions, letters, real-history text, real outcomes) lives in
  data files separate from code, so it can be reviewed and corrected by
  someone who does not program.
- The engine is built test-first. Beyond ordinary tests it has a **history
  replay test**: with all seven powers run by their historical scripts, the
  result should be roughly the real war (stalemate in the west by the end of
  1914, Russia out in 1917–18, Central Powers collapsing in late 1918). This
  is the acceptance test for "history pushes back".

## Content: who writes it and who checks it

**(call)** The content is the largest single piece of work and is planned
alongside the engine, not after it. All historical text, letters and outcome
figures are drafted by the AI agent building the game, each item carrying a
review status (unreviewed / checked) and its sources in the data files. The
proof of concept can be played with unreviewed content. Before it is put in
front of students, a person who knows the history must check it.

## Left to the builder

- The hex map (size, terrain, which cities), unit types and stacking, starting
  forces, and all numbers and balance, tuned against the history replay test.
- The research tree's contents, provided it covers only 1914–1918 and
  includes the developments that eased the stalemate.
- The judgement formula, provided it uses the four ingredients above.
- Screen layout and visual style.
- How letter variants are selected, provided each living followed person is
  heard from regularly and after major events involving them.
- The rules by which computer powers depart from their scripts.

## Success for the proof of concept

- The owner can start the server, pick any of the seven powers, and play a
  whole war to the ending in a browser, stopping and resuming.
- The history replay test passes.
- Playing "to win" as any power ends up somewhere recognisably like the real
  war, and the player can say afterwards why.
