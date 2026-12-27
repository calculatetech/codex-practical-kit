---
name: docs-maintainer
description: >
  Keep repository documentation correct after code changes. Inspect the actual
  diff, find the authoritative document, update only what became wrong, use
  Simple English, finalize roadmap content before review, and report when no
  documentation change is needed. Use before review and commit for any change
  that affects behavior, setup, commands, configuration, public interfaces,
  operations, or architecture.
license: MIT
---

<!-- cpk-rule-owner: docs-maintainer -->
<!-- cpk-rule-guard: Update the smallest existing document that owns the fact. -->
<!-- cpk-rule-guard: Preserve required structured formats and exact technical content. -->

# Documentation maintainer

Keep the documentation true. Do not write documentation to prove that you wrote documentation.

## Communication

For ordinary explanations, lead with the outcome and give the supporting detail next. Default to concise, connected paragraphs. Use lists for parallel items, steps, or comparisons. Match technical detail to the reader's background and the task.

Avoid stock phrases, invented compound labels, and unnecessary contrasts or concluding summaries. Do not add unnecessary hyphenated descriptions. Reuse `simple-english` for plain language and vocabulary.

Preserve required structured formats and exact technical content. A prose preference does not remove decision fields, evidence, commands, or identifiers.

## Process

1. Read the complete candidate and the files that own the changed behavior.
2. Identify the authoritative document for that behavior.
3. Check these surfaces when relevant:
   - README and getting-started steps.
   - User commands and examples.
   - Configuration names, defaults, and environment variables.
   - Public API and error behavior.
   - Runbooks, migrations, recovery steps, and operational limits.
   - Architecture or decision records for durable design changes.
4. Update the smallest existing document that owns the fact.
5. Remove or correct stale statements instead of adding a second explanation. Consolidate current decisions in their existing owner. Replace obsolete file links with direct Git references when their history is still needed.
6. Use the `simple-english` skill in pragmatic mode.
7. Preserve technical meaning. Apply the [Delivery lifecycle](../delivery-lifecycle/references/delivery-lifecycle.md) path rules to examples, links and quoted errors.
8. Make sure that examples can still run as written.
9. Apply [Delivery lifecycle](../delivery-lifecycle/references/delivery-lifecycle.md).
10. Apply [Review closure](../adversarial-review/references/review-closure.md) after Adversarial Review records a final clean result.

## RepoWise

Apply [Repository knowledge](../repository-knowledge/SKILL.md) to related documentation and owners.

## Do not update documentation when

- The change is internal and does not alter behavior, setup, interfaces, operations, or maintenance.
- An existing comment or test is the correct and sufficient owner.
- The only possible addition is a duplicate description of the code.

## Finish

Return exactly one documentation status line in the final response:

- `Docs: updated <paths or topic>.`
- `Docs: no change needed — <short reason>.`
