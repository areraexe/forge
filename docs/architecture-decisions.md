# Architecture decisions

*Written for whoever maintains FORGE next — most likely a student who has just
joined the platform team.*

Short notes on the decisions that would otherwise look arbitrary, and what
would have to change for each to be worth revisiting.

---

## 1. Django, not a split Django + SPA-framework backend

**Decision.** One Django application with Django REST Framework. A separate
web client talks to it over the API.

**Why.** The volunteer team is small, term-time only, and turns over every year
or two. A split stack means two languages, two toolchains, two deployment
units and authentication plumbed twice — a real cost for a team of that shape.

Django also ships, for free, most of what the platform's own policies commit it
to: an admin for moderation, a permissions framework, migrations, and a
straightforward path to the data export and erasure the Data Protection Act
requires. Building that by hand would have consumed most of a pilot.

**Revisit if.** The team becomes large enough to sustain two codebases, or a
mobile client needs something the REST API cannot express.

## 2. UUID primary keys

**Decision.** Every model uses a UUID primary key.

**Why.** Identifiers appear in URLs that students paste into job applications.
A sequential integer would leak how many students and projects the platform
has, and would make one member's record trivially guessable from another's.

**Cost.** Slightly larger indexes. Irrelevant at this scale.

## 3. Soft deletion nearly everywhere

**Decision.** `deleted_at` rather than `DELETE`.

**Why.** A contribution record that vanished would destroy the evidence the
platform exists to accumulate. A removed forum post would orphan its replies
and leave the thread unreadable for everyone else.

**Exception.** A member exercising their right to erasure. That goes through
`accounts.services.erase_user`, which destroys identifying data while leaving
the collaborative record intact — see decision 6.

## 4. The contribution ledger is append-only and hash-chained

**Decision.** A settled contribution becomes a `LedgerEntry` carrying the hash
of the entry before it. `save()` on an existing entry raises.

**Why.** A portfolio is only worth showing an employer if the claims in it are
hard to fabricate. Chaining does not make tampering impossible — an
administrator with database access could rewrite the whole chain — but it makes
*silent* tampering impossible, which is the achievable goal.

The chain is global rather than per-member, deliberately. A per-member chain
would let someone with database access rewrite one person's history in
isolation. A global chain means any alteration breaks verification for every
entry recorded afterwards, including entries belonging to people with no
connection to the change.

**Cost.** Settlement takes a PostgreSQL advisory lock, so two contributions
settling simultaneously serialise. At this volume that is free.

**Revisit if.** Settlement volume ever makes the lock a bottleneck — at which
point per-discipline chains with periodic cross-anchoring would be the move.

## 5. Two-party attestation, and what it refuses

**Decision.** A contribution settles only when both the project lead and the
assigned mentor confirm it. Nobody attests to their own work. One signature per
capacity, so somebody who is both lead and mentor supplies one, not two. A
peer's confirmation is recorded but does not settle anything.

**Why.** Each of those is a loophole somebody would otherwise find. Without the
first rule the platform is a self-service portfolio generator.

**Cost.** Confirmations are the bottleneck in the whole system. A lead who is
three weeks behind is a team whose portfolios are all empty. That is why
`/api/v1/contributions/awaiting-my-attestation/` exists and why it should be
prominent in any client.

## 6. Erasure keeps the pseudonymous record

**Decision.** Erasure destroys identifying data and makes the account an
unnamed tombstone. Confirmed contributions stay in the ledger, and an
attestor's name is denormalised onto the attestation so it survives their
erasure.

**Why.** The hardest trade-off in the system. A right to erasure is real, but a
ledger one participant could silently rewrite would destroy the value of every
other participant's portfolio — their teammate's confirmed contributions
reference the same projects and the same reviews. And if an attestor's name
vanished, every portfolio that mentor ever confirmed would quietly lose its
backing.

Nobody can recover who the erased member was from what remains, and nobody
else's record is falsified.

## 7. Recognition is computed, never entered

**Decision.** Levels, points and leaderboards are derived from the ledger.
There is no field anywhere an administrator can set to give somebody a level.
`rebuild_standings` regenerates all of it from scratch.

