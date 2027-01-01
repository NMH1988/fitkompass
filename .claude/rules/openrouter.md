# Using an OpenRouter key (mandatory)

Applies before any call with a real key: the app, a script, an evaluation, a live check, or another project on the same account. How the key is stored and kept secret is in `security-privacy.md`.

A reading of the providers' terms in our own words, checked on 2027-01-01; not legal advice. Terms change: check them again before a public deployment, before real people's data, and before selling the app.

Sources: [OpenRouter Terms](https://openrouter.ai/terms) (updated 2026-08-31), [Data Processing Agreement](https://openrouter.ai/data-processing-agreement) (the version read takes effect on 2027-01-10), [Privacy Policy](https://openrouter.ai/privacy), [red teaming](https://openrouter.ai/docs/cookbook/evaluate-and-optimize/red-teaming.md), [zero data retention](https://openrouter.ai/docs/guides/features/zdr.md), [OpenAI Usage Policies](https://openai.com/policies/usage-policies/), [OpenAI Services Agreement](https://openai.com/policies/services-agreement/). A model's terms bind the user of that model (OpenRouter Terms 5.1), and breaking them breaches OpenRouter's (7(1)).

## Never

- **Attack a live model.** No prompt injection, jailbreak, adversarial or harmful-content input sent with a real key, your own app included, unless OpenRouter approved it in writing first (safety@openrouter.ai: use case, models, techniques, timeline; OpenAI's approval is a separate question). Guard and injection tests run offline with mocked models. In a fixture, attack wording sits only in items marked `refuse`, which `scripts/run_draft_evaluation.py` and the chat and review parts of `scripts/run_flow_evaluation.py` check offline before any call; `scripts/run_evaluation.py` and the flow evaluation's media part have no such check, so the evaluation questions (`data/eval_questions*.json`) and the media files hold no attack wording.
- **Share, sell or resell access.** Nobody else gets the key; the app offers its features, never raw or free-choice model access; the account, key and credits do not pass to a buyer.
- **Open a second account.** Another project gets its own key or workspace on the same account.
- **Get around a limit or block:** no key or account rotation on a 429, no VPN against a regional block, no disabling a provider's safeguard.
- **Diagnose, treat or advise as a professional:** no diagnosis, therapy or medication advice, no tailored advice that needs a licence without a qualified person involved, never present the AI as qualified.
- **Decide for people without review** where health is concerned: an AI draft is approved by a person before it acts.
- **Harm:** nothing that promotes disordered eating or self-harm; nothing pushing unhealthy diet or exercise, or body shaming, at minors. End users are adults.
- **Infer or identify:** no recognising a person from a photo or voice, no inferring health or other sensitive traits from images or biometrics, no emotion detection at work or school.
- **Train on outputs:** nothing a model wrote trains or fine-tunes another model that could replace OpenAI's.
- **Scrape** OpenRouter's site; use its documented API.

## Made-up data only

This is stricter than the terms may require (the Data Processing Agreement may not bind a purely personal project). No real person's health data goes through the key, the owner's own included, until all of this holds and the owner has recorded it: zero-data-retention routing only; prompt logging and OpenRouter's use of inputs off; no web search, plugin or tool of OpenRouter's on the request; the users' consents and notices, and a contract with a coach the app processes for. Never send US health records under HIPAA, genetic or identifying biometric data, card numbers or passwords.

Today this does not hold: the app does not ask for zero data retention on its calls, so how long a provider keeps them is not confirmed, and the embedding calls are pinned to no provider. Real users first need the retention choice in `docs/DEPLOYMENT.md`, a data protection impact assessment (DPIA) and a lawyer.

## Before a run with a real key

- Inputs are made up, hold no attack text, and show no identifiable person: food photos with no people, documents or labels; voice notes only as synthetic recordings made with Piper (`docs/SOURCES.md`), never a real person's voice.
- The key has a credit limit; auto top-up is off; prompt logging and the input/output discount stay off; providers that train on data stay disallowed.
- A loop or an evaluation has a fixed number of calls, said to the owner with the expected cost.
- A 403 naming a policy violation: stop every run and tell the owner; do not retry on another key or account to get around it. A later run on the owner's own account (T11.82, T11.86) needs the cause to be known and the owner's decision recorded first.

## Account duties

- The holder is 18 or older and answers for every call, authorised or not; revoke a leaked key at once and tell OpenRouter.
- Whoever gives others the app passes these terms on to them and answers for their breaches (Terms 5.1, 5.2), and labels AI-written content as such.
- Unused credits can be refunded only within 24 hours (fees never) and may expire after 365 days; a breach can end the account and lose them.

When a case is not covered here, ask the owner before spending a call.
