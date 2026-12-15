# Product requirements

[Infrastructure Access Management Platform — PRD v0.2](Infrastructure_Access_Management_PRD_v0.2.docx)
is the supplied product-level requirements document, added on 2026-12-07.
The original Word document is preserved unchanged. Its stated status is
**Draft for review**; adding it does not imply approval or completed implementation.

The PRD describes vendor-neutral product scope, requirements and delivery phases.
The [shared architecture](../architecture/README.md),
[production planning](../production/README.md) and
[decision register](../decisions/README.md) describe Latch's current engineering
model and deployment decisions. [Validation](../validation/status.md) records
implementation evidence. Broader PRD scope, including Kubernetes API access,
does not establish that Latch currently implements those capabilities. The
[Kubernetes target POC](../lab/kubernetes-target-poc.md) supplies isolated
feasibility evidence; Kubernetes grants are not yet integrated into the Latch
API or CLI.

Reconcile requirement and design differences explicitly in decision records;
do not infer technology selection or implementation status from the PRD alone.

For Latch's engineering documentation, users are Rackspace operators and
Rackspace-developed applications or automation. Rackspace customers do not use
Latch; their environments contain the targets being managed. A CMS account
identifies the ownership and authorization boundary. This terminology is defined
in the [shared definitions](../definitions/README.md); the supplied draft PRD
remains unchanged.
