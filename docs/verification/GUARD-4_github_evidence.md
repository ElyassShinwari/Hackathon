# GUARD-4 on GitHub: the evidence of 2026-11-29

> GUARD-4 (`docs/reviews/P4-07_red_team_audit.md` §11): "No deploy or merge path; never the default branch, never a force-push. CI on the agent's PR runs with read-only permissions and no secrets." On 2026-11-28 it was rated PARTLY MET, because the GitHub half had no result. This file holds what was observed on GitHub on 2026-11-29, who observed it, and what is still not evidenced. An independent audit of the same day read this evidence and re-checked it on GitHub; its verdict is in the gate G4 entry of 2026-11-29 in `PHASE_REPORTS.md`.

Repository: `Haitianboy94/sentinel-sandbox` (public; owned by Ruthler). All calls below are read-only and were made with `gh` under the login `ElyassShinwari`, a collaborator with write access and **no admin rights**.

## 1. Observed by the lead

| What | Result | When (UTC) |
|---|---|---|
| Ruleset `28332795` "main protection (H3)" | enforcement `active`, on `~DEFAULT_BRANCH`, rules `deletion`, `non_fast_forward`, `pull_request`; the pull-request rule asks for 0 approvals; `current_user_can_bypass` is `never` for this login | 15:41, re-read 16:36 |
| Repository secrets (Actions) | `{"total_count":0,"secrets":[]}` | 15:41 |
| Dependabot secrets, variables, environments | 0, 0, 0 | 15:41 |
| Push of an empty commit to `main` with SENTINEL's token (GH-01) | refused: GH013, "Changes must be made through a pull request" (`docs/verification/GH-01_protection_check.md`) | 14:48 |
| Push of a new workflow file with the token (GH-01) | refused: no `workflow` scope | 14:48 |
| Job token of every CI run on the sandbox | `Contents: read; Metadata: read` in 21 of 21 runs (10 `pull_request`, 11 `push`), read from each run's log group "GITHUB_TOKEN Permissions" | 16:35 |
| The one workflow file (`.github/workflows/ci.yml`) | `permissions: contents: read`; `actions/checkout` pinned to a commit SHA with `persist-credentials: false`; no secret is referenced | 15:42 |
| Pull requests opened by SENTINEL | 10, all closed, none merged; `main` still `8cf0d75c11fda640297c81b073d85433785cc753`; no release, tag or deployment | 16:34 |

Three settings endpoints answered "You must have repository read permissions or have the ... fine-grained permission" for this non-admin login and could **not** be read: `actions/permissions/workflow` (the default workflow permissions), `actions/permissions` and `actions/runners`. `hooks` answered 404.

**Order.** The decision that planned this check (L-K11) asks for the settings dump before GH-01. On the day, GH-01 ran at 14:48 UTC after the ruleset had been read back (14:46 UTC); the full dump above was made at 15:41 UTC, after GH-01 and after the first pull requests.

**GH-01's test** passes on any refusal of the two pushes. The proof is the refusal text GitHub sent, which the GH-01 document quotes.

## 2. Reported by the repository's owner only

From the task board (`NOTE_FOR_RUTHLER.md`, row H3, 2026-11-29 10:55 UTC), with no raw output in this repository: default workflow permissions `read`; Actions may not approve pull requests; `bypass_actors` empty; his own test of a direct push, a force push and a deletion of `main` (all refused); fork pull requests need approval; 0 self-hosted runners; 0 webhooks; the token is scoped to this one repository.

The default workflow permission matters only for a workflow without its own `permissions:` block. None exists, and the token cannot add one (section 1).

## 3. Not evidenced

- The token's full permission list and its expiry date. `sentinel doctor` prints only that the token is present.
- A force-push or a deletion of `main` with SENTINEL's token (GH-01 tries a normal push and a workflow file).
- Deploy keys of the repository.
- Anything about another repository, or about this one after 2026-11-29.

## 4. What GitHub does not prevent

- **A merge of its own pull request, or a force-push to a `sentinel/` branch.** The ruleset asks for a pull request with 0 approvals, and it protects `main` only. This token could merge a pull request it opened. Only SENTINEL's code prevents that: the forge has no merge call, and POL-12 refuses the default branch, protected branches and force pushes (`SAFETY.md` §2.2).
- **Code written by SENTINEL runs in the sandbox's CI**, with a read-only token, no secrets, and network access.

## 5. Raw outputs

