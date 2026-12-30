# Describe a project in factory.json

The [factory in a container](containers.md) knows nothing about a project except what its `factory.json` says. The file is at the project's root and committed on the branch that tickets start from. A run reads it once, from its starting commit, so a ticket cannot change the checks it is held to.

This is the file of a TypeScript service whose documents are in an Obsidian vault:

```json
{
  "docs": "vault/technical/",
  "tickets": "vault/tickets/",
  "product": ["src/"],
  "test_support": ["test/"],
  "test_file": "\\.test\\.ts$",
  "new_test": "test/(unit|integration)/[\\w-]+\\.test\\.ts",
  "proof_example": "test/unit/retry.test.ts",
  "failed_tests": "Tests .*failed",
  "commands": {
    "setup": "pnpm install --frozen-lockfile",
    "generate": "pnpm run generate",
    "types": "pnpm exec tsc --noEmit",
    "fast_tests": "pnpm exec vitest run test/unit",
    "tests": "pnpm exec vitest run",
    "one_test": "pnpm exec vitest run {path}",
    "full": "pnpm run check",
    "mutation": "pnpm exec stryker run --mutate {files}",
    "mutation_report": "reports/mutation/mutation.json"
  }
}
```

A missing or unknown setting is named when a run starts. `factory ready TICKET` then tries every command on the starting commit, without any model. It can try `one_test` only if the project has a test already, and `mutation` only if it has product code.

## What has to be there

| Setting | Means |
|---|---|
| `docs` | the folder of the technical documents, from the project's root. A design may change only this folder |
| `tickets` | the folder of the ticket notes |
| `product` | folders of the product's own code. The planted bugs go there. Paths are compared by their beginning, so end each folder with a slash |
| `test_support` | folders of everything that belongs to the tests |
| `test_file` | a pattern that finds test files by their path |
| `new_test` | the pattern for the whole path of a test that a reviewer sends as proof |
| `proof_example` | one such path, shown to the reviewers |
| `failed_tests` | a pattern in the output of a run whose tests ran and failed. It tells a failed test from one that could not start |
| `commands` | shell commands, run at the root of a copy of the project, as the user `builder` |

The commands:

| Command | Does |
|---|---|
| `setup` | makes a fresh copy ready, such as installing the dependencies |
| `generate` | writes the generated files that are not committed again; `true` if there are none |
| `types` | the type check; `true` if there is none |
| `fast_tests` | the tests that must notice the planted bugs |
| `tests` | all tests |
| `one_test` | one test file, in place of `{path}` |
| `full` | everything a commit has to pass, the same as the commit hook and CI |
| `mutation` | plants small bugs in `{files}`, paths with commas between them, and runs the fast tests for each |
| `mutation_report` | not a command: the path of the report it leaves, in the [JSON format of mutation testing](https://github.com/stryker-mutator/mutation-testing-elements/tree/master/packages/report-schema) |

Tests that start containers can use the Docker of the factory's container. Several tickets run at the same time, so tests must not need a fixed port or container name.

## What has a default

| Setting | Default | Means |
|---|---|---|
| `base` | `main` | the branch that tickets start from and go back to |
| `merge` | `squash` | how the factory merges, if you allow that for a ticket: `squash`, `merge` or `rebase` |
| `protected` | `guards/`, `.githooks/`, `.github/` | what a ticket may not change. `factory.json` is always one of them |
| `min_score` | `80` | per cent of the planted bugs that the fast tests must notice |
| `shared` | `CHANGELOG.md`, `docs/DEVELOPMENT-LOG.md` | files outside `docs` to which every ticket adds lines. They make no ticket wait for another, and Git keeps the lines of both |
| `mutated` | all | a pattern of the product files that the tool for planted bugs can read |
| `not_mutated` | none | product folders without planted bugs, such as generated code |
| `index` | `README.md` in `docs` | the page that has to link every new document |
| `overview` | `architecture/overview.md` in `docs` | the overview of the architecture. While it is missing, the first ticket designs the whole epic |
| `proof_table` | `architecture/proof.md` in `docs` | the table that names the tests of each scenario, and the files that each ticket changes |
| `workspace` | nothing | what agents have to know to work here, as text |
| `seats` | see below | which model does what |
| `readers` | see below | who reads at which point |
| `limits` | `LIMITS` in `src/factory/settings.py` | minutes, rounds of correction and proofs at once |

**Seats.** The defaults are `orchestrator`, `checker` and `opus` on Claude Code with `claude-opus-5-6`, `architect` and `builder` on OMP with `openai-codex/gpt-6.2-sol`, and `astra` on OMP with `openai-codex/gpt-6.3-astra`. A seat of yours replaces the default one of that name:

```json
"seats": {"builder": {"harness": "omp", "model": "openai-codex/gpt-6.3-astra", "effort": "high"}}
```

The orchestrator needs `claude`, and the architect and the builder need `omp`. After a change here use `factory-sandbox models NAME`, which allows the new models.

**Readers.** For each of `design`, `code`, `before` (who knows the old behaviour) and `last`, names of your choice and their seats. Design and code each need two different models.

## The ticket's note

One Markdown file in `tickets`, named like `SHOP-T-001.md` or `SHOP-T-001-retry-payments.md`:

- its title, as the first heading or after `Title:`;
- its acceptance scenarios, each starting with `Scenario: ` and a title of its own;
- if it has a `status` in its frontmatter, `Ready` or `In Progress`;
- if it needs another ticket first, that ticket's name in a line `Dependencies: SHOP-T-001`.

A ticket may add links to its note, and changes nothing else in it.
