# Architecture de PatchPilot

## Vue d'ensemble

```mermaid
flowchart LR
    subgraph Hote["Machine d'évaluation (docker compose)"]
        CLI["CLI patchpilot<br/>run / eval / analyze"] --> G["Graphe LangGraph<br/>(état explicite + checkpointer)"]
        G --> LLM["Client Ollama<br/>retries + repli qwen2.5:3b"]
        LLM --> O[("Ollama<br/>qwen3:8b local")]
 LLM --> C[["costs.csv"]]
 G --> A[["audit.jsonl + report.md"]]
 G -->|"stdio MCP, 1 serveur par rôle"| M1["MCP planner<br/>audit_deps, search_docs"]
 G --> M2["MCP coder<br/>+ edit/write src/, upgrade, run_tests"]
        G --> M3["MCP reviewer<br/>lecture seule + run_tests"]
 M1 & M2 & M3 --> W["Workspace confiné<br/>(frontière de confiance)"]
        W --> R[("Registre local<br/>paquets + avis + docs")]
        G --> MEM[("Mémoire des recettes<br/>JSON + empreintes")]
    end
```

## Graphe de la variante `full`

```mermaid
flowchart TD
    S((START)) --> audit
    audit -->|aucune faille| finalize
    audit --> recall["recall (mémoire)"]
    recall --> plan["plan (LLM, JSON typé)"]
    plan --> validate["validate (code)"]
    validate -->|erreurs, replanifications ≤ 2| plan
    validate -->|que des escalades| escalate
    validate --> execute["execute (codeur ReAct, ≤ 16 tours / étape)"]
    execute --> review["review (garde-fous + relecteur LLM)"]
    review -->|rejet, tours ≤ 2| execute
    review -->|garde-fous en échec| rollback
    review --> human["human_gate (interrupt)"]
    human -->|approuvé| apply["apply (+ apprentissage mémoire)"]
    human -->|rejeté| rollback
    apply --> finalize
    rollback --> finalize
    escalate --> finalize
    finalize --> E((END))
```

La variante `single` remplace `recall → … → review` par un unique agent ReAct (≤ 24 tours)
ayant les mêmes outils que le codeur, sans planification, relecture ni mémoire.

## Motifs de conception et leur implémentation

| Motif | Où | Implémentation | Mesure de l'impact |
|---|---|---|---|
| Planner–Executor | `agents.plan_remediation`, `validate_plan`, nœud `execute` | Plan JSON typé (schéma imposé à Ollama), validé par du code : versions sûres, couverture, ordre des prérequis. Erreurs précises renvoyées au LLM, sinon plan de secours par tri topologique. | `full` vs `single` sur s3 (ordre), colonnes `replans`, `plan_source` |
| Outils via MCP | `mcp_server.py`, `tools.MCPToolGateway` | Un serveur MCP stdio par rôle, découverte des outils, contrôle de permission côté serveur, arguments validés, erreurs renvoyées comme observations. | Tests de permission ; `tool_calls` par run |
| Délégation / multi-agent | rôles `planner`, `coder`, `reviewer` | Rôles aux droits distincts (relecteur en lecture seule), transfert de contexte explicite par l'état du graphe. | Tokens par rôle (`tokens_by_role.png`) |
| Réflexion / critique | nœud `review` → `execute` | Garde-fous déterministes puis critique sémantique LLM ; problèmes renvoyés au codeur (≤ 2 tours). | `full` vs `full_noreview`, `review_rounds` |
| Mémoire | `memory.RecipeMemory`, nœuds `recall` / `apply` | Recettes de migration distillées après validation, clé exacte, invalidation par empreinte des docs. | `full` vs `full_nomem` sur la séquence s2 → s3 → s5 |
| RAG | `rag.DocIndex` (BM25), `search_docs` | Passages sectionnés avec source citable, marqués comme données non fiables. | Sources citées dans `report.md` |
| Robustesse | `llm.OllamaClient`, `run_react` | Retries avec backoff, repli sur `qwen2.5:3b`, réparation du JSON, garde anti-boucle, budget de tours, retour arrière. | `llm_retries`, `fallback_calls`, `crashed` |
| Humain dans la boucle | nœud `human_gate` | `interrupt()` de LangGraph avant application, reprise par `Command(resume=…)`. | `rejected_by_human` |
