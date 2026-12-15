# Remote Hive Mind — pilot / not deployed

This is shared, review-gated knowledge, not consciousness or automatic
online fine-tuning. It is for general and business support only.

## Iteration
1. A trusted operator writes a new synthetic question/answer, never a private
   conversation or derived personal profile. A different trusted reviewer
   approves it. Only approved entries are shared in the same tenant/domain.
2. Freeze the external evaluation prompts; take a hashed snapshot. An exact
   case-folded holdout collision fails closed. Semantic duplicates still need
   manual review. Revocation stops memory lookup immediately; it does not erase
   knowledge from adapters already trained.
3. Reserve all-in compute/storage/billing overhead in one SQLite ledger,
   including previous project spend. Reconcile actual billed cents. Never
   provision on an estimate alone; provider auto-stop and termination must be
   independently confirmed. The hard project ceiling is USD 3.
4. Use a separate disposable training environment. Keep SmolBiz and GavatCore
   data separate. SmolBiz-RU-QLoRA-v1.4 includes pinned Qwen3-4B-Instruct-2507,
   60 synthetic train / 16 eval, NF4, T4, one-step smoke job with a subprocess
   deadline, adapter provenance, loss and paired-review outputs.
   Its GPU run command is `python3 job.py --run-t4` inside the extracted
   package; inspect charges and terminate the pod and storage after the run.
5. Review baseline/tuned loss and blinded outputs; no auto-deploy. Revoke a
   bad candidate and preserve the previous production adapter.

The Python library needs only standard Python and the existing reviewed-memory
module. Use a single trusted server with protected database paths; actor and
scope are server-assigned, NOT supplied by clients. No bot wiring, public API,
provider provisioning, automatic access control, or private data ingestion is
implemented. The manifest is preflight metadata, not a provider launch token.

Run tests: `python3 -m unittest discover -s tests/unit -p 'test_remote_hive.py' -v`.

Current validation: 34 focused pilot/unit tests passed locally, including
4 new tests. RunPod console redirected to sign-up; prior spend, GPU availability,
pricing and termination controls not verified. No new GPU job or expense.
