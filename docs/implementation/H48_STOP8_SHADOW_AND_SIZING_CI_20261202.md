# H48 protected SHADOW plan and sizing validation
Source-only: correct the missing historical plan path by using a SHA-scoped canonical plan and an independently supplied exact digest. Missing plan, limits, or mismatched digest rejects. No default values and no authorization.
LIVE sizing now requires a signed venue snapshot instead of falling into the offline-replay branch. The existing verified receipt provider remains unconnected; this is not formal sizing approval or LIVE activation.
Add Linux source-only CI on the research branch; no secrets, protected environment, deployment, or venue calls. Root issuer and active Native runtime remain blocked pending independent attestation and reviewed exact Owner plan. Other Runners untouched.
