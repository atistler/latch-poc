# Local lab API access

The [API reference](../reference/api.md) describes authentication, operations
and schemas. This page describes local listener placement and access to ReDoc.
These addresses are lab fixtures, not a production exposure model.

## Endpoints

| Application | ReDoc | JSON schema | YAML schema |
|---|---|---|---|
| Vendor data | `http://127.0.0.1:8300/docs` on the Linux host | `/openapi.json` | `/openapi.yaml` |
| Network-device targets (`device-api`) | `http://device-api:8310/docs` on service management | `/openapi.json` | `/openapi.yaml` |
| Linux/Windows OS targets (`server-api`) | `http://127.0.0.1:8320/docs` on the Linux host, or `http://server-api:8320/docs` on service management | `/openapi.json` | `/openapi.yaml` |

Provisioning starts the Linux/Windows OS target adapter through the Compose `servers` profile and the
network device target adapter through the `device` profile. Profiles group startup tasks; both access
patterns are Latch features.
Use the [grant CLI commands](../reference/commands.md#linux-target-grants) for routine access.

## Open documentation from the laptop

For the Lima backend, management ports on the Linux host are not automatically
forwarded to the laptop. To view vendor-data and server access ReDoc, keep this tunnel open
in a terminal:

```bash
ssh -F "$HOME/.lima/latch-arm64/ssh.config" -N \
  -L 18300:127.0.0.1:8300 -L 18320:127.0.0.1:8320 lima-latch-arm64
```

Then open vendor data at <http://127.0.0.1:18300/docs> or server access at
<http://127.0.0.1:18320/docs>. If the instance uses a custom Lima home,
use its generated SSH configuration path instead. The network device target adapter has
no published host port; its documentation is available inside service management.
Do not publish management listeners to all interfaces to view documentation.

For the tunneled vendor-data request example in the API reference, set
`VENDOR_DATA_URL=http://127.0.0.1:18300` in the requesting shell.

## CLI token delivery

The current CLI gets its Racker token from `tok` on the laptop and carries it
through the trusted Lima control channel as request data. It does not put the
token in command-line arguments, persist it in Latch state or print it. Both
access APIs validate it with internal Identity on each protected request;
see [actor authentication](../reference/api.md#actor-authentication).
