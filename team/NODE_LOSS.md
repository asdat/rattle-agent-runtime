# Loss of a PostgreSQL virtual machine

This [GitHub Actions drill](../.github/workflows/node.yml) runs a disposable PostgreSQL 16 primary inside a hardware-emulated Linux guest. A physical PostgreSQL standby, a worker, an operator and a synthetic HTTP warehouse run on the surrounding Ubuntu runner. The guest boots from a private memory-only filesystem. No production cluster or credentials are used.

## Failure sequence

1. Seed the standby with a physical backup. Require a streaming synchronous replica and remote_apply commits before opening the workflow.
2. Disable the guest network adapter through a private QEMU control socket. A fresh PostgreSQL connection must fail while the guest continues to run. Keep the standby read-only. Restore connectivity and verify synchronous streaming before dispatch.
3. Issue a single warehouse reservation for three units. The provider commits under a unique key and confirms the status to the worker. Hold the worker immediately before the success write.
4. Disable the guest adapter again. Confirm the guest stays alive, reconnect, wait for synchronous replication and check the pending grant and provider record. Kill the guest VM without shutting down PostgreSQL. Wait for the VM process to exit before promoting anything. The original worker must fail to record the receipt. Recovery uses no files from the original guest.
5. Check that the replica still contains the pending grant with 25 credits spent. Promote it and compare the entire workflow snapshot. Reject a replay and an operator request using an obsolete revision.
6. Query the warehouse through its status tool using the current revision. Record the matching success. Deny a second replay. Independently inspect the warehouse database for one tool invocation, one saved reservation and the correct quantity.

The result includes elapsed time from VM loss to verified promotion and to settlement. These are test observations on a single runner. They exclude finding the failed host, recruiting an operator and rerouting production traffic.

## Reproduce

Use the workflow on a clean disposable Ubuntu 24.04 x86-64 runner with PostgreSQL 16, Python 3.12 and Rust 1.92.0. [Image preparation](../tests/node_image.sh) extracts matching Ubuntu kernel and driver packages without changing the boot kernel. The [test](../tests/node_loss.py) uses software emulation, loopback-only forwarding for PostgreSQL, a private Unix socket for the standby and a new random database password for the guest. Keep the image, initial database and generated credentials private. Only the JSON summary belongs in the artifact.

## Limits

The original writer is known to be dead before promotion. Loss of connectivity alone cannot establish that fact. Production requires fencing and independent checks of replication position and provider state. Asynchronous replication, loss of the underlying physical host, simultaneous loss of the standby and provider, and automatic election remain outside this drill. The first network cut precedes dispatch. The second isolates the live primary after provider confirmation while the worker is held before writing success. The test reconnects and checks synchronous replication, the pending grant and the provider record before terminating the VM. It does not test a worker writing during isolation. The separate [inventory pilot](PILOT.md) interrupts the provider reply around its commit.
