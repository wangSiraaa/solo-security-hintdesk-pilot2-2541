# hintdesk — candidate-honest hint issuance

An offline hint station for a puzzle exhibition. A reader may take **two pages
per ticket**; each page must be *useful* (rule out at least one answer that was
still plausible) and the desk must never hand over the answer (at least **two**
distinct answers must remain). Two routes serve the same rules, a public receipt
carries a reader between stations, and an independent verifier replays the
receipt under each hypothesised truth.

```
hintdesk/
  content.py      immutable library: fields, alias groups, statements, pages, questions
  engine.py       THE public rules — one deterministic delivery map for every route
  receipts.py     public, tamper-evident transcript carried between stations
  booklet.py      route A: precompiled branches for an outside hint-giver (no question bank)
  desk.py         route B: inner office, live, honours only material it can redeem
  station.py      serves a reader; opens/continues receipts; keeps a hand-over ledger
  verify.py       independent replay under every hypothesis; cross-path agreement
  curator.py      intake (can a library back two useful pickups?) + round runner
  screen.py       screen permissions: frames from real records, audience boundary,
                  host grants, private-device slots, publish/withdraw/party read-back
  venue.py        two-zone 甲/乙 scenario wiring + runnable end-to-end demo
  projection.py   stable alias import path for the screen subsystem
  cli.py          admit / menu / round / verify / venue-demo
examples/      lantern.json, chain5.json, final_asym.json, twoways.json, venue.json
tests/         74 tests (content, engine, routes, verifier, acceptance, screen permissions)
known_issues/  alternate_admission.py (the 改发受理 check), receipt_after_withdrawal.py
```

Run the tests (no third-party deps; Python 3.10+):

```
python3 -m unittest discover -s tests -p 'test_*.py' -t tests
```

Run the restored changed-delivery admission check at the detached old start:

```
python3 known_issues/alternate_admission.py
```

Run the two-zone shared-screen acceptance demo (25 live checks; exits non-zero
on any failure) or its machine-readable report:

```
python3 examples/venue_demo.py
python3 -m hintdesk.cli venue-demo --json
```

Try the demo library:

```
python3 -m hintdesk.cli admit  examples/lantern.json
python3 -m hintdesk.cli round  examples/lantern.json --route booklet
python3 -m hintdesk.cli verify examples/lantern.json --choices "现场可能是谁？,灯在哪间屋亮过？"
```

## The rules, in one place

`Engine.delivery_map` partitions the still-consistent worlds by what a question
hands each of them, in one pass:

1. group worlds by the page their **primary** response draws;
2. hand a group its primary page only if it is **safe** (≥ 2 distinct answers
   survive) and, for a pickup, **useful** (strictly fewer distinct answers than
   before);
3. groups that cannot take their primary page are offered the question's
   truthful **substitute** pages, judged by the same rule → status `answered`;
