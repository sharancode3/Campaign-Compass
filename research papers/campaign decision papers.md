# Campaign decision research: allocation, causality, and tests

Research checked: 12 December 2026. These papers are selected because the challenge combines budget allocation, outcome/guardrail metrics, historical evidence, completed tests, and proposals for future tests. Most bandit papers study *online* decisions; this challenge is an *offline batch* of 500 requests. That difference determines which ideas are safe to use.

## Classification by concept

| Concept | Papers | What to take from them |
|---|---|---|
| Contextual and combinatorial budget allocation | 1–2 | Use campaign context; represent the budget decision as several constrained ad/scope choices; model uncertainty rather than blindly ranking averages. |
| Budget/resource constraints | 3 | Separate the objective from hard resource limits and guardrails. |
| Causal inference and incrementality | 4–5 | Distinguish correlation from lift; design future comparisons that can estimate a counterfactual. |
| Offline policy evaluation and experiment sensitivity | 6–7 | Respect logging/assignment assumptions; interpret noisy or incomplete experiment results carefully. |

## Papers to read

### 1. Contextual Bandits for Advertising Budget Allocation — Han and Gabor, AdKDD 2020

[AdKDD paper page](https://www.adkdd.org/papers/contextual-bandits-for-advertising-budget-allocation/2020) · [AdKDD 2020 accepted papers](https://www.adkdd.org/papers/2020)

**Core idea.** Use campaign context and historical payout data to estimate performance under budgets; then use Thompson Sampling to balance exploiting promising campaigns with learning about uncertain ones.

**Useful lesson.** Budget choices should depend on context and uncertainty, not just a global “best ad” ranking. Separate (a) what is observed from (b) what is estimated at a new spend level.

**Use here.** Rank eligible ad/scope candidates using the client’s own goal and relevant audience/placement evidence. Treat estimates outside observed spend as uncertain; do not pretend historical average performance predicts unlimited marginal returns.

**Limit.** The paper describes an online allocation system with feedback. The contest gives a finite archive and one-shot plans, so do not implement Thompson Sampling as if the agent could learn from live spend.

### 2. Multi-Task Combinatorial Bandits for Budget Allocation — Ge et al., 2024 preprint

[arXiv paper](https://arxiv.org/abs/2409.00561) · [Amazon Science PDF](https://www.amazon.science/publications/multi-task-combinatorial-bandits-for-budget-allocation)

**Core idea.** Treat budget splits across campaigns/ad lines as combinatorial choices and share information across related campaigns through a Bayesian hierarchical model. The authors consider uncertainty and evaluate offline and online.

**Useful lesson.** Campaign metadata can tell you which evidence may transfer (goal, audience, placement, format), but transfer should be limited to genuinely similar contexts.

**Use here.** Use campaign/market/audience metadata to retrieve relevant evidence and prioritize comparable cases. Peer ads can inspire a test; they should not be treated as direct client outcome evidence unless the goal, audience, and measurement window match.

**Limit.** Cross-campaign learning can leak misleading patterns when campaigns differ. The challenge’s scoring contract explicitly requires comparable peer benchmarks. With a short build and synthetic data, keep matching transparent; avoid fitting a complex hierarchical model without enough validated data.

### 3. Linear Contextual Bandits with Knapsacks — Agrawal and Devanur, NeurIPS 2016

[NeurIPS paper](https://proceedings.neurips.cc/paper/2016/hash/f3144cefe89a60d6a1afaf7859c5076b-Abstract.html) · [PDF](https://proceedings.neurips.cc/paper_files/paper/2016/file/f3144cefe89a60d6a1afaf7859c5076b-Paper.pdf)

**Core idea.** Choose among contextual actions while tracking both rewards and constrained resource consumption. This connects contextual bandits with budgeted/packing problems.

**Useful lesson.** The client’s primary metric and secondary limit play different roles: improve the primary goal while treating budget, eligibility, ad caps, and guardrails as constraints. An option with high reward but a violated constraint is infeasible.

**Use here.** Model each candidate as an `(ad_variant, scope)` choice with a supported performance score and hard caps. Use a deterministic optimizer/allocator to satisfy constraints; give the LLM the feasible choices and ask it to justify a plan.

**Limit.** The theory assumes an online sequence of decisions and feedback. The contest is a static batch. Borrow the separation of reward from resources, not the algorithm’s online learning loop or guarantees.

### 4. Online Causal Inference for Advertising in Real-Time Bidding Auctions — Waisman, Nair, and Carrion, Marketing Science 44(1), 176–195 (2025; published online 2024)

[Marketing Science article](https://pubsonline.informs.org/doi/10.1287/mksc.2022.0406)

**Core idea.** Estimate the causal effect of ads under real-time bidding, where whether an ad is shown is selected by an auction and the counterfactual outcome is not observed. The paper develops an online experimental method and adapts Thompson Sampling to recover effects while limiting experimentation costs.

**Useful lesson.** “This ad was followed by more conversions” does not automatically mean “this ad caused more conversions.” Exposure selection, audience, placement, time, and auction dynamics can confound observational comparisons.

**Use here.** Prefer the challenge’s completed A/B comparisons when the design is relevant. Check both arms and what was held constant. If variants differ in several ways, claim a full-ad difference, not that one headline or image caused the lift. Make future tests isolate the decision-changing factor.

**Limit.** The paper’s causal estimator depends on auction-level design/data unavailable in ordinary summary reports. Do not claim its causal guarantees for aggregated challenge data.

### 5. Advertising Incrementality Measurement using Controlled Geo-Experiments: The Universal App Campaign Case Study — Barajas, Zida, and Bay, AdKDD 2020

[AdKDD paper page](https://www.adkdd.org/papers/advertising-incrementality-measurement-using-controlled-geo-experiments%3A-the-universal-app-campaign-case-study/2020)

**Core idea.** Measure advertising incrementality using controlled market-level spend interventions and a counterfactual predicted from control markets. The paper describes careful selection of test/control geographies and a field case study.

**Useful lesson.** A region comparison is credible only when treatment/control markets are selected and measured in a way that supports a counterfactual. Different regions can differ for reasons unrelated to the ad.

**Use here.** For a proposed market test, define the test and control scopes, keep other relevant factors aligned, state the primary and guardrail outcomes, and say what result changes the allocation. If the supplied completed test is not randomized/controlled or comparable, qualify the inference.

**Limit.** Do not treat any two markets in the data as an experiment simply because they have different spend or results.

### 6. Unbiased Offline Evaluation of Contextual-bandit-based News Article Recommendation Algorithms — Li et al., WSDM 2011

[arXiv paper](https://arxiv.org/abs/1003.5956) · [WSDM 2011 citation and publication details](https://dblp.org/rec/conf/wsdm/LiCLW11.html)

**Core idea.** The replay method evaluates a contextual-bandit policy using logged data and a randomized logging policy, addressing the partial-feedback problem without building a simulator.

**Useful lesson.** Offline policy comparisons need to account for how the logged data was generated; naive evaluation of a new policy on old outcomes can be biased.

**Use here.** Use this as a warning when proposing allocation rankings from historical records. Check whether assignment/randomization and the needed logging probabilities exist before making an off-policy value claim.

**Limit.** The challenge’s published data is aggregated campaign/delivery reporting; no propensity fields are documented in the public input list. Unless the actual schema provides the required logging probabilities and randomized exposure, this method cannot be applied directly. Do not claim an unbiased offline policy evaluation.

### 7. Improving the Sensitivity of Online Controlled Experiments by Utilizing Pre-Experiment Data — Deng et al., WSDM 2013

[WSDM paper PDF](https://ai.stanford.edu/~ronnyk/2013-02CUPEDImprovingSensitivityOfControlledExperiments.pdf) · [DOI record](https://doi.org/10.1145/2433396.2433413)

**Core idea.** CUPED uses pre-experiment measurements as control variates to reduce variance in controlled online experiments, increasing sensitivity without simply increasing traffic or test duration.

**Useful lesson.** Experiment results depend on design, measurement windows, sample size, and variance—not just the observed difference. Timely evidence should be interpreted with the test’s design and reporting status.

**Use here.** When describing a completed comparison, state whether the outcome is settled or partial/pending, and avoid presenting small noisy differences as decisive. If the client asks for a future test, mention the required delivery/reporting time and a decision threshold.

**Limit.** CUPED requires suitable pre-experiment measurements linked to experimental units. Do not invent CUPED-adjusted values from aggregated reports that lack those data.

### 8. A Comparison of Approaches to Advertising Measurement: Evidence from Big Field Experiments at Facebook — Gordon, Zettelmeyer, Bhargava, and Chapsky, Marketing Science 2019

[INFORMS article](https://pubsonline.informs.org/doi/10.1287/mksc.2018.1135) · [Author’s paper page](https://brgordon1.github.io/publication/2019-comparison-advertising-measurement)

**Core idea.** Compare observational measurement approaches with randomized advertising field experiments. The authors find that commonly used observational methods based on data often available to advertisers can fail to recover experimental treatment effects.

**Useful lesson.** A higher observed outcome does not by itself establish that advertising caused the difference. Selective exposure and other confounding can make observational estimates misleading.

**Use here.** Keep historical metrics descriptive unless the record identifies a valid experiment or comparison design. Prefer comparable, completed tests for causal language; describe the limits of the design and avoid unsupported incremental-lift claims.

**Limit.** The paper does not say that all observational evidence is useless and does not supply an estimator for this challenge. It supports cautious claims, not automatic rejection of every historical report.

## What the papers mean for the challenge’s reasoning

### 1. Separate association from causal evidence

Use evidence in this order when available: relevant completed randomized/comparable test → matched within-campaign evidence with compatible measurement → descriptive campaign/scope observations → peer benchmarks for ideas only. The exact strength depends on design. The agent should label what is confirmed, partial, pending, unavailable, or projected, and never upgrade an association to causal proof just to make the recommendation sound certain.

### 2. Optimize the client’s actual objective under hard constraints

For each request:

1. Identify the qualifying outcome and primary metric (for example, confirmed orders or qualified downloads).
2. Identify secondary limits (for example, maximum returns or maximum cost per outcome).
3. Remove ineligible ad/scope pairs and enforce spend, fulfillment, and deadline constraints.
4. Compare outcomes using compatible denominators and windows. Recompute rates from counts; pool counts only when populations/windows are compatible.
5. Allocate supported dollars to feasible choices. If historical data cannot support the next spend or a cap is unknown, leave dollars unallocated and explain what evidence would change the plan.

Do not maximize clicks by default. Clicks are an earlier funnel metric; they matter only insofar as they support the client’s qualifying outcome or a creative test hypothesis.

### 3. Use completed tests correctly

For each relevant test, retrieve both arms, their assigned deliveries, the changed and held-fixed factors, the primary metric, the secondary metric, measurement window, and publication/cutoff date. Report how both metrics moved and whether the result alters the plan. If headline, image, offer, and placement all changed, the test can compare the packages but cannot isolate which component caused a difference.

### 4. Use future tests as information purchases

A proposed test should answer a question whose result could change the allocation. State arms, varied factor, held-fixed audience/placement/offer where possible, success/guardrail rule, estimated two-arm and fee cost, remaining rollout budget, fit with deadline, and how the result changes funding. This is exploration with a purpose—not testing for its own sake.

## Practical allocation approach for the deadline

The research suggests a principled allocator, but the contest does not require a new learning algorithm. Implement the simplest transparent policy that passes the contract:

1. Build candidate `(ad_variant_id, scope_id)` options from eligible, cutoff-valid evidence.
2. Compute primary/secondary metrics and evidence coverage in code.
3. Mark hard violations and non-comparable evidence; exclude invalid options.
4. Use the sample-compatible objective ranking and cap-filling rule as a regression baseline only. Do not add a blanket uncertainty penalty. Implement separate request-specific logic where signed terms or explicit formulas change the objective, and leave spending unsupported by the evidence unallocated.
5. Allocate only up to documented caps and the request budget; preserve unallocated budget when evidence is insufficient.
6. Have the LLM explain the result, propose an evidence-changing test where useful, and cite the facts.
7. Independently verify the result with the evaluator.

Do not add a learned contextual bandit, Bayesian hierarchical model, or complex causal estimator unless the actual data columns and a sample-run ablation show a measurable advantage. Recheck the official challenge clock before setting the schedule; a simple, validated hybrid is lower risk and easier to audit.

