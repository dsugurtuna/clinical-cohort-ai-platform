# Why it's built this way

## The problem in two sentences

Clinical research needs hospital records, free-text reports and genomic data joined up, but they
sit in different systems, in different shapes, under different rules. Each preparation step
(cleaning, extracting, linking, checking outputs) is usually done by hand, which is slow, hard to
repeat and hard to audit.

## Design choices

**Why split the work into four services?**
Because each step touches different data and carries a different risk. The text service never
needs genomic paths, and the linkage service never sees free text. Separate services make those
boundaries visible and let each one have its own dependencies and tests. The honest cost: for
this much code a single application would also work, and would be simpler to run.

**Why rules, not a trained model, for VTE?**
Because a term list plus negation cues can be read, checked and explained line by line, and it is
the baseline any model has to beat. Ordinary automation is often enough; a model is worth adding
only once there is evidence the rules fall short.

**Why bound negation to the current sentence and six tokens?**
Because an unbounded or cross-sentence lookback causes false negatives when an earlier sentence
negates something else (`"No fever. Acute PE."` previously returned `NEGATIVE_VTE`), while line
wraps inside a sentence (`"ruled\nout PE"`) must still match after whitespace normalisation.

**Why ship an explicit synthetic benchmark (`eval_vte.py`)?**
Because unmeasured rules invite false confidence. Running `eval_vte.py` over 50 curated synthetic
notes prints exact precision (`0.9259`), recall (`1.0`), F1 (`0.9615`), and the two remaining
documented false-positive modes (post-term negation `"PE unlikely"` and clinical hedge `"cannot
exclude DVT"`).

**Why fall back from spaCy to a built-in regex tokenizer?**
Because matching only relies on tokenisation and lower-cased phrase lookup. Keeping a lightweight
pure-Python fallback lets unit tests and static checks run in environments without compiled Cython
wheels while Docker/CI still runs with `en_core_web_sm`.

**Why is `confidence` a fixed 0.95?**
Because the extractor is rule-based, not a calibrated probabilistic model. Keeping the field fixed
and documented avoids presenting a heuristic as a calibrated probability.

**Why ship the visual PII auditor mocked and enforce strict fail-closed parsing?**
Because the prompt, bounded upload handling, and validation invariants can be verified before
connecting a VLM API. Returning `MOCKED = True` prevents mistaking canned output for real
inspection, while strict type validation rejects string coercions (`"is_safe": "false"`) and
forces `is_safe = False` whenever PII is listed or `risk_score >= 0.5`.

**Why check 2-way cross-tabulations in `sdc_check.py` and `disclosure_control_check.R`?**
Because univariate checks alone miss small cells created by combining two attributes (for example,
five rows per site and five rows per arm overall, yet only one patient in a specific `(site, arm)`
cell). Checking both 1-way and 2-way distributions catches that failure mode, though differencing
across multiple releases still requires governance review.

**Why keep the R rules in `*_rules.R` files separate from file I/O?**
So `testthat` exercises the exact same column checks, unambiguous UK/ISO date parser, unique-key
linkage assertions, and path-traversal guards that the plumber endpoints run.

**Why not call the harmonised output OMOP?**
Because it is a flat prescribing table without OMOP concept IDs, standard vocabularies, or a
`drug_exposure` schema. Calling it OMOP would promise interoperability the code does not provide.

**Why keep Kubernetes and Terraform that have never been deployed?**
They capture the target Trusted Research Environment (TRE) security posture — non-root read-only
containers, explicit DNS/DB egress policies, private-first EKS `1.31` with KMS secret envelope
encryption, `log_statement = "ddl"` on RDS, and TLS/KMS-encrypted Redis — as inspectable design
specifications rather than live infrastructure claims.
