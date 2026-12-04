# Alteryx Custom Tools

A collection of custom tools for Alteryx Designer, Alteryx Server and Alteryx One, maintained by The Information Lab.

Each tool is built with the Alteryx Python SDK (v2) and released as its own `.yxi` installer, so you can download only the tools you need.

## Tools

| Tool | Status | Description |
|------|--------|-------------|
| Dropbox Input | Planned | Read CSV and Excel files from Dropbox using OAuth (PKCE) and DCM. |
| Dropbox Output | Planned | Write CSV and Excel files to Dropbox using OAuth (PKCE) and DCM. |

The Dropbox tools replace the Alteryx Dropbox Connector v1.1.2, which reached end of support in Designer and Server 2024.1. They are based on that connector's Apache-2.0 licensed code (© 2020 Alteryx, Inc.).

These tools are not made, endorsed or supported by Alteryx, Inc. or Dropbox, Inc. They use the Dropbox API.

## Plans

- [Dropbox connector upgrade and release plan](docs/plans/dropbox-connector-plan.md)

## Spikes

- [S1: SDK v2 tools on Alteryx One Workspace Execution](docs/spikes/s1-alteryx-one.md) (probe code in `spikes/s1-alteryx-one/`)
- [S2: custom DCM schemas, connection picker and `get_connection`](docs/spikes/s2-dcm.md) (Desktop stage)

## Downloads

Installers will be published on the [Releases](../../releases) page, one release per tool.
