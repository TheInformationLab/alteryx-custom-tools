# Draft: Alteryx partner-channel question for spike S1

Status: **draft, not sent.** It is part of [spike S1](s1-alteryx-one.md), issue #1.

Before sending:

- add the sender's details in the partner portal, not here;
- attach `TilS1Probe.yxi` and `S1a_probe.yxzp` only if Alteryx asks for them.

---

**Subject:** Confirmation needed: Python SDK v2 custom tools via Environment Customization on Workspace Execution

Hello,

We are building a pair of connector tools (input and output) for Alteryx with the Python SDK v2:

- ayx-python-sdk 2.6.1, packaged with ayx-plugin-cli 1.4.0;
- built for Python 3.13, so they need a 2026.1+ engine;
- AMP required.

The tools keep their credentials only in DCM, using a custom DCM schema namespace packaged in the YXI. We would like customers to run them on Alteryx One Workspace Execution (Alteryx Data Plane, Enterprise Edition).

Could you confirm the following in writing?

1. **Support:** are Python SDK v2 (AMP-only) custom tools supported when the YXI is uploaded through Workspace Execution Environment Customization? Which engine versions are supported? We assume 2026.1+ for Python 3.13 builds.
2. **Documentation conflict:** the page "Workspace Execution on Alteryx Data Plane" still says that custom tools are not supported. Has Environment Customization (released 14 Aug 2026) superseded that statement?
3. **Custom DCM schemas:** do DCM connections that use a third-party schema namespace (shipped in the tool's YXI `DcmSchemas` folder) synchronise from Designer to Alteryx One through Alteryx Links? Are they available to the tool at run time through the SDK's `dcm.get_connection`?
4. **SDK access:** how do the per-connection "Allow connection for SDK" / "Allow in SDKs" setting and the DCM SDK access mode apply in Alteryx One and on Workspace Execution nodes? On Server the flag does not sync, by design. What is the equivalent in Alteryx One?
5. **Network egress:** do Workspace Execution nodes have outbound HTTPS access to public SaaS APIs (in our case `api.dropboxapi.com` and `content.dropboxapi.com`) without Data Bridge? Is a proxy enforced, and is it exposed to SDK tools through the engine's proxy configuration?
6. **Connection IDs:** is a DCM connection's ID kept when it syncs to Alteryx One, or must workflows be remapped?
7. **Installation:** are there restrictions on unsigned, partner-built YXIs, such as signing, scanning or size? Our test YXI is about 95 MB because it bundles its Python dependencies. Is there a recommended way to get install logs when an Environment Customization install fails?

We can share a minimal test YXI (an environment probe, with no credentials) and a workflow package if that helps.

Thank you,

The Information Lab
