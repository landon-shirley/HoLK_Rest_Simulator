# SM-1 pre-registration: the vendor drift world

Seasoned Manager track, stage 1 · Drafted 2026-12-07 by Claude for Landon · **Status: approved by Landon 2026-12-08 (all proposals P1-P10 and the pass bar as drafted).** Takes effect once D86 is in Spec.md.

Repo home: `sm1-prereg/sm1_preregistration.md`, with Spec.md decision row D86. (Note added 2026-12-09: this was drafted with a planned home in `docs/` and a draft row file `spec_d85_draft.md`. D85 was never the lead-time row; it is marked unused, and the lead-time terminology is D87.)

---

## 1. What SM-1 is, in one paragraph

Benchmark v2 asked: does Lighthouse beat the baseline when vendors are late at a steady 5% / 1%? It passed (D84). Real vendors are not steady. They slip, get worse, and then get fixed. SM-1 builds a world where vendors **drift** by Landon's ladder, and records the truth about every drift (the "answer key"). The baseline and the frozen Lighthouse v2 policy run in that world. SM-1 does **not** add Jake. Its job is to give SM-2 a frozen world and a reference score, so that when Jake joins in SM-2 we can tell exactly what he adds.

## 2. What does not change

- Benchmark v1 and Benchmark v2 stay frozen. Their seeds, worlds, fingerprints and results do not move (D9, D66, D83).
- The baseline is the D83 frozen baseline. The policy arm is the D83 frozen Lighthouse v2 policy (rules, two-rate prior 5%/1% weighted as 10 delivery days, late hedge on). Neither is re-tuned for drift. A drift-aware Lighthouse would be a new arm with its own pre-registration.
- Scoring is the v2 evaluator: adjusted profit over all 395 days, including the 30-day baseline settlement (D8, D20).
- The policy still sees 100% of its own deliveries' late status, as in v2 (D77 assumption). Partial logging (~78%) belongs to SM-2.
- Lateness is weather (D76): no arm can change a vendor's rate, and no arm is credited for one.

## 3. The drift world

### 3.1 What the code does today (verified 2026-12-07, main e09bcd4)

- 4 Moors vendors (`config/moors_menu_v2.yaml`): VND-01 Mon/Wed/Fri afternoon; VND-02 and VND-03 Mon-Sat morning; VND-04 Tue/Fri morning. Each has same-day late 5% and next-day miss 1%.
- `simulator/world.py` draws, for every vendor and every day, one random number for next-day miss and one for same-day late, each from its own named stream (`vendor_<id>_late_day<n>`, `vendor_<id>_same_day_late_day<n>`), and compares it with the rate. A same-day late can only happen on a delivery day that is not a next-day miss.
- These draws do not depend on whether anyone ordered. Rates can already be changed by date with scheduled events (`resolve(events, ...)`), but nothing changes a rate based on what happened before. Trigger-based drift needs new world code.
- Weather is good / average / bad (45% / 40% / 15%) and changes demand only.

### 3.2 Drift rule (Landon's ladder, with Claude's proposed readings marked **P#**)

Same-day late ladder, per vendor:

| Stage | How it starts | Same-day late rate | Answer-key flag |
| --- | --- | --- | --- |
| Base | Start of run, and after a reset | 5% | none |
| Yellow | 2 same-day lates within 7 days (**P1**: rolling 7 days) | 7.5%, then +2.5 points for each further same-day late, capped at 20% | yellow |
| Orange | More than 2 same-day lates within 7 days while yellow, in the vendor's 1st episode | 20% for a hold period (**P2**: 7 days), then the world resets the vendor to 5% | orange + lesson record |
| Red | Same as orange, in the vendor's 2nd episode | 20% for the hold period, then final reset to 5% | red + lesson record |
| Done | After red | 5% for the rest of the run, never drifts again ("acts of God only") | none |

Limits (Landon): cap 20%; at most 2 drift episodes per vendor per run; one vendor drifting at a time; vendors are never switched; no clock windows; nobody talks to vendors.

