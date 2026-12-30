# How an AI agent uses the home repo

Start in the app you’re coding. In this setup, the agent can consult a project map in a private Git repo called `home`.
That map helps it find a database or learn from another app’s tests.

![From RadarNG, the agent follows the home map to Talos and finds the Level II PostgreSQL service.](../../assets/figures/home-database.svg)
![From a new app, the agent follows the home map to RadarNG and studies how workers claim a station.](../../assets/figures/home-example.svg)

## Where does RadarNG track busy stations?

> I’m coding in RadarNG. Which database tracks busy radar stations, and where does it run? Check the configuration without reading credentials.

1. **Start in the code.** The agent reads [RadarNG’s instructions](https://github.com/mitchross/radar-ng/blob/master/AGENTS.md).
   [`runtime.rs`](https://github.com/mitchross/radar-ng/blob/master/rust/crates/radar-level2/src/runtime.rs) connects the Level II radar worker to PostgreSQL using `LEVEL2_PG_URL`.
   The [polling code](https://github.com/mitchross/radar-ng/blob/master/rust/crates/radar-level2/src/pool_ops.rs) updates the `busy` flag in the `stations` table.
2. **Follow the map.** The agent looks up `radar-ng` in `home/repo-map.md`.
   The entry points to `my-apps/personal-projects/radar-ng` in the Talos repo.
   The agent reads [Talos’s instructions](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md) and searches that folder for the same variable.
3. **Read the configuration.** The [connection template](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/personal-projects/radar-ng/level2/externalsecret.yaml) points to the [`level2-postgres` Service](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/personal-projects/radar-ng/level2/postgres/service.yaml).
   The [PostgreSQL deployment](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/personal-projects/radar-ng/level2/postgres/deployment.yaml) puts the database in the `radar-ng` namespace.

**The Level II worker tracks busy stations in PostgreSQL.**
The agent can explain that from Git alone. To check availability now, it needs access to the running cluster.

## How can a new app learn from RadarNG?

> I’m building a feed reader. Two workers might fetch the same feed. Find a similar case in my other projects and propose a test here.

The agent starts in the feed reader and reads its rules.
It searches the map for apps with background workers, then checks their code and tests.
You can name a reference app directly. Here the agent finds a RadarNG test for workers competing to poll the same station.

- **Find the decision in code.** RadarNG’s [`claim_poll`](https://github.com/mitchross/radar-ng/blob/master/rust/crates/radar-level2/src/pool_ops.rs) marks a requested station busy only if it is free.
  The worker proceeds only when it updates one row.
- **Check the test.** The [concurrency test](https://github.com/mitchross/radar-ng/blob/master/rust/crates/radar-level2/tests/pool_harness.rs) makes 24 claims across eight stations.
  It expects eight successes.
- **Bring the idea back.** In the feed reader, start two workers against one ready feed.
  Expect one fetch. After the worker releases the feed, check that the next scheduled fetch can start.

The agent follows the feed reader’s rules for the change and tests. RadarNG stays unchanged.

You can also ask, “Use the shared `illustrate` skill to show which worker fetches the feed.”
The agent uses the skill’s drawing instructions and the feed reader’s code to make the diagram.
A reader can open the saved diagram without access to `home`.

## What does the AI actually see?

**Context** is the information available to the model for this answer.
An agent can pass the model your request, applicable instructions and selected results from tools.
In the first example, those results include a variable name and a service definition. In the second, they include code and a test.

In a shell, `~` means your user directory. The `home` repo is an ordinary checkout beside your projects.

```text
~/programming/
├── home/
│   ├── AGENTS.md           When to look across projects
│   ├── repo-map.md         Where to find each project
│   └── .agents/skills/     Shared procedures
├── radar-ng/               App code and tests
├── talos-argocd-proxmox/   Cluster configuration
└── feed-reader/            Example new app
```

In this setup, the agent’s own instructions tell it when to consult `home`.
Opening RadarNG alone does not download `home`, load every project or grant access to sibling folders.
If the agent can only read one checkout, give it the relevant public files or a safe excerpt.

## What carries over to another project?

| Source | What the agent can reuse |
| --- | --- |
| Repo map | A path to a project, its purpose and where to find its configuration. |
| Shared skill | A procedure the agent can apply to several projects, such as drawing a diagram. |
| Project instructions and skills | Local conventions. RadarNG’s [`rust-dev` procedure](https://github.com/mitchross/radar-ng/blob/master/.claude/commands/rust-dev.md) applies to its backend. It does not set the rules for a feed reader. |
| Hindsight | Optional notes from earlier sessions. Check the current source before relying on a note. |

On a desktop, chezmoi updates the checkout. A setup script links shared skills into directories the agent scans.
Hermes in Kubernetes uses its own checkout. An hourly job tries to update it.
An agent can match your request to an installed skill and read its instructions when needed.

Keep the map private if it names private projects. Keep credentials out of the map and skills.
An agent with local access can include file contents in a model request. Share only material you have permission to share.

## Follow one question

> Did the RadarNG tile server finish rolling out version B?

[Open the rollout diagram](../../assets/home-context.svg). Versions A and B are fictional.

The map leads to the [tile server manifest](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/personal-projects/radar-ng/tile-server/deployment.yaml).
The Talos [`verify-deploy` procedure](https://github.com/mitchross/talos-argocd-proxmox/blob/main/.claude/commands/verify-deploy.md) tells the agent which checks to run.

| What the agent can read | What it can conclude |
| --- | --- |
| An old Hindsight note says B worked | The note describes a past result. |
| Git requests B | B is the intended version. The running version is unknown. |
| One pod still runs A | The rollout is incomplete. |
| Every pod reports B | The images match. Check Argo CD, restarts and the changed behavior before reporting success. |

[See how to set up the map and share one skill](https://mitchross.github.io/talos-argocd-proxmox/domains/ai-gpu/home-repo/).
