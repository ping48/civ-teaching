# Over by Christmas

A strategy game about the First World War, played alone in a browser. You choose one of seven
countries (Germany, Austria-Hungary, the Ottoman Empire, France, Britain, Russia or Italy) and lead
it from the July Crisis of 1914 to November 1918. The computer runs the others. Letters come from
two invented people your country follows, and every month a panel headed "In the real war" says what
really happened and why.

It is meant for high school students, aged about 14 to 18, who are learning about the war: they are
free to decide differently from the leaders of 1914, and should find out what stood in their way.

It is a proof of concept. It exists so that the project's owner can play it through and judge
whether the idea works. It is not ready for a classroom.

> **The history in this game has not been checked.** All of it was drafted by an AI: the monthly
> accounts, the letters, the decisions, the figures at the end, the map and the course the computer
> powers follow. No historian or teacher has reviewed any of it. It rests heavily on general
> reference works, above all Wikipedia, and some of it on the AI's general knowledge. Someone who
> knows the history must check it before students use it.

## Install and run

You need Python 3.11 or later and a current browser. In this folder:

```
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m obc
```

Then open <http://127.0.0.1:8000>. If that port is taken, use another:
`.venv/bin/python -m obc --port 8001`. Stop the server with Ctrl+C.

(On Windows the programs are in `.venv\Scripts\` instead of `.venv/bin/`. This has not been tried.)

The game can be reached only from the computer it runs on. It has no accounts and needs no internet
connection once installed. Games are saved after every order in the file `saves.db`, in the folder
you started the server from.

## How to play

1. Choose a country. In four steps you decide what it does in the July Crisis.
2. If war comes, the map opens. One turn is one month.
3. Drag to move the map, and scroll to zoom. Click one of your armies, then a marked hex, to move
   it.
4. Click an enemy army ringed in red to attack it. Trenches make attacks costly.
5. **Dig in** (or the E key) makes an army harder to drive back.
6. **Cities**: what each city makes. A city without orders makes munitions.
7. **Research** and **Home front**: new weapons and methods, rationing, conscription, censorship,
   and the decisions your government has to take.
8. **Diplomacy**: offers to other countries, and theirs to you.
9. **This month** and **Letters**: what has happened, and who has written.
10. **End Turn** (or Enter) ends the month. The game ends in November 1918, or when all the fighting
    has stopped. Once your country has fought and is out of the war, you can also stop there.

The game does not say beforehand how a country will be judged. If you are going to play it, you may
want to stop reading at "Known limitations", which gives that away.

## Tests

```
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest                       # the rules, the content files and the server
.venv/bin/pytest -m slow               # whole games; takes several minutes
node --test tests/web/*.mjs            # the browser code; needs Node.js
```

The slow tests play the war with all seven powers run by the computer, and check that it comes out
much as it really did. They also play one whole game as each country through the server.

Two tools print reports, and change nothing:

```
.venv/bin/python -m tools.replay_report 1       # the war with no human player; 1 is the seed
.venv/bin/python -m tools.passive_report        # what becomes of a player who does little
```

## Where the content is

Most of what a historian or teacher needs to check is in text files in `obc/data`. **Not all of
it:** some sentences the player reads are written in the program code, and are listed after the
table.

| File | What it holds |
| --- | --- |
| `realwar/1914-08.json` to `1918-11.json` | "In the real war", month by month: the general account, one for each country, atrocities, and how things stood |
| `realwar/prologue.json`, `realwar/ending.json` | The same for the July Crisis and for the end of the war |
| `letters/<country>.json` | The letters, and when each may be sent |
| `people.json` | The 14 people followed. They are invented composites, and labelled so in the game |
| `crisis.json` | The July Crisis: the steps, the choices and what they do |
| `decisions.json` | The decisions governments face during the war |
| `outcomes.json` | What the war really cost each country, for the comparison at the end |
| `briefings.json` | The introduction to each country on the first screen |
| `scripts/<country>.json` | What each computer power sets out to do, month by month |
| `countries.json`, `start_units.json`, `minors.json` | The countries and armies of 1914, and how the small countries behave |
| `map.txt`, `map_owners.txt`, `cities.json` | The map, its borders and its cities |
| `research.json`, `units.json`, `buildings.json` | What can be researched and built |
| `rules.json` | The numbers of the rules. These are game balance, not history |

Content entries carry a `"sources"` list and a `"review"` mark; some files have one for the whole
file. `"review": "unreviewed"` means that no person who knows the history has checked the entry. At
present that is every one. After checking an entry, and correcting it if need be, change the mark to
`"checked"`. The game plays the same either way and does not show the mark. Restart the server to
see a change, and run `pytest`: it finds many mistakes of form, but none of history.

`map.txt` and `map_owners.txt` are plain grids of letters, with no room for sources or a review
mark. To check them, open a game and compare the map with a historical atlas of July 1914: coasts,
mountains, borders, and where the cities lie. The letters for the countries are explained in
`countries.json` (`owner_letters`), and those for the land in `obc/engine/state.py`, at `terrain`.
Keep a note of the check yourself. `rules.json` has no sources or marks either.

**Text in the program code.** These sentences carry no sources and no review mark, but they too make
claims about the war, or put the claims of the data files into words. Read them as well:

| File | What the player reads from it |
| --- | --- |
| `obc/engine/judgement.py` | The verdict at the end: its labels, the levels of hunger, and the sentences that compare the game with the real war |
| `obc/engine/realwar.py` | The sentences on how this game differs from the real war ("In your game ... In reality ...") |
| `obc/engine/news.py`, `combat.py`, `actions.py` | News of fighting, battles and cities taken; why an order is refused |
| `obc/engine/naval.py`, `minors.py` | The blockade, submarines, the American entry; the small countries and the invasion of Belgium |
| `obc/engine/diplomacy.py`, `crisis.py`, `turn.py` | Declarations of war, alliances, offers, peace and the armistice |
| `obc/engine/homefront.py`, `economy.py`, `movement.py`, `research.py` | Hunger, strikes, mutiny, revolution, supply and research |
| `obc/bots/bot.py` | Why another government turns down an offer |
| `obc/server/view.py` | What a decision will lead to, in words |
| `obc/web/index.html`, `obc/web/js/*.js` | The screens, among them the crisis (`crisis.js`), the ending (`ending.js`) and how costly an attack will be (`selection.js`) |
| `obc/web/js/panels/*.js` | The panels, with what each policy, weapon, building and offer means |

## Known limitations

**"In the real war" is the first thing to check.** It rests heavily on general reference works, and
many statements on a single source. A historian should start with the figures for atrocities, and
then the explanations under "Why?", which are the least well supported.

**Doing nothing works too well.** This is the most serious fault for a game about why the war was so
hard to escape. We played each country three times (seeds 1 to 3) in each of these ways:

- With the real choices in July 1914 and then no orders at all: in 20 of 21 games the game's hidden
  ranking put the ending above what the computer achieved when it played the same country much as it
  was really led. Germany lost 570,000 to 710,000 men (really about 2 million)
  and its government stood. Britain was at war for 52 months and lost no one. Italy and the Ottoman
  Empire were never drawn in.
- Only digging in did as well, also 20 of 21, with fewer dead where there were any.
- Choosing restraint at every step in July 1914 prevented the war every time for Germany,
  Austria-Hungary and Russia. That was meant to be very hard.

- The player's allies pay for it, and the player is not told. With a passive Britain, France lost
  1.8 to 2.2 million men instead of 1.0 to 1.4 million.
- A passive Britain never sets the blockade, and Germany still goes hungry by 1917 or early 1918.
  The blockade does make it worse: with it, hunger came about a year earlier and killed 440,000 to
  660,000 people, against 150,000 to 330,000 without. But students should not take from the game
  that Germany would have starved in any case.

A teacher should not let students conclude that the real governments had only to sit still.

**The history is simplified.**

- The map is coarse. Kent is sea, Luxembourg belongs to Germany, Finland is missing, armies can walk
  across the Turkish straits, and Egypt is closed, so that there is no Suez front.
- Serbia is never overrun, as it really was in 1915. The small countries only dig in.
- 1918 is uneven. In some games Germany is still fighting in November, or Austria-Hungary survives.
- A Britain run by the computer can spend the whole war queued behind the French armies, without one
  man lost. It did so in all three games in which Germany got no orders, and in one of
  France's.
- "Men lost" counts some who would really have been wounded or captured.
- Some judgements are ours and open to dispute, such as how far each country is taken to be the
  aggressor in 1914 and how its hunger is graded.

**The program is unfinished.**

- One player only. There is nothing for a teacher to set up or follow.
- It has been tried in Google Chrome on a desktop computer only: not in Firefox or Safari, not on a
  Chromebook, tablet or phone.
- It has not been tested for accessibility: no screen reader, and no trial with people who have
  difficulty seeing or using a mouse. The map needs a mouse.
- Some descriptions of the rules on the screens are written into the browser code (`obc/web/js`). If
  the rules change, they must be changed by hand.

**Decisions waiting for the project's owner.**

- Should sitting still score badly, or only be hard to keep up and honestly described? Three
  proposals, none of them tried, are in the report on this measurement (`task-25-report.md` in
  `.superpowers/sdd/2026-12-24-over-by-christmas-poc`, a working folder that is not in the
  repository).
- Should the restraint of one power in July 1914 be enough to prevent the war?

Decided on 25 December 2026: the followed person in Damascus is to have diary pages for 1915 and 1916
that record the deportation of the Armenians, and the violence. As these pages are invented and their
subject is not, a historian should read them (`letters/ottoman.json`) with special care.

## For developers: skipping months

`POST /api/games/<id>/end-turn?fast=N` ends N months in a row, to reach a later part of the war
quickly. It is off by default and works only if the server is started with `OBC_DEBUG=1` set. The
player's country gets no orders in the months skipped.

The design is in `docs/superpowers/specs/2026-12-24-ww1-history-game-design.md`.