4. whatever is left is `withdrawn`, with a reviewable reason (`over_reveal`,
   `useless`, or `no_material` when the page's material is gone).

A page whose *material* is withheld is never drawn. Final pages need only be
safe. Because page **content** is hashed (not page ids, not verbatim wording),
two different questions that put the same pages into a reader's hands produce
the *same receipt* and therefore replay to the same survivors.

## Candidate accounting — the honest alphabet

A candidate is a **distinct answer** (谜底). Only aliases (同义写法) collapse — they
denote one answer. Different answers are never pooled: if the menu, the drawable
pages, or how the desk refuses can tell them apart, they stay separate. So
"merging two aliases" genuinely removes an answer (see `chain5`), and any claim
of usefulness is measured against this count, not a label.

## Two routes

* **Route A — booklet.** `Booklet.compile(lib)` walks every reachable public
  state and memoises the exact step each truth receives. Shipped to an outside
  hint-giver who knows this round's truth but has *no question bank*: it can only
  replay compiled branches and raises `CannotFulfil(reason=...)` otherwise. It
  holds no engine or library at read time.
* **Route B — inner office.** No precompilation. Each request is resolved live
  from the receipt and the material it can still redeem. Material can be
  withheld; the ledger is part of the public round config, so replays match.

Both produce byte-identical receipts, so a ticket continues across stations
(route A at station 1, route B at station 2, or vice-versa) from the receipt
alone.

## Verification

`Verifier.replay(receipt)` holds no truth. It keeps only the worlds that
reproduce the **entire** record (wording, offered set, delivered content + text,
status, reason), and reports the surviving distinct answers. `replay_many`
groups receipts by `record_signature` (what the reader can tell apart,
independent of which question wording produced it) and asserts same-record
receipts share survivors — the "different paths, same record" case.

## Acceptance coverage

* two effective pickups on **both** routes (`test_acceptance`);
* an unservable round yields a reviewable reason (`too_few_answers`,
  `no_two_useful_pickups`, `menu_exhausted`, …);
* merging two aliases breaks the two-useful promise while the unmerged library
  admits it (`chain5`);
* the same final page is usable on one ticket's history but over-reveals on
  another, and is re-issued as a substitute (`final_asym`);
* two different questions form the same reader record (`twoways`);
* both stations can retrieve the pages they actually handed over (station
  ledger);
* the changed-delivery admission check (`known_issues/alternate_admission.py`
  and `test_screen_permissions.RestoredAlternateAdmission`): a first pickup that
  is delivered through a truthful substitute (`answered`) plus a real second
  pickup is admitted — intake and the live round share one witness search;
* the two-zone screen permission layer (`tests/test_screen_permissions.py`,
  21 tests) and the 25-check live demo (`hintdesk.venue.run_demo`).

## Two-zone screen permission (`hintdesk.screen`)

Two simultaneous Q&A sessions (activity zones **甲/A** and **乙/B**) share one
projection. The hint engine already delivers honest pages at the two stations;
the screen layer decides which of those real records may reach which screen.

* **Registration & ticketing.** `TicketDesk.register_zone` registers a
  `HintSheet` per zone (with the hint level promised at purchase,
  `promised_level=1` for "one useful hint", `2` for two pickups).
  `TicketDesk.plan` returns ordered `DisplayChoice`s built from the ticket's
  receipt history, the question's truthful substitute pages and the current
  material ledger; `TicketDesk.issue` drives a real office (or booklet) station
  and ingests the station ledger entry as a `Frame`.
* **Frames come from records.** `Frame.from_step` / `Frame.from_record` /
  `ScreenController.ingest_station` / `ingest_receipt` ground every frame in a
  page a station actually handed out. The screen payload contains only
  `frame_id` + verbatim text; ticket provenance stays in the audit log and
  party read-back, so a shared picture cannot carry another group's ticket.
* **Audience boundary.** `PrivacyBoundary.check(frame, scope)` replays each
  viewer's own receipt and intersects the surviving worlds with the frame's
  statements. If the frame plus **one** person's history leaves exactly one
  distinct answer, the verdict is `reveals_answer` and the frame is refused at
  that boundary (zero survivors is `contradicts_history`).
* **Authority & slots.** `HostRegistry` issues `HostGrant`s scoped to zones /
  screens / actions; `PrivateScreenPool.connect` validates an enrolled, paired
  device, matching zone, membership in the current `AudienceScope` and a free
  slot. A private screen only shows frames whose `source_ticket` matches the
  active lease; private-channel frames are rejected by public screens and vice
  versa.
* **Actions & read-back.** `ScreenController.select` walks an ordered choice
  list and publishes the first gate-legal frame (recording every rejection with
  its reason); `publish` / `withdraw` update the live screen and append
  `ScreenEvent`s; `party_readback(ticket_id, viewer)` returns only that party's
  frames/events and raises `not_party` for another ticket.

The scenario library `examples/venue.json` has five candidates `a…e`, truth
`d`, nested set pages (`BCD` / `CDE` / `CD` / `DE`) and two questions whose
substitute chains make the two required axes bite deterministically:

* **material-only axis** — the same 甲 question with only the broad `BCD`
  material arrived yields the real frame `范围：B、C、D`; once the finer `CD`
  material arrives it yields `范围：C、D`;
* **scope-only axis** — with one fixed ordered pool `[BCD, CDE, DE]`, a fresh
  乙 audience gets `BCD`; adding a viewer whose history already narrows to
  `{d,e}` makes `BCD` combine to the single answer `{d}`, so the controller
  skips it and publishes `CDE`.

The demo stages both permitted arrangements — a universal public version for
all groups (Route P) and 甲's finer hint on a validated independent device with
a separately legal shared frame for 乙 (Route D) — plus every permission denial
and the post-meeting read-back; the host sees the public and private pictures
differ live and the audit/read-back records preserve the difference afterwards.
Both issuance routes satisfy the same delivery promise
(`test_screen_permissions.BothRoutesSamePromise`).
