# syntax=docker/dockerfile:1
#
# Cloud-deployment variant of the `opa` service: bakes
# `docker/opa/policies/*.rego` into the image at build time instead of
# relying on the backend to `PUT /v1/policies/<id>` them in dynamically
# after OPA starts (what `docker-compose.yml`'s plain `openpolicyagent/opa`
# service + `backend/scripts/seed_policy_packs.py` do for local dev).
#
# Why this exists: OPA holds dynamically-loaded policies only in its own
# process memory and forgets them on every restart of *its own* process.
# That's a minor local-dev inconvenience (the backend already self-heals it
# by re-pushing on its own startup, see `activate_default_policy_packs`),
# but it's a real correctness problem for a horizontally-scaled or
# scale-to-zero deployment (Cloud Run) where OPA can cold-start
# independently of the backend — a fresh OPA instance would come up with
# *no* policies loaded until the backend happens to restart too. Baking
# the bundle in means a fresh container is correct immediately, with zero
# coordination, so OPA can safely scale to zero.
#
# Each file's own `package eagg.policy.<category>` declaration (not any
# policy ID) is what `POST /v1/data/eagg/policy/<category>/decision`
# actually resolves against, so loading raw `.rego` files from a directory
# at startup — no bundle manifest, no `PUT` API involved — is sufficient;
# see backend/adapters/policy/opa_adapter.py's own module docstring for
# the query-path contract this depends on.
#
# Trade-off, worth knowing: `POST /api/v1/policy-packs/{id}/activate`
# still works against a container built from this image (it's a live OPA
# server, nothing disables the dynamic API) — it just only patches *that
# one running instance's* memory. A fresh scale-up instance reverts to
# whatever was baked in here, not whatever was last activated live. Fine
# when policy content is meant to be a build/deploy-time decision (the
# right default past a POC); rebuild and redeploy this image to ship a
# policy change, don't rely on the live-activate flow in this deployment.
FROM openpolicyagent/opa:1.19.0

COPY --chown=1000:1000 docker/opa/policies /policies

CMD ["run", "--server", "--addr", "0.0.0.0:8181", "/policies"]
