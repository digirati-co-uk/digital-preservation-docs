# RFC 012, decision D4: what is good enough without a patched Fedora?

*A proposal for decision D4 in [RFC 012](../012-fedora-commit-time.md), 23 December 2026. **Tom and Brian have [agreed the targets](https://github.com/digirati-co-uk/digital-preservation-docs/pull/113#issuecomment-7991651867)**, before the baseline import on dev. Still open: the largest group Leeds expects, and whether the risky window is accepted.*

## The proposal

**Judge speed and risk separately.** Larger caches (C1) and [#592](https://github.com/digirati-co-uk/digital-preservation/pull/592) can make imports faster, but neither shortens the window in which a Fedora failure leaves a group needing manual repair. A fast enough result shouldn't settle the question about risk.

| | Good enough without a patch, if | Today |
|---|---|---|
| **1. Speed** | For the test import, the commit returns **within 10 minutes** of the last file reaching S3 | About 16 minutes on Fedora 7.1.0, 20 on 6.5.1 |
| **2. Saving the result** | The job's result is saved **within 1 minute** of the commit returning | About 12 minutes. #592 should fix this |
| **3. Small updates** | A 50-file update to that group commits **within 1 minute** | About 4 seconds in a local test. Not timed on dev |
| **4. Size** | 1 to 3 hold for **the largest group Leeds expects**, not only for the test import | Not known |
| **5. Memory** | Peak Fedora heap stays **under 75%** of its maximum with the larger caches | Not measured |
| **6. Risk** | Digirati and Leeds **accept the window** at that largest size, with the conditions below | About 3 minutes for the test import |

The test import is the one already used on dev: about 2,800 files and 38.7 GB. The 7.1.0 figures are from 10 December 2026, in the [staging capacity note](https://github.com/digirati-co-uk/digital-preservation/blob/main/docs/internals/fedora-staging-capacity.md). The 6.5.1 figures are in section 2 of the RFC.

**These numbers are judgements,** agreed before the baseline so that the results don't influence them.

## Why 10 minutes

- **It measures only what this work can change.** Writing the files, checksumming them and uploading them took about 25 minutes, and depends mostly on bytes. The caches and the patch don't touch that.
- **Moving and checking the files should be most of an import.** Ten minutes on top of 25 is a bit over a quarter of the total.
- **It is a real test for the caches.** In the local test, larger caches cut the time spent on events by 60%, and didn't change the final storage steps. If dev behaves the same way, the result would be 8 to 10 minutes. It could go either way.

**At this size, speed alone is a weak reason to patch.** With #592, the test import should take about 40 minutes. Meeting the target makes that about 35, and removing the extra time completely would only make it about 25. The stronger reasons are larger groups and the risky window.

## Why size matters most

The extra time grows with the square of the number of files. Scaling today's figures up, by arithmetic and not measurement (in the local test, growth from 2,000 to 2,800 files was slower than a square, so these may be too high):

| Files in a new group | Extra time today | If the 10-minute target is met | Risky window |
|---|---|---|---|
| 2,800 | 16 min | 10 min | 3 min |
| 4,000 | 33 min | 20 min | 7 min |
| 5,000 | 51 min | 32 min | 10 min |
| 10,000 | 3 h 24 min | 2 h 8 min | 42 min |

So passing at 2,800 files says little about 10,000. By about 5,000 files the whole commit takes around an hour, which is also as long as the importer will wait to find out what happened if its connection breaks during a commit.

**Question for Leeds: what is the largest number of files you expect in one group, and how often?** If the answer is much above 3,000, the targets probably can't be met without a patch or a fix from upstream.

## The risky window

For the test import it was 3 minutes 17 seconds, on Fedora 6.5.1. Only a patch shortens it: PR 154, or the [one-method fix](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1) for this window alone.

**How likely is it?** If Fedora stopped unexpectedly once a month, at a random moment, the chance of hitting the window during one such import would be about 1 in 13,000. That is only an illustration: the monthly rate is made up, and a very large commit may itself make a failure more likely.

**Proposed conditions for accepting it:**
- Fedora isn't deployed or restarted while an import is running.
- The [#459](https://github.com/digirati-co-uk/digital-preservation/issues/459) check has been shown to detect the problem.
- The repair in the [wedged Archival Group runbook](https://github.com/digirati-co-uk/digital-preservation/blob/main/docs/internals/wedged-archival-group.md) has been rehearsed, and someone is named to do it.
- The window is under 5 minutes at the largest size Leeds expects.

## What each result would mean

| Result | Next step |
|---|---|
| Everything passes | Don't patch. Wait for upstream, and look again if group sizes grow |
| Speed fails, risk accepted | Use C4's timings to decide whether the time saved is worth running a patched Fedora (D1) |
| Speed passes, risk not accepted | The case for patching is reliability. Compare [ocfl-java PR 154](https://github.com/OCFL/ocfl-java/pull/154) with the [one-method fix](https://github.com/digirati-co-uk/fcrepo-storage-ocfl/pull/1), which shortens only the window |
| Memory fails | Choose smaller caches and measure again before deciding |

## How to measure it

1. Deploy #592 first, so the old read-back isn't in the baseline.
2. Turn on `DEBUG` for `org.fcrepo.kernel`, to see where each phase starts and ends.
3. Import the same deposit to a new path each time, with nothing else importing.
4. Run it **twice** with the default caches, then twice with larger ones. Earlier runs differed by several minutes, so one run each isn't enough. Allow about 40 minutes a run.
5. After each import, make a 50-file update to the group and time it.
6. Record heap use throughout.
7. If Leeds expect groups much larger than 2,800 files, add one import at that size. Small files will do, because the extra time depends on the number of files.

## Agreed, and still open

- **Agreed:** 10 minutes for speed, and 5 minutes for the window.
- **Open, for Leeds:** the largest group they expect. By the scaling above, the window reaches 5 minutes at about 3,500 files.
- **Open, for Digirati and Leeds:** whether to accept the window, on the conditions above.