Next-day miss flags, per vendor: 1 in 7 days = yellow; another within 30 days = orange; 2 in 7 days = red. **P3**: these are answer-key flags only; the next-day miss rate stays 1% (Landon's ladder gives no rate change for next-day misses).

Proposed readings that fill gaps in the ladder:

- **P1. "A week" = a rolling 7 days**, counted only from lates since the vendor's last stage change.
- **P2. Orange and red hold 20% for 7 days**, then reset. (The ladder says "20%, world resets vendor" but not how long 20% lasts.)
- **P3. Next-day misses get flags, not drift** (above).
- **P4. No spontaneous recovery from yellow.** A yellow vendor stays elevated until it reaches orange/red or the run ends.
- **P5. One vendor at a time means the others are blocked, not queued.** While one vendor is in an episode, another vendor's 2-lates-in-7-days does not start an episode and is not carried forward.
- **P6. Drift counts scheduled deliveries, not orders.** A late counts on every scheduled delivery day, whether or not the restaurant ordered. This is required, not a choice: AGENTS.md says the world is generated in full before any policy runs, so the world can't depend on what a policy ordered.
- **P7. Drift runs all 395 days**, settlement included. Both arms share the same world, so this is fair either way.

### 3.3 How drift is built (same dice, new threshold)

Drift does not add new random draws. It reuses each day's existing same-day late draw and only changes the rate it is compared with. Two consequences, both to be tested:

1. With drift switched off, the world is bit-identical to the Moors v2 world on the same seed. Benchmark v2 fingerprints must not change.
2. "Drift world vs flat world" on the same seed differs only where drift raised the rate, so the cost of drift can be measured cleanly (common random numbers).

Because "one vendor at a time" links vendors together, the drift pass walks day by day across all vendors, after the existing per-vendor draws.

### 3.4 Storm variant (Landon's Decision 2, run second)

- **SM-1a (primary): no storm rule.** Weather affects demand only, as today.
- **SM-1c (secondary, descriptive): storms raise lateness and are forgiven.** On bad-weather days every vendor's same-day late rate is doubled (**P8**: 2x, Landon's example). **P9**: every late on a bad-weather day is excused from the drift count, not only the extra ones, because the reason is forgiveness: people excuse lateness when safety is involved. Storm lates still cause shortages; they just don't go on the vendor's record.
- **P11 (clarified by Landon 2026-12-09, before freeze, after development-seed runs only):** in SM-1c the 2x storm multiplier applies after the 20% ladder cap, so a vendor at 20% is at 40% on bad-weather days. SM-1c is descriptive only.

## 4. The answer key and lesson records

The world writes a table the policies can never see (new table, e.g. `world_vendor_drift`): day, vendor, stage, rate in force, flag colour, trigger (which lates caused it), episode number, and reset day. A test checks that no observation contains any of it.

Each orange or red event also writes a **lesson record**: a short, factual teaching case (vendor, dates of the lates that led up to it, the rate path, days spent at each stage, what each arm's stockouts and waste were for that vendor's items during the episode). This is the ADR-001 orange-flag addition (inform-only plus lesson record). In SM-1 nobody acts on the flags; the records exist so SM-2 can score Jake against the truth and so Landon has real cases to teach from.

## 5. Arms and runs

All runs use the same seeds, paired by seed.

| Run | World | Arms | Purpose |
| --- | --- | --- | --- |
| A/A | Drift (SM-1a) | baseline, baseline copy, baseline at 32% buffer | Must pass before anything else (D10, D39, D58) |
| H-SM1 | Drift (SM-1a) | baseline, Lighthouse v2 | The one pre-registered test |
| Ablation | Drift (SM-1a) | Lighthouse v2 with late hedge off | Descriptive: how much of any gain is hedging (as D77) |
| Flat reference | Drift off | baseline, Lighthouse v2 | Descriptive: what drift costs each arm |
| Storm | SM-1c | baseline, Lighthouse v2 | Descriptive: effect of forgiven storm lates |

## 6. Hypothesis and test

**H-SM1.** In the SM-1a drift world, the frozen Lighthouse v2 policy earns higher mean adjusted profit than the frozen baseline across 30 paired seeds.

**Pass rule (same as D6/D77):** two-sided 95% paired t-interval on per-seed differences (Lighthouse v2 minus baseline). Passes only if the lower bound is above zero **and** the mean improvement is at least 0.5% of mean baseline revenue.

H-SM1 is run once, after the freeze and after the A/A passes. A failure is a result and stands (D11).

## 7. Descriptive measures (reported, do not affect pass/fail)

- Cost of drift per arm: drift-world profit minus flat-world profit, same seed. Also lost sales, waste, stockouts.
- Hedge share: Lighthouse v2 minus the hedge-off ablation, in the drift world.
- Answer-key summary: episodes, yellow/orange/red counts, days at each stage, extra lates caused by drift, per vendor.
- During-episode results: each arm's stockouts and lost sales on the drifting vendor's items, inside versus outside episodes.
- How fast Lighthouse v2's late-rate estimate moves during an episode (its estimate is a lifetime average with a weight-10 prior, so it is expected to react slowly).
- Storm variant: the same measures for SM-1c against SM-1a.

## 8. Seeds

