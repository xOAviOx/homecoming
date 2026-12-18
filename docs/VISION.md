# Vision

## The problem

When Debian, Fedora, Alpine or Gentoo fixes a bug in software they package, that fix usually
starts life as a patch file inside the distribution. If it is never sent to the original
project, it stays a patch forever:

- Every other distribution re-discovers and re-fixes the same bug, badly and separately.
- Every user who builds from source keeps the bug.
- When the distribution drops the package or the maintainer leaves, the fix is lost.
- Upstream never learns the bug existed.

The scale is real: Debian's own patch tracker records roughly 46,000 source patches in sid
alone as "not yet forwarded" — and that counts only Debian's own view of itself, one
distribution out of hundreds.

## The signal

One distribution carrying a patch tells you little: it may be a backport, a local preference,
or packaging glue. But when **several unrelated distributions carry the same change, written
independently**, that is close to proof the bug is real and upstream does not have it.

Homecoming exists to find those. It:

1. collects the patch sets of a curated list of projects from four distributions,
2. groups patches that make the same change across distros (fuzzy: line numbers, context and
   file paths may all differ),
3. tests each patch against the upstream project's latest code — a patch that applies
   forward is missing; one that applies in reverse is already upstream,
4. ranks the groups by the strength of the evidence, and
5. prepares a draft contribution crediting the original authors, for a person to review and
   send.

## Who it serves

- **Upstream maintainers**, who get a short, ranked, "here is what four distributions fixed
  without telling you" list instead of silence.
- **Distro packagers**, who can retire patches already merged upstream, and see which of
  their patches other distros also carry.
- **Contributors**, who get well-evidenced fixes to carry upstream (with the original author
  credited), instead of starting from an empty text editor.
- **Researchers and the curious**, via a published `data.json` and SQLite snapshot.

## What Homecoming is not

- **Not a robot.** It never opens pull requests, sends mail or pushes branches. Drafts are
  written to disk for a person to review, test and submit in their own words.
- **Not a fork or convergence tracker.** It watches distributions' patches against the
  original project, not GitHub forks against each other. (Forkwatch already does forks;
  Debian's tracker already covers Debian-vs-Debian. Nobody indexes across distributions —
  that gap is why this project exists.)
- **Not an AI product.** Every stage is deterministic and inspectable; the ranking can be
  explained from the reasons printed next to the score. Upstreams increasingly ask
  contributors to disclose AI use; Homecoming keeps a clean answer by not using it at all.
- **Not an archive of everything.** The project list is curated and human-reviewed. Depth
  over breadth: a wrong mapping poisons every result for that project.

## What success looks like

Fixed bugs, upstream. The first milestone is a handful of real fixes, found via the ranked
list and landed upstream with the original authors credited — even one is proof the pipeline
produces true positives and not just a pretty website. The steady state is a weekly-published
list that maintainers and packagers check the way they check Repology today.