**Why.** A derived table that cannot be rebuilt is a derived table that will
eventually be wrong and unfixable. And a recognition system with a manual
override is a recognition system that will be overridden.

**Related.** Votes on forum posts affect the ordering of answers and nothing
else. The platform's stated position is that it rewards demonstrated
contribution rather than popularity; letting a well-liked post earn points
would quietly abandon that.

## 8. Leaderboards are scoped and frozen

**Decision.** Boards are per discipline area and per trimester, computed on a
schedule into a snapshot. There is no global all-members ranking.

**Why.** A single global board would be won permanently by whoever writes the
most code, and a Nursing or Education student would never appear on it. Freezing
per trimester stops a strong contributor from two years ago occupying the top
forever, which is the other way these boards go dead. A live board recomputed
on every page view would be both the platform's most expensive query and its
most addictive feature.

## 9. Video is linked, never hosted

**Decision.** `ShowcaseEntry.demonstration_url` accepts links to a small
allow-list of video hosts. Uploads are refused.

**Why.** Video is the largest storage and bandwidth item a platform like this
can acquire, and on a pilot funded by sponsored credits it is what exhausts
them. It also brings transcoding, adaptive bitrate for students on poor
connections, and a moderation surface a volunteer team cannot police. An
unlisted upload elsewhere is free and solves all three.

## 10. Rules live in `services.py`

**Decision.** Views validate shapes. Services validate meaning. Views never
change `Project.status` directly.

**Why.** The same rule has to apply whether the caller is the API, the Django
admin, a management command or a scheduled task. A rule enforced in a
serializer is a rule that does not exist for the admin.

## 11. AI assistance is disclosed, not prohibited

**Decision.** Every contribution carries an `ai_assistance` field, and
declaring anything other than "none" requires a written note. An attestor who
finds undisclosed assistance has grounds to dispute.

**Why.** The platform's principle is evidence before claims, and a contribution
record is worth nothing if it cannot distinguish work someone did from work
someone prompted. But a prohibition would simply be ignored — generative tools
are part of how software is now written. Disclosure is enforceable; a ban is
not.

**Note for the code of conduct.** This needs a matching clause in the written
conduct document, not just a database field.

## 12. Digests, not immediate email

**Decision.** Everything is written in-app. Email is a daily digest by default.
Only a short list of verbs — your application was decided, your contribution
was confirmed or disputed, a moderator acted on your account — sends
immediately.

**Why.** Most members are studying at a distance and many are in employment. A
platform that emails somebody eleven times a day gets muted within a week, and
is then unable to reach them about the one thing that mattered.

## 13. Discussion is deliberately minimal

**Decision.** Threaded discussion per discipline area, questions with an
accepted answer, one level of reply nesting. That is all.

**Why.** A good forum is a year of work. What the platform actually needs is
the thing a chat group cannot do: a persistent, searchable, attributable record,
and a question with a marked answer that the next student does not have to ask.
One level of nesting because deeper trees are unreadable on a phone, which is
where most of this will be read.

**Revisit if.** The pilot shows members want a real forum. The answer then is
to run Discourse alongside FORGE, not to grow this into one.


## 14. A certificate is downloadable only by its holder

**Decision.** The PDF endpoint requires sign-in and refuses anyone but the
holder and platform stewards. Verification by code stays open to everybody,
with no account.

**Why the reversal.** The first version let anyone holding the code download
the file, reasoning that a certificate only its owner can fetch is no use to
the employer it was sent to. That reasoning was wrong in one specific way: the
code is *printed on the document*, so anyone who had ever been shown a
certificate could pull a fresh, clean copy and present it as their own. The
employer never needed the file — they need to know it is genuine, and the
verification endpoint tells them that directly, from us rather than from the
paper they were handed.

**What replaces it.** The verification response reports how many copies the
holder has taken and when the last one was. A certificate presented on paper
that has never been downloaded is worth a second look.

**Every download is recorded**, and each copy is stamped with the moment it was
taken and who took it, so a copy that leaks traces back to one download rather
than to "somebody, at some point". The holder sees their own trail; nobody
else does.

## 15. The certificate carries a security layer, not a security claim

**Decision.** A certificate PDF is printed over a faded FORGE mark, a guilloche
lattice, and microtext repeating the holder's name across the page and in a
band directly beneath their printed name.