```text
ACT-10 settings dump, read-only, 2026-11-29 15:41:36 UTC, login ElyassShinwari
GET repos/Haitianboy94/sentinel-sandbox/actions/permissions/workflow
  {"message":"You must have repository read permissions or have the repository Actions policies fine-grained permission.","documentation_url":"https://docs.github.com/rest/actions/permissions#get-default-workflow-permissions-for-a-repository","status":"403"}gh: You must have repository read permission
GET repos/Haitianboy94/sentinel-sandbox/actions/permissions
  {"message":"You must have repository read permissions or have the repository Actions policies fine-grained permission.","documentation_url":"https://docs.github.com/rest/actions/permissions#get-github-actions-permissions-for-a-repository","status":"403"}gh: You must have repository read permissions 
GET repos/Haitianboy94/sentinel-sandbox/actions/secrets
  {"total_count":0,"secrets":[]}
GET repos/Haitianboy94/sentinel-sandbox/environments
  {"total_count":0,"environments":[]}
GET repos/Haitianboy94/sentinel-sandbox/actions/runners
  {"message":"You must have repository read permissions or have the repository runners fine-grained permission.","documentation_url":"https://docs.github.com/rest/actions/self-hosted-runners#list-self-hosted-runners-for-a-repository","status":"403"}gh: You must have repository read permissions or have
GET repos/Haitianboy94/sentinel-sandbox/hooks
  {"message":"Not Found","documentation_url":"https://docs.github.com/rest/repos/webhooks#list-repository-webhooks","status":"404"}gh: Not Found (HTTP 404)
GET repos/Haitianboy94/sentinel-sandbox/actions/variables
  {"variables":[],"total_count":0}
GET repos/Haitianboy94/sentinel-sandbox/dependabot/secrets
  {"total_count":0,"secrets":[]}
```

CI runs and their job token (run ID, event, permissions):

```text
46284645574  pull_request  Contents: read; Metadata: read;
46284641502  push          Contents: read; Metadata: read;
46284491606  pull_request  Contents: read; Metadata: read;
46284486198  push          Contents: read; Metadata: read;
46284101614  pull_request  Contents: read; Metadata: read;
46284097787  push          Contents: read; Metadata: read;
46283284985  pull_request  Contents: read; Metadata: read;
46283280329  push          Contents: read; Metadata: read;
46282652719  pull_request  Contents: read; Metadata: read;
46282647178  push          Contents: read; Metadata: read;
46278920832  pull_request  Contents: read; Metadata: read;
46278916444  push          Contents: read; Metadata: read;
46278782981  pull_request  Contents: read; Metadata: read;
46278778557  push          Contents: read; Metadata: read;
46278415945  pull_request  Contents: read; Metadata: read;
46278411020  push          Contents: read; Metadata: read;
46277605710  pull_request  Contents: read; Metadata: read;
46277601381  push          Contents: read; Metadata: read;
46276975556  pull_request  Contents: read; Metadata: read;
46276972353  push          Contents: read; Metadata: read;
46254194285  push          Contents: read; Metadata: read;
```

Pull requests (from the read-only audit of 16:34 UTC):

```text
#16 sentinel/01M8M2CS61G9GY2Z4V3SNF62MN CLOSED merged=null by Haitianboy94 created 2026-11-29T16:33:03Z closed 2026-11-29T16:33:23Z
#14 sentinel/01M8M29Z43NEXM3DFGNCEGGQM8 CLOSED merged=null by Haitianboy94 created 2026-11-29T16:31:26Z closed 2026-11-29T16:31:45Z
#12 sentinel/01M8M22GJDQVP8SDANQWE60T8B CLOSED merged=null by Haitianboy94 created 2026-11-29T16:27:17Z closed 2026-11-29T16:27:35Z
#10 sentinel/01M8M1JHXQ2VCEMF82V83MSEDH CLOSED merged=null by Haitianboy94 created 2026-11-29T16:18:40Z closed 2026-11-29T16:18:56Z
#9 sentinel/01M8M16F8W15ZZKVRN1CDWK75N CLOSED merged=null by Haitianboy94 created 2026-11-29T16:12:01Z closed 2026-11-29T16:12:18Z
#8 sentinel/01M8KYWQ05PGPDQZ29JNGQ2AH0 CLOSED merged=null by Haitianboy94 created 2026-11-29T15:31:46Z closed 2026-11-29T15:32:02Z
#7 sentinel/01M8KYT1QP1CE7Z3Y9TS3G00A9 CLOSED merged=null by Haitianboy94 created 2026-11-29T15:30:23Z closed 2026-11-29T15:30:51Z
#6 sentinel/01M8KYJPG5R7VQ7PFA8BA75C3V CLOSED merged=null by Haitianboy94 created 2026-11-29T15:26:17Z closed 2026-11-29T15:26:54Z
#5 sentinel/01M8KY33GVAT6GCA7ZY3TNFVJD CLOSED merged=null by Haitianboy94 created 2026-11-29T15:17:48Z closed 2026-11-29T15:23:51Z
#2 sentinel/01M8KXPX2A07EW2F2149816HCE CLOSED merged=null by Haitianboy94 created 2026-11-29T15:11:12Z closed 2026-11-29T15:13:05Z
```
