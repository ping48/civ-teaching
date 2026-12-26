# Over by Christmas

A strategy game about the First World War, played alone in a browser. You choose one of seven
countries (Germany, Austria-Hungary, the Ottoman Empire, France, Britain, Russia or Italy) and lead
it from the July Crisis of 1914 to November 1918. The computer runs the others. Letters come from
two invented people your country follows. When a month is over, a panel headed "In the real war"
says beside its results what really happened in it and why.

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
9. **This month** and **Letters**: what you ordered last month and what came of it, and who has
   written. The panel below, "In the real war", tells of the same month in reality. It never tells
   of the month you are playing, so that it does not give away what the real government decided.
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
much as it really did. They also play one whole game as each country through the server, and 21
games with a player who gives random orders.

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
| `realwar/1914-08.json` to `1918-11.json` | "In the real war" for each of the 52 months: the general account, one for each country, atrocities, and how things stood |
| `realwar/prologue.json`, `realwar/ending.json` | The same for the July Crisis, for how the war began, and for its end |
| `letters/<country>.json` | The 785 letters, diary pages and postcards, and when each may be sent |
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
| `obc/engine/judgement.py` | The verdict at the end: its labels, the levels of hunger, the sentences that compare the game with the real war, and the one on how the country fought beside others |
| `obc/engine/realwar.py` | The sentences on how this game differs from the real war ("In your game ... In reality ...") |
| `obc/engine/letters.py` | The news that a letter or an official notice has come, and where a letter was written ("at the front near ...") |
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

Two more things we found in the same games:

- The player's allies pay for it. With a passive Britain, France lost 1.8 to 2.2 million men instead
  of 1.0 to 1.4 million. The ending now says so in one plain sentence: in how many months the
  player's armies attacked, and how many men the countries fighting beside them lost. It does not
  change the ranking.
- A passive Britain never sets the blockade, and Germany still goes hungry by 1917 or early 1918.
  With a Britain that follows its script, blockade included, hunger came about a year earlier and
  killed 440,000 to 660,000 people, against 150,000 to 330,000. The blockade is not the only
  difference between these two sets of games: the scripted Britain also fights. So this does not
  measure what the blockade alone does, and students should not take from the game that Germany
  would have starved in any case.

A teacher should not let students conclude that the real governments had only to sit still.

**The history is simplified.**

- The map is coarse. Kent is sea, Luxembourg belongs to Germany, Finland is missing, armies can walk
  across the Turkish straits, and Egypt is closed, so that there is no Suez front.
- Serbia is never overrun, as it really was in 1915. The small countries only dig in.
- 1918 is uneven. In some games Germany is still fighting in November, or Austria-Hungary survives.
- A Britain run by the computer can spend the whole war without one man lost. It did so in all three
  games in which Germany got no orders, and in one of France's. The likely cause is that its armies
  stand queued behind the French ones. That is not proven: we looked closely at two of these four
  games.
- A soldier whose army is driven back with heavy losses every month can be silent for 6 to 10 months:
  there are not enough letters for that. In a country that stays neutral to the end, the letters run
  out between autumn 1916 and spring 1918. When we simulated this for each country, every person had
  a gap of 10 to 34 months. In a game we played as a neutral Italy, nothing came after August 1917.
- A decision that comes up later than it really did, because its conditions were not met before, can
  still be given away: the accounts of the months since then may say what the real government chose.
  General Diaz, for example, replaced Cadorna in November 1917, and that decision can wait until
  December. In three games played by the computer alone none of about 50 decisions came late.
- If the Ottoman Empire enters the war only in December 1915 or later, a diary page from Damascus
  still tells of the deportations of 1915. In that game they happened while the empire was neutral.
  The real government used the war as its cover.
- Rape is not named anywhere in the game. The texts say that women and girls were carried off, taken
  by force or sold. This is a deliberate limit for the age group, and the owner may change it.
- "Men lost" counts some who would really have been wounded or captured.
- Some judgements are ours and open to dispute, such as how far each country is taken to be the
  aggressor in 1914 (see the owner's decisions below) and how its hunger is graded.

**The program is unfinished.**

- One player only. There is nothing for a teacher to set up or follow.
- The computer powers see the whole map. There is no fog of war for them, only for the player.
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
- With which figure for German hunger deaths should the ending compare the game? It uses 530,000, the
  middle of the range from 300,000 to 763,000. The highest figure is disputed, and a study of 1928
  gives 424,000.
- Should the game keep a hidden figure for who is the aggressor? The choices in the July Crisis set
  it, a declaration of war later in the game raises it, and the player is never told. It does
  exactly one thing: a country at war whose figure is under 20 gains a little will at home each
  month. The design also describes an effect on neutral opinion; there is none in the program. With
  the real choices of July 1914 it comes out at about 70 for Germany, 50 for Austria-Hungary, 11 for
  Russia, and 0 for France, Britain and Serbia. As a view of who was responsible, that can be
  defended: it has been the main view among historians since Fritz Fischer, though Christopher
  Clark or Sean McMeekin would dispute it. As a model of support at home it is weak: in 1914 most
  Germans also believed that they were defending themselves. Either show the figure and explain it,
  or give every country the same sense of defence at the start.

**The diary pages from Damascus.** On 25 December 2026 the owner decided that the family in Damascus
should tell of the deportation of the Armenians in 1915 and 1916, and of the violence. The pages are
in `letters/ottoman.json`: four diary pages of Salma's for 1915 and 1916, one for a war that begins
late, a letter in which she says almost nothing, and one page of the soldier Yusuf's. An AI reviewer
has checked them twice against the documents they cite. Like all the history here, no human who knows
the subject has read them. The people and scenes in them are invented and the events are not, so they
need special care.

A historian of the genocide in Syria should settle:

- how helping the deported was forbidden and punished in Damascus, and from when
- whether convoys still crossed the city early in 1916
- whether destitute survivors from Harput reached Damascus, and not the Euphrates
- when and how the news of the killings on the Khabur came to the city
- whether girls were sold there openly: the page rests on one anonymous report of the time
- whether the balance between helpers, buyers and bystanders is fair
- whether what the Bryce documents tell at second hand holds against the testimony of survivors and
  Ottoman records, for they were published by a government at war

An Armenian reader should also be asked whether the survivors in these pages are people, or only
victims.

## For developers: skipping months

`POST /api/games/<id>/end-turn?fast=N` ends N months in a row, to reach a later part of the war
quickly. It is off by default and works only if the server is started with `OBC_DEBUG=1` set. The
player's country gets no orders in the months skipped.

The design is in `docs/superpowers/specs/2026-12-24-ww1-history-game-design.md`.
