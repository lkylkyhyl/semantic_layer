## P0

None found. The default direct-Google route matches the documented `/v1beta/decisions` endpoint, usage fields, and $0.10 per million input tokens with zero output tokens. No new Google-key routing leak found. [Google Decisions API](https://aistudio.google.com/docs/decisions-api#request) · [Google pricing](https://aistudio.google.com/docs/pricing#gemini-decision)

## P1

- **Legacy settings can route `gemini-decision-1` to a generation endpoint.** `auto` with an official `/v1beta/openai` base URL selects Chat Completions. Explicit `GEMINI_API_MODE=google` selects `generateContent`. Validate model, mode, and URL together before dispatch. [gemini_decision.py:1567](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1567) · [gemini_decision.py:2206](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:2206) · [Gemini Decision 1](https://aistudio.google.com/docs/models/gemini-decision-1)
- **Changing `GEMINI_VISION_MODEL` can silently reuse old OCR.** Cache hits check the image SHA only. Rebuilding after a model change can retain old readings or mix models, while the run fingerprint records the newly configured model. Bind cache reuse to the effective vision configuration as well as the image SHA. [prepare_benchmarks.py:3443](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:3443) · [prepare_benchmarks.py:3460](/tmp/decision_suite_review_20261207/dabstep_eval/prepare_benchmarks.py:3460) · [gemini_decision.py:1711](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1711)
- **Generative control ablations can change OCR implicitly.** With `GEMINI_VISION_MODEL` unset, selecting `GEMINI_MODEL=gemini-2.5-flash` also selects it for OCR. Use `DEFAULT_VISION_MODEL` whenever the vision override is unset. [gemini_decision.py:1553](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:1553)

## P2

- **The logged reason is independent of the chosen action.** Google scores the two questions independently, yet the `reason` prompt refers to the action selected by the other question. The hooks record it as that action’s rationale. Use a joint choice or label it as an independent assessment. [gemini_decision.py:275](/tmp/decision_suite_review_20261207/dabstep_eval/gemini_decision.py:275) · [decision_hooks.py:1484](/tmp/decision_suite_review_20261207/dabstep_eval/decision_hooks.py:1484) · [Google question semantics](https://aistudio.google.com/docs/decisions-api#request)

Read-only source and contract review. The reported 58 tests and live API calls were not rerun.

VERDICT: FAIL