- **Benchmark seeds (proposed, P10): 9061-9090**, a fixed contiguous block chosen without looking at outcomes, inside the reserved 9000-9999 range (D15) and outside v1 (9001-9030) and v2 (9031-9060). Runs select it with something like `--benchmark sm1`; no other reserved seed can be run with it.
- **Development seeds: 1001-1030** for building and checking the drift world. Reusing them is fine because their v2 results are already known, which makes the flat-vs-drift comparison easy to sanity-check.

## 9. Order of work

1. Done 2026-12-08: Landon approved section 12. Landon records the decision row in Spec.md (Landon edits Spec.md himself).
2. Build the drift pass, answer key, lesson records and `--benchmark sm1` selector on development seeds only.
3. Checks before freeze, on development seeds: drift-off world equals the v2 world (fingerprints unchanged); no drift data in any observation; drift actually happens (episode counts reported); full fast suite passes.
4. Landon freezes SM-1 (a tag such as `sm1-v1`) and pins the environment the same way as D83.
5. A/A on 9061-9090. If it fails, stop and diagnose; do not run H-SM1.
6. H-SM1 plus the descriptive runs, once.
7. Report and record (Spec row, report file), like D84.

## 10. Running it (logistics)

- Rough size: about 90 runs for the A/A and about 210 for H-SM1 plus the descriptive runs. At about 6 minutes per run (measured for v2) that is roughly 9 and 21 CPU-hours. (Inference from v2 timings; drift does not change the per-day work much.)
- The repo is private again, so Actions runners have 2 CPUs; the first v2 A/A timed out on exactly that (350-minute limit). Plan: shard by seed across matrix jobs (for example 10 jobs of 3 seeds each), each job uploads its own results, and a final job combines them. The pass rule is computed only on the combined 30 seeds.
- Private-repo Actions minutes are limited by plan. Whether this fits Landon's monthly allowance is **UNVERIFIED**; flipping public for the runs, as for v2, is the other option.

## 11. Rule change this needs

D13 says the world has "no vendor learning" and "vendor performance has no memory". The drift world breaks that on purpose. The decision row must say D13 still holds for Benchmark v1 and v2, and that SM-track worlds are the stated exception.

## 12. Decisions (approved by Landon 2026-12-08, all as proposed)

1. **P1** "A week" = rolling 7 days.
2. **P2** Orange and red hold 20% for 7 days before reset.
3. **P3** Next-day misses get flags only; their rate stays 1%.
4. **P4** No spontaneous recovery from yellow.
5. **P5** One vendor at a time: others are blocked, not queued.
6. **P7** Drift runs all 395 days.
7. **P8/P9** Storm variant: 2x late odds on bad-weather days, and all bad-weather lates are excused from the drift count.
8. **P10** Benchmark seeds 9061-9090.
9. H-SM1 uses the same 0.5%-of-revenue bar as v1 and v2.
10. **P11** SM-1c storm doubling applies after the 20% cap (clarified 2026-12-09).

## 13. Evidence notes

**Verified (read in the repo today):** vendor list, schedules and rates; how world.py draws lateness; that draws don't depend on orders; weather probabilities; D13 wording; no SM-track text exists in Spec.md yet; D83 frozen arms.

**Inference:** run sizes and CPU-hours (from v2 timings); that drift-off can be made bit-identical to v2 (follows from reusing the same draws, must be proven by test).

**Claude's rough model, not the simulator (labelled speculation until the dev-seed check):** a quick stand-alone simulation of the ladder with proposals P1-P5, the 4 Moors schedules and Sundays closed, 2,000 runs: about 2.6 drift episodes per run (0 to 5), about 1.5 orange and 0.6 red per run; first yellow around day 40 (90% by day 130); yellow lasts about 61 days before orange/red; about 62 same-day lates per run, roughly 15 more than with no drift. Step 3 of section 9 replaces this with real numbers.

**Prediction, written before any data (speculation):** H-SM1 probably passes, because drift raises the value of hedging. But Lighthouse v2's estimate is a lifetime average, so it should react slowly inside an episode. That slow reaction is the gap Jake's "pad until resolved" rule targets in SM-2.

**Unknown:** Actions minute allowance; whether the ladder produces too much or too little drift in the real world model.

## 14. Teaching notes (why each piece exists)

- **Pre-registration:** writing the test down before running it stops us from picking the test that happens to look good afterwards.
- **Paired seeds:** both arms face the identical world on each seed, so the difference is the policy, not luck.
- **A/A first:** running the baseline against itself proves the machinery is fair (must be exactly $0) and tells us the smallest gain 30 seeds can detect.
- **Frozen arms:** if we tweaked Lighthouse after seeing the drift world, we'd be grading our own homework.
- **Answer key:** the world knows the truth about every drift. Later we can score anyone's warning (Jake's, a policy's) against what really happened, which is the core of OAVP.
- **Common random numbers:** reusing the same dice with a new threshold means "drift vs no drift" isolates drift alone.