**Why.** None of it is cryptography, and it is important not to pretend
otherwise: the verification code and the ledger hash are what actually prove a
certificate is genuine, and both are checkable by anybody with no account. What
the background does is raise the cost of a *casual* forgery. Somebody retyping
the wording in a word processor produces something that looks obviously wrong
beside a real one, and somebody editing a genuine certificate has to rebuild a
background woven from the original holder's name.

**Cost.** The logo is downscaled to 460px and faded into white before being
embedded. Left at its native 1254px it took a 3 KB document to nearly a
megabyte — on a file students email from a phone.

**Text is not text.** The holder's name, the verification code, the confirming
parties and the microtext are drawn as filled vector paths rather than
characters, so there is nothing to extract however the file is opened. The PDF
also sets the copy-forbidden permission flag, but that is advisory — a
compliant viewer honours it and `pdftotext` does not, which is exactly why the
outlines exist.

The cost is real: outlined text cannot be read by a screen reader or searched.
So only the fields a forger would need are outlined. **The statement and the
disclaimer stay as real text**, because a reader using assistive technology
must still be able to hear what the document says and, above all, that it
carries no academic credit.

**Revisit if.** Certificates ever need to survive being printed and
photocopied, at which point a scannable code belongs on them too.

## 16. Project cards use generated marks, not photographs

**Decision.** Each project gets a mesh gradient and a discipline glyph,
deterministic from its slug. There is no image upload.

**Why.** An upload is one more thing between a student and proposing
something, and a stock photograph of a laptop tells a reader nothing about a
clinic queue tracker. The generated mark carries real information — the glyph
and colour come from the discipline — costs no bandwidth, and never looks like
a placeholder somebody forgot to replace.

**Where photographs are used.** The landing page only, as atmosphere behind a
heavy gradient, and every section of it reads correctly with the images absent.
They are WebP at reduced width: the originals were ten times the weight of the
entire JavaScript bundle. Credits in `web/public/img/CREDITS.md`.

## 17. Onboarding is a setup link, and the domain rule guards only the open door

**Decision.** Nobody types a password into the registration form. Registering
creates an account with an *unusable* password and emails a single-use link;
opening that link is where the password is chosen, and the same action
verifies the address, activates the account and returns a session. An invited
member chooses their password on the accept screen instead, because the
invitation link already proved the mailbox.

Separately, the University-domain rule applies only to self-registration. A
steward may invite anybody, of any account kind, on any address.

**What this replaced.** FORGE previously generated a password, emailed it, and
held the member at a change-password screen until they replaced it. The domain
rule applied to student accounts unconditionally, invitation or not.

**Why the link.** Both designs prove the mailbox. They differ in what is left
behind in it. A mailed password stays valid in the inbox indefinitely — until
somebody gets round to replacing it, which the platform cannot observe — while
a link expires on its own, works once, and grants exactly one power. The
generated password was also worse to use: it is read off a phone and typed
into a laptop, and the first person to try it dropped a character. A password
nobody can transcribe defends against nothing.

The stronger property is the gap between registering and setting a password.
There is now nothing in it: `set_unusable_password()` stores a marker no hash
can match, so there is no interval during which the account has a credential
anybody could arrive at, guess or reuse.

**Why the domain rule moved.** The rule exists because anybody on the internet
can reach the registration form, so there the mailbox is the only evidence
going. That reasoning does not extend to invitations. An invitation is a named
steward putting their name to a person, recorded in a row that says who —
different evidence, and sufficient here. Applying the domain rule to
invitations as well left stewards unable to enrol the people invitations exist
for, and produced a genuine dead end: a student invitation to a non-University
address could be issued and then never accepted, because `register_student`
exempted it and `User.clean` did not.

`User.onboarding` records which route each account came in by, so the
distinction survives in the data rather than being inferred. You can still ask
which student accounts rest on a proven mailbox and which rest on a steward's
word — the question the old rule was trying to answer, now answerable without
refusing the enrolment.

**Cost.** A steward's judgement is now load-bearing for student accounts on
non-University addresses. The controls on that are that only stewards can
invite, every invitation records its issuer, and the accounts it creates are
marked. That is an audit trail rather than a prevention, which is the correct
trade when the alternative prevents legitimate enrolment.

