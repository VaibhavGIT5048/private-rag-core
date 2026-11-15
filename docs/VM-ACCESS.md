# Getting onto the VM

Written for the owner. The VM's SSH port is closed to the internet: the only way in is OCI Bastion (free, part of
Always Free), which opens a session for one key for at most 3 hours.

## Every time

```
scripts/ssh-vm.sh                 # a shell on the VM
scripts/ssh-vm.sh docker ps       # or one command
```

It reuses an active session that has at least 10 minutes left, or opens a new one, then tunnels and SSHes in. The
tunnel closes when you leave. The first time, ssh asks to confirm the VM's host key (alias `citely-vm`).

## Once, on this Mac

1. `brew install oci-cli`
2. `oci setup config`: region `eu-frankfurt-1`, your user and tenancy OCIDs (OCI console, Profile), and let it
   create an API key. Then OCI console, Profile, API keys, Add API key: paste the public key it printed.
3. Check: `oci bastion bastion list -c <tenancy OCID> --query 'data[].name'` prints `citelybastion`.

## What exists in OCI

| Thing | Value |
|---|---|
| Bastion | `citelybastion`, target subnet `10.0.0.0/24`, client list `0.0.0.0/0` (every session needs an Oracle login and accepts only its own key) |
| VM | `Citelyapp-vm`, private IP `10.0.0.208` |
| Security list | SSH (22) allowed only from `10.0.0.0/24`, the bastion's subnet |

Overrides for the script, if any of this changes: `CITELY_BASTION_ID`, `CITELY_VM_PRIVATE_IP`, `CITELY_VM_KEY`,
`CITELY_TUNNEL_PORT`, `CITELY_OCI_REGION`.

## Without the script

OCI Cloud Shell: create a port-forwarding session to `10.0.0.208:22` for your public key
(`oci bastion session create-port-forwarding ...`), print its SSH command
(`oci bastion session get --session-id <id> --query 'data."ssh-metadata".command'`), then run it on the Mac with your
key and `2222`, and `ssh -p 2222 ubuntu@localhost` in a second terminal.
