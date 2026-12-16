# Evaluation

Run `python -m overscope.evaluate` in `backend/` to reproduce every number here. Seeds are fixed.

## Least-privileged permission (real data)

Microsoft's permission table marks the least privileged option for each API call. On the 1,809 mail, calendar,
files, people, chat and Teams calls where more than one permission works, Overscope's risk ranking picks
Microsoft's answer **83.7%** of the time. A random pick gets 39.7%.

- The formula uses Microsoft's own privilege levels as an input, plus read/write, reach and breadth.
- It has no fitted weights, but four hand-written variants were compared on these same calls. There is no held-out set.
- It is a one-call test. Tests check the many-call solver against brute force instead.

## Who still needs an app (simulated data)

Ten companies to train on, five to set the threshold, ten to report on. 36,261 snapshots of one person's access to
one app; "needed" means used at least once in the next 90 days.

| Method | Unneeded access found | Removals that were mistakes |
| --- | --- | --- |
| **Overscope (boosted trees)** | 73.6% | 1.4% |
| Same model, no colleague signals | 65.7% | 1.0% |
| Logistic regression | 63.2% | 1.1% |
| Unused for 30 days | 87.8% | 19.5% |
| Unused for 60 days | 75.4% | 8.9% |
| Unused for 90 days | 64.1% | 2.4% |
| Unused for 120 days | 54.1% | 1.3% |

I wrote the simulator, so this shows the method works when people stop using apps for the reasons I imagined
(trials, replaced tools, leavers, quarterly work). It does not show accuracy at a real company.

Each model has its own threshold, so the rows differ in both columns. Colleague signals barely change the ranking
(AUC 0.980 against 0.978).

## What didn't work

Google publishes no risk tier for most of its permissions. I tried learning risk from Microsoft's published levels and
applying it to Google's descriptions. On the 59 Google permissions that do have a tier, the AUC was 0.41, no better than
guessing. Overscope uses Google's tiers where they exist and a simple rule elsewhere, labelled "our estimate".
