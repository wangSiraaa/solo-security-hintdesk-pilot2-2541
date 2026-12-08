# hintdesk — candidate-honest hint issuance

An offline hint station for a puzzle exhibition. A reader may take **two pages
per ticket**; each page must be *useful* (rule out at least one answer that was
still plausible) and the desk must never hand over the answer (at least **two**
distinct answers must remain). Two routes serve the same rules, a public receipt
carries a reader between stations, and an independent verifier replays the
receipt under each hypothesised truth.

```
hintdesk/
  content.py     immutable library: fields, alias groups, statements, pages, questions
  engine.py      THE public rules — one deterministic delivery map for every route
  receipts.py    public, tamper-evident transcript carried between stations
  booklet.py     route A: precompiled branches for an outside hint-giver (no question bank)
  desk.py        route B: inner office, live, honours only material it can redeem
  station.py     serves a reader; opens/continues receipts; keeps a hand-over ledger
  verify.py      independent replay under every hypothesis; cross-path agreement
  curator.py     intake (can a library back two useful pickups?) + round runner
  audit.py       hash-chained append-only history (content-evidence vs duty events)
  publishing.py  出版审签: Version + MaterialScope, CuratorSide feasibility proof
                 (可办证明), signed Signoff, capacity-governed SigningDesk,
                 OperatorBadge (挂牌人)
  cabinet.py     外校柜机: Cabinet receives credentials, shelves / switches version /
                 locks withdrawn material, ReaderEndpoint, cross-machine CabinetFleet
  cli.py         admit / menu / round / verify
examples/        lantern.json, chain5.json, final_asym.json, twoways.json,
                 school_original.json (普通版 v1), school_supplement.json (替代首张 v2),
                 school_cabinet.py (the end-to-end school-cabinet rehearsal, Path A)
known_issues/    two executable gap rehearsals: alternate_admission.py,
                 receipt_after_withdrawal.py
tests/           78 tests (content, engine, routes, verifier, acceptance, publishing/cabinet)
```

Run the tests (no third-party deps; Python 3.10+):

```
python3 -m unittest discover -s tests -p 'test_*.py' -t tests
```

Run the two gap rehearsals (the package is `pip install -e .`-able, or set
`PYTHONPATH=.`):

```
python3 known_issues/alternate_admission.py        # VALID_ALTERNATE_REFUSED fixed
python3 known_issues/receipt_after_withdrawal.py   # PAST_DELIVERY_ERASED fixed
python3 examples/school_cabinet.py                 # 56-check Path A delivery rehearsal
```

The original task commit is preserved in a git worktree on branch
`original-task-2542` (`git worktree list`); the rehearsals were first run
there against the pristine code to reproduce both gaps.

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
  ledger).

## Publication sign-off and school cabinets (出版审签 / 外校书柜)

The narrative layer of the task maps one-to-one onto the modules above:

* **Version + material scope** — `publishing.Version` wraps one immutable
  `Library` (identity = puzzle id + `Library.digest` + version id);
  `publishing.MaterialScope` is the exact set of page *contents* a credential
  may carry.  A `Signoff` is signed over `(version, scope, proof, signer,
  shift, effective_after, …)`; an empty signer or empty/bad signature raises
  `SigningError` and a cabinet rejects the credential (`CabinetRejected`).
* **Curator proof (可办证明)** — `CuratorSide.issue(version)` runs
  `Curator.admit` plus real rounds on both routes and stores the actual
  pickup records.  The ordinary `school_original.json` is backed by
  `["spent","spent"]` (survivors 5→3→2); the substitute-first
  `school_supplement.json` is backed by `["answered","spent"]` with the same
  counts.  The proof is a hashed, tamper-evident document and can be issued
  under a material ledger to show a lawful in-window withdrawal's effect.
  `Curator.admit` now accepts a pair whose first/second delivery is a truthful
  substitute (`status="answered"`) — the `VALID_ALTERNATE_REFUSED` gap.
* **Past deliveries survive stock changes** — the engine grandfather the
  contents a recorded step itself delivered while *replaying that step*
  (residual filtering and `Verifier`); live decisions still use the current
  ledger.  Withdrawing `p_cde` after it was handed out leaves the receipt
  replaying to the same 3 survivors and lets the ticket continue to `p_de`
  (`receipt_after_withdrawal.py`).
* **Signing capacity and time gates** — `SigningDesk(Approver(...,
  capacity=1))` signs at most one new version per shift (a second sign raises
  `SigningCapacityError("approver_capacity_exhausted")`); `sign_full(...,
  effective_after=EVENING)` makes a compat edition switchable only after the
  evening tick.
* **External cabinet** — `cabinet.Cabinet` verifies the 挂牌人 `OperatorBadge`
  (signed, time-windowed, cabinet-bound, action-authorized; empty/forged/
  expired/wrong-cabinet/revoked badges raise `AuthorityError`), enforces
  `ReceivePolicy.allowed_versions` / `allowed_contents`, then `receive`
  really builds a restricted station whose office honours only the signed
  scope; `activate` switches versions (returning a structured
  `ApplyResult` with `gate_closed` / `scope_shortfall` and the missing
  range), and `lock_contents` locks withdrawn material.  Every action is an
  event in a hash-chained `AuditLog`; per-ticket `handed_over` history and
  `CabinetFleet.booklet_history` give reviewable cross-machine records.
* **Reader boundary** — `Cabinet.reader` (`ReaderEndpoint`) exposes only
  `open/menu/ask/pages_taken`; reader records carry content hashes and text,
  never page ids, the truth, statement keys, signatures, internal notes, or
  unselected alternative pages (asking for a page id raises `KeyError`).
* **Independent observations** — `AuditLog.content_changes()` /
  `duty_changes()` separate content-evidence events (shelve/activate/lock…)
  from handler-duty events (`handler_logged_in`/`handler_changed`); swapping
  the 挂牌人 appends one duty event and no content event.

### The two-school scheduling resolution

`examples/school_cabinet.py` hands over **Path A — capacity-scoped batch
shelving** (the route the task says is sufficient): the single on-duty sign
covers the two contents the pre-class class redeems; the reader collects
`p_cde` (answered) at `cab-new-pre` and `p_de` (spent) at the second machine
`cab-new-pre-2`; after the evening tick the old compat cabinet's v2 switch
returns `scope_shortfall` (clear 欠交, 5 missing contents) while the
transitionally retained v1 serves the evening reader both pages (clear 可领).
`tests/test_publishing.py` additionally verifies **Path B** — the centralized
full compat sign-off with the evening gate: activation is denied before the
gate and succeeds after it, while the pre-class school is served by the
still-valid transitional v1.
