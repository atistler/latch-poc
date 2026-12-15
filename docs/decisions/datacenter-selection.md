# D011: Management datacenter selection and interconnect

Status: **Superseded** on 2026-12-07 by
[D014](centralized-control-plane.md). DFW is now the selected central control-plane
site. Three-management-site selection and quorum interconnect are no longer part
of the active baseline. Regional connectivity remains open in
[D001](network-requirements.md); DFW disaster recovery remains open in
[D007](management-site-recovery.md).

The sections below preserve the earlier proposal and unvalidated latency
assumption as history; they are not current deployment requirements.

## Historical planning assumption

On 2026-12-07, the user supplied an assumption of **less than 50 ms latency
between datacenters**. Interpret this as round-trip time (RTT) between each pair
of the three management sites for planning. Confirm the RTT interpretation and
measure it before selecting production timeout and replication settings. This
is an unvalidated assumption, not a measured service guarantee or a bound on
end-to-end API latency. Percentile and peak-latency objectives remain open.

Continue architecture work using this assumption. Actual site selection and
network measurements remain follow-up work rather than a blocker to planning.

## Historical options and follow-up work

- Identify candidate site combinations and verify independent power, network,
  routing and operational failure domains; document shared dependencies.
- Compare measured inter-site RTT, tail latency, jitter, loss, bandwidth and
  failover paths under normal load, congestion, maintenance and site isolation.
- Specify private routing, encryption, allowed replication and quorum flows,
  capacity, ownership, monitoring and connectivity to regional gateways and
  required identity, signing and storage dependencies.
- Benchmark candidate database and signing topologies. Synchronous database
  acknowledgement adds remote confirmation to commit latency; multiple serial
  operations can add multiple network waits. Less than 50 ms RTT does not
  establish request latency, throughput or failover time. See
  [PostgreSQL synchronous replication](https://www.postgresql.org/docs/current/warm-standby.html#SYNCHRONOUS-REPLICATION).
- Revisit replica placement, timeouts and capacity if measurements exceed the
  assumption. Keep state-loss and mandatory-recording requirements explicit
  rather than silently reducing durability to accommodate the network.

## Historical outcome

No datacenters or interconnect selected. Use the provisional RTT assumption in
[production planning](../production/README.md); coordinate the traffic matrix
with [D001](network-requirements.md) and state/failover objectives with
[D007](management-site-recovery.md).
