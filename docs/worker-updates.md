# Automatic worker updates for Claude Code and Codex

Distribution Factory 0.2.0 introduces optional updates for the local `campaign-mcp serve` worker. Older installations have no updater. Each installation needs the new launcher once. Claude and Codex share the setting when they use the same Python environment and home directory.

## Enable once

After the release is available, run these commands in a clean Distribution Factory checkout on main if your client launches through `uv run`.

```sh
git pull --ff-only
uv sync --locked
uv run campaign-mcp updates enable
```

For a uv tool installation, download the official wheel from [GitHub Releases](https://github.com/telosplatforms1/campaign-mcp/releases) and run the following from the download directory, adjusting the version if needed.

```sh
uv tool install --reinstall ./campaign_mcp-0.2.0-py3-none-any.whl
campaign-mcp updates enable
```

Reconnect Distribution Factory once in each client still running the old launcher. Keep the existing MCP command, profile and credentials. No reset is required. Ask the assistant to call `distribution_worker_version` to see the running and selected versions.

## What changes automatically

While connected, the launcher checks the official public GitHub release feed on enable and every six hours. Enabling this trusts the repository's maintainers to publish code that runs with your worker's permissions. The launcher checks for an immutable stable release, verifies the wheel against GitHub's SHA-256 digest, checks dependencies and imports the candidate before selecting it. Checks send no campaign content or provider credentials.

Each connection waits for an idle period, pauses polling and starts the replacement. It replays only the MCP handshake. The old worker stays available until initialization succeeds. A failed replacement rolls back and pauses checks. A local board or sign-in page keeps its worker until the next connection to preserve the URL. Long-running jobs can also defer activation. Some clients may refresh their tool list only on reconnect.

Use the same installation for these commands. Prefix them with `uv run` in a source checkout.

| Command | Effect |
| --- | --- |
| `campaign-mcp updates status` | Show the base installation, selected worker and last check |
| `campaign-mcp updates check` | Check now if enabled |
| `campaign-mcp updates disable` | Pause checks and keep the selected version |
| `campaign-mcp updates rollback` | Select the previous worker and pause checks |
| `campaign-mcp updates enable` | Resume checks immediately |

Only compatible worker code updates this way. Dependency changes, launcher upgrades, standalone commands and separately scheduled processes still require a base upgrade. Rollback changes code only. Maintainers should keep data formats backward compatible.

## Publish a worker release

1. Enable [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases) for telosplatforms1/campaign-mcp before publishing. Use a clean checkout with Python 3.11+, uv and an authenticated GitHub CLI.
2. Set the same stable X.Y.Z version in pyproject.toml and updates.BASE, refresh uv.lock and merge to main. Change PROTOCOL if the supervisor contract breaks.
3. From main run `sh scripts/worker-release.sh` to test and build locally, or add `--draft` to also create a GitHub draft. Use an isolated test account. The script checks the main commit and repository setting before creating a draft.
4. Test the exact wheel in Claude Code and Codex with a disposable profile. Check initialization, tool calls, saved data and rollback. Review the draft target, notes and wheel before publishing it as the latest stable release. The script never publishes a draft. For a defective release, issue a higher fixed version.