## 18. A proposal may arrive unfinished; the requirements are staged

**Decision.** Submitting a proposal for review requires three things: what it
is, what problem it solves, and what skills it will need. Objectives, dates,
an effort estimate and roles are all optional at that point. Each later gate
asks for what it genuinely cannot proceed without:

| Gate | Requires |
|---|---|
| Submit for review | title, summary, problem statement, ≥1 skill, ≥1 discipline area |
| Appear on the recruiting board | ≥1 role with a vacancy |
| Be marked complete | objectives, and ≥1 piece of evidence |

`Project.readiness` exposes all three lists, and the project page shows them
as a checklist to everybody, not only the lead.

**Why.** A student with a real problem and no plan yet is exactly who FORGE
is for. Demanding objectives and a staffing structure before a mentor has
looked at the idea asks for the output of the thinking the reviewer is there
to help with, and the result is not a better proposal — it is no proposal,
because the draft stays in a notes app where half of them are abandoned.

Objectives moved to the completion gate rather than being dropped, because
that is where they are actually used: delivery is reviewed *against* them.
Roles moved to the recruiting gate for the same reason — nobody can apply to
a role that does not exist, and the reviewer's feedback often changes what
the team should be.

**The consequence that had to be handled.** A project can now reach the end
of its life never having had objectives. If editing had continued to stop at
`BUILDING`, the one field such a project needed would have been the one field
it could no longer reach, and it could never be completed by anybody. So
`IN_REVIEW` and `DOCUMENTING` allow objectives to be *filled in* but not
rewritten: the original reason for the lock — that what a team was judged on
must not change after it was judged — is untouched.

**Cost.** The recruiting board had to learn to exclude approved projects with
no roles yet, or it would fill with entries nobody can apply to. That is a
correlated subquery rather than a join, because counting memberships across
the join compares each role's slots against the whole team size.

## 19. Evidence is checked for public access, not merely collected

**Decision.** A project or contribution carries `Artefact` rows: a link or an
uploaded file, with a kind, a title and a description. Every link is opened
by the server as an anonymous visitor and the result is stored and shown.
Completion requires at least one artefact.

**Why check.** The commonest way evidence fails is a Google Drive link shared
with the author only. The author cannot see the problem — their browser is
signed in as the owner — so it is discovered by the mentor who was asked to
confirm the work, which is the worst possible person and the worst possible
moment. Checking moves that discovery to the student, immediately.

**Why status codes are not enough.** Drive, Dropbox, OneDrive and Notion do
not answer a private link with 403. They answer with a valid 200 HTML page
saying "Request access". So the opening bytes of the body are matched against
a list of sign-in fingerprints, maintained as plain strings rather than a
scoring heuristic: a missed marker tells a student their private link is fine,
which is the whole bug, while a false positive only tells them to re-check a
link that works. The failure modes are not symmetric, so the matching is not
clever.

**Why a failed check does not block the save.** The check is advice and is
sometimes wrong — a site that blocks unknown clients, a slow host, a service
nobody has taught us about. Refusing the save would let a false positive stop
somebody recording real work. The warning is loud, and the reviewer sees it
too, which puts it in front of both people who can act on it.

**The security cost, and what was done about it.** Fetching user-supplied URLs
server-side is a request forgery primitive, and this host runs twenty other
client domains plus a metadata service at 169.254.169.254. Three independent
gates: resolved addresses are checked against the private ranges before any
connection; the check is repeated on every redirect, because a public URL can
redirect to a private one; and it is repeated once more at the socket, which
closes the DNS-rebinding window where a hostname resolves publicly during the
check and privately at connect time. Credentials and proxies are never sent —
the entire question is what a stranger sees.

Uploads carry their own version of the same problem. They are served from the
API origin, which is where the Django admin session cookie lives, so SVG is
not an accepted format — it is markup that can carry script, and an upload
field that accepts it is stored cross-site scripting. `/media/` additionally
sends `X-Content-Type-Options: nosniff` and a `sandbox` Content-Security-Policy,
so anything that did slip through renders as nothing.
