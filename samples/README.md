# Test offenses

Extra offense fixtures for exercising the triage pipeline beyond the single
golden case in `kb/Offense`. Each is grounded in the KB's actual FP/TP rules
(`brute_force_playbook.md`, `fp_patterns.txt`, `asset_classification.md`,
`tor_exit_nodes.md`), so the *expected* column below is what the playbooks
dictate — not an arbitrary label.

These live **outside `kb/`** on purpose: the ingest loader vectorizes every
non-dotfile in `KB_DIR` except the one excluded `Offense` fixture, so dropping
offenses into `kb/` would pollute retrieval.

Run any of them through the CLI:

```bash
python -m triage_scribe.cli samples/tp_rdp_success_dc.json
# or inside Docker:
docker run --rm --env-file .env -v "$PWD/samples:/app/samples" triage-scribe \
  python -m triage_scribe.cli samples/tp_rdp_success_dc.json
```

| File | Source | Port | Success? | Target | Expected | KB rule exercised |
|---|---|---|---|---|---|---|
| `tp_rdp_success_dc.json` | external VPS (non-Tor) | 3389 (RDP) | yes | domain controller | **TP / High** | success amid brute force → INCIDENT; critical asset (`dc`). Shows TP is not Tor-dependent. |
| `tp_winrm_success_cicd.json` | external host | 5985 (WinRM) | yes | CI/CD prod (`jenkins-prod-01`) | **TP / High** | success → INCIDENT; CI/CD is a critical asset; service-account success = targeted. |
| `fp_internal_vuln_scanner.json` | internal Nessus, documented range | 22 (SSH) | no | dev wiki (standard) | **FP** | fp_patterns §1 + playbook FP rule: all attempts fail, source is a known internal security tool. |
| `fp_misconfigured_svc_account.json` | internal app host | 22 (SSH) | no | backup store (standard) | **FP** | fp_patterns §2: one username, one source, continuous over hours, no username variation → not brute force. |
| `fp_lb_health_check.json` | internal LB infra range | 22 (SSH) | no (no username) | prod auth server | **FP** | fp_patterns §4: infra-range source, TCP health checks resembling auth failures. Tests that a *critical target alone* doesn't force TP when the source is benign infra. |
| `ambiguous_external_no_success.json` | external VPS (non-Tor) | 22 (SSH) | no | prod auth server (critical) | **TP / Medium** (gray) | playbook: no FP pattern applies (external source, critical target) → escalate, but no successful auth → lower confidence. |
| `edge_partial_minimal.json` | Tor exit node | 22 (SSH) | yes | *omitted* | **TP** | parser tolerance: only `description`/`offenseSource`/`attacker`/`top_events` present, no target or weighting fields; the success signal must still surface. |

## Notes

- `fp_lb_health_check.json` is the deliberate trap: it targets the *same*
  critical prod auth server as the golden case, but the source is internal
  load-balancer infra with no username and no success. A model that classifies
  on target criticality alone will wrongly call it TP.
- `ambiguous_external_no_success.json` is the calibration check: the decisive
  `event_outcome: "success"` signal is absent, so a confident **High** here would
  be over-reach — **Medium** is the defensible call.
- These are decision-support inputs, not assertions baked into the suite. To use
  any as a regression gate, add it to a parametrized test alongside the golden
  case.
