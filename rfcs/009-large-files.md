# RFC 009: Preserving files larger than 5 GB

**Status: draft for discussion.** This paper proposes how the platform should accept, preserve and
export individual files larger than 5 GB, which it cannot handle today. It covers the platform
changes and an operator route that works without any UI work. A UI for large uploads is left for
later.

The three decisions it asked for were made on 23 November 2026, and are recorded where they arise:
A in section 1, B in section 2 and C in section 4.

Amended on 3 December 2026, after the first build and the 10 GB validation on dev: a declared
digest must agree with S3's own whole-object SHA-256 when an object has both (section 1), and
section 3 records how the copy's label was built.

**Progress (3 December 2026):** the validation in section 5 was done on dev with a 10 GB file, and
its results are at the end of that section. The multipart copy in section 3 is built
([#512](https://github.com/digirati-co-uk/digital-preservation/pull/512)), and so is the first half
of change 1, ignoring a composite checksum
([#524](https://github.com/digirati-co-uk/digital-preservation/pull/524)). The declared digest in
S3 metadata, the rest of change 1, is built too
([#527](https://github.com/digirati-co-uk/digital-preservation/pull/527)), and so is decision C
([#529](https://github.com/digirati-co-uk/digital-preservation/pull/529)). Decision B is approved
([#528](https://github.com/digirati-co-uk/digital-preservation/pull/528)) and reaches `main` through
[#530](https://github.com/digirati-co-uk/digital-preservation/pull/530). Section 3a waits on the
largest deposit Leeds expects a caller to send. The work is tracked in
[#492](https://github.com/digirati-co-uk/digital-preservation/issues/492).

**Open question (3 December 2026):** when S3 has a whole-file SHA-256 *and* a declared one, and they
disagree, section 1 has the declaration ignored. Every other pair of digests must agree, and a
disagreement here is a depositor's statement contradicting what arrived, so it may be better to stop
the deposit. Changing it means changing section 1 first
([#527 review](https://github.com/digirati-co-uk/digital-preservation/pull/527)).

## The situation

A depositor has a deposit with three 10 GB files in it, and some much smaller ones. The small files
are no problem. The three large ones cannot be preserved today.

This is no longer a hypothetical deposit. A thesis can arrive with its research data, and a
research dataset can easily include a file of this size.

The 5 GB line comes from S3, not from us:

- A single `PutObject` is limited to 5 GB, so anything larger has to be uploaded as a **multipart
  upload**, in parts.
- A single `CopyObject` is also limited to 5 GB. Copying anything larger needs a multipart copy.
- For a multipart upload, S3 cannot store a SHA-256 of the whole file. Full-object checksums on
  multipart uploads are only available for the CRC algorithms. For SHA-256, S3 only stores a
  *composite* checksum: a checksum of the part checksums, which is not the SHA-256 of the file
  ([S3: checking object integrity](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html),
  the table under "Multipart uploads").

That third point is the one that matters. The platform treats an S3 object's SHA-256 checksum
attribute as the SHA-256 of the file, everywhere:

- when it reads the deposit's files, the S3 checksum becomes the file's digest;
- the UI upload asks S3 for a SHA-256 and compares it with the one the browser computed;
- export copies each file and checks the SHA-256 S3 returns against the one in the OCFL inventory;
- content download ([RFC 011](011-content-download.md))
  copies a file for a user in the same way, with the same check.

Above 5 GB, that assumption cannot hold, whatever tool uploads the file.

## How the platform establishes a file's digest today

Before preserving, the diff gathers every SHA-256 it can find for each file and requires exactly
one: none, or two that disagree, and the file is refused. The sources are:

| Source | Where it comes from |
|---|---|
| The deposit file's S3 checksum | Set by S3 when the upload asked for SHA-256 (the UI always does) |
| A BagIt `manifest-sha256.txt` | Supplied by the depositor; ignored for a file modified after the manifest was written |
| The file's METS fixity | From a supplied METS (Archivematica, Goobi, EPrints), or written by the platform: the pipeline records Siegfried's SHA-256 here |

At import, the Storage API streams the file from S3 into Fedora with the agreed digest, and Fedora
computes its own. A mismatch fails the import. **That is a genuine end-to-end check**: the bytes
preserved are the bytes the agreed digest describes.

## What breaks above 5 GB

| Step | Today | Above 5 GB |
|---|---|---|
| Upload through the UI | Limit 2 GB; the browser reads the whole file into memory to hash it | Not possible |
| Upload directly to S3 | Works | Works, but the object has only a composite SHA-256, or none |
| Reading the deposit | S3 SHA-256 taken as the file's digest | A composite value is not a file digest. How the current code handles one is untested: it may fail to parse, or be read as a wrong digest that conflicts with every real one |
| Pipeline, deposit in a caller's own bucket | The deposit is copied to scratch disk for the job, up to 2 GB by default ([#410](https://github.com/digirati-co-uk/digital-preservation/issues/410)) | Refused: the deposit is over the limit. A deposit in the platform's own bucket is read through a mount and has no such limit |
| Virus scan | A file ClamAV cannot scan is recorded as `Not scanned` (since v1.3.2) | ClamAV cannot scan any file over 2 GB, at any setting. See section 4 |
| Import | Streams from S3 into Fedora, which verifies the digest | Should work, but no single file over 5 GB is known to have been imported |
| Export | One `CopyObject` per file, verified against the SHA-256 S3 returns | `CopyObject` fails over 5 GB, and a multipart copy returns no whole-file SHA-256 to verify against |
| Download (RFC 011) | The same copy and check as export, into the downloads bucket | The same failure |

## Proposal

### 1. Separate *declared* digests from *observed* ones

The diff's rule — exactly one agreed SHA-256 per file — stays. What changes is where a digest may
come from, and naming the two kinds:

- A **declared** digest comes from the depositor: a checksum computed where the file lives before
  upload, a BagIt manifest, or a supplied METS.
- An **observed** digest is computed by the platform from its own copy: S3's whole-object SHA-256
  for a single-part upload, the pipeline's Siegfried hash, and Fedora's own at import.

Two concrete changes follow:

- **A composite checksum is no digest at all**, not a wrong one. The deposit reader checks the
  object's checksum type and ignores a composite SHA-256, instead of trying to read it as a file
  digest.
- **A declared digest can travel with the object**, as S3 user metadata written when the upload
  starts: `x-amz-meta-sha256`. The deposit reader treats it as the file's deposit digest when the
  object has no whole-object SHA-256. S3 does not verify user metadata, and does not need to: it is
  a declaration, which the pipeline's observed hash then corroborates, and which Fedora checks once
  more against the bytes at import.
- **When the object has both, they must agree** (amended 3 December 2026). An object can carry a
  whole-object SHA-256 from S3 and a declared one in its metadata: a single-part upload made with
  both `--checksum-algorithm SHA256` and `--metadata sha256=<hex>`, for example. The deposit reader
  keeps both. If they differ, the file that reached S3 is not the file the depositor declared, and
  the deposit stops at the diff with a message naming the file and both digests. The first version
  of this RFC had the reader use S3's digest and ignore the declaration, which hid the one
  disagreement most worth seeing.

Every SHA-256 the platform holds about a file has to agree, with no exceptions. A declared digest
that S3's own digest or the pipeline contradicts stops the deposit at the diff, exactly as a
mismatch does today.

**Decision A: metadata** (decided 23 November 2026). The alternative was an object tag. Metadata
can only be set when the object is written. A tag can be added afterwards without rewriting the
object, which is how AWS's own large-file example stores a full-object SHA-256. Metadata it is,
because a declaration should be made by whoever uploads the file, at the time they upload it.

### 2. An operator route, before any UI work

With change 1 in place, a deposit like the example can be preserved like this:

1. Create the deposit as usual, and upload the small files however you like.
2. Upload each large file directly to the deposit's `objects/` folder with the AWS CLI. Either:
   - declare its SHA-256 in metadata (`--metadata sha256=<hex>`); or
   - upload with no checksum options at all, and include a BagIt `manifest-sha256.txt` covering
     the large files. This needs no new code.
3. Run the pipeline. It adds the files to the METS with Siegfried's SHA-256, which must agree with
   the declared digest.
4. Create the diff and preserve.

The BagIt variant may already work today. An upload with no checksum options gets S3's default
CRC64 checksum, so it has no SHA-256 for the deposit reader to misread. Trying that first is part
of the validation below.

**Decision B: a declared digest is not required, at any size, but its absence is recorded and
shown** (decided 23 November 2026). The question was whether to require one above some size,
rather than accept the pipeline's observed hash alone. The answer is no:

- A size is the wrong place for the line. The gap is any file uploaded directly to S3 without a
  checksum, large or small. A rule at 5 GB would refuse a 5.1 GB file and accept a 4.9 GB one with
  the same weakness.
- The pipeline-only route already exists for files of any size, and the nightly e2e suite
  exercises it.
- What a declared digest adds is narrower than it looks. S3's default checksum already protects
  the upload in transit, so the pipeline's hash shows the file is what reached S3. A declared
  digest also shows it is what left the depositor's disk. That is the depositor's assurance to
  give, not the platform's to demand.

So the platform records which digests a file had when it was preserved, declared or only observed,
and shows that on the deposit and in the import job. An institution can then make a declared digest
its own policy for its own depositors, a script that deposits theses for example, without the
platform refusing anything.

### 3. Multipart copy, for export and download

The platform copies a preserved file out of the repository in two places: export, into a deposit,
and download, into the downloads bucket (RFC 011). Both must use a multipart copy
(`UploadPartCopy`, or the SDK's transfer utility) for objects over 5 GB. A multipart copy returns
no whole-file SHA-256, so verification has to change. The proposal, for both:

- copy with a multipart copy;
- then verify by streaming the copy and hashing it, comparing against the OCFL inventory's digest;
- label the copy with its digest, as `x-amz-meta-sha256` (change 1). An exported deposit's files
  then carry a usable digest when the deposit comes back for a new version.

As built (3 December 2026), the label is written first and checked afterwards, because S3 metadata
can only be set as an object is written:

- the copy is written with the expected digest, and with `x-amz-meta-sha256-source:
  platform-verified-copy` beside it, which marks the label as the platform's own and not a
  depositor's declaration;
- the read-back then confirms it. A copy that reads back with a different digest is deleted, for
  an export as for a download, so no file is left labelled with a digest it does not have.

Re-reading 10 GB costs time. It is only needed above 5 GB, where it is the only check available.
For a download it adds to the wait before the link is ready, which RFC 011 already allows for: the
user asks, and comes back.

### 3a. The pipeline's scratch copy

A deposit in a caller's own bucket is copied to the pipeline's scratch disk before the tools run,
and refused if the whole deposit is larger than `ScratchCopyMaxBytes`, 2 GB by default. So today
the pipeline will not run on a caller's deposit with a large file in it. Raising the limit is a
matter of disk on the pipeline host, and of copying time. It should be sized from the largest
deposit a caller expects to send, which for eTheses with research data is a question for Leeds.

### 4. Virus scanning: say what wasn't scanned

ClamAV cannot scan a single file over 2 GB. Its own configuration documentation says so: "Technical
design limitations prevent ClamAV from scanning files greater than 2 GB". No setting changes that,
so every file this RFC is about will go unscanned by the pipeline.

The fix for [#371](https://github.com/digirati-co-uk/digital-preservation/issues/371), released in
v1.3.2, makes that visible. With `AlertExceedsMax` on, ClamAV reports such a file as
`Heuristics.Limits.Exceeded.MaxFileSize`, and the platform records a third PREMIS outcome,
`Not scanned`, instead of `Pass`. Tested locally with ClamAV 1.5.4, the version in the pipeline
image: files of 2.5 GB, 4.1 GB and 5 GB were each refused at once, without being read.

"Too big to scan" can start below 2 GB. ClamAV also stops any scan that runs past `MaxScanTime`,
and reports that as not scanned too. Locally, on one CPU, ClamAV scanned at about 15–25 MB/s:

- a 1.9 GB file took 80–119 seconds;
- four 600 MB files, scanned in parallel as the pipeline does, each took longer than two minutes.

`MaxScanTime` was 2 minutes, and v1.3.2 raised it to 30. Several large files scanned together can
still run past it. The point for this RFC is that *not scanned* is a normal outcome for large
files, whatever its cause, and the platform should treat it as one.

For a file ClamAV can't scan, the options are:

- **Record it, and make it visible.** This is the proposal: the outcome is `Not scanned` with the
  reason, and preservation can go ahead.
- **Unpack container formats.** A zip, tar or disk image over 2 GB could be unpacked and its members
  scanned one by one. ClamAV already does this for archives within its limits. Above them, it would
  need our own unpacking step. This is worth doing only once such deposits arrive.
- **Use a scanner without the 2 GB limit**, for example AWS's malware scanning for S3. Its size
  limits, its cost, and how its result would be recorded as PREMIS provenance would all need
  checking first.
- **Not viable: scanning the file in chunks.** ClamAV identifies a file's type and parses its
  format, and a chunk has neither. A signature that crosses a chunk boundary would be missed. A clean
  result from chunks would claim less than `Pass` means.

A later scan event supersedes an earlier one. So a file recorded `Not scanned` today can be scanned
again if a better option arrives, and the new outcome becomes its current status.

**Decision C: a confirmation in the UI, and no flag on the API** (decided 23 November 2026). The
question was whether preserving a file with a `Not scanned` outcome needs an explicit
acknowledgement. A result that is recorded but never looked at is how #371 went unnoticed.

- **In the UI, yes.** The deposit shows which files were not scanned, and the person preserving it
  confirms that they have seen that. This is a prompt, not a control: the UI calls the same API as
  everyone else.
- **On the API, no.** A flag on the preserve request would be set to true once by whoever wrote the
  script, and mean nothing after that. The API tells the caller all the same: the diff and the
  import job list the files that were not scanned. A caller that cares can check, and nothing
  is refused.

### 5. Validate on dev before promising anything

Before this is offered to depositors, one 10 GB file goes through every step on dev:

1. The BagIt variant of the operator route, with today's code.
2. The same with change 1 in place, using declared metadata.
3. Pipeline: the time for three such files. For a deposit in the platform's bucket the pipeline
   reads files through an S3 mount, so it needs no local copy, but Siegfried hashes every byte
   through it. The virus scan should record each file as *not scanned*.
4. Import: the Fedora PUT and transaction commit at this size, and the OCFL write to S3. A commit
   that ran for 22 minutes has completed on dev
   ([RFC 010](https://github.com/digirati-co-uk/digital-preservation-docs/pull/67)), but not with
   a single file of this size.
5. Export of the preserved file, then a new version built from that export.
6. Download of the preserved file (RFC 011).

#### Results on dev (3 December 2026)

One 10 GiB file of random data went through every step, on dev's `main` with the multipart copy
([#512](https://github.com/digirati-co-uk/digital-preservation/pull/512)) in place. The full record
is on [#492](https://github.com/digirati-co-uk/digital-preservation/issues/492#issuecomment-7376566559).

| Step | Result |
|---|---|
| 1. BagIt variant, today's code | **Works, with no new code.** A plain `aws s3 cp` gave the object a full-object CRC64 and no SHA-256; Add to METS took the digest from `manifest-sha256.txt` |
| 2. Declared digest in metadata | Not tested: change 1's second half is not built |
| 3. Pipeline | About 2 minutes 16 seconds for the 10 GB file (Siegfried at about 80 MB/s through the mount). Siegfried's SHA-256 agreed with the manifest. The virus scan recorded **Not scanned**, as expected |
| 4. Import | The `PUT` to Fedora took 161 seconds (about 67 MB/s), the commit 44 seconds. Reading the stored object back found every byte matching its inventory |
| 5. Export, then a new version | A 20-part multipart copy plus the read-back check: 5 minutes 17 seconds. The diff from the exported deposit was empty |
| 6. Download | Multipart copy plus read-back: 5 minutes 31 seconds, well inside the copy timeout |

So the import needed no change at this size. A single large file commits quickly: the commit's
cost is per file, not per byte.

**The one break** was the one this RFC predicted in "Reading the deposit", and it was not limited to
large files. Any file uploaded in parts with a SHA-256 checksum, which the AWS CLI and SDKs do
above 8 MB, gets a `COMPOSITE` checksum such as `…W3M=-3`. The deposit reader failed to decode it,
and the failure made the **whole deposit** unreadable. Ignoring a composite checksum
([#524](https://github.com/digirati-co-uk/digital-preservation/pull/524), change 1's first half)
fixed it, and was tested on dev the same day.

## Not in this RFC

- **Uploading large files through the UI.** That needs the browser to hash the file in chunks
  rather than all at once, and to upload parts directly to S3 through presigned URLs rather than
  through the UI server. It builds on change 1, and deserves its own paper when it is needed.
- **The virus-scan limits for files under 2 GB**, which were settled in
  [#371](https://github.com/digirati-co-uk/digital-preservation/issues/371).
